"""Render comparable Workbench and EEVEE thumbnails of the saved default outfit."""

import json
import os
from pathlib import Path

import bpy
from mathutils import Vector

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/"library_cache"/"visibility-previews"


def render(file, key):
    bpy.ops.wm.open_mainfile(filepath=str(file), load_ui=False)
    scene = bpy.context.scene
    primary = next(o for o in scene.objects if o.get("costume_field")=="model_path")
    points = [primary.matrix_world @ Vector(v) for v in primary.bound_box]
    # Leave headroom for socket models whose bounding boxes are separate.
    center = sum(points,Vector())/8
    width = max(v.x for v in points)-min(v.x for v in points)
    height = max(v.z for v in points)-min(v.z for v in points)
    center.z += height*.07
    rotation = Vector((.04,1,-.02)).to_track_quat("-Z","Y")
    cam = bpy.data.cameras.new("QA")
    cam.type = "ORTHO"
    cam.ortho_scale = max(height*1.32,width*1.65,.1)
    obj = bpy.data.objects.new("QA",cam)
    scene.collection.objects.link(obj)
    obj.rotation_euler = rotation.to_euler()
    obj.location = center-rotation@Vector((0,0,-2*cam.ortho_scale))
    cam.clip_end = 8*cam.ortho_scale+10
    scene.camera = obj
    scene.render.resolution_x,scene.render.resolution_y = 100,150
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = True
    world = bpy.data.worlds.new("QA light")
    scene.world = world
    env = world.node_tree.nodes.new("ShaderNodeTexEnvironment")
    studio = Path(bpy.utils.system_resource("DATAFILES",path="studiolights/world"))
    env.image = bpy.data.images.load(str(studio/"forest.exr"))
    world.node_tree.links.new(env.outputs["Color"],world.node_tree.nodes.get("Background").inputs["Color"])
    for mode,engine in (("solid","BLENDER_WORKBENCH"),("material","BLENDER_EEVEE")):
        scene.render.engine = engine
        scene.display.shading.color_type = "TEXTURE"
        scene.display.shading.light = "STUDIO"
        scene.render.filepath = str(OUT/f"{key}-{mode}.png")
        bpy.ops.render.render(write_still=True)


if __name__=="__main__":
    OUT.mkdir(parents=True,exist_ok=True)
    for key in os.environ["IDV_COSTUME_IDS"].split(","):
        rec = json.loads((ROOT/"catalog"/"verification"/(key+".json")).read_bytes())
        file = ROOT/rec["file"]
        if all((OUT/f"{key}-{mode}.png").exists() and
               (OUT/f"{key}-{mode}.png").stat().st_mtime_ns >= file.stat().st_mtime_ns
               for mode in ("solid","material")):continue
        render(file,key)
