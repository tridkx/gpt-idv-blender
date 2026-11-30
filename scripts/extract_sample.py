"""Extract the Conan sample from the local phone backup using NeoXtractor."""

import io
import json
import os
import sys
from pathlib import Path
from xml.etree import ElementTree

sys.path.insert(0, os.environ["NEOXTRACTOR_DIR"])
from core.mesh_loader.parsers.new_parser import MeshParser0
from core.wpk.wpk_file import IDXWPKFile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path(os.environ.get("IDV_SOURCE_DIR", ROOT / "source")).resolve()
NAME = "detective_e_kenan"
OUT = ROOT / "assets" / NAME


def read_archive(stem):
    archive = IDXWPKFile(str(SOURCE / f"{stem}.idx"))
    archive.apply_path_mapping([str(SOURCE / f"{stem}.thy")])
    return archive


def main():
    OUT.mkdir(exist_ok=True, parents=True)
    with read_archive("chr_player") as archive:
        folder = f"chr_player/detective/separate_dir/{NAME}/"
        entries = {x.filename: i for i, x in enumerate(archive.indices)}

        def save(filename):
            entry = archive.load_entry(entries[folder + filename])
            if not entry.data:
                raise ValueError(f"Empty resource: {filename}")
            (OUT / filename).write_bytes(entry.data)
            return entry.data

        mesh_bytes = save(NAME + ".mesh")
        materials = ElementTree.fromstring(save(NAME + ".mtg")).find("MaterialGroup")
        for material in materials:
            save(material.attrib["Path"].split("\\")[-1])
        with (ROOT / "mesh_paths_volume2.txt").open("w", encoding="utf-8") as listing:
            paths = sorted(x.filename for x in archive.indices
                           if x.pkg_id == 2 and x.filename.endswith(".mesh"))
            listing.write("\n".join(paths) + "\n")

    with read_archive("lut") as archive:
        for i, entry in enumerate(archive.indices):
            if entry.filename.startswith(f"lut/chr_kn/{NAME}_") and entry.filename.endswith(".tga"):
                (OUT / Path(entry.filename).name).write_bytes(archive.load_entry(i).data)

    model = MeshParser0()._parse_mesh_testing(io.BytesIO(mesh_bytes))
    bones = model["bones"]
    bones["matrix"] = [m.tolist() for m in bones["matrix"]]
    return {"mesh": model["mesh"], "bones": bones}


if __name__ == "__main__":
    Path(os.environ["IDV_MESH_JSON"]).write_text(json.dumps(main()), encoding="utf-8")
