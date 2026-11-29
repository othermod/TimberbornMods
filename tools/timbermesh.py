#!/usr/bin/env python3
"""Timbermesh codec and vanilla-model extraction, shared by every mod's tools.

A .timbermesh file is a zlib stream around a protobuf-net `Model`; the
field numbers below are the game's DTO layout. Vanilla building models
embed the same protobuf in a MonoBehaviour on a GameObject named by the
blueprint's TimbermeshSpec.Model string, so extraction and authoring
share one representation.

Import it from a mod's tools with the repo root's tools on the path:

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
    import timbermesh

python3, stdlib only; extraction needs UnityPy from the user install.
"""

import os
import struct
import zlib
from pathlib import Path

GAME = Path(os.environ.get(
    "GAME_DATA",
    Path.home() / ".local/share/Steam/steamapps/common/Timberborn/Timberborn_Data",
))

# Consumed vertex-property names and their float dimensions
# (Timbermesh/Timberborn.Timbermesh StaticMeshBuilder.BuildMesh).
PROP_DIMS = {"position": 3, "normal": 3, "tangent": 4, "color": 4,
             "uv0": 2, "uv1": 2, "uv2": 2}


# ---------------------------------------------------------------- proto wire

def rd_varint(buf, p):
    r = s = 0
    while True:
        b = buf[p]
        p += 1
        r |= (b & 0x7F) << s
        if not b & 0x80:
            return r, p
        s += 7


def fields(buf):
    """Yields (field_number, wire_type, value) over a message buffer."""
    p = 0
    while p < len(buf):
        key, p = rd_varint(buf, p)
        fn, wt = key >> 3, key & 7
        if wt == 0:
            v, p = rd_varint(buf, p)
            yield fn, wt, v
        elif wt == 2:
            n, p = rd_varint(buf, p)
            yield fn, wt, buf[p:p + n]
            p += n
        elif wt == 5:
            yield fn, wt, buf[p:p + 4]
            p += 4
        elif wt == 1:
            yield fn, wt, buf[p:p + 8]
            p += 8
        else:
            raise ValueError(f"wiretype {wt} at {p}")


def s32(v):
    return v - (1 << 64) if v >= 1 << 63 else v


def w_varint(v):
    if v < 0:
        v &= (1 << 64) - 1
    out = bytearray()
    while True:
        b = v & 0x7F
        v >>= 7
        out.append(b | (0x80 if v else 0))
        if not v:
            return bytes(out)


def tag(fn, wt):
    return w_varint((fn << 3) | wt)


def ld(fn, payload):
    return tag(fn, 2) + w_varint(len(payload)) + payload


def f32(fn, v):
    return tag(fn, 5) + struct.pack("<f", v)


def f_varint(fn, v):
    return tag(fn, 0) + w_varint(v)


def packed_ints(fn, values):
    return ld(fn, b"".join(w_varint(i) for i in values))


def vec3_msg(fn, v):
    return ld(fn, f32(1, v[0]) + f32(2, v[1]) + f32(3, v[2]))


def quat_msg(fn, v):
    return ld(fn, f32(1, v[0]) + f32(2, v[1]) + f32(3, v[2]) + f32(4, v[3]))


def vec(buf, n):
    out = [0.0] * n
    for fn, wt, v in fields(buf):
        if wt == 5 and 1 <= fn <= n:
            out[fn - 1] = struct.unpack("<f", v)[0]
    return out


def floats(data):
    n = len(data) // 4
    return list(struct.unpack(f"<{n}f", data))


# ---------------------------------------------------------------- model shape

def empty_node(name="", parent=0):
    # Transform defaults are protobuf-materialized zeros, not identity: the
    # DTO floats have no constructor defaults, so an absent field reads back
    # as 0.0 (an absent Scale is (0,0,0), which collapses the model).
    return {"name": name, "parent": parent, "pos": (0.0, 0.0, 0.0),
            "rot": (0.0, 0.0, 0.0, 0.0), "scl": (0.0, 0.0, 0.0),
            "vc": 0, "props": {}, "meshes": [], "anims": []}


