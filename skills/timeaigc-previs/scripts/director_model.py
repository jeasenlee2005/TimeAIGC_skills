"""Local director desk. Bind a verified v2.3 clip and accept camera-only edits."""
from __future__ import annotations
import copy
import hashlib
import json
import math
from pathlib import Path
import re
import tempfile
import threading
from datetime import datetime, timezone

from motion_track import sample, swept_warnings, validate_shot
from render_audit import read, sha, check_receipt


def require(ok, message):
    if not ok:
        raise ValueError(message)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def atomic(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf8", newline="\n") as f:
        tmp = Path(f.name)
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)
    try:
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def regular(root, path):
    require(path.resolve().is_relative_to(root) and path.resolve() == path, "请使用工程内的真实目录和文件")
    return path


def safe_id(v):
    return isinstance(v, str) and v and all(c.isalnum() or c in "_-" for c in v)


def find_folder(path):
    path = Path(path).expanduser().resolve()
    if path.name in ("preview-manifest.json", "render-summary.json", "clean.mp4", "review.mp4"):
        path = path.parent
    if (path / "render-summary.json").is_file():
        meta = read(path / "render-summary.json")
        require(safe_id(meta["clip"]) and meta["status"] == "media-verified-needs-visual-review",
                "预演还没有生成并校验两版视频")
        path = regular(path, path / "build" / meta["clip"])
    require((path / "preview-manifest.json").is_file(),
            "请选择完整的 v2.3 输出目录，单独一条 MP4 没有可编辑的场景和分镜轨迹")
    return path


def actor_height(actor):
    # Quadrupeds have named dimensions. Do not silently assign human height to other proxies.
    measures = actor.get("measurements_m", {})
    h = actor.get("height_m") or next((measures.get(k) for k in
        ("head_top_height", "body_height", "shoulder_height", "height") if measures.get(k)), None)
    require(number(h) and h > 0, "无法读取角色登记高度")
    return h


def camera_values(c):
    return dict(position=list(c["position"]), target=list(c["target"]), lens=c.get("lens", 28),
                roll_degrees=c.get("roll_degrees", 0))


def control(shot, length):
    keys = shot.get("camera_keys")
    if not keys:
        keys = [dict(frame=0, **camera_values(shot["camera_start"]))]
        if length > 1:
            keys.append(dict(frame=length-1, **camera_values(shot.get("camera_end", shot["camera_start"]))))
    return {"keys": [dict(frame=k["frame"], **camera_values(k)) for k in keys],
            "interpolation": shot.get("camera_interpolation", "linear"), "explicit": "camera_keys" in shot}


def stable_up(shot, ctrl, row):
    """Keep the unrolled Blender orientation when editing a completely vertical shot."""
    if "camera_up" in shot:
        return shot["camera_up"]
    if any(math.dist(k["position"][:2], k["target"][:2]) > 1e-8 for k in ctrl["keys"]):
        return None
    m = row["camera"]
    angle = math.radians(ctrl["keys"][0]["roll_degrees"])
    right, up = [m[0], -m[8], m[4]], [m[1], -m[9], m[5]]
    return [u*math.cos(angle)-r*math.sin(angle) for r, u in zip(right, up)]


def number(n):
    return type(n) in (int, float) and math.isfinite(n) and abs(n) <= 1e6


def check_camera(c):
    for dim in ("position", "target"):
        v = c[dim]
        require(type(v) is list and len(v) == 3 and all(map(number, v)), "机位或目标点数值无效")
    require(number(c["lens"]) and 10 <= c["lens"] <= 200, "焦距需在 10–200 mm 范围内")
    require(number(c["roll_degrees"]), "横滚角无效")


def validate_control(value, count):
    require(type(value) is dict and set(value) == {"keys", "interpolation", "explicit"}, "需要完整的相机控制点")
    keys = value["keys"]
    require(value["interpolation"] in ("linear", "smooth") and type(value["explicit"]) is bool, "插值方式无效")
    require(type(keys) is list and min(2, count) <= len(keys) <= count, "关键帧数量无效")
    require(value["explicit"] or len(keys) <= 2, "带中间关键帧的运镜需要显式路径")
    last = -1
    for k in keys:
        require(type(k) is dict and set(k) == {"position", "target", "lens", "roll_degrees", "frame"},
                "控制点字段不完整或包含未支持的参数")
        require(type(k["frame"]) is int and last < k["frame"] < count, "关键帧必须位于镜内且严格递增")
        last = k["frame"]
        check_camera(k)
    require(keys[0]["frame"] == 0 and last == count-1, "关键帧必须覆盖镜头首尾")
    require(count != 1 or not value["explicit"], "单帧镜头只能调整一处机位")


