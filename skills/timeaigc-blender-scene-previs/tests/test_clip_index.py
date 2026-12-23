"""Portable clip retrieval regression tests. All media and manifests live in a private temp directory."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import shutil
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))

from clip_index import (INDEX, PROJECT, after_render, build, default_take, frames_for, known_projects,
                        local, read, refresh, resolve_project, sha, versions_for)
from clip_open import select_take, target_frame
from clip_search import find
from clip_gallery import public
from director_model import atomic, series_key


class IndexTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base/"工作 样本"
        self.cache = self.base/"cache"
        self.doc = dict(project_id="light-station", documents=dict(segments=["片段.md"]), previews={})
        atomic(self.root/PROJECT, self.doc)
        self.table = ("# 《雪站》故事分段｜状态：已确认\n"
                      "| 片段 | 全片时间 | 时长 | 叙事任务 |\n|---|---|---|---|\n"
                      "| 01 遇见 | 00:00–00:15 | 15 秒 | 玖玖在站台等车 |\n"
                      "| 02 告别 | 00:15–00:30 | 15 秒 | 小白把车票交给玖玖 |\n"
                      "| 03 进山 | 00:30–00:45 | 15 秒 | 小白独自走进树林 |\n")
        (self.root/"片段.md").write_text(self.table, "utf8")
        self.add("segment01", ["玖玖站在车站。", "玖玖等待列车。"])
        self.add("segment02", ["小白打开皮箱。", "小白把车票交给玖玖。"])
        self.add("extra", ["小白打开皮箱。"], parent="segment02")

    def add(self, clip, lines, parent=None, version="v001"):
        p = self.root/clip/version
        p.mkdir(parents=True)
        (p/"clean.mp4").write_bytes(b"not a real video")
        shots = [dict(id=f"S{i+1:02d}", start_frame=i*36, end_frame=i*36+36,
                      summary=line, dialogue="一路平安。" if "车票" in line else "", source_text=line)
                 for i,line in enumerate(lines)]
        atomic(p/"timeline-v2.json", dict(project_id=self.doc["project_id"], fps=24,
                                          frame_count=len(lines)*36, shots=shots))
        manifest = p/"preview-manifest.json"
        atomic(manifest, dict(kind="previs", status="ready", clip_id=clip, fps=24, frame_count=len(lines)*36,
                              files=dict(video={"path":(p/"clean.mp4").relative_to(self.root).as_posix(),
                                                "sha256":sha(p/"clean.mp4")})))
        row = self.doc["previews"].setdefault(clip,dict(versions={},status="ready"))
        row["versions"][version] = manifest.relative_to(self.root).as_posix()
        row.update(active_version=version, parent_clip_id=parent)
        atomic(self.root/PROJECT, self.doc)
        return p

    def test_specific_number_and_plans(self):
        data = build(self.root)
        self.assertEqual(data["name"], "雪站")
        self.assertEqual(len(data["clips"]), 4)
        for token in ["第二个片段","片段02","02","第２段","segment02","打开《雪站》第2段"]:
            state,hits = find(data,token)
            self.assertEqual((state,hits[0]["clip"]),("found","segment02"))
        self.assertEqual(find(data,"第三段")[1][0]["status"],"planned")
        self.assertEqual(find(data,"第九段"),("not_found",[]))
        self.assertEqual(find(data,"V02")[0],"not_found")
        self.assertEqual(find(data,"S02")[0],"not_found")

    def test_retrieval_and_evidence(self):
        data = build(self.root)
        for query in ["小白把车票交给玖玖","一路平安"]:
            state,rows = find(data,query)
            self.assertEqual((state,rows[0]["hit"]["shot"],rows[0]["hit"]["frame"]),("found","S02",36))
        self.assertEqual(find(data,"玖玖")[0],"ambiguous")
        self.assertEqual(find(data,"飞船降落")[0],"not_found")
        self.assertEqual(find(data,"extra")[1][0]["partial"],"segment02")
        self.assertEqual(find(data,"小白打开皮箱")[1][0]["clip"],"segment02")
        self.assertEqual(find(data,"")[0],"need_query")

    def test_unconfirmed_text_is_not_an_inventory(self):
        (self.root/"片段.md").write_text(self.table.replace("已确认","待确认"), "utf8")
        data = build(self.root)
        self.assertEqual(len(data["clips"]),3)
        self.assertEqual(find(data,"第三段")[0],"not_found")

    def test_active_version_is_not_the_largest_number(self):
        self.add("segment01",["另一段记录"],version="v999")
        self.doc["previews"]["segment01"]["active_version"]="v001"
        atomic(self.root/PROJECT,self.doc)
        row = build(self.root)["clips"][0]
        self.assertEqual(default_take(row)["source_version"],"v001")
        alternate = next(t for t in row["takes"] if t["source_version"]=="v999")
        self.assertEqual(select_take(row,alternate["key"])[0],alternate)
        with self.assertRaises(ValueError):
            select_take(row,version=2)
        with self.assertRaises(ValueError):
            select_take(row,"unregistered")

    def test_corrupt_index_rebuilds_and_cannot_direct_search(self):
        project = self.root/PROJECT
        before = sha(project)
        data = refresh(self.root,self.cache,persist=False)
        self.assertFalse((self.root/INDEX).exists())
        self.assertFalse(self.cache.exists())
        (self.root/INDEX).write_text('{"stale":',encoding="utf8")
        refreshed=refresh(self.root,self.cache)
        self.assertEqual(read(self.root/INDEX),data)
        self.assertEqual(refreshed,data)
        self.assertEqual(before,sha(project))
        self.assertNotIn("http://", (self.root/INDEX).read_text("utf8"))
        self.assertNotIn("一路平安",str(known_projects(self.cache)))
        mtime=(self.root/INDEX).stat().st_mtime_ns
        refresh(self.root,self.cache)
        self.assertEqual(mtime,(self.root/INDEX).stat().st_mtime_ns)

    def test_known_name_move_and_collision(self):
        refresh(self.root,self.cache)
        self.assertEqual(resolve_project(self.cache,name="雪站")[0],self.root)
        clone=self.base/"第二个工程"
        shutil.copytree(self.root,clone)
        refresh(clone,self.cache)
        root,choices=resolve_project(self.cache,name="雪站")
        self.assertIsNone(root)
        self.assertEqual(len(choices),2)
        self.assertEqual(resolve_project(self.cache,requested=clone)[0],clone)
        (self.root/PROJECT).unlink()
        self.assertEqual(resolve_project(self.cache,name="雪站")[0],clone)
        atomic(self.root/PROJECT,{**self.doc,"project_id":"unrelated"})
        self.assertEqual(len(known_projects(self.cache)),1)

    def test_missing_data_does_not_damage_other_clips(self):
        (self.root/"segment01/v001/clean.mp4").unlink()
        atomic(self.root/"qa/preview-manifest.json",dict(status="ready"))
        data=build(self.root)
        self.assertEqual(len(data["issues"]),1)
        self.assertEqual(data["clips"][0]["status"],"missing")
        self.assertEqual(find(data,"02")[1][0]["status"],"watch")
        self.assertEqual(len(data["clips"]),4)

    def test_paths_and_foreign_timeline(self):
        for path in ("../outside","/tmp/movie","D:/film","\\\\host\\file","clip.mp4:stream","a\\..\\b"):
            with self.assertRaises(ValueError):local(self.root,path)
        f=self.root/"segment02/v001/timeline-v2.json"
        atomic(f,{**read(f),"project_id":"other"})
        self.assertEqual(find(build(self.root),"02")[1][0]["status"],"missing")

    def test_registered_list_no_qa_or_director_duplicates(self):
        folder=self.root/"segment01/v001"
        m=folder/"preview-manifest.json"
        atomic(m,dict(kind="previs",status="local-verified",fps=24,frame_count=72,
                      files=dict(clean_video=dict(path="clean.mp4",sha256=sha(folder/"clean.mp4"))),
                      clip_id="segment01",project_id="light-station"))
        record=dict(manifest=m.relative_to(self.root).as_posix(),manifest_sha256=sha(m))
        atomic(self.root/PROJECT,{**self.doc,"previews":[record,record,
            dict(manifest="导演操作台/anything/v002/take/build/segment01/preview-manifest.json")]})
        data=build(self.root)
        self.assertEqual(data["issues"],[])
        self.assertEqual(len(data["clips"][0]["takes"]),1)
        self.assertEqual(data["clips"][0]["status"],"watch")
        atomic(m,{**read(m),"unbound":True})
        self.assertIn("已改变",build(self.root)["issues"][0]["issue"])

    def test_versions_require_ready_and_original_source(self):
        ident="segment01"
        base="takes/segment01/v001/build/segment01"
        digest="a"*64
        key=series_key(base,"project",ident,digest,"b"*64)
        expected=hashlib.sha256(json.dumps([base,"project",ident,digest,"b"*64]).encode()).hexdigest()[:16]
        self.assertEqual(key,expected)
        folder=self.root/"导演操作台"/(ident+"-"+key)
        atomic(folder/"draft-v001.json",dict(series=key,version=1,source=digest,rev=7,saved="time",
                                              edits=dict(shots={"1":{}},notes=[{"text":"private"}])))
        for n in (2,3,4,5):
            version=folder/f"v{n:03d}"
            out=version/"take"/"build"/ident
            atomic(out/"input-spec.json",{"a":"b"})
            (out/"clean.mp4").write_bytes(b"new")
            atomic(out/"preview-manifest.json",dict(status="local-verified",files=dict(clean_video=dict(
                   path="clean.mp4",sha256=sha(out/"clean.mp4")))))
            atomic(version/"director.json",dict(clip=ident,schema="timeaigc-director/v1",version=n,parent=1,
                series=key,base=base,state={2:"rendering",3:"failed"}.get(n,"ready"),
                spec_sha256=sha(out/"input-spec.json"),source=digest if n!=5 else "bad"))
        draft=folder/"draft-v001.json"
        before=sha(draft)
        versions,issues=versions_for(self.root,base,ident,key,{},digest)
        self.assertEqual([v["version"] for v in versions],[1,4])
        self.assertEqual((versions[0]["changed"],versions[0]["notes"],versions[0]["rev"]),(1,1,7))
        self.assertEqual(len(issues),1)
        self.assertNotIn("private",str(versions))
        self.assertEqual(sha(draft),before)

    def test_selection_thumbnail_and_shot_boundaries(self):
        row=build(self.root)["clips"][1]
        t=default_take(row)
        self.assertEqual(target_frame(t,shot="2"),36)
        self.assertEqual(target_frame(t,shot="s02"),36)
        self.assertEqual(target_frame(t,frame=0,hint={"frame":21}),0)
        with self.assertRaises(ValueError):target_frame(t,frame=72)
        with self.assertRaises(ValueError):target_frame(t,shot="S09")
        self.assertNotIn("source_text",str(public(row)))
        for n in range(1,60):
            frames=frames_for([dict(start=i*10,end=i*10+10) for i in range(n)],10*n)
            self.assertEqual(len(set(frames)),3)
            self.assertTrue(0<=frames[0]<frames[-1]<10*n)
        self.assertEqual(frames_for([],1),[0])

    def test_unavailable_index_is_nonfatal(self):
        with mock.patch("clip_index.write_changed",side_effect=OSError("read only")):
            result=after_render(self.root,self.cache)
        self.assertTrue(result["warnings"])
        self.assertEqual(result["clips"],4)


if __name__=="__main__":
    unittest.main()
