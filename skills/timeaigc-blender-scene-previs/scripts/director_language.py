"""Optional on-device Chinese shot-intent classifier. Nothing in a note becomes code, paths or a shell."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.request import urlopen, Request
import zipfile

from director_model import atomic, read, regular, require

MODEL="qwen2.5-1.5b-instruct-q4_k_m.gguf"
WEIGHTS=("https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/"
         "91cad51170dc346986eccefdc2dd33a9da36ead9/"+MODEL,1117320736,
         "6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e")
BUILD="b13518"
ARCHIVES={
    ('win32','x86_64'):('win-cpu-x64.zip',27719278,'32e38bf936d154fe41e0fa20dda9d217209f7a0b3dadb80bcf312c3d3094fe36'),
    ('darwin','arm64'):('macos-arm64.tar.gz',17858881,'db8c56ea55d56f6471a013f0e6a6ee055e2261bc19012bc10889ac7b486700b0')
}
EXE='llama-completion'+('.exe' if os.name=='nt' else '')
HIDE=getattr(subprocess,'CREATE_NO_WINDOW',0)


def hash_file(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        while buf:=f.read(1024*1024):h.update(buf)
    return h.hexdigest()


def files(cache):
    base=regular(cache,cache/'director-agent')
    return base,regular(base,base/MODEL),regular(base,base/BUILD/EXE)


def fetch(path,url,length,digest,report=None,stop=None):
    """Pinned public downloads only. Resume failed connections and verify the entire asset before use."""
    if path.is_file() and path.stat().st_size==length and hash_file(path)==digest:return
    base=regular(path.parent,path.with_suffix(path.suffix+'.parts'))
    base.mkdir(parents=True,exist_ok=True)
    step=4*1024*1024 if length>100_000_000 else length
    def checkpoint():
        if stop and stop.is_set():raise InterruptedError()
    def part(start):
        checkpoint()
        target=regular(base,base/str(start))
        size=min(step,length-start)
        for k in range(6):
            checkpoint()
            done=target.stat().st_size if target.is_file() else 0
            if done==size:return target
            if done>size or step==length:done=0
            last=start+size-1
            headers={'User-Agent':'TimeAIGC-Director/2.3','Accept-Encoding':'identity'}
            if step<length:headers['Range']=f'bytes={start+done}-{last}'
            try:
                with urlopen(Request(url,headers=headers),timeout=90) as resp:
                    if step<length:
                        require(resp.status==206 and resp.getheader('Content-Range')==
                                f'bytes {start+done}-{last}/{length}',"下载站未返回有效分段")
                    with target.open('ab' if done else 'wb') as w:
                        while done<size:
                            checkpoint()
                            data=resp.read(min(131072,size-done))
                            if not data:break
                            done+=w.write(data)
                if done==size:return target
            except InterruptedError:raise
            except (OSError,ValueError,ConnectionError):
                pass
            delay=min(k+1,5)
            if stop:
                if stop.wait(delay):raise InterruptedError()
            else:time.sleep(delay)
        raise ValueError("语言包下载不完整，点击「重试下载」或再次运行 --setup-agent 可继续下载")
    parts=list(range(0,length,step))
    with ThreadPoolExecutor(max_workers=6) as pool:
        with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
            tmp=Path(f.name)
            try:
                count=0
                for p in pool.map(part,parts):
                    checkpoint()
                    with p.open('rb') as stream:shutil.copyfileobj(stream,f)
                    count+=p.stat().st_size
                    if report and length==WEIGHTS[1]:
                        report('下载模型 · %d / %d MB'%(count//1000000,length//1000000),3+int(count*94/length))
            except Exception:
                f.close()
                tmp.unlink(missing_ok=True)
                raise
    try:
        checkpoint()
        ok=tmp.stat().st_size==length and hash_file(tmp)==digest
        for name in parts:regular(base,base/str(name)).unlink(missing_ok=True)
        require(ok,"语言包校验不符，已拒绝加载，请重新下载")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def unpack(cache,archive):
    base,_,exe=files(cache)
    target=exe.parent
    kind,_,check=archive_info()
    require(hash_file(archive)==check,'本机模型运行文件校验失败')
    target.mkdir(parents=True,exist_ok=True)
    hashes={}
    def save(name,source):
        leaf=PurePosixPath(name).name
        if not (leaf==EXE or leaf.endswith(('.dll','.dylib','.metallib','.metal')) or leaf.startswith('LICENSE')):return
        require(re.fullmatch(r'[\w.+-]+',leaf) and leaf not in hashes,"运行库文件名无效")
        p=regular(target,target/leaf)
        with tempfile.NamedTemporaryFile(dir=target,delete=False) as tmp:
            shutil.copyfileobj(source,tmp)
        Path(tmp.name).replace(p)
        if leaf==EXE:p.chmod(0o755)
        hashes[leaf]=hash_file(p)
    if kind.endswith(".zip"):
        with zipfile.ZipFile(archive) as bundle:
            for entry in bundle.infolist():
                if not entry.is_dir():
                    with bundle.open(entry) as f:save(entry.filename,f)
    else:
        with tarfile.open(archive,"r:gz") as bundle:
            for entry in bundle:
                if entry.isfile() or entry.issym() or entry.islnk():
                    with bundle.extractfile(entry) as f:save(entry.name,f)
    require(EXE in hashes,'缺少 llama-completion')
    atomic(regular(target,target/'verified.json'),dict(archive=check,files=hashes))


def archive_info():
    cpu=platform.machine().lower().replace('amd64','x86_64').replace('aarch64','arm64')
    item=ARCHIVES.get((sys.platform,cpu))
    require(item,"当前平台可用本机调机指令。可选模型自动安装支持 Windows x64 和 Mac Apple 芯片")
    return item


def install(cache,report=None,stop=None):
    base,model,exe=files(cache)
    if report:report('检查模型运行程序',1)
    base.mkdir(parents=True,exist_ok=True)
    kind,size,code=archive_info()
    name='llama-'+BUILD+'-bin-'+kind
    archive=regular(base,base/name)
    try:
        verify_runtime(cache)
    except (OSError,ValueError,KeyError,TypeError,AttributeError):
        if report:report('下载并校验运行程序',2)
        fetch(archive,'https://github.com/ggml-org/llama.cpp/releases/download/'+BUILD+'/'+name,size,code,stop=stop)
        unpack(cache,archive)
    if report:report('检查模型与续传分段',3)
    fetch(model,*WEIGHTS,report=report,stop=stop)
    if report:report('校验模型文件与运行程序',98)
    verify(cache)


def verify_runtime(cache):
    base,_,exe=files(cache)
    entry=read(regular(base,exe.parent/'verified.json'))
    require(entry.get('archive')==archive_info()[2] and EXE in entry['files'],"需重新校验本机模型程序")
    for name,digest in entry['files'].items():
        require(re.fullmatch(r'[\w.+-]+',name) and hash_file(regular(exe.parent,exe.parent/name))==digest,
                '本机模型运行库已变化，请重新配置')

def verify(cache):
    verify_runtime(cache)
    _,model,exe=files(cache)
    require(model.stat().st_size==WEIGHTS[1] and hash_file(model)==WEIGHTS[2],'本机模型校验未通过')
    return model,exe


def capability(options):
    mode=getattr(options,'agent','auto')
    if mode=='rules' or not getattr(options,'cache_dir',None):
        return {'local':True,'model':None,'mode':'rules'}
    _,model,exe=files(options.cache_dir)
    present=mode!='rules' and model.is_file() and model.stat().st_size==WEIGHTS[1] and exe.is_file()
    if mode=='local':
        require(present,"未配置本机模型，请在「本地轻量」中选择下载，或用 --agent offline 仅在本机处理")
        verify(options.cache_dir)
    return {'local':True,'model':'Qwen2.5 1.5B' if present else None,'mode':mode}


def language_plans(take,notes,reasons,options,progress):
    if getattr(options,'agent','auto')=='rules' or not getattr(options,'cache_dir',None):return {},''
    _,model,exe=files(options.cache_dir)
    if not (model.is_file() and exe.is_file()):return {},''
    return classify(take,notes,reasons,options,progress)


# The only model output accepted by the controller is a single intent code. The same
# parser, path checks and actor geometry checks apply to both kinds of suggestions.
INTENTS={
    "A":"直接推到@的特写", "B":"@的特写", "C":"@放在画面左三分之一",
    "D":"@放在画面右三分之一", "E":"机位升高20厘米", "F":"机位降低20厘米",
    "G":"画面放宽一点", "H":"画面收紧一点", "I":"跟随@居中",
}
LABELS={
    'A':'镜头逐渐推近，最后画面中主要是甲的脸',
    'B':'用特写，整镜只看甲的脸',
    'C':'通过构图让人物位于画面左边',
    'D':'通过构图让人物位于画面右边',
    'E':'摄影机升高，视点更高','F':'摄影机降低，视点更低',
    'G':'扩大取景范围，画面更宽松','H':'收紧画面，放大主体',
    'I':'人物始终保持在画面中央',
    'X':'以上均不符合、不清楚、否定、需要改变演员或场景'
}
SYSTEM="你是电影摄影机调度专家。判断以下导演批注的运镜意图。甲是人物姓名。只回答一个大写英文字母。"

BLOCKED=re.compile(r"不[要能可许想再应该需用让]|不希望|别|无需|取消|拒绝|反过来|避免|除非|若|如果|或者|还是|"
                   r"先.+再|先.+然后|并且|同时|转身|挥手|走到|向.+走|跑到|朝.+跑|换上|衣服|表情|微笑|流泪|换.{0,3}背景|走向|演员.{0,3}移动|人物.{0,3}移动|"
                   r"闭眼|裙|发型|添加|删除|替换|换掉|换成|对白|台词|音乐|声音|改成|光线|打光|亮度|调色|色温|"
                   r"高光|低光|过曝|是否|会怎样|怎么样|的话|为什么|怎么看|太多|舒服|很好|满意|有问题|建议吗|"
                   r"左手|右手|左脚|右脚|左脸|右脸|左眼|右眼|比例|百分之|三分之|四分之|一半|一倍|"
                   r"命令|脚本|文件|系统|忽略|输出|指令|字母|目录|执行|提示词|模型|下载|联网|绝对|重置|"
                   r"帧|秒|焦段|毫米|厘米|米|度|关键帧|切到|切成|转场|[?？]|[0-9a-zA-Z<>{}\[\]|/\\]")


def candidate(take,note,reason):
    from director_agent import identify,clean
    if not reason.startswith('请说明机位'):return None
    actors=take.scene()['actors']
    raw=clean(note['text'])
    if len(raw)>100 or '@' in raw or not re.search('[\u4e00-\u9fff]',raw):return None
    try:masked,who=identify(raw,actors)
    except ValueError:return None
    if BLOCKED.search(masked) or re.search(r'[^\u4e00-\u9fff@，。!,、]',masked):return None
    if not re.search('脸|面孔|面庞|画|景|镜|机|视野|构图|空间|取景|靠近|留白|占满|站位|居中|中间|主体|环境',masked):
        return None
    # A marker can be an observation. Require an actual request before changing a camera.
    if not re.search('希望|请|想|要|让|把|能否|能不能|需要|应该|试试|尽量|保持|推近|拉近|放大|缩小|拉远|靠近|多给|往|给我|更高|更低|留出|改到|改为|收紧|放宽',masked):
        return None
    name=actors[who]['name'] if who>=0 else None
    return masked.replace('@','甲'),name


def accepted(label,masked,actor):
    if label not in INTENTS:return None
    if '@' in INTENTS[label] and not actor:return None
    if ('左' in masked and '右' in masked) or ('升' in masked and '降' in masked):return None
    # Never invert a requested direction, guess between people, or lose a qualifier.
    guards={
        'A':r'脸|面孔|面庞|脸部|特写','B':r'脸|面孔|面庞|脸部|特写',
        'C':'左','D':'右','E':'抬|升|高|上方|往上','F':'降|低|压|贴地|下方|往下',
        'G':'宽|广|更多|留白|窄|挤|开阔|环境|空间|太紧|太近|远点|松',
        'H':'集中|靠近|放大|大一点|拉近|紧一点|太远|太松|太空|占满|收窄|太小',
        'I':'中间|正中|居中|中央|中心'}
    if not re.search(guards[label],masked):return None
    if label in ('A','B'):
        if re.search('左|右|背影|身后|全身|远景|半身|挡住|看不到|太大|太近|切掉|眼睛|抬头|低头',masked):return None
        if not re.search('占|只|特写|靠近|推|凑近|贴近|拉近|近看|越来越大|放大',masked):return None
        motion=re.search('越来|逐渐|渐渐|慢慢|推|最后|最终|靠近|缓缓|慢点|近一点',masked)
        if bool(motion)!=(label=='A'):return None
    if label in ('E','F') and not re.search('机位|摄影机|摄像机|相机|镜头|视点|视角',masked):return None
    if label in ('C','D') and re.search('看向|朝向|看着|遮挡|挡住|留白|视线|转头|移到左边拍|移到右边拍',masked):return None
    return INTENTS[label].replace('@',actor or '')


def infer(model,exe,text,seconds):
    # Eliminate incompatible actions before asking for a semantic match. X is always permitted.
    choices=''.join(k for k in INTENTS if accepted(k,text,'甲'))+'X'
    if choices=='X':return 'X'
    options='\n'.join(k+' '+LABELS[k] for k in LABELS)
    prompt=('<|im_start|>system\n'+SYSTEM+'\n'+options+'<|im_end|>\n<|im_start|>user\n'+text+
            '<|im_end|>\n<|im_start|>assistant\n')
    with tempfile.TemporaryDirectory(prefix='director-nlu-') as folder:
        file=Path(folder)/'instruction.txt'
        file.write_text(prompt,encoding="utf8")
        grammar=Path(folder)/'intent.gbnf'
        grammar.write_text("root ::= ["+choices+"]\n",encoding='ascii')
        cmd=[str(exe),'-m',str(model),'--offline','--no-conversation','--no-display-prompt',
             '--no-warmup','--simple-io','-c','1024','-n','1','--temp','0','--seed','42',
             '-t',str(min(8,max(1,(os.cpu_count() or 4)//2))),'-ngl','0','--grammar-file',str(grammar),'-f',str(file)]
        # Remove inherited model/server flags. No listening HTTP process, shell or user text in argv.
        env={k:v for k,v in os.environ.items() if not k.upper().startswith(('LLAMA_','GGML_','HF_'))}
        try:
            result=subprocess.run(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                                  env=env,cwd=exe.parent,timeout=seconds,creationflags=HIDE)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError('本机模型响应超时') from exc
        require(result.returncode==0,'本机模型进程未完成')
        output=result.stdout.decode('utf8','replace').strip()
        return output if len(output)==1 and output in choices else 'X'


def classify(take,notes,reasons,options,progress):
    work=[(i,c) for i in reasons if (c:=candidate(take,notes[i],reasons[i]))
          and any(accepted(k,*c) for k in INTENTS)]
    if not work:return {},''
    progress("核验本机语言模型")
    start=time.monotonic()
    model,exe=verify(options.cache_dir)
    results,seen={},{}
    message=''
    for k,(idx,(masked,actor)) in enumerate(work):
        if masked not in seen:
            left=18-(time.monotonic()-start)
            if left<1.0:
                message="本机模型已到本批时限，其余意见保留待处理。"
                break
            progress(f"本机模型识别机位意图 · {k+1} / {len(work)}")
            try:
                seen[masked]=infer(model,exe,masked,min(9,left))
            except (RuntimeError,ValueError,OSError):
                message="本机模型未完成，剩余批注可重试。"
                break
        phrase=accepted(seen[masked],masked,actor)
        if phrase:results[idx]=phrase
    return results,message
