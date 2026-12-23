"""Deterministic local retrieval with explicit ambiguity, title and shot evidence."""
from __future__ import annotations
from collections import Counter
import math
import re
import unicodedata

from clip_index import default_take, norm, number, text

NUM = r"[0-9零〇一二两三四五六七八九十百]{1,7}"
ORDINAL = re.compile(r"(?:第("+NUM+r")个?(?:片段|段)|(?:片段|segment|seg|clip)("+NUM+r")号?|("+NUM+r")号?片段)", re.I)
GENERIC = r"帮我|请你|请|给我|我想|我记得|打开|调出|查找|找到|找一下|看一下|看看|回到|修改|调整|预演|导演台|那一段|那个片段|这一段|的片段|那段|这段|那一镜|那一幕|的镜头|的剧情|的部分|有关"


def chinese_number(value):
    if value.isdecimal():
        return int(value) if len(value) <= 7 else None
    if not re.fullmatch(NUM, value):
        return None
    raw = value.translate(str.maketrans("零〇一二两三四五六七八九", "001223456789"))
    if not re.fullmatch(r"(?:\d?百)?(?:\d?十)?\d{0,3}", raw):
        return None
    total = 0
    for unit, scale in (("百", 100), ("十", 10)):
        if unit in raw:
            left, raw = raw.split(unit, 1)
            total += int(left or "1") * scale
    return total + int(raw or "0")


def query_parts(query, name):
    q = unicodedata.normalize("NFKC", text(query, 600)).casefold()
    q = q.replace("《"+name.casefold()+"》", "")
    q = re.sub(GENERIC, "", q).strip()
    simple = re.sub(r"[\s#号·_-]", "", q)
    if number(simple) is not None:
        return [number(simple)], ""
    ordinal = [chinese_number(next(x for x in m.groups() if x)) for m in ORDINAL.finditer(simple)]
    return ordinal, norm(ORDINAL.sub("", simple)).strip("的")


def row_detail(row):
    take = default_take(row)
    item = {k:row[k] for k in ("clip", "no", "title", "summary", "duration", "status", "partial")}
    if take:
        item.update(backend=take["backend"], shots=len(take["shots"]), key=take["key"],
                    version=take["versions"][-1]["version"] if take["versions"] else None,
                    source_version=take["source_version"])
        if take["versions"]:
            v = take["versions"][-1]
            item.update(changed=v["changed"], notes=v["notes"], rev=v["rev"])
    if len(row["takes"]) > 1 or row["status"] == "choose":
        item["options"] = [dict(key=t["key"], backend=t["backend"], source_version=t["source_version"],
                                active=t["active"], base=t["base"]) for t in row["takes"]]
    return item


def tokens(q):
    return {q[i:i+n] for n in (2, 3) for i in range(len(q)-n+1)} or {q}


def fields(row):
    # Keep descriptions separate: no false matches across cut boundaries.
    items = [(norm(row["title"]), 1.7, None), (norm(row["summary"]), 1.28, None)]
    selected = default_take(row)
    for take in ([selected] if selected else [t for t in row["takes"] if t["active"]]):
        for actor in take["actors"]:
            items.append((norm(actor), .72, None))
        for shot in take["shots"]:
            for k, weight in (("summary", 1.45), ("dialogue", 1.6), ("source", .95)):
                if shot.get(k):
                    items.append((norm(shot[k]), weight, (take, shot)))
    return items


def evidence(take, shot):
    return dict(shot=shot["id"], frame=shot["start"], seconds=round(shot["start"]/take["fps"], 3),
                summary=shot["summary"], dialogue=shot["dialogue"][:120])


def ranked(rows, q):
    grams = tokens(q)
    documents = [(row, fields(row)) for row in rows]
    counts = Counter(g for _, parts in documents for g in grams if any(g in val for val, _, _ in parts))
    weights = {g: (len(g)-.6)*(1+math.log((len(rows)+1)/(counts[g]+1))) for g in grams}
    total = sum(weights.values())
    scored = []
    for row, parts in documents:
        union, best, best_shot, hint, exact, exact_title = set(), 0, 0, None, False, False
        actors = {norm(a) for t in row["takes"] for a in t["actors"]}
        names = {g for person in actors for g in tokens(person)}
        for val, weight, pair in parts:
            if not val:
                continue
            common = {g for g in grams if g in val}
            if not common:
                continue
            union.update(common)
            direct = q in val
            score = sum(weights[g] for g in common)/total*weight + (.8 if direct else 0)
            if q == val and weight == 1.7:
                score += 3
                exact_title = True
            exact |= direct
            best = max(best, score)
            if pair and common - names and score > best_shot:
                best_shot, hint = score, evidence(*pair)
        if union:
            coverage = sum(weights[g] for g in union)/total
            # A character's name alone is not a reliable shot locator.
            if q in actors or best_shot < .18 or exact_title:
                hint = None
            hits = sum(1 for g in union if len(g)==2)
            pairs = {g for g in union if len(g)==2}
            # Independent clues count even when the verbs between them are paraphrased.
            parts = len(re.findall("|".join(sorted(pairs)), q)) if pairs else 0
            valid = len(q)>1 and (exact or bool(union - names) and (
                (coverage>=.22 and hits>=2) or hits>=4 or (parts>=3 and len(q)<=parts*5)))
            scored.append((best + coverage*.5 + .085*parts, exact_title, valid, hint, row))
    return sorted(scored, key=lambda r: -r[0])


def find(data, query="", clip=None, include_partial=False, all_matches=False):
    all_rows = data["clips"]
    # Exact literal IDs take precedence, including registered excerpts.
    literal = str(clip or query).strip().casefold()
    exact = [r for r in all_rows if r["clip"].casefold() == literal]
    names = [r for r in all_rows if norm(r["title"]) == norm(literal) and norm(literal)]
    rows = [r for r in all_rows if include_partial or not r["partial"]]
    if exact or names:
        rows = exact or names
        q = norm(query) if clip else ""
        numbered = True
    else:
        nums, q = query_parts(clip or query, data["name"])
        numbered = bool(nums)
        if clip and not numbered:
            return "not_found", []
        if numbered:
            rows = [r for r in rows if r["no"] is not None and r["no"] in nums]
            if clip:
                q = norm(query)
    if not numbered and re.fullmatch(r"(?:v|s|镜头|版本)\d+", q):
        return "not_found", []
    if not q:
        matches = [row_detail(r) for r in rows]
        if not numbered and not all_matches:
            return "need_query", []
        return ("found" if len(matches)==1 else "ambiguous" if matches else "not_found"), matches
    scores = ranked(rows, q)
    if not scores:
        return "not_found", []
    first = scores[0]
    confident = first[2] and (len(scores)==1 or first[0] >= scores[1][0]*1.34)
    if len(q) <= 2 and len(scores)>1 and not first[1]:
        confident = False
    if numbered and len(rows)>1 and not include_partial:
        confident = False
    if not all_matches:
        scores = scores[:1] if confident else scores[:5]
    result = []
    for score, _, _, hint, row in scores:
        item = row_detail(row)
        if hint:
            item["hit"] = hint
        result.append(item)
    return ("found" if confident else "ambiguous" if len(result)>1 else "uncertain"), result
