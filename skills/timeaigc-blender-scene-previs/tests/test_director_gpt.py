"""Self-contained annotation regression. No CLI, account, downloads or video renderer."""
from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
sys.path.insert(1,str(Path(__file__).resolve().parent))
from test_director_batch import Fake,note,state
import director_gpt as g
import director_modes as modes
from director_agent import plan_batch


def row(i=0,kind="orbit",v=58,who=-1,scope="all",decision="design"):
    ops=[dict(kind=kind,value=v,who=who)] if decision=="design" else []
    return dict(id=i,decision=decision,ops=ops,scope=scope)


class Desk(Fake):
    def __init__(self):
        super().__init__()
        for frame in self.track["frames"]:
            frame["actors"]=[[1,0,0,x,0,1,0,0,0,0,1,0] for x in (-.9,.9)]
        self.shots[0].update(summary="双人对白",dialogue="不发送的台词",source="不发送的剧本")
        self.shots[1].update(summary="未选镜头")
    def scene(self):
        return dict(actors=[dict(name=n,height=1.72) for n in ("黎遥","裁判")])


class Planning(unittest.TestCase):
    def setUp(self):
        self.take=Desk()
    def batch(self,rows,*notes,agent="gpt"):
        before=state(*notes)
        draft=copy.deepcopy(before)
        with patch.object(g,"invoke",return_value={"plans":rows}) as send,patch("director_agent.motion_report",return_value=[]):
            out=plan_batch(self.take,draft,SimpleNamespace(agent=agent),lambda text:None)
        self.assertEqual(before,draft)
        if agent=="gpt":
            self.assertEqual(send.call_count,1)
            self.payload=send.call_args.args[0]
        else:send.assert_not_called()
        return out

    def test_one_request_all_pending_exact_numbers_stay(self):
        output,_,batch=self.batch([row(2,decision="exact"),row(),row(1,kind="height",v=7)],
                       note("改成环绕运镜"),note("机位升高 10 厘米",1),note("焦距改为48mm",1),
                       note("不要重复执行",1,status="confirmed"))
        self.assertEqual([n['id'] for n in self.payload['notes']],[0,1,2])
        self.assertEqual(batch['applied'],3)
        self.assertEqual(batch['processor'],'gpt')
        self.assertEqual(output['notes'][-1]['status'],'confirmed')
        second=output['shots']['1']['keys'][0]
        self.assertAlmostEqual(second['position'][2],1.5)
        self.assertEqual(second['lens'],48)
        ks=output['shots']['0']['keys']
        self.assertEqual(len(ks),36)
        angle=lambda k:math.degrees(math.atan2(k['position'][0],-k['position'][1]))
        self.assertAlmostEqual(angle(ks[-1])-angle(ks[0]),58)
        self.assertTrue(all(k['target']==[0,0,1.4] for k in ks))
    def test_only_requested_context_in_packet(self):
        self.batch([row()],note("改成环绕运镜",id="b"*16),
                   note("跳过的内容",1,status="applied",result="旧记录"))
        data=json.dumps(self.payload,ensure_ascii=False)
        for secret in ("跳过的内容","不发送的台词","不发送的剧本","旧记录","未选镜头","b"*16):
            self.assertNotIn(secret,data)
        self.assertEqual(set(self.payload),{"fps","shots","actors","notes"})
    def test_unknown_intent_preserved_next_to_adjustment(self):
        out,_,meta=self.batch([row(decision="outside"),row(1,decision="exact")],
                    note("换衣服"),note("机位再高一点",1))
        self.assertEqual([n["status"] for n in out["notes"]],["pending","applied"])
        self.assertEqual(set(out['shots']),{'1'})
        self.assertEqual(meta['pending'],1)
    def test_bad_or_repeated_binding_fails_closed(self):
        for rows in ([row(),row()],[row(1)],[],[dict(row(),cmd='?')],[row(True)],[row(-1)]):
            with self.subTest(rows=rows),self.assertRaises(ValueError):
                self.batch(rows,note("改成环绕运镜"))
    def test_bad_numbers_or_subject_never_apply(self):
        for command,op in [("环绕",row(v=600)),("环绕",row(v=float('nan'))),
                           ("换成轻轻环绕",row(v=True)),("改变构图",row(kind="file")),
                           ("平缓地靠近裁判",row(kind="compose",who=0,v=.5)),
                           ("推到他的脸",row(kind="push",who=1,v=.755)),
                           ("缓缓冲近90厘米停下来",row(kind="glide",v=.3)),
                           ("只想以44mm拍完",row(kind="lens",v=110)),
                           ("从这里开始，改成环绕运镜",row(scope="all")),
                           ("改成顺时针环绕运镜",row(v=40)),("改成环绕运镜",row(scope="frame"))]:
            with self.subTest(command=command,op=op):
                out,spec,meta=self.batch([op],note(command))
                self.assertEqual(out['shots'],{})
                self.assertIsNone(spec)
                self.assertEqual(meta['pending'],1)
    def test_local_never_calls_gpt_even_if_unresolved(self):
        for mode in ('rules','auto'):
            out,_,batch=self.batch([],note("改成环绕运镜"),note("48mm",1),agent=mode)
            self.assertEqual([n['status'] for n in out['notes']],['pending','applied'])
            self.assertEqual(batch['processor'],'local')
    def test_partial_glide_respects_relative_frame(self):
        out,_,_=self.batch([row(kind='glide',scope='from',v=.4)],note("从这里开始，缓慢推进",1,10))
        ks=out['shots']['1']['keys']
        self.assertEqual([k['position'][1] for k in ks[:11]],[-5]*11)
        self.assertAlmostEqual(ks[-1]['position'][1],-4.6)
        self.assertGreater(ks[18]['position'][1],-5)
    def test_measured_push_and_gentle_motion(self):
        out,_,_=self.batch([row(kind='dolly',v=-4)],note("推进二十厘米"))
        self.assertEqual(self.payload["notes"][0]["exact"][0]["value"],.2)
        self.assertAlmostEqual(out['shots']['0']['keys'][0]['position'][1],-4.8)
        for v in (-.3,.2):
            out,_,meta=self.batch([row(kind="glide",v=v)],note("缓慢推进三十厘米"))
            self.assertNotIn("exact",self.payload["notes"][0])
            self.assertEqual(meta['pending'],1)
            self.assertFalse(out['shots'])
        out,_,_=self.batch([row(kind="glide",v=.3)],note("缓慢推进三十厘米"))
        self.assertAlmostEqual(out['shots']['0']['keys'][-1]['position'][1],-4.7)
    def test_geometry_review_still_runs(self):
        out,_,batch=self.batch([row(kind='lens',v=128)],note("收紧一点构图，让人物更大",1))
        self.assertFalse(out['shots'])
        self.assertEqual(batch['applied'],0)
    def test_invalid_model_response_does_not_fall_back(self):
        draft=state(note('机位再高一点'))
        copy_before=copy.deepcopy(draft)
        with patch.object(g,'invoke',side_effect=ValueError(g.NO_LOGIN)),self.assertRaises(ValueError):
            plan_batch(self.take,draft,SimpleNamespace(agent='gpt'),lambda _:None)
        self.assertEqual(draft,copy_before)

