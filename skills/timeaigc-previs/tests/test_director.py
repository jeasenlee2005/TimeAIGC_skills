"""Local v2.3 director desk invariants. No Blender, external network, or user project required."""
import copy
import hashlib
import http.client
import json
import math
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL/"scripts"))
from director import LocalDesk, STATIC
from director_jobs import Jobs, demo_takes, split_path
from director_model import (Take, Series, actor_height, apply_control, atomic, control, find_folder,
                            motion_report, regular, stable_up, validate_control)
from motion_track import sample


def cam(x=0):
    return {"position":[x, -2, 1.5], "target":[0, 0, 1.2], "lens":32}


def shot(name="a", x=0):
    return {"id":name, "camera_start":cam(x), "start":0, "end":2}


class Controls(unittest.TestCase):
    def test_static_endpoints_independent(self):
        a = shot()
        c = control(a, 30)
        c["keys"][0]["position"][0] += 2
        self.assertEqual(c["keys"][1]["position"][0], 0)
        self.assertEqual(a["camera_start"], cam())

    def test_linear_and_smooth_keep_endpoints(self):
        a = shot()
        a["camera_end"] = cam(2)
        for style in ["linear", "smooth"]:
            a["camera_interpolation"] = style
            c = control(a, 14)
            validate_control(c, 14)
            b = copy.deepcopy(a)
            apply_control(b, c)
            self.assertEqual([sample(a, i, 14) for i in range(14)], [sample(b, i, 14) for i in range(14)])

    def test_curved_keys_round_trip(self):
        a = shot()
        a["camera_keys"] = [dict(frame=f, **cam(x)) for f, x in ((0,0),(4,2),(11,1),(14,0))]
        a["camera_interpolation"] = "smooth"
        c = control(a, 15)
        validate_control(c, 15)
        b = shot()
        apply_control(b, c)
        self.assertEqual([sample(a, i, 15) for i in range(15)], [sample(b, i, 15) for i in range(15)])

    def test_cannot_insert_fields_or_unbounded_values(self):
        for key, value in (("lens", 9), ("lens", 202), ("position", [0,0,math.inf]), ("roll_degrees", math.nan),
                           ("target", [0, True, 0]), ("frame", 1), ("frame", False), ("actors", [])):
            c = control(shot(), 2)
            c["keys"][0][key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                validate_control(c, 2)

    def test_explicit_no_middle_and_no_unsorted(self):
        c = control(shot(), 3)
        c["keys"].insert(1, {**c["keys"][0], "frame":1})
        with self.assertRaises(ValueError):
            validate_control(c, 3)
        c["explicit"] = True
        validate_control(c, 3)
        c["keys"][1]["frame"] = 0
        with self.assertRaises(ValueError):
            validate_control(c, 3)

    def test_single_frame_endpoint(self):
        c = control(shot(), 1)
        validate_control(c, 1)
        self.assertEqual(len(c["keys"]), 1)
        c["explicit"] = True
        with self.assertRaises(ValueError):
            validate_control(c, 1)

    def test_vertical_uses_unrolled_reference(self):
        a = shot()
        a["camera_start"].update(position=[0,0,7], target=[0,0,0], roll_degrees=90)
        row = {"camera":[0,1,0,0,0,0,1,7,1,0,0,0]}
        result = stable_up(a, control(a, 3), row)
        self.assertLess(math.dist(result, [0,1,0]), 1e-7)
        self.assertIsNone(stable_up(shot(), control(shot(), 3), row))

    def test_cut_is_not_a_jump(self):
        base = {"id":"c", "shots":[shot(), shot("b", 50)]}
        take = SimpleNamespace(ident="c", clip=base, shots=[dict(start=0,end=2),dict(start=2,end=4)])
        output = {"clips":[copy.deepcopy(base)]}
        self.assertEqual(motion_report(take, output, [0,1]), [])
        output["clips"][0]["shots"][1]["camera_end"] = cam(2)
        hint = motion_report(take, output, [1])[0]
        self.assertEqual((hint["frame"], hint["shot"]), (3,1))

    def test_non_human_subject_measurements(self):
        self.assertEqual(actor_height({"measurements_m":{"head_top_height":1.2,"shoulder_height":.91}}), 1.2)
        self.assertEqual(actor_height({"measurements_m":{"body_height":2.8}}), 2.8)
        self.assertEqual(actor_height({"height_m":1.6}), 1.6)
        with self.assertRaises(ValueError):
            actor_height({})


class DraftCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="director test ")
        self.addCleanup(tmp.cleanup)
        self.p = Path(tmp.name).resolve()
        self.take = t = Take.__new__(Take)
        t.version = 1
        t.digest = "a"*64
        t.ident = "clip"
        t.project = self.p
        t.root = self.p/"takes"/"source"
        t.backend = "three"
        t.shots = [{"id":"a", "start":0, "end":6, "control":control(shot(), 6)},
                   {"id":"b", "start":6, "end":10, "control":control(shot("b"), 4)}]
        self.g = g = Series.__new__(Series)
        g.first = t
        g.key = "a"*16
        g.takes = {1:t}
        g.dir = self.p/"state"
        g.guard = threading.RLock()
        self.edits = {"shots":{"1":control(shot("b", 1), 4)}, "notes":[{"shot":1, "frame":6, "text":"构图"}]}

    def test_revision_and_conflict(self):
        saved = self.g.save(self.take, 0, self.edits)
        self.assertEqual(saved["rev"], 1)
        self.assertEqual(self.g.draft(self.take), saved)
        with self.assertRaises(ValueError):
            self.g.save(self.take, 0, {"shots":{}, "notes":[]})
        self.assertEqual(self.g.draft(self.take), saved)
        self.assertEqual(self.g.save(self.take, 1, self.edits)["rev"], 1)
        self.take.digest = "b"*64
        with self.assertRaises(ValueError):
            self.g.draft(self.take)

    def test_notes_half_open_on_cuts(self):
        for f in [5,10,-1]:
            self.edits["notes"][0]["frame"] = f
            with self.assertRaises(ValueError):
                self.take.clean_edits(self.edits)

    def test_unchanged_camera_is_not_a_render(self):
        self.edits["shots"]["1"] = self.take.shots[1]["control"]
        self.assertEqual(self.take.clean_edits(self.edits)["shots"], {})
        self.g.save(self.take, 0, self.edits)
        with self.assertRaisesRegex(ValueError, "批注"):
            Jobs(SimpleNamespace()).submit("render", self.g, self.take, rev=1)

    def test_versions_immutable_and_separate(self):
        p,d = self.g.reserve(self.take, self.edits, {"v":2})
        q,e = self.g.reserve(self.take, self.edits, {"v":3})
        self.assertEqual((d["version"],e["version"]), (2,3))
        self.assertNotEqual(p,q)
        self.assertEqual(json.loads((p/"preview.json").read_text(encoding="utf8")), {"v":2})
        self.assertEqual(list(self.g.takes), [1])

    def test_deny_non_camera_fields(self):
        self.edits["path"] = "../stage"
        with self.assertRaises(ValueError):
            self.take.clean_edits(self.edits)
        del self.edits["path"]
        self.edits["shots"]["2"] = self.edits["shots"]["1"]
        with self.assertRaises(ValueError):
            self.take.clean_edits(self.edits)

    def test_local_paths(self):
        with self.assertRaises(ValueError):
            regular(self.p, self.p/".."/"other")
        with self.assertRaises(ValueError):
            split_path(self.g, self.take, -1)
        with self.assertRaises(ValueError):
            find_folder(self.p/"clip.mp4")

    def test_no_example_inside_existing_project(self):
        marker = self.p/"unrelated"
        marker.write_bytes(b"keep")
        with self.assertRaises(ValueError):
            demo_takes(SimpleNamespace(demo_dir=self.p,cache_dir=self.p.parent/"cache"))
        self.assertEqual(list(self.p.iterdir()), [marker])
        self.assertEqual(marker.read_bytes(), b"keep")

    def test_demo_profile_cross_platform(self):
        d = json.loads((SKILL/"assets/director-demo.json").read_text(encoding="utf8"))
        atomic(self.p/"profile.json", d["profile"])
        digest = hashlib.sha256((self.p/"profile.json").read_bytes()).hexdigest()
        for c in d["registry"]["characters"].values():
            self.assertEqual(c["forms"]["base"]["model"]["sha256"], digest)
        self.assertEqual(hashlib.sha256(d["story"].encode()).hexdigest(), d["registry"]["cast_inventory"]["source_sha256"])


    def test_reject_folder_redirect(self):
        # Windows directory junctions do not require the Create symbolic links privilege.
        a,b=self.p/"A", self.p/"B"
        a.mkdir()
        b.mkdir()
        dest=b/"note.json"
        dest.write_text("outside", encoding="utf-8")
        if sys.platform == "win32":
            import _winapi
            if not hasattr(_winapi, "CreateJunction"):
                self.skipTest("junction creation is unavailable")
            _winapi.CreateJunction(str(b), str(a/"shortcut"))
        else:
            (a/"shortcut").symlink_to(b, target_is_directory=True)
        self.assertTrue((a/"shortcut/note.json").is_file())
        with self.assertRaises(ValueError):
            regular(a, a/"shortcut/note.json")
        self.assertEqual(dest.read_text(encoding="utf-8"), "outside")


