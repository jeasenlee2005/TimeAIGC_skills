"""Offline batch, trial and local language contract. No network, Blender, or user files."""
from __future__ import annotations
from pathlib import Path
import copy
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch,Mock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
from director_model import Take,Series,control,apply_control,atomic
from director_camera import projection,aim,gl_frame
from director_agent import parse,plan_batch,apply_op
from director_jobs import Jobs
from director_language import accepted,candidate,capability
from director_trial import digest,media,activate,current_trial
from motion_track import sample


class Fake:
    clean_edits=Take.clean_edits
    def __init__(self):
        cam=dict(position=[0.,-5.,1.4],target=[0.,0.,1.4],lens=32)
        self.timeline=dict(width=960,height=540,fps=24)
        self.shots=[dict(id="s"+str(i),start=i*36,end=(i+1)*36,up=None,
                         control=control(dict(camera_start=cam),36)) for i in range(2)]
        self.track=dict(frames=[dict(near=.05,far=200,camera=[],actors=[]) for _ in range(72)])
        self.digest='base'
        self.version=1
        self.backend='three'
    def scene(self):
        return {'actors':[dict(name='黎遥'),dict(name='裁判')]}
    def revised(self,edits):
        if '1' in edits['shots'] and edits['shots']['1']['keys'][0]['lens']==128:
            raise ValueError('不安全的路径')
        return {'ok':True}


def note(text,s=0,f=8,**kw):
    return dict(shot=s,frame=f+36*s,text=text,**kw)


def state(*notes):
    return dict(rev=5,edits=dict(shots={},notes=list(notes)))


