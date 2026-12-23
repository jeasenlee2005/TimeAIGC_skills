"""Discover tools outside PATH and stage only dependencies of the chosen renderer."""
from pathlib import Path
import hashlib
import json
import os
import platform
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from render_audit import read, sha, check
from runtime_deps import SCRIPTS, checked_output, managed_dir, promote

CHROME_VERSION='155.0.8059.79'
CHROME_HASH={
    'win64': '4966d9df2c8ed9be606ff0fc8877b2e800def164fbad63fed6a1d93222ad9dbf',
    'mac-arm64': 'e141a7cbf948780bb7d381860bd5a7944c6736f79b9918b9826fccb199d28ea4',
    'mac-x64': '11c407e24d7d98cacaec055a4d9ab2f33023db2478d30544c24e829d81022096',
}


def executable(value):
    if not value:
        return None
    p=Path(value).expanduser()
    if p.is_absolute() or p.parent!=Path('.'):
        paths=[p.absolute()]
    else:
        paths=[Path(d)/p for d in os.get_exec_path() if d and Path(d).is_absolute()]
    for option in paths:
        full=shutil.which(str(option))
        if full and Path(full).is_file():
            return str(Path(full).resolve())
    return None


def candidates(tool, system):
    if tool=='browser':
        yield from ('google-chrome','chromium','chromium-browser','chrome','msedge')
    else:
        yield tool
    if system=='Darwin':
        for app_dir in (Path('/Applications'),Path.home()/'Applications'):
            if tool=='blender':
                yield app_dir/'Blender.app/Contents/MacOS/Blender'
                yield from sorted(app_dir.glob('Blender*/Blender*.app/Contents/MacOS/Blender'), reverse=True)
                yield from sorted(app_dir.glob('Blender*.app/Contents/MacOS/Blender'), reverse=True)
            elif tool=='browser':
                for name in ('Google Chrome','Microsoft Edge','Chromium','Google Chrome for Testing'):
                    yield app_dir/(name+'.app')/'Contents/MacOS'/name
        if tool=='node':
            yield from ('/opt/homebrew/bin/node','/usr/local/bin/node',
                        '/opt/homebrew/opt/node@24/bin/node','/usr/local/opt/node@24/bin/node')
    if system=='Windows':
        for var in ('ProgramFiles','ProgramFiles(x86)','LOCALAPPDATA'):
            if not os.environ.get(var):
                continue
            root=Path(os.environ[var])
            if tool=='blender':
                for sub in ('Blender Foundation','Programs/Blender Foundation'):
                    yield from sorted((root/sub).glob('Blender */blender.exe'),reverse=True)
            elif tool=='browser':
                yield root/'Google/Chrome/Application/chrome.exe'
                yield root/'Microsoft/Edge/Application/msedge.exe'
            elif tool=='node':
                yield root/'nodejs/node.exe'
                yield root/'Programs/nodejs/node.exe'


def blender_usable(path):
    # Ignore stale PATH shims and obsolete releases lacking this Workbench/Python workflow.
    try:
        text=subprocess.check_output([path,'--version'],stderr=subprocess.DEVNULL,
                                     timeout=15,text=True,errors='replace')
        version=next(x.split()[1] for x in text.splitlines() if x.startswith('Blender '))
        return tuple(map(int,version.split('.')[:2])) >= (4,0)
    except (OSError,subprocess.SubprocessError,ValueError,IndexError,StopIteration):
        return False


def node_version(path):
    version=subprocess.check_output([str(path),'-v'],text=True,timeout=15).strip()
    major,minor=map(int,version.lstrip('v').split('.')[:2])
    check((major,minor)>=(22,12),'Use Node.js 22.12+ or 24 LTS')
    return version


def npm_entry(node):
    directory=Path(node).parent
    for target in (directory/'node_modules/npm/bin/npm-cli.js',directory.parent/'lib/node_modules/npm/bin/npm-cli.js'):
        if target.is_file():
            return [str(node),str(target)]
    npm='npm.cmd' if os.name=='nt' else 'npm'
    found=executable(directory/npm) or executable(npm)
    return [found] if found else None


def resolve(tool, explicit, cache, setup, changes, need_npm=False):
    if explicit:
        hit=executable(explicit)
        check(hit,f'Invalid explicit {tool} path: {explicit}')
        if tool=='node':
            node_version(hit)
            check(not need_npm or npm_entry(hit),'No npm for the supplied Node.js')
        return hit
    from portable_tools import find_portable,install_tool
    def choices():
        yield from candidates(tool,platform.system())
        if tool!='browser':
            yield find_portable(tool,cache)
    for candidate in choices():
        hit=executable(candidate)
        if not hit:
            continue
        if tool=='blender' and not blender_usable(hit):
            continue
        if tool=='node':
            try:
                node_version(hit)
                if need_npm and not npm_entry(hit):
                    continue
            except (subprocess.SubprocessError,OSError,ValueError):
                continue
        return hit
    if tool=='browser':
        return chrome(cache,setup,changes)
    check(setup,f'{tool} unavailable. Supply --{tool} or use --setup.')
    hit=executable(install_tool(tool,cache))
    check(hit,'No usable executable after installing '+tool)
    changes.append(tool)
    return hit


