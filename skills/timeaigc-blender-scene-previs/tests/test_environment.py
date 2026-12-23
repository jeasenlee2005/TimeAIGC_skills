"""Readiness and recovery behavior. Tests require neither internet nor installed rendering tools."""
from pathlib import Path
from types import SimpleNamespace
import json
import tempfile
import sys
import subprocess
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
import environment as env
import runtime_deps as deps
import runtime_tools as tools


class CacheCase(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(prefix='预演 cache ')
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name).resolve()
        self.a=SimpleNamespace(backend='blender',cpp_device='cpu',cache_dir=self.root,
                               refresh=False,setup=False,cxx=None,font=None,blender=None)
        self.record=self.root/'environment.json'
        self.probe={'blender':'5.2.1','device':'unit-test','frames':2,
                    'project_reopened':True,'h264_roundtrip':True}
        self.smoke=self.mock(env,'run_smoke',return_value=self.probe)
        self.provision=self.mock(env,'provision',side_effect=lambda a,c:dict(backend=a.backend))
        self.signature=self.mock(env,'signature',return_value={'mock':1})
        self.mock(env,'system_identity',return_value={'platform':'Darwin','architecture':'arm64','host':'mac'})

    def mock(self,module,name,**kw):
        p=patch.object(module,name,**kw)
        self.addCleanup(p.stop)
        return p.start()

    def run_engine(self,engine='blender',device='cpu'):
        self.a.backend=engine
        self.a.cpp_device=device
        return env.ensure(self.a)

    def state(self):
        return json.loads(self.record.read_text('utf8'))

    def test_repeat_and_switch_do_not_rewrite_or_probe(self):
        self.assertEqual(self.run_engine()['environment_action'],'first')
        stamp=self.record.stat().st_mtime_ns
        self.assertEqual(self.run_engine()['environment_action'],'reuse')
        self.assertEqual(stamp,self.record.stat().st_mtime_ns)
        for engine in ('three','cpp'):
            self.assertEqual(self.run_engine(engine)['environment_action'],'new-backend')
        self.assertEqual(self.run_engine()['environment_action'],'reuse')
        self.assertEqual(self.smoke.call_count,3)
        self.assertEqual(self.provision.call_count,5)
        self.assertEqual(set(self.state()['backends']),{'three','cpp:cpu','blender'})

    def test_cpp_devices_independent(self):
        self.run_engine('cpp','d3d11')
        self.run_engine('cpp')
        self.assertEqual(self.run_engine('cpp','d3d11')['environment_action'],'reuse')
        self.assertEqual(self.smoke.call_count,2)

    def test_version_host_platform_change(self):
        self.run_engine()
        for field in ('platform','architecture','host','skill_version','schema'):
            old=self.state()
            old[field]='timeaigc-environment/0' if field=='schema' else 'old'
            self.record.write_text(json.dumps(old),'utf8')
            self.assertEqual(self.run_engine()['environment_action'],'platform-or-version')

    def test_force_and_dependency_change(self):
        self.run_engine()
        self.signature.return_value={'mock':2}
        self.assertEqual(self.run_engine()['environment_action'],'dependency-change')
        self.a.refresh=True
        self.assertEqual(self.run_engine()['environment_action'],'forced')
        self.assertEqual(self.smoke.call_count,3)

    def test_cache_never_supplies_command_paths(self):
        self.run_engine()
        old=self.state()
        old['backends']['blender']['blender']='from untrusted cache'
        self.record.write_text(json.dumps(old),'utf8')
        info=self.run_engine()
        self.assertNotIn('blender',info)
        self.assertEqual(self.provision.call_count,2)

    def test_bad_json_never_skips_smoke(self):
        self.record.write_bytes(b'{"backends":')
        self.assertEqual(self.run_engine()['environment_action'],'invalid-record')
        self.assertEqual(len(list(self.root.glob('environment.invalid-*.json'))),1)
        state=self.state()
        del state['backends']['blender']['smoke']
        self.record.write_text(json.dumps(state),'utf8')
        self.run_engine()
        self.assertEqual(self.smoke.call_count,2)

    def test_unrelated_cache_file_untouched(self):
        for value in (b'{"schema":"other-app/1","backends":{}}',b'{"backends":{}}',b'[]'):
            self.record.write_bytes(value)
            with self.assertRaises(ValueError):self.run_engine()
            self.assertEqual(self.record.read_bytes(),value)

    def test_missing_record_timestamp_does_not_skip_probe(self):
        self.run_engine()
        for stamp in ('', 'bogus', None):
            data=self.state()
            data['backends']['blender']['verified_at']=stamp
            self.record.write_text(json.dumps(data),'utf8')
            self.assertNotEqual(self.run_engine()['environment_action'],'reuse')
        self.assertEqual(self.smoke.call_count,4)

    def test_failed_probe_not_ready_and_other_backend_unchanged(self):
        self.run_engine()
        self.smoke.side_effect=RuntimeError('WebGL blocked')
        with self.assertRaisesRegex(RuntimeError,'WebGL'):self.run_engine('three')
        self.assertFalse(self.state()['backends']['three']['ready'])
        self.assertTrue(self.state()['backends']['blender']['ready'])
        self.assertFalse(list(self.root.glob('.probe-*')))
        self.smoke.side_effect=None
        self.assertEqual(self.run_engine('three')['environment_action'],'retry')
        self.assertEqual(self.run_engine()['environment_action'],'reuse')

    def test_failed_import_does_not_keep_old_success(self):
        self.run_engine()
        self.provision.side_effect=ImportError('missing')
        with self.assertRaises(ImportError):self.run_engine()
        self.assertFalse(self.state()['backends']['blender']['ready'])

    def test_automatic_repair_always_runs_new_smoke(self):
        self.run_engine()
        self.provision.side_effect=lambda a,c: c.append('pillow') or {'backend':a.backend}
        self.assertEqual(self.run_engine()['installed'],['pillow'])
        self.assertEqual(self.smoke.call_count,2)

    def test_incomplete_smoke_invalidates(self):
        self.smoke.return_value=dict(self.probe,h264_roundtrip=False)
        with self.assertRaisesRegex(ValueError,'Incomplete'):self.run_engine()
        self.assertFalse(self.state()['backends']['blender']['ready'])

    def test_render_failure_invalidates_only_current_engine(self):
        self.run_engine()
        info=self.run_engine('three')
        env.invalidate(info)
        self.assertTrue(self.state()['backends']['blender']['ready'])
        self.assertFalse(self.state()['backends']['three']['ready'])

    def test_selftest_only_checks_selected_engine(self):
        self.provision.side_effect=None
        self.provision.return_value={'backend':'blender'}
        with patch.object(tools,'setup_three',side_effect=AssertionError('unexpected npm')), \
             patch.object(deps,'install_wheel',side_effect=AssertionError('unexpected pip')):
            self.run_engine()
        self.assertEqual(set(self.state()['backends']),{'blender'})


