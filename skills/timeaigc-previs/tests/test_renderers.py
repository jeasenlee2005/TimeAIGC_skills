"""Pure-Python v2.3 regression tests. No network, compiler, Blender or paid service."""
import copy
from contextlib import redirect_stderr
from io import StringIO
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

TESTS = Path(__file__).resolve().parent
sys.path[:0] = [str(TESTS.parent/'scripts'), str(TESTS)]
from PIL import Image
import previs
import runtime_tools
import dreamina_job
import test_reference_guard as fixtures
import render_audit as audit
from motion_track import sample, validate_shot, swept_box, swept_warnings
from scene_binding import bind_scene, validate_scene_binding


class Movement(unittest.TestCase):
    def setUp(self):
        self.a = dict(position=[0,0,3],target=[0,1,1],lens=28)
        self.b = dict(position=[0,2,3],target=[0,1,1],lens=40,roll_degrees=90)
        self.shot = dict(id='s',start=0,end=1,camera_start=self.a,camera_end=self.b)
        self.keys = [dict(self.a,frame=0), dict(self.a,frame=3,lens=18,position=[1,1,3]),
                     dict(self.b,frame=10)]

    def validate(self):
        validate_shot(self.shot,11,lambda c: None)

    def test_legacy_linear(self):
        c = sample(self.shot,5,11)
        self.assertEqual((c["position"],c["lens"],c["roll_degrees"]),([0,1,3],34,45))
        del self.shot["camera_end"]
        self.assertEqual(sample(self.shot,0,1)["position"],self.a["position"])

    def test_nonuniform_cubic_preserves_extrema(self):
        self.shot.update(camera_interpolation='smooth',camera_keys=self.keys)
        self.validate()
        poses=[sample(self.shot,i,11) for i in range(11)]
        self.assertEqual(poses[3]['position'],[1,1,3])
        self.assertEqual(poses[-1]['position'],self.b['position'])
        self.assertEqual(min(p['lens'] for p in poses),18)
        self.assertTrue(all(0 <= p['position'][0] <= 1 and 18 <= p['lens'] <= 40 for p in poses))
        self.assertTrue(all(a["position"][1]<=b["position"][1] for a,b in zip(poses,poses[1:])))

    def test_duplicate_or_missing_endpoint(self):
        for i,new in [(1,0),(2,9),(0,False),(1,5.1)]:
            k=copy.deepcopy(self.keys)
            k[i]["frame"]=new
            self.shot.update(camera_keys=k)
            with self.assertRaises(ValueError):self.validate()

    def test_key_endpoint_must_match(self):
        self.keys[0]['lens']=55
        self.shot.update(camera_keys=self.keys)
        with self.assertRaises(ValueError):self.validate()

    def test_crossing_target_rejected_between_valid_endpoints(self):
        self.shot["camera_start"]["target"]=[0,1,3]
        self.shot["camera_end"]["target"]=[0,1,3]
        with self.assertRaisesRegex(ValueError,'local frame 5'):self.validate()

    def test_explicit_up_crosses_vertical(self):
        self.shot.update(camera_up=[0,1,0])
        self.validate()
        self.assertEqual(sample(self.shot,5,11)['camera_up'],[0,1,0])
        for v in [[0,0,1],[0,0,0],[float("nan"),0,1],[-1],False]:
            self.shot.update(camera_up=v)
            with self.assertRaises(ValueError):self.validate()

    def test_unknown_curve_and_bad_roll(self):
        self.shot["camera_interpolation"]="unknown"
        with self.assertRaises(ValueError):self.validate()
        self.shot.pop("camera_interpolation")
        for v in [True,None,math.inf]:
            self.shot["camera_start"]["roll_degrees"]=v
            with self.assertRaises(ValueError):self.validate()

    def test_swept_wall_and_feet_clearance(self):
        wall=dict(location=[0,0,1],size=[.03,3,2],rotation_z=33)
        self.assertTrue(swept_box([-2,0,1],[2,0,1],wall))
        self.assertFalse(swept_box([-2,0,2.1],[2,0,2.1],wall))
        floor=dict(location=[0,0,-.1],size=[8,8,.2])
        self.assertFalse(swept_box([0,0,0],[1,1,0],floor,.16,1.7))
        self.assertTrue(swept_box([0,0,0],[1,1,-.1],floor,.16,1.7))

    def test_camera_ray_never_connects_two_shots(self):
        obstacle=dict(id='wall',kind='box',location=[0,1,3],size=[1,.03,1])
        spec=dict(objects=[obstacle])
        clip=dict(fps=2,shots=[self.shot])
        self.assertEqual(swept_warnings(spec,clip),["camera s intersects wall"])
        clip['shots']=[dict(self.shot,camera_end=self.a),dict(self.shot,id='b',camera_start=self.b)]
        self.assertEqual(swept_warnings(spec,clip),[])


