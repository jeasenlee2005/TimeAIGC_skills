"""Isolated Blender / Node distributions. Only install_tool() makes network requests."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import stat
import subprocess
import tarfile
import tempfile
from urllib.request import Request, urlopen
from urllib.error import URLError
from http.client import IncompleteRead
from uuid import uuid4
from zipfile import ZipFile

# Pins from the release directory's blender-<version>.sha256 and Node's SHASUMS256.txt.
_NODE = 'https://nodejs.org/dist/v24.24.0/node-v24.24.0-'
_BLENDER = 'https://download.blender.org/release/Blender5.2/blender-5.2.6-'
_RELEASES = {
    ('Windows', 'x64', 'node'): (_NODE+'win-x64.zip',
        '97cde0e6f2bfc44422cdb37ea507ca06f257b8bd70852ee532d44684e46561fc', 'node.exe'),
    ('Windows', 'arm64', 'node'): (_NODE+'win-arm64.zip',
        'e182bd1026a6811c5ef22d8380dcc0bbb78006f752ee911f830f9b418e0da22f', 'node.exe'),
    ('Darwin', 'arm64', 'node'): (_NODE+'darwin-arm64.tar.gz',
        'a729e07b7a04780eaf657544ab0a6d6c25a64a06f835cbc4caf50d9fe4126e14', 'bin/node'),
    ('Darwin', 'x64', 'node'): (_NODE+'darwin-x64.tar.gz',
        '584e8ea7a28ae61bd74d550c23883026b6febf7c0def35588a0ff62128875272', 'bin/node'),
    ('Windows', 'x64', 'blender'): (_BLENDER+'windows-x64.zip',
        '005457c5228eb777adadc3587a8d8eef864cac730b92001f6cffd1918c1f033e', 'blender.exe'),
    ('Windows', 'arm64', 'blender'): (_BLENDER+'windows-arm64.zip',
        '8f53dbbbbae93344e283a7e8e083cdcb25f17fead12dd4517810db0ea6de4c11', 'blender.exe'),
    ('Darwin', 'arm64', 'blender'): (_BLENDER+'macos-arm64.dmg',
        '443a85db32d012141f7420a656f6eea6199a93e29fa32d306de087bb4b48abde',
        'Blender.app/Contents/MacOS/Blender'),
    # 4.5 LTS is the last official Intel Mac branch. Validate the project separately.
    ('Darwin', 'x64', 'blender'): (
        'https://download.blender.org/release/Blender4.5/blender-4.5.18-macos-x64.dmg',
        '3a63826aa6611f00cfbd1dd6d5861af3c59559a45a7c233c53777b10924dee35',
        'Blender.app/Contents/MacOS/Blender')
}


def _host():
    system = platform.system()
    arch = platform.machine().lower()
    if arch in ('x86_64', 'amd64'):
        arch = 'x64'
        # A translated Python identifies as Intel on an Apple Silicon host.
        if system == 'Darwin' and Path('/usr/sbin/sysctl').is_file():
            result = subprocess.run(['/usr/sbin/sysctl', '-in', 'sysctl.proc_translated'],
                                    capture_output=True, timeout=5)
            if result.stdout.strip() == b'1':
                arch = 'arm64'
    elif arch == 'aarch64':
        arch = 'arm64'
    return system, arch


def _fetch(url, dest, digest):
    """Resume interrupted HTTPS downloads. Never unpack before the complete hash matches."""
    for attempt in range(3):
        offset = dest.stat().st_size if dest.exists() else 0
        request = Request(url, headers={'Range': f'bytes={offset}-'} if offset else {})
        try:
            with urlopen(request, timeout=90) as r:
                if not r.geturl().startswith('https://') or r.status not in (200, 206):
                    raise ValueError('Expected an HTTPS release archive')
                if r.status == 206 and not r.headers.get('Content-Range','').startswith(f'bytes {offset}-'):
                    raise ValueError('Unexpected archive range')
                with dest.open('ab' if r.status == 206 else 'wb') as f:
                    start = f.tell()
                    while chunk := r.read(1024*1024):
                        if f.tell()+len(chunk) > 512*1024*1024:
                            raise ValueError('Unexpectedly large archive')
                        f.write(chunk)
                    if r.headers.get('Content-Length') and f.tell()-start != int(r.headers['Content-Length']):
                        raise IncompleteRead(b'')
            break
        except (IncompleteRead, URLError, TimeoutError, ConnectionError) as exc:
            if attempt == 2:
                raise RuntimeError(f'Unable to download {url}: {exc}') from exc
    with dest.open('rb') as f:
        if hashlib.file_digest(f, 'sha256').hexdigest() != digest:
            raise ValueError(f'SHA-256 mismatch for {url}')


def _target(name, prefix, dest):
    parts = name.rstrip('/').split('/')
    if (parts[0] != prefix or any(s in ('', '.', '..') or ':' in s or '\\' in s
                                  or s.endswith((' ','.')) for s in parts)):
        raise ValueError(f'Unsafe archive path: {name}')
    return dest.joinpath(*parts[1:])


def _unzip(archive, dest):
    with ZipFile(archive) as z:
        for item in z.infolist():
            path = _target(item.filename, archive.stem, dest)
            if stat.S_ISLNK(item.external_attr >> 16):
                raise ValueError('Unexpected ZIP link')
            if item.is_dir():
                path.mkdir(parents=True, exist_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                with z.open(item) as src, path.open('xb') as out:
                    shutil.copyfileobj(src, out)


def _untar_node(archive, dest):
    # Support Python 3.11 without extractall filters. Materialize links last.
    links = []
    with tarfile.open(archive, 'r:gz') as tar:
        for member in tar:
            path = _target(member.name, archive.name.removesuffix('.tar.gz'), dest)
            if member.isdir():
                path.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                path.parent.mkdir(parents=True, exist_ok=True)
                with tar.extractfile(member) as src, path.open('xb') as out:
                    shutil.copyfileobj(src, out)
                path.chmod(0o755 if member.mode & 0o111 else 0o644)
            elif member.issym():
                links.append((path, member.linkname))
            else:
                raise ValueError(f'Unsupported tar member {member.name}')
    for path, link in links:
        target = (path.parent/link).resolve()
        if Path(link).is_absolute() or not target.is_relative_to(dest) or not target.is_file():
            raise ValueError(f'Invalid npm link {link}')
        path.symlink_to(link)


def _copy_dmg(archive, dest):
    # Separate the mount from automatic staging cleanup. Never recursively remove a volume.
    mount = Path(tempfile.mkdtemp(prefix='mount-', dir=archive.parent.parent))
    mounted = False
    try:
        subprocess.run(['/usr/bin/hdiutil', 'attach', str(archive), '-mountpoint', str(mount),
                        '-nobrowse', '-readonly', '-noautoopen'], stdin=subprocess.DEVNULL,
                       capture_output=True, check=True, timeout=180)
        mounted = True
        app = mount/'Blender.app'
        if not app.is_dir() or app.is_symlink():
            raise ValueError('Blender.app missing in disk image')
        subprocess.run(['/usr/bin/ditto', str(app), str(dest/'Blender.app')],
                       capture_output=True, check=True, timeout=300)
    finally:
        if mounted or os.path.ismount(mount):
            subprocess.run(['/usr/bin/hdiutil','detach',str(mount)], check=True,
                           capture_output=True, timeout=90)
        # macOS sometimes removes the mountpoint as part of ejecting the disk.
        if mount.exists():
            mount.rmdir()


def _root(cache):
    root = Path(cache).expanduser().resolve()/'portable'
    if root.resolve() != root:
        raise ValueError('Portable tools directory cannot be redirected')
    return root


def _signature(folder, digest, binary):
    # Only check the release's known entry points. Never execute a path supplied by a receipt.
    names = [binary]
    if binary == 'node.exe':
        names += ['npm.cmd', 'node_modules/npm/bin/npm-cli.js']
    elif binary == 'bin/node':
        names += ['bin/npm', 'lib/node_modules/npm/bin/npm-cli.js']
    record = {'archive_sha256':digest}
    for name in names:
        path = folder/name
        if not path.is_file() or not path.resolve().is_relative_to(folder):
            raise ValueError(f'Missing or invalid portable tool: {name}')
        attrs = path.stat()
        if not attrs.st_size or (not name.endswith('.js') and not os.access(path, os.X_OK)):
            raise ValueError(f'Unusable portable tool: {name}')
        record[name] = [attrs.st_size, attrs.st_mtime_ns]
    return record


def find_portable(tool: str, cache: Path) -> Path | None:
    """Return our verified installation for this platform, never download or mutate."""
    release = _RELEASES.get((*_host(), tool))
    if not release:
        return None
    _, digest, binary = release
    root = _root(cache)
    for folder in root.glob(f'{tool}-{digest[:12]}-*'):
        try:
            receipt = folder/'.tool.json'
            if folder.resolve() != folder or receipt.is_symlink():
                continue
            if json.loads(receipt.read_text('utf8')) == _signature(folder, digest, binary):
                return folder/binary
        except (OSError, ValueError):
            continue
    return None


def install_tool(tool: str, cache: Path) -> Path:
    """Use only after authorization. Never overwrite or remove an existing installation."""
    ready = find_portable(tool, cache)
    if ready:
        return ready
    release = _RELEASES.get((*_host(), tool))
    if not release:
        raise ValueError(f'No pinned {tool} distribution for {_host()}. Provide an existing executable.')
    url, digest, binary = release
    root = _root(cache)
    root.mkdir(parents=True, exist_ok=True)
    folder = root/f'{tool}-{digest[:12]}-{uuid4().hex[:8]}'
    with tempfile.TemporaryDirectory(dir=root) as staging:
        archive = Path(staging)/url.rsplit('/',1)[1]
        dest = Path(staging)/'app'
        dest.mkdir()
        _fetch(url, archive, digest)
        unpack = {'.zip': _unzip, '.gz': _untar_node, '.dmg': _copy_dmg}[archive.suffix]
        unpack(archive, dest)
        receipt = _signature(dest, digest, binary)
        (dest/'.tool.json').write_text(json.dumps(receipt), encoding='utf8')
        dest.rename(folder)
    return folder/binary
