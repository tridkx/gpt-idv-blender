"""Run in Blender to build and reopen each prepared costume project."""

import ast
import hashlib
import json
import os
import re
import sys
import time
import traceback
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

sys.path.insert(0,str(Path(__file__).resolve().parent))
from build_sample import ROOT, UP, make_mesh, make_rig

CACHE=ROOT/"library_cache"
LIBRARY=ROOT/"角色时装"
RESULTS=ROOT/"catalog"/"verification"


def clean(name):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "·", re.sub(r"#c[0-9a-fA-F]{6}|#n","",name)).strip(" .") or "未命名"


def heron_hem(nodes, link, mask):
    # The skirt and sleeves share a slot. Adjust the lower skirt only, in mesh space.
    coords=nodes.new("ShaderNodeTexCoord")
    xyz=nodes.new("ShaderNodeSeparateXYZ")
    link(coords.outputs["Generated"],xyz.inputs[0])
    height=nodes.new("ShaderNodeMapRange")
    height.label="裙摆范围 · 模型高度"
    height.inputs["From Min"].default_value=.42
    height.inputs["From Max"].default_value=.61
    height.inputs["To Min"].default_value=1
    height.inputs["To Max"].default_value=0
    link(xyz.outputs["Z"],height.inputs["Value"])
    hem=nodes.new("ShaderNodeMapRange")
    hem.label="裙摆透明度 · 将 From Min 调为 0 可恢复原遮罩"
    hem.inputs["From Min"].default_value=.52
    link(mask,hem.inputs["Value"])
    mix=nodes.new("ShaderNodeMix")
    mix.data_type="FLOAT"
    link(height.outputs["Result"],mix.inputs[0])
    link(mask,mix.inputs[2])
    link(hem.outputs["Result"],mix.inputs[3])
    for node,xy in zip((coords,xyz,height,hem,mix),((-980,-800),(-770,-800),(-560,-800),(-560,-1040),(-320,-800))):
        node.location=xy
    return mix.outputs[0]


def ghost_opacity(nodes,link,base,texture,shader,params):
    geometry=nodes.new("ShaderNodeNewGeometry")
    dot=nodes.new("ShaderNodeVectorMath")
    dot.operation="DOT_PRODUCT"
    link(geometry.outputs["Incoming"],dot.inputs[0])
    link(geometry.outputs["Normal"],dot.inputs[1])
    def math_node(operation,a,b=None):
        node=nodes.new("ShaderNodeMath")
        node.operation=operation
        for i,value in enumerate((a,b)):
            if isinstance(value,(int,float)):
                node.inputs[i].default_value=value
            elif value is not None:
                link(value,node.inputs[i])
        return node.outputs[0]
    facing=math_node("SUBTRACT",1,math_node("ABSOLUTE",dot.outputs["Value"]))
    view=math_node("POWER",facing,params["power"])
    width=max(.0001,params["width"])
    ramp=nodes.new("ShaderNodeMapRange")
    ramp.inputs["From Min"].default_value=1-width
    link(view,ramp.inputs["Value"])
    gate=math_node("LESS_THAN",1-params["range"]-1e-6,view)
    split=nodes.new("ShaderNodeSeparateColor")
    link(texture.outputs["Color"],split.inputs[0])
    rim=math_node("MULTIPLY",math_node("MULTIPLY",gate,ramp.outputs["Result"]),split.outputs["Red"])
    shader.inputs["Emission Color"].default_value=(*params["color"][:3],1)
    link(math_node("MULTIPLY",rim,params["intensity"]),shader.inputs["Emission Strength"])
    return math_node("ADD",base,math_node("MULTIPLY",math_node("SUBTRACT",1,base),rim))