class Connection(unittest.TestCase):
    def test_unavailable_or_key_only(self):
        with patch.object(g,"cli_path",return_value=None),patch.object(g,"run") as run:
            self.assertEqual(g.availability(),"missing")
            with self.assertRaises(ValueError):g.invoke({"notes":[]})
            run.assert_not_called()
        key=SimpleNamespace(stdout=b"",stderr=b"Logged in using an API key - key-never-shown",returncode=0)
        with patch.object(g,"cli_path",return_value=Path('codex')),patch.object(g,"run",return_value=key) as run:
            self.assertEqual(g.availability(),"signin")
            with self.assertRaisesRegex(ValueError,"ChatGPT") as err:g.invoke({"notes":[]})
            self.assertNotIn("key-never-shown",str(err.exception))
            self.assertEqual([c.args[1] for c in run.call_args_list],[['login','status']]*2)
    def test_isolated_transport(self):
        login=SimpleNamespace(stdout=b"",stderr=b"Logged in using ChatGPT",returncode=0)
        msg={"type":"item.completed","item":{"type":"agent_message","text":json.dumps({"plans":[row()]})}}
        ok=SimpleNamespace(stdout=(json.dumps(msg)+'\n{"type":"turn.completed"}\n').encode(),stderr=b'',returncode=0)
        with patch.object(g,"cli_path",return_value=Path("codex")),patch.object(subprocess,"run",side_effect=[login,ok]) as sub,patch.dict(os.environ,{'CODEX_API_KEY':'never','OPENAI_API_KEY':'never','CODEX_THREAD_ID':'never'}):
            self.assertEqual(g.invoke({"notes":["自由描述"]}),{"plans":[row()]})
            args=sub.call_args.args[0]
            kw=sub.call_args.kwargs
            self.assertFalse(kw["shell"])
            self.assertEqual(args[args.index("--sandbox")+1],"read-only")
            for option in ("--ignore-user-config","--ephemeral","--no-subagents","--output-schema","shell_tool","hooks","apps"):
                self.assertIn(option,args)
            self.assertNotIn("自由描述"," ".join(args))
            self.assertIn("自由描述",kw['input'].decode())
            self.assertFalse(set(kw["env"])&{'OPENAI_API_KEY','CODEX_API_KEY','CODEX_THREAD_ID'})
            self.assertFalse(Path(kw["cwd"]).exists())
    def test_no_bad_response_or_cli_text_exposed(self):
        for code,output in [(0,b'not json'),(0,b'{"type":"turn.failed"}'),(1,b'429 quota'),(1,b'unknown feature')]:
            with self.assertRaises(ValueError) as err:
                g.extract(SimpleNamespace(stdout=output,stderr=b"test-private-content",returncode=code))
            self.assertNotIn("test-private-content",str(err.exception))
    def test_timeout(self):
        with patch.object(g,"cli_path",return_value=Path("codex")),patch.object(g,"login",return_value=True),patch.object(g,"run",side_effect=subprocess.TimeoutExpired('codex',90)):
            with self.assertRaisesRegex(ValueError,"超时"):g.invoke({"notes":[]})


