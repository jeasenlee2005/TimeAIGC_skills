"""Read-only keyframe gallery with an explicit, validated jump to the local director."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from http.server import ThreadingHTTPServer

from clip_index import local, refresh, short, regular, require, sha
from clip_search import find
from clip_open import open_desk, select_take, target_frame
from director import Request, acquire, atomic, detach, existing, notify

ASSETS = Path(__file__).resolve().parents[1]/"assets"/"clip-gallery"
STATIC = {"index.html":"text/html; charset=utf-8", "gallery.css":"text/css; charset=utf-8",
          "gallery.js":"text/javascript; charset=utf-8"}
KEY = r"[a-f0-9]{16}"


def public(row):
    """Exclude project paths, draft text and per-shot transcripts from the grid."""
    item = {k: row[k] for k in ("clip","no","title","summary","status","time","partial","default","duration")}
    item["takes"] = []
    for take in row["takes"]:
        t = {k: take[k] for k in ("key","active","backend","source_version","editable","fps","duration","thumbs")}
        t["shots"] = [{k:s[k] for k in ("id","start","end")} for s in take["shots"]]
        t["versions"] = [{k:v[k] for k in ("version","rev","changed","notes","saved")} for v in take["versions"]]
        t["issues"] = len(take["issues"])
        item["takes"].append(t)
    return item


class Gallery(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 32

    def __init__(self, args, signature):
        self.args, self.signature = args, signature
        self.root, self.cache = args.project_root, args.cache_dir
        self.last = time.monotonic()
        self.prefix = "/"+secrets.token_urlsafe(24)+"/"
        self.guard, self.launch_guard = threading.Lock(), threading.Lock()
        self.workers = threading.BoundedSemaphore(3)
        self.verified = {}
        self.data = refresh(self.root, self.cache)
        self.project_id = self.data["project_id"]
        super().__init__(("127.0.0.1", 0), GalleryRequest)
        self.host = "127.0.0.1:"+str(self.server_address[1])
        self.origin = "http://"+self.host
        self.url = self.origin+self.prefix

    def info(self):
        return dict(url=self.url, pid=os.getpid(), clips=[self.signature], version="2.3-clip-index")

    def service_actions(self):
        if self.args.idle_minutes and not self.launch_guard.locked() and time.monotonic()-self.last > self.args.idle_minutes*60:
            threading.Thread(target=self.shutdown, daemon=True).start()

    def update(self):
        with self.guard:
            data = refresh(self.root, self.cache)
            require(data["project_id"] == self.project_id, "项目已切换，请重新打开目录")
            self.data = data
            return data

    def lookup(self, key, version):
        require(isinstance(key, str) and re.fullmatch(KEY, key) and type(version) is int and 0<=version<100000000,
                "预演标识无效")
        rows = [r for r in self.data["clips"] if any(t["key"] == key for t in r["takes"])]
        require(len(rows) == 1, "目录已变化，请刷新")
        take, item = select_take(rows[0], key, version or None)
        require(bool(version)==take["editable"], "版本类型不符")
        return rows[0], take, item

    def movie(self, item):
        p = local(self.root, item["media"])
        stat = p.stat()
        stamp = (stat.st_mtime_ns, stat.st_size, stat.st_ino, item["sha256"])
        with self.guard:
            if self.verified.get(p) != stamp:
                require(sha(p) == item["sha256"], "原视频已改变，请先核对预演清单")
                self.verified[p] = stamp
        return p

    def thumbnail(self, item, take, ix):
        require(0 <= ix < len(take["thumbs"]), "关键帧不存在")
        movie = self.movie(item)
        frame = take["thumbs"][ix]
        path = regular(self.cache, self.cache/"clip-frames"/(item["sha256"]+f"-{frame}-640.jpg"))
        if path.is_file():
            return path
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            return None  # gallery.js seeks the same frame with the local browser decoder
        with self.workers:
            if path.is_file():
                return path
            args = [ffmpeg,"-nostdin","-v","error","-xerror","-threads","2","-ss",f"{frame/take['fps']:.9f}",
                    "-i",str(movie),"-map","0:v:0","-an","-frames:v","1","-vf","scale=640:-2",
                    "-q:v","3","-threads","1","-f","image2pipe","-c:v","mjpeg","pipe:1"]
            try:
                result = subprocess.run(args, capture_output=True, timeout=20,
                                        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if result.returncode or not result.stdout.startswith(b"\xff\xd8"):
                    return None
                path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                tmp = path.with_suffix("."+secrets.token_hex(10)+".tmp")
                try:
                    with tmp.open("xb") as f:
                        f.write(result.stdout)
                    tmp.replace(path)
                finally:
                    tmp.unlink(missing_ok=True)
                return path
            except (OSError, subprocess.SubprocessError):
                return None


class GalleryRequest(Request):
    def get_path(self, path):
        s = self.server
        if path is None:
            return self.reply({"error":"仅限本机目录会话"}, 403)
        path = path or "index.html"
        if path in STATIC:
            return self.file(ASSETS/path, STATIC[path])
        if path == "api/health":
            return self.reply(dict(ok=True, pid=os.getpid(), clips=[s.signature]))
        if path == "api/index":
            data = s.update()
            return self.reply(dict(name=data["name"], clips=[public(r) for r in data["clips"]],
                                   issues=len(data["issues"]), warnings=data.get("warnings", [])))
        match = re.fullmatch(r"(media|thumb)/("+KEY+r")/(\d{1,8})/(clean\.mp4|[0-2]\.jpg)", path)
        if match:
            _, take, item = s.lookup(match[2], int(match[3]))
            if match[1]=="media" and match[4]=="clean.mp4":
                return self.file(s.movie(item), "video/mp4")
            if match[1]=="thumb" and match[4].endswith(".jpg"):
                thumb = s.thumbnail(item, take, int(match[4][0]))
                if thumb:
                    return self.file(thumb, "image/jpeg")
                return self.reply(dict(fallback=True))
        return self.reply({"error":"目录资源不存在"}, 404)

    def do_POST(self):
        s = self.server
        try:
            path = self.route(True)
            if path not in ("api/open", "api/search", "api/stop"):
                self.close_connection = True
                return self.reply({"error":"仅接受本机目录请求"}, 403)
            size = int(self.headers.get("Content-Length", 0))
            if not 0<size<=8192:
                self.close_connection = True
                return self.reply({"error":"请求长度无效"}, 413)
            body = json.loads(self.rfile.read(size))
            require(type(body) is dict, "请求格式无效")
            if path == "api/stop":
                require(not s.launch_guard.locked(), "正在打开预演，请稍候")
                self.reply(dict(ok=True))
                self.close_connection = True
                threading.Thread(target=s.shutdown, daemon=True).start()
                return
            if path == "api/search":
                require(set(body)<={"query","partial"} and type(body.get("query")) is str, "检索条件无效")
                partial = body.get("partial") is True
                subset = {**s.data, "clips":[c for c in s.data["clips"] if c["partial"]]} if partial else s.data
                state, hits = find(subset, body["query"], include_partial=partial, all_matches=True)
                if state=="found":
                    hits = hits[:1]
                return self.reply(dict(status=state, hits=[dict(clip=h["clip"], hit=h.get("hit")) for h in hits]))
            require(set(body)=={"key","version","frame"}, "只接受已有片段、版本及帧号")
            with s.launch_guard:
                s.update()
                row, take, v = s.lookup(body["key"], body["version"])
                f = target_frame(take, frame=body["frame"])
                entry = open_desk(s.root, s.cache, s.data["name"], row, take, v, f, s.args.idle_minutes,
                                  setup=s.args.setup)
                return self.reply(dict(url=entry["url"]))
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception as exc:
            self.reply({"error":str(exc)[:500] or "无法打开，请刷新目录"}, 400)


def serve(args):
    cache = args.cache_dir
    base = regular(cache, cache/"clip-sessions")
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(all((ASSETS/name).is_file() for name in STATIC), "片段目录页面不完整，请使用完整 Skill")
    # Keep the setup choice scoped to the gallery that received it.
    signature = short(json.dumps([str(args.project_root), str(ASSETS), "gallery-2", args.idle_minutes, args.setup]))
    record = regular(cache, base/(signature+".json"))
    with regular(cache, base/(signature+".lock")).open("a+b") as lock:
        try:
            acquire(lock)
        except OSError as exc:
            for _ in range(20):
                session = existing(record, [signature])
                if session:
                    return notify(args, session)
                time.sleep(.15)
            raise ValueError("原片段目录仍在启动，请稍后重试") from exc
        with Gallery(args, signature) as server:
            try:
                atomic(record, server.info())
                notify(args, server.info())
                server.serve_forever(poll_interval=.4)
            finally:
                record.unlink(missing_ok=True)


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--project-root", type=Path, required=True)
    p.add_argument("--cache-dir", type=Path, required=True)
    p.add_argument("--idle-minutes", type=int, default=720)
    p.add_argument("--setup", action="store_true")
    p.add_argument("--detach", action="store_true")
    p.add_argument("--ready-file", type=Path)
    args = p.parse_args()
    args.open = False
    args.project_root = args.project_root.resolve()
    args.cache_dir = args.cache_dir.resolve()
    if args.detach:
        detach(args, sys.argv[1:], __file__)
    else:
        serve(args)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError) as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
