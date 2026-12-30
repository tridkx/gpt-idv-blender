"""Session-local Blender motion browser for the project's costume files."""

from contextlib import closing
from functools import lru_cache
import json
import math
from pathlib import Path
import sqlite3
import sys

import bpy
from mathutils import Matrix, Vector

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from motion_codec import decode, rotation  # noqa: E402

DB = ROOT / "library_cache/motions.sqlite"
LABELS = {
    "idle": "待机",
    "walk": "行走",
    "run": "跑步",
    "attack": "攻击",
    "show": "展示",
    "emotion": "表情",
    "fear": "受伤",
    "squat": "蹲下",
    "jump": "跳跃",
    "dance": "舞蹈",
    "sleep": "睡眠",
    "sit": "坐下",
}


def database():
    return closing(sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True))


def primary():
    mesh = next(
        (
            o
            for o in bpy.context.scene.objects
            if o.get("costume_field") == "model_path" and o.parent and o.parent.type == "ARMATURE"
        ),
        None,
    )
    if mesh is None:
        raise ValueError("未找到带骨架的时装主体")
    return mesh, mesh.parent


def compatible(names, links, parents):
    tree = {n: names[k] if k >= 0 else None for n, k in zip(names, links)}
    missing = tree.keys() - parents.keys()
    if parents.keys() - tree.keys() or any(not n.endswith("nub") for n in missing):
        return False
    for name, parent in parents.items():
        if tree[name] != parent:
            # Deer mesh and skeleton attach this auxiliary bone to different joints.
            if (name, parent, tree[name]) != ("biped_bone06", "biped_l_thigh", "biped_l_calf"):
                return False
    return True


def find_clips(mesh, rig):
    resource = mesh["resource"]
    hierarchy = tuple(sorted((b.name, b.parent.name if b.parent else None) for b in rig.data.bones))
    return matching_rows(resource.rsplit("/", 1)[0] + "/", hierarchy)


@lru_cache(maxsize=64)
def matching_rows(resource, hierarchy):
    group = "/".join(resource.split("/")[:3]) + "/"
    parents = dict(hierarchy)
    rows = []
    with database() as db:
        for path, names, links in db.execute("SELECT * FROM rigs WHERE path GLOB ?", (group + "*",)):
            if "/separate_dir/" in path and not resource.startswith(path.rsplit("/", 1)[0] + "/"):
                continue
            names = json.loads(names)
            if not compatible(names, json.loads(links), parents):
                continue
            rows.extend(
                db.execute(
                    """SELECT name,path FROM clips JOIN checks USING(path)
                                    WHERE rig=? AND status='ok'""",
                    (path,),
                )
            )
    priority = {"idle": 0, "walk": 1, "run": 2}
    return sorted(rows, key=lambda row: (priority.get(row[0], 3), *row))


def add_keys(bag, bone, prop, pairs):
    if not pairs:
        return
    for index in range(len(pairs[0][1])):
        curve = bag.fcurves.new(bone.path_from_id(prop), index=index, group_name=bone.name)
        curve.keyframe_points.add(len(pairs))
        curve.keyframe_points.foreach_set("co", [v for t, row in pairs for v in (1 + t, row[index])])
        for point in curve.keyframe_points:
            point.interpolation = "LINEAR"
        curve.update()


def make_action(rig, path):
    with database() as db:
        data, names, links = db.execute(
            """SELECT data,names,parents FROM clips c JOIN rigs r ON c.rig=r.path
                                    WHERE c.path=?""",
            (path,),
        ).fetchone()
    names, links = json.loads(names), json.loads(links)
    fps, duration, tracks = decode(data, names)
    parents = {b.name: b.parent.name if b.parent else None for b in rig.data.bones}
    if not compatible(names, links, parents):
        raise ValueError("骨架不匹配")
    source_parents = {n: names[k] if k >= 0 else None for n, k in zip(names, links)}
    up = Matrix.Rotation(math.pi / 2, 4, "X")
    action = bpy.data.actions.new(Path(path).stem)
    try:
        slot = action.slots.new("OBJECT", rig.name)
        bag = action.layers.new("Motion").strips.new(type="KEYFRAME").channelbags.new(slot)
        for bone in rig.pose.bones:
            if bone.name not in tracks or source_parents[bone.name] != parents[bone.name]:
                continue
            loc, scale, rot = tracks[bone.name]
            parent = bone.parent.bone.matrix_local if bone.parent else up
            inverse = bone.bone.matrix_local.inverted() @ parent
            add_keys(bag, bone, "location", [(t, inverse @ Vector(v)) for t, *v in loc])
            add_keys(bag, bone, "scale", [(t, v) for t, *v in scale])
            rotations = []
            for t, word in rot:
                q = inverse.to_quaternion() @ rotation(word)
                if rotations and rotations[-1][1].dot(q) < 0:
                    q.negate()
                rotations.append((t, q))
            add_keys(bag, bone, "rotation_quaternion", rotations)
        if not bag.fcurves:
            raise ValueError("空动作")
        action["motion_path"] = path
        action["motion_fps"] = fps
        action["motion_duration"] = duration
        action.use_fake_user = True
        return action
    except Exception:
        bpy.data.actions.remove(action)
        raise


