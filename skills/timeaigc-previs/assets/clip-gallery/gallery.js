'use strict';
const $=id=>document.getElementById(id);
const E=(tag,cls,txt)=>{const el=document.createElement(tag);if(cls)el.className=cls;if(txt!=null)el.textContent=txt;return el};
const icon=id=>{
    const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg'),use=document.createElementNS(ns,'use');
    use.setAttribute('href','#'+id);svg.setAttribute('aria-hidden','true');svg.append(use);return svg;
};
const pad=n=>String(n).padStart(2,'0');
const clock=s=>pad(Math.floor(s/60))+':'+pad(Math.floor(s%60));
const no=r=>r.no==null?r.clip:pad(r.no);
const engine={three:'Three.js',blender:'Blender',cpp:'C++',legacy:'历史预演'};
const source=t=>t.source_version?'原片 '+t.source_version:'历史原片';
const movie=$('movie'),dialog=$('player');
let data,tab='ready',hits=null,epoch=0,searchTimer,toastTimer,opening=false,watching=false;
const picked=new Map();
const filters=[
    ['ready','已预演',c=>!c.partial&&!!c.takes.length],
    ['planned','待预演',c=>!c.partial&&!c.takes.length],
    ['partial','局部试验',c=>!!c.partial],
    ['all','全部',()=>true]
];
function button(label,fn,cls=''){
    const b=E('button',cls,label);b.type='button';b.onclick=fn;return b;
}
function tell(message){
    clearTimeout(toastTimer);
    const target=dialog.open?$('movieError'):$('toast');
    target.hidden=false;target.textContent=message;
    toastTimer=setTimeout(()=>target.hidden=true,5100);
}
function notice(message){$('notice').textContent=message;$('notice').hidden=!message}
async function api(name,body){
    const res=await fetch('api/'+name,body?{method:'POST',headers:{'Content-Type':'application/json','X-Director':'1'},body:JSON.stringify(body)}:{});
    const result=await res.json();
    if(!res.ok)throw Error(result.error||'请求失败');
    return result;
}
function disconnected(){
    $('connection').textContent='未连接';$('connection').classList.add('off');
    notice('目录服务已关闭。请直接对 Agent 说“重新打开'+(data?'《'+data.name+'》':'项目')+'的片段目录”。');
    if(!data)$('summary').textContent='暂时无法读取工程';
}
function shot(t,frame){return t.shots.find(s=>s.start<=frame&&frame<s.end)}
function choices(row){
    const options=[];
    const takes=[...row.takes].sort((a,b)=>Number(b.editable)-Number(a.editable)||Number(b.active)-Number(a.active));
    for(const t of takes){
        if(t.editable){
            const dup=takes.filter(v=>v.backend===t.backend&&v.editable).length>1;
            for(const v of [...t.versions].reverse()){
                const label=engine[t.backend]+' · V'+pad(v.version)+(dup?' · '+t.key.slice(-5):'');
                options.push({t,v,n:v.version,label,id:t.key+'/'+v.version});
            }
        }else options.push({t,n:0,label:source(t)+(t.active?'':' · 历史'),id:t.key+'/0'});
    }
    return options;
}
function media(o){return 'media/'+o.id+'/clean.mp4'}
async function enter(o,frame,btn){
    if(opening)return;
    opening=true;movie.pause();
    const label=[...btn.childNodes];btn.disabled=true;btn.textContent='正在打开…';
    try{
        const {url}=await api('open',{key:o.t.key,version:o.n,frame});
        if(!/^http:\/\/127\.0\.0\.1:\d{1,5}\/[\w-]{32}\/#clip=[a-f0-9]{16}&/.test(url))throw Error('导演台入口无效');
        location.assign(url);
    }catch(e){tell(e.message);if(e instanceof TypeError)disconnected()}
    finally{btn.disabled=false;btn.replaceChildren(...label);opening=false}
}
function watch(row,o,frame,play=true){
    const t=o.t;
    $('watchTitle').textContent=no(row)+' · '+row.title+'  /  '+o.label;
    $('movieError').hidden=true;
    $('editHere').hidden=!t.editable;
    const pos=()=>Math.max(0,Math.min(Math.round(t.duration*t.fps)-1,Math.floor(movie.currentTime*t.fps+.001)));
    $('editHere').onclick=e=>enter(o,pos(),e.currentTarget);
    const update=()=>{
        const f=pos(),s=shot(t,f);
        $('at').textContent=(s?s.id+'  ·  ':'')+clock(f/t.fps)+' / '+clock(t.duration)+(t.editable?'  ·  正式画面，草稿在导演台查看':'  ·  仅观看');
    };
    watching=true;movie.pause();
    movie.ontimeupdate=update;movie.onseeked=update;
    movie.onerror=()=>{if(watching)tell('视频无法播放，请刷新目录，或让 Agent 核对原视频。')};
    movie.onloadedmetadata=()=>{movie.currentTime=frame/t.fps;update();if(play)movie.play().catch(()=>{})};
    movie.src=media(o);movie.load();
    if(!dialog.open)dialog.showModal();
    update();
}
$('closePlayer').onclick=()=>dialog.close();
dialog.addEventListener('close',()=>{
    watching=false;movie.pause();movie.onloadedmetadata=movie.onerror=movie.ontimeupdate=movie.onseeked=null;
    movie.removeAttribute('src');movie.load();
});
dialog.addEventListener('click',e=>{
    if(e.target===dialog){
        const box=dialog.getBoundingClientRect();
        if(e.clientX<box.left||e.clientX>box.right||e.clientY<box.top||e.clientY>box.bottom)dialog.close();
    }
});

// Without FFmpeg, seek the local movie in the browser. Cap concurrent video decoders and release them.
const fallbackQueue=[],fallbackCache=new Map();
let readers=0;
function snapshot(o,ix){
    const key=o.id+'/'+ix;
    if(!fallbackCache.has(key)){
        const work=new Promise((resolve,reject)=>{
            fallbackQueue.push(()=>{
                const v=E('video');v.muted=true;v.preload='auto';v.playsInline=true;
                let done=false;
                const finish=img=>{
                    if(done)return;done=true;clearTimeout(timer);v.onloadeddata=v.onseeked=v.onerror=null;
                    v.removeAttribute('src');v.load();readers--;drain();
                    if(img)resolve(img);else{fallbackCache.delete(key);reject(Error('没有可用画面'))}
                };
                const timer=setTimeout(()=>finish(),14000);
                v.onerror=()=>finish();
                v.onloadeddata=()=>{v.currentTime=(o.t.thumbs[ix]+.1)/o.t.fps};
                v.onseeked=()=>{
                    try{
                        const c=E('canvas');c.width=640;c.height=Math.max(1,Math.round(640*v.videoHeight/v.videoWidth));
                        c.getContext('2d').drawImage(v,0,0,c.width,c.height);finish(c.toDataURL('image/jpeg',.85));
                    }catch{finish()}
                };
                v.src=media(o);v.load();
            });
            drain();
        });
        if(fallbackCache.size>120)fallbackCache.delete(fallbackCache.keys().next().value);
        fallbackCache.set(key,work);
    }
    return fallbackCache.get(key);
}
function drain(){while(readers<2&&fallbackQueue.length){readers++;fallbackQueue.shift()()}}
function picture(o,ix){
    const img=E('img');img.alt='';img.loading='lazy';img.decoding='async';
    img.onerror=async()=>{
        img.onerror=null;
        try{img.src=await snapshot(o,ix)}catch{img.replaceWith(E('span','emptyFrame','预览不可用'))}
    };
    img.src='thumb/'+o.id+'/'+ix+'.jpg';
    return img;
}

function card(r,hint){
    const el=E('article','card');el.dataset.clip=r.clip;
    const body=E('div','body'),line=E('div','line'),title=E('h3','',r.title);
    line.append(title);body.append(line);
    if(r.summary)body.append(E('p','detail',r.summary));
    const opts=choices(r);
    const selected=opts.find(o=>o.id===picked.get(r.clip))||opts.find(o=>o.t.key===r.default);
    if(opts.length>1||(!selected&&opts.length)){
        const sel=E('select');sel.setAttribute('aria-label',r.title+' · 选择版本');
        if(!selected)sel.add(new Option('选择预演来源',''));
        for(const o of opts)sel.add(new Option(o.label,o.id));
        sel.value=selected?.id||'';
        sel.onchange=()=>{picked.set(r.clip,sel.value);el.replaceWith(card(r,hint))};
        line.append(sel);
    }
    if(!selected&&opts.length){
        const choicesPanel=E('div','sources');
        const seen=new Set();
        for(const option of opts){
            if(seen.has(option.t.key))continue;
            seen.add(option.t.key);
            const b=button('',()=>{picked.set(r.clip,option.id);el.replaceWith(card(r,hint))});
            b.append(picture(option,Math.floor(option.t.thumbs.length/2)),E('span','',option.label));
            choicesPanel.append(b);
        }
        title.prepend(E('span','num',no(r)+'  '));
        body.append(E('div','meta','有多个来源，请先选择要查看的版本。'));
        el.append(choicesPanel,body);
        return el;
    }
    if(!selected){
        el.classList.add('plan');
        title.prepend(E('span','num',no(r)));
        const state=r.status==='missing'?'原片缺失':'待预演';
        body.append(E('p','meta',[state,r.time,r.duration?r.duration+' 秒':''].filter(Boolean).join('  ·  ')));
        el.append(body);return el;
    }
    const o=selected,t=o.t;
    if(t.key!==r.default)hint=null;
    const start=hint?.frame??0;
    let ix=hint?t.thumbs.reduce((a,b,i)=>Math.abs(b-start)<Math.abs(t.thumbs[a]-start)?i:a,0):Math.floor(t.thumbs.length/2);
    const poster=button('',()=>watch(r,o,start),'cover');
    poster.setAttribute('aria-label','播放 '+r.title+(hint?' · '+hint.shot:''));
    const play=E('span','playIcon');play.append(icon('play'));
    poster.append(picture(o,ix),E('span','num',no(r)+(r.partial?' · 局部':'')),play,E('span','duration',clock(t.duration)));
    const strip=E('div','strip');
    function preview(index){
        if(ix===index)return;ix=index;
        poster.firstChild.replaceWith(picture(o,ix));
        [...strip.children].forEach((b,k)=>b.setAttribute('aria-pressed',String(k===ix)));
    }
    t.thumbs.forEach((f,i)=>{
        const b=button('',()=>{preview(i);watch(r,o,f,false)});
        b.title='从 '+clock(f/t.fps)+' 查看 '+(shot(t,f)?.id||'画面');
        b.setAttribute('aria-label',r.title+' · '+b.title);b.setAttribute('aria-pressed',String(ix===i));
        b.onmouseenter=()=>preview(i);b.onfocus=()=>preview(i);
        b.append(picture(o,i),E('span','',shot(t,f)?.id||clock(f/t.fps)));strip.append(b);
    });
    el.append(poster,strip,body);
    const facts=[t.shots.length?t.shots.length+' 镜':'',t.fps+' fps',t.editable?'可调机':'仅观看',opts.length===1?o.label:''];
    body.append(E('div','meta',facts.filter(Boolean).join('  ·  ')));
    if(hint)body.append(E('p','hit','定位到 '+hint.shot+'  ·  '+clock(hint.seconds)+'  '+hint.summary));
    if(o.v&&(o.v.notes||o.v.changed)){
        const stats=[o.v.changed?o.v.changed+' 镜有草稿':'',o.v.notes?o.v.notes+' 条批注':''];
        body.append(E('p','badges',stats.filter(Boolean).join('  ·  ')));
    }
    if(t.issues)body.append(E('p','hit','有 '+t.issues+' 条版本记录待核对'));
    const actions=E('div','actions');
    const view=button(hint?'看这一镜':t.editable?'看正式版':'观看原片',()=>watch(r,o,start),'watch');
    view.prepend(icon('play'));actions.append(view);
    if(t.editable){
        const open=button('进导演台',e=>enter(o,start,e.currentTarget),'primary');
        open.append(icon('arrow'));actions.append(open);
    }
    body.append(actions);
    return el;
}
function draw(){
    if(!data)return;
    const full=data.clips.filter(c=>!c.partial);
    const count=full.filter(c=>c.takes.length).length;
    $('summary').textContent='共 '+full.length+' 个片段  ·  '+count+' 段可播放  ·  '+full.filter(c=>c.takes.some(t=>t.editable)).length+' 段可调机';
    let shown=hits?hits.map(h=>data.clips.find(c=>c.clip===h.clip)).filter(Boolean):data.clips;
    $('tabs').replaceChildren();
    for(const [id,label,filter] of filters){
        const b=button(label,()=>{
            const changeScope=(tab==='partial')!==(id==='partial');
            tab=id;
            if(hits&&changeScope)search(false);else draw();
        });
        b.dataset.tab=id;b.append(E('span','',shown.filter(filter).length));b.setAttribute('aria-pressed',String(id===tab));
        $('tabs').append(b);
    }
    shown=shown.filter(filters.find(f=>f[0]===tab)[2]);
    const notes=[];
    if(data.issues)notes.push(data.issues+' 条原始登记需要核对');
    if(data.warnings.length)notes.push('本次为临时目录，项目记录未写入');
    if(hits)notes.push('匹配 '+shown.length+' 个片段');
    if(tab==='partial'&&shown.length)notes.push('局部试验单独保存，不替换整段');
    notice(notes.join('  ·  '));
    $('cards').replaceChildren(...shown.map(r=>card(r,hits?.find(h=>h.clip===r.clip)?.hit)));
    $('empty').hidden=!!shown.length;
    $('empty').querySelector('h2').textContent=hits?'没找到对应片段':'这里还没有片段';
    $('empty').querySelector('p').textContent=hits?'换一个片段号、人物名或一句对白试试。':'选其他分类，或让 Agent 根据分镜制作预演。';
    $('clear').textContent=hits?'清空搜索':'查看全部片段';
}
async function search(reset=true){
    const query=$('query').value.trim(),request=++epoch;
    try{
        const result=query?await api('search',{query,partial:tab==='partial'}):null;
        if(request!==epoch)return;
        hits=result?.hits||null;
        if(reset&&tab!=='partial')tab=hits?'all':'ready';
        draw();
    }catch(e){if(request===epoch)disconnected()}
}
async function load(initial=false){
    $('reload').disabled=true;
    try{
        data=await api('index');
        $('name').textContent=data.name;document.title=data.name+' · 片段目录';
        $('connection').textContent='本机项目';$('connection').classList.remove('off');
        if(initial&&!data.clips.some(c=>!c.partial&&c.takes.length))tab='all';
        await search(false);
        if(initial&&location.hash){
            const p=new URLSearchParams(location.hash.slice(1));
            const frame=Number(p.get('f')),key=p.get('watch');
            const row=data.clips.find(c=>c.takes.some(t=>t.key===key));
            const o=row&&choices(row).find(v=>v.t.key===key&&!v.t.editable);
            if(o&&Number.isInteger(frame)&&frame>=0&&frame<Math.round(o.t.duration*o.t.fps))watch(row,o,frame,false);
            else tell('原片或定位位置已经变化，请在目录里重新选择');
            history.replaceState(null,'',location.pathname);
        }
    }catch(e){disconnected();if(!(e instanceof TypeError))tell(e.message)}
    finally{$('reload').disabled=false}
}
$('reload').onclick=()=>load();
$('clear').onclick=()=>{tab=hits?'ready':'all';$('query').value='';search(false)};
$('query').addEventListener('input',e=>{
    epoch++;clearTimeout(searchTimer);
    if(!e.isComposing)searchTimer=setTimeout(search,140);
});
$('query').addEventListener('compositionend',()=>{clearTimeout(searchTimer);searchTimer=setTimeout(search,140)});
window.addEventListener('keydown',e=>{
    if(dialog.open)return;
    if((e.key==='/'&&document.activeElement!==$('query'))||((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k')){
        e.preventDefault();$('query').focus();$('query').select();
    }
    if(e.key==='Escape'&&document.activeElement===$('query')){$('query').value='';search()}
});
window.addEventListener('pageshow',e=>{if(e.persisted)load()});
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&data&&!dialog.open&&!opening)load()});
load(true);
