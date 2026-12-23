"""Validate identities, sampling and frame receipts before packaging or reusing a v2.3 render."""
from pathlib import Path
import hashlib
import json
import math


def sha(p):
    with Path(p).open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def read(p):
    return json.loads(Path(p).read_text(encoding="utf-8-sig"))


def write(p, obj):
    Path(p).write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")


def check(ok, why):
    if not ok:
        raise ValueError("Previs v2.3: " + why)


def check_track(track, spec):
    check(track["schema"]=="timeaigc-camera-track/1","unknown motion profile")
    for key in ("width","height","fps"):
        check(track[key]==spec[key] and type(track[key]) is int and track[key]>0, key+" mismatch")
    check(not (track["width"]%2 or track["height"]%2),"even output dimensions required")
    ids = [a["id"] for a in spec["actors"]]
    check(track["actor_ids"]==ids and len(set(ids))==len(ids),"actor order or IDs differ")
    rows=track["frames"]
    check(len(rows)==spec["frame_count"]>0, "frame count mismatch")
    expected = [s["id"] for s in spec["shots"] for _ in range(s["start_frame"],s["end_frame"])]
    check([r["shot"] for r in rows]==expected,"shot boundaries differ")
    for i,r in enumerate(rows):
        check(r["frame"]==i and len(r["actors"])==len(ids), "missing pose at frame "+str(i))
        check(0<r["near"]<r["far"]<math.inf and 0<r["focal_px"]<math.inf, "invalid projection")
        for m in [r["camera"],*r["actors"]]:
            check(len(m)==12 and all(math.isfinite(x) for x in m), "bad transform")
        a,b,c=[r["camera"][k:k+3] for k in (0,4,8)]
        cross=[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]]
        check(max(abs(math.hypot(*v)-1) for v in (a,b,c))<1e-4 and math.dist(cross,c)<1e-4,
              "invalid camera basis")


def verify_bundle(root,spec,backend):
    marker=spec["render_input"]
    check(marker["backend"]==backend and backend in ("three","cpp","blender"), "wrong backend")
    info=read(root/"bundle.json")
    check(info["schema"]=="timeaigc-render-bundle/1" and info["backend"]==backend, "bad bundle")
    check(sha(root/"bundle.json")==marker["bundle_sha256"], "bundle modified")
    check(sha(root/"motion.json")==info["motion_sha256"]==marker["motion_sha256"],"motion modified")
    track=read(root/"motion.json")
    check_track(track,spec)
    names=[] if backend=="blender" else [(None,"scene.glb")]+[(k,f"actor-{i:03d}.glb") for i,k in enumerate(track["actor_ids"])]
    check([(m["actor"],m["file"]) for m in info["meshes"]]==names, "unexpected mesh or actor")
    for m in info["meshes"]:
        check(m["triangles"]>0 and sha(root/m["file"])==m["sha256"],"mesh changed: "+m["file"])
    evidence=read(root/"render-evidence.json")
    check(evidence["bundle_sha256"]==marker["bundle_sha256"] and evidence["backend"]==backend,
          "build evidence mismatch")
    check(evidence["timeline_sha256"]==sha(root/"timeline-v2.json"),"render timeline changed")
    check(evidence["actors"]==read(root/"actor-geometry.json"), "build actor geometry changed")
    check(evidence["spec_sha256"]==sha(root/"input-spec.json"), "original scene specification changed")
    return info,track


def frame_digest(root,spec,inspect=False):
    frames=root/"frames"
    n=spec["frame_count"]
    paths=sorted(frames.glob("*.png"))
    check([p.name for p in paths]==[f"{i+1:05d}.png" for i in range(n)],"missing, extra or misnumbered PNG")
    h=hashlib.sha256()
    for p in paths:
        if inspect:
            from PIL import Image
            with Image.open(p) as im:
                check(im.format=="PNG" and im.size==(spec["width"],spec["height"]), "invalid frame "+p.name)
                im.load()
        h.update(bytes.fromhex(sha(p)))
    return h.hexdigest()


def finish_render(root,backend,report):
    spec=read(root/"timeline-v2.json")
    info,track=verify_bundle(root,spec,backend)
    check(report["rendered"]==spec["frame_count"],"wrong number of rendered frames")
    if info["meshes"]:
        check(report["counts"]==[m["triangles"] for m in info["meshes"]],"runtime geometry mismatch")
    checksum=frame_digest(root,spec,inspect=True)
    evidence=read(root/"render-evidence.json")
    evidence.update(rendered_frame_count=report["rendered"],runtime=report,frames_sha256=checksum,
                    motion_sha256=info["motion_sha256"],engineering_file_sha256=sha(root/"previs.blend"))
    write(root/"render-evidence.json",evidence)


def check_saved_audit(root,spec):
    audit=read(root/"blend-validation.json")
    check(audit.get("passed") is True and audit.get("all_saved_root_and_camera_states_match_render") is True
          and audit.get("saved_camera_samples_checked")==audit.get("saved_blend_frames_checked")==spec["frame_count"],
          "run the saved project audit before packaging")


def check_packaging(root,spec):
    marker=spec.get("render_input")
    if marker is None:
        return
    verify_bundle(root,spec,marker["backend"])
    check(read(root/"timeline-v2.json")==spec, "packaging needs the original timeline")
    check_saved_audit(root,spec)
    evidence=read(root/"render-evidence.json")
    check(evidence["rendered_frame_count"]==spec["frame_count"],"unrendered track")
    check(evidence["frames_sha256"]==frame_digest(root,spec),"frame files differ from renderer output")
    check(evidence["engineering_file_sha256"]==sha(root/"previs.blend"),"Blender project changed")


def bind_receipt(root,source,spec,manifest):
    if "render_input" not in spec:
        return
    import shutil
    if source!=root:
        for name in ("render-evidence.json","motion.json","bundle.json","input-spec.json","previs.blend","timeline-v2.json","blend-validation.json",
                     *(m["file"] for m in read(source/"bundle.json")["meshes"])):
            if (root/name).exists():
                check(sha(source/name)==sha(root/name),"reuse file conflict: "+name)
            else:
                shutil.copyfile(source/name,root/name)
    manifest["render_receipt"]={"backend":spec["render_input"]["backend"],
        "audit_sha256":sha(root/"blend-validation.json"),
        "evidence_sha256":sha(root/"render-evidence.json"),"clean_sha256":manifest["files"]["clean_video"]["sha256"]}


def check_receipt(root,spec,manifest):
    if "render_input" not in spec and "render_receipt" not in manifest:
        return
    receipt=manifest["render_receipt"]
    check_saved_audit(root,spec)
    if "audit_sha256" in receipt:
        check(receipt["audit_sha256"]==sha(root/"blend-validation.json"), "saved-project audit changed")
    evidence=read(root/"render-evidence.json")
    check(receipt["evidence_sha256"]==sha(root/"render-evidence.json") and
          receipt["clean_sha256"]==manifest["files"]["clean_video"]["sha256"],"unbound render receipt")
    check(sha(root/"timeline-v2.json")==manifest["source_timeline_sha256"]==sha(root/"source-spec.json"),
          "source timeline mismatch")
    verify_bundle(root,spec,receipt["backend"])
    check(evidence["rendered_frame_count"]==evidence["runtime"]["rendered"]==spec["frame_count"] and
          evidence["engineering_file_sha256"]==sha(root/"previs.blend"), "incomplete render or changed engineering file")
