"""Assemble the mobile Perfumer mesh and render a material preview."""

import json
import os
import sys
from pathlib import Path
from xml.etree import ElementTree as ET

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build_sample import ROOT, make_mesh, make_rig, prepared_sample_materials

NAME = "xiangshuishi_e_buzai"
ASSETS = ROOT / "assets" / NAME
MODELS = ROOT / "models"


def texture(nodes, file, x, y, color=False):
    image = bpy.data.images.load(str(ASSETS / file), check_existing=True)
    if not color:
        image.colorspace_settings.name = "Non-Color"
    if not image.packed_file:
        image.pack()
    node = nodes.new("ShaderNodeTexImage")
    node.image = image
    node.location = (x, y)
    return node


def make_material(file):
    root = ET.parse(ASSETS / file)
    mat = bpy.data.materials.new(file.removesuffix("-default_upgraded.mtl"))
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    link = mat.node_tree.links.new
    shader = nodes.get("Principled BSDF")
    params = {p.tag: p.get("Value") for p in root.findall(".//ParamTable/*")}
    if "Tex0" not in params:
        rgba = tuple(float(v) for v in params["u_color"].split(","))
        shader.inputs["Base Color"].default_value = rgba
        shader.inputs["Metallic"].default_value = 0.32
        shader.inputs["Roughness"].default_value = 0.15
        return mat
    part = Path(params["Tex0"].replace("\\", "/")).stem.removesuffix("_diff")
    base = texture(nodes, part + "_diff.png", -640, 330, color=True)
    link(base.outputs["Color"], shader.inputs["Base Color"])
    normal = texture(nodes, part + "_nor.png", -640, -650)
    normal_map = nodes.new("ShaderNodeNormalMap")
    normal_map.location = (-235, -590)
    normal_map.inputs["Strength"].default_value = 0.55
    link(normal.outputs["Color"], normal_map.inputs["Color"])
    link(normal_map.outputs["Normal"], shader.inputs["Normal"])
    mask = texture(nodes, part + "_mask.png", -640, 25)
    split = nodes.new("ShaderNodeSeparateColor")
    split.location = (-275, 25)
    link(mask.outputs["Color"], split.inputs["Color"])
    link(split.outputs["Red"], shader.inputs["Metallic"])
    shader.inputs["Roughness"].default_value = 0.57
    mode = root.find(".//TransparentMode").get("TransparentMode")
    if mode in ("2", "4"):
        opacity = nodes.new("ShaderNodeSeparateColor")
        opacity.location = (-275, -235)
        link(normal.outputs["Color"], opacity.inputs["Color"])
        link(opacity.outputs["Blue"], shader.inputs["Alpha"])
    nodes.active = base
    return mat


def area_light(name, position, target, power, size):
    light = bpy.data.lights.new(name, "AREA")
    light.energy = power
    light.shape = "DISK"
    light.size = size
    obj = bpy.data.objects.new(name, light)
    bpy.context.collection.objects.link(obj)
    obj.location = position
    obj.rotation_euler = (target - obj.location).to_track_quat("-Z", "Y").to_euler()


bpy.ops.wm.read_factory_settings(use_empty=True)
model = json.loads(Path(os.environ["IDV_MESH_JSON"]).read_text(encoding="utf-8"))
group = ET.parse(ASSETS / f"{NAME}.mtg").find("MaterialGroup")
submeshes = ET.parse(ASSETS / f"{NAME}.gim").find("SubMesh")
materials = prepared_sample_materials("7217",NAME) or [make_material(group[int(sub.get("MtlIdx"))].get("Path").split("\\")[-1]) for sub in submeshes]
obj = make_mesh(model["mesh"], NAME, materials)
rig = make_rig(obj, model["bones"])
obj["costume"] = "调香师 · 今夜不再"
scene = bpy.context.scene
target = Vector((0, 0, 9.35))
rotation = Vector((-0.12, 1, -0.025)).to_track_quat("-Z", "Y")
for area in bpy.context.screen.areas:
    if area.type == "VIEW_3D":
        space = area.spaces.active
        space.region_3d.view_location = target
        space.region_3d.view_rotation = rotation
        space.region_3d.view_distance = 31
        space.region_3d.view_perspective = "ORTHO"
        space.shading.type = "MATERIAL"
        space.overlay.show_overlays = False
bpy.context.view_layer.objects.active = obj
obj.select_set(True)
scene.world = bpy.data.worlds.new("Studio")
scene.world.use_nodes = True
scene.world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.34, 0.34, 0.34, 1)
scene.view_settings.view_transform = "AgX"
MODELS.mkdir(exist_ok=True)
bpy.context.preferences.filepaths.save_version = 0
bpy.ops.wm.save_as_mainfile(filepath=str(MODELS / f"{NAME}.blend"))

camera = bpy.data.cameras.new("Preview")
camera.type = "ORTHO"
camera.ortho_scale = 20.5
cam = bpy.data.objects.new("Preview", camera)
scene.collection.objects.link(cam)
cam.location = target - rotation @ Vector((0, 0, -35))
cam.rotation_euler = rotation.to_euler()
scene.camera = cam
area_light("Softbox", (-11, -17, 24), target, 5200, 13)
area_light("Fill", (9, -12, 15), target, 2400, 12)
area_light("Rim", (5, 6, 20), target, 3600, 9)
scene.render.engine = "CYCLES"
scene.cycles.samples = 24
scene.cycles.use_denoising = True
scene.render.resolution_x = 630
scene.render.resolution_y = 880
scene.render.resolution_percentage = 100
scene.render.filepath = str(MODELS / f"{NAME}.png")
bpy.ops.render.render(write_still=True)
