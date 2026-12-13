#!/usr/bin/env python3
"""Building model kit, the one method every building generator uses: the
vector and uv math, polygon triangulation, the flat-shaded Node that
collects faces, the primitives two recipes share, the timbermesh
serializer, and the material whitelist check. A mod's recipe holds only
its own geometry.

Import it from a mod's tools with the repo root's tools on the path:

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
    import modelkit as mk
"""

import json
import math
import zlib
import zipfile
from pathlib import Path

import timbermesh as tm

GAME_DATA = Path.home() / ".local/share/Steam/steamapps/common/Timberborn/Timberborn_Data"

X, Y, Z = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)
UP, DOWN = Y, (0.0, -1.0, 0.0)


# ---------------------------------------------------------------- vectors

def add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def mul(a, k):
    return (a[0] * k, a[1] * k, a[2] * k)


def had(a, b):
    return (a[0] * b[0], a[1] * b[1], a[2] * b[2])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def unit(a):
    length = math.sqrt(dot(a, a))
    return mul(a, 1.0 / length) if length > 1e-12 else (0.0, 0.0, 0.0)


def lerp(a, b, t):
    return a + (b - a) * t


def lerp3(a, b, t):
    return (lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t))


def polar(r, a, y=0.0):
    return (r * math.cos(a), y, r * math.sin(a))


def basis(d):
    seed = Y if abs(d[1]) < 0.9 else X
    e1 = unit(cross(seed, d))
    return e1, unit(cross(d, e1))


def under_factor(normal, under):
    """1 for every face, falling to `under` on faces that point straight down."""
    return 1.0 - (1.0 - under) * max(0.0, -normal[1])


def polygon_normal(points):
    total = (0.0, 0.0, 0.0)
    for i, p in enumerate(points):
        q = points[(i + 1) % len(points)]
        total = add(total, (
            (p[1] - q[1]) * (p[2] + q[2]),
            (p[2] - q[2]) * (p[0] + q[0]),
            (p[0] - q[0]) * (p[1] + q[1]),
        ))
    return unit(total)


def triangulate(points, normal):
    """Ear clipping of a simple polygon; triangles wind along the normal."""
    e1, e2 = basis(normal)
    flat = [(dot(p, e1), dot(p, e2)) for p in points]
    area = sum(
        flat[i][0] * flat[(i + 1) % len(flat)][1]
        - flat[(i + 1) % len(flat)][0] * flat[i][1]
        for i in range(len(flat))
    )
    order = list(range(len(flat)))
    if area < 0:
        order.reverse()

    def turn(o, a, b):
        return ((flat[a][0] - flat[o][0]) * (flat[b][1] - flat[o][1])
                - (flat[a][1] - flat[o][1]) * (flat[b][0] - flat[o][0]))

    def inside(p, a, b, c):
        return (turn(a, b, p) >= -1e-12
                and turn(b, c, p) >= -1e-12
                and turn(c, a, p) >= -1e-12)

    tris = []
    while len(order) > 3:
        ear = None
        for k in range(len(order)):
            o, a, b = order[k - 1], order[k], order[(k + 1) % len(order)]
            if turn(o, a, b) <= 1e-12:
                continue
            others = [order[j] for j in range(len(order))
                      if j not in (k - 1, k, (k + 1) % len(order))]
            if not any(inside(p, o, a, b) for p in others):
                ear = k
                break
        if ear is None:
            break
        tris.append((order[ear - 1], order[ear], order[(ear + 1) % len(order)]))
        del order[ear]
    for k in range(1, len(order) - 1):
        tris.append((order[0], order[k], order[k + 1]))
    return tris


def compute_tangent(points, uvs, normal):
    dp1, dp2 = sub(points[1], points[0]), sub(points[2], points[0])
    du1 = (uvs[1][0] - uvs[0][0], uvs[1][1] - uvs[0][1])
    du2 = (uvs[2][0] - uvs[0][0], uvs[2][1] - uvs[0][1])
    det = du1[0] * du2[1] - du2[0] * du1[1]
    if abs(det) > 1e-14:
        t = sub(mul(dp1, du2[1] / det), mul(dp2, du1[1] / det))
        b = sub(mul(dp2, du1[0] / det), mul(dp1, du2[0] / det))
        t = sub(t, mul(normal, dot(normal, t)))
        if dot(t, t) > 1e-14:
            t = unit(t)
            return t, (1.0 if dot(cross(normal, t), b) >= 0.0 else -1.0)
    return unit(cross(normal, X if abs(normal[0]) < 0.9 else Z)), 1.0