class Preference(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path=Path(temp.name).resolve()
        self.opts=SimpleNamespace(agent="auto",cache_dir=self.path)
        self.groups={"a":SimpleNamespace(first=SimpleNamespace(project=self.path/'scene'))}
        check=patch.object(g,'availability',return_value='ready')
        self.available=check.start()
        self.addCleanup(check.stop)
    def make(self):
        return modes.Modes(self.opts,self.groups)
    def test_default_no_traffic_explicit_local_remembered(self):
        with patch.object(g,'invoke') as send,patch.object(modes.language,'install') as install:
            v=self.make()
            self.assertEqual(v.choice,'gpt')
            for body in ({'processor':'gpt'},{'processor':'gpt','sendToGPT':'yes'},{'processor':'invalid'}):
                with self.assertRaises(ValueError):v.processor(body)
            self.assertNotEqual(v.processor({}),'gpt')
            self.assertEqual(v.processor(dict(processor='gpt',sendToGPT=True)),'gpt')
            v.select('local')
            self.assertEqual(v.processor(dict(processor='local',sendToGPT=False)),'rules')
            with self.assertRaises(ValueError):v.processor(dict(processor='gpt',sendToGPT=True))
            fresh=self.make()
            self.assertEqual(fresh.choice,'local')
            fresh.select('gpt')
            self.assertEqual(self.make().choice,'gpt')
            install.assert_not_called();send.assert_not_called()
    def test_other_projects_do_not_inherit_choice(self):
        self.make().select("local")
        self.groups["a"].first.project=self.path/"different"
        self.assertEqual(self.make().choice,'gpt')
    def test_requires_explicit_model_opt_in(self):
        v=self.make()
        with patch.object(modes.language,'install') as install:
            with self.assertRaises(ValueError):v.start(modes.CONSENT,None)
            v.select('local')
            with self.assertRaises(ValueError):v.start('anything',None)
            install.assert_not_called()
    def test_offline_policy(self):
        for mode in ('rules','offline'):
            self.opts.agent=mode
            v=self.make()
            self.assertEqual(v.info()['mode'],'local')
            with self.assertRaises(ValueError):v.select('gpt')
            with self.assertRaises(ValueError):v.processor({"processor":"gpt","sendToGPT":True})
        self.available.assert_not_called()
    def test_download_lock_shared_by_setup_and_desk(self):
        import director
        with modes.download_lock(self.path,director.acquire):
            with self.assertRaisesRegex(ValueError,'正在配置'):
                with modes.download_lock(self.path,director.acquire):self.fail('second installer')
        with modes.download_lock(self.path,director.acquire):pass
    def test_unsupported_mac_uses_rules_without_download(self):
        with patch.object(modes.language.sys,'platform','darwin'),patch.object(modes.language.platform,'machine',return_value='x86_64'):
            v=self.make()
            v.select('local')
            self.assertFalse(v.info()['download'])
            self.assertEqual(v.processor(dict(processor='local')),'rules')
            with self.assertRaises(ValueError):v.start(modes.CONSENT,None)


if __name__=="__main__":
    unittest.main()
