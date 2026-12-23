"""Open the local clip gallery, or resolve a registered preview by project, number or story."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
import re
import webbrowser

from clip_index import INDEX, known_projects, refresh, require, resolve_project
from clip_open import gallery, open_desk, select_take, target_frame
from clip_search import find, row_detail


def execute(a):
    cache = a.cache_dir.expanduser().resolve()
    if a.command == "projects":
        return dict(status="projects", projects=known_projects(cache))
    root, choices = resolve_project(cache, a.project_root, a.project)
    if not root:
        return dict(status="choose_project" if choices else "project_not_found", projects=choices,
                    message="请指定已登记的项目名或项目文件夹，项目重名时用 --project-root")
    require(not a.read_only or a.command in ("list", "find"), "只读扫描仅用于 list 或 find")
    require(a.idle_minutes >= 0, "空闲时间无效")
    data = refresh(root, cache, persist=not a.read_only)
    rows = data["clips"]
    base = dict(project=data["name"], root=str(root), project_id=data["project_id"],
                index=None if a.read_only or data.get("warnings") else INDEX,
                counts=dict(full=sum(not c["partial"] for c in rows),
                            playable=sum(not c["partial"] and bool(c["takes"]) for c in rows),
                            partial=sum(bool(c["partial"]) for c in rows)))
    if data["issues"]:
        base.update(issue_count=len(data["issues"]), issues=data["issues"][:5])
    if data.get("warnings"):
        base["warnings"] = data["warnings"]
    if a.command == "list":
        return dict(**base, status="listed", clips=[row_detail(r) for r in rows])
    if a.command == "gallery":
        return {**base, **gallery(root, cache, a.idle_minutes, setup=a.setup)}
    status, hits = find(data, a.query, a.clip, include_partial=a.partial)
    out = dict(**base, status=status, matches=hits)
    if status != "found":
        return out
    hit = hits[0]
    row = next(r for r in rows if r["clip"] == hit["clip"])
    if row["status"]=="planned" or (not a.take_key and not row["default"]):
        out["status"] = row["status"]
        return out
    version = None
    if a.version is not None:
        require(re.fullmatch(r"[vV]?\d{1,8}", a.version), "导演台版本号无效")
        version = int(a.version.lstrip("vV"))
    take, v = select_take(row, a.take_key, version)
    f = target_frame(take, a.shot, a.frame, hit.get("hit") if take["key"]==row["default"] else None)
    shot = next((s["id"] for s in take["shots"] if s["start"] <= f < s["end"]), None)
    out.update(selected=dict(key=take["key"], backend=take["backend"], editable=take["editable"],
                             shot=shot, frame=f, base=v["base"], version=v.get("version"),
                             source_version=take["source_version"], versions=[{
                                 k: item[k] for k in ("version","saved","rev","changed","notes")}
                                 for item in take["versions"]], issues=take["issues"]))
    if a.command=="open":
        if take["editable"]:
            out.update(open_desk(root, cache, data["name"], row, take, v, f, a.idle_minutes, setup=a.setup))
        else:
            out.update(gallery(root, cache, a.idle_minutes, take=take, frame=f, setup=a.setup))
    return out


def main(cli=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("command", choices=("projects","list","find","open","gallery"))
    project = parser.add_mutually_exclusive_group()
    project.add_argument("--project-root", type=Path, help="Folder containing .timeaigc/project.json")
    project.add_argument("--project", help="Exact known project title, ID or folder name")
    parser.add_argument("--cache-dir", type=Path, default=Path(os.environ.get(
        "TIMEAIGC_PREVIS_CACHE", Path.home()/".cache"/"timeaigc-previs"/"v23")))
    parser.add_argument("--clip", help="Exact clip ID, title or segment number")
    parser.add_argument("--query", default="", help="Story, actor or dialogue")
    parser.add_argument("--partial", action="store_true", help="Also search partial clips")
    parser.add_argument("--take-key", help="Specific source from the list of options")
    parser.add_argument("--version", help="Director version, e.g. V02")
    seek = parser.add_mutually_exclusive_group()
    seek.add_argument("--shot", help="Shot ID or one-based shot number")
    seek.add_argument("--frame", type=int, help="Zero-based frame")
    parser.add_argument("--read-only", action="store_true", help="Inspect without saving an index or project shortcut")
    parser.add_argument("--idle-minutes", type=int, default=720)
    parser.add_argument("--setup", action="store_true",
                        help="Allow private Python bootstrap and missing renderer dependencies on first use in a new desk")
    parser.add_argument("--browser-open", action="store_true", help="Also launch the system browser")
    a = parser.parse_args(cli)
    result = execute(a)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False), flush=True)
    if a.browser_open and result.get("url"):
        webbrowser.open(result["url"], new=2)
