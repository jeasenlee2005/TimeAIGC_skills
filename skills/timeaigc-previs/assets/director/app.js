import {actorAt,actorHue,add,sub,norm,unit,scale,basis,clamp,sample,putKey,controlAt,viewAt,angleShift,changeDistance,
        shotIndex,pad,tc,framePoint,command,strokeControl} from './camera.js';
import {processorUI} from './processor.js';
import {Finder,subjectScreen} from './viewport.js';
import {FloorMap,inkTrace} from './map.js';
import {difference,changed,overlay,rebase,journal,recover} from './sync.js';

const $=id=>document.getElementById(id),all=s=>[...document.querySelectorAll(s)];
const E=(tag,cls='',text='')=>{
    const e=document.createElement(tag);
    if(cls)e.className=cls;
    if(text!=='')e.textContent=text;
    return e;
};
const paths={
    pen:'M4 15 16 3a2 2 0 0 1 3 0l2 2a2 2 0 0 1 0 3L9 20l-6 1zM14 5l5 5M4 15l5 5',
    place:'M20 12a8 8 0 1 1-16 0 8 8 0 1 1 16 0ZM2 12h5m10 0h5M12 2v5m0 10v5M12 12h.01',
    film:'M3 4h18v16H3z M7 4v16m10-16v16M3 9h4m10 0h4M3 15h4m10 0h4M7 12h10',
    chev:'m6 9 6 6 6-6', undo:'M9 5 4 10l5 5 M4 10h10a6 6 0 0 1 6 6v2',
    redo:'m15 5 5 5-5 5M20 10H10a6 6 0 0 0-6 6v2',
    download:'M12 3v12m-5-5 5 5 5-5M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4',
    render:'M3 7h18v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Zm0 0L2 4l17-3 1 3-17 3Zm4-4 3 3m3-4 3 3M10 11l5 3-5 3z',
    help:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M9 9a3 3 0 1 1 5 2.2c-1.3.9-2 1.3-2 2.8m0 3h.01',
    monitor:'M4 4h16a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2m4 17h8m-4-3v3',
    grid:'M3 3h18v18H3ZM9 3v18m6-18v18M3 9h18M3 15h18',
    compare:'M12 2v20 M8 5H4a1 1 0 0 0-1 1v12a1 1 0 0 0 1 1h4m8 0h4a1 1 0 0 0 1-1V6a1 1 0 0 0-1-1h-4M16 9v6m2-6v6',
    expand:'M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6', shrink:'M9 3v6H3m18 0h-6V3m0 18v-6h6M3 15h6v6',
    lens:'M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0M14 2l6 12M5 5h11M2 13l6-10m-4 7 6 11m-2-3h12m-4 3 6-11',
    height:'M4 4h6m4 0h6M4 20h6m4 0h6M12 4v16M8 8l4-4 4 4m-8 8 4 4 4-4',
    plan:'M3 4h18v16H3V4Zm7 0v6m0 4v6m0-6h6m3 0h2M3 10h7m5-2h2v2h-2z',
    cross:'M4 12a8 8 0 1 0 16 0 8 8 0 1 0-16 0M2 12h4m12 0h4M12 2v4m0 12v4m-2-10a2 2 0 1 0 4 0 2 2 0 1 0-4 0',
    layers:'m12 2 10 5-10 5L2 7Zm10 10-10 5-10-5m20 5-10 5-10-5',
    plus:'M5 12h14M12 5v14',minus:'M5 12h14',fit:'M3 8V3h5m8 0h5v5m0 8v5h-5M8 21H3v-5M8 8h8v8H8z',
    back:'M5 5v14M18 5 8 12l10 7z',forward:'M19 5v14M6 5l10 7-10 7z',
    prev:'M7 5v14m10-13-7 6 7 6',next:'M17 5v14M7 6l7 6-7 6',
    play:'M6 4c0-.8.8-1.3 1.5-.9l13 8c.7.4.7 1.4 0 1.8l-13 8c-.7.4-1.5-.1-1.5-.9Z',
    pause:'M6 4h4v16H6zm8 0h4v16h-4z',loop:'M17 2l4 4-4 4m4-4H7a4 4 0 0 0-4 4v1m4 11-4-4 4-4m-4 4h14a4 4 0 0 0 4-4v-1',
    list:'M8 5h13M8 12h13M8 19h13M3 5h.1M3 12h.1M3 19h.1',
    cut:'M9 6A3 3 0 1 1 3 6a3 3 0 0 1 6 0m0 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0M8 8l12 12M8 16 20 4',
    reset:'M3 5v6h6m-6 0a9 9 0 1 1 3 8',text:'M5 3h10l4 4v14H5zM15 3v5h4M8 12h8m-8 4h6',
    sliders:'M3 7h4m4 0h10M3 17h10m4 0h4M7 5h4v4H7zm6 10h4v4h-4z',
    route:'M4 18a2 2 0 1 1 4 0 2 2 0 1 1-4 0M16 6a2 2 0 1 1 4 0 2 2 0 1 1-4 0M8 18h9a3 3 0 0 0 0-6H7a3 3 0 0 1 0-6h9',
    note:'M3 5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v12H9l-6 4zM7 8h10M7 12h6',key:'m12 3 9 9-9 9-9-9zM8 12h8m-4-4v8',
    left:'M3 5h18v14H3ZM9 8v8m-2-4h4',center:'M3 5h18v14H3ZM12 8v8m-2-4h4',right:'M3 5h18v14H3ZM15 8v8m-2-4h4',
    command:'M4 5l7 7-7 7m9-1h7',enter:'M20 5v8H5m6-6-6 6 6 6',x:'M5 5l14 14M5 19 19 5',
    roll:'M3 16l18-8M4 10a9 9 0 0 1 14-5m-4 0h4V1m2 13a9 9 0 0 1-14 5m4 0H6v4',
    arrows:'M8 7l-5 5 5 5m8-10 5 5-5 5M3 12h18',check:'M4 12l5 5L20 6'
};
function icon(name){
    const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg'),p=document.createElementNS(ns,'path');
    svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('class','sym');svg.setAttribute('aria-hidden','true');
    p.setAttribute('d',paths[name]);svg.append(p);return svg;
}
all('[data-ico]').forEach(e=>{e.append(icon(e.dataset.ico));if(e.title)e.setAttribute('aria-label',e.title)});
function button(name,fn,cls='sub',symbol=''){
    const b=E('button',cls,name);b.onclick=fn;
    if(symbol)b.prepend(icon(symbol));
    return b;
}
function setOn(el,on){el.classList.toggle('on',!!on);el.setAttribute('aria-pressed',!!on)}
function setButtons(field,value){all('[data-'+field+']').forEach(b=>setOn(b,b.dataset[field]===value))}
const clone=x=>structuredClone(x),json=JSON.stringify;
const engine={cpp:'C++',three:'Three.js',blender:'Blender'};
const empty={shots:{},notes:[]};
let index,scene,group,edits=clone(empty),saved=json(edits),rev=0;
const bookmarkKey='desk-v23-'+location.pathname;
let bookmark={};
try{bookmark=JSON.parse(sessionStorage.getItem(bookmarkKey)||'{}')||{}}catch{}
function bookmarkFrame(){
    if(!scene||loading||!group)return;
    bookmark.active=scene.series;
    bookmark[scene.series]={v:scene.version,f:frame,last:group.versions.at(-1).version};
    try{sessionStorage.setItem(bookmarkKey,json(bookmark))}catch{}
}
async function resume(g){
    const recent=bookmark[g.id],latest=g.versions.at(-1).version;
    if(Number.isInteger(recent?.f)&&g.versions.some(t=>t.version===recent.v)){
        if(recent.last===latest||recover({series:g.id,version:recent.v}))
            return loadScene(g.id,recent.v,recent.f);
        // Another page may have delivered a version while this one was still editing.
        const prior=await get(where('api',recent.v,g.id)+'sync');
        if(Object.keys(prior.draft.edits.shots).length||prior.conflicts.length)
            return loadScene(g.id,recent.v,recent.f);
    }
    return loadScene(g.id,g.preferred||latest,0);
}
let frame=0,ix=0,subject=0,scope='all',tab='adjust',mode='clean',loop=false,playing=false,comparing=false;
let undo=[],redo=[],activeJob=null,loading=false,stopped=false,saving=null,saveTimer,saveProblem='';
let syncStamp='',conflicts=[],polling=false,journalOK=false,saveRetries=0,editing=0,choiceOpen='';
const canAdjust=()=>!submitting&&(!activeJob||['trial','agent'].includes(activeJob.action));
let liveGesture=null,lastCut=-1,lastControl=null,placing=false,sketching=false;
const movie=$('movie'),stage=$('stage'),screenEl=$('screen'),map=new FloorMap($('map'));
const finder=new Finder($('web'),$('flat'),()=>{if(scene&&!loading)draw()});
const local=()=>frame-scene.shots[ix].start;
const control=()=>controlAt(scene,edits,ix);
const camera=()=>sample(control(),local());
const fmt=f=>tc(f,scene.fps);
const duration=s=>+((s.end-s.start)/scene.fps).toFixed(2)+' s';
const versionName=n=>'V'+pad(n);
const where=(kind='api',v=scene.version,key=scene.series)=>kind+'/'+key+'/'+v+'/';
const body=()=>({series:scene.series,version:scene.version,rev});
const total=()=>scene.frames.length;
const dirty=()=>Object.keys(edits.shots).length;
let trialData=null,trialInput='',noteFilter='',agentMessage='',submitting=false;
const noteState=n=>n.status||'pending';
const countNotes=state=>edits.notes.filter(n=>noteState(n)===state).length;
const hasTrial=()=>!!trialData&&trialInput===json(edits.shots);
const trialURL=()=>where('media')+'trial-'+trialData.key;
const stillURL=()=>mode==='trial'&&trialData?trialURL()+'-':where('media')+(mode==='review'?'r-':'f-');
function attachTrial(data,base=edits){
    trialData=data||null;trialInput=data?json(base.shots):'';
    $('trialSource').hidden=!data;
    $('trialSource').title=data?engine[scene.backend]+' · 重算 '+data.rendered+' 帧 · 复用 '+(data.count-data.rendered)+' 帧 · 仅审片':'修改预览';
}
const titleOf=(i)=>'镜头 '+pad(i+1)+' · '+scene.shots[i].id;
const pos=(e,el)=>{const r=el.getBoundingClientRect();return [e.clientX-r.left,e.clientY-r.top]};
let toastTimer;
function tell(text,bad=false,ms=3200){
    clearTimeout(toastTimer);
    const el=$('toast');el.textContent=text;el.hidden=false;el.classList.toggle('bad',bad);
    toastTimer=setTimeout(()=>el.hidden=true,ms);
}
function modal(title,nodes,buttons=[]){
    choiceOpen='';
    $('popupTitle').textContent=title;
    $('popupBody').replaceChildren(...nodes);
    $('popupFoot').replaceChildren(...buttons);
    if(!$('popup').open)$('popup').showModal();
}
function close(){choiceOpen='';if($('popup').open)$('popup').close()}
$('dismiss').onclick=close;
$('popup').onclick=e=>{if(e.target===$('popup')&&e.target.getBoundingClientRect().left>e.clientX)close()};
function message(title,text){modal(title,[E('p','error',text)],[button('知道了',close)])}
async function get(url,data){
    let response;
    try{
        response=await fetch(url,data?{method:'POST',headers:{'Content-Type':'application/json','X-Director':'1'},body:json(data),keepalive:url==='api/sync'&&new Blob([json(data)]).size<58000}:{});
    }catch{throw Error('未连接本地导演台。请重新运行启动命令，再打开新地址')}
    const res=await response.json();
    if(!response.ok)throw Error(res.error||'本地请求失败');
    return res;
}
const processor=processorUI({$,E,button,get,modal,close,message,tell,pause,refresh:status,
    change:()=>{agentMessage=''}});
