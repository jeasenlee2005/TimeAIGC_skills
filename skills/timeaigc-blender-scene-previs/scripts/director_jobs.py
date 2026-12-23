"""Run the original v2.3 pipeline, or export an exact frame range for local review."""
from __future__ import annotations
import copy
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

from director_model import atomic, now, regular, require
from render_audit import sha, read
from runtime_tools import resolve

HERE = Path(__file__).resolve().parent
HIDE = getattr(subprocess, "CREATE_NO_WINDOW", 0)
ENGINE = {"blender":"Blender", "three":"Three.js", "cpp":"C++"}


def blender(cache):
    return resolve("blender", os.getenv("TIMEAIGC_BLENDER"), cache, False, [])


def run(args, timeout=240):
    p = subprocess.run([str(x) for x in args], capture_output=True, creationflags=HIDE, timeout=timeout)
    if p.returncode:
        message = (p.stdout + p.stderr).decode("utf8", "replace")[-900:]
        raise RuntimeError(message.strip() or "本地工具运行失败")
    return p.stdout.decode("utf8", "replace")


def meshes(take, cache):
    root = take.root
    if take.bundle["meshes"]:
        return [regular(root, root/m["file"]) for m in take.bundle["meshes"]]
    # The native renderer deliberately has no GLB requirement. Export only for interactive editing.
    evidence = read(root/"render-evidence.json")
    key = evidence["engineering_file_sha256"]
    require(key == sha(regular(root, root/"previs.blend")), "预演工程已变化，使用简模取景")
    key = key[:28]+"-"+sha(HERE/"director_blend.py")[:8]+"-"+sha(HERE/"render_bundle.py")[:8]
    base = regular(cache, cache/"director-geometry"/key)
    names = ["scene.glb"] + [f"actor-{i:03d}.glb" for i in range(len(take.track["actor_ids"]))]
    files = [regular(base, base/n) for n in names]
    if (base/"files.json").is_file() and all(p.is_file() for p in files):
        if read(base/"files.json") == [sha(p) for p in files]:
            return files
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        run([blender(cache), "--background", "--factory-startup", "--disable-autoexec",
             "--python-exit-code", "1", "--python", HERE/"director_blend.py", "--", root, tmp])
        for dst in files:
            (Path(tmp)/dst.name).replace(dst)
        atomic(base/"files.json", [sha(p) for p in files])
    return files


def encode_range(take, shot, target, tmp, cache):
    start, end, fps = shot["start"], shot["end"], take.timeline["fps"]
    count = end-start
    movie = regular(take.root, take.root/"clean.mp4")
    require(sha(movie) == take.manifest["files"]["clean_video"]["sha256"], "原视频发生变化")
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg:
        try:
            run([ffmpeg, "-nostdin", "-v", "error", "-xerror", "-i", movie,
                 "-vf", f"trim=start_frame={start}:end_frame={end},setpts=PTS-STARTPTS",
                 "-an", "-r", fps, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "14",
                 "-movflags", "+faststart", target])
            report = run([ffmpeg, "-nostdin", "-v", "error", "-xerror", "-i", target,
                          "-map", "0:v:0", "-f", "framemd5", "-"])
            decoded = sum(1 for r in report.splitlines() if r and not r.startswith("#"))
            require(decoded == count, "单镜导出的解码帧数不一致")
            return "ffmpeg"
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
            target.unlink(missing_ok=True)
    # macOS / Windows without standalone ffmpeg. Work only with copies in a temporary directory.
    src = tmp/"png"
    src.mkdir()
    for frame in range(start, end):
        old = regular(take.root, take.root/"frames"/f"{frame+1:05d}.png")
        require(old.is_file(), "请恢复原始 PNG 帧序列或安装可用的 FFmpeg")
        shutil.copyfile(old, src/f"{frame-start+1:05d}.png")
    pre = [blender(cache), "--background", "--factory-startup", "--disable-autoexec",
           "--python-exit-code", "1", "--python", HERE/"blender_video.py", "--"]
    args = ["--frames", count, "--fps", fps, "--width", take.timeline["width"], "--height", take.timeline["height"]]
    run(pre+["encode", "--input", src, "--output", target]+args, 900)
    run(pre+["decode", "--input", target, "--output", tmp/"check"]+args, 900)
    require(len(list((tmp/"check").glob("*.png"))) == count, "单镜解码不完整")
    return "blender"


