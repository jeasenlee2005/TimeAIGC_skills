"""Use the bundled C++ Motion Guide adapters, never C++ supplied by a scene."""
from concurrent.futures import ThreadPoolExecutor
from collections import deque
from pathlib import Path
import hashlib
import platform
import json
import os
import shutil
import struct
import subprocess
import tempfile
import numpy as np
from PIL import Image
from render_audit import sha, write, read, check

SOURCE=Path(__file__).resolve().parent/'cpp'


def ensure_compiled(cache,cxx,device):
    check(device in ('cpu','d3d11'),'invalid cpp device')
    check(os.name=='nt' or device=='cpu','Direct3D 11 requires Windows. Explicitly select --cpp-device cpu')
    files=['track.cpp','api.hpp',device+'.cpp']
    if device=='d3d11':
        files.append('preview.hlsl')
    identity=[platform.system(),platform.machine(),device,[(k,sha(SOURCE/k)) for k in files],sha(__file__)]
    key=hashlib.sha256(json.dumps(identity).encode('utf-8')).hexdigest()
    dest=cache/'cpp'/key[:24]
    exe=dest/('guide.exe' if os.name=='nt' else 'guide')
    manifest=dest/'build.json'
    if exe.is_file() and manifest.is_file():
        info=read(manifest)
        if info.get('code_key')==key and sha(exe)==info.get('executable_sha256'):
            return {**info,'binary':str(exe),'compile_cache_hit':True}
        raise ValueError('Unexpected C++ binary digest; choose a clean --cache-dir')
    candidates=[cxx] if cxx else ['clang++','g++','c++','cl','zig']
    compiler=next((p for name in candidates if (p:=shutil.which(str(name)))),None)
    check(compiler,'Need C++17: Zig c++, MSVC developer shell, GCC, or Clang. Use --cxx <executable>')
    dest.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=dest) as tmp:
        folder=Path(tmp)
        for f in files:
            shutil.copyfile(SOURCE/f,folder/f)
        name=Path(compiler).stem.lower()
        src=['track.cpp',device+'.cpp']
        if name in ('cl','clang-cl'):
            command=[compiler,'/nologo','/std:c++17','/O2','/EHsc','/MT',*src,'/Fe:'+exe.name]
            if device=='d3d11':
                command+=['d3d11.lib','d3dcompiler.lib','dxgi.lib']
        else:
            command=[compiler]
            if name=='zig':
                command+=['c++']
            command+=['-std=c++17','-O2','-DNDEBUG',*src,'-o',exe.name]
            if device=='d3d11':
                command+=['-ld3d11','-ld3dcompiler_47','-ldxgi']
            if os.name!='nt':
                command+=['-pthread']
        result=subprocess.run(command,cwd=folder,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        (dest/'compile.log').write_bytes(result.stdout)
        if result.returncode:
            raise RuntimeError('C++ compilation failed. See '+str(dest/'compile.log')+'\n'+
                               result.stdout[-1700:].decode('utf8','replace'))
        info={'code_key':key,'device':device,'compiler':name,
              'executable_sha256':sha(folder/exe.name)}
        write(folder/'build.json',info)
        os.replace(folder/exe.name,exe)
        os.replace(folder/'build.json',manifest)
    return {**info,'binary':str(exe),'compile_cache_hit':False}


def triangles(path,group,expected):
    """Read only the evaluated mesh profile produced by render_bundle, not arbitrary glTF."""
    b=path.read_bytes()
    magic,version,length,head,kind=struct.unpack_from('<4s4I',b)
    check((magic,version,length,kind)==(b'glTF',2,len(b),0x4e4f534a),'invalid GLB header')
    doc=json.loads(b[20:20+head])
    n=expected*3
    size=n*12
    check(doc['asset']['generator']=='timeaigc-glb-1' and doc['bufferViews']==[
        {'buffer':0,'byteOffset':offset,'byteLength':size,'target':34962} for offset in (0,size)],
        'unsupported mesh layout')
    check(struct.unpack_from('<I4s',b,20+head)==(2*size,b'BIN\x00') and len(b)==28+head+size*2,
          'inconsistent binary length')
    a=np.frombuffer(b,dtype='<f4',offset=28+head).reshape(2,expected,3,3)
    check(np.isfinite(a).all() and (a[1]>=0).all() and (a[1]<=1).all(), 'invalid geometry values')
    linear=a[1,:,0,:]
    rgb=np.rint(255*np.where(linear<.0031308,12.92*linear,1.055*linear**(1/2.4)-.055)).astype('<u4')
    packed=np.empty((expected,11),dtype='<f4')
    packed[:,:3]=a[0,:,0,:]
    packed[:,4:7]=a[0,:,1,:]
    packed[:,8:]=a[0,:,2,:]
    packed.view('<u4')[:,3]=(rgb[:,0]<<16)|(rgb[:,1]<<8)|rgb[:,2]
    packed.view('<u4')[:,7]=group
    return packed.tobytes()


def packet(stream,root,bundle,track):
    w,h=track['width'],track['height']
    meshes=bundle['meshes']
    check(sum(m['triangles'] for m in meshes)<=4_000_000 and w*h<=16_777_216,
          'C++ renderer limit exceeded. Use Blender')
    stream.write(struct.pack('<5I',0x33564154,w,h,len(track['frames']),len(meshes)))
    for i,m in enumerate(meshes):
        stream.write(struct.pack('<I',m['triangles']))
        stream.write(triangles(root/m['file'],i,m['triangles']))
    for f in track['frames']:
        stream.write(struct.pack('<15f',*f['camera'],f['focal_px'],f['near'],f['far']))
        for pose in f['actors']:
            stream.write(struct.pack('<12f',*pose))
    stream.seek(0)


def draw(info,root,bundle,track,logs):
    w,h=track['width'],track['height']
    size=w*h*3
    def save(i,b):
        with (root/'frames'/f'{i:05d}.png').open('xb') as out:
            Image.frombytes('RGB',(w,h),b).save(out,format='PNG',compress_level=2)
    check(sha(info['binary'])==info['executable_sha256'],'compiled renderer changed')
    log=logs/'cpp.log'
    n=len(track['frames'])
    with tempfile.TemporaryFile(dir=logs) as inp, log.open('xb') as err:
        packet(inp,root,bundle,track)
        proc=subprocess.Popen([info['binary']],stdin=inp,stdout=subprocess.PIPE,stderr=err,cwd=SOURCE)
        try:
            queue=deque()
            with ThreadPoolExecutor(max_workers=3) as pool:
                for index in range(1,n+1):
                    buf=proc.stdout.read(size)
                    check(len(buf)==size, f'Incomplete C++ frame {index}. See {log}')
                    queue.append(pool.submit(save,index,buf))
                    if len(queue)>=4:
                        queue.popleft().result()
                while queue:
                    queue.popleft().result()
            check(not proc.stdout.read(1) and proc.wait(timeout=60)==0,'unexpected C++ stream end')
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdout.close()
    lines=log.read_text(encoding='utf8',errors='replace').splitlines()
    device=next((line.split(': ',1)[-1] for line in lines if line.startswith('Hardware adapter:')),None)
    check(device,'Missing C++ device report')
    return {'device':device,'driver':info['device'],'rendered':n,'samples':4,
            'counts':[m['triangles'] for m in bundle['meshes']],'executable_sha256':info['executable_sha256'],
            'code_key':info['code_key']}
