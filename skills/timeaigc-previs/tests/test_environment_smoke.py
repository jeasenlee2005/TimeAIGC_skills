"""Environment test invariants, independent of installed production renderers."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import environment_smoke as smoke
import scene_spec
from motion_track import swept_warnings


class StartupProbe(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.work = Path(folder.name)

    def pair(self, *, static_camera=False, static_actor=False):
        files = []
        for n, direction in enumerate((-1, 1)):
            frame = Image.new('RGB', (160, 96), 'gray')
            draw = ImageDraw.Draw(frame)
            x = 50 if static_actor else 80 + direction * 30
            y = 87 if static_camera else 80 - direction * 7
            draw.rectangle((x - 5, 15, x + 5, 80), fill='red')
            draw.rectangle((y - 8, 25, y + 8, 70), fill='blue')
            files.append(self.work / f'frame-{n}.png')
            frame.save(files[-1])
        return files

    def test_spec_and_pixel_probe(self):
        spec = smoke._fixture()
        self.assertTrue(scene_spec.validate(spec))
        self.assertEqual(swept_warnings(spec, spec['clips'][0]), [])
        smoke._check_motion(self.pair())

    def test_black_freeze_reversal_or_missing_frame_rejected(self):
        files = self.pair()
        for bad in (files[1:], files[::-1], [files[0], files[0]]):
            with self.assertRaises(ValueError):
                smoke._check_motion(bad)
        for opts in ({'static_camera': True}, {'static_actor': True}):
            with self.assertRaises(ValueError):
                smoke._check_motion(self.pair(**opts))
        files = self.pair()
        Image.new('RGB', (160, 96)).save(files[-1])
        with self.assertRaises(ValueError):
            smoke._check_motion(files)

    def test_nonempty_directory_or_wrong_backend_never_launches(self):
        with patch('environment_smoke.subprocess.run') as launch:
            with self.assertRaisesRegex(ValueError, 'backend'):
                smoke.run_smoke('cpp', {'backend': 'three'}, self.work)
            existing = self.work / 'test.json'
            existing.write_bytes(b'keep')
            with self.assertRaisesRegex(ValueError, 'empty'):
                smoke.run_smoke('cpp', {}, self.work)
            self.assertEqual(existing.read_bytes(), b'keep')
            launch.assert_not_called()

    def test_clean_exit_without_artifacts_cannot_mark_ready(self):
        with patch('environment_smoke.subprocess.run') as launch:
            launch.return_value.returncode = 0
            launch.return_value.stdout = b'ok'
            with self.assertRaises(FileNotFoundError):
                smoke.run_smoke('blender', {'blender': 'not-executed'}, self.work)


if __name__ == '__main__':
    unittest.main()
