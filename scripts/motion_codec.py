"""RAWANIMA tracks shared by the database builder and Blender."""

import math
import struct


def rotation(word):
    from mathutils import Quaternion

    # The top two bits select the omitted component in XYZW order.
    omitted = word >> 30
    q = [0.0] * 4
    for i in range(3):
        value = (word >> (10 * i)) & 1023
        q[(omitted - 1 - i) % 4] = (value - 512) / (512 * math.sqrt(2))
    q[omitted] = math.sqrt(1 - sum(x * x for x in q))
    return Quaternion((q[3], *q[:3]))


def decode(data, joints):
    h = struct.unpack_from("<I", data, 20)[0]
    if data[:8] != b"RAWANIMA" or data[h : h + 4] != b"HEAD":
        raise ValueError("header")
    fps, seconds = struct.unpack_from("<ff", data, h + 8)
    duration = round(fps * seconds)
    if not 1 <= fps <= 240 or duration < 0:
        raise ValueError("duration")
    if data[h + 40 : h + 44] != b"DATA" or data[h + 24 : h + 26] != bytes((2, 3)) or data[h + 48] != 4:
        raise ValueError("encoding")
    end = h + 48 + struct.unpack_from("<I", data, h + 44)[0]
    count_names = struct.unpack_from("<I", data, end + 8)[0] - 1
    if data[end : end + 4] != b"NAME" or not 0 < count_names <= len(joints):
        raise ValueError("track count")
    p = end + 16 + struct.unpack_from("<I", data, end + 12)[0]
    pos = h + 49
    tracks = {}
    available = set(joints)
    for _ in range(count_names):
        size = struct.unpack_from("<I", data, p)[0]
        p += 4
        name = data[p : p + size].decode().replace(" ", "_")
        p += size
        if name not in available:
            raise ValueError("unknown or duplicate joint")
        available.remove(name)
        channels = []
        for fmt, width in (("<H3e", 8), ("<H3e", 8), ("<HI", 6)):
            count = struct.unpack_from("<H", data, pos)[0]
            pos += 2
            stop = pos + count * width
            if stop > end:
                raise ValueError("channel size")
            keys = list(struct.iter_unpack(fmt, data[pos:stop]))
            times = [k[0] for k in keys]
            if times != sorted(set(times)) or (times and times[-1] > duration):
                raise ValueError("key times")
            if width == 8 and any(not math.isfinite(x) for key in keys for x in key[1:]):
                raise ValueError("invalid vector")
            channels.append(keys)
            pos = stop
        tracks[name] = channels
    if any(data[pos:end]):
        raise ValueError("extra data")
    return fps, duration, tracks
