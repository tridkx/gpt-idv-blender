"""Build the editable Blender scene from extract_sample.py output."""

import json
import math
import os
import sys
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parents[1]
NAME = "detective_e_kenan"
ASSETS = ROOT / "assets" / NAME
OUT = ROOT / "models"
UP = Matrix.Rotation(math.pi / 2, 4, "X")


def make_material(part):
    material = bpy.data.materials.new(part)
    material.use_nodes = True
    if part in ("body", "head"):
        nodes = material.node_tree.nodes
        color = nodes.new("ShaderNodeTexImage")
        color.image = bpy.data.images.load(str(ASSETS / f"{NAME}_{part}_diff.tga"))
        color.image.pack()
        color.location = (-320, 280)
        shader = nodes.get("Principled BSDF")
        material.node_tree.links.new(color.outputs["Color"], shader.inputs["Base Color"])
        nodes.active = color
        shader.inputs["Roughness"].default_value = 0.8
    return material


def prepared_sample_materials(key, model_name):
    job=ROOT/"library_cache"/"jobs"/(key+".json")
    if not job.exists():return None
    part=next(p for p in json.loads(job.read_bytes())["parts"] if p["field"]=="model_path")
    if Path(part["path"]).stem!=model_name:return None
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    from build_library import material
    return [material(desc) for desc in part["materials"]]


def make_mesh(data, name, materials):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata([UP @ Vector(pos) for pos in data["position"]], [], data["face"])
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    uv = mesh.uv_layers.new(name="UVMap")
    for loop in mesh.loops:
        u, v = data["uv"][loop.vertex_index]
        uv.data[loop.index].uv = (u, 1.0 - v)
    offset = 0
    for index, (section, material) in enumerate(zip(data["extra"], materials, strict=True)):
        mesh.materials.append(material)
        for poly in mesh.polygons[offset:offset + section[1]]:
            poly.material_index = index
            poly.use_smooth = True
        offset += section[1]
    assert offset == len(mesh.polygons)
    mesh.normals_split_custom_set_from_vertices([UP @ Vector(n) for n in data["normal"]])
    return obj


def make_rig(obj, data):
    armature = bpy.data.armatures.new(obj.name)
    rig = bpy.data.objects.new("Armature", armature)
    bpy.context.collection.objects.link(rig)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    assigned_names = []
    for name, rows in zip(data["names"], data["matrix"], strict=True):
        transform = UP @ Matrix(rows).transposed()
        bone = armature.edit_bones.new(name or f"unnamed_{len(assigned_names)}")
        assigned_names.append(bone.name)
        bone.head = transform.translation
        bone.tail = bone.head + transform.to_3x3().col[1].normalized() * 0.25
        bone.align_roll(transform.to_3x3().col[2].normalized())
    for name, parent in zip(assigned_names, data["parent_connections"], strict=True):
        if parent >= 0:
            armature.edit_bones[name].parent = armature.edit_bones[assigned_names[parent]]
    bpy.ops.object.mode_set(mode="OBJECT")
    groups = [obj.vertex_groups.new(name=name) for name in assigned_names]
    for vertex, (joints, weights) in enumerate(zip(data["joints"], data["weights"], strict=True)):
        for joint, weight in zip(joints, weights, strict=True):
            if weight > 0:
                groups[joint].add([vertex], weight, "ADD")
    modifier = obj.modifiers.new("Armature", "ARMATURE")
    modifier.object = rig
    obj.parent = rig
    armature.display_type = "STICK"
    rig.hide_set(True)
    return rig


def main():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    data = json.loads(Path(os.environ["IDV_MESH_JSON"]).read_text(encoding="utf-8"))
    materials = prepared_sample_materials("703",NAME) or [make_material(part) for part in ("body", "head", "weapon", "weapon01")]
    obj = make_mesh(data["mesh"], NAME, materials)
    rig = make_rig(obj, data["bones"])
    scene = bpy.context.scene
    target = Vector((1.6, 0, 5.1))
    rotation = Vector((0.08, 1, -0.035)).to_track_quat("-Z", "Y")
    for area in bpy.context.screen.areas:
        if area.type == "VIEW_3D":
            space = area.spaces.active
            space.region_3d.view_rotation = rotation
            space.region_3d.view_location = target
            space.region_3d.view_distance = 19
            space.region_3d.view_perspective = "ORTHO"
            space.overlay.show_overlays = False
            space.shading.color_type = "TEXTURE"
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    OUT.mkdir(exist_ok=True)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(OUT / (NAME + ".blend")))

    # The preview camera only exists in the rendering session.
    camera = bpy.data.cameras.new("Preview")
    camera.type = "ORTHO"
    camera.ortho_scale = 13.8
    cam = bpy.data.objects.new("Preview", camera)
    scene.collection.objects.link(cam)
    cam.location = target - rotation @ Vector((0, 0, -28))
    cam.rotation_euler = rotation.to_euler()
    scene.camera = cam
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.color_type = "TEXTURE"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.show_shadows = False
    scene.display.shading.background_type = "WORLD"
    scene.world = bpy.data.worlds.new("Preview background")
    scene.world.color = (0.14, 0.15, 0.17)
    scene.view_settings.view_transform = "Standard"
    scene.render.resolution_x = 800
    scene.render.resolution_y = 720
    scene.render.resolution_percentage = 100
    scene.render.filepath = str(OUT / (NAME + ".png"))
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
