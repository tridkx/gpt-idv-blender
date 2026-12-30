"""Resolve each costume's declared geometry, material overrides and attachments."""

import functools
import hashlib
import io
import json
import logging
import os
import posixpath
import re
import struct
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
import texture2ddecoder
from PIL import Image, ImageChops

from extract_sample import ROOT, SOURCE, IDXWPKFile, MeshParser0
from id5mapping.paths.path_restore import _read_thy_rows, SEED_KEY, SEED_ITEM, xxh32
from mesh_streams import read_streams, valid_weights

CACHE = ROOT / "library_cache"
JOBS = CACHE / "jobs"
BLOCKS = [(4,4),(5,4),(5,5),(6,5),(6,6),(8,5),(8,6),(8,8),
          (10,5),(10,6),(10,8),(10,10),(12,10),(12,12)]


def write_json(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


def path_from(path, owner):
    path = path.strip().replace("\\", "/").lower().removeprefix("res/")
    if path.startswith(".") or "/" not in path:
        path = posixpath.normpath(posixpath.join(posixpath.dirname(owner), path))
    return path


class Package:
    def __init__(self, stem):
        self.map = {}
        self.positions = {}
        for folder in (SOURCE/"base", SOURCE):
            table = folder/(stem+".thy")
            if table.exists() and table.with_suffix(".thh").exists():
                self.map.update({(k,i):h for k,i,h in _read_thy_rows(str(table))})
            idx = folder/(stem+".idx")
            if idx.exists():
                reader = IDXWPKFile(str(idx))
                self.positions.update({r.raw_hash_hex:(reader,i) for i,r in enumerate(reader.indices)})

    def digest(self, relative):
        key = relative.encode()
        digest = self.map.get((xxh32(key,SEED_KEY), xxh32(key,SEED_ITEM)))
        if digest not in self.positions:
            raise KeyError(relative)
        return digest

    def get(self, relative):
        digest=self.digest(relative)
        reader, i = self.positions[digest]
        entry = reader.load_entry(i)
        reader.entries.pop(i,None)
        if not entry.data:
            raise OSError(relative)
        return digest, entry.data


@functools.cache
def package(stem):
    return Package(stem)


def resource_location(path):
    fields = path.replace("\\","/").split("/")
    if fields[0] == "chr" and len(fields) > 2:
        stem, rel = "_".join(fields[:2]), "/".join(fields[2:])
    else:
        stem, rel = fields[0], "/".join(fields[1:])
    return package(stem),rel


def resource(path):
    archive,rel=resource_location(path)
    return archive.get(rel)


@functools.lru_cache(maxsize=6000)
def xml(path):
    return ET.fromstring(resource(path)[1])


@functools.cache
def previous_stream_caches():
    """Keep the filenames used by verified jobs when decoded caches were cleaned."""
    names=set()
    for file in JOBS.glob("*.json"):
        job=json.loads(file.read_bytes())
        names.update(p["geometry"] for p in job["parts"] if p["geometry"].endswith("-streams.npz"))
    return names


@functools.cache
def geometry(path):
    archive,rel=resource_location(path)
    digest=archive.digest(rel)
    dest = CACHE / (digest+".npz")
    alternate = CACHE/(digest+"-streams.npz")
    if not dest.exists() and alternate.name in previous_stream_caches():
        dest=alternate
    if dest.exists():
        try:
            with np.load(dest,allow_pickle=False) as old:
                if valid_weights(old["joints"],old["weights"],len(old["names"])):
                    return dest.name
        except (OSError,ValueError):pass
        dest=alternate
    if not dest.exists():
        _,raw=archive.get(rel)
        try:
            model=read_streams(raw)
        except (ValueError,struct.error,IndexError):
            model = MeshParser0()._parse_mesh_testing(io.BytesIO(raw))
        mesh, bones = model["mesh"], model["bones"]
        if not valid_weights(np.asarray(bones.get("joints",[])),np.asarray(bones.get("weights",[])),len(bones.get("names",[]))):
            raise ValueError("unresolved skin weights "+path)
        pos = np.asarray(mesh["position"],dtype=np.float32)
        faces = np.asarray(mesh["face"],dtype=np.int32)
        if not len(pos) or not len(faces) or faces.min()<0 or faces.max()>=len(pos):
            raise ValueError("invalid mesh "+path)
        # The first UV set of each section is used for the base material.
        uv = np.asarray(mesh["uv"],dtype=np.float32)
        if len(uv) != len(pos):
            layers, offset = [], 0
            for verts, _, count, _ in mesh["extra"]:
                layers.append(uv[offset:offset+verts] if count else np.zeros((verts,2)))
                offset += verts*count
            if offset!=len(uv):
                raise ValueError("unrecognized UV layout "+path)
            uv = np.concatenate(layers)
        valid=np.isfinite(pos).all(axis=1)
        normals=np.asarray(mesh["normal"],dtype=np.float32)
        sections=np.array(mesh["extra"])
        issue=""
        if not valid.all():
            face_valid=valid[faces].all(axis=1)
            if valid.mean()<.99 or face_valid.mean()<.99:raise ValueError("invalid mesh "+path)
            issue=f"原始顶点坐标非有限，跳过 {int((~valid).sum())} 个顶点与 {int((~face_valid).sum())} 个关联三角面"
            vo=fo=0
            for section in sections:
                nv,nf=map(int,section[:2])
                section[:2]=valid[vo:vo+nv].sum(),face_valid[fo:fo+nf].sum()
                vo+=nv
                fo+=nf
            faces=(np.cumsum(valid)-1)[faces[face_valid]]
            pos,uv,normals=pos[valid],uv[valid],normals[valid]
            for key in ("joints","weights"):
                if key in bones:bones[key]=np.asarray(bones[key])[valid]
        invalid_normals=~np.isfinite(normals).all(axis=1)
        if invalid_normals.any():
            normals=normals.copy()
            normals[invalid_normals]=0
            issue+=" 原始法线非有限，使用 Blender 几何法线的顶点数 "+str(int(invalid_normals.sum()))
        np.savez(dest,position=pos, face=faces, normal=normals,issue=issue,
                 uv=uv, extra=sections, names=np.array(bones.get("names",[]),dtype=str),
                 parents=bones.get("parent_connections",[]), matrix=bones.get("matrix",[]),
                 joints=np.asarray(bones.get("joints",[]),dtype=np.int32),
                 weights=np.asarray(bones.get("weights",[]),dtype=np.float32))
    return dest.name


@functools.cache
def image_file(path):
    for candidate in dict.fromkeys([str(Path(path).with_suffix(".astc")).replace("\\","/"),path]):
        try:
            archive,rel=resource_location(candidate)
            digest=archive.digest(rel)
            dest = CACHE/(digest+".png")
            if dest.exists():return dest.name
            _,raw=archive.get(rel)
        except (KeyError,OSError):
            continue
        if not dest.exists():
            if raw.startswith(b"PVR\x03"):
                _,_,fmt,_,_,h,w,_,_,_,_,meta = struct.unpack_from("<IIQ9I",raw)
                if not 27<=fmt<41:
                    raise ValueError(f"unsupported PVR {fmt} {path}")
                bx,by = BLOCKS[fmt-27]
                size=((w+bx-1)//bx)*((h+by-1)//by)*16
                pixels=texture2ddecoder.decode_astc(raw[52+meta:52+meta+size],w,h,bx,by)
                im=Image.frombytes("RGBA",(w,h),pixels,"raw","BGRA")
            elif raw.startswith(bytes.fromhex("d0cf11e0a1b11ae1")):
                raise ValueError("资源实际为复合文档，无法作为位图读取 "+path)
            else:
                im=Image.open(io.BytesIO(raw)).convert("RGBA")
            im.save(dest,compress_level=1)
        return dest.name
    raise KeyError(path)


@functools.cache
def solid_texture(color, mask, component, threshold, additive, rim=None):
    # Workbench samples one RGBA image and does not evaluate shader nodes.
    key = repr((color, mask, component, threshold, additive) + ((rim,) if rim else ())).encode()
    dest = CACHE / ("solid-" + hashlib.sha256(key).hexdigest() + ".png")
    if not dest.exists():
        with Image.open(CACHE/color) as source:
            rgb = source.convert("RGB")
        if mask:
            with Image.open(CACHE/mask) as source:
                alpha = source.getchannel(component).resize(rgb.size, Image.Resampling.BILINEAR)
            if threshold:
                alpha = alpha.point(lambda v: 255 if v >= threshold else 0)
            if additive:
                alpha = ImageChops.multiply(alpha, rgb.convert("L"))
            if rim:
                with Image.open(CACHE/rim) as source:
                    alpha = ImageChops.screen(alpha, source.getchannel("R").resize(rgb.size, Image.Resampling.BILINEAR))
            rgb.putalpha(alpha)
        temp = dest.with_suffix(f".{os.getpid()}.tmp")
        rgb.save(temp, format="PNG", compress_level=1)
        temp.replace(dest)
    return dest.name


OPACITY_TECHNIQUES = {"clearcoat_flake", "pbr_crystal_fade", "pbr_cloth", "pbr_ex", "pbr_character",
                      "pbr_ghost", "pbr_ghost_ex", "pbr_star", "pbr_laser_transparent_rimlight",
                      "pbr_crystal", "pbr_basic_softbody_uv1_vat", "starry_sky", "pbr_star_rimlight",
                      "clearcoat_simple", "pbr_laser_simple", "pbr_dye", "pbr_stream",
                      "pbr_clearcoat_pp", "pbr_crystal_fade_pp", "pbr_cartoon", "pbr_transparent_flow",
                      "pbr_transparent_flow_disslove", "pbr_flow_disslove", "pbr_laser_transparent_flow_rimlight",
                      "pbr_laser_rimlight_onepass", "pbr_flowmap", "pbr_turbulence", "pbr_rain_flow",
                      "ink_outline", "ink_outline_transparent", "pbr_transparent",
                      "pbr_transparent_flow_stream", "clearcoat_star_rimlight", "pbr_flow_disslove_2uv",
                      "pbr_transparent_flow_water"}


def known_opacity(tech, macros, blend):
    if tech=="pbr_transparent_flow_water":return blend=="1"
    return tech in OPACITY_TECHNIQUES and not (tech=="pbr_transparent" and "FRESNEL_GHOST" in macros)


def opacity_channel(tech, macros, params):
    if tech == "starry_sky":
        return "TexMask", "R"
    if tech == "pbr_ex":
        if "USE_ALPHA" not in macros:
            return None
        if float(params.get("u_alpha_use_diffmap", 0)) >= .5:
            return "Tex0", "A"
        if "USE_TURBULENCE" in macros:
            return None
    if tech in {"pbr_character", "pbr_cloth", "pbr_dye", "pbr_flowmap", "pbr_turbulence"} and (
        "USE_SELF_LUMINOUS" in macros or (tech == "pbr_character" and "USE_CAMO" in macros)
    ):
        return "Tex0", "A"
    return "TexNormal", "B"


@functools.cache
def material(path):
    root = xml(path)
    params = {p.tag:p.get("Value","") for p in root.findall(".//ParamTable/*")}
    images,missing = {},[]
    technique = root.find(".//Technique")
    tech = Path(technique.get("TechName", "").split("::")[0].replace("\\", "/")).stem.lower() if technique is not None else ""
    macros = {e.get("Key") for e in root.findall(".//ShaderMacro/*") if e.get("Val","").upper() in {"TRUE","1"}}
    mode=root.find(".//TransparentMode")
    blend = mode.get("TransparentMode","1") if mode is not None else "1"
    supported = known_opacity(tech,macros,blend)
    channels = ["Tex0","TexDiffuse","TexNormal","TexMetal","TexReflection"]
    if tech == "starry_sky":
        channels.append("TexMask")
    if tech == "pbr_ghost":
        channels.append("TexAlpha")
    for key in channels:
        ref = params.get(key,"")
        if not re.search(r"\.(?:tga|dds|png|pvr|astc|jpg)$",ref,re.I):continue
        ref = path_from(ref,path)
        try: images[key] = image_file(ref)
        except (KeyError,ValueError,OSError) as exc: missing.append(f"{key} {ref}: {exc}")
    desc = dict(path=path, images=images, color=params.get("u_color"), missing=missing,
                reflection=params.get("TexReflection",""), blend_mode=blend)
    if supported and "Tex0" in images:
        desc["technique"] = tech
        channel = opacity_channel(tech, macros, params) if blend in {"2","3","4","5","6"} else None
        threshold = int(root.find(".//RenderStates").get("AlphaRef","0")) if blend == "3" else 0
        mask = None
        component = None
        if channel and channel[0] in images:
            slot, component = channel
            desc["opacity"] = dict(slot=slot, component=component, threshold=threshold)
            mask = images[slot]
        rim=images.get("TexAlpha") if tech=="pbr_ghost" and mask else None
        if rim:
            desc["ghost_rim"]=dict(power=float(params.get("u_fresnel_fac",2)),width=float(params.get("u_fresnel_width",1)),
                                   range=float(params.get("u_fresnel_range",.5)),intensity=float(params.get("u_fresnel_intensity",1)),
                                   color=[float(c) for c in params.get("u_fresnel_color","1,1,1,1").split(",")])
        desc["solid_texture"] = solid_texture(images["Tex0"], mask, component, threshold, tech == "starry_sky", rim)
    return desc


@functools.cache
def piece(path,override):
    path=path.replace("\\","/")
    problems=[]
    try:gim = xml(path)
    except KeyError as missing_gim:
        # A mesh can be installed even when the GIM with its sockets is absent.
        try:geometry(path.rsplit(".",1)[0]+".mesh")
        except KeyError:raise missing_gim
        gim=ET.Element("NeoX")
        problems.append("缺少模型描述与挂点 "+path)
    mesh = path_from(gim.get("Mesh") or path.rsplit(".",1)[0]+".mesh",path)
    geo = geometry(mesh)
    with np.load(CACHE/geo,allow_pickle=False) as raw:
        if "issue" in raw and str(raw["issue"]):problems.append(str(raw["issue"]))
    mtg = override or gim.get("MaterialGroup") or path.rsplit(".",1)[0]+".mtg"
    mtg = path_from(mtg,path)
    try:group=xml(mtg)
    except KeyError:
        group=ET.Element("NeoX")
        problems.append("缺少专属材质组 "+mtg)
    slots = {int(n.tag.split("_")[-1]):path_from(n.attrib["Path"],mtg)
             for n in group.findall(".//MaterialGroup/*") if n.get("Path")}
    mats=[]
    for sub in gim.findall(".//SubMesh/*"):
        material_id=int(sub.get("MtlIdx","0"))
        ref=slots.get(material_id)
        try:
            if ref is None:raise KeyError(f"{mtg} slot {material_id}")
            mat=material(ref)
            mats.append(mat)
            problems.extend(mat["missing"])
        except (KeyError,ValueError,ET.ParseError,OSError) as exc:
            problems.append(str(exc))
            mats.append(dict(path=ref or mtg, images={}))
    if not mats and problems:
        with np.load(CACHE/geo,allow_pickle=False) as raw:
            mats=[dict(path=mtg+"#"+str(i),images={}) for i in range(len(raw["extra"]))]
    sockets={node.get("Name"): {k:node.get(k) for k in ("BindingBone","LocalPosition","LocalRotation","LocalScale")}
             for node in gim.findall(".//SocketObject/*") if node.get("Name")}
    linked=[]
    for node in gim.findall(".//SocketObject/*"):
        for child in node:
            uri=child.get("Uri","").replace("\\","/").strip()
            if uri.lower().endswith(".gim"):
                linked.append(dict(path=path_from(uri,path),socket=node.get("Name",""),
                                   transform={k:child.get(k) for k in ("LocalPosition","LocalScale","LocalRotation")},
                                   loading=child.get("Loading","")))
    return dict(path=path,mesh=mesh,geometry=geo,mtg=mtg,materials=mats,missing=problems,sockets=sockets,linked=linked)


def requirements(row):
    primary=row.get("model_path")
    parts={primary.replace("\\","/"):"model_path"} if primary else {}
    for field, value in sorted(row.items(),key=lambda kv: kv[0] in ("auto_preload_path","preload_path")):
        if field in ("ori_model_path","model_path","low_model_path","cloth_lod_path","prerender_sfx",
                     "hide_wake_models","hide_stage_models"):continue
        for path in re.findall(r"[\w./-]+\.gim",str(value).replace("\\","/"),re.I):
            parts.setdefault(path,field)
    return parts


# These socket objects are backgrounds and full-frame light cards in the costume showcase.
SHOWCASE_SCENERY = {
    "artist_e_yijiang_artwall01a", "artist_e_yijiang_bllom01", "fxj_e_shaobing_skybox01",
    "fxj_e_shaobing_grass01", "girl_e_eight_skybox01", "muou_e_grass01", "h55_coa4_simmel_sunshine",
    "jisi_e_lu_scene_sky", "jisi_e_lu_beijing01", "jisi_e_lu_beijing03", "jisi_e_lu_beijing04",
}


def mark_scenery(job):
    for part in job["parts"]:
        if part["field"]=="SocketObject" and Path(part["path"]).stem in SHOWCASE_SCENERY:
            part["display_only"]=True


@functools.cache
def face_actions():
    from costume_catalog import expand, read_literal_table
    return expand(read_literal_table(resource("script/pydata/face_action.nxs")[1]))


def add_head_parts(job,row,root_index,variant):
    """Install unambiguous head-socket models explicitly named by the face-action table."""
    body=job["parts"][root_index]
    attachments={}
    for item in str(row.get("face_info","")).split(";"):
        number,sep,socket=item.strip().partition(",")
        socket=socket.strip()
        anchor=body["sockets"].get(socket) or {}
        if not sep or not number.strip().isdigit() or "head" not in (anchor.get("BindingBone") or "").lower():
            continue
        action=face_actions().get(int(number))
        if action:
            path=action["model_path"].replace("\\","/").removeprefix("res/")
            attachments.setdefault(socket,set()).add(path)
    for socket,paths in attachments.items():
        # A separate eye mesh can accompany the head on the same socket.
        suffixes={Path(path).stem.rsplit("_",1)[-1] for path in paths}
        if len(paths)!=1 and not (len(paths)==2 and suffixes=={"head","eye"}):
            continue
        for path in sorted(paths):
            add_head_attachment(job,body,root_index,variant,socket,path)


def add_head_attachment(job,body,root_index,variant,socket,path):
    matching=[p for p in job["parts"][root_index+1:] if p["parent"]==root_index and p["path"]==path]
    if matching and matching[0].get("socket")==socket and (
        matching[0].get("loading","4")=="4" or matching[0].get("rest_visible")
    ):return
    try:
        part=piece(path,"")
    except (KeyError,OSError,ValueError,ET.ParseError):
        return  # The visibility audit records unavailable face references separately.
    anchor=body["sockets"][socket]
    with np.load(CACHE/body["geometry"]) as geo:
        names=geo["names"].tolist()
        bone=anchor["BindingBone"].replace(" ","_")
        if bone not in names:return
        rest=geo["matrix"][names.index(bone)].T
    with np.load(CACHE/part["geometry"]) as geo:
        verts=geo["position"]
        center=(verts.min(0)+verts.max(0))*.5
    offset=json.loads(anchor.get("LocalPosition") or "[0,0,0]")
    x,y,z,w=json.loads(anchor.get("LocalRotation") or "[0,0,0,1]")
    axis=np.array([x,y,z])
    v=center*np.array(json.loads(anchor.get("LocalScale") or "[1,1,1]"))
    rotated=v+2*np.cross(axis,np.cross(axis,v)+w*v)
    local_distance=np.linalg.norm(rest[:3,:3]@(rotated+offset))
    bind_distance=np.linalg.norm(center-rest[:3,3])
    height=np.linalg.norm(rest[:3,3])
    if min(bind_distance,local_distance)>.48*height:return
    similar=np.linalg.norm(rest[:3,:3]@(rotated+offset)+rest[:3,3]-center)<.04*height
    if not similar and min(bind_distance,local_distance)>.65*max(bind_distance,local_distance):return
    component=matching[0] if matching else dict(part,field="face_info",parent=root_index)
    component.update(socket=socket,rest_visible=True,character_bind_space=bool(not similar and bind_distance<local_distance),
                     socket_rest=rest.tolist())
    if variant:component["variant"]=variant
    if not matching:job["parts"].append(component)


def add_missing_face_parts(job,row,root_index,variant):
    """Restore face-action attachments the head-only pass leaves out.

    ``face_info`` can name several models on one socket (for example head + face or
    hair + fringe) or models on a hand, foot or spine socket.  The older pass only
    handled unambiguous head-socket entries.  Add every still-missing attachment
    here, choosing character bind space or the socket frame by geometry position.
    """
    body=job["parts"][root_index]
    sockets=body["sockets"]
    entries=set()
    for item in str(row.get("face_info","")).split(";"):
        number,sep,socket=item.strip().partition(",")
        number=number.strip()
        socket=socket.strip()
        if not sep or not number.isdigit() or not socket:
            continue
        action=face_actions().get(int(number))
        if not action:
            continue
        anchor=sockets.get(socket) or {}
        if not anchor.get("BindingBone"):
            continue
        path=action["model_path"].replace("\\","/").removeprefix("res/")
        entries.add((socket,path))
    if not entries:
        return
    with np.load(CACHE/body["geometry"]) as geo:
        names=geo["names"].tolist()
        matrices=geo["matrix"]
    for socket,path in sorted(entries):
        anchor=sockets[socket]
        bone=anchor["BindingBone"].replace(" ","_")
        if bone not in names:
            continue
        rest=matrices[names.index(bone)].T
        candidates=[p for p in job["parts"][root_index+1:]
                    if p["parent"]==root_index and p["path"]==path]
        if any(p.get("socket")==socket and (p.get("loading","4")=="4" or p.get("rest_visible"))
               for p in candidates):
            continue
        try:
            part=piece(path,"")
            with np.load(CACHE/part["geometry"]) as geo:
                verts=geo["position"]
        except (KeyError,OSError,ValueError,ET.ParseError):
            continue
        if not len(verts):
            continue
        center=(verts.min(0)+verts.max(0))*.5
        v=center*np.array(json.loads(anchor.get("LocalScale") or "[1,1,1]"))
        x,y,z,w=json.loads(anchor.get("LocalRotation") or "[0,0,0,1]")
        axis=np.array([x,y,z])
        rotated=v+2*np.cross(axis,np.cross(axis,v)+w*v)
        offset=np.array(json.loads(anchor.get("LocalPosition") or "[0,0,0]"))
        local_distance=float(np.linalg.norm(rest[:3,:3]@(rotated+offset)))
        bind_distance=float(np.linalg.norm(center-rest[:3,3]))
        matching=[p for p in candidates if p.get("variant")==(variant or None)]
        component=matching[0] if matching else dict(part,field="face_info",parent=root_index)
        component.update(socket=socket,rest_visible=True,
                         character_bind_space=bool(bind_distance<local_distance),
                         socket_rest=rest.tolist())
        if variant:
            component["variant"]=variant
        if not matching:
            job["parts"].append(component)


def add_configured_parts(job,row,variant=""):
    root_index=-1
    for path,field in requirements(row).items():
        override=row.get("mtg_path","") if field=="model_path" else ""
        try:
            part=piece(path,override)
            socket_field={"mask_path":"mask_socket","custom_handheld_item":"handheld_item_socket",
                          "handheld_item":"handheld_item_socket","show_attach_model_path":"show_attach_model_socket",
                          "custom_attach_model_paths":"custom_attach_model_sockets"}.get(field)
            socket=row.get(socket_field,"")
            if isinstance(socket,(list,tuple)):socket=",".join(map(str,socket))
            if "," in str(socket):
                refs=re.findall(r"[\w./-]+\.gim",str(row[field]))
                names=[s.strip() for s in socket.split(",")]
                socket=names[refs.index(path)] if path in refs and len(refs)==len(names) else ""
            if field=="model_path":
                root_index=len(job["parts"])
            component=dict(part,field=field,socket=socket,parent=root_index if field!="model_path" else -1)
            if variant:
                component.update(field=f"切换形态 {variant} / {field}",variant=variant)
            job["parts"].append(component)
        except Exception as exc:
            job["missing"].append(dict(field=field,path=path,error=str(exc)))
    # These collaboration costumes store the wearable meshes in character bind space.
    if root_index < 0:
        return
    if job["id"] not in {"13505","13506","13507","13508"}:
        add_head_parts(job,row,root_index,variant)
        add_missing_face_parts(job,row,root_index,variant)
        return
    body=job["parts"][root_index]
    for entry in str(row.get("face_info","")).split(";"):
        _,sep,name=entry.partition(",")
        if not sep or name not in body["sockets"]:
            continue
        existing=next((part for part in job["parts"][root_index+1:]
                       if part["parent"]==root_index and Path(part["path"]).stem==name),None)
        if existing is None:
            path=posixpath.join(posixpath.dirname(body["path"]),name+".gim")
            try:
                existing=dict(piece(path,""), field="face_info",parent=root_index)
            except Exception as exc:
                job["missing"].append(dict(field="face_info",path=path,error=str(exc)))
                continue
            if variant:existing["variant"]=variant
            job["parts"].append(existing)
        existing.update(socket=name, character_bind_space=True)


def prepare_job(key,x,records):
    row=x["record"]
    job=dict(id=key,role=x["role"],name=x["name"],parts=[],missing=[],required=requirements(row),version=3)
    if job["role"] and job["name"]:
        add_configured_parts(job,row)
        for variant_id in x.get("variant_ids",[]):
            add_configured_parts(job,records[str(variant_id)]["record"],str(variant_id))
        for field,model_key in (("imper_switch_mtg","model_path"),("ghost_mtg","model_path"),
                                ("show_change_handheld_mtg","handheld_item")):
            if row.get(field) and row.get(model_key):
                ref=row[model_key]
                try:
                    alternate=piece(ref,row[field])
                    job["parts"].append(dict(alternate,field=field,socket="",parent=-1,variant=field))
                except Exception as exc:
                    job["missing"].append(dict(field=field,path=row[field],error=str(exc)))
        # Attachments such as wings may only occur in the GIM socket objects.
        ancestors=[{p["path"]} for p in job["parts"]]
        for parent,p in enumerate(job["parts"]):
            for link in p["linked"]:
                path=link["path"]
                if path in ancestors[parent]:continue
                if any(a.get("parent")==parent and a.get("socket")==link["socket"] and a["path"]==path
                       and a.get("transform")==link["transform"] for a in job["parts"]):continue
                try:
                    obj=piece(path,"")
                    job["parts"].append(dict(obj,field="SocketObject",parent=parent,socket=link["socket"],
                                             transform=link["transform"],loading=link["loading"],
                                             **({"variant":p["variant"]} if "variant" in p else {})))
                    ancestors.append(ancestors[parent]|{path})
                except Exception as exc:
                    job["missing"].append(dict(field="SocketObject",path=path,error=str(exc)))
    mark_scenery(job)
    return job


def main():
    JOBS.mkdir(parents=True,exist_ok=True)
    records=json.loads((ROOT/"catalog/costumes.json").read_text(encoding="utf-8"))
    for key,x in sorted(records.items(),key=lambda p:(p[0]!="7217",int(p[0]))):
        dest=JOBS/(key+".json")
        selection=os.getenv("IDV_COSTUME_IDS","")
        if selection and key not in selection.split(","):continue
        if dest.exists() and not selection and not os.getenv("IDV_REFRESH"): continue
        job=prepare_job(key,x,records)
        write_json(dest,job)
    print("Prepared",len(list(JOBS.glob("*.json"))),"records",flush=True)


if __name__=="__main__":
    logging.disable(logging.CRITICAL)
    main()
