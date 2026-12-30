"""Build the local animation database for motion_library.py."""

from collections import Counter
import struct
import json
import os
from pathlib import Path
import posixpath
import sqlite3
import sys

from motion_codec import decode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, os.environ.get("NEOXTRACTOR_DIR", str(ROOT / "tools/NeoXtractor")))
from core.wpk.wpk_file import IDXWPKFile  # noqa: E402

SOURCE = Path(os.environ.get("IDV_SOURCE_DIR", ROOT / "source"))
DB = ROOT / "library_cache/motions.sqlite"


def collect(db, stem):
    prefix = stem.replace("_", "/") + "/"
    with IDXWPKFile(str(SOURCE / (stem + ".idx"))) as archive:
        archive.apply_path_mapping([str(SOURCE / (stem + ".thy"))])
        for i, entry in enumerate(archive.indices):
            path = entry.filename
            if not path.endswith((".cpdanimation", ".skeleton")):
                continue
            path = prefix + path.split("/", 1)[1]
            try:
                data = archive.load_entry(i).data
                if path.endswith(".skeleton"):
                    skeleton = json.loads(data)
                    names = [x.replace(" ", "_") for x in skeleton["joint_names"]]
                    parents = skeleton["joint_parent_indices"]
                    if len(names) != len(parents):
                        raise ValueError("skeleton")
                    db.execute(
                        "INSERT INTO rigs VALUES(?,?,?)", (path, json.dumps(names), json.dumps(parents))
                    )
                else:
                    if data[:8] != b"RAWANIMA":
                        raise ValueError("format")
                    h = int.from_bytes(data[20:24], "little")
                    ref = data[44:h].decode().replace(chr(92), "/")
                    rig = posixpath.normpath(posixpath.join(posixpath.dirname(path), ref))
                    db.execute("INSERT INTO clips VALUES(?,?,?,?)", (path, rig, Path(path).stem, data))
            except Exception as exc:
                if isinstance(exc, sqlite3.Error):
                    raise
                db.execute("INSERT INTO errors VALUES(?,?)", (path, str(exc)))
            finally:
                archive.entries.pop(i, None)
            if i % 1000 == 0:
                db.commit()
    db.commit()
    print(stem, db.execute("SELECT count(*) FROM clips").fetchone(), flush=True)


def validate(db):
    names = {p: json.loads(n) for p, n in db.execute("SELECT path,names FROM rigs")}
    results = []
    for path, rig, data in db.execute("SELECT path,rig,data FROM clips"):
        status = "ok"
        try:
            if rig not in names:
                raise ValueError("missing rig")
            decode(data, names[rig])
        except (ValueError, IndexError, struct.error) as exc:
            status = str(exc)
        results.append((path, status))
    db.execute("DROP TABLE IF EXISTS checks")
    db.execute("CREATE TABLE checks(path TEXT PRIMARY KEY,status TEXT)")
    db.executemany("INSERT INTO checks VALUES(?,?)", results)
    db.commit()
    print(Counter(status for path, status in results))


def main():
    DB.parent.mkdir(exist_ok=True)
    tmp = DB.with_suffix(".building")
    db = sqlite3.connect(tmp)
    try:
        db.executescript("""
            DROP TABLE IF EXISTS rigs;
            DROP TABLE IF EXISTS clips;
            DROP TABLE IF EXISTS errors;
            CREATE TABLE rigs(path TEXT PRIMARY KEY,names TEXT,parents TEXT);
            CREATE TABLE clips(path TEXT PRIMARY KEY,rig TEXT,name TEXT,data BLOB);
            CREATE TABLE errors(path TEXT,reason TEXT);
        """)
        for stem in ("chr_boss", "chr_player"):
            collect(db, stem)
        db.execute("CREATE INDEX by_rig ON clips(rig,name)")
        db.commit()
        validate(db)
        print("Errors:", db.execute("SELECT count(*) FROM errors").fetchone())
    finally:
        db.close()
    tmp.replace(DB)


if __name__ == "__main__":
    main()
