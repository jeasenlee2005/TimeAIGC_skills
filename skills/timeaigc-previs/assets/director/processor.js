// A selection never sends a note. Only the explicitly labelled batch action does.
export function processorUI({$,E,button,get,modal,close,message,tell,pause,refresh,change}){
    let agent=null,requesting=false,timer=0,epoch=0;
    const gpt=()=>agent?.mode==='gpt';
    const ready=()=>!gpt()||agent.cli==='ready';
    const title=()=>gpt()?'GPT':'本地';
    function receive(data){
        agent=data;
        clearTimeout(timer);
        if(data.install?.state==='busy')timer=setTimeout(poll,800);
    }
    async function poll(){
        const token=epoch;
        try{
            const next=await get('api/processor');
            if(token!==epoch)return;
            // Never opt an open local tab into GPT just because another tab selected it.
            if(next.mode!==agent.mode){
                receive({...next,mode:agent.mode,stale:true});
                refresh();return;
            }
            const previous=agent.install?.state;
            receive(next);refresh();
            if(previous==='busy'&&next.install.state==='ready')tell('模型已就绪，已启用本地口语识别');
        }catch{
            if(token===epoch)timer=setTimeout(poll,3000);
        }
    }
    async function update(route,data){
        if(requesting)return;
        requesting=true;epoch++;clearTimeout(timer);refresh();
        try{
            const next=await get(route,data);
            receive(next);change();
        }catch(e){
            message('设置未完成',e.message);
            if(agent?.install?.state==='busy')timer=setTimeout(poll,1500);
        }finally{requesting=false;refresh()}
    }
    function select(mode){return update('api/processor',{mode})}
    function signin(){
        pause();
        const missing=agent.cli==='missing';
        const rows=[E('p','',missing?'这台电脑未检测到 Codex 命令行。':'请用 ChatGPT 账号登录 Codex 命令行。'),
            E('p','hint','用 Codex 登录后点「重新检测」。不会读取你的聊天记录，也不会自动改用 API 密钥。')];
        if(missing)rows.push(E('p','','可让当前 Agent 帮你安装官方 Codex CLI。Windows 和 Mac 均可使用。'));
        rows.push(E('code','','codex login'),E('p','hint','不方便登录时可选本地轻量。基础指令无需下载模型。'));
        modal('连接 GPT',rows,[button('使用本地轻量',()=>{close();select('local')}),
            button('重新检测',()=>{close();select('gpt')},'primary')]);
    }
    function confirm(){
        pause();
        modal('下载本地轻量模型？',[
            E('p','','Qwen2.5 1.5B 和 llama.cpp 运行程序将保存在本机预演缓存中。'),
            E('p','hint','从 Hugging Face 和 GitHub 下载约 1.15 GB，建议预留 3 GB。支持暂停和续传，完成后自动校验。'),
            E('p','hint','模型帮助识别口语批注，消耗本机算力，不占用 GPT 额度。无需下载也能用基础调机指令。')],
            [button('暂不下载',close),button('确认下载',()=>{close();update('api/model',{consent:'qwen2.5-1.5b-llama-b13518'})},'primary','download')]);
    }
    function action(){
        if(agent.stale)return select(agent.mode);
        if(gpt())return signin();
        if(agent.install?.state==='busy')return update('api/model-pause',{pause:true});
        confirm();
    }
    $('useGPT').onclick=()=>select('gpt');
    $('useLocal').onclick=()=>select('local');
    $('processorAction').onclick=action;
    function draw(busy,pending,job){
        if(!agent)return;
        const cloud=gpt(),install=agent.install||{};
        const locked=busy||requesting;
        const download=!cloud&&install.state==='busy';
        $('useGPT').disabled=locked||agent.offline;$('useLocal').disabled=locked;
        $('useGPT').setAttribute('aria-pressed',String(cloud));
        $('useLocal').setAttribute('aria-pressed',String(!cloud));
        $('useGPT').title=agent.offline?'本次启动指定仅在本地处理':'使用 ChatGPT 登录的 Codex 处理整批意见';
        $('useLocal').title='在本机处理，模型可选';
        let label='',text='';
        if(requesting)text='正在检查配置…';
        else if(agent.stale){text='另一窗口切换了模式。';label='恢复本页选择'}
        else if(cloud){
            if(ready())text='使用 Codex 额度。发送待处理批注、角色名、镜头摘要和位置参数。图片与视频留在本机。';
            else{
                text=agent.cli==='missing'?'需要安装 Codex CLI。':'需要用 ChatGPT 登录 Codex。';
                label='连接说明';
            }
        }else if(download){
            text=install.message+' · '+install.progress+'% ';
            label='暂停';
        }else if(install.state==='failed'||install.state==='paused'){
            text=install.message+'。仍可用离线指令。';
            label=install.state==='failed'?'重试下载':'继续下载';
        }else if(agent.model)text=agent.model+' 已就绪，批注只在本机处理。';
        else{
            text='基础指令可用。';
            if(agent.download){
                text='可直接用调机指令。下载模型可多识别一些口语表达。';
                label='下载本地模型 · 1.15 GB';
            }
            else text+=agent.offline?'当前仅使用离线指令。':'此平台不支持自动下载。';
        }
        $('processorNotice').classList.toggle('attention',!ready()||!!agent.stale||!cloud&&install.state==='failed');
        $('processorText').textContent=text;
        $('processorAction').hidden=!label;
        $('processorAction').textContent=label;
        $('processorAction').disabled=locked&&!download;
        $('modelProgress').hidden=!download;
        if(download)$('modelProgress').value=install.progress||0;
        $('note').placeholder=cloud?'改成环绕运镜，两个人都留在画面里':'机位抬高 10 厘米，焦距改为 45 mm';
        $('agentInfo').querySelector('span').textContent='批注示例';
        const run=$('runAgent');
        run.disabled=run.disabled||requesting||!!agent.stale;
        const name=job?.action==='agent'?(job.processor==='gpt'?'GPT ':'本地')+'处理中…':
            !ready()?'连接 GPT':(cloud?'GPT ':'本地')+'批量试拍'+(pending?' · '+pending+' 条':'');
        run.querySelector('span').textContent=name;
        run.title=cloud?'交给 GPT 处理本片段全部待处理项，包含输入框中的意见':'仅在本机处理本片段全部待处理项，包含输入框中的意见';
    }
    function payload(){
        if(requesting||agent?.stale)return null;
        if(!ready()){signin();return null}
        return {processor:agent.mode,sendToGPT:gpt()};
    }
    return {receive,draw,payload,gpt,title,info:()=>agent,refresh:poll,locked:()=>requesting};
}
