"""Blender-only export of static, evaluated workbench geometry and baked poses."""
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import struct
import tempfile

import bpy
from mathutils import Matrix, Vector
import numpy as np

BASIS = Matrix(((1,0,0), (0,0,1), (0,-1,0)))  # Blender Z up to glTF Y up.
REVISION = "timeaigc-glb-1"


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, separators=(',', ':'), allow_nan=False),
                          encoding='utf-8')


def pose_matrix(obj, unit, actor=False):
    m = obj.matrix_world
    axes = BASIS @ m.to_3x3()
    if actor:
        # The proxy root converts intrinsic metres to Blender units. Cancel that
        # factor in the glTF pose so the local mesh is usable on its own, too.
        axes = (axes @ BASIS.transposed()) * unit
    loc = BASIS @ m.translation * unit
    return [v for j in range(3) for v in (*axes[j], loc[j])]


def check_static(obj):
    if obj.type in ('CAMERA', 'LIGHT', 'SPEAKER', 'LIGHT_PROBE'):
        return
    if (obj.instance_type != 'NONE' or obj.constraints or obj.animation_data or obj.rigid_body
            or getattr(obj.data, 'animation_data', None) or getattr(obj.data, 'shape_keys', None)
            or obj.type not in ('EMPTY', 'MESH', 'CURVE', 'SURFACE', 'FONT')):
        raise ValueError(f"Unsupported dynamic/instanced object: {obj.name}; choose Blender or bake a static copy")
    allowed = {'BEVEL','WEIGHTED_NORMAL','TRIANGULATE','EDGE_SPLIT','SUBSURF','SOLIDIFY',
               'MIRROR','ARRAY','DECIMATE','WELD','SMOOTH','BOOLEAN','NORMAL_EDIT'}
    for m in obj.modifiers:
        if (m.show_viewport != m.show_render or (m.show_render and m.type not in allowed)
                or (m.type == 'SUBSURF' and m.render_levels != m.levels)):
            raise ValueError(f"Incompatible viewport/render modifier on {obj.name}: {m.name}; use Blender")


def visible_meshes(objects, actor=False):
    # A hidden parent can still move its children or key its render visibility.
    for ob in sorted(objects, key=lambda o:o.name):
        if not actor and ob.animation_data:
            raise ValueError(f"Animated object or visibility: {ob.name}; choose Blender")
        if ob.hide_render:
            continue
        if not actor:
            check_static(ob)
            parent=ob.parent
            while parent:
                if parent.type not in ('MESH','EMPTY'):
                    raise ValueError(f"Unsupported parent on {ob.name}; choose Blender")
                check_static(parent)
                parent=parent.parent
        if ob.type in ('EMPTY', 'CAMERA', 'LIGHT', 'SPEAKER', 'LIGHT_PROBE'):
            continue
        if (ob.name not in bpy.context.view_layer.objects or ob.hide_viewport or ob.hide_get()
                or any(c.hide_render or c.hide_viewport for c in ob.users_collection)):
            raise ValueError(f"Ambiguous visibility for {ob.name}; use Blender")
        if not actor and any(slot.material and slot.material.animation_data for slot in ob.material_slots):
            raise ValueError(f"Animated material on {ob.name}; choose Blender")
        yield ob


