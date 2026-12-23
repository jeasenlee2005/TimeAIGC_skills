// Runtime only. Puppeteer opens its own temporary browser profile, never the user's session.
import { readFileSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { createRequire } from 'node:module';
import { pathToFileURL } from 'node:url';
import { createHash } from 'node:crypto';

const [runtime, browserPath, folder] = process.argv.slice(2);
const requireLocal = createRequire(join(resolve(runtime), 'package.json'));
const { default: puppeteer } = await import(pathToFileURL(requireLocal.resolve('puppeteer-core')).href);
const mod = join(runtime, 'node_modules', 'three');
const base = 'http://timeaigc.localhost/';
const files = new Map();
const record = JSON.parse(readFileSync(join(folder, 'bundle.json'), 'utf8'));
const sha = b => createHash('sha256').update(b).digest('hex');
const motion = readFileSync(join(folder, 'motion.json'));
if (record.backend !== 'three' || sha(motion) !== record.motion_sha256) throw Error('Bundle mismatch');
const { frames, width, height } = JSON.parse(motion);
const jsFiles = ['build/three.module.js','build/three.core.js','examples/jsm/loaders/GLTFLoader.js',
    'examples/jsm/utils/BufferGeometryUtils.js','examples/jsm/utils/SkeletonUtils.js'];
for (const rel of jsFiles) files.set(base + rel, ['text/javascript', readFileSync(join(mod, rel))]);
files.set(base, ['text/html','<!doctype html><link rel="icon" href="data:,"><script type="importmap">{"imports":{"three":"/build/three.module.js"}}</script>']);
for (const [i, part] of record.meshes.entries()) {
    if (!/^(scene|actor-\d+)\.glb$/.test(part.file)) throw Error('Bad mesh member');
    const bytes = readFileSync(join(folder, part.file));
    if (sha(bytes) !== part.sha256) throw Error('GLB changed');
    files.set(base + i + '.glb', ['model/gltf-binary', bytes]);
}
const browser = await puppeteer.launch({
    executablePath:browserPath, headless:true, pipe:true, timeout:60000,
    args:['--disable-background-networking','--disable-component-update','--enable-webgl',
          '--disable-background-timer-throttling','--disable-renderer-backgrounding','--enable-gpu']
});
try {
    const page = await browser.newPage();
    // Intercept all requests, serve only this job and fixed installed modules, no server.
    await page.setRequestInterception(true);
    page.on('request', r => {
        const hit = files.get(r.url());
        if (!hit) return r.abort();
        return r.respond({status:200,contentType:hit[0],body:hit[1]});
    });
    page.on('console', m => { if (m.type()==='error') console.error(m.text()); });
    await page.goto(base, {waitUntil:'load'});
    const stats = await page.evaluate(async (w,h,parts) => {
        const T = await import('three');
        const {GLTFLoader} = await import('/examples/jsm/loaders/GLTFLoader.js');
        const renderer = new T.WebGLRenderer({antialias:true, preserveDrawingBuffer:true,
            powerPreference:'high-performance', alpha:false});
        renderer.setPixelRatio(1);
        renderer.setSize(w,h,false);
        const gl = renderer.getContext();
        const ext = gl.getExtension('WEBGL_debug_renderer_info');
        const device = gl.getParameter(ext ? ext.UNMASKED_RENDERER_WEBGL : gl.RENDERER);
        if (gl.drawingBufferWidth!==w || gl.drawingBufferHeight!==h) throw Error('Canvas too large');
        const scene = new T.Scene(), cam = new T.PerspectiveCamera();
        renderer.setClearColor(0x999999,1);
        cam.matrixAutoUpdate=false;
        const mat = new T.ShaderMaterial({
            side:T.DoubleSide,vertexColors:true,
            vertexShader: [
              'varying vec3 tint; varying vec3 world;',
              'void main(){ tint=color; vec4 p=modelMatrix*vec4(position,1.0);',
              'world=p.xyz; gl_Position=projectionMatrix*viewMatrix*p; }'
            ].join('\n'),
            fragmentShader: [
              'varying vec3 tint; varying vec3 world;',
              'vec3 rgb(vec3 x){return mix(1.055*pow(x,vec3(1./2.4))-0.055,12.92*x,lessThanEqual(x,vec3(0.0031308)));}',
              'void main(){vec3 n=normalize(cross(dFdx(world),dFdy(world)));',
              'vec3 l=normalize(vec3(0.46,0.83,0.32));',
              'float shade=0.76+0.12*n.y+0.27*max(0.,dot(n,l));',
              'gl_FragColor=vec4(rgb(tint)*shade+vec3(0.01,0.014,0.02),1.);}'
            ].join('\n')
        });
        const models = [], counts=[];
        for (let i=0;i<parts.length;++i) {
            const data=await new GLTFLoader().loadAsync('/'+i+'.glb');
            const root=data.scene;
            let count=0;
            root.traverse(obj=>{
                if(obj.isMesh){
                    if(!obj.geometry.getAttribute('color') || obj.geometry.index) throw Error('GLB profile mismatch');
                    count+=obj.geometry.getAttribute('position').count / 3;
                    obj.material=mat;
                    obj.frustumCulled=false;
                }
            });
            if(count!==parts[i].triangles) throw Error('Mesh triangle count mismatch');
            counts.push(count);
            root.matrixAutoUpdate=false;
            scene.add(root);
            models.push(root);
        }
        function setPose(obj,rows){
            obj.matrix.set(...rows,0,0,0,1);
            obj.matrixWorldNeedsUpdate=true;
        }
        window.draw = f => {
            if(gl.isContextLost()) throw Error('WebGL context lost');
            setPose(cam,f.camera);
            for(let i=0;i<f.actors.length;i++)setPose(models[i+1],f.actors[i]);
            cam.near=f.near; cam.far=f.far;
            cam.aspect=w/h;
            cam.fov=2*Math.atan(h/(2*f.focal_px))*180/Math.PI;
            cam.updateProjectionMatrix();
            renderer.render(scene,cam);
            if(gl.getError()!==gl.NO_ERROR || gl.isContextLost() ||
                renderer.info.render.triangles!==counts.reduce((a,b)=>a+b,0)) throw Error('Incomplete WebGL frame');
            return renderer.domElement.toDataURL('image/png').split(',')[1];
        };
        return {device,revision:T.REVISION,counts,samples:gl.getParameter(gl.SAMPLES)};
    }, width, height, record.meshes);
    for (const frame of frames) {
        const data = await page.evaluate(f => window.draw(f), frame);
        writeFileSync(join(folder,'frames',String(frame.frame+1).padStart(5,'0')+'.png'),
                      Buffer.from(data,'base64'),{flag:'wx'});
    }
    console.log(JSON.stringify({...stats, browser:await browser.version(), rendered:frames.length}));
} finally {
    await browser.close();
}
