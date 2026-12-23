// Metric, Z up, +Y north. The curve is shared with scripts/motion_track.py via parity tests.
export const clamp=(x,a,b)=>Math.min(b,Math.max(a,x));
export const add=(a,b)=>a.map((v,i)=>v+b[i]);
export const sub=(a,b)=>a.map((v,i)=>v-b[i]);
export const scale=(a,s)=>a.map(v=>v*s);
export const dot=(a,b)=>a.reduce((sum,x,i)=>sum+x*b[i],0);
export const norm=a=>Math.hypot(...a);
export const unit=a=>scale(a,1/(norm(a)||1));
const cross=([x,y,z],[u,v,w])=>[y*w-z*v,z*u-x*w,x*v-y*u];
export const radians=d=>d*Math.PI/180;
export const xyz=m=>[m[3],-m[11],m[7]];
export const gltf=([x,y,z])=>[x,z,-y];
export const actorAt=(scene,index,f)=>xyz(scene.frames[f].actors[index]);
export const actorHue=a=>'rgb('+a.color.map(x=>Math.round(clamp(x,0,1)**(1/2.2)*255)).join(',')+')';
export const shotIndex=(scene,f)=>scene.shots.findIndex(s=>s.start<=f && f<s.end);
export const controlAt=(scene,edits,i)=>edits.shots[i]||scene.shots[i].control;
export const pad=(n,k=2)=>String(n).padStart(k,'0');
export function tc(f,fps){
    const s=Math.floor(f/fps);
    return pad(Math.floor(s/60))+':'+pad(s%60)+':'+pad(f%fps);
}
function values(k){return [...k.position,...k.target,k.lens,k.roll_degrees]}
function fromValues(v,frame){
    return {frame,position:v.slice(0,3),target:v.slice(3,6),lens:v[6],roll_degrees:v[7]};
}
export function sample(ctrl,frame){
    const keys=ctrl.keys;
    if(keys.length===1 || frame<=0) return fromValues(values(keys[0]),frame);
    let j=1;
    while(j<keys.length-1 && keys[j].frame<=frame) j++;
    const i=j-1,dt=keys[j].frame-keys[i].frame, left=values(keys[i]),right=values(keys[j]);
    let u=clamp((frame-keys[i].frame)/dt,0,1);
    if(ctrl.interpolation==='linear'||!ctrl.explicit){
        if(ctrl.interpolation==='smooth') u=u*u*(3-2*u);
        return fromValues(left.map((a,d)=>a+(right[d]-a)*u),frame);
    }
    function slope(k,d){
        if(k===0||k===keys.length-1)return (right[d]-left[d])/dt;
        const a=keys[k].frame-keys[k-1].frame,b=keys[k+1].frame-keys[k].frame;
        const [x,y,z]=[k-1,k,k+1].map(q=>values(keys[q])[d]);
        const p=(y-x)/a,q=(z-y)/b;
        if(p*q<=0)return 0;
        return 3*(a+b)/((a+2*b)/p+(2*a+b)/q);
    }
    return fromValues(left.map((x,d)=>
        (1-u)**2*((1+2*u)*x+u*dt*slope(i,d))+
        u*u*((3-2*u)*right[d]+(u-1)*dt*slope(j,d))),frame);
}
export function putKey(ctrl,frame){
    let key=ctrl.keys.find(k=>k.frame===frame);
    if(!key){
        key=sample(ctrl,frame);
        ctrl.keys.push(key);
        ctrl.keys.sort((a,b)=>a.frame-b.frame);
        ctrl.explicit=true;
    }
    return key;
}
export function basis(k,upHint,base){
    const dir=unit(sub(k.target,k.position));
    let r=cross(dir,upHint||[0,0,1]);
    if(norm(r)<1e-7){
        if(base){
            const x=[base[0],-base[8],base[4]];
            const y=[base[1],-base[9],base[5]];
            return {r:x,u:y,dir};
        }
        r=[1,0,0];
    }
    r=unit(r);
    const u=unit(cross(r,dir)),a=radians(k.roll_degrees),ca=Math.cos(a),sa=Math.sin(a);
    return {r:sub(scale(r,ca),scale(u,sa)),u:add(scale(u,ca),scale(r,sa)),dir};
}
export function viewAt(scene,edits,i,f){
    const s=scene.shots[i],row=scene.frames[f],local=f-s.start;
    const cam=sample(controlAt(scene,edits,i),local);
    const base=sample(s.control,local);
    const fx=row.focal_px*cam.lens/base.lens;
    let b=basis(cam,s.up,row.camera);
    if(!edits.shots[i] || (Math.abs(b.dir[2])>1-1e-13 && !s.up)){
        const m=row.camera,axis=j=>[m[j],-m[8+j],m[4+j]];
        if(!edits.shots[i])b={r:axis(0),u:axis(1),dir:scale(axis(2),-1)};
        else if(Math.abs(unit(sub(base.target,base.position))[2])>1-1e-13){
            const a=radians(cam.roll_degrees-base.roll_degrees),ca=Math.cos(a),sa=Math.sin(a);
            const r=axis(0),u=axis(1);
            b={r:sub(scale(r,ca),scale(u,sa)),u:add(scale(u,ca),scale(r,sa)),dir:b.dir};
        }
    }
    return {...b,...cam,fx,near:row.near,far:row.far,actors:row.actors};
}
export function project(scene,v,point){
    const d=sub(point,v.position),z=dot(d,v.dir);
    const x=.5+dot(d,v.r)*v.fx/(scene.width*z),y=.5-dot(d,v.u)*v.fx/(scene.height*z);
    return {x,y,z,inFrame:z>v.near && z<v.far && x>=0 && y>=0 && x<=1 && y<=1};
}
// Invert the perspective projection while preserving the lens and local roll.
export function framePoint(k,point,x,y,scene,shot){
    const f=shot.start+k.frame,row=scene.frames[f];
    const fx=row.focal_px*k.lens/sample(shot.control,k.frame).lens;
    const right=(x-.5)*scene.width/fx,up=(.5-y)*scene.height/fx;
    const delta=sub(point,k.position),distance=norm(delta);
    if(distance<.05)throw Error('人物离镜头太近，请先移动机位');
    const ray=scale(unit(delta),Math.hypot(1,right,up));
    let axis=unit(delta);
    for(let i=0;i<18;i++){
        const b=basis({...k,target:add(k.position,axis)},shot.up,row.camera);
        axis=unit(sub(sub(ray,scale(b.r,right)),scale(b.u,up)));
    }
    const target=add(k.position,scale(axis,distance));
    const v={...basis({...k,target},shot.up,row.camera),position:k.position,fx,near:row.near,far:row.far};
    const check=project(scene,v,point);
    if(!check.inFrame || Math.hypot(x-check.x,y-check.y)>.02)
        throw Error('此机位接近垂直，无法稳定放到指定位置。请先移动机位');
    k.target=target;
}
export function angleShift(k,dx,dy,up,orbit=false){
    const b=basis(k,up),v=sub(k.target,k.position),d=norm(v);
    const dir=unit(add(add(b.dir,scale(b.r,dx)),scale(b.u,dy)));
    if(orbit)k.position=sub(k.target,scale(dir,d));
    else k.target=add(k.position,scale(dir,d));
}
export function changeDistance(k,amount){
    const v=sub(k.target,k.position),d=norm(v);
    k.position=add(k.position,scale(unit(v),Math.min(d-.1,amount)));
}
export function command(text,actors,active){
    let line=text.trim().replace(/\s+/g,'').replace(/[。！]+$/,'');
    line=line.replace(/^(?:请|帮我|把|让|将)+/,'');
    let m=line.match(/^(?:机位|镜头|摄像机|相机|高度)?(?:再|向)?(升高|抬高|上升|移高|调高|高|降低|下移|压低|调低|低|推近|推进|前移|拉远|后退|后移)(?:一点|一些|些|点|一点点|(\d*\.?\d+)(米|m|厘米|cm|公分))$/i);
    if(m){
        let value=m[2]?Number(m[2])*(/^(m|米)$/i.test(m[3])?1:.01):.2;
        if(!value||value>100)throw Error('请用 0 到 100 米之间的调整量');
        if(/低|下移|拉远|后退|后移/.test(m[1]))value*=-1;
        const move=/推|拉|前移|后退|后移/.test(m[1]);
        return {op:move?'distance':'height',value};
    }
    m=line.match(/^(?:相机|镜头)?(?:焦距|焦段)(?:调整到|改成|改为|调到|设为|换成|用|到)?(\d*\.?\d+)(?:mm|毫米)?$/i);
    if(m){
        const lens=Number(m[1]);
        if(lens<10||lens>200)throw Error('焦距请填 10–200 mm');
        return {op:'lens',value:lens};
    }
    m=line.match(/^(?:镜头)?横滚(?:改成|改为|设为)?(-?\d*\.?\d+)(?:°|度)?$/);
    if(m && Math.abs(Number(m[1]))<=360)return {op:'roll',value:Number(m[1])};
    const who=actors.findIndex(a=>line.startsWith(a.name));
    if(who>=0)line=line.slice(actors[who].name.length);
    m=line.match(/^(?:人物|角色|主体)?(?:放在|放到|移到|位于|在|放)?(?:画面)?(左三分|右三分|居中|中央|中间)(?:之一|线|处)?$/);
    if(m&&actors.length)return {op:'compose',actor:who>=0?who:active,x:m[1][0]==='左'?1/3:m[1][0]==='右'?2/3:.5};
    throw Error('未应用。可试“机位再高一点”“焦距改为35mm”或“人物居中”。复杂意见请记为批注');
}

