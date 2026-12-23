"""Selected-backend readiness. Cache entries are verification receipts, never a source of commands."""
import contextlib
import datetime
import hashlib
import json
import os
from pathlib import Path
import platform
import socket
import sys
import tempfile
import time

from render_audit import sha, read, check
from runtime_deps import SCRIPTS, python_deps, cpp_runtime, cjk_font
from runtime_tools import resolve, three_runtime, setup_three
from environment_smoke import run_smoke

VERSION='2.3'
SCHEMA='timeaigc-environment/1'


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds')


def system_identity():
    # Store no login name, serial or network address. A copied cache must be probed again.
    details=[platform.system(),platform.machine(),platform.release(),socket.gethostname()]
    return {'platform':details[0], 'architecture':details[1],
            'host':hashlib.sha256(json.dumps(details).encode()).hexdigest()[:24]}


def key_for(backend, device):
    return backend+':'+device if backend=='cpp' else backend


def signature(info):
    js=info['backend']=='three'
    common=['previs.py','environment.py','runtime_deps.py','runtime_tools.py','environment_smoke.py',
            'build_scene.py','validate_blend.py','render_audit.py','render_bundle.py','blender_video.py']
    files=common+(['three_render.mjs','three/package-lock.json'] if js else [])
    libs=['numpy','PIL.Image','PIL.ImageFont']
    paths={k:info[k] for k in ('blender','font','node','browser','binary') if k in info}
    paths.update(python=sys.executable,**{m:sys.modules[m].__file__ for m in libs})
    def stamp(p):
        path=Path(p)
        st=path.stat()
        return [str(path.resolve()),st.st_size,st.st_mtime_ns]
    return {'versions':{k:info[k] for k in ('python','pillow','numpy','node_version','device','three_runtime',
                            'code_key','executable_sha256','js_digest') if k in info},
            'files':{k:stamp(v) for k,v in paths.items()},
            'code':hashlib.sha256(''.join(sha(SCRIPTS/f) for f in files).encode()).hexdigest()}


@contextlib.contextmanager
def cache_lock(path):
    """Process-scoped OS lock. Released even after a crashed setup."""
    path.parent.mkdir(exist_ok=True,parents=True)
    check(path.resolve().parent==path.parent,'Unsafe environment lock')
    with path.open('a+b') as f:
        if not f.tell():
            f.write(b'\0')
            f.flush()
        if os.name=='nt':
            import msvcrt
            lock=lambda: msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            unlock=lambda: msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
        else:
            import fcntl
            lock=lambda: fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
            unlock=lambda: fcntl.flock(f.fileno(),fcntl.LOCK_UN)
        until=time.monotonic()+900
        while True:
            try:
                f.seek(0)
                lock()
                break
            except (BlockingIOError,PermissionError):
                if time.monotonic()>until:
                    raise TimeoutError('Environment setup is busy. Retry the same cache later.')
                time.sleep(.2)
        try:
            yield
        finally:
            f.seek(0)
            unlock()


def save(path,state):
    check(path.resolve()==path,'Environment record must be a plain file in the cache')
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        new=Path(tmp)/'state'
        new.write_text(json.dumps(state,ensure_ascii=False,indent=2,allow_nan=False)+'\n','utf8')
        os.replace(new,path)


def load(path):
    fresh={'schema':SCHEMA,'skill_version':VERSION,**system_identity(),'backends':{}}
    if not path.exists():
        return fresh,'first'
    check(path.resolve()==path and path.is_file(), 'Invalid environment record path')
    try:
        data=read(path)
    except ValueError:
        data=None
    else:
        if not isinstance(data,dict) or not str(data.get('schema','')).startswith('timeaigc-environment/'):
            raise ValueError('Choose a dedicated --cache-dir. Found an unrelated environment.json.')
    if not (isinstance(data,dict) and isinstance(data.get('backends'),dict)
            and all(isinstance(v,dict) for v in data['backends'].values())):
        # A partial or edited file is never treated as a successful run.
        path.rename(path.with_name('environment.invalid-'+str(time.time_ns())+'.json'))
        return fresh,'invalid-record'
    if any(data.get(k)!=fresh[k] for k in fresh if k!='backends'):
        return fresh,'platform-or-version'
    return data,'new-backend'


