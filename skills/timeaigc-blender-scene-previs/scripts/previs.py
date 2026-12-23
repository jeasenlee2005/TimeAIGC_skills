"""TimeAIGC v2.3. One backend per invocation, one isolated output version per clip."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from environment import ensure, invalidate
from render_audit import read, write, sha, check, verify_bundle, finish_render

SCRIPTS = Path(__file__).resolve().parent
ENGINES = ('blender','three','cpp')


def logged(args,path):
    started=time.perf_counter()
    with path.open('xb') as f:
        result=subprocess.run([str(i) for i in args],stdout=f,stderr=subprocess.STDOUT)
    if result.returncode:
        err=path.read_bytes().decode('utf8','replace')[-1800:]
        raise RuntimeError(f"Process failed ({result.returncode}), see {path}\n{err}")
    return round(time.perf_counter()-started,4)


def render(a,info):
    from scene_binding import bind_scene
    from character_registry import resolve_clip_actors
    from scene_spec import validate
    project=a.project_root.resolve()
    folder=a.out.resolve()
    check(folder.is_relative_to(project) and folder!=project,'Use a new version directory under --project-root')
    check(not folder.exists(),'Output exists. Use a new version, never overwrite a take')
    check(a.frames_only or info.get('font'), 'Supply --font with a CJK font to build both videos')
    d=read(a.spec)
    chosen=[c for c in d.get('clips',[]) if a.clip is None or c['id']==a.clip]
    check(len(chosen)==1,'Choose exactly one clip with --clip')
    clip=chosen[0]
    name=clip['id']
    # Validate subject, identifiers, actual version, time ranges and paths before rendering.
    binding=bind_scene(project,d['scene_id'],a.scene_blend)
    source=project/binding['path']
    actors,_=resolve_clip_actors(project,clip['actors'],scene_id=d['scene_id'])
    validate({**d,'clips':[{**clip,'actors':actors}]})
    w,h=clip.get('width',960),clip.get('height',540)
    check(all(type(k) is int and 16<=k<=8192 and k%2==0 for k in (w,h)), 'Use even dimensions in 16..8192')
    check(round(clip['duration']*clip.get('fps',12))>=2,'Two or more frames needed for timing validation')
    logs=folder/'logs'
    logs.mkdir(parents=True,exist_ok=False)
    stage=folder/'build'
    root=stage/name
    opts=[info['blender'],'--background','--factory-startup','--disable-autoexec','--python-exit-code','1',
          '--python',SCRIPTS/'build_scene.py','--','--capture',a.backend,'--spec',a.spec.resolve(),
          '--project-root',project,'--scene-blend',source,'--out',stage,'--clip',name,
          '--geometry-cache',a.cache_dir,'--render','clips' if a.backend=='blender' else 'none']
    if getattr(a,'director_delivery',False) and a.backend=='blender':
        opts.append('--director-animation')
    if a.allow_warnings:
        opts.append('--allow-warnings')
    timing={}
    try:
        timing['blender_build_including_native_render_s']=logged(opts,logs/'build.log')
    except (OSError, RuntimeError):
        invalidate(info)
        raise
    spec=read(root/'timeline-v2.json')
    bundle,track=verify_bundle(root,spec,a.backend)
    started=time.perf_counter()
    try:
        if a.backend=='three':
            logged([info['node'],SCRIPTS/'three_render.mjs',info['three_runtime'],info['browser'],root],
                   logs/'three.log')
            report=json.loads((logs/'three.log').read_text(encoding='utf-8').strip().splitlines()[-1])
            report['script_sha256']=sha(SCRIPTS/'three_render.mjs')
        elif a.backend=='cpp':
            from cpp_render import draw
            report=draw(info,root,bundle,track,logs)
        else:
            report={'device':'Blender Workbench','version':bundle['blender'],'rendered':len(track['frames'])}
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        invalidate(info)
        raise
    timing['external_render_s']=round(time.perf_counter()-started,4) if a.backend!='blender' else 0
    started=time.perf_counter()
    finish_render(root,a.backend,report)
    timing['frame_check_s']=round(time.perf_counter()-started,4)
    result={'status':'frames-ready','backend':a.backend,'clip':name,'root':str(root),
            'frames':len(track['frames']),'fps':track['fps'],'runtime':report,'environment':info,
            'scene_cache_hit':bundle['meshes'][0]['cache_hit'] if bundle['meshes'] else None,
            'timing':timing,'warnings':read(stage/'manifest.json')['warnings'][name]}
    write(folder/'render-summary.json',result)
    if not a.frames_only:
        audit=[info['blender'],'--background','--factory-startup','--disable-autoexec','--python-exit-code','1',
               '--python',SCRIPTS/'validate_blend.py','--','--output',root]
        timing['saved_project_audit_s']=logged(audit,logs/'saved-project.log')
        verified=read(root/'blend-validation.json')
        check(verified.get('passed') and verified['saved_camera_samples_checked']==len(track['frames']),
              'saved project does not reproduce this clip')
        cmd=[sys.executable,SCRIPTS/'run_pipeline.py','--project-root',project,'--rendered-dir',root,
             '--timeline',root/'timeline-v2.json','--font',info['font'],'--blender',info['blender'],
             '--mode',a.mode,'--panel-height',a.panel_height]
        if getattr(a,'director_delivery',False):
            cmd.append('--director-media')
        timing['package_and_decode_s']=logged(cmd,logs/'package.log')
        result.update(status='media-verified-needs-visual-review',
                      clean_sha256=sha(root/'clean.mp4'),review_sha256=sha(root/'review.mp4'))
        write(folder/'render-summary.json',result)
    summary = {k:result[k] for k in ('status','backend','clip','root','frames','fps','timing','scene_cache_hit','warnings')}
    if not a.frames_only and not getattr(a,'director_delivery',False):
        from clip_index import after_render
        summary['clip_index'] = after_render(project, a.cache_dir)
    return summary


def main():
    if sys.argv[1:2] == ['clips']:
        from clip_cli import main as clips
        return clips(sys.argv[2:])
    if sys.argv[1:2] == ['desk']:
        from director import main as start_desk
        return start_desk(sys.argv[2:])
    p=argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument('action',choices=['doctor','render'])
    p.add_argument('--backend',required=True,choices=ENGINES)
    p.add_argument('--project-root',type=Path)
    p.add_argument('--spec',type=Path)
    p.add_argument('--out',type=Path)
    p.add_argument('--clip')
    p.add_argument('--scene-blend',help='Optional exact path of the indexed scene')
    p.add_argument('--blender',default=os.getenv('TIMEAIGC_BLENDER'))
    p.add_argument('--font',type=Path,default=os.getenv('TIMEAIGC_FONT'))
    p.add_argument('--cache-dir',type=Path,default=Path(os.environ.get('TIMEAIGC_PREVIS_CACHE',
                                                    Path.home()/'.cache'/'timeaigc-previs'/'v23')))
    p.add_argument('--node',default=os.getenv('TIMEAIGC_NODE'))
    p.add_argument('--browser',default=os.getenv('TIMEAIGC_BROWSER'))
    p.add_argument('--cxx',default=os.environ.get('TIMEAIGC_CXX'))
    p.add_argument('--cpp-device',choices=['cpu','d3d11'])
    p.add_argument('--setup',action='store_true',help='Allow isolated setup of missing dependencies for this backend')
    p.add_argument('--refresh',action='store_true',help='Force a two-frame verification even on a cache hit')
    p.add_argument('--allow-warnings',action='store_true',help='Only after reviewing the specific geometric warnings')
    p.add_argument('--director-delivery',action='store_true',help=argparse.SUPPRESS)
    p.add_argument('--frames-only',action='store_true',help='Diagnostic build only. Not eligible for generation')
    p.add_argument('--mode',choices=['compact','expanded'],default='compact')
    p.add_argument('--panel-height',default='auto')
    a=p.parse_args()
    if a.cpp_device and a.backend!='cpp':
        p.error('--cpp-device requires --backend cpp')
    a.cpp_device=a.cpp_device or ('d3d11' if os.name=='nt' else 'cpu')
    if a.action=='render' and not (a.project_root and a.out and a.spec):
        p.error('render needs --project-root, --spec and --out')
    a.cache_dir=a.cache_dir.expanduser().resolve()
    if a.action=='render':
        check(a.spec.is_file() and a.project_root.is_dir(),'Missing project root or spec')
        output=a.out.resolve()
        check(output.is_relative_to(a.project_root.resolve()) and not output.exists(),
              'Use a new version directory under --project-root')
        check(not a.cache_dir.is_relative_to(output),'Keep the runtime cache outside the output')
    info=ensure(a)
    if a.action=='doctor':
        result=info
    else:
        result=render(a,info)
        if info.get('compatibility_note'):
            result['compatibility_note']=info['compatibility_note']
        result.update(environment_action=info['environment_action'],installed=info['installed'])
    print(json.dumps(result,ensure_ascii=False))


if __name__=='__main__':
    try:
        main()
    except (ValueError,RuntimeError,OSError,subprocess.SubprocessError,ImportError) as exc:
        print(json.dumps(dict(status='failed',reason=str(exc)),ensure_ascii=False),file=sys.stderr)
        raise SystemExit(1)
