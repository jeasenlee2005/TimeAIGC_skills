"""Inside Blender only. Read a saved native take to make transient viewport meshes."""
import sys
from pathlib import Path
import json
import bpy

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from render_bundle import write_glb, pose_matrix
from math import dist

root, out = [Path(p) for p in sys.argv[sys.argv.index("--")+1:]]
track = json.loads((root/"motion.json").read_text(encoding="utf8"))
unit = json.loads((root/"render-evidence.json").read_text(encoding="utf8"))["scene_units"]["meters_per_blender_unit"]
bpy.ops.wm.open_mainfile(filepath=str(root/"previs.blend"), load_ui=False, use_scripts=False)
scene = bpy.context.scene
scene.frame_set(1)
bpy.context.view_layer.update()
exclude = set()
for i, name in enumerate(track["actor_ids"]):
    actor = bpy.data.objects[name]
    if dist(pose_matrix(actor, unit, True), track["frames"][0]["actors"][i]) > 2e-5:
        raise ValueError("Actor and motion rows differ")
    exclude.update([actor, *actor.children_recursive])
    write_glb(out/f"actor-{i:03d}.glb", actor.children_recursive, unit, actor)
objects = [obj for obj in scene.objects if obj not in exclude and obj.type not in ("CAMERA", "LIGHT")]
write_glb(out/"scene.glb", objects, unit)
