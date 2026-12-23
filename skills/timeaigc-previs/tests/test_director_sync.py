"""Concurrent camera, annotation and draft recovery invariants. Local temporary projects only."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import copy
import json
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_director as fixtures
from director_sync import current, delta, merge, pending, record_path, resolve, stamp, submit


def change(shot, x):
    return fixtures.control(fixtures.shot("a" if not shot else "b", x), 6 if not shot else 4)


def note(i):
    return dict(id=f"{i:016x}", shot=i % 2, frame=6*(i % 2), text=f"第 {i} 条", status="pending")


class Sync(unittest.TestCase):
    setUp = fixtures.DraftCase.setUp

    def post(self, rev, shots=None, notes=None, **kwargs):
        return merge(self.g, self.take, rev, {"shots": shots or {}, "notes": notes or {}}, **kwargs)

    def read(self):
        return current(self.g, self.take)["edits"]

    def test_disjoint_in_both_orders(self):
        a, b = change(0, 1), change(1, 2)
        before = stamp(self.g, self.take)
        self.post(0, {"0": [None, a]})
        self.post(0, {"1": [None, b]})
        self.assertEqual(self.read()["shots"], {"0": a, "1": b})
        self.assertNotEqual(stamp(self.g, self.take), before)
        self.post(2, {"1": [b, None]})
        self.post(2, {"0": [a, None]})
        self.assertEqual(self.read()["shots"], {})
        self.assertFalse(pending(self.g, self.take))

    def test_patch_replay_is_idempotent(self):
        a = change(0, 1)
        edits = {"0": [None, a]}
        self.post(0, edits)
        reply, issues, _ = self.post(0, edits)
        self.assertEqual(reply["rev"], 1)
        self.assertEqual(issues, [])
        self.post(1, {"0": [a, None]})
        self.assertEqual(self.post(1, {"0": [a, None]})[0]["rev"], 2)

    def test_different_cameras_and_notes_concurrently(self):
        def edit(i):
            n = note(i)
            p = {str(i): [None, change(i, 1)]} if i < 2 else {}
            return self.post(0, p, {n["id"]: [None, n]})[1]
        with ThreadPoolExecutor(max_workers=6) as pool:
            self.assertTrue(all(not v for v in pool.map(edit, range(16))))
        self.assertCountEqual(self.read()["notes"], [note(i) for i in range(16)])
        self.assertEqual(set(self.read()["shots"]), {"0", "1"})

    def test_choose_incoming_and_keep_unrelated(self):
        a, other, b = change(0, 1), change(0, 2), change(1, 1)
        self.post(0, {"0": [None, a]})
        saved, ids, _ = self.post(0, {"0": [None, other], "1": [None, b]})
        self.assertEqual(saved["edits"]["shots"], {"0": a, "1": b})
        self.assertEqual(len(ids), 1)
        self.assertEqual(ids, self.post(0, {"0": [None, other]})[1])
        self.assertEqual(len(pending(self.g, self.take)), 1)
        n = note(1)
        self.post(2, notes={n["id"]: [None, n]})
        with self.assertRaises(ValueError):
            resolve(self.g, self.take, 2, ids[0], "incoming")
        resolve(self.g, self.take, 3, ids[0], "incoming")
        self.assertEqual(self.read(), {"shots": {"0": other, "1": b}, "notes": [n]})
        self.assertEqual(pending(self.g, self.take), [])
        archive = json.loads(record_path(self.g, self.take, ids[0], True).read_text("utf8"))
        self.assertEqual(archive["previous"]["shots"]["0"], a)
        self.assertEqual(archive["changes"]["shots"]["0"][1], other)

    def test_reset_versus_revise_and_keep_current(self):
        a, b = change(0, 2), change(0, 3)
        self.post(0, {"0": [None, a]})
        self.post(1, {"0": [a, b]})
        saved, ids, _ = self.post(1, {"0": [a, None]})
        self.assertEqual(len(ids), 1)
        self.assertEqual(saved["edits"]["shots"], {"0": b})
        resolve(self.g, self.take, 2, ids[0], "saved")
        self.assertEqual(self.read()["shots"], {"0": b})
        self.assertFalse(pending(self.g, self.take))

    def test_changed_and_removed_note(self):
        n, other = note(2), note(7)
        self.post(0, notes={p["id"]: [None, p] for p in (n, other)})
        self.post(1, notes={n["id"]: [n, None]})
        revised = {**n, "text": "机位升高 10 厘米"}
        self.post(1, notes={n["id"]: [n, revised], other["id"]: [other, None]})
        self.assertEqual(self.read()["notes"], [])
        conflict, = pending(self.g, self.take)
        resolve(self.g, self.take, 3, conflict["id"], "incoming")
        self.assertEqual(self.read()["notes"], [revised])

    def test_agent_holds_applied_labels_with_conflicting_camera(self):
        n, other = note(0), note(1)
        self.post(0, notes={p["id"]: [None, p] for p in (n, other)})
        base = self.read()
        planned = dict(shots={"0": change(0, 1), "1": change(1, 1)},
                       notes=[dict(p, status="applied") for p in base["notes"]])
        self.post(1, {"0": [None, change(0, 2)]})
        latest, ids, _ = merge(self.g, self.take, 1, delta(base, planned), origin="Agent", linked=True)
        self.assertEqual(len(ids), 1)
        self.assertEqual(self.read()["notes"][0]["status"], "pending")
        self.assertEqual(self.read()["notes"][1]["status"], "applied")
        self.assertEqual(self.read()["shots"], {"0": change(0, 2), "1": change(1, 1)})
        resolve(self.g, self.take, latest["rev"], ids[0], "incoming")
        self.assertEqual(self.read(), planned)

    def test_legacy_notes(self):
        self.g.save(self.take, 0, self.edits)
        before = self.g.draft_path(self.take).read_bytes()
        a, b = self.read(), self.read()
        self.assertEqual(a, b)
        self.assertTrue(a["notes"][0]["id"])
        self.assertEqual(self.g.draft_path(self.take).read_bytes(), before)
        self.post(1, {"0": [None, change(0, 2)]})
        self.assertEqual(self.read()["notes"], a["notes"])

    def test_wrong_target_and_malformed_updates_are_rejected(self):
        p = dict(shot=0, shotId="b", rev=0, before=None, control=change(0, 1))
        with self.assertRaises(ValueError):
            submit(self.g, self.take, p, "shot")
        for ident in ["..", "../state", "", "/tmp/test", "a"*30]:
            with self.assertRaises(ValueError):
                resolve(self.g, self.take, 0, ident, "saved")
        for shots in [{"2": [None, change(0, 1)]}, {"1": []}, {"0": [None, {"extra": "ignored"}]}]:
            with self.assertRaises(ValueError):
                self.post(0, shots)
        for rev in [True, -1, 1, "0"]:
            with self.assertRaises(ValueError):
                self.post(rev, {"0": [None, change(0, 1)]})
        with self.assertRaises(ValueError):
            self.post(0, notes={"1"*16: [None, note(1)]})
        self.assertEqual(self.read(), {"shots": {}, "notes": []})

    @unittest.skipUnless(shutil.which("node"), "Node required for editor snapshot checks")
    def test_browser_rebase_during_save(self):
        module = Path(__file__).resolve().parents[1] / "assets/director/sync.js"
        check = """
        import assert from 'node:assert/strict';
        import {rebase, difference} from 'SYNC';
        const doc=(shots,notes=[])=>({shots,notes});
        const n={id:'0123456789abcde0',text:'other'};
        let undo=[{edits:doc({})}],redo=[{edits:doc({1:'redo'})}];
        const r=rebase(doc({1:'sent'}),doc({1:'dragged'}),doc({0:'remote',1:'sent'},[n]),[undo,redo]);
        assert.deepEqual(r.edits,doc({0:'remote',1:'dragged'},[n]));
        assert.deepEqual(undo[0].edits,doc({0:'remote'},[n]));
        assert.deepEqual(redo[0].edits,doc({0:'remote',1:'redo'},[n]));
        assert.deepEqual(difference(r.base,r.edits),{shots:{1:['sent','dragged']},notes:{}});
        const busy=rebase(doc({}),doc({0:'local'}),doc({0:'remote'}),[]);
        assert.deepEqual(difference(busy.base,busy.edits).shots,{0:[null,'local']});
        """
        uri = "data:text/javascript;base64," + __import__("base64").b64encode(module.read_bytes()).decode("ascii")
        subprocess.run([shutil.which("node"), "--input-type=module", "-e", check.replace("SYNC", uri)],
                       check=True, capture_output=True, timeout=15)


if __name__ == "__main__":
    unittest.main()
