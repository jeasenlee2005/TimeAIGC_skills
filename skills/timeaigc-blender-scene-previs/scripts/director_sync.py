"""Compare camera and annotation changes against the values that the editor actually saw."""
from __future__ import annotations

import copy
import hashlib
import json
import re
import secrets

from director_model import atomic, now, read, regular, require


def normalized(edits):
    """Give pre-ID notes stable identities in every open editor, without rewriting on read."""
    if all(n.get("id") for n in edits["notes"]):
        return edits
    edits = copy.deepcopy(edits)
    seen = {n.get("id") for n in edits["notes"]}
    for i, note in enumerate(edits["notes"]):
        if "id" not in note:
            seed = json.dumps([i, note], sort_keys=True).encode()
            while True:
                ident = hashlib.sha256(seed).hexdigest()[:24]
                if ident not in seen:
                    break
                seed += b"."
            seen.add(ident)
            note["id"] = ident
    return edits


def current(series, take):
    data = series.draft(take)
    require("edits" in data, "另一窗口已修改草稿，无法核对镜头")
    return {**data, "edits": normalized(data["edits"])}


def indexed(edits):
    return {"shots": dict(edits["shots"]), "notes": {n["id"]: n for n in edits["notes"]}}


def delta(base, revised):
    a, b = indexed(base), indexed(revised)
    return {kind: {key: [a[kind].get(key), b[kind].get(key)] for key in a[kind] | b[kind]
                   if a[kind].get(key) != b[kind].get(key)} for kind in a}


def validated(take, diff):
    """Null is a deletion. Check both sides, including key identities and cut boundaries."""
    require(type(diff) is dict and set(diff) == {"shots", "notes"}, "需要逐镜与逐条批注的改动")
    pairs = {"shots": {}, "notes": {}}
    for kind, changes in diff.items():
        require(type(changes) is dict and len(changes) <= (600 if kind == "notes" else len(take.shots)),
                "镜头或批注改动过多")
        for key, pair in changes.items():
            require(type(pair) is list and len(pair) == 2 and pair != [None, None], "改动须包含修改前后的值")
            clean = []
            for value in pair:
                if value is not None:
                    if kind == "shots":
                        value = take.clean_edits({"shots": {key: value}, "notes": []})["shots"].get(key)
                    else:
                        take.clean_edits({"shots": {}, "notes": [value]})
                        require(value.get("id") == key, "批注标识不一致")
                clean.append(value)
            if clean[0] != clean[1]:
                pairs[kind][key] = clean
    return pairs


def shot_of(kind, key, pair):
    return int(key) if kind == "shots" else (pair[1] or pair[0])["shot"]


def apply(take, head, changes):
    target = indexed(head)
    for kind, rows in changes.items():
        for key, (_, after) in rows.items():
            if after is None:
                target[kind].pop(key, None)
            else:
                target[kind][key] = after
    return take.clean_edits({"shots": target["shots"], "notes": list(target["notes"].values())})


def partition(head, changes, linked=False):
    """An Agent's shot and its result labels must be accepted or deferred together."""
    live = indexed(head)
    units = {}
    for kind, rows in changes.items():
        for key, pair in rows.items():
            shot = shot_of(kind, key, pair)
            group = shot if linked else (kind, key)
            units.setdefault(group, {"shots": {}, "notes": {}})[kind][key] = pair
    safe, issues = {"shots": {}, "notes": {}}, []
    for unit in units.values():
        if any(live[kind].get(key) not in pair for kind, rows in unit.items() for key, pair in rows.items()):
            issues.append(unit)
        else:
            for kind in unit:
                safe[kind].update(unit[kind])
    return safe, issues


def stamp(series, take, *, change=False):
    with series.guard:
        if not hasattr(series, "_draft_stamps"):
            series._draft_stamps = {}
        if change or take.version not in series._draft_stamps:
            series._draft_stamps[take.version] = secrets.token_hex(8)
        return series._draft_stamps[take.version]


def location(series, take):
    return regular(take.project, series.dir / "草稿分歧" / f"v{take.version:03d}")


