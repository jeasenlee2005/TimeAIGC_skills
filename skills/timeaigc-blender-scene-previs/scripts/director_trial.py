"""Review-only, incremental camera takes. Never issue a formal manifest or modify a source frame."""
from __future__ import annotations

import os
import hashlib
import json
from pathlib import Path
import re
import secrets
import shutil
from types import SimpleNamespace
import subprocess
import tempfile
import time

from director_model import require, regular, atomic, now, motion_report
from director_camera import gl_frame
from motion_track import sample
from render_audit import check_packaging, check_receipt, read, sha

HERE=Path(__file__).resolve().parent
HIDE=getattr(subprocess,'CREATE_NO_WINDOW',0)
ENGINES={"three":"Three.js","cpp":"C++","blender":"Blender"}


def digest(value):
    def normalize(x):
        if isinstance(x,dict):
            return {k:normalize(v) for k,v in x.items()}
        if isinstance(x,list):
            return list(map(normalize,x))
        # JSON round trips through the browser collapse integral floats.
        return int(x) if type(x) is float and x.is_integer() else x
    encoded=json.dumps(normalize(value),sort_keys=True,separators=(',',':'),allow_nan=False).encode()
    return hashlib.sha256(encoded).hexdigest()


def root(series,take):
    return regular(take.project,series.dir/'试拍'/f'v{take.version:03d}')


def job_dir(series,take,key):
    require(isinstance(key,str) and re.fullmatch('[a-f0-9]{16}',key),"试拍编号无效")
    return regular(take.project,root(series,take)/key)


def media(series,take,key,frame=None):
    folder=job_dir(series,take,key)
    if frame is not None:
        require(type(frame) is int and 0<=frame<len(take.track["frames"]),"试拍帧号错误")
    return regular(folder,folder/("trial.mp4" if frame is None else f"frames/{frame+1:05d}.png"))


def read_trial(series,take):
    """A single recent result is eligible for reuse. Invalid, stale or incomplete caches miss."""
    try:
        pointer=regular(take.project,root(series,take)/'latest.json')
        if not pointer.is_file():
            return None
        key=read(pointer)['key']
        folder=job_dir(series,take,key)
        meta=regular(folder,folder/'trial.json')
        info=read(meta)
        if (info.get('purpose')!='review-only' or info['source']!=take.digest or
                info['series']!=series.key or info['version']!=take.version or info['key']!=key
                or info['backend']!=take.backend or info['videoSHA']!=sha(media(series,take,key))
                or len(info['poses'])!=len(info['hashes']) or len(info['poses'])!=len(take.track['frames'])):
            return None
        return info
    except (TypeError,KeyError,ValueError,OSError,AttributeError):
        return None


def public(info):
    return {k:info[k] for k in ('key','backend','changed','rendered','reused','cached','count','elapsed',
                                'created','purpose','environment','encoder','focus','views')}


def current_trial(series,take,edits):
    if not edits['shots']:
        return None
    info=read_trial(series,take)
    if info and info.get('controlSHA')==digest(edits['shots']):
        return public(info)
    return None


def activate(series,take,info):
    # Publish only after the same revision has been committed as the current draft.
    atomic(root(series,take)/'latest.json',dict(key=info['key']))


def environment(take,options):
    from environment import ensure
    fields={}
    for key in ('node','browser','font','blender','cxx'):
        fields[key]=getattr(options,key,None) or os.getenv("TIMEAIGC_"+key.upper())
    if fields['font']:
        fields['font']=Path(fields['font'])
    driver=getattr(options,'cpp_device',None)
    if not driver and take.backend=='cpp':
        driver=read(take.root/'render-evidence.json').get('runtime',{}).get('driver')
    return ensure(SimpleNamespace(backend=take.backend,cpp_device=driver or ('d3d11' if os.name=='nt' else 'cpu'),
                  cache_dir=options.cache_dir,refresh=False,setup=options.setup,**fields))


def run(cmd,timeout=600,limit=1300):
    proc=subprocess.run([str(x) for x in cmd],capture_output=True,timeout=timeout,creationflags=HIDE)
    if proc.returncode:
        err=(proc.stdout+proc.stderr).decode('utf8','replace')
        raise RuntimeError(err[-limit:].strip() or "试拍工具退出，原片与草稿保留")
    return proc.stdout.decode('utf8','replace')


