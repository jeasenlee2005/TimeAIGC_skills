"""Blender background worker. Render only the requested frames from a saved, audited project."""
import bpy
import sys
from pathlib import Path
import json
import math
from itertools import groupby

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parent))
from build_scene import pose
from render_bundle import pose_matrix

root,dest=[Path(p) for p in sys.argv[sys.argv.index("--")+1:]]
work=json.loads((dest/"work.json").read_text(encoding="utf8"))
unit=work["unit"]
track=json.loads((root/"motion.json").read_text(encoding="utf8"))
bpy.ops.wm.open_mainfile(filepath=str(root/"previs.blend"),load_ui=False,use_scripts=False)
scene=bpy.context.scene
r=scene.render
if (r.resolution_x,r.resolution_y,r.resolution_percentage)!=(track["width"],track["height"],100):
    raise ValueError("Unexpected saved render dimensions")
if r.engine not in ("BLENDER_WORKBENCH","BLENDER_WORKBENCH_NEXT"):
    raise ValueError("Quick take needs the saved Blender Workbench shot")
r.use_file_extension=True
r.image_settings.file_format="PNG"
r.image_settings.compression=12
# Never write compositor file nodes, video strips or the source project.
r.use_compositing=False
r.use_sequencer=False
objects=[bpy.data.objects[name] for name in track["actor_ids"]]
markers={m.name:m.camera for m in scene.timeline_markers if m.camera}
for cam in markers.values():
    cam.animation_data_clear()
    cam.data.animation_data_clear()
# Bake in memory, verify all selected poses, then render each contiguous range in one pass.
poses=[]
rows=work['rows']
for row in rows:
    f=row["frame"]
    cam=markers[track["frames"][f]["shot"]]
    pose(cam,row["camera"],unit)
    cam.keyframe_insert("location",frame=f+1)
    cam.keyframe_insert("rotation_quaternion",frame=f+1)
    cam.data.keyframe_insert("lens",frame=f+1)
for i,row in enumerate(rows):
    f=row["frame"]
    old=track["frames"][f]
    scene.frame_set(f+1)
    cam=markers[old["shot"]]
    scene.camera=cam
    bpy.context.view_layer.update()
    if any(math.dist(pose_matrix(a,unit,True),b)>2e-5 for a,b in zip(objects,old["actors"])):
        raise ValueError("Actor motion changed")
    if math.dist(pose_matrix(cam,unit),row["pose"])>2e-5 or abs(cam.data.lens-row["camera"]["lens"])>.0001:
        raise ValueError("Camera differs from trial plan at frame "+str(f))
    poses.append(f)
r.filepath=str(dest/"frames"/"anim#####")
r.use_overwrite=True
scene.frame_step=1
for _,group in groupby(enumerate(poses),key=lambda row:row[1]-row[0]):
    block=list(group)
    scene.frame_end=block[-1][1]+1
    scene.frame_start=block[0][1]+1
    scene.frame_set(scene.frame_start)
    scene.camera=markers[track["frames"][scene.frame_start-1]["shot"]]
    bpy.ops.render.render(animation=True)
for i,f in enumerate(poses):
    (dest/"frames"/f"anim{f+1:05d}.png").rename(dest/"frames"/f"{i+1:05d}.png")
(dest/"rendered.json").write_text(json.dumps({"frames":poses,"engine":r.engine,"version":bpy.app.version_string}),encoding="utf8")
