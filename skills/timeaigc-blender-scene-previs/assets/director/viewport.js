import {gltf,project,xyz,actorHue,add,norm,clamp} from './camera.js';

// The shared renderer emits one unindexed POSITION + COLOR_0 primitive per GLB.
function unpack(bin){
    const v=new DataView(bin);
    if(v.getUint32(0,true)!==0x46546c67 || v.getUint32(4,true)!==2)throw Error('GLB 格式错误');
    const size=v.getUint32(12,true);
    const d=JSON.parse(new TextDecoder().decode(new Uint8Array(bin,20,size)));
    function attr(which){
        const a=d.accessors[d.meshes[0].primitives[0].attributes[which]],b=d.bufferViews[a.bufferView];
        if(a.type!=='VEC3'||a.componentType!==5126||b.byteStride)throw Error('该网格无法实时显示');
        return new Float32Array(bin,28+size+(b.byteOffset||0)+(a.byteOffset||0),a.count*3);
    }
    return [attr('POSITION'),attr('COLOR_0')];
}
const VS=[
    '#version 300 es',
    'in vec3 position; in vec3 color; out vec3 tint; out vec3 world;',
    'uniform vec4 m0,m1,m2; uniform vec3 eye,R,U,F; uniform vec4 proj;',
    'void main(){vec4 v=vec4(position,1.);tint=color;',
    'world=vec3(dot(v,m0),dot(v,m1),dot(v,m2));vec3 p=world-eye;float z=dot(F,p);',
    'gl_Position=vec4(dot(R,p)*proj.x,dot(U,p)*proj.y,z*proj.z+proj.w,z);}'
].join('\n');
const FS=[
    '#version 300 es',
    'precision highp float; in vec3 tint; in vec3 world; out vec4 frag;',
    'vec3 rgb(vec3 x){return mix(1.055*pow(x,vec3(1./2.4))-0.055,12.92*x,lessThanEqual(x,vec3(0.0031308)));}',
    'void main(){vec3 n=normalize(cross(dFdx(world),dFdy(world)));',
    'vec3 l=normalize(vec3(0.46,0.83,0.32));',
    'float shade=0.76+0.12*n.y+0.27*max(0.,dot(n,l));',
    'frag=vec4(rgb(tint)*shade+vec3(0.01,0.014,0.02),1.);}'
].join('\n');
class WebView{
    constructor(canvas){
        const gl=this.gl=canvas.getContext('webgl2',{alpha:false,antialias:true,preserveDrawingBuffer:true});
        if(!gl || gl.isContextLost())throw Error('设备未启用 WebGL 2');
        const prog=this.program=gl.createProgram();
        for(const [type,src] of [[gl.VERTEX_SHADER,VS],[gl.FRAGMENT_SHADER,FS]]){
            const shader=gl.createShader(type);
            gl.shaderSource(shader,src);
            gl.compileShader(shader);
            if(!gl.getShaderParameter(shader,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(shader));
            gl.attachShader(prog,shader);
            gl.deleteShader(shader);
        }
        gl.linkProgram(prog);
        if(!gl.getProgramParameter(prog,gl.LINK_STATUS))throw Error('取景器初始化失败');
        this.loc=Object.fromEntries(['m0','m1','m2','eye','R','U','F','proj'].map(n=>[n,gl.getUniformLocation(prog,n)]));
        gl.enable(gl.DEPTH_TEST);
        gl.disable(gl.CULL_FACE);
        gl.clearColor(.6,.6,.6,1);
        this.buffers=[];
        this.objects=[];
    }
    load(buffers){
        const gl=this.gl;
        this.clear();
        for(const buf of buffers){
            const [p,c]=unpack(buf);
            const vao=gl.createVertexArray();
            gl.bindVertexArray(vao);
            for(const [name,data] of [['position',p],['color',c]]){
                const binding=gl.createBuffer(),id=gl.getAttribLocation(this.program,name);
                this.buffers.push(binding);
                gl.bindBuffer(gl.ARRAY_BUFFER,binding);
                gl.bufferData(gl.ARRAY_BUFFER,data,gl.STATIC_DRAW);
                gl.enableVertexAttribArray(id);
                gl.vertexAttribPointer(id,3,gl.FLOAT,false,0,0);
            }
            this.objects.push({vao,count:p.length/3});
        }
    }
    clear(){
        this.buffers.forEach(b=>this.gl.deleteBuffer(b));
        this.objects.forEach(o=>this.gl.deleteVertexArray(o.vao));
        this.buffers=[];this.objects=[];
    }
    draw(scene,v){
        const gl=this.gl,L=this.loc,n=v.near,f=v.far;
        gl.viewport(0,0,gl.canvas.width,gl.canvas.height);
        gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);
        gl.useProgram(this.program);
        gl.uniform3fv(L.eye,gltf(v.position));
        gl.uniform3fv(L.R,gltf(v.r));
        gl.uniform3fv(L.U,gltf(v.u));
        gl.uniform3fv(L.F,gltf(v.dir));
        gl.uniform4f(L.proj,2*v.fx/scene.width,2*v.fx/scene.height,(f+n)/(f-n),-2*f*n/(f-n));
        this.objects.forEach((o,i)=>{
            const m=i?v.actors[i-1]:[1,0,0,0,0,1,0,0,0,0,1,0];
            gl.uniform4fv(L.m0,m.slice(0,4));gl.uniform4fv(L.m1,m.slice(4,8));gl.uniform4fv(L.m2,m.slice(8,12));
            gl.bindVertexArray(o.vao);
            gl.drawArrays(gl.TRIANGLES,0,o.count);
        });
    }
}
// For devices without WebGL or unsupported native geometry. No baked pixels are warped.
function drawGuide(canvas,scene,v){
    const c=canvas.getContext('2d'),w=canvas.width,h=canvas.height;
    c.fillStyle='#18212c';c.fillRect(0,0,w,h);
    c.fillStyle='#293440';c.fillRect(0,h*.53,w,h);
    const polys=[];
    for(const obj of scene.objects){
        if(obj.plan_hidden)continue;
        const [a,b,d]=obj.size.map(x=>x/2),t=(obj.rotation_z||0)*Math.PI/180;
        const cs=Math.cos(t),sn=Math.sin(t);
        const pts=Array.from({length:8},(_,i)=>{
            const x=i&1?a:-a,y=i&2?b:-b,z=i&4?d:-d;
            return project(scene,v,add(obj.location,[cs*x-sn*y,sn*x+cs*y,z]));
        });
        for(const face of [[0,1,3,2],[4,5,7,6],[0,1,5,4],[2,3,7,6],[0,4,6,2],[1,5,7,3]]){
            const p=face.map(i=>pts[i]);
            if(p.every(x=>x.z>v.near&&x.z<v.far)){
                const color='rgb('+obj.color.map(x=>Math.round(46+x*130)).join(',')+')';
                polys.push({p,color,z:p.reduce((s,q)=>s+q.z,0)/p.length});
            }
        }
    }
    c.strokeStyle='rgba(163,202,226,.45)';c.lineWidth=1.4;
    for(const {p,color} of polys.sort((a,b)=>b.z-a.z)){
        c.fillStyle=color;c.beginPath();for(const q of p)c.lineTo(q.x*w,q.y*h);
        c.closePath();c.globalAlpha=.25;c.fill();c.globalAlpha=1;c.stroke();
    }
    v.actors.map((m,i)=>{
        const a=scene.actors[i],p=xyz(m);
        const bottom=project(scene,v,p),top=project(scene,v,add(p,[0,0,.88*a.height]));
        const z=(bottom.z+top.z)*.5,r=a.height*.106*v.fx/z*w/scene.width;
        return {a,bottom,top,z,r};
    }).sort((a,b)=>b.z-a.z).forEach(({a,bottom,top,z,r})=>{
        if(z<=v.near||top.z<0||bottom.z<0)return;
        c.strokeStyle=c.fillStyle=actorHue(a);
        c.lineWidth=2*r;
        c.beginPath();c.moveTo(w*bottom.x,h*bottom.y);c.lineTo(w*top.x,h*top.y+r);c.stroke();
        c.beginPath();c.arc(w*top.x,h*top.y,.94*r,0,Math.PI*2);c.fill();
    });
}
export class Finder{
    constructor(canvas,flat,changed){
        this.canvas=canvas; this.flat=flat; this.changed=changed;
        canvas.addEventListener('webglcontextlost',e=>{
            e.preventDefault();this.web=null;this.message='显卡上下文中断';this.changed();
        });
        canvas.addEventListener('webglcontextrestored',()=>{if(this.scene)this.prepare(...this.args)});
    }
    async prepare(scene,api,media){
        this.scene=scene;this.ready=false;this.message='正在读取模型';this.args=[scene,api,media];
        this.web?.clear();
        const s=Math.min(1,2048/Math.max(scene.width,scene.height));
        for(const canvas of [this.canvas,this.flat]){
            canvas.width=Math.round(scene.width*s);canvas.height=Math.round(scene.height*s);
        }
        try{
            this.web??=new WebView(this.canvas);
            const resp=await fetch(api+'meshes');
            const meta=await resp.json();
            if(!meta.count || meta.count!==scene.actors.length+1)throw Error(meta.reason||'模型不可用');
            if(this.scene!==scene)return;
            const buffers=await Promise.all(Array.from({length:meta.count},async (_,i)=>{
                const res=await fetch(media+'mesh-'+i+'.glb');
                if(!res.ok)throw Error('无法读取模型');
                return res.arrayBuffer();
            }));
            if(this.scene!==scene)return;
            this.web.load(buffers);
            this.ready=true;this.message='';
        }catch(e){
            if(this.scene===scene)this.message=e.message;
        }
        if(this.scene===scene)this.changed();
    }
    show(v){
        const live=!!(this.web&&this.ready);
        this.canvas.hidden=!live||!v; this.flat.hidden=live||!v;
        if(v){
            if(live)this.web.draw(this.scene,v);
            else drawGuide(this.flat,this.scene,v);
        }
        return live;
    }
}
export function subjectScreen(scene,v,i){
    const a=scene.actors[i];
    if(!a)return null;
    return project(scene,v,add(xyz(v.actors[i]),[0,0,a.height*.85]));
}
