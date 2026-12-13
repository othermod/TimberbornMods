#!/usr/bin/env python3
"""Plant mesh kit shared by the plant generators: a flat-shaded Node that
collects faces, the watertightness guards, and the timbermesh writer.

Import it from a mod's tools with the repo root's tools on the path:

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
    import plantmesh

Every vertex carries position, normal, tangent, color, uv0 (the atlas
texel), uv1 (the wind phase and bend), and uv2 (the detail layer). A
quad may carry one tint or normal per corner; a node with tilted columns
registers its rings (node.rings) so the convex guard checks each in its
own plane.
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
    def __init__(self, name, *, pos=(0.0, 0.0, 0.0), rot=(0.0, 0.0, 0.0, 1.0),
                 scl=(1.0, 1.0, 1.0), material=None, allow_concave=False):
        self.name = name
        self.pos_t = tuple(pos)
        self.rot_t = tuple(rot)
        self.scl_t = tuple(scl)
        self.material = material
        self.allow_concave = allow_concave
        self.pos = []
        self.nrm = []
        self.tan = []
        self.col = []
        self.uv0 = []
        self.uv1 = []
        self.uv2 = []
        self.indices = []
        self.rings = None      # tilted columns register (tangent, points) for the convex guard
        self.children = []

    def _face(self, pts, uv, tint, uv2, normal, uv1=None):
        # The game shows faces whose winding cross points outward (verified
        # against the vanilla succulent mesh); honor the authored normal.
        smooth = isinstance(normal[0], (tuple, list))
        facing = [_sum(normal)] if smooth else [normal]
        if _dot(_normal(pts[0], pts[1], pts[2]), facing[0]) < 0:
            pts = [pts[0]] + pts[1:][::-1]
            if len(uv) > 2:
                uv = [uv[0]] + uv[1:][::-1]
            if len(uv2) > 2 and isinstance(uv2[0], (tuple, list)):
                uv2 = [uv2[0]] + uv2[1:][::-1]
            if uv1 is not None and len(uv1) > 2 and isinstance(uv1[0], (tuple, list)):
                uv1 = [uv1[0]] + uv1[1:][::-1]
            if isinstance(tint[0], (tuple, list)):
                tint = [tint[0]] + tint[1:][::-1]
            if smooth:
                normal = [normal[0]] + normal[1:][::-1]
        base = len(self.pos)
        tangent = _tangent(pts, facing[0])
        per_vertex = len(uv) > 2
        uvs = uv if per_vertex else [uv] * len(pts)
        # uv2 is one point per face, or four corners when a face carries art
        uv2s = uv2 if len(uv2) == len(pts) and isinstance(uv2[0], (tuple, list)) \
            else [uv2] * len(pts)
        uv1s = None
        if uv1 is not None:
            uv1s = uv1 if len(uv1) == len(pts) and isinstance(uv1[0], (tuple, list)) \
                else [uv1] * len(pts)
        for k, p in enumerate(pts):
            self.pos.append(p)
            self.nrm.append(normal[k] if smooth else normal)
            self.tan.append(tangent)
            c = tint[k] if isinstance(tint[0], (tuple, list)) else tint
            self.col.append((c[0], c[1], c[2], 1.0))
            self.uv0.append(uvs[k])
            self.uv1.append(uv1s[k] if uv1s is not None
                            else (WIND_U, max(0.0, p[1]) / 1.35 * WIND_BEND_MAX + 0.0005))
            self.uv2.append(uv2s[k])
        if len(pts) == 3:
            self.indices += [base, base + 1, base + 2]
        else:
            self.indices += [base, base + 1, base + 2, base, base + 2, base + 3]

    def quad(self, p0, p1, p2, p3, uv, tint, uv2=NULL_UV2, outward=None, normals=None, uv1=None):
        n = _normal(p0, p1, p2)
        if outward is not None and _dot(n, outward) < 0:
            p1, p3 = p3, p1
            if len(uv) > 2:
                uv = [uv[0], uv[3], uv[2], uv[1]]
            if len(uv2) > 2 and isinstance(uv2[0], (tuple, list)):
                uv2 = [uv2[0], uv2[3], uv2[2], uv2[1]]
            if uv1 is not None and len(uv1) > 2 and isinstance(uv1[0], (tuple, list)):
                uv1 = [uv1[0], uv1[3], uv1[2], uv1[1]]
            if isinstance(tint[0], (tuple, list)):
                tint = [tint[0], tint[3], tint[2], tint[1]]
            if normals is not None:
                normals = [normals[0], normals[3], normals[2], normals[1]]
        self._face([p0, p1, p2, p3], uv, tint, uv2, normals if normals is not None else n, uv1=uv1)

    def tri_n(self, p0, p1, p2, uv, tint, uv2, normals, outward, uv1=None):
        """A smooth-shaded triangle; normals is one vector per corner."""
        if _dot(_normal(p0, p1, p2), outward) < 0:
            p1, p2 = p2, p1
            uv = [uv[0], uv[2], uv[1]]
            if isinstance(tint[0], (tuple, list)):
                tint = [tint[0], tint[2], tint[1]]
            if len(uv2) > 2 and isinstance(uv2[0], (tuple, list)):
                uv2 = [uv2[0], uv2[2], uv2[1]]
            if uv1 is not None and len(uv1) > 2 and isinstance(uv1[0], (tuple, list)):
                uv1 = [uv1[0], uv1[2], uv1[1]]
            normals = [normals[0], normals[2], normals[1]]
        self._face([p0, p1, p2], uv, tint, uv2, normals, uv1=uv1)

    def tri(self, p0, p1, p2, uv, tint, uv2=NULL_UV2, outward=None, uv1=None):
        n = _normal(p0, p1, p2)
        if outward is not None and _dot(n, outward) < 0:
            n = (-n[0], -n[1], -n[2])
        self._face([p0, p1, p2], uv, tint, uv2, n, uv1=uv1)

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


def _sum(vs):
    """The unit-length sum of a list of vectors."""
    out = [sum(v[k] for v in vs) for k in range(3)]
    return _unit(out)


def _unit(v):
    l = math.sqrt(_dot(v, v)) or 1.0
    return (v[0] / l, v[1] / l, v[2] / l)


def _tangent(pts, normal):
    # Unit tangent along the face's first edge, orthogonalized against the
    # normal, w=-1 like the vanilla plants ship.
    ex = (pts[1][0] - pts[0][0], pts[1][1] - pts[0][1], pts[1][2] - pts[0][2])
    d = _dot(ex, normal)
    t = (ex[0] - d * normal[0], ex[1] - d * normal[1], ex[2] - d * normal[2])
    l = math.sqrt(t[0] ** 2 + t[1] ** 2 + t[2] ** 2) or 1.0
    return (t[0] / l, t[1] / l, t[2] / l, -1.0)


def _assert_convex(poly, name, where):
    seen = set()
    unique = []
    for p in poly:
        if p not in seen:
            seen.add(p)
            unique.append(p)
    if len(unique) < 3:
        return
    cx = sum(p[0] for p in unique) / len(unique)
    cz = sum(p[1] for p in unique) / len(unique)
    unique.sort(key=lambda p: math.atan2(p[1] - cz, p[0] - cx))
    sign = 0
    n = len(unique)
    for i in range(n):
        ax, az = unique[i][0] - cx, unique[i][1] - cz
        bx, bz = unique[(i + 1) % n][0] - cx, unique[(i + 1) % n][1] - cz
        cross = ax * bz - az * bx
        if cross:
            s = 1 if cross > 0 else -1
            if sign and s != sign:
                raise AssertionError(f"{name}: concave ring at {where}")
            sign = s


def check_convex(node, name):
    """Build guard: every ring turn must keep the same sign, so the cross
    section stays convex and the game's culling cannot open holes. A node
    that registers tilted rings (node.rings) is checked ring by ring in
    each ring's own plane; otherwise rings are taken as level cuts."""
    if node.rings is not None:
        for i, (tangent, pts) in enumerate(node.rings):
            c = _unit(tangent)
            ref = (0.0, 0.0, 1.0) if abs(c[2]) < 0.9 else (1.0, 0.0, 0.0)
            e1 = _unit((c[1] * ref[2] - c[2] * ref[1], c[2] * ref[0] - c[0] * ref[2],
                        c[0] * ref[1] - c[1] * ref[0]))
            e2 = (c[1] * e1[2] - c[2] * e1[1], c[2] * e1[0] - c[0] * e1[2], c[0] * e1[1] - c[1] * e1[0])
            _assert_convex([(_dot(p, e1), _dot(p, e2)) for p in pts], name, f"ring {i}")
        return
    rings = {}
    for p in node.pos:
        rings.setdefault(round(p[1], 4), []).append((p[0], p[2]))
    for y, pts in rings.items():
        _assert_convex(pts, name, f"y={y}")