def encoder(seq,output,count,w,h,fps,info,progress):
    ff=shutil.which('ffmpeg')
    if ff:
        try:
            run([ff,'-nostdin','-v','error','-xerror','-framerate',fps,'-start_number','1',
                 '-i',seq/'%05d.png','-frames:v',count,'-an','-c:v','libx264','-threads','4',
                 '-preset','veryfast','-crf','14','-pix_fmt','yuv420p','-movflags','+faststart',output])
            progress("核对试拍帧数与时间码")
            report=run([ff,'-nostdin','-v','error','-xerror','-i',output,'-map','0:v:0','-f','framemd5','-'])
            pts=[int(r.split(',')[2]) for r in report.splitlines() if r and not r.startswith('#')]
            require(pts==list(range(count)) and f'#tb 0: 1/{fps}' in report and
                    f'#dimensions 0: {w}x{h}' in report,"试拍视频的帧数、分辨率或时间码有误")
            return 'ffmpeg'
        except (OSError,RuntimeError,subprocess.TimeoutExpired):
            output.unlink(missing_ok=True)
    progress("使用本机 Blender 合成与检查试拍")
    prefix=[info['blender'],'--background','--factory-startup','--disable-autoexec','--python-exit-code','1',
            '--python',HERE/'blender_video.py','--']
    params=['--fps',fps,'--width',w,'--height',h,'--frames',count]
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        probe=Path(temp)/'check'
        run(prefix+['encode','--input',seq,'--output',output]+params)
        run(prefix+['decode','--input',output,'--output',probe]+params)
        require(output.is_file() and len(list(probe.glob('*.png')))==count,"试拍视频解码不完整")
    return 'blender'


def render_subset(take,info,selected,work):
    frames=work/'frames'
    frames.mkdir()
    if take.backend=='blender':
        unit=read(take.root/'render-evidence.json')['scene_units']['meters_per_blender_unit']
        rows=[dict(frame=row['frame'],camera=cam,pose=row['camera']) for cam,row in selected]
        atomic(work/'work.json',dict(unit=unit,rows=rows))
        run([info['blender'],'--background','--factory-startup','--disable-autoexec','--python-exit-code',1,
             '--python',HERE/'director_frames.py','--',take.root,work],timeout=1800)
        report=read(work/'rendered.json')
        require(report['frames']==[q['frame'] for q in rows],"Blender 试拍漏帧")
        return {'device':report['engine'],'rendered':len(rows),'version':report['version']}
    track={**take.track,'frames':[{**row,'frame':i} for i,(_,row) in enumerate(selected)]}
    bundle=take.bundle
    if take.backend=='cpp':
        from cpp_render import draw
        # draw() reads the meshes and writes frames under its own root.
        for m in bundle['meshes']:
            shutil.copyfile(take.root/m['file'],work/m['file'])
        report=draw(info,work,bundle,track,work)
    else:
        for m in bundle['meshes']:
            shutil.copyfile(take.root/m['file'],work/m['file'])
        atomic(work/'motion.json',track)
        atomic(work/'bundle.json',{**bundle,'motion_sha256':sha(work/'motion.json')})
        log=run([info['node'],HERE/'three_render.mjs',info['three_runtime'],info['browser'],work],timeout=900)
        report=json.loads(log.strip().splitlines()[-1])
    require(report['counts']==[m['triangles'] for m in bundle['meshes']] and
            report['rendered']==len(selected),"试拍的模型或渲染帧数与任务不符")
    return report