function status(){
    if(!scene)return;
    const unsaved=saved!==json(edits);
    const state=$('saveStatus');
    state.className='state'+(saveProblem?' fail':unsaved?' pending':conflicts.length?' choose':'');
    state.querySelector('span').textContent=saveProblem?'保存失败':unsaved?'保存中…':conflicts.length?conflicts.length+' 项待选择':dirty()?'草稿已保存':edits.notes.length?'批注已保存':'已保存';
    state.title=saveProblem||(conflicts.length?'同一镜头有不同修改，点击选择':'打开批注与草稿');
    state.setAttribute('aria-label',state.querySelector('span').textContent);
    $('undo').disabled=!undo.length||!canAdjust();
    $('redo').disabled=!redo.length||!canAdjust();
    const busy=!!activeJob||submitting;
    const valid=hasTrial(),applying=activeJob?.action==='trial',apply=$('trial');
    $('render').disabled=busy||!dirty()||!!saveProblem||!!conflicts.length;
    apply.disabled=busy||!dirty()||!!saveProblem||valid;
    $('trialSource').hidden=!valid;
    const applied=valid&&!applying;
    apply.classList.toggle('applied',applied);
    const symbol=applied?'check':'render',glyph=apply.querySelector('i');
    if(glyph.dataset.ico!==symbol){glyph.dataset.ico=symbol;glyph.replaceChildren(icon(symbol))}
    const label=applying?'应用中…':applied?'已应用':'应用修改';
    if(apply.querySelector('span').textContent!==label)apply.querySelector('span').textContent=label;
    apply.title=applying?'正在更新预览，请稍候':applied?'已应用到下方「修改预览」，正式版保持不变':
        dirty()?'将 '+dirty()+' 个镜头的调整应用到预览，保留正式版':'先调整机位、焦距或运动路径';
    const pending=countNotes('pending')+Number(!!$('note').value.trim());
    $('runAgent').disabled=busy||!pending||!!saveProblem||!!conflicts.length;
    processor.draw(busy,pending,activeJob);
    $('agentResult').textContent=agentMessage||(valid&&mode==='trial'?'修改预览已保存 · 重算 '+trialData.rendered+' 帧，复用 '+(trialData.count-trialData.rendered)+' 帧':'按整镜执行。可写“当前帧”或“从这里开始”指定范围。');
    $('agentResult').classList.toggle('done',!!agentMessage);
    $('render').title=dirty()?'用 '+engine[scene.backend]+' 另存完整片段，修改 '+dirty()+' 镜':'先拖动机位或调整参数';
    $('render').querySelector('span').textContent=activeJob?.action==='render'?'生成中…':'正式交付';
    $('project').disabled=$('version').disabled=busy||loading;
    $('cut').disabled=busy;$('place').disabled=!canAdjust();
    $('reset').disabled=!edits.shots[ix]||!canAdjust();
    $('modified').hidden=!edits.shots[ix];
    $('noteCount').textContent=edits.notes.length||'';
    $('inspector').inert=!canAdjust();
}
function queue(){
    clearTimeout(saveTimer);
    journalOK=journal(scene,rev,JSON.parse(saved),edits);
    status();
    saveTimer=setTimeout(()=>flush().catch(e=>tell(e.message,true)),journalOK?170:0);
}
function notifyConflict(){
    if(conflicts.length&&!$('popup').open&&!activeJob&&!loading&&!liveGesture&&!playing&&!sketching)showChoice();
}
function adopt(next,sent,{batchUndo=null,quiet=false}={}){
    const remote=next.draft.edits,prior=trialData?.key;
    const oldConflicts=new Set(conflicts.map(row=>row.id));
    const before=batchUndo?overlay(remote,batchUndo,0):remote;
    const diff=difference(sent,remote);
    if(changed(diff)){
        // Fold unrelated edits into all earlier history. The local batch keeps its own undo step.
        const result=rebase(sent,edits,before,[undo,redo]);
        if(batchUndo&&changed(batchUndo)){
            undo.push({edits:clone(before),frame});if(undo.length>100)undo.shift();redo=[];
        }
        if(batchUndo){
            const ahead=difference(sent,edits);
            result.base=overlay(remote,ahead,0);result.edits=overlay(remote,ahead);
        }
        saved=json(result.base);edits=result.edits;
        lastCut=-1;lastControl=null;agentMessage='';
        buildNotes();drawKeys();
    }else saved=json(sent);
    rev=next.draft.rev;scene.draft=next.draft;scene.trial=next.trial;
    syncStamp=next.stamp;conflicts=next.conflicts||[];saveProblem='';saveRetries=0;
    journalOK=journal(scene,rev,JSON.parse(saved),edits);
    attachTrial(next.trial,remote);
    const cams=Object.keys(diff.shots),newTrial=hasTrial()&&trialData.key!==prior;
    if(mode==='trial'&&!hasTrial())setMode('live',true);
    else if(mode==='trial'&&newTrial)setMode('trial',true);
    else if(!quiet&&cams.length&&mode==='clean'&&!comparing&&!playing)setMode('live');
    else if(changed(diff))draw();
    status();
    if(!quiet){
        if(cams.length)tell('已同步镜头 '+cams.map(k=>pad(+k+1)).join('、')+'，保留其他镜头的修改');
        else if(changed(diff))tell('批注已同步');
        else if(newTrial)tell('修改已应用，可在监看区选择「修改预览」');
        if(conflicts.some(issue=>!oldConflicts.has(issue.id)))setTimeout(notifyConflict,0);
    }
}
async function flush(){
    clearTimeout(saveTimer);
    if(saving){await saving;return flush()}
    if(!scene||liveGesture)return;
    if(saved===json(edits)){
        if(saveProblem){saveProblem='';saveRetries=0;status()}
        return;
    }
    const sent=clone(edits),changes=difference(JSON.parse(saved),sent);
    if(!changed(changes)){saved=json(sent);status();return}
    saving=get('api/sync',{...body(),changes}).then(async next=>{
        while(liveGesture&&!stopped)await sleep(30);
        adopt(next,sent);
    }).catch(err=>{
        saveProblem=err.message;
        if(++saveRetries<=4)saveTimer=setTimeout(()=>flush().catch(()=>{}),1000*saveRetries);
        throw err;
    }).finally(()=>{saving=null;status()});
    await saving;
    if(saved!==json(edits)&&!liveGesture)return flush();
}
function canPull(){
    return scene&&!loading&&!stopped&&!document.hidden&&!activeJob&&!submitting&&!saving&&!saveProblem&&
        !liveGesture&&!scrub&&!placing&&!sketching&&(!$('popup').open||choiceOpen)&&!playing&&
        !document.activeElement?.matches('input[type=number]')&&saved===json(edits);
}
async function poll(){
    if(polling||!canPull())return;
    const target=scene,token=syncStamp;
    polling=true;
    try{
        const next=await get(where()+'sync-'+token);
        if(scene===target&&syncStamp===token&&next.draft&&canPull()){
            const reviewing=choiceOpen&&$('popup').open;
            if(reviewing)close();
            adopt(next,JSON.parse(saved));
            if(reviewing){
                if(conflicts.length)notifyConflict();
                else tell('另一页已选择方案，草稿已同步');
            }
        }
    }catch{
        // An idle check never clears local changes. A failed save shows a retry button.
    }finally{polling=false}
}
setInterval(poll,1100);
window.addEventListener('focus',poll);
window.addEventListener('beforeunload',e=>{
    if(scene&&!stopped&&((saved!==json(edits)&&(!journalOK||liveGesture))||$('note').value.trim()||$('command').value.trim())){
        e.preventDefault();e.returnValue='';
    }
});
document.addEventListener('visibilitychange',()=>{
    if(document.hidden&&scene&&!stopped){pause();flush().catch(()=>{})}
    else if(!document.hidden)poll();
});
window.addEventListener('pagehide',()=>{if(scene&&!stopped)flush().catch(()=>{})});
function showChoice(){
    if(!conflicts.length||$('popup').open||liveGesture||loading||activeJob||saving||saved!==json(edits))return;
    pause();
    const item=conflicts[0],snapshot=rev,editsAtOpen=edits;
    const cameraKey=Object.keys(item.changes.shots)[0],notes=Object.entries(item.changes.notes);
    const shot=cameraKey!==undefined?+cameraKey:(notes[0][1][1]||notes[0][1][0]).shot;
    const nodes=[E('p','hint','同一'+(cameraKey===undefined?'条批注':'镜头')+'有两份修改。其他镜头已保留。稍后可点顶部「待选择」继续。')];
    const choiceLabel=item.origin==='Agent'?'Agent 方案':'另一份手动方案';
    const found=notes.map(([id])=>edits.notes.find(n=>n.id===id));
    function compareCard(label,proposed){
        const block=E('section','conflictCard');
        block.append(E('h3','',label));
        if(cameraKey!==undefined){
            const live=edits.shots[cameraKey]||scene.shots[shot].control;
            const incoming=item.changes.shots[cameraKey][1]||scene.shots[shot].control;
            const selected=proposed?incoming:live,keys=selected.keys;
            const frames=[...new Set([...live.keys,...incoming.keys].map(k=>k.frame))].sort((a,b)=>a-b);
            const changedFrame=frames.find(f=>json(sample(live,f))!==json(sample(incoming,f)))??0;
            const steps=Array.from(new Set([0,changedFrame,keys.at(-1).frame])).sort((a,b)=>a-b);
            const rows=steps.map(f=>{
                const k=sample(selected,f);
                return fmt(scene.shots[shot].start+f)+'   '+ +k.lens.toFixed(1)+' mm · 机位 '+k.position.map(n=>+n.toFixed(2)).join(' / ')+' m';
            });
            const k=sample(selected,changedFrame);
            block.append(E('p','hint',keys.length+' 个关键帧 · '+(selected.interpolation==='linear'?'线性':'平滑')),
                E('p','shotStats',rows.join('\n')+'\n目标 '+k.target.map(n=>+n.toFixed(2)).join(' / ')+' m · 横滚 '+ +k.roll_degrees.toFixed(1)+'°'));
        }
        notes.forEach(([,pair],i)=>{
            const n=proposed?pair[1]:found[i];
            block.append(E('p','',n?fmt(n.frame)+' · '+({pending:'待处理',applied:'已处理',confirmed:'已确认'}[noteState(n)])+' · '+n.text:'已删除批注'));
        });
        nodes.push(block);
    }
    compareCard('当前已保存',false);compareCard(choiceLabel,true);
    const choose=async use=>{
        if(snapshot!==rev||editsAtOpen!==edits||saving||saved!==json(edits)){
            close();tell('内容刚刚更新，请重新核对');notifyConflict();return;
        }
        const buttons=all('#popupFoot button');buttons.forEach(b=>b.disabled=true);
        submitting=true;status();
        try{
            const next=await get('api/resolve',{...body(),id:item.id,use});
            close();adopt(next,clone(edits),{quiet:true});
            if(use==='incoming'&&cameraKey!==undefined){go(scene.shots[shot].start);setMode('live')}
            tell('已采用'+(use==='incoming'?choiceLabel:'当前方案')+'，两份记录都已存档');
            notifyConflict();
        }catch(e){
            close();tell(e.message,true);
            try{await refreshState();notifyConflict()}catch(err){tell(err.message,true)}
        }finally{submitting=false;status()}
    };
    modal(titleOf(shot)+' · '+conflicts.length+' 项待选择',nodes,
        [button('稍后再选',close,'plain'),button('保留当前',()=>choose('saved')),
         button(item.origin==='Agent'?'采用 Agent 方案':'采用另一份',()=>choose('incoming'),'primary')]);
    choiceOpen=item.id;
}
async function refreshState(){
    const next=await get(where()+'sync');
    adopt(next,JSON.parse(saved),{quiet:true});
}