def uv_fit(corners, rect, axis_u, axis_v):
    """Stretches the rect over the corners' extent along two axes."""
    pu = [dot(c, axis_u) for c in corners]
    pv = [dot(c, axis_v) for c in corners]
    lo_u, lo_v = min(pu), min(pv)
    su = (max(pu) - lo_u) or 1.0
    sv = (max(pv) - lo_v) or 1.0
    return [
        (rect[0] + (p - lo_u) / su * (rect[2] - rect[0]),
         rect[1] + (q - lo_v) / sv * (rect[3] - rect[1]))
        for p, q in zip(pu, pv)
    ]


def stone_window(node, corners, axes, scale, zones, fallback):
    """A corner-to-uv map into a random atlas window sized for `corners`, set in a zone that holds it."""
    low = [min(dot(c, a) for c in corners) for a in axes]
    spans = [max(dot(c, a) for c in corners) - l for a, l in zip(axes, low)]
    s = min(scale, 0.96 / max(max(spans), 1e-6))
    rooms = [z for z in zones if spans[0] * s <= z[2] - z[0] and spans[1] * s <= z[3] - z[1]]
    zone = rooms[node.rng.randrange(len(rooms))] if rooms else fallback
    origin = [node.rng.uniform(zone[k], zone[k + 2] - span * s) for k, span in enumerate(spans)]
    return lambda cs: [
        (origin[0] + (dot(c, axes[0]) - low[0]) * s,
         origin[1] + (dot(c, axes[1]) - low[1]) * s)
        for c in cs
    ]


# ---------------------------------------------------------------- mesh node

class Node:
    """Flat-shaded mesh node carrying position, normal, tangent, vertex color, and uv0."""

    def __init__(self, name, rng, parent=-1, position=(0.0, 0.0, 0.0),
                 rotation=(0.0, 0.0, 0.0, 1.0), scale=(1.0, 1.0, 1.0)):
        self.name = name
        self.rng = rng
        self.parent = parent
        self.position = position
        self.rotation = rotation
        self.scale = scale
        self.tint = (1.0, 1.0, 1.0)
        self.parts = {}
        self.animation = None

    def face(self, corners, material, uv, tone=1.0, out=UP):
        """A planar simple polygon; `out` names the outside, so the winding follows it; a tone may be an rgb."""
        pts = [tuple(float(c) for c in p) for p in corners]
        count = len(pts)
        uvs = [uv] * count if isinstance(uv, tuple) else list(uv)
        tones = [tone] * count if isinstance(tone, (int, float, tuple)) else list(tone)
        if len(uvs) != count or len(tones) != count:
            raise ValueError(f"{self.name}: {count} corners, {len(uvs)} uvs, {len(tones)} tones")
        normal = polygon_normal(pts)
        if dot(normal, normal) < 1e-12:
            return
        if dot(normal, out) < 0.0:
            pts.reverse()
            uvs.reverse()
            tones.reverse()
            normal = mul(normal, -1.0)
        verts, indices = self.parts.setdefault(material, [[], []])
        base = len(verts)
        tan = compute_tangent(pts, uvs, normal)
        for p, u, t in zip(pts, uvs, tones):
            rgb = had(self.tint, t) if isinstance(t, tuple) else mul(self.tint, float(t))
            verts.append((p, normal, u, rgb, tan))
        for tri in triangulate(pts, normal):
            a, b, c = pts[tri[0]], pts[tri[1]], pts[tri[2]]
            if dot(cross(sub(b, a), sub(c, a)), normal) < 0.0:
                indices += [base + tri[0], base + tri[2], base + tri[1]]
            else:
                indices += [base + tri[0], base + tri[1], base + tri[2]]

    def quad(self, p0, p1, p2, p3, material, uv, tone=1.0, out=UP):
        self.face([p0, p1, p2, p3], material, uv, tone, out=out)


# ---------------------------------------------------------------- primitives

