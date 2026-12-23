#!/bin/sh
# macOS. Only bootstrap CPython. The adjacent previs.py handles selected dependencies.
set -eu
unset TIMEAIGC_BOOTSTRAPPED_PYTHON
fail() { printf '%s\n' "$*" >&2; exit 1; }
entry=$(CDPATH= cd -P "$(dirname "$0")" && pwd -P)/previs.py
[ -f "$entry" ] || fail "Missing $entry"

cache=${TIMEAIGC_PREVIS_CACHE:-"$HOME/.cache/timeaigc-previs/v23"}
setup=no
backend=
next=
for arg do
    case "$next" in
        cache) cache=$arg; next=; continue ;;
        backend) backend=$arg; next=; continue ;;
    esac
    case "$arg" in
        --) break ;;
        --setup) setup=yes ;;
        --cache-dir) next=cache ;;
        --cache-dir=*) cache=${arg#*=} ;;
        --backend) next=backend ;;
        --backend=*) backend=${arg#*=} ;;
    esac
done
[ -n "$cache" ] && [ -z "$next" ] || fail 'Missing --cache-dir or --backend value'
case "$cache" in
    '~'|'~/'*) cache=$HOME${cache#\~} ;;
    /*) ;;
    *) cache=$PWD/$cache ;;
esac
root=$cache/bootstrap
arch=$(uname -m)
tag=unsupported
if [ "$(uname -s)" = Darwin ]; then
    # Standalone CPython may not locate macOS certificate authorities by default.
    if [ -z "${SSL_CERT_FILE:-}" ] && [ -s /etc/ssl/cert.pem ] && [ -r /etc/ssl/cert.pem ]; then
        export SSL_CERT_FILE=/etc/ssl/cert.pem
    fi
    # Detect an Apple Silicon machine even if the invoking shell uses Rosetta.
    if [ "$(sysctl -in hw.optional.arm64 2>/dev/null || :)" = 1 ]; then arch=arm64; fi
    # https://github.com/astral-sh/python-build-standalone/releases/download/20261215/SHA256SUMS
    case "$arch" in
        arm64|aarch64)
            tag=cpython-3.12.16+20261215-aarch64-apple-darwin
            sha=608715a9847420a9928bdf8d2fb8138b85fdd688880a5f957c25513160597255 ;;
        x86_64)
            tag=cpython-3.12.16+20261215-x86_64-apple-darwin
            sha=c6383b7e07bfda82bde259e716b1a66b57e794601bc883c4a60a14d5685fa995 ;;
    esac
fi

valid_python() {
    [ -f "$1" ] && [ -x "$1" ] || return 1
    # Skip Apple's command-line tools stubs and their aliases.
    for stub in /usr/bin/python3 /usr/bin/python; do
        if [ -e "$stub" ] && [ "$1" -ef "$stub" ]; then return 1; fi
    done
    "$1" -I -B -X utf8 -c 'import sys,ssl,importlib.util as u;sys.exit(sys.version_info<(3,11) or sys.maxsize<2**32 or (sys.version_info>=(3,15) and not (u.find_spec("numpy") and u.find_spec("PIL"))))' >/dev/null 2>&1
}

install_python() (
    [ "$tag" != unsupported ] || fail 'No portable Python for this platform. Set TIMEAIGC_PYTHON.'
    mkdir -p "$root" || fail 'Cannot create the private Python cache.'
    root=$(CDPATH= cd -P "$root" && pwd -P) || fail 'Cannot resolve the private Python cache.'
    work=$(mktemp -d "$root/.install.XXXXXXXX") || fail 'Cannot create a staging directory.'
    case "$work" in "$root"/.install.????????) ;; *) fail 'Invalid staging path' ;; esac
    trap 'rm -rf "$work"' EXIT
    trap 'exit 1' INT TERM HUP
    dest=$root/$tag-${work##*.}
    url="https://github.com/astral-sh/python-build-standalone/releases/download/20261215/$tag-install_only_stripped.tar.gz"
    printf 'Downloading %s to the private previs cache.\n' "$tag" >&2
    curl -q -fsSL --proto '=https' --proto-redir '=https' --connect-timeout 20 --max-time 300 --retry 2 \
        -o "$work/python.tar.gz" "$url" || fail 'Python download failed. Check network or set TIMEAIGC_PYTHON.'
    actual=$(shasum -a 256 < "$work/python.tar.gz")
    [ "${actual%% *}" = "$sha" ] || fail 'Python archive hash mismatch. Download was not installed.'
    tar -xzf "$work/python.tar.gz" -C "$work" || fail 'Cannot extract portable Python.'
    valid_python "$work/python/bin/python3" || fail 'Portable Python interpreter check failed.'
    [ ! -e "$dest" ] && [ ! -L "$dest" ] || fail 'Python destination already exists.'
    mv "$work/python" "$dest" || fail 'Cannot publish the verified Python runtime.'
    printf '%s\n' "$dest/bin/python3"
)

python=${TIMEAIGC_PYTHON:-}
if [ -n "$python" ]; then
    valid_python "$python" || fail 'TIMEAIGC_PYTHON must point to a working Python 3.11+ interpreter.'
else
    for candidate in "$root/$tag-"*/bin/python3 \
        "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3" \
        "$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python" \
        /opt/homebrew/bin/python3 /usr/local/bin/python3 \
        "$(command -v python3 || :)" "$(command -v python || :)" \
        /Library/Frameworks/Python.framework/Versions/Current/bin/python3; do
        if valid_python "$candidate"; then python=$candidate; break; fi
    done
fi
if [ -z "$python" ]; then
    case "${1:-}:$backend:$setup" in
        doctor:blender:yes|doctor:three:yes|doctor:cpp:yes|render:blender:yes|render:three:yes|render:cpp:yes|clips::yes|desk::yes|desk:three:yes|desk:cpp:yes|desk:blender:yes)
            python=$(install_python) || exit 1
            export TIMEAIGC_BOOTSTRAPPED_PYTHON=1 ;;
        *) fail 'Python 3.11+ missing. Set TIMEAIGC_PYTHON or run doctor --backend <three|cpp|blender> --setup to install.' ;;
    esac
fi
exec "$python" -B -X utf8 "$entry" "$@"