function options(el,items,current){
    el.replaceChildren(...items.map(([value,text])=>new Option(text,value)));
    el.value=String(current);
}
function fitScreen(){
    if(!scene||!stage.clientWidth)return;
    const height=mode==='review'?scene.reviewHeight:scene.height;
    const ratio=scene.width/height;
    const w=Math.min(stage.clientWidth,stage.clientHeight*ratio);
    screenEl.style.width=w+'px';screenEl.style.height=w/ratio+'px';
}
function selectProject(key){
    group=index.clips.find(g=>g.id===key);
    options($('project'),[...index.clips.map(g=>[g.id,g.title]),['gallery','查看项目片段目录…']],key);
    options($('version'),group.versions.map(v=>[v.version,versionName(v.version)+(v.parent?' · 新版':' · 原片')]),scene.version);
}
async function loadScene(key,version,seek=0){
    if(loading||activeJob||submitting)return;
    if(liveGesture)endGesture();
    loading=true;
    const old=scene;
    clearTimeout(toastTimer);$('toast').hidden=true;
    try{
        if(old){
            pause();await flush();
            if($('note').value.trim()||$('command').value.trim())
                throw Error('还有未提交的指令或批注，请先应用、保存或清空输入框');
        }
        const next=await get(where('api',version,key)+'scene');
        if(choiceOpen)close();
        comparing=false;lastCut=-1;lastControl=null;liveGesture=null;
        scene=next;selectProject(key);
        document.title=group.title+' · '+versionName(version)+' | 预演导演台';
        rev=scene.draft.rev;edits=clone(scene.draft.edits);undo=[];redo=[];saved=json(edits);saveProblem='';
        syncStamp=next.stamp;conflicts=next.conflicts||[];saveRetries=0;journalOK=false;
        const rescue=recover(scene);
        if(rescue){
            saved=json(overlay(scene.draft.edits,rescue.changes,0));
            edits=overlay(scene.draft.edits,rescue.changes);
            rev=rescue.rev;
        }
        frame=clamp(seek,0,total()-1);ix=shotIndex(scene,frame);subject=0;
        noteFilter='';agentMessage='';attachTrial(scene.trial,scene.draft.edits);mode='clean';
        $('loading').hidden=true;$('desk').hidden=false;
        options($('subject'),scene.actors.map((a,i)=>[i,a.name]),0);
        $('subject').closest('.compose').hidden=!scene.actors.length;
        $('engine').textContent=engine[scene.backend];
        $('timeEnd').textContent=fmt(total());
        $('tracking').checked=false;
        $('asNote').hidden=true;
        setOn($('follow'),false);
        map.setScene(scene);
        finder.prepare(scene,where(),where('media'));
        buildRibbon();buildNotes();
        selectScope('all');selectTab('adjust');
        loading=false;
        setMode(hasTrial()?'trial':dirty()?'live':'clean',true);
        status();
        if(rescue)await flush().catch(e=>tell(e.message,true));
        if(conflicts.length)notifyConflict();
        else if(group.issues.length)message('部分历史版本无法载入',group.issues.join('\n'));
        else if(dirty())tell('已恢复 '+dirty()+' 镜调整，可切回干净版对照');
    }catch(e){
        loading=false;
        if(old){
            $('project').value=old.series;$('version').value=old.version;
            message('暂时不能切换',e.message);
        }else throw e;
    }
}
$('project').onchange=async()=>{
    if($('project').value==='gallery'){
        $('project').value=scene.series;
        pause();
        const page=window.open('about:blank','_blank');
        if(page)page.opener=null;
        try{
            await flush();
            if(saved!==json(edits))throw Error('草稿还没有保存，请稍后重试');
            const {url}=await get('api/gallery',{series:scene.series,version:scene.version});
            if(!/^http:\/\/127\.0\.0\.1:\d{1,5}\/[\w-]{32}\/$/.test(url))throw Error('目录地址无效');
            if(page&&!page.closed)page.location.replace(url);
            else{
                const a=E('a','whole','打开项目片段目录');
                a.href=url;a.target='_blank';a.rel='noopener noreferrer';
                modal('片段目录',[a]);
            }
        }catch(e){if(page)page.close();tell(e.message,true)}
        return;
    }
    const g=index.clips.find(g=>g.id===$('project').value);
    resume(g);
};
$('version').onchange=()=>loadScene(scene.series,Number($('version').value),frame);

// Playback follows decoded presentation timestamps. A PNG sequence covers browsers without H.264.
let sourceMode='',stills=false,startTime=0,startFrame=0,loopShot=0,rv=0,raf=0,playEpoch=0;
const seenFrames=new Map();
// In loop mode, present decoded frames only inside the selected half-open interval.
// Never let the boundary frame from the following shot flash on the monitor.
function boundedVideo(){
    const canvas=$('bounded');
    canvas.hidden=!(loop&&playing&&mode!=='live'&&!stills);
    if(canvas.hidden||movie.readyState<2)return;
    if(canvas.width!==movie.videoWidth||canvas.height!==movie.videoHeight){
        canvas.width=movie.videoWidth;canvas.height=movie.videoHeight;
    }
    const sourceFrame=Math.floor(movie.currentTime*scene.fps+.00001);
    const shot=scene.shots[loopShot];
    if(!movie.seeking&&sourceFrame>=shot.start&&sourceFrame<shot.end)
        canvas.getContext('2d').drawImage(movie,0,0);
}
function fallbackFrame(){
    const key=stillURL();
    if($('stills').getAttribute('src')!==key+frame+'.png')$('stills').src=key+frame+'.png';
    for(let i=1;i<=(playing?8:2)&&frame+i<total();i++){
        const url=key+(frame+i)+'.png';
        if(!seenFrames.has(url)){
            const img=new Image();img.src=url;seenFrames.set(url,img);
            if(seenFrames.size>24)seenFrames.delete(seenFrames.keys().next().value);
        }
    }
}
function seekMovie(){
    if(mode==='live'||stills||!movie.readyState)return;
    const t=(frame+.18)/scene.fps;
    if(Math.abs(movie.currentTime-t)>1e-5)movie.currentTime=t;
}
function pause(){
    if(placing)pointMode(false);
    if(sketching)sketchMode(false);
    playing=false;playEpoch++;
    movie.pause();$('bounded').hidden=true;stage.classList.toggle('working',comparing);
    if(rv&&movie.cancelVideoFrameCallback)movie.cancelVideoFrameCallback(rv);
    rv=0;cancelAnimationFrame(raf);
    $('play').replaceChildren(icon('play'));
    if(scene){seekMovie();bookmarkFrame()}
}
function source(){
    const next=(mode==='trial'?trialURL():where('media')+(mode==='review'?'review':'clean'))+'.mp4';
    if(next===sourceMode){
        if(movie.error)stills=true;
        return;
    }
    sourceMode=next;stills=false;seenFrames.clear();
    movie.src=next;
    movie.poster=stillURL()+frame+'.png';
    movie.playbackRate=Number($('speed').value);
    movie.load();
}
movie.addEventListener('loadedmetadata',()=>{if(scene&&!playing)seekMovie()});
movie.addEventListener('error',()=>{
    if(!scene||mode==='live'||!movie.error)return;
    const resume=playing;
    pause();stills=true;draw();
    tell('浏览器不支持此视频编码，已切换到原帧序列');
    if(resume)play();
});
function setMode(next,force=false){
    if(!scene)return;
    if(next==='trial'&&!hasTrial()){tell('机位已变化，请点「应用修改」更新预览');return}
    if(mode!==next||force){
        const updateRibbon=mode==='trial'||next==='trial';
        pause();comparing=false;mode=next;lastCut=-1;setButtons('mode',mode);
        if(updateRibbon)buildRibbon();
        if(mode!=='live')source();
        fitScreen();seekMovie();
    }
    draw();
}
all('[data-mode]').forEach(el=>el.onclick=()=>setMode(el.dataset.mode));
function handlePlayback(f){
    if(!playing)return false;
    const shot=scene.shots[loopShot];
    if(loop && f>=shot.end){
        frame=shot.start;startFrame=frame;startTime=performance.now();seekMovie();
        if(mode!=='live'&&!stills&&movie.paused)movie.play().catch(()=>pause());
        draw();return true;
    }
    if(f>=total()){
        frame=total()-1;pause();draw();return false;
    }
    if(loop && f<shot.start)return true;
    if(f!==frame){frame=f;draw()}else if(loop)boundedVideo();
    return true;
}
function pulse(epoch){
    if(epoch!==playEpoch||!playing)return;
    const video=mode!=='live'&&!stills;
    if(video&&movie.requestVideoFrameCallback){
        rv=movie.requestVideoFrameCallback((now,info)=>{
            if(epoch!==playEpoch)return;
            if(handlePlayback(Math.round(info.mediaTime*scene.fps)))pulse(epoch);
        });
    }else{
        raf=requestAnimationFrame(now=>{
            if(epoch!==playEpoch)return;
            const next=video?Math.floor(movie.currentTime*scene.fps+.00001):
                startFrame+Math.floor(Math.max(0,now-startTime)/1000*scene.fps*Number($('speed').value));
            if(handlePlayback(next))pulse(epoch);
        });
    }
}
movie.addEventListener('ended',()=>{
    if(playing&&mode!=='live'&&!stills){
        if(!loop)handlePlayback(total());
        else{pause();go(scene.shots[loopShot].start);play()}
    }
});
function play(){
    if(!scene||loading||liveGesture)return;
    if(placing)pointMode(false);
    if(sketching)sketchMode(false);
    if(playing){pause();return}
    comparing=false;
    loopShot=ix;
    if(loop&&frame===scene.shots[ix].end-1)frame=scene.shots[ix].start;
    else if(frame===total()-1)frame=0;
    const epoch=++playEpoch;
    playing=true;startFrame=frame;startTime=performance.now();
    $('play').replaceChildren(icon('pause'));
    draw();
    if(mode!=='live'&&!stills){
        seekMovie();
        movie.playbackRate=Number($('speed').value);
        movie.play().catch(err=>{
            if(playing&&playEpoch===epoch){
                pause();stills=true;draw();tell('已启用逐帧播放 · '+err.name);play();
            }
        });
    }
    pulse(epoch);
}
function go(f,stop=true){
    if(!scene)return;
    if(stop)pause();
    frame=clamp(Math.round(f),0,total()-1);
    seekMovie();draw();
}
function jump(step){
    const dest=clamp(ix+step,0,scene.shots.length-1);
    go(scene.shots[dest].start);
}
$('play').onclick=play;
$('prevShot').onclick=()=>jump(-1);$('nextShot').onclick=()=>jump(1);
$('prev').onclick=()=>go(frame-1);$('next').onclick=()=>go(frame+1);
$('loop').onclick=()=>{loop=!loop;loopShot=ix;setOn($('loop'),loop);draw();tell(loop?'只循环当前镜头':'播放完整片段')};
$('speed').onchange=()=>{movie.playbackRate=Number($('speed').value);startFrame=frame;startTime=performance.now()};
$('guides').onclick=()=>{$('grid').hidden=!$('grid').hidden;setOn($('guides'),!$('grid').hidden)};
$('compare').onclick=()=>{
    pause();
    if(!scene.parent&&!edits.shots[ix]){tell('请先调整当前镜头，再与原画面对比');return}
    if(!comparing){
        if(edits.shots[ix])setMode(hasTrial()&&mode!=='live'?'trial':'live');
        else setMode('clean');
        comparing=true;
    }else comparing=false;
    draw();
};
$('wipeLevel').oninput=()=>$('wipe').style.setProperty('--split',$('wipeLevel').value+'%');
function compareDisplay(){
    if(comparing&&!scene.parent&&!edits.shots[ix])comparing=false;
    setOn($('compare'),comparing);
    $('wipe').hidden=!comparing;
    if(!comparing)return;
    const editing=(mode==='live'||mode==='trial')&&!!edits.shots[ix];
    const prev=editing?scene.version:scene.parent;
    if(!prev){comparing=false;$('wipe').hidden=true;return}
    const file=where('media',prev)+'f-'+frame+'.png';
    if($('beforeImage').getAttribute('src')!==file)$('beforeImage').src=file;
    $('aName').textContent='A · '+versionName(prev);
    $('bName').textContent=mode==='trial'?'B · 修改预览':editing?'B · 草稿':'B · '+versionName(scene.version);
}
function enlarge(kind){
    const pair=$('pair'),name=kind==='Video'?'largeVideo':'largeMap',on=!pair.classList.contains(name);
    pair.className=on?name:'';
    for(const other of ['Video','Map']){
        const el=$('big'+other);
        const large=on&&kind===other;
        el.replaceChildren(icon(large?'shrink':'expand'));setOn(el,large);
        el.title=large?'恢复双画面':other==='Video'?'放大监看 · F':'放大走位图';
    }
    fitScreen();draw();
}
$('bigVideo').onclick=()=>enlarge('Video');$('bigMap').onclick=()=>enlarge('Map');

