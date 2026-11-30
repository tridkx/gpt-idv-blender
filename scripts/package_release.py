"""Package verified local Blender projects by role and write an asset manifest."""

import argparse
import hashlib
import json
from collections import defaultdict
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "release-build")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    library = (ROOT / "角色时装").resolve()
    roles = defaultdict(list)
    receipts = {}
    for record in sorted((ROOT / "catalog/verification").glob("*.json")):
        row = json.loads(record.read_bytes())
        if not row.get("file"):
            continue
        path = (ROOT / row["file"]).resolve(strict=True)
        if not path.is_relative_to(library) or path.suffix != ".blend":
            raise ValueError(f"Unexpected project path in {record.name}")
        key = int(row["id"])
        roles[row["role"]].append((key, path, path.relative_to(library).as_posix()))
        receipts[key] = row
    if not roles:
        raise ValueError("No verified projects found")
    expected = {p.resolve() for p in library.rglob("*.blend")}
    listed = [p for entries in roles.values() for _, p, _ in entries]
    if set(listed) != expected or len(listed) != len(expected):
        raise ValueError("Project list differs from the verification records")
    samples = {703: "detective_e_kenan.blend", 7217: "xiangshuishi_e_buzai.blend"}
    for key, filename in samples.items():
        path = ROOT / "models" / filename
        if key in receipts and path.is_file():
            row = receipts[key]
            folder = Path(row["file"]).parent.name
            roles[row["role"]].append((key, path, f"{folder}/独立样例/{filename}"))

    assets = []
    for role, entries in sorted(roles.items()):
        name = f"role-{min(e[0] for e in entries)}.zip"
        dest = output / name
        temp = dest.with_suffix(".part")
        with ZipFile(temp, "w", compression=ZIP_STORED) as archive:
            for _, path, member in sorted(entries):
                archive.write(path, member)
        if temp.stat().st_size >= 2**31:
            raise ValueError(f"{role} exceeds the per-asset size limit")
        with ZipFile(temp) as archive:
            if archive.testzip() is not None:
                raise ValueError(f"CRC check failed for {role}")
        with temp.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        size = temp.stat().st_size
        temp.replace(dest)
        assets.append(dict(role=role, asset=name, projects=len(entries), bytes=size, sha256=digest))
        print(name, len(entries), size, flush=True)
    manifest = output / "manifest.json"
    manifest.write_text(json.dumps(assets, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
