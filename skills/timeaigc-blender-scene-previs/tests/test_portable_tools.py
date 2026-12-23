"""Offline tests for optional per-user runtime installation."""
import hashlib
import io
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'scripts'))
import portable_tools as tools


class Reply(io.BytesIO):
    def __init__(self, data, status=200, **headers):
        super().__init__(data)
        self.status, self.headers = status, headers

    def geturl(self):
        return 'https://example.org/test'


class ToolTests(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.cache = Path(box.name).resolve()/'新 缓存'

    def test_resolution_and_unsupported_arch(self):
        for host in [('Darwin', 'arm64'), ('Darwin','x64'), ('Windows','x64'), ('Windows','arm64')]:
            for name in ('node', 'blender'):
                url, digest, binary = tools._RELEASES[(*host, name)]
                self.assertIn(host[1], url)
                self.assertEqual(len(bytes.fromhex(digest)), 32)
                self.assertFalse(Path(binary).is_absolute())
                if host[0]=='Darwin' and name=='blender':
                    self.assertIn('4.5.' if host[1]=='x64' else '5.2.', url)
        with patch.object(tools, '_host', return_value=('Linux','x64')):
            self.assertIsNone(tools.find_portable('node',self.cache))
            with self.assertRaisesRegex(ValueError,'No pinned'):
                tools.install_tool('node',self.cache)
        self.assertFalse(self.cache.exists())

    def test_rosetta_on_apple_silicon(self):
        with patch.object(tools.platform,'machine',return_value='x86_64'), \
             patch.object(tools.platform,'system',return_value='Darwin'), \
             patch.object(Path,'is_file',return_value=True), \
             patch.object(tools.subprocess,'run',return_value=subprocess.CompletedProcess([],0,b'1\n')):
            self.assertEqual(tools._host(), ('Darwin','arm64'))

    def test_resume_and_check_full_digest(self):
        with patch.object(tools,'urlopen', side_effect=[
                Reply(b'abc',**{'Content-Length':'6'}),
                Reply(b'def',206, **{'Content-Range':'bytes 3-5/6','Content-Length':'3'})]) as calls:
            tools._fetch('https://example.org/test',self.cache,hashlib.sha256(b'abcdef').hexdigest())
            self.assertEqual(calls.call_args.args[0].get_header('Range'),'bytes=3-')
            self.assertEqual(self.cache.read_bytes(),b'abcdef')

    def test_bad_download_not_extracted(self):
        with patch.object(tools,'_host',return_value=('Windows','x64')), \
             patch.object(tools,'urlopen',return_value=Reply(b'bad')), \
             patch.object(tools,'_unzip') as unpack:
            with self.assertRaisesRegex(ValueError,'SHA-256'):
                tools.install_tool('node',self.cache)
            unpack.assert_not_called()
            self.assertIsNone(tools.find_portable('node',self.cache))
            self.assertEqual(list((self.cache/'portable').iterdir()),[])

    def test_isolated_install_reuse_and_repair(self):
        def unpack(archive, dest):
            binary = dest/'blender.exe'
            binary.write_bytes(b'test only')
            binary.chmod(0o755)
        with patch.object(tools,'_host',return_value=('Windows','x64')), \
             patch.object(tools,'_fetch') as download, patch.object(tools,'_unzip',side_effect=unpack):
            self.assertIsNone(tools.find_portable('blender',self.cache))
            first = tools.install_tool('blender',self.cache)
            self.assertTrue(first.is_relative_to(self.cache))
            self.assertEqual(tools.install_tool('blender',self.cache),first)
            self.assertEqual(download.call_count,1)
            self.assertIsNone(tools.find_portable('node',self.cache))
            first.write_bytes(b'incorrect')
            first.touch()
            (first.parent/'.tool.json').write_text('{}',encoding='utf8')
            self.assertIsNone(tools.find_portable('blender',self.cache))
            second = tools.install_tool('blender',self.cache)
            self.assertNotEqual(first,second)
            self.assertEqual(first.read_bytes(),b'incorrect')
            self.assertEqual(download.call_count,2)

    def test_zip_path_escape(self):
        z = self.cache.with_suffix('.zip')
        with ZipFile(z,'w') as f:
            f.writestr(z.stem+'/bin/node',b'test')
            f.writestr(z.stem+'/../elsewhere',b'test')
        with self.assertRaisesRegex(ValueError,'Unsafe archive path'):
            tools._unzip(z,self.cache)
        self.assertFalse((self.cache.parent/'elsewhere').exists())
        self.assertTrue((self.cache/'bin/node').is_file())

    def test_tar_link_escape(self):
        a = self.cache.with_suffix('.tar.gz')
        with tarfile.open(a,'w:gz') as f:
            member = tarfile.TarInfo(self.cache.name+'/bin/npm')
            member.type = tarfile.SYMTYPE
            member.linkname = '../../escape'
            f.addfile(member)
        with self.assertRaisesRegex(ValueError,'Invalid npm link'):
            tools._untar_node(a,self.cache)

    def test_macos_dmg_success(self):
        def command(args, **kwargs):
            if args[1]=='attach':
                self.mount = Path(args[args.index('-mountpoint')+1])
                (self.mount/'Blender.app').mkdir()
            elif args[1]=='detach':
                self.assertEqual(str(self.mount),args[-1])
                (self.mount/'Blender.app').rmdir()
                self.mount.rmdir()
            else:
                self.assertEqual(args[0],'/usr/bin/ditto')
                target = Path(args[-1])/'Contents/MacOS/Blender'
                target.parent.mkdir(parents=True)
                target.write_bytes(b'isolated test only')
                target.chmod(0o755)
        with patch.object(tools,'_host',return_value=('Darwin','arm64')), \
             patch.object(tools,'_fetch'), patch.object(tools.subprocess,'run',side_effect=command):
            installed = tools.install_tool('blender',self.cache)
            self.assertTrue(installed.is_file())
            self.assertEqual(installed,tools.find_portable('blender',self.cache))
            self.assertFalse(self.mount.exists())

    def test_mac_copy_failure_detaches_readonly_mount(self):
        calls = []
        def command(args,**kwargs):
            calls.append(args)
            if args[1]=='attach':
                mount = Path(args[args.index('-mountpoint')+1])
                (mount/'Blender.app').mkdir()
            elif args[1]=='detach':
                (Path(args[-1])/'Blender.app').rmdir()
            else:
                raise subprocess.CalledProcessError(1,args)
        self.cache.mkdir()
        with patch.object(tools.subprocess,'run',side_effect=command):
            with self.assertRaises(subprocess.CalledProcessError):
                tools._copy_dmg(self.cache/'a.dmg',self.cache)
        self.assertIn('-readonly',calls[0])
        self.assertIn('-nobrowse',calls[0])
        self.assertEqual(calls[-1][1],'detach')
        self.assertFalse(Path(calls[-1][-1]).exists())


if __name__ == '__main__':
    unittest.main()