function buildRibbon(){
    const ribbon=$('ribbon'),row=$('clips');
    row.replaceChildren();ribbon.style.minWidth='0';
    const min=Math.min(...scene.shots.map(s=>(s.end-s.start)/total()));
    const range=Math.min(32000,Math.max($('ribbonScroll').clientWidth-14,Math.min(115/min,scene.shots.length*500)));
    ribbon.style.minWidth=range+'px';
    let remaining=Math.max(1,Math.min(180,Math.floor(range/66)));
    for(const [i,s] of scene.shots.entries()){
        const cell=button('',()=>go(s.start),'cutItem');
        cell.dataset.shot=String(i);cell.style.width=(s.end-s.start)*100/total()+'%';
        cell.title=titleOf(i)+'  '+s.summary+' · '+duration(s);
        cell.setAttribute('aria-label',cell.title);
        const width=range*(s.end-s.start)/total();
        const count=Math.max(1,Math.min(remaining,Math.ceil(width/106),s.end-s.start));
        remaining-=count;
        for(let k=0;k<count;k++){
            const f=s.start+Math.min(s.end-s.start-1,Math.floor((k+.5)*(s.end-s.start)/count));
            const img=E('img');img.alt='';img.draggable=false;img.loading='lazy';img.src=(mode==='trial'&&trialData?trialURL()+'-':where('media')+'f-')+f+'.png';
            cell.append(img);
        }
        const label=E('span','shotTag');label.append(E('b','',pad(i+1)));
        if(width>120)label.append(document.createTextNode(String(s.id).slice(0,14)));
        cell.append(label);if(width>175)cell.append(E('span','cutLen',duration(s)));
        row.append(cell);
    }
    const ruler=$('ruler');
    ruler.replaceChildren();
    const seconds=total()/scene.fps;
    const step=[.25,.5,1,2,5,10,20,30,60,120,300,600].find(t=>t*range/seconds>=66)||Math.ceil(seconds/10);
    for(let k=0;k<seconds*4/step;k++){
        const at=k*step/4,loc=100*at/seconds+'%';
        if(k%4===0&&(seconds-at)*range/seconds>24){
            const text=E('span','',seconds>=60?pad(Math.floor(at/60))+':'+pad(at%60):+at.toFixed(2)+'s');
            text.style.left=loc;ruler.append(text);
        }
        const tick=E('b',k%4===0?'major':'');
        tick.style.left=loc;ruler.append(tick);
    }
    drawKeys();
}
function drawKeys(){
    $('keys').replaceChildren();
    const range=$('ribbon').clientWidth;
    const addDot=(f,note=false,movable=false)=>{
        const el=button('',()=>go(f),note?'annotation':'');
        el.style.left=f/total()*100+'%';el.dataset.frame=f;
        el.classList.toggle('movable',movable);
        el.title=(note?'批注':movable?'左右拖动调整时间':'关键帧')+' · '+fmt(f);el.setAttribute('aria-label',el.title);
        $('keys').append(el);
    };
    for(const [i,s] of scene.shots.entries()){
        let prev=-100;
        const keys=controlAt(scene,edits,i).keys;
        for(const k of keys){
            if(k.frame!==keys.at(-1).frame&&(k.frame-prev)*range/total()<9&&k.frame!==0)continue;
            addDot(k.frame+s.start,false,k.frame!==0&&k!==keys.at(-1));prev=k.frame;
        }
    }
    for(const n of edits.notes)addDot(n.frame,true);
}
let scrub=null,skipClick=false;
$('ribbon').addEventListener('pointerdown',e=>{
    if(e.button!==0||e.target.closest('#keys button'))return;
    const el=$('ribbon');
    const from=pos(e,el)[0],direct=!e.target.closest('.cutItem');
    scrub={from,direct,start:e.clientX,id:e.pointerId,drag:direct};
    if(direct){
        el.setPointerCapture(e.pointerId);go(Math.floor(from/el.clientWidth*total()));
    }
});
$('ribbon').addEventListener('pointermove',e=>{
    if(!scrub||scrub.id!==e.pointerId||!e.buttons)return;
    if(!scrub.drag&&Math.abs(scrub.start-e.clientX)<=4)return;
    const el=$('ribbon');el.setPointerCapture(e.pointerId);scrub.drag=true;
    go(Math.floor(pos(e,el)[0]/el.clientWidth*total()));
});
$('ribbon').addEventListener('click',e=>{if(skipClick){e.stopPropagation();e.preventDefault();skipClick=false}},true);
window.addEventListener('pointerup',()=>{
    if(scrub?.drag){skipClick=true;setTimeout(()=>skipClick=false,0)}
    scrub=null;
});
window.addEventListener('pointercancel',()=>scrub=null);
$('shotList').onclick=()=>{
    pause();modal('分镜列表 · '+scene.shots.length+' 镜',scene.shots.map((s,i)=>
        button(pad(i+1)+'   '+fmt(s.start)+'   '+s.summary+'\n'+(s.dialogue||s.id),()=>{close();go(s.start)},'whole')));
};
$('shotDoc').onclick=()=>{
    pause();const s=scene.shots[ix];modal(titleOf(ix),[E('h3','',fmt(s.start)+'  —  '+fmt(s.end)),E('p','',s.source)]);
};
$('captionBody').onclick=()=>$('shotDoc').click();

// Camera commands operate on one shot and always preserve shot boundaries and actor tracks.
function remember(before,f=frame){
    if(json(before)===json(edits)){status();return false}
    editing++;
    if(json(before.shots)!==json(edits.shots)){agentMessage='';lastCut=-1}
    undo.push({edits:before,frame:f});
    if(undo.length>100)undo.shift();
    redo=[];
    buildNotes();drawKeys();queue();draw();
    return true;
}
function putControl(data){
    const baseline=scene.shots[ix].control;
    if(json(data)===json(baseline))delete edits.shots[ix];
    else edits.shots[ix]=data;
}
function change(fn,range=scope,original=control()){
    const ctrl=clone(original);
    const targets=range==='frame'?[putKey(ctrl,local())]:ctrl.keys;
    for(const k of targets){
        fn(k);
        k.lens=clamp(k.lens,10,200);
        if(![...k.position,...k.target,k.lens,k.roll_degrees].every(Number.isFinite))throw Error('参数无效');
        if(norm(sub(k.position,k.target))<.002)throw Error('机位和目标过近，请拉开距离');
    }
    putControl(ctrl);
}
function beforeEdit(){
    if(!canAdjust()||loading||!scene)return false;
    pause();
    if(comparing)comparing=false;
    if(mode!=='live')setMode('live');
    return true;
}
function perform(fn,feedback=''){
    if(!beforeEdit())return false;
    const snapshot=clone(edits);
    try{
        fn();
        const changed=remember(snapshot);
        if(!changed)draw();
        if(feedback)tell(feedback);
        return true;
    }catch(e){edits=snapshot;draw();tell(e.message,true);return false}
}
function historyStep(source,target){
    if(!source.length||!beforeEdit())return;
    editing++;
    target.push({edits:clone(edits),frame});
    const prev=source.pop();edits=prev.edits;frame=prev.frame;agentMessage='';noteFilter='';
    lastCut=-1;lastControl=null;
    buildNotes();drawKeys();queue();draw();
}
$('undo').onclick=()=>historyStep(undo,redo);
$('redo').onclick=()=>historyStep(redo,undo);
$('reset').onclick=()=>perform(()=>{
    delete edits.shots[ix];
    for(const n of edits.notes)if(n.shot===ix&&noteState(n)==='applied'){
        n.status='pending';n.result='已还原机位，可重新执行';
    }
    agentMessage='';
},'当前镜头已还原，可撤销');
function selectScope(which){
    if(sketching)sketchMode(false);
    scope=which;setButtons('scope',scope);
    if(scope==='frame')$('tracking').checked=false;
    $('tracking').disabled=scope==='frame';
    $('sketch').disabled=scope==='frame';
    $('sketch').querySelector('span').textContent=scope==='frame'?'整镜可手绘':'手绘路径';
}
all('[data-scope]').forEach(el=>el.onclick=()=>selectScope(el.dataset.scope));
function selectTab(which){
    if(placing)pointMode(false);
    if(sketching)sketchMode(false);
    tab=which;setButtons('tab',which);
    for(const t of ['adjust','path','notes'])$(t+'Tab').hidden=tab!==t;
    $('scopeBox').hidden=$('commandBox').hidden=tab==='notes';
    document.querySelector('.inspectScroll').scrollTop=0;
    if(scene&&!loading){
        if(tab==='path')buildPoints();
        draw();
    }
}
all('[data-tab]').forEach(el=>el.onclick=()=>selectTab(el.dataset.tab));
$('saveStatus').onclick=()=>{
    if(saveProblem)modal('草稿待保存',[E('p','error',saveProblem)],[button('导出修改',exportEdits),
        button('重试',()=>{close();flush().catch(e=>tell(e.message,true))},'primary')]);
    else if(conflicts.length)showChoice();
    else selectTab('notes');
};
function beginGesture(){
    if(liveGesture||!beforeEdit())return false;
    liveGesture={base:clone(edits),ctrl:clone(control()),f:frame};
    return true;
}
function gesture(fn,which=scope){
    if(!liveGesture)return;
    try{
        const g=liveGesture;
        change(fn,which,g.ctrl);
        draw();
    }catch(e){tell(e.message,true)}
}
function endGesture(cancel=false){
    if(!liveGesture)return;
    const g=liveGesture;liveGesture=null;stage.classList.remove('working');
    if(cancel){edits=g.base;draw();if(saved!==json(edits))queue();return}
    if(!remember(g.base,g.f)&&saved!==json(edits))queue();
}
const getters={
    height:k=>k.position[2],lens:k=>k.lens,focus:k=>k.target[2],roll:k=>k.roll_degrees,
    px:k=>k.position[0],py:k=>k.position[1],pz:k=>k.position[2],
    tx:k=>k.target[0],ty:k=>k.target[1],tz:k=>k.target[2]
};
function shift(k,name,delta){
    if(name==='height')k.position[2]+=delta;
    else if(name==='lens')k.lens=clamp(k.lens+delta,10,200);
    else if(name==='focus')k.target[2]+=delta;
    else if(name==='roll')k.roll_degrees+=delta;
    else k[name[0]==='p'?'position':'target']['xyz'.indexOf(name[1])]+=delta;
}
function numeric(name,label,step){
    const el=E('input');
    el.type='number';el.step=step;el.setAttribute('aria-label',label);
    el.onfocus=()=>{pause();el.select()};
    el.onchange=()=>{
        const n=el.valueAsNumber;
        if(!Number.isFinite(n)||Math.abs(n)>1000000||name==='lens'&&(n<10||n>200)){
            el.value=+getters[name](camera()).toFixed(3);
            tell(name==='lens'?'焦距须在 10 至 200 mm 之间':'请输入有效数值',true);return;
        }
        const delta=n-getters[name](camera());
        perform(()=>change(k=>shift(k,name,delta)));
        el.value=+getters[name](camera()).toFixed(3);
    };
    el.onkeydown=e=>{if(e.key==='Enter'){e.preventDefault();el.blur()}};
    return el;
}
const sliders={};
for(const [field,name,iconName,unit,min,max,step] of [
    ['height','机位高度','height','m',0,4,.01],['lens','焦距','lens','mm',10,100,.5],
    ['focus','目标高度','cross','m',0,3.5,.01],['roll','横滚角','roll','°',-45,45,.5]
]){
    const row=E('div','slide'),top=E('div','setting'),label=E('label','',name),num=E('div','number');
    label.prepend(icon(iconName));label.htmlFor='num-'+field;
    const input=numeric(field,name,step);input.id=label.htmlFor;
    num.append(input,E('span','',unit));top.append(label,E('span','spacer'),num);
    const slider=E('input');slider.type='range';slider.id='slide-'+field;
    slider.min=min;slider.max=max;slider.step=step;slider.setAttribute('aria-label',name+'滑杆');
    slider.onpointerdown=()=>beginGesture();
    slider.oninput=()=>{
        const n=slider.valueAsNumber;
        if(!liveGesture&&!beginGesture())return;
        const delta=n-getters[field](sample(liveGesture.ctrl,local()));
        gesture(k=>shift(k,field,delta));
    };
    slider.onchange=()=>endGesture();slider.onpointerup=()=>endGesture();
    slider.onpointercancel=()=>endGesture(true);slider.onblur=()=>endGesture();
    sliders[field]={slider,input,min,max};row.append(top,slider);$('sliders').append(row);
}
const coords={};
for(const id of ['','p','t']){
    const row=E('div','coord');row.append(E('span','',id==='p'?'机位':id==='t'?'目标':'米'));
    for(const dir of 'xyz'){
        if(!id)row.append(E('span','',dir.toUpperCase()));
        else{
            const el=numeric(id+dir,(id==='p'?'相机':'目标点')+dir.toUpperCase(),.01);
            el.id='coord-'+id+dir;coords[id+dir]=el;row.append(el);
        }
    }
    $('coords').append(row);
}
function reflectControls(){
    const ctrl=control(),cam=sample(ctrl,local());
    for(const [name,{input,slider,min,max}] of Object.entries(sliders)){
        const value=getters[name](cam);
        if(document.activeElement!==input)input.value=+value.toFixed(2);
        if(!liveGesture){
            slider.min=String(value<min?Math.floor(value-1):min);
            slider.max=String(value>max?Math.ceil(value+1):max);
        }
        slider.value=value;
        slider.style.setProperty('--pos',(value-Number(slider.min))/(Number(slider.max)-Number(slider.min))*100+'%');
    }
    for(const [name,el] of Object.entries(coords)){
        if(document.activeElement!==el)el.value=+getters[name](cam).toFixed(3);
    }
    const key=ctrl.keys.find(k=>k.frame===local());
    const endpoint=local()===0||local()===scene.shots[ix].end-scene.shots[ix].start-1;
    $('key').classList.toggle('keyed',!!key);$('key').disabled=endpoint;
    $('key').querySelector('span').textContent=endpoint?'端点帧':key?'移除关键帧':'加关键帧';
    $('add').disabled=!!key;
    setButtons('curve',ctrl.interpolation);
    if(tab==='path')all('.keyItem').forEach(el=>el.classList.toggle('current',Number(el.dataset.frame)===local()));
}
function addKey(){
    perform(()=>{
        const ctrl=clone(control());putKey(ctrl,local());putControl(ctrl);
        selectScope('frame');
    },'已定位关键帧，可拖动相机或目标');
}
function removeKey(f){
    perform(()=>{
        const ctrl=clone(control());
        if(f===0||f===ctrl.keys.at(-1).frame)throw Error('首尾控制点必须保留');
        ctrl.keys=ctrl.keys.filter(k=>k.frame!==f);
        if(ctrl.keys.length===2)ctrl.explicit=scene.shots[ix].control.keys.length===2&&scene.shots[ix].control.explicit;
        putControl(ctrl);
    },'已移除关键帧');
}
$('key').onclick=()=>control().keys.some(k=>k.frame===local())?removeKey(local()):addKey();
$('add').onclick=addKey;
all('[data-curve]').forEach(el=>el.onclick=()=>perform(()=>{
    const ctrl=clone(control());ctrl.interpolation=el.dataset.curve;
    if(ctrl.keys.length===2)ctrl.explicit=false;
    putControl(ctrl);
}));
function buildPoints(){
    const keys=control().keys;
    $('keyCount').textContent=String(keys.length);
    const items=keys.map((key,j)=>{
        const box=E('div','keyItem');box.dataset.frame=key.frame;
        const b=button(fmt(scene.shots[ix].start+key.frame),()=>{
            go(scene.shots[ix].start+key.frame);selectScope('frame');setMode('live');
        },'plain');
        b.prepend(icon('key'));b.append(E('span','',+key.position[2].toFixed(2)+' m  ·  '+ +key.lens.toFixed(1)+' mm'));
        const del=button('',()=>removeKey(key.frame),'icon','x');del.title='删除关键帧';
        del.setAttribute('aria-label',del.title);
        del.disabled=j===0||j===keys.length-1;
        box.append(b,del);return box;
    });
    $('points').replaceChildren(...items);
}
function chooseActor(i){
    if(!scene.actors[i])return;
    subject=i;$('subject').value=i;$('actorDot').style.background=actorHue(scene.actors[i]);draw();
}
$('subject').onchange=()=>chooseActor(Number($('subject').value));
function compose(x,a=subject,y=.405){
    const shot=scene.shots[ix],actor=scene.actors[a];
    if(!actor)throw Error('本片段没有构图人物');
    const fn=k=>{
        const pt=actorAt(scene,a,shot.start+k.frame);
        pt[2]+=actor.height*.85;
        framePoint(k,pt,x,y,scene,shot);
    };
    if(scope==='all'&&$('tracking').checked&&shot.end-shot.start>1){
        const ctrl=control();
        const keys=Array.from({length:shot.end-shot.start},(_,f)=>sample(ctrl,f));
        keys.forEach(fn);
        putControl({keys,explicit:true,interpolation:ctrl.interpolation});
    }else change(fn);
    subject=a;$('subject').value=a;
}
all('[data-compose]').forEach(el=>el.onclick=()=>perform(()=>compose(Number(el.dataset.compose)),
    '已调整镜头朝向，人物位置保持不变'));