class Discovery(unittest.TestCase):
    def test_mac_paths(self):
        paths=lambda tool: [str(p).replace('\\','/') for p in tools.candidates(tool,'Darwin')]
        self.assertIn('/Applications/Blender.app/Contents/MacOS/Blender',paths('blender'))
        self.assertIn('/opt/homebrew/bin/node',paths('node'))
        self.assertIn('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',paths('browser'))
        self.assertTrue(any(p.name=='PingFang.ttc' for p in deps.font_paths('Darwin')))
        self.assertEqual(tools.chrome_target('Darwin','arm64'),'mac-arm64')
        self.assertEqual(tools.chrome_target('Darwin','x86_64'),'mac-x64')

    def test_mac_does_not_try_direct3d(self):
        with patch.object(deps.platform,'system',return_value='Darwin'),patch.object(deps,'install_wheel') as install:
            with self.assertRaisesRegex(ValueError,'Direct3D'):
                deps.cpp_runtime(Path.cwd(),None,'d3d11',True,[])
            install.assert_not_called()

    def test_discovery_uses_absolute_path_only(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(tools.os,'get_exec_path',return_value=['','.','relative',folder]), \
             patch.object(tools.shutil,'which',return_value=None) as which:
            self.assertIsNone(tools.executable('blender'))
            which.assert_called_once_with(str(Path(folder)/'blender'))

    def test_unsupported_or_broken_blender_does_not_mask_private_version(self):
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(tools,'candidates',return_value=['broken']), \
             patch.object(tools,'executable',side_effect=lambda v:v), \
             patch.object(tools.subprocess,'check_output',side_effect=['Blender 3.1.0','Blender 5.2.6 LTS']), \
             patch('portable_tools.find_portable',return_value='private'):
            self.assertEqual(tools.resolve('blender',None,Path(folder),False,[]),'private')

    def test_missing_engine_without_permission_no_download(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(tools,'candidates',return_value=[]), \
             patch('portable_tools.find_portable',return_value=None),patch('portable_tools.install_tool') as get:
            with self.assertRaisesRegex(ValueError,'--setup'):
                tools.resolve('blender',None,Path(tmp),False,[])
            get.assert_not_called()

    def test_existing_nonempty_runtime_is_preserved_during_setup_failure(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(tools,'npm_entry',return_value=['npm']), \
             patch.object(tools,'checked_output',side_effect=RuntimeError('offline')):
            root=Path(tmp).resolve()
            (root/'three').mkdir()
            marker=root/'three'/'personal.txt'
            marker.write_bytes(b'original')
            with self.assertRaisesRegex(RuntimeError,'offline'):
                tools.setup_three(root,'node',True,[])
            self.assertEqual(marker.read_bytes(),b'original')
            self.assertFalse(list((root/'modules').iterdir()))

    def test_invalid_explicit_path_never_auto_substituted(self):
        with tempfile.TemporaryDirectory() as tmp,patch('portable_tools.install_tool') as install:
            root=Path(tmp)
            with self.assertRaisesRegex(ValueError,'Invalid explicit'):
                tools.resolve('blender',root/'missing.exe',root,True,[])
            install.assert_not_called()

    def test_chrome_download_rejects_wrong_checksum(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(tools,'chrome_target',return_value='win64'), \
             patch.object(tools.urllib.request,'urlopen') as get:
            import io
            get.return_value=io.BytesIO(b'not chrome')
            with self.assertRaisesRegex(ValueError,'checksum'):
                tools.chrome(Path(tmp).resolve(),True,[])
            self.assertEqual(list((Path(tmp)/'chrome').iterdir()),[])

    def test_cannot_inject_unverified_python_package(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(deps,'checked_output') as run:
            root=Path(tmp).resolve()
            with self.assertRaises(ValueError):
                deps.install_wheel(root,'numpy',lambda path:False)
            cmd=run.call_args.args[0]
            for flag in ('--no-deps','--only-binary=:all:','--require-hashes','--target'):
                self.assertIn(flag,cmd)
            self.assertFalse(deps.wheel_dir(root,'numpy').exists())


if __name__=='__main__':
    unittest.main()