class TempCase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='timeaigc test ')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()


class EntryPoints(TempCase):
    def test_missing_backend_and_invalid_setup(self):
        for args in [['render'],['doctor','--backend','three','--cpp-device','cpu'],['render','--backend','auto']]:
            with patch.object(sys,'argv',['previs.py',*args]), redirect_stderr(StringIO()):
                with self.assertRaises(SystemExit) as err:previs.main()
                self.assertEqual(err.exception.code,2)

    def test_setup_preserves_nonempty_cache(self):
        marker=self.root/'three'/'marker'
        marker.parent.mkdir()
        marker.write_bytes(b'keep')
        with self.assertRaises(ValueError):runtime_tools.setup_three(self.root, 'node', False, [])
        self.assertEqual(marker.read_bytes(),b'keep')

    def test_interrupted_setup_can_retry(self):
        with patch.object(runtime_tools,'npm_entry',return_value=['npm']),patch.object(
                subprocess,'run',side_effect=subprocess.CalledProcessError(1,'npm')):
            with self.assertRaises(subprocess.CalledProcessError):
                runtime_tools.setup_three(self.root,'node',True,[])
        self.assertEqual(list(self.root.iterdir()),[])

    def test_unsupported_node_fails_before_install(self):
        with patch.object(runtime_tools,'executable',side_effect=str),patch.object(subprocess,'check_output',return_value='v22.11.0'):
            with self.assertRaisesRegex(ValueError,'22.12'):
                runtime_tools.three_runtime(self.root,'node','chrome',True,[])



class ConfirmedScene(TempCase):
    def setUp(self):
        super().setUp()
        (self.root/'.timeaigc').mkdir()
        (self.root/'data').mkdir()
        self.model=self.root/'data/set.blend'
        self.model.write_bytes(b'dummy set only')
        self.index=self.root/'.timeaigc/project.json'
        audit.write(self.index,dict(scenes={'S':dict(active_version='v1',versions={'v1':'data/scene.json'})}))
        self.path=self.root/'data/scene.json'
        self.data=dict(kind='scene',scene_id='S',version='v1',geometry_status='ready',
                       review=dict(by='user',basis='synthetic case'),files=dict(
                           blend=dict(path='data/set.blend',sha256=audit.sha(self.model))))

    def resolve(self):
        audit.write(self.path,self.data)
        return bind_scene(self.root,'S')

    def test_legacy_project_relative_path_validates(self):
        item=self.resolve()
        self.assertEqual(item['path'],'data/set.blend')
        validate_scene_binding({'source_scene':item},self.root)
        self.model.write_bytes(b'changed')
        with self.assertRaises(ValueError):validate_scene_binding({'source_scene':item},self.root)

    def test_unconfirmed_ineligible(self):
        for review in [dict(by='agent',basis='generated'),dict(by='user',basis=' '),{}]:
            self.data['review']=review
            with self.assertRaises(ValueError):self.resolve()

    def test_manifest_relative_path_validates(self):
        self.data.update(id='S',files=dict(scene=dict(path='set.blend',sha256=audit.sha(self.model))),state='approved')
        self.assertEqual(self.resolve()['path'],'data/set.blend')
        self.data['state']='draft'
        with self.assertRaises(ValueError):self.resolve()

    def test_traversal_and_stale_paths_are_rejected(self):
        self.data['files']['blend']['path']='data/../data/set.blend'
        with self.assertRaises(ValueError):self.resolve()
        self.data['version']='v0'
        with self.assertRaises(ValueError):self.resolve()


