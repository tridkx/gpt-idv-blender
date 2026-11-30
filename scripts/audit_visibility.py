"""Audit the exported projects against local shaders, sampled mesh UVs and face attachments."""

import functools
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image

import prepare_library as lib
from costume_catalog import expand, read_literal_table


@functools.lru_cache(maxsize=256)
def texture(file, channels):
    with Image.open(lib.CACHE/file) as im:
        # Resize channels independently so a zero A cannot erase valid RGB.
        values = [np.asarray(im.getchannel(c).resize((128,128), Image.Resampling.BOX)) for c in channels]
        return np.mean(values,axis=0,dtype=np.float32)/255


@functools.lru_cache(maxsize=32)
def coordinates(geometry):
    with np.load(lib.CACHE/geometry) as raw:
        offset = 0
        slots = []
        triangles, uvs = raw["face"], raw["uv"]
        for section in raw["extra"]:
            count = int(section[1])
            faces = triangles[offset:offset+count]
            sample = faces[::max(1,len(faces)//2048)]
            uv = uvs[sample].mean(axis=1)
            uv = uv[np.isfinite(uv).all(axis=1)]
            slots.append(np.floor(128*np.remainder(uv,1)).astype(np.int64).clip(0,127).T)
            offset += count
        return slots


@functools.cache
def shader(path):
    root = lib.xml(path)
    node = root.find(".//Technique")
    name = Path(node.get("TechName","").split("::")[0].replace("\\","/")).stem.lower() if node is not None else ""
    macros = {e.get("Key") for e in root.findall(".//ShaderMacro/*") if e.get("Val","").upper() in {"TRUE","1"}}
    params = {p.tag:p.get("Value","") for p in root.findall(".//ParamTable/*")}
    mode=root.find(".//TransparentMode")
    blend=mode.get("TransparentMode","1") if mode is not None else "1"
    if name in lib.OPACITY_TECHNIQUES and not lib.known_opacity(name,macros,blend):
        return name+" (动态遮罩)",None
    channel = lib.opacity_channel(name,macros,params) if name in lib.OPACITY_TECHNIQUES else None
    return name,channel


def differences(mat, xy):
    images = mat["images"]
    if not len(xy[0]) or "Tex0" not in images:
        return []
    name, channel = shader(mat["path"])
    x,y = xy
    def sample(slot, components):
        return texture(images[slot],components)[y,x]
    color_alpha = sample("Tex0","A")
    mode = mat.get("blend_mode")
    guessed = mode in {"2","4"} and "mask01" in mat.get("reflection","") and "TexReflection" in images
    if name not in lib.OPACITY_TECHNIQUES:
        if guessed or (color_alpha < .5).any() or mode in {"2","3","4","5","6"}:
            return ["专用着色器待核对"]
        return []
    if mat.get("solid_texture") and mat.get("technique") == name:
        return []
    opacity = np.ones_like(color_alpha)
    if mode in {"2","3","4","5","6"} and channel:
        slot, component = channel
        if slot in images:
            opacity = sample(slot,component)
        elif name == "starry_sky":
            return ["星空叠层遮罩"]
    flags = []
    if np.any((color_alpha < .45) & (opacity > .55)):
        flags.append("Solid 误隐藏")
    if np.any((color_alpha > .55) & (opacity < .45)):
        flags.append("Solid 误显示")
    if channel != ("Tex0","A") and np.any((color_alpha < .03) & (opacity > .5)):
        flags.append("底色受 Alpha 影响")
    old = .12 + .88*sample("TexReflection","RGB") if guessed else np.ones_like(opacity)
    if np.any(abs(opacity-old)>.15):
        flags.append("透明度来源有差异")
    return flags


def main():
    catalog = json.loads((lib.ROOT/"catalog/costumes.json").read_bytes())
    actions = expand(read_literal_table(lib.resource("script/pydata/face_action.nxs")[1]))
    checks = {}
    seen = {}
    for key,row in catalog.items():
        receipt = json.loads((lib.ROOT/"catalog/verification"/(key+".json")).read_bytes())
        if not receipt.get("file"):
            continue
        file = lib.ROOT/receipt["file"]
        raw = (lib.JOBS/(key+".json")).read_bytes()
        if not file.is_file() or hashlib.sha256(raw).hexdigest() != receipt["input"]:
            raise ValueError("Project/receipt mismatch "+key)
        job = json.loads(raw)
        findings = []
        for part in job["parts"]:
            for index,mat in enumerate(part["materials"]):
                identity=(part["geometry"],index,mat["path"],bool(mat.get("solid_texture")))
                if identity not in seen:
                    seen[identity]=differences(mat,coordinates(part["geometry"])[index])
                issues=seen[identity]
                if issues:
                    findings.append(dict(part=part["path"],field=part["field"],material=mat["path"],issues=issues))
        attachments=[]
        body=next(p for p in job["parts"] if p["field"]=="model_path")
        for entry in str(row["record"].get("face_info","")).split(";"):
            number,sep,socket=entry.strip().partition(",")
            if not sep or not number.strip().isdigit():continue
            action=actions.get(int(number))
            if not action:continue
            path=action["model_path"].replace("\\","/").removeprefix("res/")
            socket=socket.strip()
            matches=[p for p in job["parts"] if p["path"]==path and not p.get("variant")]
            if any(p.get("socket")==socket and (p.get("loading","4")=="4" or p.get("rest_visible")) and socket!="root" for p in matches):
                continue
            attachments.append(dict(action=int(number),socket=socket,path=path,
                                    socket_declared=socket in body["sockets"],in_project=bool(matches)))
        checks[key]=dict(role=row["role"],name=row["name"],materials=findings,attachments=attachments)
    output=lib.ROOT/"catalog/visibility-audit.json"
    lib.write_json(output,checks)
    print("Projects",len(checks),"distinct geometry/material slots",len(seen),flush=True)


if __name__=="__main__":
    main()
