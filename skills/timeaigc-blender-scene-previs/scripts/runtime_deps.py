"""Small private dependencies. Only --setup may fetch wheels, a CJK font or a browser."""
from pathlib import Path
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from render_audit import check, read, sha

SCRIPTS = Path(__file__).resolve().parent
FONT_URL = 'https://raw.githubusercontent.com/notofonts/noto-cjk/Sans2.004/Sans/OTF/SimplifiedChinese/NotoSansCJKsc-Regular.otf'
FONT_SHA = '2c76254f6fc379fddfce0a7e84fb5385bb135d3e399294f6eeb6680d0365b74b'


def managed_dir(cache, name):
    """Do not follow a package staging directory out of the selected cache."""
    directory = cache / name
    check(directory.resolve().is_relative_to(cache.resolve()), 'Unsafe cache path: '+str(directory))
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def promote(src, dest):
    """Publish validated content atomically. Retain the stale private copy for recovery."""
    check(src.parent.resolve().is_relative_to(dest.parent.resolve()), 'Staging directory outside cache')
    check(not dest.is_symlink() and dest.resolve()==dest.parent.resolve()/dest.name,
          'Unexpected cache alias: '+str(dest))
    old = None
    if dest.exists():
        old = Path(tempfile.mkdtemp(prefix='replaced-', dir=dest.parent))/dest.name
        dest.rename(old)
    try:
        src.rename(dest)
    except BaseException:
        if old is not None and not dest.exists():
            old.rename(dest)
        raise


def checked_output(cmd, **kw):
    cmd = [str(x) for x in cmd]
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kw)
    msg = p.stdout.decode('utf8', errors='replace').strip()
    if p.returncode:
        raise RuntimeError(f'{Path(cmd[0]).name} failed ({p.returncode})\n{msg[-1400:]}')
    return msg


def wheel_dir(cache, pkg):
    tag = f'{sys.implementation.cache_tag}-{sys.platform}-{platform.machine()}'
    version = read(SCRIPTS/'runtime-wheels.json')[pkg]['version']
    return cache/'python-libs'/tag/(pkg+'-'+version)


def install_wheel(cache, package, validate):
    """Allow only the platform wheels whose digests ship with the skill. Never run a source build."""
    dest = wheel_dir(cache, package)
    folder = managed_dir(cache, dest.parent.relative_to(cache))
    pins = read(SCRIPTS/'runtime-wheels.json')[package]
    req = package+'=='+pins['version']+''.join(' --hash=sha256:'+v for v in pins['sha256'])
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        staging = Path(tmp)/'modules'
        path = Path(tmp)/'wheels.txt'
        path.write_text(req+'\n', encoding='ascii')
        # A venv created without pip can run pip from Python's bundled wheel without global changes.
        bootstrap = """import sys,runpy,importlib.util
if importlib.util.find_spec('pip') is None:
    import ensurepip,pathlib
    sys.path.insert(0,str(next((pathlib.Path(ensurepip.__file__).parent/'_bundled').glob('pip-*.whl'))))
runpy.run_module('pip', run_name='__main__')
"""
        checked_output([sys.executable,'-I','-B','-c',bootstrap,'--disable-pip-version-check','--isolated',
                        'install','--index-url','https://pypi.org/simple','--require-hashes','--no-deps',
                        '--no-compile','--only-binary=:all:','--target',staging,'-r',path],
                       cwd=tmp, timeout=900)
        check(validate(staging), 'Downloaded '+package+' failed validation')
        promote(staging,dest)
    return dest


def python_deps(cache, setup, changed):
    tests = {
        'pillow': "from PIL import Image, ImageFont, ImageDraw; Image.new('RGB',(1,1)).tobytes()",
        'numpy': "import numpy as np; assert np.zeros((1,)).shape==(1,)",
    }
    def valid(code, *paths):
        add = 'import sys; sys.path[:0]='+repr([str(p) for p in paths])+'; ' if paths else ''
        cmd = [sys.executable,'-B','-X','utf8','-c',add+code]
        return not subprocess.run(cmd, cwd=SCRIPTS, timeout=30, stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL).returncode
    # Use an existing functional interpreter first. Test imports outside this process so a
    # partially imported native module cannot contaminate a subsequent repair.
    def activate(paths):
        selected = list(map(str,paths))
        sys.path[:0] = selected
        # The packaging worker uses the same interpreter in a separate process.
        os.environ['PYTHONPATH']=os.pathsep.join(selected+([os.environ['PYTHONPATH']] if os.getenv('PYTHONPATH') else []))
    probe = '; '.join(tests.values())
    private = [wheel_dir(cache,k) for k in tests if wheel_dir(cache,k).is_dir()]
    if private and valid(probe,*private):
        activate(private)
        return
    if valid(probe):
        return
    selected=[]
    for package,code in tests.items():
        if valid(code):
            continue
        dest = wheel_dir(cache,package)
        if not (dest.is_dir() and valid(code,dest)):
            check(setup, f'Missing or broken {package}. Use --setup for the private cache.')
            dest = install_wheel(cache,package,lambda path: valid(code,path))
            changed.append(package)
        selected.append(str(dest))
    activate(selected)