def apply_control(shot, value):
    keys = value["keys"]
    shot["camera_start"] = camera_values(keys[0])
    shot["camera_end"] = camera_values(keys[-1])
    shot["camera_interpolation"] = value["interpolation"]
    if value["explicit"]:
        shot["camera_keys"] = copy.deepcopy(keys)
    else:
        shot.pop("camera_keys", None)


def motion_peaks(shot, count):
    """Largest transitions inside one shot. Never treat a cut as a camera jump."""
    peaks = {"step": (0, 0), "jerk": (0, 0), "turn": (0, 0), "zoom": (0, 0)}
    def push(kind, value, frame):
        if value > peaks[kind][0]:
            peaks[kind] = value, frame
    old = previous_step = None
    for frame in range(count):
        cam = sample(shot, frame, count)
        pos, target = cam["position"], cam["target"]
        distance = math.dist(pos, target)
        forward = [(t-p)/distance for t, p in zip(target, pos)]
        # Include horizon flips near a vertical view, not just the sightline.
        x, y, z = forward
        a, b, c = cam.get("camera_up", [0, 0, 1])
        right = [y*c-z*b, z*a-x*c, x*b-y*a]
        length = math.hypot(*right)
        right = [n/length for n in right] if length > 1e-8 else [1, 0, 0]
        if old is not None:
            p0, dir0, r0, roll0, lens0 = old
            step = [x-y for x, y in zip(pos, p0)]
            push("step", math.hypot(*step), frame)
            if previous_step:
                push("jerk", math.dist(previous_step, step), frame)
            previous_step = step
            angle = max(math.degrees(2*math.asin(min(1, math.dist(u,v)/2))) for u,v in
                        ((dir0, forward), (r0, right)))
            push("turn", max(angle, abs(cam["roll_degrees"]-roll0)), frame)
            push("zoom", abs(math.log(cam["lens"]/lens0)), frame)
        old = pos, forward, right, cam["roll_degrees"], cam["lens"]
    return peaks


def motion_report(take, output, changed):
    """Return editorial hints, not safety gates. Allow deliberate fast moves."""
    revised = next(c for c in output["clips"] if c["id"] == take.ident)
    hints = []
    for i in sorted(map(int, changed)):
        cut = take.shots[i]
        n = cut["end"]-cut["start"]
        before = motion_peaks(take.clip["shots"][i], n)
        after = motion_peaks(revised["shots"][i], n)
        # Compare against the original move so an already fast chase can retain its pace.
        for key, floor, label in (("step", .75, "单帧位移较大"), ("turn", 24, "视线或横滚变化较快"),
                                  ("jerk", .17, "移动速度变化较大"), ("zoom", .18, "焦距变化较快")):
            value, f = after[key]
            if value > max(floor, 2.5*before[key][0]):
                hints.append({"shot":i, "frame":cut["start"]+f, "issue":label})
                break
    return hints