def chrome_target(system,machine):
    if system=='Windows' and machine.lower() in ('amd64','x86_64','arm64','aarch64'):
        return 'win64'
    if system=='Darwin':
        if machine.lower() in ('aarch64','arm64'):
            return 'mac-arm64'
        if machine.lower() in ('x86_64','amd64'):
            return 'mac-x64'
    raise ValueError('Specify --browser for this platform')


def chrome(cache,setup,changes):
    tag=chrome_target(platform.system(),platform.machine())
    folder=cache/'chrome'/(CHROME_VERSION+'-'+tag)
    app=Path('chrome-'+tag)/('chrome.exe' if tag=='win64' else
       'Google Chrome for Testing.app/Contents/MacOS/Google Chrome for Testing')
    marker=folder/'.verified.json'
    def signature(path):
        st=path.stat()
        return [CHROME_HASH[tag],st.st_size,st.st_mtime_ns]
    if executable(folder/app) and marker.is_file():
        try:
            if read(marker)==signature(folder/app):
                return str(folder/app)
        except (OSError,ValueError):
            pass
    check(setup,'No Chromium browser. Specify --browser or use --setup for private Chrome for Testing.')
    base=managed_dir(cache,'chrome')
    url=f'https://storage.googleapis.com/chrome-for-testing-public/{CHROME_VERSION}/{tag}/chrome-{tag}.zip'
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        z=Path(tmp)/'app.zip'
        with urllib.request.urlopen(url,timeout=120) as stream, z.open('xb') as f:
            shutil.copyfileobj(stream,f)
        check(sha(z)==CHROME_HASH[tag],'Chrome archive checksum mismatch')
        dest=Path(tmp)/'browser'
        dest.mkdir()
        with zipfile.ZipFile(z) as archive:
            check(all((dest/x).resolve().is_relative_to(dest) for x in archive.namelist()),'Invalid browser path')
            if tag=='win64':
                archive.extractall(dest)
            else:
                checked_output(['/usr/bin/ditto','-x','-k',z,dest],timeout=240)
        check(executable(dest/app),'Browser executable missing')
        (dest/'.verified.json').write_text(json.dumps(signature(dest/app)),encoding='utf8')
        promote(dest,folder)
    changes.append('chrome-for-testing')
    return str(folder/app)


THREE=SCRIPTS/'three'
MODULES=['three/build/three.module.js','three/build/three.core.js',
         'three/examples/jsm/loaders/GLTFLoader.js','three/examples/jsm/utils/BufferGeometryUtils.js',
         'three/examples/jsm/utils/SkeletonUtils.js','puppeteer-core/lib/puppeteer/puppeteer-core.js',
         '@puppeteer/browsers/lib/main.js']


def three_digest(runtime):
    """Verify the complete installed dependency list plus the actual JS entrypoints."""
    try:
        for f in ['package.json','package-lock.json']:
            if sha(runtime/f)!=sha(THREE/f):
                return None
        h=hashlib.sha256()
        deps=read(THREE/'package-lock.json')['packages']
        for name,dep in deps.items():
            if name and read(runtime/name/'package.json')['version']!=dep['version']:
                return None
        for name in MODULES:
            h.update((runtime/'node_modules'/name).read_bytes())
        # Pin the bytes imported by the renderer, including the npm-distributed browser modules.
        digest=h.hexdigest()
        return digest if digest=='26f89f24fd00048463ae60917c1d3b81048a057036163bf7c4f9362cd22b0b3b' else None
    except (OSError,ValueError,KeyError,TypeError):
        return None


def setup_three(cache, node, setup, changed, *, force=False):
    runtime=cache/'three'
    # Rebuild a stale runtime in a managed sibling. Never run npm ci over another directory.
    managed=cache/'modules'/sha(THREE/'package-lock.json')[:16]
    for option in (managed,runtime):
        digest=three_digest(option)
        if digest and not force:
            return option,digest
    check(setup,'Missing or damaged Three.js runtime. Use --setup.')
    npm=npm_entry(node)
    check(npm,'npm missing')
    if runtime.exists() or force:
        managed_dir(cache,'modules')
        runtime=managed
    cache.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=runtime.parent) as tmp:
        work=Path(tmp)/'three'
        work.mkdir()
        for name in ['package.json','package-lock.json']:
            shutil.copyfile(THREE/name,work/name)
        env=dict(os.environ)
        env['PATH']=str(Path(node).parent)+os.pathsep+env.get('PATH','')
        checked_output([*npm,'ci','--ignore-scripts','--no-audit','--no-fund'],
                       cwd=work,env=env,timeout=900)
        digest=three_digest(work)
        check(digest,'npm ci returned an incomplete installation')
        promote(work,runtime)
    changed.append('three-deps')
    return runtime,digest


def three_runtime(cache, node, browser, setup, changed):
    present=any(three_digest(path) for path in (cache/'modules'/sha(THREE/'package-lock.json')[:16],cache/'three'))
    node=resolve('node',node,cache,setup,changed,not present)
    browser=resolve('browser',browser,cache,setup,changed)
    path,digest=setup_three(cache,node,setup,changed)
    return dict(node=node,node_version=node_version(node),browser=browser,three_runtime=str(path),js_digest=digest)