def trial(series,take,edits,options,progress,*,spec=None,reuse=None):
    """Reuse unchanged bound frames and previously sampled poses. Write a complete review movie."""
    started=time.monotonic()
    progress("核对项目、演员和路径")
    edits=take.clean_edits(edits)
    if spec is None:
        spec=take.revised(edits)
    hints=motion_report(take,spec,edits['shots'])
    require(not hints, "试拍前请复核相机突跳，先在实时取景调整路径。" +
            "，".join(take.shots[item['shot']]['id']+' · '+str(item['frame'])+' 帧 · '+item['issue'] for item in hints))
    require(sha(regular(take.root,take.root/'clean.mp4'))==take.manifest['files']['clean_video']['sha256'],
            "基准视频已变化，请重新打开工程")
    check_receipt(take.root,take.timeline,take.manifest)
    check_packaging(take.root,take.timeline)
    for member in take.bundle['meshes']:
        regular(take.root,take.root/member['file'])
    regular(take.root,take.root/'previs.blend')
    clip=next(c for c in spec['clips'] if c['id']==take.ident)
    fps=take.timeline['fps']
    count=len(take.track['frames'])
    w,h=take.timeline['width'],take.timeline['height']
    progress("检查 "+ENGINES[take.backend]+" 的本机环境")
    info=environment(take,options)
    from PIL import Image
    stamp=digest([take.digest,take.manifest['source_timeline_sha256'],take.backend,
                  {k:info.get(k) for k in ('environment_key','verified_at','code_key','js_digest')},
                  [sha(HERE/name) for name in ('director_trial.py','director_frames.py','director_camera.py','motion_track.py')]])
    old=reuse or read_trial(series,take)
    if not old or old.get('stamp')!=stamp:
        old=None
    controls=edits['shots']
    changed=sorted(map(int,controls))
    poses,draws,copies,deps,hashes=[],[],[],{},[]
    tasks={}
    parent=root(series,take)
    parent.mkdir(parents=True,exist_ok=True)
    key=secrets.token_hex(8)
    dest=job_dir(series,take,key)
    reused=cached=0
    views={}
    focus=None
    with tempfile.TemporaryDirectory(prefix='.build-',dir=parent) as tmp:
        folder=Path(tmp)
        stage=folder/'result'
        seq=stage/'frames'
        seq.mkdir(parents=True)
        for i,shot in enumerate(take.shots):
            source=take.clip['shots'][i]
            new=clip['shots'][i]
            length=shot['end']-shot['start']
            counters={'new':0,'source':0,'cache':0,'hold':0}
            for f in range(shot['start'],shot['end']):
                local=f-shot['start']
                filename=f'{f+1:05d}.png'
                target=seq/filename
                base=sample(source,local,length)
                cam=sample(new,local,length)
                same=(i not in changed or (all(base[k]==cam[k] for k in ('position','target','lens','roll_degrees'))
                      and (base.get('camera_up')==cam.get('camera_up') or shot['up']==cam.get('camera_up'))))
                previous=None
                if same:
                    previous=regular(take.root,take.root/'frames'/filename)
                    pose_id=None
                    reused+=1
                    counters['source']+=1
                else:
                    gl=gl_frame(take,f,cam,shot['up'])
                    pose_id=digest([cam,gl['actors'],gl['camera'],gl['focal_px'],gl['near'],gl['far']])
                    if old and old['poses'][f]==pose_id:
                        prior=media(series,take,old['key'],f)
                        if prior.is_file() and sha(prior)==old['hashes'][f]:
                            previous=prior
                            cached+=1
                            counters['cache']+=1
                    if previous is None:
                        if focus is None:
                            focus=f
                        # A constant hold can safely reuse a pose in the static mesh renderers.
                        k=pose_id if take.backend!='blender' else (f,pose_id)
                        if k not in tasks:
                            tasks[k]=len(draws)
                            draws.append((cam,gl))
                            counters['new']+=1
                        else:
                            counters['hold']+=1
                        deps[f]=tasks[k]
                if previous:
                    copies.append((previous,target))
                poses.append(pose_id)
            views[shot['id']]=counters
        if old and not draws and digest(controls)==old['controlSHA'] and all(
                q.is_file() and sha(q)==old['hashes'][j] for j in range(count)
                for q in [media(series,take,old['key'],j)]):
            return {**old,'rendered':0,'elapsed':round(time.monotonic()-started,3),
                    'reused':reused,'cached':cached,'views':views,'environment':info['environment_action']}
        progress(f"{ENGINES[take.backend]} · 重算 {len(draws)} 帧 · 复用 {count-len(draws)} 帧")
        start_draw=time.monotonic()
        if draws:
            render=render_subset(take,info,draws,folder)
        else:
            render={'rendered':0}
        end_draw=time.monotonic()
        for orig,target in copies:
            shutil.copyfile(orig,target)
        for f,index in deps.items():
            orig=folder/'frames'/f'{index+1:05d}.png'
            with Image.open(orig) as im:
                require(im.format=='PNG' and im.size==(w,h),"试拍帧尺寸不一致")
                im.verify()
            shutil.copyfile(orig,seq/f'{f+1:05d}.png')
        for f in range(count):
            hashes.append(sha(seq/f'{f+1:05d}.png'))
        require(len(list(seq.glob('*.png')))==count,"试拍帧数缺失")
        progress(f"合成 {count} 帧试拍 · 原片不变")
        movie=stage/'trial.mp4'
        tool=encoder(seq,movie,count,w,h,fps,info,progress)
        record=dict(schema='timeaigc-trial/v1',purpose='review-only',series=series.key,version=take.version,
                    key=key,source=take.digest,controlSHA=digest(controls),poses=poses,hashes=hashes,
                    rendered=len(draws),reused=reused,cached=cached,changed=changed,views=views,
                    focus=focus if focus is not None else take.shots[changed[0]]['start'],
                    elapsed=round(time.monotonic()-started,3),drawTime=round(end_draw-start_draw,3),
                    count=count,backend=take.backend,created=now(),encoder=tool,stamp=stamp,
                    environment=info['environment_action'],runtime=render,videoSHA=sha(movie))
        atomic(stage/'trial.json',record)
        stage.rename(dest)
    return record