class Take:
    """All paths are selected locally, never by a browser payload."""
    def __init__(self, path, version=1, parent=None, changed=None, created=None):
        self.root = root = find_folder(path)
        self.project = next((p for p in root.parents if (p/".timeaigc/project.json").is_file()), None)
        require(self.project is not None, "请把完整预演放在保留 .timeaigc/project.json 的原工程中")
        self.version = version
        self.parent = parent
        self.created = created
        self.changed = changed or []
        self.manifest = m = read(root / "preview-manifest.json")
        self.timeline = t = read(root / "timeline-v2.json")
        self.backend = t["render_input"]["backend"]
        require(m["kind"] == "previs" and m["status"] == "local-verified" and
                m["source_timeline_sha256"] == sha(root / "timeline-v2.json") and
                m["frame_count"] == t["frame_count"] and m["fps"] == t["fps"], "预演时间线与验收清单不符")
        for key, file in (("clean_video", "clean.mp4"), ("review_video", "review.mp4")):
            item = m["files"][key]
            require(item["path"] == file and sha(regular(root, root/file)) == item["sha256"],
                    file + " 与验收清单不符")
        check_receipt(root, t, m)
        self.bundle, self.track = read(root/"bundle.json"), read(root/"motion.json")
        self.spec = read(root / "input-spec.json")
        self.binding = read(root / "registry-binding.json")
        require(sha(root / "registry-binding.json") == t["registry_binding_sha256"], "角色绑定信息已变化")
        choices = [c for c in self.spec["clips"] if c["id"] == root.name]
        if not choices:
            choices = [c for c in self.spec["clips"] if c["storyboard_text"] == t["storyboard_text"]
                       and [i["id"] for i in c["shots"]] == [i["id"] for i in t["shots"]]]
        require(len(choices) == 1 and safe_id(choices[0]["id"]), "无法唯一匹配已渲染片段")
        self.clip = c = choices[0]
        self.ident = c["id"]
        self.digest = sha(root / "input-spec.json")
        require(len(t["shots"]) == len(c["shots"]) and c["storyboard_text"] == t["storyboard_text"],
                "分镜与输入场景不一致")
        self.shots = []
        end = 0
        for a, b in zip(t["shots"], c["shots"]):
            start, end_frame = a["start_frame"], a["end_frame"]
            require(start == end and end_frame > start and a["id"] == b["id"] and
                    start == round(b["start"]*t["fps"]) and end_frame == round(b["end"]*t["fps"]),
                    "镜头边界不连续或输入场景不一致")
            end = end_frame
            ctrl = control(b, end-start)
            self.shots.append(dict(id=a["id"], start=start, end=end, summary=a["summary"],
                                   dialogue=a["dialogue"], source=a["source_text"], control=ctrl,
                                   up=stable_up(b, ctrl, self.track["frames"][start])))
        require(end == t["frame_count"] and [s["start"] for s in self.shots[1:]] == m["cuts_zero_based"],
                "切镜位置与验收清单不符")

    def describe(self):
        return dict(version=self.version, parent=self.parent, changed=self.changed, created=self.created,
                    backend=self.backend)

    def scene(self):
        t = self.timeline
        actors = [dict(id=a["id"], name=a["character_name"], color=a["color"], height=actor_height(a))
                  for a in t["actors"]]
        objects = [{k: o[k] for k in ("id", "kind", "role", "location", "size", "rotation_z",
                                      "color", "label", "collidable", "plan_hidden") if k in o} for o in self.spec["objects"]]
        return {**self.describe(), "clip": self.ident, "sceneId": self.spec["scene_id"],
                "path": str(self.root), "bounds": self.spec["bounds"], "objects": objects, "actors": actors,
                "shots": self.shots, "width": t["width"], "height": t["height"], "fps": t["fps"],
                "frames": self.track["frames"], "meshCount": len(self.bundle["meshes"]),
                "reviewHeight": t["height"] + self.manifest["review_layout"]["panel_height"]}

    def clean_edits(self, edits):
        require(type(edits) is dict and set(edits) == {"shots", "notes"}, "需要按镜头提交修改")
        changes, notes = edits["shots"], edits["notes"]
        require(type(changes) is dict and type(notes) is list and len(notes) <= 300, "修改格式或批注数量有误")
        out = {}
        for key, value in changes.items():
            require(isinstance(key, str) and re.fullmatch(r"0|[1-9][0-9]{0,5}", key)
                    and int(key) < len(self.shots), "镜头序号无效")
            shot = self.shots[int(key)]
            validate_control(value, shot["end"]-shot["start"])
            if value != shot["control"]:
                out[key] = value
        seen=set()
        for note in notes:
            require(type(note) is dict and {"shot", "frame", "text"}<=set(note)
                    and set(note)<={"shot","frame","text","id","status","result"}
                    and type(note["shot"]) is int
                    and 0 <= note["shot"] < len(self.shots), "批注镜号错误")
            if "id" in note:
                ident=note["id"]
                require(isinstance(ident,str) and re.fullmatch('[a-f0-9]{16,32}',ident)
                        and ident not in seen,"批注标识无效或重复")
                seen.add(ident)
            require(note.get("status","pending") in ("pending","applied","confirmed"),"批注状态无效")
            require(isinstance(note.get("result",""),str) and len(note.get("result",""))<=300,
                    "批注执行记录过长")
            shot = self.shots[note["shot"]]
            require(type(note["frame"]) is int and shot["start"] <= note["frame"] < shot["end"] and
                    isinstance(note["text"], str) and note["text"].strip() and len(note["text"]) <= 1000,
                    "批注必须定位在镜头内且不超过 1000 字")
        return {"shots": out, "notes": notes}

    def revised(self, edits):
        from registry_binding import validate_registry_binding
        from scene_binding import validate_scene_binding
        from character_registry import resolve_clip_actors
        from scene_spec import validate
        require(self.digest == sha(self.root / "input-spec.json"), "打开后输入已变动，请重新载入")
        require(sha(self.root/"registry-binding.json") == self.timeline["registry_binding_sha256"], "绑定已变化")
        validate_registry_binding(self.binding, self.project, self.root)
        validate_scene_binding(self.binding, self.project)
        changes = self.clean_edits(edits)["shots"]
        require(changes, "尚未修改相机。请先点 Agent 批量试拍，或直接调机")
        output = copy.deepcopy(self.spec)
        clip = next(c for c in output["clips"] if c["id"] == self.ident)
        previous = clip.get("director_camera_shots", [])
        for key, value in changes.items():
            i = int(key)
            info = self.shots[i]
            shot = clip["shots"][i]
            apply_control(shot, value)
            if info["up"] is not None:
                shot["camera_up"] = info["up"]
            validate_shot(shot, info["end"]-info["start"], check_camera)
        clip["director_camera_shots"] = sorted(set(previous) | {int(i)+1 for i in changes})
        actors, _ = resolve_clip_actors(self.project, clip.get("actors", []), scene_id=output["scene_id"])
        resolved = {**clip, "actors": actors}
        validate({**output, "clips": [resolved]})
        warnings = swept_warnings(output, resolved)
        require(not warnings, "检测到穿模风险，请调整路径后重试。" + "，".join(warnings[:6]))
        return output

    def compare(self, parent):
        require(self.project == parent.project and self.ident == parent.ident and self.backend == parent.backend
                and self.timeline["shots"] == parent.timeline["shots"] and
                self.timeline["storyboard_text"] == parent.timeline["storyboard_text"] and
                self.timeline["actors"] == parent.timeline["actors"] and
                self.binding["source_scene"] == parent.binding["source_scene"], "新版的场景、角色或分镜发生变化")
        for field in ("width", "height", "fps", "frame_count"):
            require(self.timeline[field] == parent.timeline[field], "新版时间参数或分辨率发生变化")
        untouched = {s["id"] for i, s in enumerate(self.shots) if i not in self.changed}
        for a, b in zip(self.track["frames"], parent.track["frames"]):
            require(a["actors"] == b["actors"] and a["shot"] == b["shot"], "角色走位或切镜与原版不一致")
            if a["shot"] in untouched:
                require(a == b, "未编辑的镜头发生变化")


