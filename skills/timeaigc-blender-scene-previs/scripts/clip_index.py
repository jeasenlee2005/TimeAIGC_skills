"""Project-local, reconstructible clip index. No media decoding or geometry loading on search."""
from __future__ import annotations
import hashlib
import os
from pathlib import Path, PureWindowsPath
import re
import unicodedata

from director_model import atomic, regular, require, safe_id, series_key
from render_audit import read, sha

INDEX = ".timeaigc/clip-index.json"
PROJECT = ".timeaigc/project.json"
SCHEMA = "timeaigc-clip-index/v1"
ERRORS = (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError, RuntimeError)
ENGINES = {"blender": "Blender", "three": "Three.js", "cpp": "C++"}


def short(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def text(value, limit=160):
    return " ".join(value.split())[:limit] if isinstance(value, str) else ""


def norm(value):
    return "".join(c for c in unicodedata.normalize("NFKC", text(value, 4096)).casefold() if c.isalnum())


def local(root, value, anchor=None):
    """No absolute paths, parent paths, Windows drives/streams, junctions or escaping links."""
    require(isinstance(value, str) and value and not PureWindowsPath(value).anchor
            and ":" not in value and "\0" not in value, "工程相对路径无效")
    rel = Path(value.replace("\\", "/"))
    require(not rel.is_absolute() and ".." not in rel.parts, "文件不在工程内")
    return regular(root, (anchor or root)/rel)


def entry_path(value):
    return value.get("path", value.get("manifest")) if isinstance(value, dict) else value


def document(root):
    data = read(local(root, PROJECT))
    require(isinstance(data, dict) and isinstance(data.get("previews", []), (list, dict)), "项目的预演登记格式无效")
    return data


def synopsis(root, doc):
    """Only import a single confirmed segment table referenced by the project."""
    docs = doc.get("documents", {})
    entries = docs.get("segments", []) if isinstance(docs, dict) else []
    tables = []
    for entry in entries if isinstance(entries, list) else [entries]:
        try:
            p = local(root, entry_path(entry))
            if p.suffix.lower() != ".md" or not p.is_file() or p.stat().st_size > 8_000_000:
                continue
            lines = p.read_text("utf-8-sig").splitlines()
            if not lines or not re.search(r"(?:状态\s*[:：]\s*已确认|【已确认】)", lines[0]):
                continue
            title = re.search(r"《([^》]+)》", lines[0])
            table, head = {}, None
            for raw in lines:
                if not raw.strip().startswith("|"):
                    if table:
                        break
                    continue
                cols = [c.strip().strip("*") for c in raw.strip().strip("|").split("|")]
                if "片段" in cols and "叙事任务" in cols:
                    head = cols
                    continue
                if not head:
                    continue
                row = dict(zip(head, cols))
                match = re.fullmatch(r"(?:片段\s*)?(\d{1,6})[\s·｜:：-]*(.*)", row.get("片段", ""))
                if match:
                    no = int(match[1])
                    require(no not in table, "规划表片段号重复")
                    length = re.match(r"(\d+(?:\.\d+)?)\s*秒", row.get("时长", ""))
                    table[no] = dict(title=text(match[2]), summary=text(row.get("叙事任务"), 300),
                                     duration=float(length[1]) if length else 0, time=text(row.get("全片时间")))
            if table:
                tables.append((title[1] if title else "", table))
        except ERRORS:
            continue
    return tables[0] if len(tables) == 1 else ("", {})


def project_name(root, doc, plan_title):
    return text(doc.get("title") or doc.get("project_name") or doc.get("name") or plan_title, 100) or root.name


def remember(root, data, cache):
    # Local directory of known roots. Never store service tokens, notes, transcripts or user media here.
    base = regular(cache, cache/"clip-projects")
    path = regular(cache, base/(short(os.path.normcase(str(root)))+".json"))
    item = dict(name=data["name"], project_id=data["project_id"], root=str(root))
    write_changed(path, item)


def known_projects(cache):
    records = []
    for p in sorted(regular(cache, cache/"clip-projects").glob("*.json")):
        try:
            item = read(regular(cache, p))
            root = Path(item["root"])
            require(root.is_absolute() and root.resolve() == root, "项目已迁移")
            require(p.stem == short(os.path.normcase(str(root))), "项目位置无效")
            doc = document(root)
            require(item["project_id"] == doc.get("project_id", ""), "项目身份已变化")
            records.append(dict(name=project_name(root, doc, synopsis(root, doc)[0]),
                                root=str(root), project_id=item["project_id"]))
        except ERRORS:
            continue
    return records


def resolve_project(cache, requested=None, name=None):
    if requested:
        root = Path(requested).expanduser().resolve()
        document(root)
        return root, []
    choices = known_projects(cache)
    here = next((p for p in (Path.cwd(), *Path.cwd().parents) if (p/PROJECT).is_file()), None)
    if here:
        doc = document(here)
        current = dict(name=project_name(here, doc, synopsis(here, doc)[0]),
                       root=str(here), project_id=doc.get("project_id", ""))
        if not name:
            return here, []
        if not any(Path(row["root"]) == here for row in choices):
            choices.append(current)
    if name:
        choices = [row for row in choices if norm(name) and norm(name) in
                   (norm(row["name"]), norm(row["project_id"]), norm(Path(row["root"]).name))]
        if len(choices) == 1:
            return Path(choices[0]["root"]), []
    return None, choices


def write_changed(path, item):
    try:
        if path.is_file() and read(path) == item:
            return
    except ERRORS:
        pass
    atomic(path, item)


def number(value):
    m = re.fullmatch(r"(?:片段|段|segment|clip|seg)?[\s_-]*0*(\d{1,6})", str(value), re.I)
    return int(m[1]) if m else None


def registrations(doc):
    """Only use registered manifests. A derivative belongs to its base, never to a new clip."""
    rows = doc.get("previews", [])
    it = rows.items() if isinstance(rows, dict) else enumerate(rows)
    for key, value in it:
        row = value if isinstance(value, dict) else {"manifest": value}
        if row.get("status") in ("failed", "rendering", "deleted", "draft"):
            continue
        if isinstance(row.get("versions"), dict):
            for ver, ref in row["versions"].items():
                chosen = row.get("active_version")
                yield str(key), row, entry_path(ref), ver, ver == chosen or (not chosen and len(row["versions"]) == 1)
        elif row.get("manifest"):
            yield "", row, row["manifest"], None, True


def frames_for(shots, count):
    # One representative frame in each of three separated shots. Avoid a terminal fade/black frame.
    n = len(shots)
    if n >= 3:
        def priority(i):
            row = shots[i]
            label = row.get("source", "").split("】", 1)[0] or row.get("summary", "")
            return (abs(i-n//2) + 3*bool(re.search("手部|双手|腰部|空镜|黑场|遮挡", label))
                    - .7*bool(re.search("双人|多人|全景", label)))
        end = min(n-1, max(n//2+1, int(n*.85)))
        middle = min(range(max(1, n//3), min(end, 2*n//3+1)), key=priority)
        chosen = [shots[i] for i in (0, middle, end)]
        return [min(count-1, (row["start"]+row["end"]-1)//2) for row in chosen]
    return sorted({min(count-1, int(count*f)) for f in (.15, .5, .85)})


def story(timeline, fps, count):
    shots = []
    for i, row in enumerate(timeline.get("shots", [])):
        start = int(row["start_frame"]) if "start_frame" in row else round(row["start"]*fps)
        end = int(row["end_frame"]) if "end_frame" in row else round(row["end"]*fps)
        require(0 <= start < end <= count and (not shots or start >= shots[-1]["end"]), "切镜范围无效")
        source = text(row.get("source_text"), 1200)
        summary = text(row.get("summary"), 200) or re.sub(r"^.{0,120}?【镜头语言[^】]*】", "", source)[:75]
        shots.append(dict(id=text(row.get("id"), 60) or f"S{i+1:02d}", start=start, end=end,
                          summary=summary, dialogue=text(row.get("dialogue"), 400), source=source))
    names = [text(actor.get("character_name") or actor.get("name"), 60) for actor in timeline.get("actors", [])]
    return shots, list(dict.fromkeys(filter(None, names)))


def media_file(root, desc, anchor):
    path = local(root, entry_path(desc), anchor)
    digest = desc.get("sha256") if isinstance(desc, dict) else None
    require(path.is_file() and path.suffix.lower() == ".mp4" and path.stat().st_size > 0,
            "找不到已登记的预演视频")
    require(isinstance(digest, str) and re.fullmatch("[a-f0-9]{64}", digest), "缺少原视频摘要")
    return dict(media=path.relative_to(root).as_posix(), sha256=digest)


def read_registration(root, project_id, ident, entry, path, ver, active):
    p = local(root, path)
    if p.relative_to(root).parts[0] == "导演操作台":
        return None
    require(p.name == "preview-manifest.json", "不是预演清单")
    if entry.get("manifest_sha256") and not ver:
        require(sha(p) == entry["manifest_sha256"], "预演清单已改变")
    m = read(p)
    require(m.get("kind", "previs") == "previs" and m.get("status") in
            ("ready", "needs_review", "local-verified"), "尚未完成预演")
    files = m.get("files", {})
    direct = bool(files.get("clean_video")) and m.get("status") == "local-verified"
    desc = files.get("clean_video") if direct else (files.get("video") or m.get("clean_video"))
    video = media_file(root, desc, p.parent if direct else root)
    folder = local(root, video["media"]).parent
    ident = ident or m.get("clip_id") or m.get("id") or folder.name
    require(safe_id(ident) and (not m.get("clip_id") or ident == m["clip_id"]), "片段标识不一致")
    fps = float(m["fps"])
    count = int(m.get("frame_count") or round(float(m["duration"])*fps))
    require(0 < fps <= 240 and 0 < count <= 100_000_000, "预演时长或帧率无效")
    tl_path = (local(root, entry_path(files["timeline"])) if files.get("timeline") and not direct
               else regular(root, folder/"timeline-v2.json"))
    tl = {}
    if tl_path.is_file():
        tl = read(tl_path)
        digest = m.get("source_timeline_sha256") if direct else (files.get("timeline") or {}).get("sha256")
        if digest:
            require(sha(tl_path) == digest, "时间线与登记不一致")
        require(tl.get("frame_count", count) == count and tl.get("fps", fps) == fps, "时间线时长不一致")
    elif files.get("spec"):
        spec = read(local(root, entry_path(files["spec"])))
        tl = next((c for c in spec["clips"] if c["id"] == ident), {})
    for source in (entry, m, tl):
        require(not project_id or not source.get("project_id") or source["project_id"] == project_id,
                "预演来自其他项目")
    shots, actors = story(tl, fps, count)
    base = folder.relative_to(root).as_posix()
    backend = tl.get("render_input", {}).get("backend")
    editable = bool(direct and backend in ENGINES and tl.get("project_id") and m.get("render_receipt")
                    and all(regular(root, folder/f).is_file() for f in
                            ("input-spec.json", "motion.json", "bundle.json", "registry-binding.json",
                             "review.mp4", "render-evidence.json", "blend-validation.json")))
    versions, issues = [], []
    key = short("watch:"+video["media"])
    if editable:
        source = sha(folder/"input-spec.json")
        key = series_key(base, tl["project_id"], ident, source, m["source_timeline_sha256"])
        versions, issues = versions_for(root, base, ident, key, video, source)
    name = text(entry.get("name") or m.get("name"))
    title = re.sub(r"^(?:片段|segment|clip)\s*\d+[\s·｜:：-]*", "", name, flags=re.I)
    return dict(clip=ident, key=key, title=title, partial=text(entry.get("parent_clip_id") or m.get("parent_clip_id")),
                source_version=ver or m.get("version"), active=active, manifest=p.relative_to(root).as_posix(),
                base=base, editable=editable, backend=backend if backend in ENGINES else "legacy",
                fps=fps, frames=count, duration=round(count/fps, 3), thumbs=frames_for(shots, count),
                actors=actors, shots=shots, versions=versions, issues=issues, **video)


def versions_for(root, base, ident, key, video, source):
    """Read only small metadata. The director performs the final full media and draft validation."""
    store = regular(root, root/"导演操作台"/(ident[:36]+"-"+key))
    result, issues = {1: dict(version=1, source=source, base=base, **video)}, []
    for f in sorted(store.glob("v[0-9]*/director.json"), key=lambda f: (len(f.parent.name), f.parent.name)):
        if not re.fullmatch(r"v[0-9]{3,8}", f.parent.name):
            continue
        try:
            v = read(regular(root, f))
            if v["state"] != "ready":
                continue
            n = int(f.parent.name[1:])
            require(v["schema"] == "timeaigc-director/v1" and n > 1 and n == v["version"]
                    and v["series"] == key and v["base"] == base and v["clip"] == ident
                    and v["parent"] in result and v["source"] == result[v["parent"]]["source"], "版本来源不符")
            folder = regular(root, f.parent/"take"/"build"/ident)
            m = read(regular(root, folder/"preview-manifest.json"))
            require(m["status"] == "local-verified" and sha(regular(root, folder/"input-spec.json")) == v["spec_sha256"],
                    "版本材料不完整")
            result[n] = dict(version=n, source=v["spec_sha256"], base=folder.relative_to(root).as_posix(),
                             **media_file(root, m["files"]["clean_video"], folder))
        except ERRORS as exc:
            issues.append(f.parent.name+" · "+str(exc)[:120])
    for n, row in result.items():
        row.update(rev=0, changed=0, notes=0, saved=None)
        try:
            draft = regular(root, store/f"draft-v{n:03d}.json")
            if draft.is_file():
                data = read(draft)
                require(data["version"] == n and data["source"] == row["source"] and data["series"] == key,
                        "草稿来源不符，保留原文件")
                row.update(rev=data["rev"], changed=len(data["edits"]["shots"]),
                           notes=len(data["edits"]["notes"]), saved=data["saved"])
        except ERRORS as exc:
            issues.append(f"V{n:02d} · "+str(exc)[:120])
    return list(result.values()), issues


def default_take(row):
    return next((t for t in row["takes"] if t["key"] == row["default"]), None)


def build(root):
    doc = document(root)
    title, table = synopsis(root, doc)
    project_id = doc.get("project_id", "")
    items, issues, missing, parents = {}, [], {}, {}
    for ident, entry, path, ver, active in registrations(doc):
        if ident and entry.get("parent_clip_id"):
            parents[ident] = text(entry["parent_clip_id"])
        try:
            take = read_registration(root, project_id, ident, entry, path, ver, active)
            if not take:
                continue
            identity = (take["clip"], take["media"])
            old = items.get(identity)
            if old:
                richer = take if take["editable"] or not ver else old
                wrapper = take if ver else old
                take = {**richer, **{k: wrapper[k] for k in ("partial","title","source_version","active")}}
            items[identity] = take
        except ERRORS as exc:
            issues.append(dict(clip=ident, manifest=text(path, 240), issue=str(exc)[:140]))
            if ident and active:
                missing[ident] = entry
    grouped = {k: [] for k in missing}
    for (ident, _), take in items.items():
        grouped.setdefault(ident, []).append(take)
    used, clips = set(), []
    for ident, takes in grouped.items():
        partial = parents.get(ident) or next((t["partial"] for t in takes if t["partial"]), "")
        no = number(partial or ident)
        if no is not None and not partial:
            used.add(no)
        plan = table.get(no, {})
        choices = [t for t in takes if t["editable"] and t["active"]]
        if not choices:
            choices = [t for t in takes if t["active"]]
        pick = choices[0] if len(choices) == 1 else None
        status = ("choose" if len(choices)>1 else "missing" if not choices
                  else "editable" if pick["editable"] else "watch")
        name = plan.get("title") or next((t["title"] for t in takes if t["title"]), "") or ident
        ref = pick or (takes[0] if takes else {})
        if partial:
            excerpt = ref.get("shots", [])
            label = "–".join(dict.fromkeys([excerpt[0]["id"],excerpt[-1]["id"]])) if excerpt else ident
            name += " · 局部 "+label
        desc = plan.get("summary") if not partial else None
        summary = desc or " · ".join(s["summary"] for s in ref.get("shots", [])[:2] if s["summary"])
        clips.append(dict(clip=ident, no=no, partial=partial, status=status, title=name, summary=summary[:300],
                          time=plan.get("time", "") if not partial else "", duration=ref.get("duration", 0),
                          takes=takes, default=pick["key"] if pick else None))
    for no, plan in table.items():
        if no not in used:
            clips.append(dict(no=no, clip=f"segment{no:02d}", status="planned", default=None,
                              partial="", takes=[], **plan))
    clips.sort(key=lambda c: (c["no"] if c["no"] is not None else 10**9, bool(c["partial"]), c["clip"]))
    return dict(schema=SCHEMA, project_id=project_id, name=project_name(root, doc, title),
                clips=clips, issues=issues)


def refresh(root, cache, *, persist=True):
    root, cache = Path(root).resolve(), Path(cache).resolve()
    data = build(root)
    if persist:
        errors = []
        for operation in (lambda: write_changed(local(root, INDEX), data), lambda: remember(root, data, cache)):
            try:
                operation()
            except ERRORS as exc:
                errors.append("未写入片段索引或工程记录 · "+str(exc)[:140])
        if errors:
            data["warnings"] = errors
    return data


def after_render(root, cache):
    """Do not invalidate or roll back a verified render if optional indexing is unavailable."""
    try:
        data = refresh(root, cache)
        return dict(index=INDEX, clips=len(data["clips"]), warnings=data.get("warnings", []),
                    issues=len(data["issues"]))
    except ERRORS as exc:
        return dict(warnings=["预演已完成，目录可稍后重建 · "+str(exc)[:180]])