def record_path(series, take, ident, done=False):
    require(type(ident) is str and re.fullmatch("[a-f0-9]{24}", ident), "选项标识无效")
    return regular(take.project, location(series, take) / ("已处理" if done else "待选择") / (ident+".json"))


def pending(series, take):
    base = regular(take.project, location(series, take) / "待选择")
    result = []
    for file in sorted(base.glob("*.json")):
        data = read(record_path(series, take, file.stem))
        require(data["series"] == series.key and data["source"] == take.digest and data["version"] == take.version
                and data["id"] == file.stem and data["origin"] in ("手动", "Agent"), "分歧记录来源不匹配")
        data["changes"] = validated(take, data["changes"])
        result.append(data)
    return sorted(result, key=lambda row: row["created"])


def remember(series, take, rev, head, changes, origin):
    from director_trial import digest
    ident = digest([series.key, take.digest, take.version, rev, changes, origin])[:24]
    file = record_path(series, take, ident)
    if not file.exists() and not record_path(series, take, ident, True).exists():
        ref = indexed(head["edits"])
        saved = {k: {i: ref[k].get(i) for i in changes[k]} for k in changes}
        atomic(file, dict(id=ident, series=series.key, version=take.version, source=take.digest,
                          created=now(), origin=origin, rev=rev, head=head["rev"], changes=changes, saved=saved))
        stamp(series, take, change=True)
    return ident


def merge(series, take, rev, changes, *, origin="手动", linked=False):
    with series.guard:
        latest = current(series, take)
        require(type(rev) is int and 0 <= rev <= latest["rev"], "草稿版本无效，请核对来源")
        proposal = validated(take, changes)
        safe, issues = partition(latest["edits"], proposal, linked)
        revised = apply(take, latest["edits"], safe)
        ids = [remember(series, take, rev, latest, item, origin) for item in issues]
        saved = series.save(take, latest["rev"], revised) if revised != latest["edits"] else latest
        return saved, ids, safe


def resolve(series, take, rev, ident, use):
    with series.guard:
        latest = current(series, take)
        require(type(rev) is int and latest["rev"] == rev, "草稿又有变化，请核对两个方案后再选")
        require(use in ("saved", "incoming"), "请明确选用哪一份")
        path = record_path(series, take, ident)
        data = next((item for item in pending(series, take) if item["id"] == ident), None)
        require(data, "已在其他页面处理，请查看最新草稿")
        changes = data["changes"]
        before = indexed(latest["edits"])
        chosen = apply(take, latest["edits"], changes) if use == "incoming" else latest["edits"]
        old = {k: {i: before[k].get(i) for i in changes[k]} for k in changes}
        # Preserve both versions before changing any camera or retiring the pending record.
        done = record_path(series, take, ident, True)
        atomic(done, {**data, "previous": old, "choice": use, "resolved": now(), "resolvedFrom": rev})
        if chosen != latest["edits"]:
            series.save(take, rev, chosen)
        path.unlink()
        stamp(series, take, change=True)


def state(series, take, since=None):
    from director_trial import current_trial
    with series.guard:
        token = stamp(series, take)
        if since == token:
            return dict(stamp=token)
        draft = current(series, take)
        return dict(stamp=token, draft=draft, conflicts=pending(series, take),
                    trial=current_trial(series, take, draft["edits"]))


def submit(series, take, request, action):
    with series.guard:
        rev = request["rev"]
        if action == "resolve":
            resolve(series, take, rev, request["id"], request["use"])
            return state(series, take)
        if action == "shot":
            index = request["shot"]
            require(type(index) is int and 0 <= index < len(take.shots)
                    and request["shotId"] == take.shots[index]["id"], "目标镜号与原分镜不一致")
            changes = {"shots": {str(index): [request["before"], request["control"]]}, "notes": {}}
        else:
            changes = request["changes"]
        saved, conflicts, _ = merge(series, take, rev, changes, origin="Agent" if action == "shot" else "手动")
        return {**state(series, take), "deferred": conflicts, "rev": saved["rev"]}