@unittest.skipUnless(shutil.which("node"), "Node optional, required only for camera.js parity")
class BrowserMath(unittest.TestCase):
    def js(self, code, payload=None):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            shutil.copyfile(SKILL/"assets/director/camera.js", folder/"math.mjs")
            script = "\n".join([
                'import * as cam from "./math.mjs"',
                'import assert from "node:assert/strict"',
                'import fs from "node:fs"',
                'const input=JSON.parse(fs.readFileSync("input.json","utf8"));',
                code])
            (folder/"probe.mjs").write_text(script,encoding="utf8")
            (folder/"input.json").write_text(json.dumps(payload),encoding="utf8")
            check = subprocess.run([shutil.which("node"), "probe.mjs"], cwd=folder,
                                   capture_output=True, text=True, encoding="utf8", timeout=20)
            self.assertEqual(check.returncode, 0, check.stderr[-1400:])
            return json.loads(check.stdout or "null")

    def test_arc_length_path_roundtrip(self):
        a=shot()
        a["camera_keys"]=[dict(frame=f,**cam(x)) for f,x in [(0,0),(19,2),(42,1),(63,3)]]
        a["camera_interpolation"]="smooth"
        c=control(a,64)
        initial=copy.deepcopy(c)
        result=self.js("""
        const stroke=[[0,-2],[1,-1],[1.5,0],[1,.5],[0,1],[-.5,.5]];
        assert.throws(()=>cam.strokeControl(input,[[1,2],[1,2]],120));
        const revised=cam.strokeControl(input,stroke,120);
        assert.deepEqual(revised.keys[0].position.slice(0,2),stroke[0]);
        assert.deepEqual(revised.keys.at(-1).position.slice(0,2),stroke.at(-1));
        assert.ok(revised.keys.length>input.keys.length && revised.keys.length<=input.keys.length+12);
        for (const p of input.keys){
            const q=revised.keys.find(k=>k.frame===p.frame);
            assert.equal(p.lens,q.lens);assert.equal(p.position[2],q.position[2]);
            assert.deepEqual(p.target,q.target);assert.equal(p.roll_degrees,q.roll_degrees);
        }
        console.log(JSON.stringify({input,revised,frames:Array.from({length:64},(_,i)=>cam.sample(revised,i))}));
        """,c)
        self.assertEqual(initial, result["input"])
        validate_control(result["revised"],64)
        apply_control(a,result["revised"])
        for f,row in enumerate(result["frames"]):
            s=sample(a,f,64)
            self.assertLess(math.dist(row["position"],s["position"]),1e-8)
            self.assertLess(math.dist(row["target"],s["target"]),1e-8)

    def test_point_and_tracking(self):
        self.js("""
        const k={...input,frame:0,roll_degrees:8};
        const shot={start:0,control:{keys:[structuredClone(k)]}};
        const scene={width:960,height:540,frames:[{focal_px:840,near:.03,far:300}]};
        for (const [x,y] of [[1/3,.405],[.432,.388],[.58,.61]]){
            const actor=[.3,.72,1.6];
            cam.framePoint(k,actor,x,y,scene,shot);
            const q=cam.project(scene,{...cam.basis(k),position:k.position,fx:840,near:.03,far:300},actor);
            assert.ok(q.inFrame && Math.hypot(q.x-x,q.y-y)<.00001);
            assert.deepEqual(input.position,k.position);assert.equal(input.lens,k.lens);
        }
        """,cam())

    def test_commands_and_half_open_cuts(self):
        self.js("""
        const names=[{name:"阿绫"},{name:"裁判"}];
        assert.equal(cam.command("机位再高一点",names,1).value,.2);
        assert.equal(cam.command("焦距改为 40mm",names,1).value,40);
        assert.deepEqual(cam.command("阿绫放在左三分",names,1),{op:"compose",actor:0,x:1/3});
        assert.throws(()=>cam.command("让演员挥手",names,1));
        assert.throws(()=>cam.command("焦距改为 900mm",names,1));
        const scene={shots:[{start:0,end:90},{start:90,end:180}]};
        assert.equal(cam.shotIndex(scene,89),0);assert.equal(cam.shotIndex(scene,90),1);
        assert.equal(cam.shotIndex(scene,180),-1);
        """)


class HttpContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = LocalDesk(SimpleNamespace(port=0, idle_minutes=5), {})
        cls.worker = threading.Thread(target=cls.s.serve_forever, daemon=True)
        cls.worker.start()

    @classmethod
    def tearDownClass(cls):
        cls.s.shutdown()
        cls.s.server_close()
        cls.worker.join(5)

    def fetch(self, resource, method="GET", headers=None):
        c = http.client.HTTPConnection(self.s.host, timeout=5)
        try:
            c.request(method, self.s.prefix+resource, headers=headers or {})
            res = c.getresponse()
            return res.status, res.read(), res.headers
        finally:
            c.close()

    def test_only_loopback_static_allowlist(self):
        self.assertEqual(self.s.server_address[0], "127.0.0.1")
        for name in STATIC:
            status, data, headers = self.fetch(name)
            self.assertEqual(status, 200)
            self.assertEqual(len(data), int(headers["Content-Length"]))
            self.assertEqual(headers["Referrer-Policy"], "no-referrer")
        self.assertEqual(self.fetch("../director-demo.json")[0], 404)
        self.assertEqual(self.fetch("api/health", headers={"Host":"localhost.invalid"})[0], 403)
        self.assertEqual(self.fetch("api/stop", "POST")[0], 403)
        self.assertEqual(self.fetch("api/index")[0], 200)

    def test_seek_and_invalid_range(self):
        _, data, _ = self.fetch("index.html")
        for header, expected in [("bytes=0-63",data[:64]), ("bytes=-19",data[-19:]), ("bytes=40-",data[40:])]:
            status, chunk, headers = self.fetch("index.html", headers={"Range":header})
            self.assertEqual((status, chunk), (206, expected))
            self.assertIn("Content-Range", headers)
        self.assertEqual(self.fetch("index.html", headers={"Range":"bytes=40-3"})[0],416)
        self.assertEqual(self.fetch("index.html", "HEAD")[1], b"")


if __name__ == "__main__":
    unittest.main()