def check_manifold(node, name, check_orientation=False):
    """Build guard: every geometric edge of the model must be used by
    exactly two triangles - the mesh is a watertight solid, no cracks."""
    ids = {}

    def vid(p):
        key = (round(p[0], 4), round(p[1], 4), round(p[2], 4))
        return ids.setdefault(key, len(ids))

    edges = {}
    directed = {}
    for i in range(0, len(node.indices), 3):
        a, b, c = (vid(node.pos[node.indices[i + k]]) for k in range(3))
        for u, v in ((a, b), (b, c), (c, a)):
            e = (u, v) if u < v else (v, u)
            edges[e] = edges.get(e, 0) + 1
            directed[(u, v)] = directed.get((u, v), 0) + 1
    bad = [e for e, count in edges.items() if count != 2]
    assert not bad, f"{name}: {len(bad)} non-manifold edges, e.g. {bad[:3]}"
    if check_orientation:
        flipped = [e for e in edges if directed.get(e, 0) != 1 or directed.get((e[1], e[0]), 0) != 1]
        assert not flipped, f"{name}: {len(flipped)} inconsistently wound edges, e.g. {flipped[:3]}"

# ---------------------------------------------------------------- output


def _encode_node(node, parent, material):
    def prop(pname, dim, values):
        data = b"".join(struct.pack("<" + "f" * dim, *v[:dim]) for v in values)
        return tm.ld(1, pname.encode()) + tm.f_varint(2, 4) + tm.f_varint(3, dim) + tm.ld(4, data)

    mat = node.material or material
    return (tm.f_varint(1, parent) + tm.ld(2, node.name.encode())
            + tm.vec3_msg(3, node.pos_t)
            + tm.f_varint(6, len(node.pos))
            + tm.ld(7, prop("position", 3, node.pos))
            + tm.ld(7, prop("normal", 3, node.nrm))
            + tm.ld(7, prop("tangent", 4, node.tan))
            + tm.ld(7, prop("color", 4, node.col))
            + tm.ld(7, prop("uv0", 2, node.uv0))
            + tm.ld(7, prop("uv1", 2, node.uv1))
            + tm.ld(7, prop("uv2", 2, node.uv2))
            + tm.ld(8, tm.packed_ints(1, node.indices) + tm.ld(2, mat.encode()))
            + tm.quat_msg(4, node.rot_t)
            + tm.vec3_msg(5, node.scl_t))