def material(desc):
    name=Path(desc["path"]).stem
    mat=bpy.data.materials.new(name)
    mat["game_material"]=desc["path"]
    mat.use_nodes=True
    nodes=mat.node_tree.nodes
    link=mat.node_tree.links.new
    shader=nodes.get("Principled BSDF")
    shader.inputs["Roughness"].default_value=0.6
    color=desc.get("color")
    if color:
        vals=[float(x) for x in color.split(",")]
        if len(vals)>=3:shader.inputs["Base Color"].default_value=(*vals[:3],1)
    color_node=None
    textures={}
    separate={}
    tech=desc.get("technique")
    for n,(channel,file) in enumerate(desc["images"].items()):
        img=bpy.data.images.load(str(CACHE/file),check_existing=True)
        color_texture=channel in ("Tex0","TexDiffuse")
        if not color_texture:img.colorspace_settings.name="Non-Color"
        if tech:img.alpha_mode="CHANNEL_PACKED"
        if not img.packed_file:img.pack()
        tex=nodes.new("ShaderNodeTexImage")
        tex.image=img
        textures[channel]=tex
        tex.label=channel
        tex.location=(-600,300-280*n)
        if color_texture:
            link(tex.outputs["Color"],shader.inputs["Base Color"])
            color_node=tex
        elif channel=="TexNormal":
            node=nodes.new("ShaderNodeNormalMap")
            node.inputs["Strength"].default_value=0.55
            node.location=(-270, -40)
            if tech:
                # NeoX uses R/G for tangent-space slopes and B for a separate scalar.
                split=nodes.new("ShaderNodeSeparateColor")
                split.location=(-390,-260)
                separate[channel]=split
                link(tex.outputs["Color"],split.inputs["Color"])
                normal=nodes.new("ShaderNodeCombineColor")
                normal.location=(-180,-260)
                normal.inputs["Blue"].default_value=1
                link(split.outputs["Red"],normal.inputs["Red"])
                link(split.outputs["Green"],normal.inputs["Green"])
                link(normal.outputs["Color"],node.inputs["Color"])
            else:
                link(tex.outputs["Color"],node.inputs["Color"])
            link(node.outputs["Normal"],shader.inputs["Normal"])
        elif channel=="TexMetal":
            split=nodes.new("ShaderNodeSeparateColor")
            link(tex.outputs["Color"],split.inputs["Color"])
            link(split.outputs["Red"],shader.inputs["Metallic"])
            if tech:link(split.outputs["Blue"],shader.inputs["Roughness"])
        elif not tech and channel=="TexReflection" and desc.get("blend_mode") in ("2","4") and "mask01" in str(desc.get("reflection","")):
            remap=nodes.new("ShaderNodeMapRange")
            remap.inputs["To Min"].default_value=.12
            link(tex.outputs["Color"],remap.inputs["Value"])
            link(remap.outputs["Result"],shader.inputs["Alpha"])
    if tech:
        mat["game_technique"]=tech
        opacity=desc.get("opacity")
        if opacity:
            slot=opacity["slot"]
            if opacity["component"]=="A":
                alpha=textures[slot].outputs["Alpha"]
            else:
                if slot not in separate:
                    separate[slot]=nodes.new("ShaderNodeSeparateColor")
                    link(textures[slot].outputs["Color"],separate[slot].inputs["Color"])
                alpha=separate[slot].outputs[{"B":"Blue","R":"Red"}[opacity["component"]]]
            if desc.get("ghost_rim"):
                alpha=ghost_opacity(nodes,link,alpha,textures["TexAlpha"],shader,desc["ghost_rim"])
            if opacity["threshold"]:
                clip=nodes.new("ShaderNodeMath")
                clip.operation="LESS_THAN"
                clip.inputs[0].default_value=(opacity["threshold"]-.5)/255
                link(alpha,clip.inputs[1])
                alpha=clip.outputs[0]
            if desc["path"].endswith("/cp_e_fulei/cp_e_fulei_cp_e_fulei_body_03_upgraded.mtl"):
                alpha=heron_hem(nodes,link,alpha)
            if tech=="starry_sky":
                emission=nodes.new("ShaderNodeEmission")
                link(color_node.outputs["Color"],emission.inputs["Color"])
                link(alpha,emission.inputs["Strength"])
                add=nodes.new("ShaderNodeAddShader")
                link(emission.outputs[0],add.inputs[0])
                link(nodes.new("ShaderNodeBsdfTransparent").outputs[0],add.inputs[1])
                link(add.outputs[0],nodes.get("Material Output").inputs["Surface"])
            else:
                link(alpha,shader.inputs["Alpha"])
        preview=nodes.new("ShaderNodeTexImage")
        preview.image=bpy.data.images.load(str(CACHE/desc["solid_texture"]),check_existing=True)
        if not preview.image.packed_file:preview.image.pack()
        preview.label="Solid · 颜色与可见范围"
        preview.location=(-900,300)
        nodes.active=preview
    elif color_node:nodes.active=color_node
    return mat


def load_part(part,mats):
    with np.load(CACHE/part["geometry"],allow_pickle=False) as raw:
        mesh={k:raw[k].tolist() for k in ("position","face","normal","extra","uv")}
        slots=[]
        for desc in part["materials"]:
            if desc["path"] not in mats:mats[desc["path"]]=material(desc)
            slots.append(mats[desc["path"]])
        if len(mesh["extra"])!=len(slots):raise ValueError(f"mesh {len(mesh['extra'])} sections / GIM {len(slots)} slots")
        obj=make_mesh(mesh,Path(part["path"]).stem,slots)
        obj["resource"]=part["path"]
        obj["costume_field"]=part["field"]
        obj["material_group"]=part["mtg"]
        names=raw["names"].tolist()
        rig=None
        if names:
            bones={k:raw[k].tolist() for k in ("matrix","joints","weights")}
            bones.update(names=names,parent_connections=raw["parents"].tolist())
            # Some source bones have weightless sentinel indices.
            rig=make_rig(obj,bones)
        return obj,rig