def font_paths(system):
    if system=='Windows':
        for parent in (Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts',
                       Path(os.environ.get('LOCALAPPDATA',Path.home()))/'Microsoft/Windows/Fonts'):
            for name in ('msyh.ttc','msyh.ttf','simhei.ttf','simsun.ttc'):
                yield parent/name
    elif system=='Darwin':
        for root in (Path('/System/Library/Fonts'),Path('/System/Library/Fonts/Supplemental'),
                     Path('/Library/Fonts'),Path.home()/'Library/Fonts'):
            for name in ('PingFang.ttc','STHeiti Medium.ttc','Hiragino Sans GB.ttc',
                         'Songti.ttc','Arial Unicode.ttf','NotoSansCJKsc-Regular.otf'):
                yield root/name
    else:
        yield Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc')


def cjk_font(cache, explicit, setup, changed):
    from PIL import ImageFont
    def usable(path):
        try:
            face=ImageFont.truetype(str(path),24)
            glyphs=[bytes(face.getmask(c)) for c in '预演中']
            return all(any(g) for g in glyphs) and len(set(glyphs))==len(glyphs)
        except (OSError, ValueError):
            return False
    if explicit:
        path=Path(explicit).expanduser().resolve()
        check(path.is_file() and usable(path),'--font must be a readable font with Chinese glyphs')
        return path
    for path in font_paths(platform.system()):
        if path.is_file() and usable(path):
            return path.resolve()
    stored=cache/'fonts'/'NotoSansCJKsc-Regular.otf'
    if not (stored.is_file() and sha(stored)==FONT_SHA and usable(stored)):
        check(setup,'No usable Chinese font. Specify --font or use --setup.')
        folder=managed_dir(cache,'fonts')
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            tmp_file=Path(tmp)/stored.name
            with urllib.request.urlopen(FONT_URL,timeout=90) as response, tmp_file.open('xb') as f:
                shutil.copyfileobj(response,f)
            check(sha(tmp_file)==FONT_SHA and usable(tmp_file),'Font verification failed')
            promote(tmp_file,stored)
        changed.append('Noto Sans CJK SC')
    return stored


def zig_path(root):
    return root/'ziglang'/('zig.exe' if os.name=='nt' else 'zig')


def zig_ok(root):
    zig = zig_path(root)
    try:
        return (root/'ziglang/lib/std/std.zig').is_file() and checked_output([zig,'version'],timeout=20)=='0.14.1'
    except (OSError, RuntimeError, subprocess.TimeoutExpired):
        return False


def cpp_runtime(cache, cxx, device, setup, changed):
    from cpp_render import ensure_compiled
    check(platform.system()=='Windows' or device=='cpu','Direct3D 11 requires Windows. Use --cpp-device cpu.')
    if not os.environ.get('ZIG_GLOBAL_CACHE_DIR'):
        os.environ['ZIG_GLOBAL_CACHE_DIR']=str(cache/'zig-build')
    # Cache hits need no compiler. Do not trigger the macOS developer-tools installation dialog.
    from runtime_tools import executable
    candidates=['clang++','g++','c++','cl','zig']
    if platform.system()=='Darwin' and (not Path('/usr/bin/xcode-select').is_file() or subprocess.run(
             ['/usr/bin/xcode-select','-p'],capture_output=True,timeout=8).returncode):
        candidates=['zig']
    if cxx:
        candidates=[cxx]
    compiler=next((p for cmd in candidates if (p:=executable(cmd))),str(SCRIPTS/'.no-compiler'))
    def build(directory,compiler):
        try:
            result=ensure_compiled(directory,compiler,device)
            check(result.get('device')==device and isinstance(result.get('compiler'),str) and result['compiler'],
                  'Unexpected C++ binary digest or invalid build receipt')
            return result
        except (ValueError,RuntimeError) as exc:
            if cxx or not any(s in str(exc) for s in ('Need C++17','C++ compilation failed')):
                raise
            zig=wheel_dir(cache,'ziglang')
            if not zig_ok(zig):
                check(setup,'C++17 compiler unavailable. Use --cxx or --setup to obtain private Zig.')
                zig=install_wheel(cache,'ziglang',zig_ok)
                changed.append('ziglang')
            return ensure_compiled(directory,str(zig_path(zig)),device)
    try:
        result=build(cache,compiler)
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        # Never execute a corrupt binary or replace unknown files in the old cache.
        bad=('Unexpected C++ binary digest' in str(e) or isinstance(e,(json.JSONDecodeError,AttributeError)))
        if not bad or (not setup and not (cache/'rebuilt').is_dir()):
            raise
        check(setup or (cache/'rebuilt'/'cpp').is_dir(), 'Damaged C++ runtime. Use --setup.')
        result=build(managed_dir(cache,'rebuilt'),compiler)
    if not result['compile_cache_hit']:
        changed.append('cpp-'+device)
    check(result.get('device')==device,'C++ build device does not match the requested device')
    return {k:result[k] for k in ('device','code_key','executable_sha256','compiler','binary','compile_cache_hit')}
