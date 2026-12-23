"""Local director desk. Only an explicit GPT batch sends camera-note context via Codex."""
from __future__ import annotations
import argparse
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit
import webbrowser

from director_model import Series, atomic, motion_report, read, regular, require
from director_jobs import Jobs, meshes, split_path, clips_path, demo_takes

BASE = Path(__file__).resolve().parent.parent / "assets" / "director"
STATIC = {"index.html": "text/html; charset=utf-8", "desk.css": "text/css; charset=utf-8",
          **{name+".js": "text/javascript; charset=utf-8" for name in ("app", "camera", "map", "viewport", "sync", "processor")}}
FILES = {"clean.mp4":"video/mp4", "review.mp4":"video/mp4", "generation-prompt.txt":"text/plain; charset=utf-8",
         "upload-list.json":"application/json", "previs.blend":"application/octet-stream"}
LIMIT = 4 * 1024 * 1024


class LocalDesk(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 24

    def __init__(self, args, groups):
        self.args = args
        from director_modes import Modes
        self.modes = Modes(args,groups)
        self.jobs = Jobs(args)
        self.groups = groups
        self.geometry = {}
        self.mesh_guard = threading.Lock()
        self.last = time.monotonic()
        self.prefix = "/" + secrets.token_urlsafe(24) + "/"
        super().__init__(("127.0.0.1", args.port), Request)
        self.host = "127.0.0.1:"+str(self.server_address[1])
        self.origin = "http://"+self.host
        self.url = self.origin+self.prefix

    def info(self):
        return dict(url=self.url, pid=os.getpid(), clips=list(self.groups), version="2.3-director-gpt")

    def service_actions(self):
        if self.args.idle_minutes and not self.jobs.current and not self.modes.busy() and time.monotonic()-self.last > self.args.idle_minutes*60:
            threading.Thread(target=self.shutdown, daemon=True).start()

    def mesh_files(self, take):
        with self.mesh_guard:
            if take not in self.geometry:
                self.geometry[take] = meshes(take, self.args.cache_dir)
            return self.geometry[take]


class Request(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "TimeAIGC"
    sys_version = ""

    def setup(self):
        super().setup()
        self.connection.settimeout(45)

    def log_message(self, *args):
        pass  # Never print the session URL from an HTTP request.

    def route(self, post=False):
        s = self.server
        path = urlsplit(self.path).path
        if (self.headers.get("Host") != s.host or not path.startswith(s.prefix)
                or self.headers.get("Origin", s.origin) != s.origin
                or self.headers.get("Sec-Fetch-Site") in ("cross-site","same-site") and
                self.headers.get("Sec-Fetch-Mode") != "navigate"):
            return None
        if post and (self.headers.get("Origin") != s.origin or self.headers.get("X-Director") != "1"
                     or self.headers.get_content_type() != "application/json" or "Transfer-Encoding" in self.headers):
            return None
        resource = path[len(s.prefix):]
        # Background change checks should not keep an idle local session alive.
        if not re.search(r"/sync-[a-f0-9]{16}$", resource):
            s.last = time.monotonic()
        return resource

    def headers_for(self, code, mime, length, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                         "media-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
                         "form-action 'none'; connect-src 'self'")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cache-Control", "private, no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, str(v))
        self.end_headers()

    def reply(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
        self.headers_for(status, "application/json; charset=utf-8", len(body))
        if self.command != "HEAD":
            self.wfile.write(body)

    def file(self, path, mime, *, download=False):
        if not path.is_file():
            return self.reply({"error":"缺少文件"}, 404)
        size = path.stat().st_size
        start, end, status = 0, size-1, 200
        extra = {"Accept-Ranges":"bytes"}
        if download:
            extra["Content-Disposition"] = 'attachment; filename="'+path.name+'"'
        header = self.headers.get("Range")
        if header:
            hit = re.fullmatch(r"bytes=(\d{0,18})-(\d{0,18})", header)
            if hit and (hit[1] or hit[2]):
                if hit[1]:
                    start = int(hit[1])
                    if hit[2]:
                        end = min(end, int(hit[2]))
                else:
                    start = max(0, size-int(hit[2]))
            else:
                start = size
            if not 0 <= start <= end < size:
                self.headers_for(416, mime, 0, {"Content-Range":"bytes */"+str(size)})
                return
            extra["Content-Range"] = f"bytes {start}-{end}/{size}"
            status = 206
        remaining = end-start+1
        self.headers_for(status, mime, remaining, extra)
        if self.command != "HEAD":
            with path.open("rb") as f:
                f.seek(start)
                while remaining > 0:
                    data = f.read(min(256*1024, remaining))
                    if not data:
                        self.close_connection = True
                        break
                    remaining -= len(data)
                    self.wfile.write(data)

    def get_path(self, path):
        s = self.server
        if path is None:
            return self.reply({"error":"仅限本机有效会话"}, 403)
        if path == "":
            path = "index.html"
        if path in STATIC:
            return self.file(BASE/path, STATIC[path])
        if path == "api/index":
            return self.reply(dict(clips=[g.index() for g in s.groups.values()], active=s.jobs.status(),
                                   skill=str(BASE.parent.parent/"SKILL.md"),agent=s.modes.info()))
        if path == "api/processor":
            return self.reply(s.modes.info())
        if path == "api/health":
            return self.reply(dict(ok=True, pid=os.getpid(), clips=list(s.groups)))
        if re.fullmatch(r"api/jobs/[0-9a-f]{16}", path):
            item = s.jobs.status(path.split("/")[-1])
            return self.reply(item if item else {"error":"找不到该任务，请刷新版本列表"}, 200 if item else 404)
        match = re.fullmatch(r"(api|media)/([a-f0-9]{16})/([1-9]\d{0,7})/([a-zA-Z0-9.-]+)", path)
        if not match or match[2] not in s.groups:
            return self.reply({"error":"资源不存在"}, 404)
        group = s.groups[match[2]]
        take = group.get(int(match[3]))
        name = match[4]
        if match[1] == "api":
            if name == "resume":
                from director_sync import state
                snapshot = state(group, take)
                draft = snapshot["draft"]
                return self.reply(dict(series=group.key, version=take.version, clip=take.ident,
                                       backend=take.backend, path=str(take.root), source=take.digest,
                                       notes=len(draft["edits"]["notes"]), changed=len(draft["edits"]["shots"]),
                                       rev=draft["rev"], trial=(snapshot["trial"] or {}).get("key"),
                                       conflicts=len(snapshot["conflicts"])))
            if name == "scene":
                from director_sync import state
                return self.reply({**take.scene(), "series":group.key, "title":group.title,
                                   **state(group, take), "draftPath":str(group.draft_path(take))})
            check = re.fullmatch(r"sync(?:-([0-9a-f]{16}))?", name)
            if check:
                from director_sync import state
                return self.reply(state(group, take, check[1]))
            if name == "meshes":
                try:
                    return self.reply(dict(count=len(s.mesh_files(take))))
                except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
                    return self.reply(dict(count=0, reason=str(exc)[-450:]))
            return self.reply({"error":"资源不存在"}, 404)
        trial=re.fullmatch(r"trial-([0-9a-f]{16})(?:-(\d{1,8})\.png|\.mp4)",name)
        if trial:
            from director_trial import media
            frame=int(trial[2]) if trial[2] else None
            return self.file(media(group,take,trial[1],frame),"image/png" if frame is not None else "video/mp4")
        if name == "all-shots.zip":
            return self.file(clips_path(group, take), "application/zip", download=True)
        if name in FILES:
            return self.file(regular(take.root, take.root/name), FILES[name], download=name.endswith(".blend"))
        m = re.fullmatch(r"(f|r|mesh|shot)-(\d{1,8})\.(png|glb|mp4)", name)
        if m:
            i = int(m[2])
            if m[1] in ("f","r") and m[3] == "png" and i < len(take.track["frames"]):
                folder = "frames" if m[1] == "f" else "review_frames"
                return self.file(regular(take.root, take.root/folder/f"{i+1:05d}.png"), "image/png")
            if m[1] == "mesh" and m[3] == "glb" and take in s.geometry and i < len(s.geometry[take]):
                return self.file(s.geometry[take][i], "model/gltf-binary")
            if m[1] == "shot" and m[3] == "mp4":
                return self.file(split_path(group, take, i), "video/mp4", download=True)
        return self.reply({"error":"资源不存在"}, 404)

    def do_GET(self):
        try:
            self.get_path(self.route())
        except (ConnectionError, socket.timeout):
            self.close_connection = True
        except Exception as exc:
            self.close_connection = True
            self.reply({"error":str(exc)[:1200]}, 400)

    do_HEAD = do_GET

    def do_POST(self):
        try:
            path = self.route(True)
            if path not in ("api/draft", "api/sync", "api/shot", "api/resolve", "api/check", "api/agent", "api/trial", "api/render", "api/split", "api/all", "api/stop", "api/processor", "api/model", "api/model-pause", "api/gallery", "api/setup"):
                self.close_connection = True
                return self.reply({"error":"只接受本机操作台的请求"}, 403)
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= LIMIT:
                self.close_connection = True
                return self.reply({"error":"请求长度无效或超过 4 MiB"}, 413)
            body = json.loads(self.rfile.read(size))
            require(type(body) is dict, "参数无效")
            s = self.server
            if path == "api/processor":
                return self.reply(s.modes.select(body.get("mode")))
            if path == "api/model":
                return self.reply(s.modes.start(body.get("consent"),acquire),202)
            if path == "api/model-pause":
                return self.reply(s.modes.pause())
            if path == "api/stop":
                require(not s.modes.busy(),"请先暂停模型下载或等待校验结束")
                require(not s.jobs.current, "请等待当前任务结束后再关闭")
                self.reply({"ok":True})
                self.close_connection = True
                threading.Thread(target=s.shutdown, daemon=True).start()
                return
            require(body.get("series") in s.groups, "片段未载入")
            group = s.groups[body["series"]]
            take = group.get(body["version"])
            if path == "api/gallery":
                from clip_open import gallery
                link = gallery(take.project, s.args.cache_dir, s.args.idle_minutes, setup=s.args.setup)
                return self.reply(dict(url=link["url"]))
            if path == "api/setup":
                require(set(body)=={"series","version","rev","failed","consent"} and body["consent"] is True
                        and isinstance(body["failed"], str), "请确认本次本机环境配置")
                return self.reply(s.jobs.submit("setup", group, take, body["rev"], failed=body["failed"]), 202)
            if path in ("api/sync", "api/shot", "api/resolve"):
                from director_sync import submit
                return self.reply(submit(group, take, body, path[4:]))
            if path == "api/draft":
                saved = group.save(take, body["rev"], body["edits"])
                return self.reply(dict(saved=saved["saved"], rev=saved["rev"]))
            if path == "api/check":
                draft = group.draft(take)
                require(body["rev"] == draft["rev"], "草稿已更新，请刷新后核对")
                output = take.revised(draft["edits"])
                changed = draft["edits"]["shots"]
                return self.reply(dict(ok=True, shots=len(changed), hints=motion_report(take, output, changed)))
            processor=s.modes.processor(body) if path=="api/agent" else None
            return self.reply(s.jobs.submit(path[4:], group, take, body.get("rev"), body.get("shot"),processor), 202)
        except (ConnectionError, socket.timeout):
            self.close_connection = True
        except Exception as exc:
            self.reply({"error":str(exc)[:1700] or "请检查参数"}, 400)


def acquire(file):
    """Process-scoped lock, including double-clicks and different server ports."""
    if not file.tell():
        file.write(b"0")
        file.flush()
    file.seek(0)
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def existing(record, wanted):
    if not record.is_file():
        return None
    try:
        item = read(record)
        link = urlsplit(item["url"])
        if (not re.fullmatch(r"http://127\.0\.0\.1:\d{1,5}/[A-Za-z0-9_-]{32}/", item["url"])
                or item["clips"] != wanted):
            return None
        conn = http.client.HTTPConnection("127.0.0.1", link.port, timeout=2)
        try:
            conn.request("GET", link.path+"api/health")
            status = json.loads(conn.getresponse().read(16384))
            if status == dict(ok=True, pid=item["pid"], clips=wanted):
                return {**item, "reused":True}
        finally:
            conn.close()
    except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
        pass
    return None


def notify(args, info):
    if args.ready_file:
        atomic(args.ready_file.resolve(), info)
    print(json.dumps(info, ensure_ascii=False), flush=True)
    if args.open:
        webbrowser.open(info["url"], new=2)


def serve(args):
    groups = {}
    for i, path in enumerate(args.take):
        group = Series(path, args.label[i] if i < len(args.label) else None)
        require(group.key not in groups, "请勿重复载入同一预演")
        groups[group.key] = group
    require(all((BASE/f).is_file() for f in STATIC), "导演台页面不完整，请重新解压完整的 Skill")
    base = regular(args.cache_dir, args.cache_dir/"director-sessions")
    base.mkdir(exist_ok=True, parents=True, mode=0o700)
    names = [hashlib.sha256(os.fsencode(str(g.first.root))).hexdigest() for g in groups.values()]
    signature = hashlib.sha256("|".join(["notes-gpt-1",args.agent,*names]).encode()).hexdigest()
    record = regular(base, base/(signature+".json"))
    with ExitStack() as stack:
        for key in sorted(names):
            f = stack.enter_context(regular(base, base/(key+".lock")).open("a+b"))
            try:
                acquire(f)
            except OSError as exc:
                for _ in range(15):
                    prior = existing(record, list(groups))
                    if prior:
                        return notify(args, prior)
                    time.sleep(.1)
                raise ValueError("本片段已在另一组导演台中打开，请回到原窗口或先关闭原服务") from exc
        # Different runtime caches must not create independent writers for the same draft.
        for group in groups.values():
            lock_path = regular(group.first.project, group.dir / ".draft.lock")
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            writer = stack.enter_context(lock_path.open("a+b"))
            try:
                acquire(writer)
            except OSError as exc:
                raise ValueError("该片段已在另一导演台中编辑，请复用原会话与缓存目录") from exc
        server = stack.enter_context(LocalDesk(args, groups))
        from clip_index import after_render
        for project in {group.first.project for group in groups.values()}:
            after_render(project, args.cache_dir)
        try:
            atomic(record, server.info())
            notify(args, server.info())
            server.serve_forever(poll_interval=.4)
        except KeyboardInterrupt:
            pass
        finally:
            record.unlink(missing_ok=True)


def detach(args, cli, script=__file__):
    # Use a unique one-use receipt. The launching Agent does not need a persistent shell.
    with tempfile.TemporaryDirectory(prefix="director-") as stage:
        receipt = Path(stage)/"ready.json"
        command = [sys.executable, "-B", "-X", "utf8", str(Path(script).resolve())]
        command += [a for a in cli if a not in ("--open", "--detach")]
        command.extend(["--ready-file", str(receipt)])
        flags = {}
        if os.name == "nt":
            flags["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            flags["start_new_session"] = True
        log = args.cache_dir/"director-sessions"/("launch-"+secrets.token_hex(5)+".log")
        regular(args.cache_dir, log).parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with log.open("xb") as f:
            proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=f,
                                    close_fds=True, **flags)
        start = time.monotonic()
        while not receipt.is_file() and proc.poll() is None and time.monotonic()-start < 180:
            time.sleep(.15)
        if receipt.is_file():
            notify(args, read(receipt))
        else:
            detail = log.read_bytes().decode("utf8", "replace")[-1200:]
            raise RuntimeError(detail or "启动时间过长，请检查 "+str(log))


def main(cli=None):
    cli = sys.argv[1:] if cli is None else cli
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    inputs = p.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--take", type=Path, action="append", help="v2.3 take or build/<clip>. Repeatable.")
    inputs.add_argument("--demo-dir", type=Path, help="Create or reuse the original example in a dedicated project")
    p.add_argument("--backend", choices=("three", "cpp", "blender"), help="Demo only. Existing takes use their own engine")
    p.add_argument("--demo-clip", choices=("talk", "rush", "portrait", "overhead"), action="append")
    p.add_argument("--label", action="append", default=[], help="Optional clip labels, in --take order")
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--idle-minutes", type=int, default=720, help="Close after inactivity. 0 disables timeout")
    p.add_argument("--detach", action="store_true", help="Start in background, print the live URL and exit")
    p.add_argument("--open", action="store_true", help="Open the system browser")
    p.add_argument("--ready-file", type=Path, help=argparse.SUPPRESS)
    p.add_argument("--cache-dir", type=Path, default=Path(os.environ.get(
        "TIMEAIGC_PREVIS_CACHE", Path.home()/".cache"/"timeaigc-previs"/"v23")))
    p.add_argument("--agent", choices=("auto","gpt","offline","rules","local"), default="auto",
                   help="auto remembers your choice, initially GPT via ChatGPT login. offline uses available local processing. rules and local are offline-only.")
    p.add_argument("--setup-agent", action="store_true", help="Download and verify the optional local language model")
    p.add_argument("--start-local", action="store_true", help=argparse.SUPPRESS)
    p.add_argument("--setup", action="store_true", help="Allow isolated dependency setup during rendering")
    for arg in ("blender","node","browser","font","cxx"):
        p.add_argument("--"+arg)
    p.add_argument("--cpp-device", choices=("cpu","d3d11"))
    args = p.parse_args(cli)
    args.cache_dir = args.cache_dir.expanduser().resolve()
    require(0 <= args.port <= 65535 and args.idle_minutes >= 0, "端口或空闲时间无效")
    if args.setup_agent:
        from director_language import install
        require(args.agent!="rules","仅规则模式无需安装语言模型")
        from director_modes import download_lock
        with download_lock(args.cache_dir,acquire):
            install(args.cache_dir)
        cli=[v for v in cli if v!="--setup-agent"]
        if args.agent=="auto":
            # An explicit setup request selects local processing for this start.
            args.start_local=True
            cli.append("--start-local")
    if args.blender:
        # The optional mesh viewer and the encoder fallback must honor this CLI override too.
        os.environ["TIMEAIGC_BLENDER"] = args.blender
    if args.demo_dir:
        require(args.backend and not args.label, "试用样例需要指定 --backend three、cpp 或 blender，无须 --label")
        args.take, args.label = demo_takes(args)
    else:
        require(not args.backend and not args.demo_clip, "打开已有预演时会沿用原引擎，请省略 --backend 和 --demo-clip")
    require(len(args.label) <= len(args.take), "标签比预演数量多")
    if args.detach:
        detach(args, cli)
    else:
        serve(args)


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, IndexError, ImportError) as exc:
        print(str(exc), file=sys.stderr, flush=True)
        raise SystemExit(1)