// Replace only the horizontal camera track. Map travelled distance to the shot clock,
// retaining every existing key time (and its height, target, lens and roll).
export function strokeControl(ctrl,stroke,scalePx){
    const last=ctrl.keys.at(-1).frame;
    if(last<1)throw Error('单帧镜头没有运动路径');
    if(stroke.length<2)throw Error('请在走位图上按住拖动，画出一条线');
    const points=[stroke[0]],dist=[0];
    for(const pt of stroke.slice(1)){
        const d=norm(sub(pt,points.at(-1)));
        if(d>1e-8){points.push(pt);dist.push(dist.at(-1)+d)}
    }
    if(!Number.isFinite(dist.at(-1))||!Number.isFinite(scalePx)||dist.at(-1)*scalePx<12)
        throw Error('画线太短，请放大走位图或画一条更长的线');
    const raw=Array.from({length:last+1},(_,f)=>{
        const d=dist.at(-1)*f/last;
        let lo=0,hi=dist.length-1;
        while(hi-lo>1){
            const m=(lo+hi)>>1;
            if(dist[m]<d)lo=m;else hi=m;
        }
        const u=(d-dist[lo])/(dist[hi]-dist[lo]);
        return add(points[lo],scale(sub(points[hi],points[lo]),u));
    });
    // Only suppress subpixel jitter. Keep the two endpoints and intentional turns.
    const path=raw.map((p,i)=>{
        if(!i||i===last)return p;
        const delta=sub(scale(add(raw[i-1],raw[i+1]),.5),p);
        return add(p,scale(delta,Math.min(.55,1/(scalePx*norm(delta)||1))));
    });
    const times=ctrl.keys.map(k=>k.frame);
    // Keep the result editable rather than adding hundreds of nearly identical controls.
    for(let added=0;added<12;added++){
        let worst=2/scalePx,at=-1;
        for(let j=1;j<times.length;j++){
            const a=times[j-1],b=times[j],span=sub(path[b],path[a]);
            for(let f=a+1;f<b;f++){
                const d=norm(sub(path[f],add(path[a],scale(span,(f-a)/(b-a)))));
                if(d>worst){at=f;worst=d}
            }
        }
        if(at<0)break;
        times.push(at);times.sort((a,b)=>a-b);
    }
    const prior=new Map(ctrl.keys.map(k=>[k.frame,k]));
    const keys=times.map(f=>{
        const k=prior.get(f)||sample(ctrl,f);
        const position=[...path[f],k.position[2]];
        if(norm(sub(position,k.target))<.002)throw Error('路径经过瞄准点，请重画或先调整目标高度');
        return {...k,target:[...k.target],position};
    });
    return {keys,explicit:ctrl.explicit||keys.length>2,interpolation:ctrl.interpolation};
}