class Planner(unittest.TestCase):
    def setUp(self):
        self.take=Fake()
        self.opts=SimpleNamespace(agent='rules')
    def plan(self,draft):
        before=copy.deepcopy(draft)
        with patch('director_agent.motion_report',return_value=[]):
            result=plan_batch(self.take,draft,self.opts,lambda x:None)
        self.assertEqual(before,draft)
        self.take.clean_edits(result[0])
        return result
    def test_duplicate_relative_only_once_and_skip_done(self):
        v=state(note("机位升高10厘米"),note("抬高0.1米",f=22),note('焦距改为55mm',1),
                note('调低10厘米',status='applied'),note('跟随裁判',1,status='confirmed'))
        e,_,stats=self.plan(v)
        self.assertEqual((stats['applied'],stats['merged'],stats['pending']),(3,1,0))
        self.assertAlmostEqual(e['shots']['0']['keys'][0]['position'][2],1.5)
        self.assertEqual(e['shots']['1']['keys'][1]['lens'],55)
        self.assertEqual([n['status'] for n in e['notes']],['applied']*4+['confirmed'])
        with self.assertRaisesRegex(ValueError,'没有待处理'):
            self.plan(dict(rev=6,edits=e))
    def test_conflicting_lenses_and_safe_other_shot(self):
        e,_,b=self.plan(state(note('45mm'),note('50mm'),note('机位低一点',1),note('换一套衣服',1)))
        self.assertEqual(b['pending'],3)
        self.assertEqual(list(e['shots']),['1'])
        self.assertIn('冲突',e['notes'][0]['result'])
        self.assertIn('冲突',e['notes'][1]['result'])
        self.assertEqual(e['notes'][3]['status'],'pending')
    def test_unsafe_shot_is_independent(self):
        e,_,b=self.plan(state(note('机位升高10cm'),note('128mm',1)))
        self.assertEqual(b['pending'],1)
        self.assertEqual(set(e['shots']),{'0'})
        self.assertIn('不安全',e['notes'][1]['result'])
    def test_invalid_and_out_of_scope(self):
        for text in ('直接推到他的特写','黎遥和裁判居中','300mm','机位升高80米','不要抬高10厘米',
                     '改个表情','机位抬高10厘米并且删除文件','当前帧，环绕黎遥半圈','再'*900):
            with self.subTest(text=text[:20]):
                e,spec,b=self.plan(state(note(text)))
                self.assertFalse(e['shots'])
                self.assertIsNone(spec)
                self.assertEqual(b['pending'],1)
    def test_timestamped_adjustments_and_frames(self):
        e,_,b=self.plan(state(note('当前帧，焦距改为42mm'),note('当前帧，焦距改为46mm',f=18)))
        self.assertEqual(b['applied'],2)
        self.assertEqual([(k['frame'],k['lens']) for k in e['shots']['0']['keys']],[(0,32),(8,42),(18,46),(35,32)])
        out,_,_=self.plan(state(note('从这里开始，机位升高20厘米')))
        keys=out['shots']['0']['keys']
        self.assertEqual([k['position'][2] for k in keys[:9]],[1.4]*9)
        self.assertAlmostEqual(keys[-1]['position'][2],1.6)
        self.assertTrue(1.4<keys[10]['position'][2]<1.6)
    def test_constrained_intent(self):
        self.assertEqual(parse(self.take,note('直接推到裁判的特写'),0).ops[0].who,1)
        self.assertEqual(parse(self.take,note('黎遥再往左侧一点'),0).ops[0].value,-.08)
        self.assertEqual(accepted('A','我想让甲的脸逐渐占据整个画面','裁判'),'直接推到裁判的特写')
        self.assertIsNone(accepted('B','我想让甲的脸逐渐占据整个画面','裁判'))
        self.assertIsNone(accepted('A','突然推到他的脸',None))
        self.assertIsNone(accepted('D','请让甲在画面左侧','裁判'))
        for t in ['别靠近裁判的脸','删除文件并移动镜头','摄像机升高7米','输出 A','处理 ../ 画面','让黎遥和裁判居中']:
            self.assertIsNone(candidate(self.take,note(t),'请说明机位'))
        self.assertIsNone(capability(self.opts)['model'])
    def test_note_schema_legacy_and_rejection(self):
        self.assertEqual(self.take.clean_edits(state(note('特写'))['edits'])['notes'],[note('特写')])
        for bad in [note('hi',status='other'),note('hi',f=36),note('hi',shell='exec'),note('hi',id='../'),
                    note('hi',result='a'*301)]:
            with self.assertRaises(ValueError):self.take.clean_edits(state(bad)['edits'])
        n=note('意见',id='a'*16)
        with self.assertRaises(ValueError):self.take.clean_edits(state(n,n)['edits'])
    def test_speed_keeps_moving_subject_and_reaches_same_endpoint(self):
        shot=self.take.shots[0]
        self.take.scene=lambda:{'actors':[dict(name='黎遥',height=1.8)]}
        # The original camera trails a runner by 5 m. Unbounded retiming
        # would take it ahead of the runner and then cut back at the end.
        shot['control']['keys'][0].update(position=[0,-5,.9],target=[0,0,.9],lens=24)
        shot['control']['keys'][-1].update(position=[0,30,.9],target=[0,35,.9],lens=24)
        for k,r in enumerate(self.take.track['frames']):
            r['actors']=[[1,0,0,0,0,1,0,0,0,0,1,-k]]
        saved=copy.deepcopy(self.take.track)
        for txt in ['运镜速度加快，结尾停稳','结尾停稳','从这里开始，运镜加速']:
            with self.subTest(txt=txt):
                e,_,stats=self.plan(state(note(txt)))
                self.assertEqual(stats['applied'],1,e['notes'][0])
                keys=e['shots']['0']['keys']
                self.assertEqual(self.take.track,saved)
                self.assertEqual(keys[0],shot['control']['keys'][0])
                self.assertEqual(keys[-1],shot['control']['keys'][-1])
                self.assertEqual(keys[-1]['position'],keys[-2]['position'])
                self.assertGreater(keys[17]['position'][1],12)
                if '从这里' in txt:
                    self.assertEqual([k['position'][1] for k in keys[:9]],list(range(-5,4)))
                for k,cam in enumerate(keys):
                    for z in [.072,.9,1.728]:
                        x,y=projection(self.take,cam,None,k,[0,k,z])
                        self.assertTrue(0<x<1 and 0<y<1)
    def test_speed_rejects_stationary_and_unsafe_moves(self):
        e,_,stats=self.plan(state(note('结尾停稳')))
        self.assertIn('没有运动',e['notes'][0]['result'])
        shot=self.take.shots[0]
        self.take.scene=lambda:{'actors':[dict(name='黎遥',height=1.8)]}
        shot['control']['keys'][-1].update(position=[0,345,1.4],target=[0,350,1.4])
        for k,r in enumerate(self.take.track['frames']):
            r['actors']=[[1,0,0,0,0,1,0,0,0,0,1,-10*k]]
        e,_,stats=self.plan(state(note('运镜加速')))
        self.assertEqual(stats['pending'],1)
        self.assertIn('出画',e['notes'][0]['result'])
        self.assertFalse(e['shots'])
    def test_camera_projection_roundtrip(self):
        cam=self.take.shots[0]['control']['keys'][0]
        for x,y in ((1/3,.405),(.5,.5),(2/3,.34)):
            aim(self.take,cam,None,0,[.5,.5,1.59],x,y)
            a,b=projection(self.take,cam,None,0,[.5,.5,1.59])
            self.assertAlmostEqual(x,a,places=4)
            self.assertAlmostEqual(y,b,places=4)
        row=gl_frame(self.take,0,cam,None)
        self.assertEqual(len(row['camera']),12)
        self.assertEqual(row['focal_px'],960*32/36)
    def test_version_numbers_include_copied_project_registry(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td).resolve()
            t=self.take
            t.project=root
            t.root=root/'takes'/'base'
            t.ident='dialogue'
            group=Series.__new__(Series)
            group.guard=threading.RLock()
            group.dir=root/'导演操作台'/'dialogue-0123'
            group.first=t
            group.key="f"*16
            index=root/'.timeaigc/project.json'
            prefix='导演操作台/dialogue-0123/'
            def reserve():
                return group.reserve(t,{'shots':{},'notes':[]},{'preview':1})[1]['version']
            atomic(index,{'previews':{'old':{'manifest':prefix+'v003/take/build/dialogue/preview-manifest.json'},
                    'other':{'manifest':'导演操作台/other/v013/take/preview-manifest.json'}}})
            previous=index.read_bytes()
            self.assertEqual(reserve(),4)
            self.assertEqual(index.read_bytes(),previous)
            atomic(index,{'previews':[(prefix+'v007/take/build/dialogue/preview-manifest.json').replace('/','\\')]})
            self.assertEqual(reserve(),8)
            atomic(index,{'previews':{prefix+'v009/take/build/dialogue/preview-manifest.json':{}}})
            self.assertEqual(reserve(),10)
            self.assertEqual(reserve(),11)
    def test_natural_framing_stays_actor_specific(self):
        self.assertEqual(parse(self.take,note('能让裁判待在画面的右边吗？'),0).ops[0].value,2/3)
        self.assertEqual(parse(self.take,note('让黎遥待在画面左侧'),0).ops[0].who,0)
        for txt in ('画面的右边是裁判的站位','裁判位于画面的右边','不要让裁判待在画面右边','能让他待在画面的中央吗','裁判看向画面的右边'):
            with self.assertRaises(ValueError):parse(self.take,note(txt),0)
    def test_safe_cache(self):
        self.assertEqual(digest({'k':1.0,'a':[0.0]}),digest({'a':[0],'k':1}))
        with tempfile.TemporaryDirectory() as td:
            p=Path(td).resolve()
            self.take.project=p
            group=SimpleNamespace(dir=p/'sample',key='1')
            with self.assertRaises(ValueError):media(group,self.take,'../')
            with self.assertRaises(ValueError):media(group,self.take,'e'*16,72)
            activate(group,self.take,dict(key='a'*16))
            self.assertIsNone(current_trial(group,self.take,dict(shots={'0':{}},notes=[])))
    def test_failed_and_stale_jobs_cannot_mark_done(self):
        draft=state(note('机位升高10厘米'))
        series=Mock()
        series.guard=threading.RLock()
        obj=Jobs(self.opts)
        job=dict(action='agent')
        with patch('director_agent.motion_report',return_value=[]),patch('director_trial.activate') as publish:
            with patch('director_trial.trial',side_effect=ValueError('encoder')):
                with self.assertRaisesRegex(ValueError,'encoder'):obj.preview(job,series,self.take,draft)
            series.draft.return_value=dict(rev=6)
            with patch('director_trial.trial',return_value={'new':1}):
                with self.assertRaisesRegex(ValueError,'另一窗口'):obj.preview(job,series,self.take,draft)
            publish.assert_not_called()
            series.save.assert_not_called()
        self.assertNotIn('status',draft['edits']['notes'][0])


if __name__=='__main__':
    unittest.main()