def apply_motion(path):
    mesh, rig = primary()
    anim = rig.animation_data_create()
    if anim.nla_tracks:
        raise ValueError("该工程已有 NLA 轨道，请用原时装创建副本")
    action = next((a for a in bpy.data.actions if a.get("motion_path") == path), None)
    if action is None:
        action = make_action(rig, path)
    if anim.action and anim.action != action:
        anim.action.use_fake_user = True
    anim.action = None
    for bone in rig.pose.bones:
        bone.rotation_mode = "QUATERNION"
        bone.matrix_basis = Matrix.Identity(4)
    anim.action = action
    anim.action_slot = action.slots[0]
    scene = bpy.context.scene
    fps = action["motion_fps"]
    scene.render.fps = round(fps)
    scene.render.fps_base = round(fps) / fps
    scene.frame_start = 1
    scene.frame_end = 1 + action["motion_duration"]
    scene.frame_set(1)
    return action


class IDV_Item(bpy.types.PropertyGroup):
    path: bpy.props.StringProperty()


class IDV_OT_load(bpy.types.Operator):
    bl_idname = "idv.load_motion"
    bl_label = "加载所选动作"
    bl_options = {"UNDO"}
    index: bpy.props.IntProperty(default=-1)

    def execute(self, context):
        wm = context.window_manager
        try:
            if self.index >= 0:
                wm.idv_index = self.index
            apply_motion(wm.idv_list[wm.idv_index].path)
        except Exception as exc:
            self.report({"ERROR"}, f"动作加载失败：{exc}")
            return {"CANCELLED"}
        return {"FINISHED"}


class IDV_PT_motion(bpy.types.Panel):
    bl_label = "角色动作库"
    bl_category = "动作库"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"

    def draw(self, context):
        layout = self.layout
        wm = context.window_manager
        if bpy.data.filepath != wm.idv_file:
            layout.label(text="请从动作库入口重新打开时装")
            return
        layout.label(text=f"匹配动作 {len(wm.idv_list)} 条")
        if not wm.idv_list:
            layout.label(text="当前主骨架无匹配动作")
            return
        quick = layout.row(align=True)
        for i in range(min(3, len(wm.idv_list))):
            name = Path(wm.idv_list[i].path).stem
            if name in ("idle", "walk", "run"):
                quick.operator("idv.load_motion", text=LABELS[name]).index = i
        layout.template_list("UI_UL_list", "idv", wm, "idv_list", wm, "idv_index", rows=9)
        layout.label(text="展开列表下方的小三角可搜索")
        layout.operator("idv.load_motion", icon="ACTION")
        layout.operator("screen.animation_play", text="播放 / 暂停", icon="PLAY")
        layout.operator("wm.save_mainfile", text="保存当前工程", icon="FILE_TICK")
        rig = primary()[1]
        if rig.animation_data and rig.animation_data.action:
            layout.label(text="当前动作 " + rig.animation_data.action.name)


def register():
    for cls in (IDV_Item, IDV_OT_load, IDV_PT_motion):
        bpy.utils.register_class(cls)
    wmtype = bpy.types.WindowManager
    wmtype.idv_list = bpy.props.CollectionProperty(type=IDV_Item)
    wmtype.idv_index = bpy.props.IntProperty(default=0)
    wmtype.idv_file = bpy.props.StringProperty()
    wm = bpy.context.window_manager
    wm.idv_file = bpy.data.filepath
    mesh, rig = primary()
    rows = find_clips(mesh, rig)
    current = rig.animation_data.action if rig.animation_data else None
    for i, (name, path) in enumerate(rows):
        item = wm.idv_list.add()
        label = LABELS.get(name.split("_")[0], "")
        item.name = (label + "  " + name).strip()
        item.path = path
        if current and current.get("motion_path") == path:
            wm.idv_index = i
    if rows and not (rig.animation_data and rig.animation_data.action):
        try:
            apply_motion(rows[0][1])
        except Exception as exc:
            print("Initial motion:", exc)
    for area in bpy.context.screen.areas:
        if area.type == "VIEW_3D":
            area.spaces.active.show_region_ui = True
            area.spaces.active.overlay.show_outline_selected = False
    if not bpy.app.background:
        bpy.app.timers.register(show_panel, first_interval=0.6)


def show_panel():
    for area in bpy.context.screen.areas:
        if area.type == "VIEW_3D":
            for region in area.regions:
                if region.type == "UI":
                    region.active_panel_category = "动作库"
                    area.tag_redraw()


if __name__ == "__main__":
    register()