class Receipt(TempCase):
    def setUp(self):
        super().setUp()
        root=self.root
        pose=[1,0,0,0,0,1,0,0,0,0,1,0]
        rows=[dict(frame=i,shot='S',focal_px=300,near=.05,far=200,camera=pose,actors=[]) for i in range(2)]
        self.track=dict(schema='timeaigc-camera-track/1',width=16,height=16,fps=12,actor_ids=[],frames=rows)
        audit.write(root/'motion.json',self.track)
        audit.write(root/'input-spec.json',{'test':True})
        audit.write(root/'actor-geometry.json',{})
        m=audit.sha(root/'motion.json')
        audit.write(root/'bundle.json',dict(schema='timeaigc-render-bundle/1',backend='blender',meshes=[],motion_sha256=m))
        marker=dict(backend='blender',motion_sha256=m,bundle_sha256=audit.sha(root/'bundle.json'))
        self.spec=dict(width=16,height=16,fps=12,actors=[],frame_count=2,render_input=marker,shots=[
            dict(id='S',start_frame=0,end_frame=2)])
        for f in ['timeline-v2.json','source-spec.json']:audit.write(root/f,self.spec)
        self.timeline_sha=audit.sha(root/'timeline-v2.json')
        audit.write(root/'render-evidence.json',dict(backend='blender',actors={},timeline_sha256=self.timeline_sha,
            bundle_sha256=marker['bundle_sha256'],spec_sha256=audit.sha(root/'input-spec.json')))
        (root/'frames').mkdir()
        for i in (1,2):Image.new('RGB',(16,16)).save(root/'frames'/f'{i:05d}.png')
        (root/'previs.blend').write_bytes(b'dummy')
        audit.finish_render(root,'blender',dict(rendered=2))
        audit.write(root/'blend-validation.json',dict(passed=True,saved_blend_frames_checked=2,
            all_saved_root_and_camera_states_match_render=True,saved_camera_samples_checked=2))

    def test_intact_package_and_receipt(self):
        audit.check_packaging(self.root,self.spec)
        manifest=dict(files=dict(clean_video=dict(sha256='fixture')),source_timeline_sha256=self.timeline_sha)
        audit.bind_receipt(self.root,self.root,self.spec,manifest)
        audit.check_receipt(self.root,self.spec,manifest)
        manifest["files"]["clean_video"]["sha256"]="changed"
        with self.assertRaises(ValueError):audit.check_receipt(self.root,self.spec,manifest)

    def test_tampered_inputs_block_packaging(self):
        for name in ['frames/00001.png','previs.blend','motion.json','input-spec.json','timeline-v2.json','bundle.json']:
            p=self.root/name
            saved=p.read_bytes()
            p.write_bytes(saved+b' ')
            with self.assertRaises(ValueError):audit.check_packaging(self.root,self.spec)
            p.write_bytes(saved)

    def test_missing_frame_and_extra_frame(self):
        for new in ['00000.png','00003.png']:
            p=self.root/'frames'/new
            p.write_bytes(b'')
            with self.assertRaises(ValueError):audit.frame_digest(self.root,self.spec)
            p.unlink()
        (self.root/'frames/00001.png').unlink()
        with self.assertRaises(ValueError):audit.frame_digest(self.root,self.spec)

    def test_partial_audit_blocks_package(self):
        audit.write(self.root/'blend-validation.json',{'passed':True,'saved_camera_samples_checked':1})
        with self.assertRaises(ValueError):audit.check_packaging(self.root,self.spec)

    def test_invalid_shot_order_and_basis(self):
        for name,value in [('frame',1),('shot','other'),('camera',[0]*12),('near',0),('focal_px',math.nan)]:
            track=copy.deepcopy(self.track)
            track['frames'][0][name]=value
            with self.assertRaises(ValueError):audit.check_track(track,self.spec)

    def test_wrong_renderer_rejected(self):
        with self.assertRaises(ValueError):audit.verify_bundle(self.root,self.spec,'cpp')


class Dreamina480(unittest.TestCase):
    def check_resolution(self,help_line):
        legacy=fixtures.ReferenceGuardTests()
        legacy.setUp()
        self.addCleanup(legacy.tearDown)
        path=legacy.request_file()
        data=audit.read(path)
        data.update(model_version='seedance2.5',video_resolution='480p')
        audit.write(path,data)
        def mock(command,timeout=180):
            answer=legacy.fake_run(command,timeout)
            if command[0]=='mock-dreamina':answer['stdout']+='\n'+help_line
            return answer
        with patch.object(dreamina_job,"run",side_effect=mock):
            return dreamina_job.prepare(path,'mock-dreamina',legacy.manifest_path)

    def test_480p_only_when_cli_lists_it(self):
        self.assertIn('480p',self.check_resolution("seedance2.5 480p 720p")['command'])

    def test_other_models_480p_cannot_be_borrowed(self):
        with self.assertRaisesRegex(ValueError,'480p missing'):
            self.check_resolution("seedance2.5 720p\nseedance2.0 480p")


if __name__=='__main__':
    unittest.main()