def beam(node, a, b, thin, half_thin, half_wide, material, rect, under, caps, cap_tone,
         tone=1.0, tiles=None):
    """A box from a to b along its grain; `thin` fixes the thin axis, tiles gives one plank per face."""
    d = unit(sub(b, a))
    e_thin = unit(sub(thin, mul(d, dot(thin, d))))
    e_wide = cross(d, e_thin)
    low = [add(a, add(mul(e_thin, s * half_thin), mul(e_wide, w * half_wide)))
           for s, w in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    high = [add(p, sub(b, a)) for p in low]
    faces = (([low[1], high[1], high[2], low[2]], e_thin, e_wide),
             ([low[3], high[3], high[0], low[0]], mul(e_thin, -1.0), e_wide),
             ([low[2], high[2], high[3], low[3]], e_wide, e_thin),
             ([low[0], high[0], high[1], low[1]], mul(e_wide, -1.0), e_thin))
    for corners, out, across in faces:
        tile = rect if not tiles else tiles[node.rng.randrange(len(tiles))]
        node.face(corners, material, uv_fit(corners, tile, across, d),
                  tone * under_factor(out, under), out=out)
    if caps:
        for corners, out in ((high, d), (low, mul(d, -1.0))):
            node.face(corners, material, uv_fit(corners, rect, e_thin, e_wide), tone * cap_tone, out=out)


def prism(node, start, direction, radius, sides, material, rect, under, tone=1.0, tone_end=None,
          radius_end=None, caps=(), cap_style="flat", tiles=None, log_end=None):
    """A faceted prism from the ring at `start` along `direction`.

    tone..tone_end runs along the axis, `under` darkens downward faces, caps
    names the capped ends ("start", "end") as a log end or a flat cap.
    """
    axis = unit(direction)
    e1, e2 = basis(axis)
    radius_end = radius if radius_end is None else radius_end
    phase = math.pi / sides

    def ring(r):
        return [
            add(add(start, mul(e1, r * math.cos(math.tau * k / sides + phase))),
                mul(e2, r * math.sin(math.tau * k / sides + phase)))
            for k in range(sides)
        ]

    ring_a = ring(radius)
    ring_far = add(start, direction)
    ring_b = [add(p, direction) for p in ring(radius_end)]
    center = add(start, mul(direction, 0.5))
    tone_end = tone if tone_end is None else tone_end
    for k in range(sides):
        a, b = ring_a[k], ring_a[(k + 1) % sides]
        corners = [a, b, ring_b[(k + 1) % sides], ring_b[k]]
        lift = under_factor(polygon_normal(corners), under)
        tile = rect if not tiles else tiles[node.rng.randrange(len(tiles))]
        node.face(corners, material, uv_fit(corners, tile, unit(sub(b, a)), axis),
                  [tone * lift, tone * lift, tone_end * lift, tone_end * lift],
                  out=sub(add(a, b), add(center, center)))
    for end in caps:
        at_end = end == "end"
        cap_ring, origin, cap_r = (ring_b, ring_far, radius_end) if at_end else (ring_a, start, radius)
        local = [(dot(sub(p, origin), e1), dot(sub(p, origin), e2)) for p in cap_ring]
        if cap_style == "log":
            cu, cv, cr = log_end
            uv = [(cu + p[0] * cr / cap_r, cv + p[1] * cr / cap_r) for p in local]
        else:
            uv = [(rect[0] + (0.5 + p[0] / (2 * cap_r)) * (rect[2] - rect[0]),
                   rect[1] + (0.5 + p[1] / (2 * cap_r)) * (rect[3] - rect[1])) for p in local]
        node.face(cap_ring, material, uv, tone_end if at_end else tone,
                  out=mul(axis, 1.0 if at_end else -1.0))


def box(node, center, half, material, uv, tone=1.0, bevel=0.0):
    """An axis-aligned box; uv is a texel or uv_of(corners, normal)."""
    cx, cy, cz = center
    hx, hy, hz = half

    def face(corners, out):
        node.face(corners, material, uv if isinstance(uv, tuple) else uv(corners, polygon_normal(corners)),
                  tone, out=out)

    if not bevel:
        for axis in range(3):
            a, b = [k for k in range(3) if k != axis]
            for sign in (-1.0, 1.0):
                quad = []
                for sa, sb in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                    origin = (cx, cy, cz)
                    p = [origin[k] for k in range(3)]
                    p[axis], p[a], p[b] = (origin[axis] + sign * half[axis], origin[a] + sa * half[a],
                                            origin[b] + sb * half[b])
                    quad.append(tuple(p))
                out = [0.0, 0.0, 0.0]
                out[axis] = sign
                face(quad, tuple(out))
        return

    ix, iy, iz = hx - bevel, hy - bevel, hz - bevel
    if min(ix, iy, iz) <= 0.0:
        raise ValueError(f"{node.name}: bevel {bevel} too wide for {half}")

    def corner(sx, sy, sz):
        return ((cx + sx * hx, cy + sy * iy, cz + sz * iz),
                (cx + sx * ix, cy + sy * hy, cz + sz * iz),
                (cx + sx * ix, cy + sy * iy, cz + sz * hz))

    for axis, (a, b) in enumerate(((1, 2), (0, 2), (0, 1))):
        for sign in (-1.0, 1.0):
            quad = []
            for sa, sb in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                s = [0, 0, 0]
                s[axis], s[a], s[b] = sign, sa, sb
                quad.append(corner(*s)[axis])
            out = [0.0, 0.0, 0.0]
            out[axis] = sign
            face(quad, tuple(out))
    for edge_axis, (a, b) in enumerate(((1, 2), (0, 2), (0, 1))):
        for sa in (-1.0, 1.0):
            for sb in (-1.0, 1.0):
                quad = []
                for s in (-1.0, 1.0):
                    p = corner(*[s if k == edge_axis else sa if k == a else sb for k in range(3)])
                    quad += [p[a], p[b]]
                face([quad[0], quad[2], quad[3], quad[1]], tuple(sa if k == a else sb for k in range(3)))
    for sx in (-1.0, 1.0):
        for sy in (-1.0, 1.0):
            for sz in (-1.0, 1.0):
                face(list(corner(sx, sy, sz)), (sx, sy, sz))


# ---------------------------------------------------------------- serialization

def prop(dim, values):
    return {"type": 4, "dim": dim, "data": values}


def rounded(values, digits=5):
    return [round(v, digits) for v in values]


def serialize(nodes, name, root_shift=(0.0, 0.0, 0.0), tints=None):
    """The zlib'd timbermesh of `nodes`; the root's vertices move by root_shift,
    and tints maps a material to an rgb multiplied into its vertex colors."""
    encoded_nodes = []
    for idx, node in enumerate(nodes):
        out = tm.empty_node(node.name, node.parent)
        out["pos"], out["rot"], out["scl"] = node.position, node.rotation, node.scale
        shift = root_shift if idx == 0 else (0.0, 0.0, 0.0)
        position, normal, tan, color, uv = [], [], [], [], []
        for material, (verts, indices) in node.parts.items():
            base = len(position) // 3
            tint = (tints or {}).get(material, (1.0, 1.0, 1.0))
            for p, n, u, rgb, (tg, w) in verts:
                position += rounded(add(p, shift))
                normal += rounded(n)
                tan += rounded(tg) + [w]
                color += rounded([max(0.0, min(2.0, c * v)) for c, v in zip(tint, rgb)], 4) + [1.0]
                uv += rounded(u)
            out["meshes"].append({"material": material, "indices": [base + i for i in indices]})
        out["vc"] = len(position) // 3
        if position:
            out["props"] = {
                "position": prop(3, position),
                "normal": prop(3, normal),
                "tangent": prop(4, tan),
                "color": prop(4, color),
                "uv0": prop(2, uv),
            }
        else:
            out["props"] = {"position": prop(3, []), "normal": prop(3, []), "tangent": prop(4, [])}
        out["anims"] = node.animation or []
        encoded_nodes.append(out)
    model = {"version": 1, "name": name, "nodes": encoded_nodes}
    return zlib.compress(tm.encode_model(model), 6)


def material_whitelist(faction, game_data=None):
    """The names the game's MaterialRepository holds for this faction, or None without the game."""
    path = (game_data or GAME_DATA) / "StreamingAssets" / "Modding" / "Blueprints.zip"
    if not path.exists():
        return None
    names = set()
    with zipfile.ZipFile(path) as archive:
        for collection in ("Common", faction):
            entry = f"MaterialCollections/MaterialCollection.{collection}.blueprint.json"
            spec = json.loads(archive.read(entry))["MaterialCollectionSpec"]
            names |= {m.rsplit("/", 1)[-1] for m in spec["Materials"]}
    return names