def split_path(series, take, index):
    require(type(index) is int and 0 <= index < len(take.shots), "无效的镜头编号")
    return regular(take.project, series.dir/"单镜"/f"v{take.version:03d}"/f"shot-{index+1:03d}.mp4")


def export_shot(series, take, index, cache):
    dst = split_path(series, take, index)
    record = dst.with_suffix(".json")
    shot = take.shots[index]
    if dst.is_file() and record.is_file():
        require(read(record)["sha256"] == sha(dst), "已导出的单镜被修改，请先移走旧文件")
        return dst
    require(not dst.exists(), "同名文件已存在，请先移走旧文件")
    dst.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dst.parent) as tmp:
        target = Path(tmp)/dst.name
        engine = encode_range(take, shot, target, Path(tmp), cache)
        target.replace(dst)
    atomic(record, dict(shot=shot["id"], start=shot["start"], end_exclusive=shot["end"],
                        fps=take.timeline["fps"], sha256=sha(dst), source=take.manifest["files"]["clean_video"]["sha256"],
                        codec_tool=engine, use="review-only"))
    return dst


def clips_path(series, take):
    return regular(take.project, series.dir/"单镜"/f"v{take.version:03d}"/"all-shots.zip")


def export_all(series, take, cache, progress):
    """Package independently decoded, frame-accurate shots for review, retaining the source time ranges."""
    output = clips_path(series, take)
    if output.exists():
        with zipfile.ZipFile(output) as check:
            require(check.testzip() is None and len(check.namelist()) == 1+len(take.shots), "单镜归档不完整")
        return output
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        tmp = Path(temp)/"all-shots.zip"
        cuts = []
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED) as z:
            for i in range(len(take.shots)):
                progress(i+1)
                video = export_shot(series, take, i, cache)
                cuts.append({**read(video.with_suffix(".json")), "file":video.name})
                z.write(video, video.name)
            z.writestr("cuts.json", json.dumps(dict(clip=take.ident, version=take.version, shots=cuts),
                                               ensure_ascii=False, indent=2).encode("utf8"))
        with zipfile.ZipFile(tmp) as check:
            require(check.testzip() is None, "导出归档校验失败")
        tmp.replace(output)
    return output


