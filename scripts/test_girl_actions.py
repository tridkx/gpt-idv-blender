"""Rebuild the 11101 NLA demo after build_motions.py."""

from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "library_cache/girl_test/girl_11101_actions.blend"


def build():
    import bpy

    sys.path.insert(0, str(ROOT / "scripts"))
    from motion_library import primary, find_clips, make_action

    mesh, rig = primary()
    clips = dict(find_clips(mesh, rig))
    scene = bpy.context.scene
    track = rig.animation_data_create().nla_tracks.new()
    track.name = "11101"
    start = 1
    for name in ("idle", "walk", "run"):
        action = make_action(rig, clips[name])
        strip = track.strips.new(name, start, action)
        strip.extrapolation = "NOTHING"
        scene.timeline_markers.new(name, frame=start)
        start += action["motion_duration"] + 1
    scene.render.fps = 30
    scene.frame_start, scene.frame_end = 1, start - 1
    scene.frame_set(1)
    OUTPUT.parent.mkdir(exist_ok=True, parents=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(OUTPUT))


if __name__ == "__main__":
    if "bpy" in sys.modules:
        build()
    else:
        (model,) = (ROOT / "角色时装").glob("*小女孩*/*[[]11101].blend")
        subprocess.run(
            [
                "blender",
                "-b",
                "--factory-startup",
                str(model),
                "--python-exit-code",
                "1",
                "-P",
                str(Path(__file__).resolve()),
            ],
            check=True,
        )