def series_key(relative, project_id, clip, spec_sha256, timeline_sha256):
    """Stable across project moves. Keep the exact input order used by existing desks."""
    sources = [relative, project_id, clip, spec_sha256, timeline_sha256]
    return hashlib.sha256(json.dumps(sources).encode()).hexdigest()[:16]


class Series:
    """A stable set of takes. A failed attempt never enters the playable version list."""
    def __init__(self, path, title=None):
        # Opening any saved version should bring back the whole family, including the original.
        picked = find_folder(path)
        self.preferred = None
        version_dir = picked.parent.parent.parent
        receipt = version_dir/"director.json"
        if picked.parent.parent.name == "take" and receipt.is_file():
            entry = read(receipt)
            if entry.get("schema") == "timeaigc-director/v1" and entry.get("base"):
                project = next((p for p in picked.parents if (p/".timeaigc/project.json").is_file()), None)
                require(project and version_dir.parent.parent == project/"导演操作台", "无法确认版本所属工程")
                path = regular(project, project/entry["base"])
                self.preferred = entry["version"]
        self.first = first = Take(path)
        t = first.timeline
        self.key = series_key(first.root.relative_to(first.project).as_posix(), t["project_id"],
                              first.ident, first.digest, first.manifest["source_timeline_sha256"])
        self.dir = regular(first.project, first.project/"导演操作台"/(first.ident[:36]+"-"+self.key))
        self.title = title or first.project.name + " · " + first.ident
        self.guard = threading.RLock()
        self.takes = {1: first}
        self.failures = []
        versions = (p for p in self.dir.glob("v[0-9]*/director.json") if re.fullmatch(r"v[0-9]{3,8}", p.parent.name))
        for previous in sorted(versions, key=lambda v: int(v.parent.name[1:])):
            try:
                record = read(regular(self.dir, previous))
                version = int(previous.parent.name[1:])
                require(version >= 2 and version == record["version"] and record["series"] == self.key,
                        "版本来源不符")
                if record["state"] != "ready":
                    continue
                take = Take(previous.parent/"take", version, record["parent"], record["changed"], record["created"])
                require(take.digest == record["spec_sha256"], "新版参数已被改动")
                take.compare(self.takes[take.parent])
                self.takes[version] = take
            except (OSError, ValueError, TypeError, KeyError, IndexError) as exc:
                self.failures.append(previous.parent.name + " · " + str(exc)[:180])

        if self.preferred is not None:
            require(self.get(self.preferred).root == picked, "版本记录与实际文件不一致")

    def index(self):
        with self.guard:
            return dict(id=self.key, title=self.title, clip=self.first.ident, backend=self.first.backend,
                        shots=len(self.first.shots), versions=[t.describe() for t in self.takes.values()],
                        issues=self.failures, preferred=self.preferred)

    def get(self, version):
        with self.guard:
            require(type(version) is int and version in self.takes, "找不到已完成的版本")
            return self.takes[version]

    def draft_path(self, take):
        return regular(take.project, self.dir/f"draft-v{take.version:03d}.json")

    def draft(self, take):
        with self.guard:
            path = self.draft_path(take)
            if path.exists():
                data = read(path)
                require(data["series"] == self.key and data["source"] == take.digest and
                        data["version"] == take.version, "草稿与当前版本不匹配")
                return dict(rev=data["rev"], edits=take.clean_edits(data["edits"]), saved=data["saved"])
            return dict(rev=0, edits={"shots": {}, "notes": []}, saved=None)

    def save(self, take, rev, changes):
        with self.guard:
            data = self.draft(take)
            require(type(rev) is int and data["rev"] == rev, "另一窗口已修改草稿。请先导出本页修改，再刷新")
            changes = take.clean_edits(changes)
            if data["edits"] != changes:
                data = dict(rev=rev+1, edits=changes, saved=now())
                info = dict(series=self.key, source=take.digest, version=take.version, clip=take.ident,
                            shot_ids=[s["id"] for s in take.shots], **data)
                atomic(self.draft_path(take), info)
                from director_sync import stamp
                stamp(self, take, change=True)
            return data

    def reserve(self, parent, edits, spec):
        with self.guard:
            base = regular(parent.project, self.dir)
            base.mkdir(parents=True, exist_ok=True)
            versions = [1] + [int(f.name[1:]) for f in base.iterdir() if re.fullmatch(r"v[0-9]{1,8}", f.name)]
            # A project copied without all previous outputs still owns their
            # version numbers. Skip those entries before starting the render.
            index = regular(parent.project, parent.project/".timeaigc/project.json")
            if index.is_file():
                previews = read(index).get("previews", [])
                require(isinstance(previews, (list, dict)), "预演版本登记格式不正确")
                records = [*previews.keys(), *previews.values()] if isinstance(previews, dict) else previews
                prefix = base.relative_to(parent.project).as_posix()+"/"
                pattern = re.compile(re.escape(prefix)+r"v([0-9]{1,8})/", re.IGNORECASE)
                for entry in records:
                    path = entry.get("manifest") if isinstance(entry, dict) else entry
                    if isinstance(path, str) and (match := pattern.match(path.replace("\\", "/"))):
                        versions.append(int(match[1]))
            n = max(versions)+1
            require(n<100000000, "可用版本号已用完，请另建片段")
            folder = regular(base, base/f"v{n:03d}")
            folder.mkdir()
            atomic(folder/"preview.json", spec)
            data = dict(schema="timeaigc-director/v1", state="rendering", version=n, parent=parent.version,
                        series=self.key, backend=parent.backend, clip=parent.ident, created=now(),
                        base=self.first.root.relative_to(parent.project).as_posix(),
                        changed=sorted(map(int, edits["shots"])), edits=edits, source=parent.digest,
                        spec_sha256=sha(folder/"preview.json"))
            atomic(folder/"director.json", data)
            return folder, data

    def commit(self, parent, folder, data, rev):
        take = Take(folder/"take", data["version"], parent.version, data["changed"], data["created"])
        require(take.digest == data["spec_sha256"], "新版本输入与已保存的参数不一致")
        take.compare(parent)
        with self.guard:
            atomic(folder/"director.json", {**data, "state":"ready", "completed":now()})
            self.takes[take.version] = take
            # Only clear the exact submitted revision. Never discard a concurrent edit or a pending note.
            pending = {"shots": {}, "notes": data["edits"]["notes"]}
            if pending["notes"]:
                self.save(take, 0, pending)
            current = self.draft(parent)
            if current["rev"] == rev and current["edits"] == data["edits"]:
                self.save(parent, rev, pending)
        return take