class Jobs:
    """Serialize writes to the project registry. Public requests never supply command lines."""
    def __init__(self, options):
        self.options = options
        self.lock = threading.RLock()
        self.current = None
        self.history = {}

    def status(self, job_id=None):
        with self.lock:
            job = self.history.get(job_id) if job_id else self.current
            if not job:
                return None
            data = {k: v for k, v in job.items() if k not in ("clock", "work")}
            if job["state"] == "busy":
                data["seconds"] = int(time.monotonic()-job["clock"])
                if "work" in job:
                    out = job["work"]/"take"
                    frames = out/"build"/job["clip"]/"frames"
                    total = len(list(frames.glob("*.png"))) if frames.is_dir() else 0
                    if (out/"logs/package.log").is_file():
                        data["stage"] = "合成双版视频并逐帧解码"
                    elif (out/"logs/saved-project.log").is_file():
                        data["stage"] = "复核保存的工程"
                    elif total:
                        data["stage"] = f"{ENGINE[job['backend']]} 渲染 · {total} / {job['count']} 帧"
                    elif (out/"logs/build.log").is_file():
                        data["stage"] = "构建场景与机位"
            return data

    def submit(self, action, series, take, rev=None, shot=None, processor=None, *, failed=None):
        with self.lock:
            require(not self.current, "已有任务运行中，请稍后再试")
            from director_sync import current, pending
            draft = current(series, take)
            repair = action == "setup"
            if repair:
                # Only resume a failed manual preview. Never repeat a GPT call or a formal render.
                prior = self.history.get(failed)
                require(prior and prior["state"]=="failed" and prior.get("setupRequired")
                        and prior["series"]==series.key and prior["version"]==take.version
                        and prior["backend"]==take.backend, "这次配置请求已失效，请重新操作")
                require(type(rev) is int and prior["rev"]==rev==draft["rev"], "草稿已变化，请确认最新修改后重试")
                action = "trial" if prior["action"]=="trial" else "setup"
            if action in ("render","agent"):
                require(not pending(series, take), "先点顶部「待选择」核对同镜修改")
            if action in ("render","trial","agent"):
                require(type(rev) is int and draft["rev"] == rev, "草稿已更新，请刷新后核对")
                if action == "agent":
                    require(any(n.get("status","pending")=="pending" for n in draft["edits"]["notes"]),
                            "没有待处理的批注")
                else:
                    require(draft["edits"]["shots"], "请先调机或执行批注")
            elif action == "split":
                split_path(series, take, shot)
            else:
                require(action in ("all","setup"), "不支持的操作")
            key = secrets.token_hex(8)
            job = dict(id=key, action=action, series=series.key, version=take.version, backend=take.backend,
                       count=take.timeline["frame_count"], clip=take.ident, shot=shot,
                       stage={"agent":"整理待处理批注","trial":"检查试拍机位","render":"检查场景与路径"}.get(
                           action,"导出单镜并检查帧数"),
                       state="busy", clock=time.monotonic(), started=now())
            job["rev"] = draft["rev"]
            if repair:
                prior["setupRequired"] = False
                job.update(setupOnce=True, stage="准备本机渲染环境")
            if action=="agent":job["processor"]=processor or "rules"
            if len(self.history) >= 30:
                self.history.pop(next(iter(self.history)))
            self.history[key] = self.current = job
            threading.Thread(target=self.execute, args=(job, series, take, draft), daemon=False).start()
            return self.status(key)

    def preview(self, job, series, take, draft):
        from director_trial import trial, public, activate
        def progress(message):
            with self.lock:
                job.update(stage=message)
        render_options = self.options
        if job.get("setupOnce"):
            render_options = copy.copy(self.options)
            render_options.setup = True
        edits=draft["edits"]
        spec=batch=info=None
        if job["action"]=="agent":
            from director_agent import plan_batch
            options=copy.copy(self.options)
            options.agent=job.get("processor","rules")
            edits,spec,batch=plan_batch(take,draft,options,progress)
        if not batch or batch["applied"]:
            info=trial(series,take,edits,render_options,progress,spec=spec)
        from director_sync import current, delta, merge, stamp
        # Acknowledge an Agent change only after its own trial passed. Treat its
        # camera and completion labels as one proposal, independent of other cuts.
        with series.guard:
            head = current(series, take)
            saved, deferred, applied = head, [], None
            if batch:
                saved, deferred, _ = merge(series, take, draft["rev"], delta(draft["edits"], edits),
                                           origin="Agent", linked=True)
                applied = delta(head["edits"], saved["edits"])
                if deferred:
                    done = [p[1] for p in applied["notes"].values() if p[1] and p[1].get("status") == "applied"]
                    batch.update(applied=len(done), merged=0,
                                 pending=sum(n.get("status","pending") == "pending" for n in saved["edits"]["notes"]),
                                 focus=done[0]["frame"] if done else batch["focus"], subject=-1)
        warning = ""
        rendered = edits["shots"]
        passes = 0
        # Never present an old movie as the new draft. Reuse matching frames
        # privately while catching up. Keep editing responsive during rendering.
        while info:
            with series.guard:
                saved = current(series, take)
                if saved["edits"]["shots"] == rendered:
                    activate(series, take, info)
                    stamp(series, take, change=True)
                    break
            if not saved["edits"]["shots"] or deferred or passes >= 2:
                warning = "两份调整已保留，请先选择同镜方案" if deferred else "机位又有变化，已保留最新草稿，请再点「应用修改」"
                info = None
                break
            progress("合并其他镜头，补拍不同的画面")
            passes += 1
            rendered = saved["edits"]["shots"]
            try:
                info = trial(series, take, saved["edits"], render_options, progress, reuse=info)
            except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
                warning = "草稿已合并。更新试拍前请复核。" + str(exc)[:320]
                info = None
        return dict(trial=public(info) if info else None, batch=batch, rev=saved["rev"], deferred=deferred,
                    applied=applied, passes=passes, warning=warning,
                    stage=warning or ("试拍就绪" if info else "请查看待处理原因"))

    def execute(self, job, series, take, draft):
        folder = record = None
        try:
            if job["action"] in ("trial","agent"):
                result=self.preview(job,series,take,draft)
            elif job["action"] == "setup":
                from director_trial import environment
                options = copy.copy(self.options)
                options.setup = True
                environment(take, options)
                result = dict(stage="本机渲染环境已就绪")
            elif job["action"] == "all":
                def progress(n):
                    with self.lock:
                        job.update(stage=f"导出并解码 · {n} / {len(take.shots)} 镜")
                path = export_all(series, take, self.options.cache_dir, progress)
                result = dict(path=str(path), stage="全部单镜已导出")
            elif job["action"] == "split":
                path = export_shot(series, take, job["shot"], self.options.cache_dir)
                result = dict(path=str(path), stage="单镜已导出")
            else:
                spec = take.revised(draft["edits"])
                folder, record = series.reserve(take, draft["edits"], spec)
                with self.lock:
                    job.update(work=folder, stage="检查本机环境")
                cmd = [sys.executable, "-B", "-X", "utf8", HERE/"previs.py", "render",
                       "--backend", take.backend, "--project-root", take.project, "--out", folder/"take",
                       "--clip", take.ident, "--spec", folder/"preview.json", "--cache-dir", self.options.cache_dir,
                       "--mode", take.manifest["review_layout"]["mode"],
                       "--panel-height", str(take.manifest["review_layout"]["panel_height"])]
                cmd += ["--director-delivery"] + engine_options(self.options, take.backend)
                log = folder/"render.log"
                with log.open("xb") as f:
                    code = subprocess.run([str(v) for v in cmd], stdout=f, stderr=subprocess.STDOUT,
                                          creationflags=HIDE).returncode
                if code:
                    error = log.read_bytes().decode("utf8", "replace").strip()[-1900:]
                    try:
                        error = json.loads(error.splitlines()[-1]).get("reason", error)
                    except (ValueError, IndexError, AttributeError):
                        pass
                    raise ValueError("本地渲染失败。"+error[-1150:]+"\n日志 "+str(log))
                new = series.commit(take, folder, record, draft["rev"])
                from clip_index import after_render
                result = dict(output=new.version, path=str(new.root), stage="已生成，待画面复核",
                              clip_index=after_render(take.project, self.options.cache_dir))
            finish = dict(state="ready", **result)
        except Exception as exc:
            error = str(exc) or type(exc).__name__
            finish = dict(state="failed", stage="原片和草稿已保留", error=error[:1700])
            if (job["action"] in ("trial","render","agent") and not job.get("setupOnce")
                    and not getattr(self.options,"setup",False)
                    and ("--setup" in error or "MODULE_NOT_FOUND" in error)):
                finish["setupRequired"] = True
            if folder and record:
                try:
                    atomic(folder/"director.json", {**record, **finish, "completed":now()})
                except OSError:
                    pass
        with self.lock:
            job.update(seconds=round(time.monotonic()-job["clock"], 2), **finish)
            self.current = None