def geometry(obj, unit, root, dp):
    ob = obj.evaluated_get(dp)
    mesh = ob.to_mesh()
    try:
        mesh.calc_loop_triangles()
        n = len(mesh.loop_triangles)
        if not n:
            raise ValueError(f"Object has no evaluated triangles: {obj.name}")
        xyz = np.empty((len(mesh.vertices), 3), np.float32)
        mesh.vertices.foreach_get("co", xyz.ravel())
        tri = np.empty((n, 3), np.int32)
        mesh.loop_triangles.foreach_get("vertices", tri.ravel())
        mat = np.empty(n, np.int32)
        mesh.loop_triangles.foreach_get("material_index", mat)
        transform = ob.matrix_world if root is None else root.matrix_world.inverted() @ ob.matrix_world
        rot = np.array(BASIS @ transform.to_3x3(), dtype=np.float64)
        pos = np.array(BASIS @ transform.translation)
        # Store metres in both local actor meshes and world set geometry.
        # Parent-relative actor vertices are already expressed in intrinsic metres.
        factor = unit if root is None else 1.0
        world = ((xyz @ rot.T + pos)*factor).astype('<f4')
        if np.linalg.det(rot)<0:
            tri = tri[:, ::-1]
        colors = np.array([tuple(s.material.diffuse_color[:3]) if s.material else (.8,.8,.8)
                           for s in ob.material_slots] or [(.8,.8,.8)], dtype='<f4')
        if not np.isfinite(world).all() or not np.isfinite(colors).all() or mat.max() >= len(colors):
            raise ValueError(f"Invalid geometry or material: {ob.name}")
        # Blender may enumerate equivalent faces in a different order on each build.
        # Rank by coordinates, rotate each face without changing winding, then sort.
        # Equal positions share a rank even when the topology has split vertices.
        world[world == 0] = 0
        colors[colors == 0] = 0
        order = np.lexsort(world.T[::-1])
        points = world[order]
        rank = np.empty(len(world), dtype=np.int32)
        rank[order] = np.cumsum(np.r_[True, np.any(points[1:] != points[:-1], axis=1)], dtype=np.int32)
        del order, points
        start = rank[tri].argmin(axis=1)
        tri = tri[np.arange(n)[:,None], (start[:,None] + np.arange(3)) % 3]
        idx = rank[tri]
        order = np.lexsort((mat,idx[:,2],idx[:,1],idx[:,0]))
        return world[tri[order].ravel()], np.clip(colors[mat[order]],0,1).repeat(3,axis=0)
    finally:
        ob.to_mesh_clear()