function apply(){
    const text=$('command').value.trim();
    if(!text){$('command').focus();return}
    try{
        const commands=text.split(/[,，、；;。]/).filter(s=>s.trim()).map(t=>command(t,scene.actors,subject));
        if(!commands.length)throw Error('请输入调机指令');
        const ok=perform(()=>{
            for(const cmd of commands){
                if(cmd.op==='compose')compose(cmd.x,cmd.actor);
                else if(cmd.op==='distance')change(k=>changeDistance(k,cmd.value));
                else if(cmd.op==='lens')change(k=>k.lens=cmd.value);
                else if(cmd.op==='roll')change(k=>k.roll_degrees=cmd.value);
                else change(k=>k.position[2]+=cmd.value);
            }
        },'已应用至'+(scope==='all'?'整镜':'当前帧')+' · '+text);
        if(ok){$('command').value='';$('asNote').hidden=true}
    }catch(e){tell(e.message,true,5500);$('asNote').hidden=false}
}
$('command').oninput=()=>$('asNote').hidden=true;
$('command').onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing)apply()};
$('apply').onclick=apply;
$('examples').onclick=()=>{
    const first=scene.actors[subject]?.name||'人物';
    modal('调机指令',[E('p','','点选示例后按回车应用，可用逗号组合。高一点或低一点默认调整 20 厘米。'),
        ...['机位再高一点','机位降低 15 厘米，焦距改为 35mm','镜头推近 0.3 米','横滚 -5 度',
            ...(scene.actors.length?[first+'放在左三分']:[])].map(t=>button(t,()=>{
                $('command').value=t;$('asNote').hidden=true;close();$('command').focus();
            },'whole')),E('p','hint','支持升降机位、推近拉远、焦距、横滚和人物三分构图。其他意见可记录到对应帧，交给 Agent。')]);
};

// Pointer editing is relative to the snapshot at pointer-down, with a single undo step.
function interact(element,start,move,finish){
    let gestureState=null;
    element.addEventListener('pointerdown',e=>{
        if(!scene||e.button!==0||gestureState||liveGesture||!canAdjust())return;
        const p=pos(e,element),state=start(p,e);
        if(!state)return;
        gestureState={...state,id:e.pointerId,start:p,drag:false};
        element.setPointerCapture(e.pointerId);e.preventDefault();
    });
    element.addEventListener('pointermove',e=>{
        const g=gestureState;
        if(!g||g.id!==e.pointerId)return;
        const p=pos(e,element),d=sub(p,g.start);
        if(!g.drag&&norm(d)<3)return;
        const first=!g.drag;g.drag=true;
        move(g,d,first,e);
    });
    const end=(e,cancel)=>{
        const g=gestureState;
        if(!g||g.id!==e.pointerId)return;
        gestureState=null;
        if(element.hasPointerCapture(e.pointerId))element.releasePointerCapture(e.pointerId);
        finish(g,cancel);
    };
    element.addEventListener('pointerup',e=>end(e,false));
    element.addEventListener('pointercancel',e=>end(e,true));
    element.addEventListener('lostpointercapture',e=>end(e,true));
}
interact($('keys'),(_,e)=>{
    const handle=e.target.closest('button.movable');
    if(!handle)return null;
    const f=Number(handle.dataset.frame),i=shotIndex(scene,f),cut=scene.shots[i];
    const keys=controlAt(scene,edits,i).keys,j=keys.findIndex(k=>k.frame===f-cut.start);
    if(j<=0||j===keys.length-1)return null;
    pause();
    return {handle,f,j,startFrame:cut.start,lo:keys[j-1].frame+1,hi:keys[j+1].frame-1};
},(g,d,first)=>{
    if(first){
        go(g.f);selectScope('frame');
        if(g.lo===g.hi){tell('相邻帧都有关键帧，请先移除一个相邻点');return}
        if(!beginGesture())return;
    }
    if(!liveGesture)return;
    const when=clamp(g.f-g.startFrame+Math.round(d[0]*total()/$('ribbon').clientWidth),g.lo,g.hi);
    const ctrl=clone(liveGesture.ctrl);
    ctrl.keys[g.j].frame=when;putControl(ctrl);
    frame=g.startFrame+when;
    g.handle.style.left=100*frame/total()+'%';g.handle.dataset.frame=frame;draw();
},(g,cancel)=>{
    if(!g.drag&&!cancel)go(g.f);
    else{
        endGesture(cancel);drawKeys();draw();
        skipClick=true;setTimeout(()=>skipClick=false,0);
    }
});
const dragHint=document.querySelector('.dragHint'),normalHint=dragHint.textContent;
function pointMode(on){
    placing=on;setOn($('place'),on);screenEl.classList.toggle('placing',on);
    $('placeGuide').hidden=!on;$('aimPin').hidden=true;
    $('place').querySelector('span').textContent=on?'取消点选':'点选构图';
    dragHint.textContent=on?'点画面选择人物位置 · Esc 取消':normalHint;
}
$('place').onclick=()=>{
    if(placing){pointMode(false);return}
    if(!beforeEdit())return;
    pointMode(true);draw();
    if(stage.getBoundingClientRect().bottom<40)stage.scrollIntoView({block:'center'});
};
function pointerAim(p){
    const w=screenEl.clientWidth,h=screenEl.clientHeight;
    const x=p[0]/w,y=p[1]/h,ok=x>=0&&x<=1&&y>=0&&y<=1;
    const pin=$('aimPin');pin.hidden=!ok;
    if(ok){pin.style.left=x*100+'%';pin.style.top=y*100+'%'}
    return ok?[x,y]:null;
}
screenEl.addEventListener('pointermove',e=>{if(placing)pointerAim(pos(e,screenEl))});
screenEl.addEventListener('pointerleave',()=>{$('aimPin').hidden=true});
interact(screenEl,(p,e)=>comparing?null:placing?{point:true,aim:pointerAim(p)}:
    {orbit:e.altKey,w:screenEl.clientWidth,h:screenEl.clientHeight},
    (g,d,first)=>{
        if(g.point){if(placing)g.aim=pointerAim(add(g.start,d));return}
        if(first&&!beginGesture()||!liveGesture)return;
        const row=scene.frames[frame],fx=row.focal_px*sample(liveGesture.ctrl,local()).lens/sample(scene.shots[ix].control,local()).lens;
        const dx=-d[0]/g.w*scene.width/fx,dy=d[1]/g.h*scene.height/fx;
        gesture(k=>angleShift(k,dx,dy,scene.shots[ix].up,g.orbit));
    },(g,cancel)=>{
        if(g.point){
            if(placing&&g.aim&&!cancel){
                const [x,y]=g.aim;
                const range=scope==='frame'?'当前帧':$('tracking').checked?'整镜逐帧':'本镜各关键帧';
                perform(()=>compose(x,subject,y),range+'已对准'+scene.actors[subject].name+'，只调整了镜头方向');
            }
        }else if(g.drag)endGesture(cancel);
        else if(!cancel)play();
    });
screenEl.addEventListener('wheel',e=>{
    if(comparing||!canAdjust()||!e.altKey&&!e.shiftKey)return;
    e.preventDefault();
    const dir=Math.sign(e.deltaY);
    perform(()=>change(k=>e.shiftKey?shift(k,'lens',-dir*2):changeDistance(k,-dir*.1)));
},{passive:false});
const ink=$('ink');
function sketchMode(on){
    sketching=on;setOn($('sketch'),on);
    $('sketch').querySelector('span').textContent=on?'取消手绘':'手绘路径';
    ink.hidden=$('inkTip').hidden=!on;
    if(!on)return;
    $('mapMenu').hidden=true;
    map.follow=false;map.fitMode='free';setOn($('follow'),false);
    inkTrace(ink,[]);
    if(ink.getBoundingClientRect().bottom<64)ink.scrollIntoView({block:'center'});
}
$('sketch').onclick=()=>{
    if(sketching){sketchMode(false);return}
    if(scope!=='all'||!beforeEdit())return;
    if(scene.shots[ix].end-scene.shots[ix].start<=1){tell('单帧镜头没有运动路径');return}
    if($('pair').classList.contains('largeVideo'))enlarge('Video');
    sketchMode(true);
};
$('cancelInk').onclick=()=>sketchMode(false);
interact(ink,p=>sketching?{stroke:[p],scale:map.scale,center:[...map.center],bounds:[...map.size],key:ix}:null,
    (g,d)=>{
        if(!sketching)return;
        const point=add(g.start,d).map((v,i)=>clamp(v,0,g.bounds[i]));
        if(norm(sub(g.stroke.at(-1),point))>=1&&g.stroke.length<4096){
            g.stroke.push(point);inkTrace(ink,g.stroke);
        }
    },(g,cancel)=>{
        if(!sketching)return;
        sketchMode(false);
        if(cancel)return;
        if(ix!==g.key||map.scale!==g.scale||norm(sub(map.center,g.center))>.00001||norm(sub(map.size,g.bounds))>0){
            tell('走位图已改变，请重新画线',true);return;
        }
        perform(()=>{
            const revised=strokeControl(control(),g.stroke.map(p=>map.world(p)),g.scale);
            putControl(revised);
        },'已替换本镜平面路径，保留原控制点的高度、焦距和目标。可撤销');
    });