def serialize(node, material):
    # the wire order is the shipped one: rotation and scale follow the submesh
    parts = [tm.f_varint(1, 1), tm.ld(2, node.name.encode()),
             tm.ld(3, _encode_node(node, -1, material))]
    for child in node.children:
        parts.append(tm.ld(3, _encode_node(child, 0, material)))
    return zlib.compress(b"".join(parts), 6)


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
    allowed = {material} if isinstance(material, str) else set(material)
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
            assert mf[2][0][1].decode() in allowed, "material name"


def _check_node(node, label):
    check_manifold(node, label, check_orientation=node.allow_concave)
    if not node.allow_concave:
        check_convex(node, label)
    for t in range(0, len(node.indices), 3):
        a, b, c = (node.pos[node.indices[t + k]] for k in range(3))
        assert len({a, b, c}) == 3, f"degenerate triangle in {label}"
        assert _normal(a, b, c) != (0.0, 0.0, 0.0)


def write_model(name, node, mesh_dir, material):
    """Runs every guard on the node, writes mesh_dir/<name>.timbermesh, and
    returns the node's stats."""
    _check_node(node, name)
    mats = {node.material or material}
    for child in node.children:
        _check_node(child, f"{name}/{child.name}")
        mats.add(child.material or material)
    blob = serialize(node, material)
    validate(blob, mats)
    (mesh_dir / f"{name}.timbermesh").write_bytes(blob)
    return node.stats()
