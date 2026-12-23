"""Apply a camera edit with missing renderer dependencies. No installs or model calls."""
from __future__ import annotations
import copy
from pathlib import Path
from types import SimpleNamespace
import sys
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"scripts"))
from director_jobs import Jobs
from clip_open import gallery, open_desk


class Recovery(unittest.TestCase):
    def setUp(self):
        self.options = SimpleNamespace(setup=False)
        self.queue = Jobs(self.options)
        self.series = SimpleNamespace(key="a"*16)
        self.take = SimpleNamespace(version=2, backend="three", timeline={"frame_count":90}, ident="part")
        self.draft = dict(rev=4, edits=dict(shots={"7": {"height":1.04}}, notes=[{"status":"pending"}]))
        self.original = copy.deepcopy(self.draft)
        self.enterContext(patch("director_sync.current", return_value=self.draft))
        self.enterContext(patch("director_sync.pending", return_value=[]))

    def run_job(self, action, **options):
        result = self.queue.submit(action, self.series, self.take, 4, **options)
        deadline = time.monotonic()+4
        while result["state"] == "busy" and time.monotonic() < deadline:
            time.sleep(.005)
            result = self.queue.status(result["id"])
        self.assertNotEqual(result["state"], "busy")
        return result

    def missing(self, action="trial", error="Missing or damaged Three.js runtime. Use --setup."):
        with patch.object(self.queue, "preview", side_effect=ValueError(error)):
            failed = self.run_job(action)
        self.assertEqual(failed["state"], "failed")
        return failed

    def test_one_manual_retry_has_its_own_options(self):
        failed = self.missing()
        self.assertTrue(failed["setupRequired"])
        self.assertEqual(failed["rev"], 4)
        # Abort at the rendering boundary without touching any files.
        with patch("director_trial.trial", side_effect=ValueError("Use --setup.")) as render:
            retry = self.run_job("setup", failed=failed["id"])
        self.assertEqual(retry["action"], "trial")
        self.assertTrue(retry["setupOnce"])
        self.assertFalse(retry.get("setupRequired"))
        self.assertTrue(render.call_args.args[3].setup)
        self.assertFalse(self.options.setup)
        self.assertEqual(self.draft, self.original)
        with self.assertRaises(ValueError):
            self.run_job("setup", failed=failed["id"])

    def test_no_repair_from_stale_draft_or_another_version(self):
        failed = self.missing()
        for member, attribute, value in [(self.take, "version", 3), (self.take, "backend", "cpp"),
                                          (self.series, "key", "b"*16)]:
            with self.subTest(attribute=attribute), patch.object(member, attribute, value):
                with self.assertRaises(ValueError):
                    self.run_job("setup", failed=failed["id"])
        self.draft["rev"] += 1
        with self.assertRaises(ValueError):
            self.run_job("setup", failed=failed["id"])
        with self.assertRaises(ValueError):
            self.queue.submit("setup", self.series, self.take, 5, failed=failed["id"])
        with self.assertRaises(ValueError):
            self.run_job("setup", failed="0"*16)

    def test_install_is_not_offered_for_camera_or_repeated_setup_errors(self):
        failed = self.missing(error="相机运动不连续")
        self.assertFalse(failed.get("setupRequired"))
        with self.assertRaises(ValueError):
            self.run_job("setup", failed=failed["id"])
        self.options.setup = True
        self.assertFalse(self.missing().get("setupRequired"))

    def test_repair_does_not_repeat_agent_or_delivery(self):
        for action in ("agent", "render"):
            with self.subTest(action=action):
                if action == "agent":
                    failed = self.missing("agent", "ERR_MODULE_NOT_FOUND")
                else:
                    self.take.revised = Mock(side_effect=ValueError("Use --setup."))
                    failed = self.run_job("render")
                    self.take.revised.assert_called_once()
                self.assertTrue(failed["setupRequired"])
                with patch.object(self.queue, "preview") as preview, patch("director_trial.environment") as ensure:
                    result = self.run_job("setup", failed=failed["id"])
                preview.assert_not_called()
                ensure.assert_called_once()
                self.assertTrue(ensure.call_args.args[1].setup)
                self.assertFalse(self.options.setup)
                self.assertEqual((result["state"], result["action"]), ("ready", "setup"))
                if action == "render":
                    self.take.revised.assert_called_once()
                self.assertEqual(self.draft, self.original)


class Entrypoints(unittest.TestCase):
    def test_gallery_configuration_is_opt_in(self):
        info = dict(url="local/", pid=1, clips=1)
        for flag in (False, True):
            with patch("clip_open.launch", return_value=info) as launch, \
                 patch("clip_open.get", return_value=dict(ok=True, pid=1, clips=1)):
                gallery(Path("."), Path("cache"), setup=flag)
            self.assertEqual("--setup" in launch.call_args.args[1], flag)

    def test_new_desk_inherits_setup_and_existing_session_is_left_alone(self):
        info = dict(url="local/", pid=1, clips=1)
        take = dict(key="a"*16, clip="one", editable=True, backend="three", base="base")
        version = dict(media="video", sha256="ok", version=2, base="base", source="spec")
        snapshot = dict(clip="one", series=take["key"], version=2, backend="three", path="base",
                        changed=1, notes=2, rev=4, conflicts=0, trial="b"*16)
        for reuse in (False, True):
            for flag in (False, True):
                with patch("clip_open.local", side_effect=lambda root, p: Path(p).resolve()), \
                     patch("clip_open.sha", return_value="ok"), \
                     patch("clip_open.live_desk", return_value=info if reuse else None), \
                     patch("clip_open.launch", return_value=info) as launch, \
                     patch("clip_open.resume", return_value=snapshot):
                    result = open_desk(Path("."), Path("cache"), "demo", dict(no=1, title="one"),
                                       take, version, 3, setup=flag)
                self.assertEqual(result["view"], "trial")
                self.assertIn("take="+snapshot["trial"], result["url"])
                if reuse:
                    launch.assert_not_called()
                else:
                    self.assertEqual("--setup" in launch.call_args.args[1], flag)


if __name__ == "__main__":
    unittest.main()