function mapHit(p,e){
    if(e.shiftKey){
        const target=map.hits.find(h=>h.type==='target');
        if(target&&norm(sub(target.pt,p))<18)return target;
    }
    return map.hit(p);
}
interact($('map'),(p,e)=>{
    const hit=mapHit(p,e);
    if(hit)pause();
    return {hit,center:[...map.center],scale:map.scale};
},(g,d,first)=>{
    const h=g.hit;
    if(!h){map.pan(g.center,d);setOn($('follow'),false);draw();return}
    if(!['target','cam','key'].includes(h.type))return;
    if(first){
        map.follow=false;setOn($('follow'),false);map.fitMode='free';
        if(h.type==='key'){go(h.frame);selectScope('frame')}
        if(!beginGesture())return;
    }
    const part=h.type==='target'?'target':'position';
    gesture(k=>{k[part][0]+=d[0]/g.scale;k[part][1]-=d[1]/g.scale},h.type==='key'?'frame':scope);
},(g,cancel)=>{
    if(g.drag){endGesture(cancel);return}
    if(cancel||!g.hit)return;
    const h=g.hit;
    if(h.type==='shot')go(scene.shots[h.index].start);
    if(h.type==='actor'){chooseActor(h.index);selectTab('adjust');tell('已选中'+scene.actors[h.index].name+'，可在人物构图里调整')}
    if(h.type==='key'){go(h.frame);selectScope('frame');selectTab('path');setMode('live')}
});
$('map').onpointermove=e=>{
    if(!scene||e.buttons)return;
    const hit=mapHit(pos(e,$('map')),e),type=hit?.type;
    $('map').style.cursor=type==='actor'||type==='shot'?'pointer':type?'move':'grab';
    $('mapTip').textContent=({actor:'选择构图人物',key:'拖动关键帧',cam:'拖动机位',target:'拖动取景目标',shot:'切换镜头'})[type]||'拖动调机';
};
$('map').onpointerleave=()=>$('mapTip').textContent='拖动调机';
$('map').addEventListener('wheel',e=>{
    if(!scene)return;
    e.preventDefault();map.zoom(Math.exp(clamp(-e.deltaY*.0018,-.52,.52)),pos(e,$('map')));setOn($('follow'),false);draw();
},{passive:false});
$('layers').onclick=()=>{$('mapMenu').hidden=!$('mapMenu').hidden;setOn($('layers'),!$('mapMenu').hidden)};
document.addEventListener('pointerdown',e=>{
    if(!e.target.closest('#mapMenu,#layers')){$('mapMenu').hidden=true;setOn($('layers'),false)}
});
function fit(mode='action',i=null){
    map.fit(mode,i);setOn($('follow'),false);$('mapMenu').hidden=true;setOn($('layers'),false);draw();
}
$('fit').onclick=()=>fit();$('fitScene').onclick=()=>fit('scene');$('fitShot').onclick=()=>fit('action',ix);
$('plus').onclick=()=>{map.zoom(1.3);setOn($('follow'),false);draw()};
$('minus').onclick=()=>{map.zoom(1/1.3);setOn($('follow'),false);draw()};
$('follow').onclick=()=>{
    if(map.follow)fit();
    else{map.follow=true;setOn($('follow'),true);draw()}
};
$('allCams').onchange=()=>{map.all=$('allCams').checked;draw()};
$('names').onchange=()=>{map.showNames=$('names').checked;draw()};

