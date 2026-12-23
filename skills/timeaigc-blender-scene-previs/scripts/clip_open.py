"""Resolve the current local service on each request. Never persist URLs in a project."""
from __future__ import annotations
import http.client
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit, urlencode

from clip_index import ERRORS, local, regular, require, read, sha

URL = r"http://127\.0\.0\.1:\d{1,5}/[A-Za-z0-9_-]{32}/"


def get(session, route):
    require(re.fullmatch(URL, session["url"]), "本机会话地址无效")
    url = urlsplit(session["url"])
    conn = http.client.HTTPConnection("127.0.0.1", url.port, timeout=12)
    try:
        conn.request("GET", url.path+"api/"+route)
        response = conn.getresponse()
        data = json.loads(response.read(64*1024*1024))
        require(response.status == 200, data.get("error", "本地服务没有响应"))
        return data
    finally:
        conn.close()


def launch(script, cli):
    proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(Path(__file__).with_name(script)),
                           *map(str, cli), "--detach"], capture_output=True, encoding="utf8",
                          errors="replace", timeout=200)
    if proc.returncode:
        raise ValueError((proc.stderr or proc.stdout or "启动本地服务失败")[-900:])
    session = json.loads(proc.stdout.strip().splitlines()[-1])
    require(re.fullmatch(URL, session["url"]), "本地服务未返回有效入口")
    return session


def resume(session, key, version):
    route = f"{key}/{version}/"
    try:
        return get(session, route+"resume")
    except ValueError:
        # Preserve unsaved work in pre-index v2.3 desks that already hold the project lock.
        scene = get(session, route+"scene")
        draft = scene["draft"]
        return {**scene, "rev":draft["rev"], "notes":len(draft["edits"]["notes"]),
                "changed":len(draft["edits"]["shots"]), "conflicts":len(scene.get("conflicts", [])),
                "trial":(scene.get("trial") or {}).get("key")}


def live_desk(root, cache, take):
    # An existing multi-clip desk may already own this draft. Check project + base as well as the key:
    # a project copied to another folder intentionally retains the same stable series key.
    key = take["key"]
    for record in regular(cache, cache/"director-sessions").glob("*.json"):
        try:
            data = read(regular(cache, record))
            if key not in data["clips"]:
                continue
            from director import existing
            session = existing(record, data["clips"])
            if session:
                first = resume(session, key, 1)
                if (Path(first["path"]).resolve() == local(root, take["base"])
                        and first["series"] == key and first["clip"] == take["clip"]):
                    return session
        except ERRORS + (http.client.HTTPException,):
            continue
    return None


def select_take(row, key=None, version=None):
    choices = [t for t in row["takes"] if t["key"] == (key or row["default"])]
    require(len(choices)==1, "有多份预演或原版本不可用，请按目录选择具体版本")
    take = choices[0]
    if not take["editable"]:
        require(version is None, "历史视频没有导演台 V 版本，请用片段的具体来源编号")
        return take, take
    versions = take["versions"]
    v = versions[-1] if version is None else next((v for v in versions if v["version"] == version), None)
    require(v is not None, "该导演台版本不存在或尚未完成，未切换到其他版本")
    return take, v


def target_frame(take, shot=None, frame=None, hint=None):
    if shot is not None:
        value = str(shot).strip().casefold()
        match = [s for s in take["shots"] if s["id"].casefold()==value]
        if not match and value.isdecimal() and 0<int(value)<=len(take["shots"]):
            match = [take["shots"][int(value)-1]]
        require(len(match)==1, "镜头编号不存在或不唯一")
        return match[0]["start"]
    n = frame if frame is not None else (hint or {}).get("frame", 0)
    require(type(n) is int and 0 <= n < take["frames"], "定位超出原片时长")
    return n


def open_desk(root, cache, name, row, take, v, frame, idle=720, *, setup=False):
    key = take["key"]
    require(take["editable"] and re.fullmatch("[a-f0-9]{16}", key), "该预演只能观看")
    # Take() performs full checks on a cold start. Also check current bytes on a reused service.
    require(sha(local(root, v["media"])) == v["sha256"], "视频与原清单不一致，未打开")
    session = live_desk(root, cache, take)
    if not session:
        label = name+" · "+(f'{row["no"]:02d} ' if row["no"] is not None else "")+row["title"]
        args = ["--take", local(root, take["base"]), "--label="+label,
                "--cache-dir", cache, "--idle-minutes", idle]
        if setup:
            args.append("--setup")
        session = launch("director.py", args)
    n = v["version"]
    scene = resume(session, key, n)
    require(scene["series"]==key and scene["version"]==n and scene["clip"]==take["clip"]
            and Path(scene["path"]).resolve()==local(root, v["base"])
            and scene["backend"] == take["backend"], "本机服务返回的工程或版本不一致")
    require(scene.get("source",v["source"]) == v["source"], "当前会话绑定的输入已变化")
    changed, notes = scene["changed"], scene["notes"]
    trial = scene.get("trial")
    view = "trial" if trial else ("live" if changed else "clean")
    query = dict(clip=key, v=n, f=frame, view=view, tab="notes" if notes else "adjust")
    if trial:
        query["take"] = trial
    return dict(status="opened", mode="director", url=session["url"]+"#"+urlencode(query),
                pid=session["pid"], reused=bool(session.get("reused")), version=n, frame=frame,
                series=key, view=view, changed=changed, notes=notes, rev=scene["rev"],
                conflicts=scene["conflicts"], base=v["base"])


def gallery(root, cache, idle=720, *, take=None, frame=0, setup=False):
    args = ["--project-root", root, "--cache-dir", cache, "--idle-minutes", idle]
    if setup:
        args.append("--setup")
    session = launch("clip_gallery.py", args)
    health = get(session, "health")
    require(health == dict(ok=True, pid=session["pid"], clips=session["clips"]), "片段目录服务尚未就绪")
    link = session["url"]
    if take:
        require(sha(local(root, take["media"])) == take["sha256"], "原片已改变，未打开")
        link += "#"+urlencode(dict(watch=take["key"], f=frame))
    return dict(status="opened", mode="watch" if take else "gallery", url=link, frame=frame,
                pid=session["pid"], reused=bool(session.get("reused")))