def valid_time(value):
    try:
        return isinstance(value,str) and datetime.datetime.fromisoformat(value).tzinfo is not None
    except ValueError:
        return False


def valid_probe(result):
    return (isinstance(result,dict) and result.get('frames')==2 and result.get('h264_roundtrip') is True
            and result.get('project_reopened') is True and bool(result.get('device')) and bool(result.get('blender')))


def provision(a,changed):
    check(sys.version_info>=(3,11) and not sys.flags.optimize,'Use Python 3.11+ without -O')
    cache=a.cache_dir
    if a.backend=='cpp':
        check(a.cpp_device=='cpu' or platform.system()=='Windows','Direct3D 11 requires Windows, use --cpp-device cpu')
    python_deps(cache,a.setup,changed)
    from PIL import Image, ImageFont
    import numpy
    info={'backend':a.backend,'blender':resolve('blender',a.blender,cache,a.setup,changed),
          'font':str(cjk_font(cache,a.font,a.setup,changed)),
          'python':sys.version.split()[0],'pillow':Image.__version__,'numpy':numpy.__version__}
    if a.backend=='three':
        info.update(three_runtime(cache,a.node,a.browser,a.setup,changed))
    elif a.backend=='cpp':
        info.update(cpp_runtime(cache,a.cxx,a.cpp_device,a.setup,changed))
    return info


def ensure(a):
    cache=a.cache_dir
    record=cache/'environment.json'
    key=key_for(a.backend,a.cpp_device)
    with cache_lock(cache/'.setup.lock'):
        state,reason=load(record)
        records=state['backends']
        previous=records.get(key,{})
        changed=['python'] if os.environ.get('TIMEAIGC_BOOTSTRAPPED_PYTHON')=='1' else []
        try:
            info=provision(a,changed)
            stamp=signature(info)
            if previous:
                reason='dependency-change' if previous.get('ready') else 'retry'
            if a.refresh:
                reason='forced'
            elif (not changed and previous.get('ready') is True and previous.get('signature')==stamp
                  and valid_time(previous.get('verified_at')) and valid_probe(previous.get('smoke'))):
                reason='reuse'
            if reason=='reuse':
                entry=previous
            else:
                def probe():
                    with tempfile.TemporaryDirectory(prefix='.probe-',dir=cache) as tmp:
                        return run_smoke(a.backend,info,Path(tmp))
                try:
                    result=probe()
                except RuntimeError as error:
                    # A missing transitive JS file can leave package.json intact. Limit repair
                    # to a module-loading error, never retry GPU, scene or browser failures.
                    if not (a.setup and a.backend=='three' and 'three-deps' not in changed and
                            any(s in str(error) for s in ('ERR_MODULE_NOT_FOUND','MODULE_NOT_FOUND'))):
                        raise
                    folder,digest=setup_three(cache,info['node'],True,changed,force=True)
                    info.update(three_runtime=str(folder),js_digest=digest)
                    stamp=signature(info)
                    result=probe()
                check(valid_probe(result),'Incomplete renderer self-test')
                entry={'ready':True,'verified_at':now(),'signature':stamp,'smoke':result}
                records[key]=entry
                save(record,state)
        except Exception as exc:
            records[key]={'ready':False,'attempted_at':now(),'error_type':type(exc).__name__}
            save(record,state)
            raise
        info.update(ready=True,environment_key=key,environment_file=str(record),
                    environment_action=reason,installed=changed,verified_at=entry['verified_at'],
                    smoke=entry['smoke'])
        if str(entry['smoke']['blender']).startswith('4.'):
            info['compatibility_note']='Blender 4.x may not preserve features of 5.x scenes. Use a compatible source copy and inspect the result.'
        return info


def invalidate(info):
    """A real renderer failure invalidates only the corresponding cached probe."""
    path=Path(info['environment_file'])
    with cache_lock(path.parent/'.setup.lock'):
        if not path.is_file():
            return
        state,_=load(path)
        key=info['environment_key']
        entry=state['backends'].get(key)
        if entry and entry.get('verified_at')==info['verified_at']:
            state['backends'][key]={'ready':False,'attempted_at':now(),'error_type':'RenderFailure'}
            save(path,state)