function noteChange(fn){
    if(!canAdjust()||loading)return;
    const before=clone(edits);fn();agentMessage='';remember(before);
}
function addNote(text){
    if(!canAdjust()||!text.trim()){tell('先输入一条批注');return false}
    if(edits.notes.length>=300){tell('当前版本最多保留 300 条批注',true);return false}
    pause();noteFilter='';
    const id=Array.from(crypto.getRandomValues(new Uint8Array(8)),x=>x.toString(16).padStart(2,'0')).join('');
    noteChange(()=>edits.notes.push({id,shot:ix,frame,text:text.trim(),status:'pending'}));
    selectTab('notes');tell('批注已定位到 '+fmt(frame));return true;
}
$('note').oninput=status;
$('pin').onclick=()=>{if(addNote($('note').value)){$('note').value='';status()}};
$('asNote').onclick=()=>{if(addNote($('command').value)){$('command').value='';$('asNote').hidden=true}};
$('note').onkeydown=e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey))$('pin').click()};
$('agentInfo').onclick=()=>{
    pause();
    const actor=scene.actors[subject]?.name;
    const examples=['机位升高 10 厘米，焦距改为 48 mm','当前帧，横滚 5 度','从这里开始，镜头推近 20 厘米','运镜加快，结尾停稳'];
    if(actor)examples.unshift('直接推到'+actor+'的特写','把'+actor+'放在画面左三分之一');
    if(processor.gpt())examples.unshift('改成环绕运镜，两个人都留在画面里','让这个镜头更有压迫感');
    const nodes=[E('p','',processor.gpt()?'GPT 可以根据画面构图和镜头时长选择参数。点击示例可填入批注。':
        processor.info()?.model?'已启用本地口语识别。复杂运镜请尽量写清楚人物和角度。':'离线指令无需模型。点击示例可填入批注。'),
        ...examples.map(t=>button(t,()=>{close();$('note').value+=($('note').value.trim()?'，':'')+t;$('note').focus();status()},'whole')),
        E('p','hint','按镜头添加多条批注，再点一次批量试拍。默认修改整镜，时间码标记审片位置。「当前帧」修改当前关键帧，前后会插值。'),
        E('p','hint','只执行相机动作。冲突、穿模和无法理解的要求会留在待处理。机位与批注一起撤销。已处理可核对后确认，重新执行会基于现有机位继续修改。'),
        E('p','hint',processor.gpt()?'点 GPT 批量试拍后，通过本机已登录的 Codex 发起一次独立请求，使用相应额度。发送本批意见、角色名、镜头摘要、帧位和取景参数，不附视频、图片、工程或聊天记录。':'本地批注不会交给 GPT，未识别的意见可改写或切换模式再试。')];
    modal('批注示例 · '+processor.title(),nodes,[button('关闭',close)]);
};
function reviseNote(n){
    pause();
    const field=E('textarea');field.value=n.text;field.maxLength=1000;field.setAttribute('aria-label','编辑批注');
    modal('编辑批注 · '+titleOf(n.shot)+' · '+fmt(n.frame),[field,E('p','hint','保留标记位置。保存后回到待处理。')],
        [button('取消',close),button('保存',()=>{
            if(!field.value.trim()){field.focus();return}
            close();noteFilter='';
            // An acknowledgement may have replaced note objects while the dialog was open.
            const current=edits.notes.find(item=>item.id===n.id);
            const revised={...n,text:field.value.trim(),status:'pending'};delete revised.result;
            if(json(current)===json(revised)){status();return}
            if(json(current)!==json(n)){
                const pending=JSON.parse(saved);
                pending.notes=pending.notes.filter(item=>item.id!==n.id);pending.notes.push(n);
                saved=json(pending);
            }
            noteChange(()=>{
                if(current)edits.notes[edits.notes.indexOf(current)]=revised;
                else edits.notes.push(revised);
            });
        },'primary')]);
    field.focus();field.select();
}
function reopen(n){
    pause();
    modal('重新处理这条批注？',[E('p','',n.text),E('p','hint','下次批量试拍将基于当前机位再次调整。若想取消上一次调整，请先撤销。')],
        [button('取消',close),button('转为待处理',()=>{close();noteFilter='';noteChange(()=>{
                const current=edits.notes.find(item=>item.id===n.id);
                if(current&&json(current)===json(n)){current.status='pending';delete current.result}
                else tell('这条批注刚有更新，请核对后重试',true);
            })},'primary')]);
}
all('[data-filter]').forEach(b=>b.onclick=()=>{noteFilter=noteFilter===b.dataset.filter?'':b.dataset.filter;buildNotes()});
$('allNotes').onclick=()=>{noteFilter='';buildNotes()};
$('acceptAll').onclick=()=>noteChange(()=>{for(const n of edits.notes)if(noteState(n)==='applied')n.status='confirmed'});
function buildNotes(){
    const box=$('notes');box.replaceChildren();
    const labels={pending:'待处理',applied:'已处理',confirmed:'已确认'};
    for(const b of all('[data-filter]'))b.querySelector('b').textContent=countNotes(b.dataset.filter);
    setButtons('filter',noteFilter);setOn($('allNotes'),!noteFilter);
    $('allNotes').textContent='全部镜头 · '+edits.notes.length;
    $('acceptAll').hidden=!countNotes('applied');
    edits.notes.forEach((n,i)=>{
        const state=noteState(n);
        if(noteFilter&&state!==noteFilter)return;
        const el=E('div','note'),head=E('div','groupTitle'),foot=E('div','noteFoot');
        el.dataset.state=state;
        const del=button('',()=>noteChange(()=>edits.notes.splice(i,1)),'icon','x');
        del.title='删除这条记录，保留机位';del.setAttribute('aria-label','删除批注');
        head.append(button(pad(n.shot+1)+'  ·  '+fmt(n.frame),()=>go(n.frame),'plain','note'),E('span','spacer'),
                    E('span','noteState '+state,labels[state]),del);
        el.append(head,E('p','',n.text));
        if(n.result)el.append(E('p','outcome'+(state==='pending'?' issue':''),n.result));
        if(state==='pending')foot.append(button('编辑',()=>reviseNote(n),'edit'));
        else foot.append(button('重新处理',()=>reopen(n),'again'));
        foot.append(E('span','spacer'));
        if(state!=='confirmed'){
            const accept=button(state==='pending'?'已手动处理':'确认',()=>noteChange(()=>{n.status='confirmed';
                if(state==='pending')n.result='已手动处理';}),'accept');
            accept.title='标记为已确认，批量试拍会跳过这条批注';foot.append(accept);
        }else foot.append(button('定位',()=>go(n.frame),'accept'));
        el.append(foot);box.append(el);
    });
    if(!box.children.length)box.append(E('p','hint emptyNotes',noteFilter?'没有'+labels[noteFilter]+'的批注':'播放到需要调整的画面，添加第一条批注。'));
}
function exportEdits(){
    const data={schema:'timeaigc-director-notes/v1',title:scene.title,series:scene.series,
        version:scene.version,clip:scene.clip,fps:scene.fps,shots:scene.shots.map(s=>({id:s.id,start:s.start,endExclusive:s.end})),edits};
    const a=E('a'),url=URL.createObjectURL(new Blob([json(data,null,2)],{type:'application/json'}));
    a.href=url;a.download=scene.clip+'-'+versionName(scene.version)+'-director.json';a.click();
    setTimeout(()=>URL.revokeObjectURL(url),10000);
}
$('exportEdits').onclick=exportEdits;
$('handoff').onclick=async()=>{
    pause();
    if($('note').value.trim()){tell('先添加或清空输入框里的批注',true);return}
    if(!edits.notes.length&&!dirty()){tell('请先添加批注或调整机位');return}
    try{
        await flush();
        const field=E('textarea');
        field.readOnly=true;field.setAttribute('aria-label','给本地 Agent 的修改请求');
        field.value='请只读取本次试用的 '+index.skill+' ，查看「'+scene.title+'」'+versionName(scene.version)+
            ' 的导演台草稿。当前定位在镜头 '+scene.shots[ix].id+' 的 '+fmt(frame)+'（全片第 '+(frame+1)+' 帧）。\n草稿文件 '+scene.draftPath+'\n原预演目录 '+scene.path+
            '\n核对逐镜相机改动和带帧号的批注，先告诉我哪些已应用、哪些还需要处理。保留原版，不提交付费生成。';
        const copy=async()=>{
            field.focus();field.select();
            try{await navigator.clipboard.writeText(field.value);close();tell('已复制，可粘贴给本地 Agent')}
            catch{field.focus();field.select()}
        };
        modal('交给本地 Agent',[E('p','','复制到对话即可。导演台不会自动发送你的文件或意见。'),field],
            [button('关闭',close),button('复制请求',copy,'primary')]);
        field.focus();field.select();
    }catch(e){message('请先保存草稿',e.message)}
};
function link(text,url,download){
    const a=E('a','file',text);
    a.prepend(icon('download'));a.href=url;
    a.download=download;return a;
}
function frameLink(){
    const current=new URL(location.href);
    const view=comparing&&scene.parent&&mode==='clean'?'compare':mode;
    current.hash=new URLSearchParams({clip:scene.series,v:scene.version,f:frame,view,tab,...(mode==='trial'?{take:trialData.key}:{})}).toString();
    return current.href;
}
async function copyFrame(){
    const url=frameLink();
    try{
        await navigator.clipboard.writeText(url);close();tell('已复制当前帧的本机链接，仅本次服务有效');
    }catch{
        const field=E('textarea');field.value=url;field.readOnly=true;
        field.setAttribute('aria-label','当前帧的本机链接');
        modal('定位到当前帧',[E('p','','复制后只在自己电脑上使用。停止服务后链接失效，请勿转发。'),field],
            [button('完成',close)]);
        field.focus();field.select();
    }
}
function showFiles(){
    pause();
    const media=where('media'),name=scene.clip+'-'+versionName(scene.version)+'-';
    const nodes=[];
    if(hasTrial()){
        nodes.push(link('修改预览 MP4 · 仅供本机审片',trialURL()+'.mp4',name+'试拍-仅审片.mp4'),
            E('p','hint','重算 '+trialData.rendered+' 帧，复用 '+(trialData.count-trialData.rendered)+' 帧。修改预览仅供审片。'));
    }
    nodes.push(E('h3','','正式版本 · '+versionName(scene.version)+' · '+engine[scene.backend]),
        E('p','hint',dirty()?'以下文件保留正式版本的画面，不含本次草稿调整。':'已保存的正式版本和逐镜文件。'));
    for(const [title,file] of [['观看版 · 含镜头说明与对白','review.mp4'],['干净版 · 生成参考','clean.mp4'],
        ['完整提示词','generation-prompt.txt'],['干净视频白名单 · 仅限本机核验','upload-list.json'],['Blender 预演工程','previs.blend']]){
        nodes.push(link(title,media+file,name+file));
    }
    nodes.push(button('复制当前帧链接 · 仅本机本次会话可用，请勿转发',copyFrame,'whole'),
        E('h3','','本机完整交付目录'),E('code','',scene.path),E('h3','','有修改时自动保存到'),E('code','',scene.draftPath),
        E('p','hint','批注面板可选择 GPT 或本地处理。修改预览和正式交付在本机渲染，不会提交即梦。'));
    modal('文件与导出',nodes,[button('导出修改 JSON',exportEdits,'sub','download'),
        button('全部单镜 ZIP',()=>{close();split(true)},'sub','film'),
        button('导出当前镜',()=>{close();split()},'primary','cut')]);
}
$('files').onclick=showFiles;
function sleep(ms){return new Promise(resolve=>setTimeout(resolve,ms))}
async function preview(action){
    if(activeJob||submitting||loading||!scene)return;
    pause();
    if(action==='trial'&&hasTrial())return;
    if(action==='agent'&&$('note').value.trim()){
        if(!addNote($('note').value))return;
        $('note').value='';
    }
    if(action==='agent'&&!countNotes('pending'))return;
    if(action==='trial'&& !dirty())return;
    const settings=action==='agent'?processor.payload():{};
    if(!settings)return;
    submitting=true;status();
    try{
        await flush();
        const job=await get('api/'+action,{...body(),...settings});
        submitting=false;
        await monitor(job);
    }catch(e){if(action==='agent')processor.refresh();message(action==='trial'?'未应用修改':'未开始批量试拍',e.message)}
    finally{submitting=false;status()}
}
$('runAgent').onclick=()=>preview('agent');
$('trial').onclick=()=>preview('trial');
async function applyPreview(job,start){
    if(job.series!==scene.series||job.version!==scene.version)throw Error('已切换片段，请重新载入修改预览');
    let next;
    do{
        while(liveGesture||sketching||$('popup').open)await sleep(50);
        await flush();
        next=await get(where()+'sync');
    }while(liveGesture||sketching||saving||$('popup').open||saved!==json(edits));
    // Only a batch started on this page belongs in this page's undo history.
    // If a completed item changed again, never undo the later edit with it.
    const owned=job.applied&&!start.observing?clone(job.applied):null;
    if(owned){
        for(const kind of ['shots','notes']){
            for(const [key,pair] of Object.entries(owned[kind])){
                const value=kind==='shots'?next.draft.edits.shots[key]:next.draft.edits.notes.find(n=>n.id===key);
                if(json(value??null)!==json(pair[1]))delete owned[kind][key];
            }
        }
    }
    const keep=start.observing||start.edit!==editing||start.frame!==frame||start.tab!==tab||
        playing||$('command').value.trim()||$('note').value.trim()||next.conflicts.length>0;
    const batch=job.batch;
    adopt(next,JSON.parse(saved),{batchUndo:owned,quiet:true});
    const ready=job.trial&&hasTrial()&&trialData.key===job.trial.key;
    if(batch){
        if(!keep){
            noteFilter='';frame=clamp(batch.focus,0,total()-1);
            ix=shotIndex(scene,frame);lastCut=-1;lastControl=null;
            if(batch.subject>=0&&scene.actors[batch.subject]){
                subject=batch.subject;$('subject').value=subject;
            }
        }
        agentMessage=(batch.processor==='gpt'?'GPT ':'本地')+'处理 '+batch.applied+' 条'+(batch.merged?'，合并 '+batch.merged+' 条重复意见':'')+
            (batch.model?'，模型识别 '+batch.model+' 条':'')+(batch.pending?'，'+batch.pending+' 条待处理':'')+'。';
        if(batch.detail&&batch.pending)agentMessage+=batch.detail;
    }else agentMessage='';
    const summary=ready?'重算 '+trialData.rendered+' 帧，复用 '+(trialData.count-trialData.rendered)+' 帧 · '+job.seconds+' 秒':'';
    if(summary)agentMessage+=summary;
    if(!ready&&batch?.pending&&!keep)noteFilter='pending';
    buildNotes();drawKeys();
    if(batch&&!keep)selectTab('notes');
    if(ready){
        if(!keep)setMode('trial',true);
        else draw();
        tell((keep?'已合并，可切到「修改预览」 · ':'已应用到预览 · ')+summary+(batch?.pending?' · '+batch.pending+' 条待处理':''),false,5200);
    }else{
        draw();
        const reason=job.warning||(job.trial?'机位又有变化，已保留草稿，请再点「应用修改」':'没有可安全应用的修改，请查看待处理原因');
        tell(reason,!!job.warning,6500);
    }
    if(!keep&&batch?.pending&&batch.applied===0)$('noteFilters').scrollIntoView({block:'nearest'});
}
function offerSetup(job){
    const manual=job.action==='trial',name=engine[job.backend]||'预演';
    const action=manual?'配置并应用':'仅配置环境';
    const retry=async()=>{
        close();
        if(activeJob||submitting||!scene)return;
        if(scene.series!==job.series||scene.version!==job.version||rev!==job.rev||saved!==json(edits)){
            message('草稿已变化','请核对最新机位，再重新操作。');return;
        }
        submitting=true;status();
        try{
            const repair=await get('api/setup',{...body(),failed:job.id,consent:true});
            submitting=false;
            await monitor(repair);
        }catch(e){message('未开始配置',e.message)}
        finally{submitting=false;status()}
    };
    modal('需要配置 '+name+' 环境',[
        E('p','','本机缺少可用的渲染组件。原片、调机草稿和批注都已保留。'),
        E('p','hint','仅向本机预演缓存补齐 '+name+' 所需依赖，可能需要联网下载。不会上传工程或下载语言模型。'),
        E('p','hint',manual?'配置成功后自动将当前调机应用到预览，不生成正式版。':'配置后请自行重新提交，系统不会自动执行批注或正式交付。')
    ],[button('取消',close),button(action,retry,'primary')]);
}
async function monitor(job,observing=false){
    const start={edit:editing,frame,tab,observing};
    activeJob=job;$('job').hidden=false;status();
    const id=job.id;
    try{
        let tries=0;
        while(job.state==='busy'){
            $('jobTitle').textContent=job.action==='agent'?(job.processor==='gpt'?'GPT ':'本地')+'批量试拍':
                job.action==='trial'?(job.setupOnce?'配置并应用修改':'正在应用修改'):job.action==='setup'?'配置渲染环境':
                job.action==='render'?'正在正式交付':job.action==='all'?'正在导出全部镜头':'正在导出单镜';
            $('jobText').textContent=job.stage;$('elapsed').textContent=(job.seconds||0)+' s';
            await sleep(['agent','trial'].includes(job.action)?190:650);
            try{job=await get('api/jobs/'+id);tries=0}
            catch(e){if(++tries>=5)throw e;else await sleep(850)}
        }
        if(job.state!=='ready'){
            if(job.setupRequired&&!observing){offerSetup(job);return}
            if(job.setupRequired){tell('需要配置渲染环境，已保留原片和草稿',true);return}
            if(/--setup\b|MODULE_NOT_FOUND/.test(job.error||'')){
                throw Error(engine[job.backend]+' 渲染组件尚未就绪。请让 Agent 检查本机预演环境和下载权限，修复后可继续使用已保存的草稿。');
            }
            if(job.setupOnce&&job.action==='setup')throw Error('配置未完成。请检查网络和缓存目录后重试。'+(job.error||''));
            throw Error(job.error||'任务未完成');
        }
        if(job.action==='setup')tell('环境已就绪，可重新执行刚才的操作',false,5200);
        else if(job.action==='trial'||job.action==='agent')await applyPreview(job,start);
        else if(job.action==='render'){
            const current=frame;
            index=await get('api/index');
            activeJob=null;
            if(job.series===scene.series && job.version===scene.version){
                const parent=await get(where()+'sync');
                if(Object.keys(parent.draft.edits.shots).length||parent.conflicts.length){
                    selectProject(scene.series);adopt(parent,JSON.parse(saved),{quiet:true});
                    if(dirty())setMode('live');
                    tell(versionName(job.output)+' 已另存。交付期间有新修改，继续编辑 '+versionName(scene.version)+' 草稿',false,8100);
                    return;
                }
            }
            await loadScene(job.series,job.output,current);
            if(scene.series===job.series&&scene.version===job.output){
                tell(versionName(job.output)+' 已生成 · '+job.seconds+' 秒。点击同帧对比，复核原版与新版',false,6600);
            }
        }else if(job.action==='all'){
            modal('全部镜头已导出',[E('p','','每镜一条干净画面 MP4，另附镜号和原始帧范围。仅供本地审片。'),E('code','',job.path),
                link('下载全部单镜 · ZIP',where('media',job.version,job.series)+'all-shots.zip',job.clip+'-shots.zip')],[button('完成',close)]);
        }else{
            const file=where('media',job.version,job.series)+'shot-'+job.shot+'.mp4';
            modal('单镜已导出',[E('p','','仅导出已渲染的干净画面，供本地审片使用。'),E('code','',job.path),
                link('下载镜头 '+pad(job.shot+1)+' · MP4',file,job.clip+'-shot-'+pad(job.shot+1)+'.mp4')],[button('完成',close)]);
        }
    }catch(err){message(job.action==='trial'?'未应用修改 · 草稿已保留':'任务未完成 · 原版已保留',err.message)}
    finally{
        activeJob=null;$('job').hidden=true;status();
        if(conflicts.length)notifyConflict();
        if(location.hash&&!$('popup').open)followLink().catch(e=>tell(e.message,true));
    }
}
async function render(){
    if(!scene||activeJob||!dirty())return;
    pause();
    if($('note').value.trim()||$('command').value.trim()){
        message('还有未提交的内容','请先应用指令、保存批注或清空输入框。');return;
    }
    try{
        await flush();
        const request=body(),submitted=json(edits);
        const checked=await get('api/check',request);
        if(submitted!==json(edits)||json(request)!==json(body()))throw Error('核对期间草稿有变化，请重新生成');
        const ids=Object.keys(edits.shots).map(i=>titleOf(Number(i))).join('、');
        const nodes=[E('p','',ids),E('p','','相机路径已通过几何检查。将使用 '+engine[scene.backend]+' 在本机重渲整个片段，原版保留。'),
            E('p','hint',total()+' 帧 · '+scene.width+' × '+scene.height+' · '+scene.fps+' fps。完成后可逐帧对照。不会调用即梦。')];
        if(checked.hints?.length){
            nodes.push(E('p','error','部分镜头可能突然加速。点击提示可回到对应帧检查，也可以保留有意的快移。'));
            for(const hint of checked.hints){
                nodes.push(button('镜头 '+pad(hint.shot+1)+' · '+fmt(hint.frame)+' · '+hint.issue,()=>{
                    close();go(hint.frame);selectTab('path');selectScope('frame');setMode('live');
                },'whole'));
            }
        }
        if(countNotes('pending'))nodes.push(E('p','error','还有 '+countNotes('pending')+' 条待处理批注。正式交付只使用已应用的相机参数。'));
        modal('正式交付 · 修改 '+checked.shots+' 镜',nodes,[button('返回调整',close),button('开始生成',async()=>{
            close();
            try{
                if(submitted!==json(edits)||json(request)!==json(body()))throw Error('草稿已更新，请重新核对');
                await monitor(await get('api/render',request));
            }
            catch(e){message('无法启动重渲',e.message)}
        },'primary','render')]);
    }catch(e){message('请先检查相机与工程',e.message)}
}
$('render').onclick=render;
async function split(every=false){
    pause();
    if(activeJob)return;
    const current=ix;
    const run=async()=>{
        close();
        try{await monitor(await get(every?'api/all':'api/split',{...body(),shot:current}))}
        catch(e){message('单镜未导出',e.message)}
    };
    if(every?dirty():edits.shots[current])modal('还有未生成的调整',[E('p','','单镜导出使用 '+versionName(scene.version)+' 的已渲染画面。要导出调机后的结果，请先点「正式交付」。')],
        [button('取消',close),button('导出已渲染版本',run,'primary')]);
    else await run();
}
$('cut').onclick=()=>split();

