"""Director annotation preferences and a consent-only local model installer."""
from __future__ import annotations
from contextlib import contextmanager
import hashlib
import os
import shutil
import threading

import director_gpt
import director_language as language
from director_model import atomic, read, regular, require

MODEL_NAME="Qwen2.5 1.5B"
CONSENT="qwen2.5-1.5b-llama-b13518"
DOWNLOAD_BYTES=language.WEIGHTS[1]


@contextmanager
def download_lock(cache,acquire):
    """Prevent a command line setup and another desk from writing the same parts."""
    lock=regular(cache,cache/"director-sessions"/"language-install.lock")
    lock.parent.mkdir(parents=True,exist_ok=True)
    with lock.open("a+b") as stream:
        try:acquire(stream)
        except OSError:raise ValueError("另一导演台正在配置，请稍后重新检查") from None
        yield


class Modes:
    def __init__(self,args,groups):
        self.cache=getattr(args,"cache_dir",None)
        self.lock=threading.RLock()
        self.cancel=threading.Event()
        self.worker=None
        self.path=None
        self.state={"state":"idle","message":"","progress":0}
        self.cli="unchecked"
        self.policy=getattr(args,"agent","rules")
        self.model=None
        self.checked=None
        self.download=False
        self.offline=self.policy in ("rules","local","offline")
        self.choice="local" if self.offline else "gpt"
        if not self.cache or self.policy=="rules":return
        # Store no note, name, path or credential. A local choice survives a new port.
        roots=sorted({os.fsencode(str(g.first.project)) for g in groups.values()})
        digest=hashlib.sha256(b"\0".join(roots)).hexdigest()[:24]
        self.path=regular(self.cache,self.cache/"director-sessions"/("notes-"+digest+".json"))
        if self.policy=="auto" and self.path.is_file():
            try:self.choice="gpt" if read(self.path).get("mode")=="gpt" else "local"
            except (AttributeError,ValueError,OSError):self.choice="local"
        try:
            language.archive_info()
            self.download=True
        except ValueError:
            pass
        if getattr(args,"start_local",False) and self.policy=="auto":
            self.choice="local"
            atomic(self.path,{"mode":"local"})
        self.detect(verify=self.choice=="local")
        if self.policy=="local":require(self.model,"请先配置本地模型，或使用 --agent offline 启动离线指令模式")
        if self.choice=="gpt":self.cli=director_gpt.availability()

    def detect(self,verify=False):
        if not self.download:return
        self.model=None
        try:
            _,model,exe=language.files(self.cache)
            mark=exe.parent/"verified.json"
            if not (model.is_file() and model.stat().st_size==DOWNLOAD_BYTES and exe.is_file() and mark.is_file()):
                self.checked=None
                return
            stamps=tuple((f.stat().st_size,f.stat().st_mtime_ns) for f in (model,exe,mark))
            if verify and stamps!=self.checked:
                language.verify(self.cache)
                self.checked=stamps
                self.update("ready","本地模型已校验",100)
            self.model=MODEL_NAME
        except (OSError,ValueError,KeyError,TypeError,AttributeError):
            self.checked=None
            self.update("failed","本地模型校验未通过，可重新配置")

    def busy(self):
        return self.worker is not None and self.worker.is_alive()

    def info(self):
        with self.lock:
            return dict(mode=self.choice,model=self.model,local=True,cli=self.cli,
                        offline=self.offline,download=self.download,install=self.state.copy())

    def select(self,mode):
        require(mode in ("gpt","local"),"未知的批注方式")
        require(mode!="gpt" or not self.offline,"此导演台仅允许本地处理。请用默认方式重开以启用 GPT。")
        # Probe outside the state lock. No GPT request here.
        ready=director_gpt.availability() if mode=="gpt" else None
        with self.lock:
            if self.path and not self.offline:atomic(self.path,{"mode":mode})
            if ready:self.cli=ready
            if mode=="gpt" and self.busy():self.cancel.set()
            self.choice=mode
            if not self.busy():self.detect(verify=mode=="local")
            return self.info()

    def processor(self,body):
        with self.lock:
            mode=body.get("processor")
            # Requests from an old offline client can never opt into sending notes.
            if mode is None:return "rules" if self.policy=="rules" else "auto"
            require(mode in ("local","gpt") and mode==self.choice,
                    "另一个窗口切换了处理方式。请重新选择 GPT 或本地轻量。")
            if mode=="gpt":
                require(not self.offline and body.get("sendToGPT") is True,
                        "请在批注面板明确选择 GPT 批量试拍")
                return "gpt"
            require(body.get("sendToGPT") is not True,"本地模式不会发送批注")
            return "auto" if self.model and not self.busy() else "rules"

    def update(self,state,message,progress=0):
        with self.lock:
            self.state=dict(state=state,message=message,progress=progress)

    def start(self,consent,acquire):
        with self.lock:
            require(consent==CONSENT and self.choice=="local" and self.download,
                    "请在本地轻量面板确认下载可选的模型和运行库")
            require(not self.busy(),"正在配置，请勿重复下载")
            self.cancel.clear()
            self.update("busy","准备检查文件")
            self.worker=threading.Thread(target=self.install,args=(acquire,),daemon=False)
            self.worker.start()
            return self.info()

    def pause(self):
        with self.lock:
            if self.busy():
                self.cancel.set()
                self.update("busy","正在暂停，保留已下载的分段",self.state["progress"])
            return self.info()

    def install(self,acquire):
        def report(label,percent):
            if self.cancel.is_set():raise InterruptedError()
            self.update("busy",label,percent)
        try:
            with download_lock(self.cache,acquire):
                if not self.model:
                    require(shutil.disk_usage(self.cache).free>=3_000_000_000,"可用空间不足，请预留 3 GB")
                language.install(self.cache,report=report,stop=self.cancel)
                with self.lock:
                    self.detect()
                    require(self.model,"未检测到可用的模型和运行程序")
                    self.update("ready","已校验，可离线处理口语批注",100)
        except InterruptedError:
            self.update("paused","下载已暂停，保留已下载的分段",self.state["progress"])
        except Exception as exc:
            with self.lock:
                self.model=None
                msg=str(exc) if isinstance(exc,ValueError) else "下载或校验失败，请检查网络和磁盘空间后重试"
                self.update("failed",msg[:140],self.state["progress"])
