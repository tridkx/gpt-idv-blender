"""Index costume compatibility using Blender, without saving any source file."""

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "library_cache"
INDEX = CACHE / "motion_counts.json"


def worker(batch):
    import bpy

    sys.path.insert(0, str(ROOT / "scripts"))
    import motion_library as library

    with batch.open(encoding="utf8") as src:
        paths = json.load(src)
    with batch.with_suffix(".jsonl").open("w", encoding="utf8") as out:
        for path in paths:
            model = ROOT / path
            result = {"mtime": model.stat().st_mtime_ns}
            try:
                bpy.ops.wm.open_mainfile(filepath=str(model), load_ui=False, use_scripts=False)
                mesh, rig = library.primary()
                rows = library.find_clips(mesh, rig)
                result["count"] = len(rows)
                if rows:
                    action = library.apply_motion(rows[0][1])
                    bpy.context.scene.frame_set(1 + action["motion_duration"] // 2)
                    if rig.animation_data.action != action:
                        raise ValueError("Action not bound")
                    result["tested"] = rows[0][0]
            except Exception as exc:
                result["error"] = str(exc)
            print(json.dumps([path, result], ensure_ascii=False), file=out, flush=True)


def main():
    db_time = (CACHE / "motions.sqlite").stat().st_mtime_ns
    models = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "角色时装").glob("*/*.blend"))
    if not models:
        raise ValueError("No costumes")
    workers = []
    for i in range(4):
        batch = CACHE / f"motion_batch_{i}.json"
        batch.write_text(json.dumps(models[i::4]), encoding="utf8")
        with batch.with_suffix(".log").open("w") as log:
            proc = subprocess.Popen(
                [
                    "blender",
                    "-b",
                    "-t",
                    "1",
                    "--factory-startup",
                    "--python-exit-code",
                    "1",
                    "-P",
                    str(Path(__file__).resolve()),
                    "--",
                    str(batch),
                ],
                stdout=log,
                stderr=subprocess.STDOUT,
            )
        workers.append((proc, batch))
    results = {}
    for proc, batch in workers:
        if proc.wait():
            raise RuntimeError(batch)
        with batch.with_suffix(".jsonl").open(encoding="utf8") as src:
            results.update(json.loads(line) for line in src)
    if len(results) != len(models):
        raise ValueError("Incomplete index")
    tmp = INDEX.with_suffix(".tmp")
    tmp.write_text(
        json.dumps({"database": db_time, "models": results}, ensure_ascii=False), encoding="utf8"
    )
    tmp.replace(INDEX)
    print(
        "Total",
        len(results),
        "tested",
        sum("tested" in r for r in results.values()),
        "errors",
        sum("error" in r for r in results.values()),
    )


if __name__ == "__main__":
    if "bpy" in sys.modules:
        worker(Path(sys.argv[-1]))
    else:
        main()