def write_glb(path, objects, unit, root=None):
    """Small uncompressed glTF 2.0 profile: positions + linear RGB, unindexed triangles."""
    dp = bpy.context.evaluated_depsgraph_get()
    positions, colors, parts = [], [], []
    total = 0
    for obj in visible_meshes(objects, actor=root is not None):
        p, c = geometry(obj, unit, root, dp)
        total += len(p)//3
        if total > 4_000_000:
            raise ValueError("Too many triangles for lightweight preview; choose Blender")
        parts.append([obj.name, len(p)//3])
        positions.append(p)
        colors.append(c)
    if not positions:
        raise ValueError("Nothing to export: " + path.name)
    p, c = np.concatenate(positions), np.concatenate(colors)
    size = p.nbytes
    doc = {"asset":{"version":"2.0","generator":REVISION}, "scene":0,
           "scenes":[{"nodes":[0]}], "nodes":[{"mesh":0}],
           "meshes":[{"primitives":[{"attributes":{"POSITION":0,"COLOR_0":1},"material":0}],
                      "extras":{"parts":parts}}],
           "materials":[{"doubleSided":True, "pbrMetallicRoughness":{"metallicFactor":0}}],
           "accessors":[{"bufferView":0,"componentType":5126,"count":len(p),"type":"VEC3",
                         "min":p.min(axis=0).tolist(),"max":p.max(axis=0).tolist()},
                        {"bufferView":1,"componentType":5126,"count":len(c),"type":"VEC3"}],
           "buffers":[{"byteLength":size*2}],
           "bufferViews":[{"buffer":0,"byteOffset":offset,"byteLength":size,"target":34962}
                          for offset in (0,size)]}
    head = json.dumps(doc,separators=(',', ':'), allow_nan=False).encode('utf8')
    head += b' ' * (-len(head)%4)
    with path.open('wb') as f:
        f.write(struct.pack("<4s4I", b'glTF',2,28+len(head)+size*2,len(head),0x4e4f534a))
        f.write(head)
        f.write(struct.pack("<I4s",size*2,b'BIN\x00'))
        f.write(p.tobytes())
        f.write(c.tobytes())
    return {"sha256":digest(path),"parts":len(parts),"triangles":total}


def static_scene(scene, unit, out, cache, source):
    def check_layers(layer,hidden=False):
        collection=layer.collection
        hidden=hidden or layer.exclude or layer.hide_viewport or collection.hide_render or collection.hide_viewport
        if getattr(collection, 'animation_data', None) or (hidden and any(not ob.hide_render and ob.type not in
                  ('LIGHT','CAMERA','EMPTY','SPEAKER','LIGHT_PROBE') for ob in collection.objects)):
            raise ValueError(f"Ambiguous collection visibility: {collection.name}; choose Blender")
        for child in layer.children:
            check_layers(child,hidden)
    check_layers(bpy.context.view_layer.layer_collection)
    dest = out/'scene.glb'
    # A linked .blend can change without changing the main file. Do not cache such a scene.
    if not cache or not source or bpy.data.libraries:
        return {**write_glb(dest,scene.objects,unit),"cache_hit":False}
    key = hashlib.sha256(repr((digest(source), unit, bpy.app.version_string, scene.name,
                               bpy.context.view_layer.name, digest(__file__))).encode()).hexdigest()
    cache = Path(cache)/'geometry'/key
    cache.mkdir(parents=True,exist_ok=True)
    src, info = cache/'scene.glb', cache/'info.json'
    if src.is_file() and info.is_file():
        try:
            entry = json.loads(info.read_text(encoding="utf8"))
            if entry["key"] == key and entry["sha256"] == digest(src):
                shutil.copyfile(src,dest)
                if digest(dest)==entry["sha256"]:
                    return {**entry,"cache_hit":True}
        except (ValueError,KeyError,OSError,TypeError):
            pass
    entry = {**write_glb(dest,scene.objects,unit),"key":key}
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        shutil.copyfile(dest,Path(tmp)/src.name)
        write_json(Path(tmp)/info.name,entry)
        os.replace(Path(tmp)/src.name,src)
        os.replace(Path(tmp)/info.name,info)
    return {**entry,"cache_hit":False}


class Capture:
    def __init__(self, scene, actors, unit, clipout, static, backend):
        self.scene, self.unit, self.actors, self.dst = scene, unit, actors, clipout
        scene.frame_set(1)
        bpy.context.view_layer.update()
        self.w, self.h = scene.render.resolution_x, scene.render.resolution_y
        self.track = {"schema":"timeaigc-camera-track/1","width":self.w,"height":self.h,
                      "fps":scene.render.fps, "basis":"metres, Y up, right-handed, row-major 3x4",
                      "actor_ids":list(actors),"frames":[]}
        self.meshes = []
        if static:
            shutil.copyfile(clipout.parent/'scene.glb',clipout/'scene.glb')
            self.meshes.append({"file":"scene.glb","actor":None,**static})
            for i,(key,root) in enumerate(actors.items()):
                name = f"actor-{i:03d}.glb"
                record = write_glb(clipout/name, root.children_recursive,unit,root)
                self.meshes.append(dict(file=name,actor=key,**record))
        self.backend=backend

    def add(self, frame, shot, cam):
        bpy.context.view_layer.update()
        r = self.scene.render
        if r.pixel_aspect_x != r.pixel_aspect_y or r.use_border or r.fps_base != 1:
            raise ValueError("The shared renderer needs square pixels, full frame and integer FPS")
        p = cam.calc_matrix_camera(bpy.context.evaluated_depsgraph_get(),x=self.w,y=self.h)
        fx, fy = p[0][0]*self.w/2, p[1][1]*self.h/2
        if (cam.data.type != 'PERSP' or abs(fx-fy)>1e-3 or abs(p[0][2])+abs(p[1][2])>1e-6
                or not math.isfinite(fx) or fx<=0):
            raise ValueError("Unsupported camera projection")
        row = {"frame":frame-1, "shot":shot["id"],"camera":pose_matrix(cam,self.unit),
               "focal_px":fx, "near":cam.data.clip_start*self.unit, "far":cam.data.clip_end*self.unit,
               "actors":[pose_matrix(obj,self.unit,True) for obj in self.actors.values()]}
        for matrix in row["actors"]:
            if any(abs(math.hypot(*matrix[k:k+3]) - 1) > 1e-4 for k in (0,4,8)):
                raise ValueError("Actor pose must be rigid after unit conversion")
        self.track["frames"].append(row)

    def finish(self):
        write_json(self.dst/'motion.json',self.track)
        write_json(self.dst/'bundle.json',{"schema":"timeaigc-render-bundle/1","backend":self.backend,
                   "motion_sha256":digest(self.dst/'motion.json'),"meshes":self.meshes,
                   "blender":bpy.app.version_string, "exporter_sha256":digest(__file__)})