def demo_takes(args):
    """Build the bundled original example with the user's Blender. Never adopt a real project."""
    from director_model import find_folder
    template = HERE.parent/"assets/director-demo.json"
    data = read(template)
    work = args.demo_dir.expanduser().resolve()
    require(not work.is_relative_to(HERE.parent) and not args.cache_dir.is_relative_to(work),
            "请在 Skill 和运行缓存之外给试用工程指定一个独立的新目录")
    receipt = work/".timeaigc/director-example.json"
    if work.exists():
        require(regular(work, receipt).is_file() and read(receipt).get("template") == sha(template),
                "这个目录已存在且不是同一份试用工程。请选择新的目录，原文件未更改")
        info = read(receipt)
        for rel in ("preview.json", "story.txt", ".timeaigc/runner.json", ".timeaigc/character-registry.json",
                    "set/scene.blend", "set/manifest.json"):
            require(sha(regular(work, work/rel)) == info["files"][rel], "试用工程源文件已修改，请另选新目录")
    else:
        binary = resolve("blender", args.blender or os.getenv("TIMEAIGC_BLENDER"), args.cache_dir, args.setup, [])
        work.mkdir(parents=True, exist_ok=False)
        # Use only the synthetic empty stage here. Rendering always goes through the registered project.
        with tempfile.TemporaryDirectory(dir=work) as d:
            temp = Path(d)
            atomic(temp/"stage.json", {**data["spec"], "clips":[]})
            run([binary, "--background", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1",
                 "--python", HERE/"build_scene.py", "--", "--fixture-unregistered", "--render", "none",
                 "--spec", temp/"stage.json", "--out", temp/"built"])
            (work/"set").mkdir()
            (temp/"built/scene.blend").replace(work/"set/scene.blend")
        atomic(work/"set/manifest.json", dict(id="DOCK", version="v001", state="confirmed", basis=data["purpose"],
                                        files={"scene":{"path":"scene.blend","sha256":sha(work/"set/scene.blend")}}))
        atomic(work/"preview.json", data["spec"])
        (work/"story.txt").write_bytes(data["story"].encode("utf8"))
        atomic(work/".timeaigc/runner.json", data["profile"])
        atomic(work/".timeaigc/character-registry.json", data["registry"])
        atomic(work/".timeaigc/project.json", data["index"])
        atomic(receipt, dict(template=sha(template), files={rel:sha(work/rel) for rel in (
            "preview.json", "story.txt", ".timeaigc/runner.json", ".timeaigc/character-registry.json",
            "set/scene.blend", "set/manifest.json")}))
    titles = {"talk":"起跑线对话", "rush":"穿门跑酷", "overhead":"俯冲与环绕", "portrait":"竖屏俯仰"}
    takes, labels = [], []
    for clip in dict.fromkeys(args.demo_clip or ["talk"]):
        folder = regular(work, work/"takes"/(args.backend+"-"+clip))
        take = regular(work, folder/"v001")
        if not (take/"render-summary.json").exists() or read(take/"render-summary.json").get("status") == "frames-ready":
            require(not take.exists(), "上次试用未完成并保留了日志。请检查失败原因并选用新目录")
            folder.mkdir(parents=True, exist_ok=True)
            cmd = [sys.executable, "-B", "-X", "utf8", HERE/"previs.py", "render", "--backend", args.backend,
                   "--project-root", work, "--spec", work/"preview.json", "--clip", clip, "--out", take,
                   "--cache-dir", args.cache_dir, *engine_options(args, args.backend)]
            print("本地构建示例 · "+ENGINE[args.backend]+" · "+titles[clip], file=sys.stderr, flush=True)
            run(cmd, timeout=3600)
        takes.append(find_folder(take))
        labels.append(data["title"]+" · "+titles[clip])
    return takes, labels


def engine_options(options, backend):
    args = ["--setup"] if options.setup else []
    for arg in ("blender", "font", "node", "browser", "cxx", "cpp_device"):
        value = getattr(options, arg, None)
        if value and (arg != "cpp_device" or backend == "cpp"):
            args += ["--"+arg.replace("_", "-"), value]
    return args
