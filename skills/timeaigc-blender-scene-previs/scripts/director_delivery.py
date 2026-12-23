"""Optional local media stage for formal director versions. Always rebuild both videos from the audited PNGs."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from fractions import Fraction
from pathlib import Path
import json
import shutil
import subprocess
import tempfile
import time

from director_model import require,atomic
from mp4_timing import compare

HIDE=getattr(subprocess,"CREATE_NO_WINDOW",0)


def process(cmd):
    p=subprocess.run([str(v) for v in cmd],capture_output=True,timeout=1800,creationflags=HIDE)
    require(not p.returncode,p.stderr.decode('utf8','replace')[-800:] or "本机视频工具运行失败")
    return p.stdout


def encode_pair(root,spec,review_height,log):
    """No review-only trial media is used here. Publish only a complete, decoded, time-aligned pair."""
    ff,probe=shutil.which('ffmpeg'),shutil.which('ffprobe')
    if not ff or not probe:return None
    count,fps,width=spec['frame_count'],spec['fps'],spec['width']
    start=time.monotonic()
    outputs=['clean.mp4','review.mp4','decoded-clean','decoded-review']
    require(not any((root/name).exists() for name in outputs),"正式版输出已存在")
    try:
        with tempfile.TemporaryDirectory(dir=root,prefix='.delivery-') as tmp:
            stage=Path(tmp)
            def convert(item):
                kind,height=item
                src=root/('frames' if kind=='clean' else 'review_frames')
                movie=stage/(kind+'.mp4')
                decoded=stage/('decoded-'+kind)
                decoded.mkdir()
                opts=[ff,'-nostdin','-v','error','-xerror','-threads','4']
                process(opts+['-framerate',fps,'-start_number',1,'-i',src/'%05d.png',
                    '-frames:v',count,'-an','-c:v','libx264','-threads','4','-preset','veryfast',
                    '-crf','10','-pix_fmt','yuv420p','-bf','0','-g',fps,'-movflags','+faststart',movie])
                streams=json.loads(process([probe,'-v','error','-count_frames','-show_entries',
                    'stream=codec_type,codec_name,width,height,avg_frame_rate,nb_read_frames',
                    '-of','json',movie]))['streams']
                require(len(streams)==1 and streams[0]['codec_name']=='h264' and streams[0]['codec_type']=='video',
                        "正式版须为无声 H.264 单视频轨")
                stream=streams[0]
                rate=Fraction(stream['avg_frame_rate'])
                require(rate==fps and int(stream['nb_read_frames'])==count and
                        (stream['width'],stream['height'])==(width,height),"完整解码的帧数、画幅或 fps 不符")
                process(opts+['-i',movie,'-map','0:v:0','-fps_mode','passthrough','-threads','4','-pix_fmt','rgb24',
                            '-compression_level','1','-start_number','1',decoded/'frame-%04d.png'])
                require(sorted(p.name for p in decoded.glob('*.png'))==
                        sorted(f'frame-{i+1:04d}.png' for i in range(count)),"解码序列不完整")
                atomic(decoded/'probe.json',dict(frames=int(stream['nb_read_frames']),fps=float(rate),
                       width=stream['width'],height=stream['height']))
                return stream
            with ThreadPoolExecutor(max_workers=2) as pool:
                streams=list(pool.map(convert,[('clean',spec['height']),('review',review_height)]))
            compare(stage/'clean.mp4',stage/'review.mp4',fps,count)
            atomic(log,dict(encoder='libx264',crf=10,streams=streams,seconds=round(time.monotonic()-start,3)))
            for name in outputs:(stage/name).rename(root/name)
        return 'libx264 CRF 10'
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError,KeyError,TypeError,ZeroDivisionError) as exc:
        if any((root/name).exists() for name in outputs):raise
        atomic(log,dict(fallback='Blender',reason=str(exc)[:900]))
        return None
