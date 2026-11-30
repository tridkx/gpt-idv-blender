"""Resolve costume identities and variant inheritance from offline client tables."""

import json
import marshal
import opcode
import re
import struct
from pathlib import Path

from extract_sample import SOURCE, ROOT, IDXWPKFile
from id5mapping.paths.path_restore import _read_thy_rows, get_path_index


def table_constants(data):
    """Neutralize foreign opcodes before CPython initializes its inline caches."""
    if data[21] & 127 != ord("s"):
        raise ValueError("Unexpected table header")
    size=struct.unpack_from("<I",data,22)[0]
    return marshal.loads(data[:26]+bytes([opcode.opmap["NOP"],0])*(size//2)+data[26+size:])


def read_literal_table(data):
    """Read only literal dictionary construction in this client's generated pydata."""
    code = table_constants(data)
    raw = data[26:26 + struct.unpack_from("<I", data, 22)[0]]
    stack = []
    extended = 0
    started = False
    for op, arg in zip(raw[::2], raw[1::2]):
        arg += extended
        extended = 0
        if op == 0x84:
            extended = arg << 8
            continue
        if not started:
            started = op==0xC0 and code.co_names[arg]=="_reload_all"
            continue
        if op in (0, 0xD8):
            continue
        if op == 0x3D:
            stack.append(None)
        elif op == 0xF0:
            stack.append(code.co_names[arg])
        elif op == 0xD3:
            stack.append(code.co_consts[arg])
        elif op == 0xE9:
            pairs = [stack.pop() for _ in range(2 * arg)][::-1]
            stack.append(dict(zip(pairs[::2], pairs[1::2])))
        elif op == 0xEE:
            value, key = stack.pop(), stack.pop()
            stack[-arg][key] = value
        elif op == 0x99:
            keys = stack.pop()
            values = [stack.pop() for _ in range(arg)][::-1]
            stack.append(dict(zip(keys, values, strict=True)))
        elif op == 0x79:
            values = stack.pop()
            stack[-arg].update(values)
        elif op == 0xB4:
            args = [stack.pop() for _ in range(arg)][::-1]
            constructor = stack.pop()
            assert stack.pop() is None and constructor in ("TD", "OD")
            stack.append(args[-1])
        elif op == 0xC0 and code.co_names[arg] == "data":
            return stack.pop()
        else:
            raise ValueError(f"Unexpected table operation {op:#x}")
    raise ValueError("Missing data table")


def expand(rows):
    expanded = {}
    def row(key):
        if key not in expanded:
            entry = rows[key]
            if isinstance(entry, dict):
                expanded[key] = entry
            else:
                parent, count, *fields = entry
                updated = row(parent).copy()
                updated.update(zip(fields[:2*count:2], fields[1:2*count:2], strict=True))
                for deleted in fields[2*count:]:
                    updated.pop(deleted, None)
                expanded[key] = updated
        return expanded[key]
    for key in rows:
        row(key)
    return expanded


def unsigned(data, offset):
    value = shift = 0
    while True:
        byte = data[offset]
        offset += 1
        value |= (byte & 127) << shift
        if byte < 128:
            return value, offset
        shift += 7


def language_pairs(payload):
    data = next(x for x in table_constants(payload).co_consts if isinstance(x, bytes))
    count, = struct.unpack_from("<I", data)
    offsets = struct.unpack_from(f"<{count+1}I", data, 4)
    start = 8 + 4 * count
    strings = [data[start+a:start+b].decode() for a,b in zip(offsets, offsets[1:])]
    table = data[start+offsets[-1]:]
    header, = struct.unpack_from("<I", table)
    if table[header] != 0x76:
        raise ValueError("Unknown translation table")
    size, offset = unsigned(table, header+3)
    for _, pos in struct.iter_unpack("<II", table[offset:offset+8*size]):
        key, pos = unsigned(table, pos)
        value, _ = unsigned(table, pos)
        yield strings[key], strings[value]


def main():
    path_index = get_path_index()
    paths = {}
    entries = {}
    for directory in (SOURCE/"base", SOURCE):
        reader = IDXWPKFile(str(directory/"script.idx"))
        for i, entry in enumerate(reader.indices):
            entries[entry.raw_hash_hex] = (reader, i)
        for k, item, digest in _read_thy_rows(str(directory/"script.thy")):
            if item is not None and (name := path_index.lookup(k, item)):
                paths[name] = digest
    def read(path):
        reader, index = entries[paths["script/pydata/"+path+".nxs"]]
        return reader.load_entry(index).get_export_data(decoded=False)
    clothes = expand(read_literal_table(read("cloth")))
    players = expand(read_literal_table(read("player")))
    translations = {}
    for path in paths:
        if re.fullmatch(r"script/pydata/pydata_bin/(unusual_)?all_tid_chs_\d+_bin.nxs", path):
            if paths[path] in entries:
                translations.update(language_pairs(read(path.removeprefix("script/pydata/")[:-4])))
    translations.update(language_pairs(read("pydata_bin/all_tid_chs_diff_bin")))
    changes=read_literal_table(read("cloth_model_change_index"))
    forms=read_literal_table(read("cloth_model_change_params"))
    output = {}
    for key, record in clothes.items():
        player = players.get(record.get("role_id"), {})
        name = record.get("name", "")
        role = player.get("player_tid", "")
        if role not in translations:
            role = player.get("g_name", "")
        localized_role = re.sub(r"#c[0-9a-fA-F]{6}|#n|【角色】", "", translations.get(role, ""))
        localized_name = translations.get(name) or translations.get(record.get("g_name"), "")
        localized_name = re.sub(r"^【(?:时装|奇珍时装|稀世时装)】", "", localized_name)
        variant_ids=[forms[i]["cloth_id"] for i in changes.get(key,{}).get("idx_lst",())
                     if i in forms and forms[i].get("cloth_id") in clothes and forms[i]["cloth_id"]!=key]
        output[key] = dict(record=record, variant_ids=variant_ids,role=localized_role, name=localized_name,
                           role_tid=role, name_tid=name)
    dest = ROOT/"catalog"
    dest.mkdir(exist_ok=True)
    (dest/"costumes.json").write_text(json.dumps(output,ensure_ascii=False,indent=1),encoding="utf-8")


if __name__ == "__main__":
    main()
