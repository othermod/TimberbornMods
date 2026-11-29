#!/usr/bin/env python3
"""Plant mesh kit shared by the plant generators: a flat-shaded Node that
collects faces, the watertightness guards, and the timbermesh writer.

Import it from a mod's tools with the repo root's tools on the path:

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
    import plantmesh

Every vertex carries position, normal, tangent, color, uv0 (the atlas
texel), uv1 (the wind phase and bend), and uv2 (the detail layer).
python3, stdlib only.
"""

import math
import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import timbermesh as tm  # noqa: E402

NULL_UV2 = (0.03, 0.03)   # uv2 for the detail layer: a guaranteed-transparent corner of the Succulent atlas
WIND_U = 0.47          # succulent parity: phase ~0.47, tiny bend growing with y
WIND_BEND_MAX = 0.012


def mottle(*key):
    """Deterministic 0..1 hash; drives every per-face color variation."""
    h = 0
    for k in key:
        h = (h * 1000003 + int(k * 83492791)) & 0xFFFFFFFF
    return ((h ^ (h >> 13)) * 1274126177 & 0xFFFFFFFF) / 0xFFFFFFFF

# ---------------------------------------------------------------- mesh kit
# Flat-shaded like the vanilla plants; quads share their four vertices
# between the two triangles, so vertex counts stay near the vanilla scale.


class Node:
    def __init__(self, name):
        self.name = name
        self.pos = []
        self.nrm = []
        self.tan = []
        self.col = []
        self.uv0 = []
        self.uv1 = []
        self.uv2 = []
        self.indices = []

    def _face(self, pts, uv, tint, uv2, normal):
        # The game shows faces whose winding cross points outward (verified
        # against the vanilla succulent mesh); honor the authored normal.
        if _dot(_normal(pts[0], pts[1], pts[2]), normal) < 0:
            pts = [pts[0]] + pts[1:][::-1]
            if len(uv) > 2:
                uv = [uv[0]] + uv[1:][::-1]
        base = len(self.pos)
        tangent = _tangent(pts, normal)
        per_vertex = len(uv) > 2
        uvs = uv if per_vertex else [uv] * len(pts)
        for k, p in enumerate(pts):
            self.pos.append(p)
            self.nrm.append(normal)
            self.tan.append(tangent)
            self.col.append((tint[0], tint[1], tint[2], 1.0))
            self.uv0.append(uvs[k])
            self.uv1.append((WIND_U, max(0.0, p[1]) / 1.35 * WIND_BEND_MAX + 0.0005))
            self.uv2.append(uv2)
        if len(pts) == 3:
            self.indices += [base, base + 1, base + 2]
        else:
            self.indices += [base, base + 1, base + 2, base, base + 2, base + 3]

    def quad(self, p0, p1, p2, p3, uv, tint, uv2=NULL_UV2, outward=None):
        n = _normal(p0, p1, p2)
        if outward is not None and _dot(n, outward) < 0:
            n = (-n[0], -n[1], -n[2])
            p1, p3 = p3, p1
            if len(uv) > 2:
                uv = [uv[0], uv[3], uv[2], uv[1]]
        self._face([p0, p1, p2, p3], uv, tint, uv2, n)

    def tri(self, p0, p1, p2, uv, tint, uv2=NULL_UV2, outward=None):
        n = _normal(p0, p1, p2)
        if outward is not None and _dot(n, outward) < 0:
            n = (-n[0], -n[1], -n[2])
        self._face([p0, p1, p2], uv, tint, uv2, n)

    def stats(self):
        xs = [p[0] for p in self.pos]
        ys = [p[1] for p in self.pos]
        zs = [p[2] for p in self.pos]
        return {"verts": len(self.pos), "tris": len(self.indices) // 3,
                "min": (min(xs), min(ys), min(zs)), "max": (max(xs), max(ys), max(zs))}


def _normal(a, b, c):
    u = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
    v = (c[0] - a[0], c[1] - a[1], c[2] - a[2])
    n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
    l = math.sqrt(n[0] ** 2 + n[1] ** 2 + n[2] ** 2) or 1.0
    return (n[0] / l, n[1] / l, n[2] / l)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _tangent(pts, normal):
    # Unit tangent along the face's first edge, orthogonalized against the
    # normal, w=-1 like the vanilla plants ship.
    ex = (pts[1][0] - pts[0][0], pts[1][1] - pts[0][1], pts[1][2] - pts[0][2])
    d = _dot(ex, normal)
    t = (ex[0] - d * normal[0], ex[1] - d * normal[1], ex[2] - d * normal[2])
    l = math.sqrt(t[0] ** 2 + t[1] ** 2 + t[2] ** 2) or 1.0
    return (t[0] / l, t[1] / l, t[2] / l, -1.0)


def check_convex(node, name):
    """Build guard: every horizontal ring turn must keep the same sign, so
    the cross section stays convex and the game's culling cannot open holes."""
    rings = {}
    for p in node.pos:
        rings.setdefault(round(p[1], 4), []).append((p[0], p[2]))
    for y, pts in rings.items():
        seen = set()
        poly = []
        for x, z in pts:
            if (x, z) not in seen:
                seen.add((x, z))
                poly.append((x, z))
        if len(poly) < 3:
            continue
        cx = sum(p[0] for p in poly) / len(poly)
        cz = sum(p[1] for p in poly) / len(poly)
        poly.sort(key=lambda p: math.atan2(p[1] - cz, p[0] - cx))
        sign = 0
        n = len(poly)
        for i in range(n):
            ax, az = poly[i][0] - cx, poly[i][1] - cz
            bx, bz = poly[(i + 1) % n][0] - cx, poly[(i + 1) % n][1] - cz
            cross = ax * bz - az * bx
            if cross:
                s = 1 if cross > 0 else -1
                if sign and s != sign:
                    raise AssertionError(f"{name}: concave ring at y={y}")
                sign = s