def parse_model(proto):
    """Parses a Model protobuf into {"version", "name", "nodes"}.

    Node dictionaries carry parent, name, pos/rot/scl tuples, vertex count,
    per-property {"type", "dim", "data"} (data as flat float list), meshes
    as {"material", "indices"} (unpacked), and animations as raw
    (field_number, bytes) pairs for byte-exact passthrough.
    """
    model = {"nodes": []}
    for fn, wt, v in fields(proto):
        if fn == 1:
            model["version"] = v
        elif fn == 2:
            model["name"] = v.decode()
        elif fn == 3:
            node = empty_node()
            for nfn, nwt, nv in fields(v):
                if nfn == 1:
                    node["parent"] = s32(nv)
                elif nfn == 2:
                    node["name"] = nv.decode()
                elif nfn == 3:
                    node["pos"] = vec(nv, 3)
                elif nfn == 4:
                    node["rot"] = vec(nv, 4)
                elif nfn == 5:
                    node["scl"] = vec(nv, 3)
                elif nfn == 6:
                    node["vc"] = nv
                elif nfn == 7:
                    pname, stype, dim, data = None, 0, 0, b""
                    for pfn, _, pv in fields(nv):
                        if pfn == 1:
                            pname = pv.decode()
                        elif pfn == 2:
                            stype = pv
                        elif pfn == 3:
                            dim = pv
                        elif pfn == 4:
                            data = pv
                    node["props"][pname] = {"type": stype, "dim": dim,
                                            "data": floats(data)}
                elif nfn == 8:
                    mat, packed = None, b""
                    for mfn, _, mv in fields(nv):
                        if mfn == 1:
                            packed = mv
                        elif mfn == 2:
                            mat = mv.decode()
                    idx, p = [], 0
                    while p < len(packed):
                        x, p = rd_varint(packed, p)
                        idx.append(s32(x))
                    node["meshes"].append({"material": mat, "indices": idx})
                elif nfn in (9, 10):
                    node["anims"].append((nfn, nv))
            model["nodes"].append(node)
    return model


def encode_node(node):
    out = f_varint(1, node["parent"]) + ld(2, node["name"].encode())
    # Omit a transform only at the protobuf zero default, never at identity:
    # identity Scale (1,1,1) and Rotation w=1 are non-default and MUST be
    # written, or the importer reads them as zeros (scale 0 hides the model).
    if tuple(node["pos"]) != (0.0, 0.0, 0.0):
        out += vec3_msg(3, node["pos"])
    if tuple(node["rot"]) != (0.0, 0.0, 0.0, 0.0):
        out += quat_msg(4, node["rot"])
    if tuple(node["scl"]) != (0.0, 0.0, 0.0):
        out += vec3_msg(5, node["scl"])
    out += f_varint(6, node["vc"])
    for pname, prop in node["props"].items():
        data = struct.pack(f"<{len(prop['data'])}f", *prop["data"])
        p = ld(1, pname.encode())
        if prop["type"]:
            p += f_varint(2, prop["type"])
        if prop["dim"]:
            p += f_varint(3, prop["dim"])
        p += ld(4, data)
        out += ld(7, p)
    for mesh in node["meshes"]:
        out += ld(8, packed_ints(1, mesh["indices"]) + ld(2, mesh["material"].encode()))
    for afn, raw in node["anims"]:
        out += ld(afn, raw)
    return out


def encode_model(model):
    out = b""
    if "version" in model:
        out += f_varint(1, model["version"])
    if model.get("name"):
        out += ld(2, model["name"].encode())
    for node in model["nodes"]:
        out += ld(3, encode_node(node))
    return out


def read_timbermesh(path):
    return parse_model(zlib.decompress(Path(path).read_bytes()))


def write_timbermesh(model, path, level=6):
    Path(path).write_bytes(zlib.compress(encode_model(model), level))


# ---------------------------------------------------------------- extraction

def extract_model_proto(game_object_name):
    """Returns the raw Model protobuf embedded in a vanilla model asset.

    The blueprint's TimbermeshSpec.Model string names a GameObject of that
    name in resources.assets; its MonoBehaviour payload after the standard
    header is a 4-byte length plus a zlib stream of the protobuf.
    """
    import UnityPy
    files = [GAME / "resources.assets"] + sorted(GAME.glob("sharedassets*.assets"))
    env = UnityPy.load(*map(str, files))
    objects = {obj.path_id: obj for obj in env.objects}
    for obj in env.objects:
        if obj.type.name != "GameObject":
            continue
        try:
            go = obj.read()
        except Exception:
            continue
        if go.m_Name != game_object_name:
            continue
        for comp_pptr in go.m_Component:
            comp = objects[comp_pptr.component.m_PathID]
            if comp.type.name != "MonoBehaviour":
                continue
            raw = comp.get_raw_data()
            pos = 12 + 4 + 12        # gameObject PPtr + enabled + script PPtr
            n = struct.unpack_from("<i", raw, pos)[0]
            pos += 4 + n
            pos = (pos + 3) & ~3
            (plen,) = struct.unpack_from("<i", raw, pos)
            pos += 4
            stream = raw[pos:pos + plen]
            if stream[:2] == b"\x78\x9c":
                return zlib.decompress(stream)
    raise LookupError(f"no embedded timbermesh found for {game_object_name}")