def socket_matrix(desc,primary_rig):
    translate=Vector(ast.literal_eval(desc.get("LocalPosition") or "[0,0,0]"))
    x,y,z,w=ast.literal_eval(desc.get("LocalRotation") or "[0,0,0,1]")
    scale=Vector(ast.literal_eval(desc.get("LocalScale") or "[1,1,1]"))
    local=Matrix.LocRotScale(translate,Quaternion((w,x,y,z)),scale)
    bone_name=(desc.get("BindingBone") or "").replace(" ","_")
    if bone_name and primary_rig:
        bone=primary_rig.data.bones.get(bone_name)
        if bone:return bone.matrix_local @ local @ UP.inverted()
    return UP @ local @ UP.inverted()


def build(job,dest):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene=bpy.context.scene
    scene["时装ID"]=job["id"]
    scene["角色"]=job["role"]
    scene["时装"]=job["name"]
    mats={}
    # A newly restored attachment can share an older material on the primary mesh.
    legacy_paths={d["path"] for p in job["parts"] for d in p["materials"] if not d.get("technique")}
    for p in job["parts"]:
        for d in p["materials"]:
            if d.get("technique") and d["path"] in legacy_paths and d["path"] not in mats:
                mats[d["path"]]=material(d)
    primary=None
    primary_rig=None
    issues=[]
    components=[]
    placed={}
    for idx,part in enumerate(job["parts"]):
        previous=set(bpy.data.objects)
        try:
            obj,rig=load_part(part,mats)
        except Exception as exc:
            if bpy.context.mode!="OBJECT":bpy.ops.object.mode_set(mode="OBJECT")
            for stray in set(bpy.data.objects)-previous:bpy.data.objects.remove(stray,do_unlink=True)
            if part["field"]=="model_path":raise
            issues.append([part["path"],str(exc)])
            continue
        components.append(part["path"])
        placed[idx]=(obj,rig)
        if part["field"]=="model_path":
            primary,primary_rig=obj,rig
            sockets=part["sockets"]
            continue
        branch=rig if rig is not None else obj
        sock=part.get("socket","")
        branch["game_socket"]=sock or ""
        parent=part.get("parent",0)
        socket_desc=job["parts"][parent]["sockets"].get(sock) if parent>=0 else None
        if socket_desc and parent in placed:
            parent_obj,parent_rig=placed[parent]
            anchor=parent_rig if parent_rig else parent_obj
            transform=Matrix.Identity(4) if part.get("character_bind_space") else socket_matrix(socket_desc,parent_rig)
            if "socket_rest" in part and not part["character_bind_space"]:
                transform=UP @ Matrix(part["socket_rest"]) @ UP.inverted() @ socket_matrix(socket_desc,None)
            if part.get("transform"):
                transform=transform @ socket_matrix(part["transform"],None)
            world=anchor.matrix_world @ transform
            branch.parent=anchor
            bone=(socket_desc.get("BindingBone") or "").replace(" ","_")
            if parent_rig and bone in parent_rig.data.bones:
                branch.parent_type="BONE"
                branch.parent_bone=bone
            bpy.context.view_layer.update()
            branch.matrix_world=world
        # Show switchable and action-only models independently of the main outfit.
        active=bool(sock and sock!="root" and not part.get("display_only")
                    and (part.get("loading","4")=="4" or part.get("rest_visible")))
        label="附属部件" if active else "可切换及展示部件"
        if part.get("variant"):
            label="切换形态 · "+part["variant"]
        coll=bpy.data.collections.get(label)
        if coll is None:
            coll=bpy.data.collections.new(label)
            scene.collection.children.link(coll)
            if label.startswith(("可","切换形态")):coll.hide_viewport=True;coll.hide_render=True
        for entity in ([obj,rig] if rig else [obj]):
            for old in list(entity.users_collection):old.objects.unlink(entity)
            coll.objects.link(entity)
    if primary is None:raise ValueError("Missing primary mesh")
    primary.name=clean(job["role"]+" · "+job["name"])
    box=np.array([list(v) for v in primary.bound_box])
    for area in bpy.context.screen.areas:
        if area.type=="VIEW_3D":
            s=area.spaces.active
            s.region_3d.view_location=(box.min(0)+box.max(0))/2
            s.region_3d.view_rotation=Vector((0.04,1,-0.02)).to_track_quat("-Z","Y")
            s.region_3d.view_distance=max(1.0,float(np.ptp(box,axis=0).max())*1.75)
            s.region_3d.view_perspective="ORTHO"
            s.shading.color_type="TEXTURE"
            s.overlay.show_overlays=False
    bpy.context.view_layer.objects.active=primary
    primary.select_set(True)
    dest.parent.mkdir(parents=True,exist_ok=True)
    temp=dest.with_suffix(".building.blend")
    bpy.context.preferences.filepaths.save_version=0
    bpy.ops.wm.save_as_mainfile(filepath=str(temp),compress=True)
    bpy.ops.wm.open_mainfile(filepath=str(temp),load_ui=False)
    objs=[o for o in bpy.data.objects if o.type=="MESH"]
    assert sorted(o["resource"] for o in objs)==sorted(components)
    assert all(len(o.data.vertices) and len(o.data.polygons) for o in objs)
    assert all(im.packed_file for im in bpy.data.images if im.source=="FILE" and im.filepath)
    if os.getenv("IDV_VISIBILITY_AUDIT"):
        prior=json.loads((Path(os.environ["IDV_PRIOR_RECEIPTS"])/(job["id"]+".receipt")).read_bytes()) if os.getenv("IDV_PRIOR_RECEIPTS") else json.loads((RESULTS/(job["id"]+".json")).read_bytes())
        from collections import Counter
        assert not (Counter(prior["components"])-Counter(components)), "Lost an existing mesh"
        assert len(issues)<=len(prior.get("issues",[])), "New assembly failure"
        expected={m["path"]:m for p in job["parts"] if p["path"] in components for m in p["materials"] if m.get("technique")}
        actual={m.get("game_material"):m for m in bpy.data.materials}
        for path,desc in expected.items():
            mat=actual[path]
            assert mat["game_technique"]==desc["technique"]
            assert Path(mat.node_tree.nodes.active.image.filepath).name==desc["solid_texture"]
            if desc.get("opacity") and desc["technique"]!="starry_sky":
                assert mat.node_tree.nodes.get("Principled BSDF").inputs["Alpha"].is_linked
    temp.replace(dest)
    return dict(meshes=len(objs),components=components,issues=issues,
                triangles=sum(len(o.data.polygons) for o in objs),
                images=sum(bool(i.packed_file) for i in bpy.data.images))


