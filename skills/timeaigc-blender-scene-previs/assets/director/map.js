import {xyz,controlAt,actorHue,clamp,sample,add,scale,unit,norm,sub,pad} from './camera.js';

const amber='#ffb15a',ice='#6adce4',mist='#9eafc4',tau=2*Math.PI;
const distance=(a,b)=>Math.hypot(a[0]-b[0],a[1]-b[1]);
const sizeOf=canvas=>[canvas.clientWidth,canvas.clientHeight];
function sync(canvas,w,h){
    const r=Math.min(devicePixelRatio||1,2);
    if(canvas.width!==Math.round(w*r) || canvas.height!==Math.round(h*r)){
        canvas.width=Math.round(w*r);canvas.height=Math.round(h*r);
    }
    const c=canvas.getContext('2d');
    c.setTransform(r,0,0,r,0,0);
    return c;
}
function line(c,path,color,width=1,dash=[]){
    if(!path.length)return;
    c.beginPath();c.strokeStyle=color;c.lineWidth=width;c.setLineDash(dash);
    for(const p of path)c.lineTo(p[0],p[1]);
    c.stroke();c.setLineDash([]);
}
function disc(c,p,r,fill,stroke,width=1){
    c.beginPath();c.arc(p[0],p[1],r,0,tau);
    c.fillStyle=fill;c.fill();
    if(stroke){c.strokeStyle=stroke;c.lineWidth=width;c.stroke()}
}
function rect(c,x,y,w,h,r,fill,stroke){
    c.beginPath();c.roundRect(x,y,w,h,r);
    c.fillStyle=fill;c.fill();
    if(stroke){c.strokeStyle=stroke;c.lineWidth=1;c.stroke()}
}
function triangle(c,points,color){
    c.beginPath();points.forEach(q=>c.lineTo(...q));c.closePath();c.fillStyle=color;c.fill();
}
function tint(rgb){
    return rgb.map(x=>Math.round(45+x*60)).join(',');
}
export class FloorMap{
    constructor(canvas){
        this.canvas=canvas;
        this.back=document.createElement('canvas');
        this.center=[0,0];this.scale=1;this.hits=[];this.cache='';
        this.follow=false;this.all=true;this.showNames=true;
    }
    setScene(scene){
        this.scene=scene;
        this.static=scene.objects.filter(o=>!o.plan_hidden).sort((a,b)=>a.location[2]-b.location[2]);
        this.tracks=scene.actors.map((a,i)=>scene.frames.map(r=>xyz(r.actors[i])));
        this.paths=null;
        this.fit('action');
    }
    fit(mode='action',shot=null){
        this.follow=false; this.fitMode=mode;this.fitShot=shot;
        const points=[];
        const [xmin,ymin,xmax,ymax]=this.scene.bounds;
        if(mode==='scene')points.push([xmin,ymin],[xmax,ymax]);
        for(const [j,s] of this.scene.shots.entries()){
            if(shot!==null && j!==shot)continue;
            const c=this.paths?.[j]?.ctrl||s.control;
            for(const k of c.keys){
                points.push(k.position,k.target);
                const depth=norm(sub(k.target,k.position));
                if(depth>1&&distance(k.position,k.target)<depth*.18){
                    const fx=this.scene.frames[s.start+k.frame].focal_px*k.lens/sample(s.control,k.frame).lens;
                    const radius=depth*Math.max(this.scene.width,this.scene.height)*.5/fx;
                    points.push([k.target[0]-radius,k.target[1]-radius],[k.target[0]+radius,k.target[1]+radius]);
                }
            }
            for(const track of this.tracks){
                const step=Math.max(1,Math.floor((s.end-s.start)/200));
                for(let f=s.start;f<s.end;f+=step)points.push(track[f]);
                points.push(track[s.end-1]);
            }
        }
        let a=Infinity,b=Infinity,d=-Infinity,e=-Infinity;
        for(const p of points){a=Math.min(a,p[0]);b=Math.min(b,p[1]);d=Math.max(d,p[0]);e=Math.max(e,p[1])}
        const [w,h]=sizeOf(this.canvas);
        this.center=[(a+d)/2,(b+e)/2];
        const pad=mode==='scene'?.4:.85;
        this.scale=clamp(Math.min(Math.max(20,w-72)/Math.max(3,d-a+2*pad),Math.max(20,h-58)/Math.max(3,e-b+2*pad)),.01,500);
        this.size=[w,h];this.cache='';
    }
    screen(p){return [this.size[0]/2+(p[0]-this.center[0])*this.scale,this.size[1]/2-(p[1]-this.center[1])*this.scale]}
    world(p){return [this.center[0]+(p[0]-this.size[0]/2)/this.scale,this.center[1]-(p[1]-this.size[1]/2)/this.scale]}
    zoom(by,pivot=this.size.map(n=>n/2)){
        this.fitMode='free';this.follow=false;
        const a=this.world(pivot);
        this.scale=clamp(this.scale*by,.02,1600);
        const b=this.world(pivot);
        this.center=this.center.map((n,i)=>n+a[i]-b[i]);
    }
    pan(origin,delta){
        this.fitMode='free';this.follow=false;
        this.center=[origin[0]-delta[0]/this.scale,origin[1]+delta[1]/this.scale];
    }
    hit(p){
        return this.hits.find(o=>distance(p,o.pt)<=o.radius);
    }
    prepare(edits){
        const scene=this.scene;
        this.paths=scene.shots.map((shot,i)=>{
            const ctrl=controlAt(scene,edits,i);
            if(this.paths?.[i]?.ctrl===ctrl)return this.paths[i];
            const length=shot.end-shot.start;
            const step=Math.max(1,Math.ceil(length/1200)),points=[];
            for(let f=0;f<length;f+=step)points.push(sample(ctrl,f).position);
            if(step>1)points.push(ctrl.keys.at(-1).position);
            return {ctrl,points};
        });
    }
    background(ctx,w,h){
        const sc=this.scale;
        const signature=[w,h,sc,...this.center,devicePixelRatio].join('|');
        if(this.cache===signature){ctx.drawImage(this.back,0,0,w,h);return}
        this.cache=signature;
        const c=sync(this.back,w,h);
        c.fillStyle='#13191f';c.fillRect(0,0,w,h);
        const [x1,y1]=this.world([0,h]),[x2,y2]=this.world([w,0]);
        const step=10**(Math.ceil(Math.log10(50/sc)));
        this.grid=step*sc>240?step/5:step*sc>120?step/2:step;
        for(const o of this.static){
            const [x,y]=this.screen(o.location),[a,b]=o.size.map(v=>v*sc);
            if(x+(a+b)*.5<0||x-(a+b)*.5>w||y+(a+b)*.5<0||y-(a+b)*.5>h)continue;
            const high=o.location[2]+o.size[2]/2,wall=o.role==='architecture'&&o.size[2]>1;
            const base=high<.05||o.size[0]*o.size[1]>60;
            if(base&&high<-.15)continue;
            c.save();c.translate(x,y);c.rotate(-(o.rotation_z||0)*Math.PI/180);
            c.beginPath();
            if(o.kind==='box')c.rect(-a/2,-b/2,a,b);
            else c.ellipse(0,0,a/2,b/2,0,0,tau);
            c.fillStyle=base?'#1c252e':wall?'#394652':'rgba('+tint(o.color)+',.48)';
            c.fill();
            c.strokeStyle=base?'#43515e':wall?'#697886':'#506070';
            c.lineWidth=wall?1.2:.78;c.stroke();
            c.restore();
        }
        const stepS=this.grid/4;
        for(const axis of [0,1]){
            const lo=axis===0?x1:y1,hi=axis===0?x2:y2;
            for(let n=Math.floor(lo/stepS);n*stepS<=hi;n++){
                const p=this.screen([n*stepS,n*stepS]);
                const x=Math.round(p[axis])+.5;
                line(c,axis===0?[[x,0],[x,h]]:[[0,x],[w,x]],n%4?'#849ab014':'#849ab026',.8);
            }
        }
        ctx.drawImage(this.back,0,0,w,h);
    }
    draw(edits,i,f,v,activeActor){
        const canvas=this.canvas, [w,h]=sizeOf(canvas);
        if(!w||!h)return;
        const c=sync(canvas,w,h);
        c.lineJoin='round';c.lineCap='round';
        const scene=this.scene,shot=scene.shots[i],sc=this;
        this.prepare(edits);
        if(w!==this.size[0]||h!==this.size[1]){
            if(this.fitMode!=='free')this.fit(this.fitMode,this.fitShot);
            this.size=[w,h];
        }
        if(this.follow){
            this.center=v.position.slice(0,2).map((a,n)=>(a+v.target[n])*.5);
            this.scale=Math.min(w,h)/Math.max(7,distance(v.position,v.target)+4);
        }
        this.background(c,w,h);
        const cam=this.screen(v.position),aim=this.screen(v.target);
        const project=p=>this.screen(p);
        const actors=v.actors.map(m=>project(xyz(m)));
        const overlaps=distance(cam,aim)<25||actors.some(a=>distance(a,cam)<21);
        const mark=overlaps?[cam[0]+(cam[0]>w-78?-57:57),cam[1]]:cam;
        const subjectAtAim=actors.some(p=>distance(aim,p)<16);
        this.hits=[];this.labels=[];
        const hits=[];
        const blocks=[cam,mark,aim,...actors].map(([x,y])=>[x-13,y-13,x+13,y+13]);
        const label=(p,text,color,type,index,options)=>{
            c.font=(type==='actor'?'500 11px':'600 11px')+' "Microsoft YaHei", "PingFang SC", sans-serif';
            const width=c.measureText(text).width+14, height=20;
            let pos=null;
            for(const [dx,dy] of options||[[0,-25],[0,25],[1,0],[-1,0],[1,-25],[-1,25],[1,25],[-1,-25],[0,-42],[0,42]]){
                const x=p[0]-width*.5+dx*(width*.5+14), y=p[1]+dy-height*.5;
                if(x<3||x+width>w-3||y<3||y+height>h-3)continue;
                if(blocks.some(b=>x<b[2]+2&&x+width>b[0]-2&&y<b[3]+1&&y+height>b[1]-1))continue;
                pos=[x,y,x+width,y+height];break;
            }
            if(!pos)return;
            blocks.push(pos);
            const [x,y]=pos;
            rect(c,x,y,width,height,5,'#10171ff2',color+'45');
            c.textAlign='center';c.textBaseline='middle';c.fillStyle=color;
            c.fillText(text,x+width/2,y+height/2+.35);
            if(type)hits.push({type,index,pt:[x+width/2,y+height/2],radius:Math.min(18,width/2)});
        };
        // Project the actual four corner rays onto the plane through the aim point.
        const d=norm(sub(v.target,v.position)),fw=scene.width/(2*v.fx),fh=scene.height/(2*v.fx);
        const corners=[[-1,-1],[1,-1],[1,1],[-1,1]].map(([x,y])=>project(add(v.target,add(scale(v.r,x*fw*d),scale(v.u,y*fh*d)))));
        const rays=[...corners,cam].sort((a,b)=>a[0]-b[0]||a[1]-b[1]);
        function shell(points){
            const out=[];
            for(const p of points){
                while(out.length>=2){
                    const b=out.at(-1),a=out.at(-2);
                    if((b[0]-a[0])*(p[1]-a[1])>(b[1]-a[1])*(p[0]-a[0]))break;
                    out.pop();
                }
                out.push(p);
            }
            return out.slice(0,-1);
        }
        const hull=[...shell(rays),...shell([...rays].reverse())];
        const cone=c.createRadialGradient(cam[0],cam[1],1,cam[0],cam[1],Math.max(2,d*this.scale*1.3));
        cone.addColorStop(0,overlaps?'#ffb45d32':'#ffb45d65');cone.addColorStop(1,'#ffb45d0c');
        triangle(c,hull,cone);
        line(c,[...hull,hull[0]],'#fdb463a3',1.2);
        line(c,[cam,aim],'#ffce8eab',1,[4,4]);
        this.tracks.forEach((track,a)=>{
            const trail=track.slice(shot.start,shot.end).map(project);
            line(c,trail,actorHue(scene.actors[a]),1.5,[2,5]);
        });
        for(const [j,path] of this.paths.entries()){
            if(j===i||!this.all)continue;
            const points=path.points.map(project);
            line(c,points,'#b7c7d991',1.4,[5,4]);
            const start=points[0];
            disc(c,start,5.5,'#1d2936','#bbc9d9',1.3);
            hits.push({type:'shot',index:j,pt:start,radius:10});
            blocks.push([start[0]-7,start[1]-7,start[0]+7,start[1]+7]);
            label(start,'机 '+pad(j+1),mist,'shot',j);
        }
        const path=this.paths[i],points=path.points.map(project);
        line(c,points,'#1f1409af',5);line(c,points,amber,2);
        let spacing=0,last=points[0];
        for(const pt of points){
            spacing+=distance(pt,last);
            if(spacing>60){
                const [x,y]=unit(sub(pt,last));
                triangle(c,[[pt[0]+x*5,pt[1]+y*5],[pt[0]-x*4-y*4,pt[1]-y*4+x*4],[pt[0]-x*4+y*4,pt[1]-y*4-x*4]],amber);
                spacing=0;
            }
            last=pt;
        }
        const keyHits=[];
        let prev=null;
        for(const [j,k] of path.ctrl.keys.entries()){
            const p=project(k.position);
            if(prev&&distance(p,prev)<18&&j!==path.ctrl.keys.length-1)continue;
            prev=p;
            disc(c,p,4.3,'#191e25',amber,1.8);
            keyHits.push({type:'key',index:j,pt:p,radius:9,frame:k.frame+shot.start});
        }
        for(const [a,p] of actors.entries()){
            const actor=scene.actors[a],color=actorHue(actor);
            const m=v.actors[a];
            const u=unit([m[2],m[10]]),base=add(p,scale(u,11)),perp=[-u[1]*4,u[0]*4];
            triangle(c,[add(base,scale(u,4)),add(base,perp),sub(base,perp)],color);
            disc(c,p,9,'#0d1620',a===activeActor?'#f5f9ff':'#0d1620',1.5);
            disc(c,p,6.5,color);
            if(this.showNames)label(p,actor.name,'#e1ecfa','actor',a);
            hits.push({type:'actor',index:a,pt:p,radius:10});
        }
        const ring=subjectAtAim?12:8;
        disc(c,aim,ring,subjectAtAim?'transparent':'#0d1e24cf',ice,1.7);
        for(const v of [[1,0],[-1,0],[0,1],[0,-1]])line(c,[add(aim,scale(v,ring-3)),add(aim,scale(v,ring+4))],ice,1.4);
        if(!subjectAtAim)disc(c,aim,1.8,ice);
        if(overlaps){line(c,[cam,mark],amber,1.2,[2,3]);disc(c,cam,3,amber,'#2f2011')}
        c.save();c.translate(...mark);
        const angle=Math.atan2(aim[1]-cam[1],aim[0]-cam[0]);
        c.rotate(angle);
        disc(c,[0,0],13.5,'#191a1d',amber,1.6);
        rect(c,-7,-5,10,10,2,amber);
        triangle(c,[[3,0],[8,-4.6],[8,4.6]],amber);
        c.restore();
        label(mark,'机 '+pad(i+1),amber,'cam',i,[[0,27],[0,-27],[-1,0],[1,0],[-1,25],[1,25]]);
        label(aim,'目标',ice,'target',i);
        this.hits=[{type:'cam',pt:mark,radius:14},{type:'target',pt:aim,radius:ring+2},...hits.filter(h=>h.type==='actor'),...keyHits,...hits];
        // A near-vertical aim can be co-located with the camera. Shift reverses selection.
        this.overlay(c,w,h);
    }
    overlay(c,w,h){
        const x=19,y=h-18;
        const meters=this.grid*this.scale>96?this.grid/2:this.grid;
        const len=meters*this.scale;
        rect(c,8,h-39,len+22,32,6,'#10161dc9');
        line(c,[[x,y-3],[x,y],[x+len,y],[x+len,y-3]],'#bcd0de',1.3);
        c.fillStyle='#bbcbdb';c.font='10px Consolas, monospace';c.textAlign='center';c.textBaseline='middle';
        c.fillText(+meters.toPrecision(3)+' m',x+len/2,y-10);
        c.fillText('N',w-24,18);
        triangle(c,[[w-24,26],[w-29,40],[w-24,37],[w-19,40]],'#bac9da');
    }
}

export function inkTrace(canvas,stroke){
    const [w,h]=sizeOf(canvas),ctx=sync(canvas,w,h);
    ctx.clearRect(0,0,w,h);
    ctx.fillStyle='#09111936';ctx.fillRect(0,0,w,h);
    if(!stroke.length)return;
    ctx.lineJoin='round';ctx.lineCap='round';
    line(ctx,stroke,'#08121cca',6);
    line(ctx,stroke,'#ffd087',2.7);
    disc(ctx,stroke[0],5,'#08121c',amber,2);
    disc(ctx,stroke.at(-1),4,'#ffda99','#08121c',1.5);
}