function draw(){
    if(!scene||loading||stopped)return;
    ix=shotIndex(scene,frame);
    if(!playing)bookmarkFrame();
    const shot=scene.shots[ix],showLive=mode==='live',visible=(showLive||mode==='trial')?edits:empty;
    if(ix!==lastCut){
        $('counter').textContent=pad(ix+1)+' / '+pad(scene.shots.length);
        const sourceText=visible===edits&&edits.shots[ix]||scene.changed?.includes(ix);
        $('summary').textContent=(sourceText?'原分镜 · ':'')+shot.summary;$('line').textContent=shot.dialogue;
        $('captionBody').title=shot.source;
        $('selId').textContent=pad(ix+1)+'  ·  '+shot.id;$('selId').title=titleOf(ix);
        $('shotDuration').textContent=duration(shot);
        $('prevShot').disabled=ix===0;$('nextShot').disabled=ix===scene.shots.length-1;
        $('reset').disabled=!canAdjust()||!edits.shots[ix];
        $('modified').hidden=!edits.shots[ix];
        lastCut=ix;
    }
    if(control()!==lastControl){
        if(tab==='path'&&!liveGesture)buildPoints();
        if(!liveGesture)lastControl=control();
    }
    const v=viewAt(scene,visible,ix,frame);
    stage.classList.toggle('working',playing||comparing||!!liveGesture);
    boundedVideo();
    movie.hidden=showLive||stills;$('stills').hidden=showLive||!stills;
    if(!showLive&&stills)fallbackFrame();
    const actual=finder.show(showLive?v:null);
    const badge=$('viewBadge');
    badge.classList.toggle('preview',mode==='trial');
    const label=mode==='trial'?'修改预览 · 仅审片':showLive?(actual?(scene.backend==='blender'?'实时构图 · 光影以 Blender 为准':dirty()?'实时取景 · 草稿':'实时取景'):finder.message==='正在读取模型'?'读取模型中 · 示意':'简模示意 · 草稿'):
        edits.shots[ix]?'已渲染版 · 调整未合入':stills?'原帧序列':'';
    badge.textContent=label;badge.hidden=!label||comparing;
    badge.title=finder.message||'';
    $('grid').hidden=!$('guides').classList.contains('on')||mode==='review';
    $('guides').disabled=mode==='review';
    compareDisplay();
    $('timeNow').textContent=fmt(frame);
    $('timeNow').title='第 '+(frame+1)+' 帧 / '+total()+' · 零基帧号 '+frame;
    $('noteLocation').textContent=pad(ix+1)+' · '+fmt(frame);
    $('resolution').textContent=scene.width+' × '+(mode==='review'?scene.reviewHeight:scene.height)+'  ·  '+scene.fps+' FPS';
    $('heightData').textContent=v.position[2].toFixed(2)+' m';
    $('lensData').textContent=(+v.lens.toFixed(1))+' mm';
    $('prev').disabled=frame===0;$('next').disabled=frame===total()-1;
    $('needle').style.left=frame/total()*100+'%';
    $('clips').querySelectorAll('button').forEach((el,i)=>{
        el.classList.toggle('current',ix===i);el.classList.toggle('dirty',!!edits.shots[i]);
    });
    all('#keys button').forEach(el=>el.classList.toggle('selected',frame===Number(el.dataset.frame)));
    if(!scrub){
        const scroll=$('ribbonScroll'),x=$('ribbon').clientWidth*frame/total();
        if(x-scroll.scrollLeft<0 || x-scroll.scrollLeft>scroll.clientWidth-10)scroll.scrollLeft=Math.max(0,x-scroll.clientWidth*.22);
    }
    if(scene.actors.length){
        $('actorDot').style.background=actorHue(scene.actors[subject]);
        const point=subjectScreen(scene,v,subject),inView=point?.inFrame;
        if(placing){
            const pin=$('actorPin');pin.hidden=!inView;
            if(inView){
                pin.style.setProperty('--pin',actorHue(scene.actors[subject]));
                pin.style.left=point.x*100+'%';pin.style.top=point.y*100+'%';
            }
        }
        $('inFrame').textContent=inView?'主体在画内':'主体点在画外';
        $('inFrame').title='检测角色身高 85% 处的投影，遮挡需查看画面确认';
        $('inFrame').classList.toggle('off',!inView);
    }
    map.draw(visible,ix,frame,v,subject);
    reflectControls();
}
const sizeWatcher=new ResizeObserver(()=>{
    if(!scene||loading||stopped)return;
    fitScreen();draw();
});
sizeWatcher.observe(stage);sizeWatcher.observe($('map'));
let rezTimer;
window.addEventListener('resize',()=>{
    clearTimeout(rezTimer);
    rezTimer=setTimeout(()=>{if(scene&&!loading&&!stopped){buildRibbon();fitScreen();draw()}},145);
});
async function stop(){
    if(activeJob){tell('任务完成后可关闭服务');return}
    try{
        if($('note').value.trim()||$('command').value.trim())throw Error('请先保存输入框内的内容，再关闭服务');
        pause();await flush();await get('api/stop',{});
        stopped=true;close();$('desk').hidden=true;$('mast').hidden=true;
        $('loading').hidden=false;$('loading').replaceChildren(E('strong','','导演台已关闭，已保存的版本与草稿仍在本机。'),
            E('p','','重新打开时，请让 Agent 启动本片段的导演台。'));
    }catch(e){message('关闭未完成',e.message)}
}
$('help').onclick=()=>{
    pause();
    modal('使用导演台',[
        E('h3','','看分镜'),E('p','','点缩略图跳到镜头起点，拖动时间尺逐帧定位。单镜循环只播放当前镜头。干净版和观看版来自已渲染视频。'),
        E('h3','','同时修改'),E('p','','Agent 在调机时可以继续改其他镜头。保存后会自动合并，停下播放可在当前页看到更新。同镜存在不同方案时点「待选择」，两份都留在工程中。'),
        E('h3','','调机位与构图'),E('p','','先选人物，按“点选构图”，再点监看画面选定人物的位置。圆环标在人物高度的 85% 处。整镜调整各关键帧，逐帧跟随会持续锁定人物。也可拖动画面构图，按住 Alt 拖动可绕目标转机。Alt 加滚轮推拉，Shift 加滚轮调焦距。整镜影响这一个镜头，当前帧会自动加入关键帧。'),
        E('h3','','在 90° 地图上走位'),E('p','','拖橙色机位、青色目标或路径圆点。两点重叠时按 Shift 拖动目标。空白处拖动画布，滚轮缩放。点击人物选择构图对象，点击其他机号切镜。选择路径里的“手绘路径”，按住画出本镜的平面路线，松开预览。原关键帧保留其高度、目标和焦距。可撤销，也可拖动时间线下的内部关键帧改变经过时间。'),
        E('h3','','应用与对比'),E('p','','实时取景可直接调机。点「应用修改」只更新改动过的画面，完成后在「修改预览」播放，按 B 键同帧对比。「已应用」表示预览与草稿一致。「正式交付」才另存完整版本。'),
        E('h3','','批注与 Agent'),E('p','','默认选择 GPT，自由描述运镜意图。也可选本地轻量，免下载使用指令或自行下载口语模型。批量试拍仅处理待处理项，核对后可确认，撤销可还原整批调整。'),
        E('code','','空格 播放    ← → 逐帧    ↑ ↓ 切镜\nK 关键帧     L 单镜循环   G 三分线\nW S 推拉    A D 横移     Q E 升降\nF 放大监看   B 对比       Ctrl / ⌘ Z 撤销'),
        E('p','hint','服务仅在本机运行。关闭页面后可在服务有效期内重新打开。停止服务后需重新启动。')],
        [button('停止本地服务',()=>modal('关闭当前导演台？',[E('p','','会断开本机使用这个地址的全部窗口。已保存的版本与草稿保留。')],
            [button('返回',close),button('保存并停止',stop,'sub danger')]),'plain danger'),button('知道了',close,'primary')]);
};
document.addEventListener('keydown',e=>{
    if(!scene||loading||stopped||$('popup').open||e.isComposing||e.target.closest('input, textarea, select,[contenteditable]'))return;
    const key=e.key.toLowerCase();
    if(key==='escape'){
        if(placing)pointMode(false);
        else if(sketching)sketchMode(false);
        else if(liveGesture)endGesture(true);
        else if(comparing){comparing=false;draw()}
        else if($('pair').classList.contains('largeVideo'))enlarge('Video');
        else if($('pair').classList.contains('largeMap'))enlarge('Map');
        else $('mapMenu').hidden=true;
        return;
    }
    if(liveGesture)return;
    if(e.metaKey||e.ctrlKey){
        if(key==='z'||key==='y'){e.preventDefault();$(e.shiftKey||key==='y'?'redo':'undo').click()}
        return;
    }
    if(e.altKey)return;
    if(['w','a','s','d','q','e'].includes(key)&&!e.repeat){
        e.preventDefault();
        const amount=(e.shiftKey ? .5 : .1)*('asq'.includes(key)?-1:1);
        perform(()=>change(k=>{
            if(key==='w'||key==='s')changeDistance(k,amount);
            else if(key==='e'||key==='q')k.position[2]+=amount;
            else{
                const r=basis(k,scene.shots[ix].up).r;
                const d=scale(unit([r[0],r[1],0]),amount);
                k.position=add(k.position,d);k.target=add(k.target,d);
            }
        }));
        return;
    }
    const actions={' ':'play',arrowright:'next',arrowleft:'prev',arrowup:'prevShot',arrowdown:'nextShot',
        l:'loop',g:'guides',b:'compare',f:'bigVideo',k:'key','?':'help'};
    if(actions[key]){e.preventDefault();$(actions[key]).click()}
});
async function followLink(){
    if(!location.hash||loading||activeJob||stopped)return false;
    const params=new URLSearchParams(location.hash.slice(1));
    const id=params.get('clip'),v=Number(params.get('v')),f=Number(params.get('f'));
    let g=index.clips.find(c=>c.id===id);
    if(g&&scene&&!g.versions.some(t=>t.version===v)){
        index=await get('api/index');g=index.clips.find(c=>c.id===id);
    }
    if(!g||!g.versions.some(t=>t.version===v)||!Number.isSafeInteger(f)||f<0)return false;
    // Navigation is read-only. Never import edits or a command from an address.
    if(scene?.series===id&&scene.version===v)go(f);
    else await loadScene(id,v,f);
    if(scene?.series!==id||scene.version!==v)return false;
    const view=params.get('view');
    if(view==='compare'&&scene.parent){setMode('clean');comparing=true;draw()}
    else if(view==='trial'&&hasTrial()){
        if(!params.has('take')||params.get('take')===trialData.key)setMode('trial');
        else tell('这条链接指向旧预览，已载入最新版本');
    }else if(['review','clean','live'].includes(view))setMode(view);
    if(['notes','path','adjust'].includes(params.get('tab')))selectTab(params.get('tab'));
    if(f>=total())tell('定位超出片长，已停在末帧');
    // On a story jump, leave room to see the selected cut and the surrounding action.
    requestAnimationFrame(()=>{
        if(scene?.series!==id||scene.version!==v||frame!==Math.min(f,total()-1)||scrub)return;
        const scroll=$('ribbonScroll');
        scroll.scrollLeft=Math.max(0,$('ribbon').clientWidth*frame/total()-scroll.clientWidth*.34);
    });
    try{history.replaceState(null,'',location.pathname)}catch{}
    return true;
}
window.addEventListener('hashchange',()=>{if(index)followLink().catch(e=>tell(e.message,true))});
async function init(){
    index=await get('api/index');
    processor.receive(index.agent);
    const active=index.active;
    if(!await followLink()){
        const g=index.clips.find(c=>c.id===(bookmark.active||active?.series))||index.clips[0];
        await resume(g);
    }
    if(active&&active.series===scene.series&&active.version===scene.version)monitor(active,true);
}
init().catch(e=>{
    $('loading').hidden=false;
    $('loading').replaceChildren(E('strong','','无法载入导演台'),E('p','',e.message),button('重新载入',()=>location.reload()));
});