def main():
    RESULTS.mkdir(parents=True,exist_ok=True)
    worker=int(os.getenv("IDV_WORKER","0"))
    workers=int(os.getenv("IDV_WORKERS","1"))
    rows=json.loads((ROOT/"catalog/costumes.json").read_text(encoding="utf-8"))
    pending={k for k in rows if int(k)%workers==worker}
    selection=os.getenv("IDV_COSTUME_IDS","")
    if selection:pending.intersection_update(selection.split(","))
    while pending:
        started=len(pending)
        for key in sorted(pending,key=int):
            file=CACHE/"jobs"/(key+".json")
            if not file.exists():continue
            raw=file.read_bytes()
            job=json.loads(raw)
            if job.get("version")!=3:continue
            stamp=hashlib.sha256(raw).hexdigest()
            receipt=RESULTS/(key+".json")
            if receipt.exists():
                old=json.loads(receipt.read_text(encoding="utf-8"))
                if not selection and old.get("status")!="构建失败" and old.get("input")==stamp and (not old.get("file") or (ROOT/old["file"]).exists()):
                    pending.remove(key)
                    continue
            info=dict(id=key,input=stamp,role=job["role"],name=job["name"])
            try:
                if not job["role"] or not job["name"]:info["status"]="无展示名称"
                elif not any(p["field"]=="model_path" for p in job["parts"]):info["status"]="缺主体"
                else:
                    dest=LIBRARY/clean(job["role"])/(clean(job["name"])+" ["+key+"].blend")
                    details=build(job,dest)
                    info.update(details,file=dest.relative_to(ROOT).as_posix())
                    info["status"]="有待核对的依赖" if job["missing"] or details["issues"] or any(p["missing"] for p in job["parts"]) else "直接引用已核对"
            except Exception:
                info.update(status="构建失败",error=traceback.format_exc()[-1800:])
            temp=receipt.with_suffix(".tmp")
            temp.write_text(json.dumps(info,ensure_ascii=False),encoding="utf-8")
            temp.replace(receipt)
            pending.remove(key)
        if started==len(pending):time.sleep(3)


if __name__=="__main__":main()
