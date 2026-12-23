"""Run available native launchers with an offline stub beside a disposable copy."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'


def launchers():
    if os.name == 'nt':
        ps = shutil.which('pwsh.exe') or shutil.which('powershell.exe')
        if ps:
            yield 'ps1', [ps, '-NoProfile', '-NonInteractive', '-File']
        git = shutil.which('git.exe')
        sh = Path(git).parents[1] / 'bin/sh.exe' if git else None
        if sh and sh.is_file():
            yield 'sh', [str(sh)]
    else:
        yield 'sh', ['/bin/sh']


class LauncherTests(unittest.TestCase):
    def test_forwarding_and_bad_interpreter(self):
        shells = list(launchers())
        if not shells:
            self.skipTest('No native launcher available')
        for ext, cmd in shells:
            with self.subTest(shell=ext), tempfile.TemporaryDirectory(prefix='previs 路径 ') as directory:
                root = Path(directory)
                cache = root / 'runtime'
                script = root / ('previs.' + ext)
                shutil.copyfile(SCRIPTS / script.name, script)
                (root / 'previs.py').write_text(
                    'import json,os,sys\n'
                    'print(json.dumps([sys.argv[1:],sys.flags.utf8_mode,\n'
                    '                  os.getenv("TIMEAIGC_BOOTSTRAPPED_PYTHON")]))\n'
                    'sys.exit(7)\n', encoding='utf8')
                cli = ['doctor', '--backend', 'cpp', '--cache-dir', str(cache), '--setup']
                env = dict(os.environ, TIMEAIGC_PYTHON=Path(sys.executable).as_posix(),
                           TIMEAIGC_BOOTSTRAPPED_PYTHON='1')
                result = subprocess.run([*cmd, str(script), *cli], env=env, cwd=root,
                                        capture_output=True, timeout=40)
                self.assertEqual(result.returncode, 7, result.stderr)
                self.assertEqual(json.loads(result.stdout), [cli, 1, None])
                env['TIMEAIGC_PYTHON'] = (root / 'missing').as_posix()
                result = subprocess.run([*cmd, str(script), *cli[:-1]], env=env, cwd=root,
                                        capture_output=True, timeout=40)
                self.assertNotIn(result.returncode, (0, 7))
                self.assertIn(b'TIMEAIGC_PYTHON', result.stderr)
                self.assertFalse(cache.exists())


if __name__ == '__main__':
    unittest.main()
