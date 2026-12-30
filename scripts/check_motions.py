"""Blender background smoke test for installed costume files. Never save originals."""

from pathlib import Path
import sys

import bpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import motion_library as library  # noqa: E402


def check():
    default_only = "--defaults" in sys.argv
    sample = {"101", "301", "1401", "1901", "6401", "11101", "11102", "11119"}
    seen = set()
    matched = 0
    for model in (ROOT / "角色时装").glob("*/*.blend"):
        code = model.stem.split("[")[-1].rstrip("]")
        selected = "初始时装" in model.name if default_only else code in sample
        if not selected:
            continue
        seen.add(code)
        bpy.ops.wm.open_mainfile(filepath=str(model))
        mesh, rig = library.primary()
        rows = library.find_clips(mesh, rig)
        print(model.stem, len(rows), flush=True)
        if not rows:
            if not default_only:
                raise ValueError(model)
            continue
        matched += 1
        for name, path in rows[: 1 if default_only else 3]:
            action = library.apply_motion(path)
            scene = bpy.context.scene
            scene.frame_set(1 + action["motion_duration"] // 2)
            assert rig.animation_data.action == action and rig.animation_data.action_slot
            assert scene.frame_end == 1 + action["motion_duration"]
    if not default_only and sample != seen:
        raise ValueError(sample - seen)
    print("Matched", matched, "of", len(seen))


if __name__ == "__main__":
    check()