def check_manifold(node, name):
    """Build guard: every geometric edge of the model must be used by
    exactly two triangles - the mesh is a watertight solid, no cracks."""
    ids = {}

    def vid(p):
        key = (round(p[0], 4), round(p[1], 4), round(p[2], 4))
        return ids.setdefault(key, len(ids))

    edges = {}
    for i in range(0, len(node.indices), 3):
        a, b, c = (vid(node.pos[node.indices[i + k]]) for k in range(3))
        for e in ((a, b), (b, c), (c, a)):
            e = tuple(sorted(e))
            edges[e] = edges.get(e, 0) + 1
    bad = [e for e, count in edges.items() if count != 2]
    assert not bad, f"{name}: {len(bad)} non-manifold edges, e.g. {bad[:3]}"

# ---------------------------------------------------------------- output


def serialize(node, material):
    # the wire order is the shipped one: rotation and scale follow the submesh
    def prop(pname, dim, values):
        data = b"".join(struct.pack("<" + "f" * dim, *v[:dim]) for v in values)
        return tm.ld(1, pname.encode()) + tm.f_varint(2, 4) + tm.f_varint(3, dim) + tm.ld(4, data)

    body = (tm.f_varint(1, -1) + tm.ld(2, node.name.encode())
            + tm.vec3_msg(3, (0.0, 0.0, 0.0))
            + tm.f_varint(6, len(node.pos))
            + tm.ld(7, prop("position", 3, node.pos))
            + tm.ld(7, prop("normal", 3, node.nrm))
            + tm.ld(7, prop("tangent", 4, node.tan))
            + tm.ld(7, prop("color", 4, node.col))
            + tm.ld(7, prop("uv0", 2, node.uv0))
            + tm.ld(7, prop("uv1", 2, node.uv1))
            + tm.ld(7, prop("uv2", 2, node.uv2))
            + tm.ld(8, tm.packed_ints(1, node.indices) + tm.ld(2, material.encode()))
            + tm.ld(4, tm.f32(4, 1.0))
            + tm.ld(5, tm.f32(1, 1.0) + tm.f32(2, 1.0) + tm.f32(3, 1.0)))
    return zlib.compress(tm.f_varint(1, 1) + tm.ld(2, node.name.encode())
                         + tm.ld(3, body), 6)


def _parse_fields(data: bytes) -> dict:
    """Generic protobuf wire reader: {field: [(wire, value), ...]}."""
    out = {}
    for fnum, wire, value in tm.fields(data):
        assert wire in (0, 2, 5), f"unexpected wire type {wire}"
        out.setdefault(fnum, []).append((wire, tm.s32(value) if wire == 0 else value))
    return out


def validate(blob: bytes, material: str) -> None:
    """Full structural round-trip of an emitted model, the same properties the
    game's TimbermeshReader will exercise."""
    assert blob[0] == 0x78 and blob[1] == 0x9C, "missing zlib header"
    model = _parse_fields(zlib.decompress(blob))
    assert model[1][0][1] == 1, "version must be 1"
    name = model[2][0][1]
    assert isinstance(name, bytes) and name, "model name"
    nodes = model.get(3, [])
    assert nodes, "no nodes"
    for node_raw in nodes:
        nf = _parse_fields(node_raw[1])
        parent = nf[1][0][1]
        assert -1 <= parent < len(nodes), "parent index"
        vcount = nf[6][0][1]
        assert vcount > 0
        sizes = {"position": 12, "normal": 12, "tangent": 16, "color": 16,
                 "uv0": 8, "uv1": 8, "uv2": 8}
        for _, pdata in nf.get(7, []):
            pf = _parse_fields(pdata)
            pname = pf[1][0][1].decode()
            assert pname in sizes, f"unknown prop {pname}"
            assert pf[2][0][1] == 4 and pf[3][0][1] * 4 == sizes[pname], \
                f"prop {pname} type/dimension"
            assert len(pf[4][0][1]) == vcount * sizes[pname], f"prop {pname} bytes"
        assert nf.get(8), "no submesh"
        for _, mdata in nf.get(8, []):
            mf = _parse_fields(mdata)
            idx_bytes = mf[1][0][1]
            q = 0
            count = 0
            while q < len(idx_bytes):
                v, q = tm.rd_varint(idx_bytes, q)
                assert v < vcount, "index out of range"
                count += 1
            assert count % 3 == 0 and count > 0, "triangle count"
            assert mf[2][0][1].decode() == material, "material name"


def write_model(name, node, mesh_dir, material):
    """Runs every guard on the node, writes mesh_dir/<name>.timbermesh, and
    returns the node's stats."""
    check_manifold(node, name)
    check_convex(node, name)
    for t in range(0, len(node.indices), 3):
        a, b, c = (node.pos[node.indices[t + k]] for k in range(3))
        assert len({a, b, c}) == 3, f"degenerate triangle in {name}"
        assert _normal(a, b, c) != (0.0, 0.0, 0.0)
    blob = serialize(node, material)
    validate(blob, material)
    (mesh_dir / f"{name}.timbermesh").write_bytes(blob)
    return node.stats()
