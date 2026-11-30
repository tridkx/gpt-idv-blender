"""Recover the Tonight or Never mesh, material definitions and mobile textures."""

import io
import json
import os
import struct
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree as ET

import texture2ddecoder
from PIL import Image

from extract_sample import ROOT, SOURCE, MeshParser0, read_archive
from id5mapping.paths.path_restore import SEED_ITEM, SEED_KEY, _read_thy_rows, xxh32

NAME = "xiangshuishi_e_buzai"
OUT = ROOT / "assets" / NAME
FOLDER = f"dm65_survivor_w/h55_survivor_w_xiangshuishi/separate_dir/{NAME}/"
ASTC_BLOCKS = {31: (6, 6), 33: (8, 6), 34: (8, 8), 37: (10, 8)}


def decode_texture(data, png):
    magic, _, fmt, _, _, height, width, _, _, _, _, metadata = struct.unpack_from("<IIQ9I", data)
    if magic != 0x03525650:
        raise ValueError(f"Invalid PVR header for {png.name}")
    bx, by = ASTC_BLOCKS[fmt]
    size = ((width + bx - 1) // bx) * ((height + by - 1) // by) * 16
    offset = 52 + metadata
    pixels = texture2ddecoder.decode_astc(data[offset:offset + size], width, height, bx, by)
    Image.frombytes("RGBA", (width, height), pixels, "raw", "BGRA").save(png)


def main():
    OUT.mkdir(exist_ok=True, parents=True)
    table = {(key, item): digest for key, item, digest in _read_thy_rows(str(SOURCE / "chr_player.thy"))}
    with read_archive("chr_player") as archive:
        by_hash = {record.raw_hash_hex: i for i, record in enumerate(archive.indices)}
        textures = set()
        for i, record in enumerate(archive.indices):
            if not record.filename.startswith("chr_player/" + FOLDER):
                continue
            dest = OUT / Path(record.filename).name
            data = archive.load_entry(i).data
            if not data:
                raise ValueError(f"Missing resource {dest.name}")
            dest.write_bytes(data)
            if dest.suffix == ".mtl":
                for node in ET.fromstring(data).findall(".//ParamTable/*"):
                    value = node.get("Value", "").replace("\\", "/")
                    if value.startswith("chr/player/" + FOLDER):
                        textures.add(PurePosixPath(value.removeprefix("chr/player/")).with_suffix(".astc"))
        for path in sorted(textures):
            key = path.as_posix().encode()
            digest = table[xxh32(key, SEED_KEY), xxh32(key, SEED_ITEM)]
            data = archive.load_entry(by_hash[digest]).data
            (OUT / path.with_suffix(".pvr").name).write_bytes(data)
            decode_texture(data, OUT / path.with_suffix(".png").name)
    model = MeshParser0()._parse_mesh_testing(io.BytesIO((OUT / f"{NAME}.mesh").read_bytes()))
    model["bones"]["matrix"] = [matrix.tolist() for matrix in model["bones"]["matrix"]]
    Path(os.environ["IDV_MESH_JSON"]).write_text(json.dumps(model), encoding="utf-8")


if __name__ == "__main__":
    main()
