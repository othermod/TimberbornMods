#!/usr/bin/env python3
"""Generates the TeleporterStation Stargate and Ring Platform .timbermesh models.

Run from the mod root:

    python3 tools/make_teleporter.py

Plain Python, no Blender: every face is authored in centered local coordinates
(x right, y up, z back, front entrance at -z), shifted to game tile coordinates
(0..1) on serialization, and encoded through the shared ../tools/timbermesh.py
codec with position, normal, tangent, vertex color, and uv0 properties.

A deterministic seeded RNG drives per-stone and per-panel tone mottling, and
main() verifies byte-identical determinism plus material whitelists against the
installed game's Blueprints.zip (when present).
"""

import hashlib
import json
import math
import os
import random
import sys
import zipfile
import zlib
from pathlib import Path

MOD_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import timbermesh as tm  # noqa: E402

GAME_DATA = Path(os.environ.get(
    "GAME_DATA",
    Path.home() / ".local/share/Steam/steamapps/common/Timberborn/Timberborn_Data"))
SEED = 20261202
OFFSET = (0.5, 0.0, 0.5)

# ---------------------------------------------------------------- dimensions
# 1x1x1 tile centered at (0, y, 0); shifted by OFFSET=(0.5, 0, 0.5) at export.
# Front entrance is -z; crown stays under Y=0.99 so stacked platforms never clip.
HALF = 0.495
PLINTH_TOP = 0.040
PLINTH_BED = 0.030
PLINTH_SINK = -0.015
PLINTH_BEVEL = 0.010

# Stargate ring (X-Y plane at z=0, walked through along Z)
GATE_CY = 0.500
GATE_R_OUT = 0.452
GATE_R_CHEV_OUT = 0.476
GATE_R_TOP_CHEV_OUT = 0.484
GATE_R_TRACK_OUT = 0.386
GATE_R_TRACK_IN = 0.376
GATE_R_IN = 0.312
GATE_HALF_Z = 0.056
GATE_CHAMFER_R = 0.013
GATE_CHAMFER_Z = 0.014
GATE_GLYPH_Z = 0.041
GATE_GROOVE_Z = 0.034
GATE_SEG = 36
CHEVRON_COUNT = 9
# Bottom 2 chevrons (k=4, 5 at 250 deg and 290 deg) are buried inside the pedestal
# cradle just like the SG-1 Stargate, leaving the 7 iconic upper chevrons proud.
VISIBLE_CHEVRONS = (0, 1, 2, 3, 6, 7, 8)

# Pedestal cradle and walk-in approach ramp
RAMP_TOP_Y = 0.172
RAMP_W_HALF = 0.228
CRADLE_Z = 0.128
CRADLE_TOP_Y = 0.228

# Event horizon and calm 4-second counter-drifting liquid shimmer loop (48 frames @ 12 fps)
HORIZON_R = GATE_R_IN + 0.005
HORIZON_SEG = 28
SPIN_FRAMES, SPIN_FRAMERATE = 48, 12
SWAY_DEG, PULSE = 8.0, 0.055

# Ring Platform (flush ceremonial dais clearing the 0.04-high DirtPath tile)
PLATFORM_R_OUT = 0.476
PLATFORM_R_TRENCH_OUT = 0.412
PLATFORM_R_TRENCH_IN = 0.334
PLATFORM_R_DECK = 0.336
PLATFORM_H_RIM = 0.064
PLATFORM_H_DECK = 0.058
PLATFORM_H_TRENCH = 0.045
PLATFORM_SINK = -0.020
PLATFORM_SEG = 32
ROUTE_RING_Y = PLATFORM_H_DECK
ROUTE_RING_RISE = 0.005

# Five sculpted Stargate transport rings (Ring0..Ring4 under TransportRings)
TR_COUNT = 5
TR_BASE_Y = 0.020
TR_PITCH = 0.140
TR_R_OUT = 0.408
TR_R_IN = 0.352
TR_H = 0.080
TR_BEVEL = 0.014
TR_SEG = 24
TR_RIBS = 8

# ---------------------------------------------------------------- atlas regions
# Measured on extracted game atlases (Plaster_D_White, BaseMetal_D1/D2, BaseWood_1K_D_*).
TEXEL = 0.5
PLASTER_UV = (0.4141, 0.3516)  # exact match for TeleporterNode.HorizonTexel
STONE_TEXEL = (0.50, 0.50)
STONE_ZONES = (
    (0.505, 0.745, 0.900, 0.985),
    (0.025, 0.745, 0.300, 0.872),
    (0.505, 0.625, 0.975, 0.720),
    (0.750, 0.195, 0.975, 0.305),
    (0.440, 0.195, 0.550, 0.305),
    (0.130, 0.315, 0.250, 0.430),
    (0.320, 0.315, 0.420, 0.430),
)
STONE_ALL = (0.02, 0.02, 0.98, 0.98)

METAL_SHEET = (0.025, 0.525, 0.475, 0.975)
METAL_PLAIN = (0.508, 0.258, 0.742, 0.492)
METAL_SLATS = (
    (0.508, 0.508, 0.556, 0.618),
    (0.568, 0.508, 0.618, 0.618),
    (0.628, 0.508, 0.678, 0.618),
    (0.688, 0.508, 0.742, 0.618),
)
METAL_RING_DISC = (0.758, 0.510, 0.994, 0.742)
METAL_TILE_ONE = (0.762, 0.132, 0.870, 0.240)  # single clean square bolted metal plate

WOOD_GRAIN = (
    (0.030, 0.075), (0.120, 0.168), (0.195, 0.240),
    (0.262, 0.300), (0.330, 0.372), (0.398, 0.440),
)
WOOD_GRAIN_TILES = [(a, 0.560, b, 0.940) for a, b in WOOD_GRAIN]
WOOD_LOG_END = (0.643, 0.175, 0.044)

# ---------------------------------------------------------------- factions
FACTIONS = {
    "Folktails": {
        "stone": "Plaster_White.Folktails",
        "metal": "BaseMetal.Folktails",
        "wood": "BaseWood_Brown.Folktails",
        "tread_wood": "BaseWood_LightBrown.Folktails",
        "accent": "BaseWood_LightBrown.Folktails",
        "horizon": "Plaster_White.Folktails",
        "plinth_tint": (0.76, 0.73, 0.67),
        "cradle_tint": (0.83, 0.79, 0.73),
        "gate_tint": (0.84, 0.83, 0.82),
        "glyph_tint": (1.08, 1.04, 0.98),
        "chevron_tint": (0.64, 0.60, 0.56),
        "chevron_glow": (1.08, 0.58, 0.15),
        "medallion_tint": (0.96, 0.92, 0.86),
        "stowed_tint": (0.88, 0.84, 0.78),
        "lug_tint": (0.72, 0.68, 0.62),
        "route_tint": (0.98, 0.96, 0.86),
        "round_posts": True,
        "moss": True,
    },
    "IronTeeth": {
        "stone": "Plaster_White.IronTeeth",
        "metal": "BaseMetal.IronTeeth",
        "wood": "BaseWood_DarkBrown.IronTeeth",
        "tread_wood": "BaseWood_Grey.IronTeeth",
        "accent": "BaseWood_Indigo.IronTeeth",
        "horizon": "Plaster_White.IronTeeth",
        "plinth_tint": (0.62, 0.67, 0.75),
        "cradle_tint": (0.69, 0.74, 0.82),
        "gate_tint": (0.76, 0.81, 0.89),
        "glyph_tint": (1.06, 1.10, 1.16),
        "chevron_tint": (0.55, 0.60, 0.68),
        "chevron_glow": (1.14, 0.45, 0.12),
        "medallion_tint": (0.88, 0.92, 0.98),
        "stowed_tint": (0.80, 0.85, 0.92),
        "lug_tint": (0.60, 0.66, 0.74),
        "route_tint": (0.88, 0.95, 1.04),
        "round_posts": False,
        "moss": False,
    },
}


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


UP, DOWN = (0.0, 1.0, 0.0), (0.0, -1.0, 0.0)
X, Y, Z = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)


def polar_xz(r, a, y=0.0):
    return (r * math.cos(a), y, r * math.sin(a))


def polar_xy(r, a, z=0.0, cy=GATE_CY):
    return (r * math.cos(a), cy + r * math.sin(a), z)


def basis(d):
    seed = Y if abs(d[1]) < 0.9 else X
    e1 = unit(cross(seed, d))
    return e1, unit(cross(d, e1))


def under_factor(normal, under):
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


def stone_window(node, corners, axes=(X, Y), scale=TEXEL, zones=STONE_ZONES):
    low = [min(dot(c, a) for c in corners) for a in axes]
    spans = [max(dot(c, a) for c in corners) - l for a, l in zip(axes, low)]
    s = min(scale, 0.96 / max(max(spans), 1e-6))
    rooms = [z for z in zones if spans[0] * s <= z[2] - z[0] and spans[1] * s <= z[3] - z[1]]
    zone = rooms[node.rng.randrange(len(rooms))] if rooms else STONE_ALL
    origin = [node.rng.uniform(zone[k], zone[k + 2] - span * s) for k, span in enumerate(spans)]
    return lambda cs: [
        (origin[0] + (dot(c, axes[0]) - low[0]) * s,
         origin[1] + (dot(c, axes[1]) - low[1]) * s)
        for c in cs
    ]


def metal_window(node, corners, axes=(X, Y), scale=0.45, rect=METAL_SHEET):
    low = [min(dot(c, a) for c in corners) for a in axes]
    spans = [max(dot(c, a) for c in corners) - l for a, l in zip(axes, low)]
    rw, rh = rect[2] - rect[0], rect[3] - rect[1]
    s = min(scale, rw * 0.92 / max(spans[0], 1e-6), rh * 0.92 / max(spans[1], 1e-6))
    ou = node.rng.uniform(rect[0], rect[2] - spans[0] * s)
    ov = node.rng.uniform(rect[1], rect[3] - spans[1] * s)
    return lambda cs: [
        (ou + (dot(c, axes[0]) - low[0]) * s,
         ov + (dot(c, axes[1]) - low[1]) * s)
        for c in cs
    ]


# ---------------------------------------------------------------- mesh node

class Node:
    """Flat-shaded mesh node carrying per-vertex color, tangent, normal, and uv0."""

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
            if isinstance(t, tuple):
                rgb = had(self.tint, t)
            else:
                rgb = mul(self.tint, float(t))
            verts.append((p, normal, u, rgb, tan))
        for tri in triangulate(pts, normal):
            a, b, c = pts[tri[0]], pts[tri[1]], pts[tri[2]]
            if a == b or b == c or a == c:
                continue
            indices.extend(base + i for i in tri)

    def quad(self, p0, p1, p2, p3, material, uv, tone=1.0, out=UP):
        self.face([p0, p1, p2, p3], material, uv, tone, out=out)


# ---------------------------------------------------------------- primitives

def beveled_box(node, xa, xb, ya, yb, za, zb, bevel, material, uv_fn, tone,
                top_bevel=True, bottom_face=False):
    """Axis-aligned box with chamfered top perimeter (DeepWell flagstone/block recipe)."""
    b = max(0.0, min(bevel, (xb - xa) * 0.4, (zb - za) * 0.4, (yb - ya) * 0.45))
    mid = ((xa + xb) / 2, (ya + yb) / 2, (za + zb) / 2)
    y_sh = yb - b if top_bevel and b > 1e-5 else yb
    low = [(xa, ya, za), (xb, ya, za), (xb, ya, zb), (xa, ya, zb)]
    sh = [(xa, y_sh, za), (xb, y_sh, za), (xb, y_sh, zb), (xa, y_sh, zb)]
    top = [(xa + b, yb, za + b), (xb - b, yb, za + b),
           (xb - b, yb, zb - b), (xa + b, yb, zb - b)] if top_bevel and b > 1e-5 else sh

    t_rgb = tone if isinstance(tone, tuple) else (tone, tone, tone)
    node.face(top, material, uv_fn(top, (X, Z)), t_rgb, out=UP)
    if top_bevel and b > 1e-5:
        for k in range(4):
            n = (k + 1) % 4
            cham = [sh[k], top[k], top[n], sh[n]]
            out = sub(mul(add(add(sh[k], sh[n]), add(top[k], top[n])), 0.25), mid)
            node.face(cham, material, uv_fn(cham, (X, Z)), mul(t_rgb, 0.96), out=out)
    side_axes = ((X, Y), (Z, Y), (X, Y), (Z, Y))
    side_outs = ((0.0, 0.0, -1.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (-1.0, 0.0, 0.0))
    side_shades = (0.88, 0.84, 0.80, 0.84)
    for k in range(4):
        n = (k + 1) % 4
        if y_sh > ya + 1e-5:
            wall = [low[k], sh[k], sh[n], low[n]]
            node.face(wall, material, uv_fn(wall, side_axes[k]),
                      [mul(t_rgb, side_shades[k] * 0.88), mul(t_rgb, side_shades[k]),
                       mul(t_rgb, side_shades[k]), mul(t_rgb, side_shades[k] * 0.88)],
                      out=side_outs[k])
    if bottom_face:
        node.face(low, material, uv_fn(low, (X, Z)), mul(t_rgb, 0.45), out=DOWN)


def beam(node, a, b, thin, half_thin, half_wide, material, rect, tone=1.0,
         under=0.6, caps=True, tiles=None):
    d = unit(sub(b, a))
    e_thin = unit(sub(thin, mul(d, dot(thin, d))))
    e_wide = cross(d, e_thin)
    low = [add(a, add(mul(e_thin, s * half_thin), mul(e_wide, w * half_wide)))
           for s, w in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    high = [add(p, sub(b, a)) for p in low]
    faces = (
        ([low[1], high[1], high[2], low[2]], e_thin, e_wide),
        ([low[3], high[3], high[0], low[0]], mul(e_thin, -1.0), e_wide),
        ([low[2], high[2], high[3], low[3]], e_wide, e_thin),
        ([low[0], high[0], high[1], low[1]], mul(e_wide, -1.0), e_thin),
    )
    for corners, out, across in faces:
        tile = rect if not tiles else tiles[node.rng.randrange(len(tiles))]
        node.face(corners, material, uv_fit(corners, tile, across, d),
                  tone * under_factor(out, under), out=out)
    if caps:
        for corners, out in ((high, d), (low, mul(d, -1.0))):
            node.face(corners, material, uv_fit(corners, rect, e_thin, e_wide),
                      tone * 0.88, out=out)


def prism(node, start, direction, radius, sides, material, rect, tone=1.0,
          tone_end=None, radius_end=None, caps=(), cap_style="flat", tiles=None,
          under=0.6):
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
            cu, cv, cr = WOOD_LOG_END
            uv = [(cu + p[0] * cr / cap_r, cv + p[1] * cr / cap_r) for p in local]
        else:
            uv = [(rect[0] + (0.5 + p[0] / (2 * cap_r)) * (rect[2] - rect[0]),
                   rect[1] + (0.5 + p[1] / (2 * cap_r)) * (rect[3] - rect[1])) for p in local]
        node.face(cap_ring, material, uv, tone_end if at_end else tone,
                  out=mul(axis, 1.0 if at_end else -1.0))


def stone_tone(rng, lo=0.78, hi=1.02, swing=0.05):
    t = rng.uniform(lo, hi)
    h = rng.uniform(-swing, swing)
    return (t * (1.0 + h), t, t * (1.0 - h))


def stone_uv_factory(node, scale=0.55):
    def make(corners, axes):
        return stone_window(node, corners, axes, scale)(corners)
    return make


def metal_uv_factory(node, scale=0.45, rect=METAL_SHEET):
    def make(corners, axes):
        return metal_window(node, corners, axes, scale, rect)(corners)
    return make


def apply_stone_moss(node, stone_mat, start_idx, end_idx, anchors):
    """DeepWell-style vertex-color moss blending along the lower masonry corners."""
    verts = node.parts[stone_mat][0]
    moss_rgb = (0.34, 0.48, 0.24)
    for i in range(start_idx, end_idx):
        p, n, u, rgb, tw = verts[i]
        if p[1] > 0.14 or p[1] < 0.025:
            continue
        best = 0.0
        for ax, az, rad in anchors:
            d = math.hypot(p[0] - ax, p[2] - az)
            if d < rad:
                h_fac = max(0.0, 1.0 - (p[1] - PLINTH_TOP) / 0.10)
                k = ((1.0 - d / rad) ** 1.6) * h_fac * 0.72
                if k > best:
                    best = k
        if best > 0.03:
            verts[i] = (p, n, u, lerp3(rgb, moss_rgb, best), tw)


# ---------------------------------------------------------------- Stargate (Wormhole)

def build_gate_plinth(node, f):
    """Beveled cut-flagstone foundation dais + stepped side cradle piers + approach ramp."""
    stone, metal, wood, tread_wood, accent = (
        f["stone"], f["metal"], f["wood"], f["tread_wood"], f["accent"]
    )
    rng = node.rng
    su = stone_uv_factory(node, 0.58)
    mu = metal_uv_factory(node, 0.55, METAL_PLAIN)

    # Dark mortar bed and sunken perimeter skirt (no coplanar ground face)
    node.tint = f["plinth_tint"]
    node.quad((-HALF, PLINTH_BED, -HALF), (HALF, PLINTH_BED, -HALF),
              (HALF, PLINTH_BED, HALF), (-HALF, PLINTH_BED, HALF),
              stone, STONE_TEXEL, 0.36, out=UP)
    skirt_y = PLINTH_TOP - PLINTH_BEVEL
    for corners, out, axes, shade in (
            ([(-HALF, PLINTH_SINK, -HALF), (HALF, PLINTH_SINK, -HALF),
              (HALF, skirt_y, -HALF), (-HALF, skirt_y, -HALF)], (0, 0, -1), (X, Y), 0.72),
            ([(-HALF, PLINTH_SINK, HALF), (HALF, PLINTH_SINK, HALF),
              (HALF, skirt_y, HALF), (-HALF, skirt_y, HALF)], (0, 0, 1), (X, Y), 0.62),
            ([(-HALF, PLINTH_SINK, -HALF), (-HALF, PLINTH_SINK, HALF),
              (-HALF, skirt_y, HALF), (-HALF, skirt_y, -HALF)], (-1, 0, 0), (Z, Y), 0.68),
            ([(HALF, PLINTH_SINK, -HALF), (HALF, PLINTH_SINK, HALF),
              (HALF, skirt_y, HALF), (HALF, skirt_y, -HALF)], (1, 0, 0), (Z, Y), 0.68)):
        node.face(corners, stone, stone_window(node, corners, axes)(corners), shade, out=out)

    moss_start = len(node.parts[stone][0])

    # Cut flagstone border courses on left, right, front corners, back corners
    joint = 0.008
    z_marks = (-HALF, -0.24, 0.0, 0.24, HALF)
    for sx in (-1.0, 1.0):
        xa = (0.245 + joint) if sx > 0 else (-HALF + joint)
        xb = (HALF - joint) if sx > 0 else (-0.245 - joint)
        for k in range(len(z_marks) - 1):
            za, zb = z_marks[k] + joint, z_marks[k + 1] - joint
            beveled_box(node, xa, xb, PLINTH_BED - 0.004, PLINTH_TOP, za, zb,
                        PLINTH_BEVEL, stone, su, stone_tone(rng, 0.76, 1.00, 0.05))

    # Front & back threshold stones under the ramp ends
    for za, zb in ((-HALF + joint, -0.35), (0.35, HALF - joint)):
        beveled_box(node, -0.24 + joint, 0.24 - joint, PLINTH_BED - 0.004, PLINTH_TOP,
                    za, zb, PLINTH_BEVEL * 0.8, stone, su, stone_tone(rng, 0.82, 0.96, 0.03))

    # Heavy stepped stone cradle piers hugging the lower left & right flanks of the Stargate
    node.tint = f["cradle_tint"]
    for sx in (-1.0, 1.0):
        x0, x1 = (0.225, 0.455) if sx > 0 else (-0.455, -0.225)
        beveled_box(node, x0, x1, PLINTH_TOP - 0.006, 0.142, -0.172, 0.172,
                    0.015, stone, su, stone_tone(rng, 0.84, 0.96, 0.03))
        ux0, ux1 = (0.245, 0.425) if sx > 0 else (-0.425, -0.245)
        beveled_box(node, ux0, ux1, 0.132, CRADLE_TOP_Y, -CRADLE_Z, CRADLE_Z,
                    0.017, stone, su, stone_tone(rng, 0.88, 1.00, 0.03))
        # Forged metal locking collar plate crowning each cradle pier
        node.tint = f["lug_tint"]
        cx0, cx1 = (0.255, 0.405) if sx > 0 else (-0.405, -0.255)
        beveled_box(node, cx0, cx1, CRADLE_TOP_Y - 0.008, CRADLE_TOP_Y + 0.020,
                    -0.098, 0.098, 0.008, metal, mu, 0.95)
        # Side buttress cheek walls flanking front approach and rear exit
        node.tint = f["cradle_tint"]
        wx0, wx1 = (RAMP_W_HALF - 0.01, RAMP_W_HALF + 0.070) if sx > 0 else (-RAMP_W_HALF - 0.070, -RAMP_W_HALF + 0.01)
        beveled_box(node, wx0, wx1, PLINTH_TOP - 0.006, 0.118, -0.455, -0.162,
                    0.012, stone, su, stone_tone(rng, 0.82, 0.94, 0.03))
        beveled_box(node, wx0, wx1, PLINTH_TOP - 0.006, 0.102, 0.162, 0.440,
                    0.012, stone, su, stone_tone(rng, 0.78, 0.90, 0.03))

    # Central stone threshold saddle directly beneath the event horizon bore
    node.tint = f["cradle_tint"]
    beveled_box(node, -RAMP_W_HALF, RAMP_W_HALF, PLINTH_TOP - 0.006, RAMP_TOP_Y,
                -0.140, 0.140, 0.010, stone, su, stone_tone(rng, 0.86, 0.94, 0.02))

    moss_end = len(node.parts[stone][0])
    if f["moss"]:
        apply_stone_moss(node, stone, moss_start, moss_end, (
            (-0.42, -0.22, 0.22), (0.43, -0.19, 0.20),
            (-0.41, 0.23, 0.21), (0.40, 0.24, 0.19),
        ))

    # Stepped front walk-in ramp (-z) and rear exit steps (+z)
    steps_front = (
        (-0.465, -0.355, 0.074),
        (-0.355, -0.245, 0.114),
        (-0.245, -0.135, 0.152),
    )
    steps_back = (
        (0.135, 0.255, 0.142),
        (0.255, 0.370, 0.096),
        (0.370, 0.465, 0.058),
    )
    if f["round_posts"]:
        # Folktails: warm light-brown plank treads over darker brown risers for crisp step readability
        node.tint = (1.0, 1.0, 1.0)
        for za, zb, yt in steps_front + steps_back:
            # Dark timber riser box
            beveled_box(node, -RAMP_W_HALF + 0.010, RAMP_W_HALF - 0.010,
                        PLINTH_TOP - 0.005, yt - 0.014, za + 0.004, zb - 0.002, 0.003, wood,
                        lambda cs, axes: uv_fit(cs, WOOD_GRAIN_TILES[0], axes[0], axes[1]), 0.85)
            # Lighter warm tread plank overhanging slightly
            beveled_box(node, -RAMP_W_HALF + 0.005, RAMP_W_HALF - 0.005,
                        yt - 0.018, yt, za, zb, 0.005, tread_wood,
                        lambda cs, axes: uv_fit(cs, WOOD_GRAIN_TILES[rng.randrange(len(WOOD_GRAIN_TILES))], axes[0], axes[1]),
                        rng.uniform(0.92, 1.02))
        # Center threshold plank deck strip
        beveled_box(node, -RAMP_W_HALF + 0.012, RAMP_W_HALF - 0.012,
                    RAMP_TOP_Y - 0.010, RAMP_TOP_Y + 0.010, -0.120, 0.120, 0.005, tread_wood,
                    lambda cs, axes: uv_fit(cs, WOOD_GRAIN_TILES[2], axes[0], axes[1]), 0.98)
    else:
        # IronTeeth: symmetrically plated forged steel steps + indigo cradle accents
        node.tint = f["medallion_tint"]
        for za, zb, yt in steps_front + steps_back:
            beveled_box(node, -RAMP_W_HALF + 0.006, RAMP_W_HALF - 0.006,
                        PLINTH_TOP - 0.005, yt, za, zb, 0.007, metal,
                        lambda cs, axes: uv_fit(cs, METAL_TILE_ONE, axes[0], axes[1]),
                        rng.uniform(0.88, 0.98))
        # Center steel grating threshold plate
        beveled_box(node, -RAMP_W_HALF + 0.012, RAMP_W_HALF - 0.012,
                    RAMP_TOP_Y - 0.010, RAMP_TOP_Y + 0.010, -0.120, 0.120, 0.005, metal,
                    lambda cs, axes: uv_fit(cs, METAL_TILE_ONE, axes[0], axes[1]), 0.94)
        # Indigo accent fascia strips along the cradle flanks
        node.tint = (1.0, 1.0, 1.0)
        for sx in (-1.0, 1.0):
            ax0, ax1 = (0.422, 0.450) if sx > 0 else (-0.450, -0.422)
            beveled_box(node, ax0, ax1, 0.136, 0.205, -0.110, 0.110, 0.005, accent,
                        lambda cs, axes: uv_fit(cs, WOOD_GRAIN_TILES[1], axes[0], axes[1]), 0.98)

    # Sturdy low entrance bollards and handrails flanking the front approach only (-z)
    node.tint = (1.0, 1.0, 1.0)
    post_x = RAMP_W_HALF + 0.036
    z_lo, z_hi = -0.425, -0.185
    y_lo_base, y_lo_top = 0.105, 0.285
    y_hi_base, y_hi_top = 0.110, 0.355
    for sx in (-1.0, 1.0):
        px = sx * post_x
        if f["round_posts"]:
            prism(node, (px, y_lo_base, z_lo), (0.0, y_lo_top - y_lo_base, 0.0),
                  0.024, 6, wood, WOOD_GRAIN_TILES[0], tone=0.94, tone_end=1.02,
                  caps=("end",), cap_style="log", tiles=WOOD_GRAIN_TILES)
            prism(node, (px, y_hi_base, z_hi), (0.0, y_hi_top - y_hi_base, 0.0),
                  0.025, 6, wood, WOOD_GRAIN_TILES[0], tone=0.94, tone_end=1.02,
                  caps=("end",), cap_style="log", tiles=WOOD_GRAIN_TILES)
            beam(node, (px, y_lo_top - 0.026, z_lo), (px, y_hi_top - 0.026, z_hi),
                 X, 0.015, 0.019, wood, WOOD_GRAIN_TILES[2], tone=0.98, tiles=WOOD_GRAIN_TILES)
            beam(node, (px, y_hi_top - 0.026, z_hi), (px, y_hi_top - 0.026, -0.068),
                 X, 0.015, 0.019, wood, WOOD_GRAIN_TILES[3], tone=0.98, tiles=WOOD_GRAIN_TILES)
            node.tint = f["lug_tint"]
            prism(node, (px, y_lo_top - 0.052, z_lo), (0.0, 0.020, 0.0),
                  0.027, 6, metal, METAL_PLAIN, tone=0.95)
            node.tint = (1.0, 1.0, 1.0)
        else:
            node.tint = f["lug_tint"]
            beam(node, (px, y_lo_base, z_lo), (px, y_lo_top, z_lo),
                 X, 0.021, 0.021, metal, METAL_PLAIN, tone=0.92)
            beam(node, (px, y_hi_base, z_hi), (px, y_hi_top, z_hi),
                 X, 0.022, 0.022, metal, METAL_PLAIN, tone=0.92)
            node.tint = (1.0, 1.0, 1.0)
            beam(node, (px, y_lo_top - 0.022, z_lo), (px, y_hi_top - 0.022, z_hi),
                 X, 0.014, 0.019, accent, WOOD_GRAIN_TILES[0], tone=1.0, tiles=WOOD_GRAIN_TILES)
            beam(node, (px, y_hi_top - 0.022, z_hi), (px, y_hi_top - 0.022, -0.068),
                 X, 0.014, 0.019, accent, WOOD_GRAIN_TILES[1], tone=1.0, tiles=WOOD_GRAIN_TILES)
    node.tint = (1.0, 1.0, 1.0)


def build_stargate_ring(node, f):
    """Layered beveled Stargate ring: outer naquadah chassis, dark groove, 36-block glyph track."""
    metal = f["metal"]
    rng = node.rng

    ro = GATE_R_OUT
    roc = ro - GATE_CHAMFER_R
    rt_o = GATE_R_TRACK_OUT
    rt_i = GATE_R_TRACK_IN
    ri = GATE_R_IN
    ric = ri + 0.009

    zo = GATE_HALF_Z
    zoc = zo - GATE_CHAMFER_Z
    zg = GATE_GROOVE_Z
    zy = GATE_GLYPH_Z
    zic = zy - 0.009

    # 12-vertex cross-section profile (r, z, zone_tag) in CCW order
    profile = [
        (ro, -zoc, "outer"),
        (ro, zoc, "outer"),
        (roc, zo, "outer"),
        (rt_o, zo, "outer"),
        (rt_o, zg, "groove"),
        (rt_i, zy, "glyph"),
        (ric, zy, "glyph"),
        (ri, zic, "bore"),
        (ri, -zic, "bore"),
        (ric, -zy, "glyph"),
        (rt_i, -zy, "glyph"),
        (rt_o, -zg, "groove"),
        (rt_o, -zo, "outer"),
        (roc, -zo, "outer"),
    ]
    n_prof = len(profile)

    for s in range(GATE_SEG):
        a0 = math.tau * s / GATE_SEG
        a1 = math.tau * (s + 1) / GATE_SEG
        am = 0.5 * (a0 + a1)
        ca, sa = math.cos(am), math.sin(am)
        radial = (ca, sa, 0.0)
        tang = (-sa, ca, 0.0)

        seg_var_outer = rng.uniform(0.90, 1.04)
        # Stronger alternating contrast on the 36 inner glyph blocks so the dial ring pops
        seg_var_glyph = rng.uniform(0.98, 1.10) if (s % 2 == 0) else rng.uniform(0.76, 0.86)
        slat_rect = METAL_SLATS[s % len(METAL_SLATS)]

        for p_idx in range(n_prof):
            r0, z0, tag0 = profile[p_idx]
            r1, z1, tag1 = profile[(p_idx + 1) % n_prof]
            dr, dz = r1 - r0, z1 - z0
            nr, nz = dz, -dr
            nlen = math.hypot(nr, nz) or 1.0
            nr, nz = nr / nlen, nz / nlen
            out_dir = (nr * ca, nr * sa, nz)

            corners = [
                polar_xy(r0, a0, z0),
                polar_xy(r0, a1, z0),
                polar_xy(r1, a1, z1),
                polar_xy(r1, a0, z1),
            ]

            zone = tag0 if tag0 == tag1 else (
                "groove" if "groove" in (tag0, tag1)
                else ("bore" if "bore" in (tag0, tag1) else tag0)
            )
            if zone == "groove":
                node.tint = f["chevron_tint"]
                uv = uv_fit(corners, METAL_PLAIN, tang, Z if abs(dz) > abs(dr) else radial)
                shade = 0.46
            elif zone == "glyph":
                node.tint = f["glyph_tint"]
                uv = uv_fit(corners, slat_rect, tang, radial)
                shade = seg_var_glyph * under_factor(out_dir, 0.72)
            elif zone == "bore":
                node.tint = f["chevron_tint"]
                uv = uv_fit(corners, METAL_PLAIN, tang, Z)
                shade = 0.58 * under_factor(out_dir, 0.70)
            else:
                node.tint = f["gate_tint"]
                chamfer_boost = 1.08 if (abs(dr) > 1e-4 and abs(dz) > 1e-4) else 1.0
                uv = uv_fit(corners, METAL_PLAIN, tang, Z if abs(dz) > abs(dr) else radial)
                shade = seg_var_outer * chamfer_boost * under_factor(out_dir, 0.66)

            node.face(corners, metal, uv, shade, out=out_dir)

    node.tint = (1.0, 1.0, 1.0)


def build_chevrons(node, f):
    """Seven proud sculpted SG-1 chevrons with sleek rim-hugging hoods and inverted-V amber cores."""
    metal, stone = f["metal"], f["stone"]
    for k in VISIBLE_CHEVRONS:
        angle = math.pi / 2.0 - k * math.tau / CHEVRON_COUNT
        is_top = (k == 0)
        ca, sa = math.cos(angle), math.sin(angle)
        rad = (ca, sa, 0.0)
        tang = (-sa, ca, 0.0)

        def pt(r, t_off, z):
            return (r * ca + t_off * tang[0],
                    GATE_CY + r * sa + t_off * tang[1],
                    z)

        # Sleek, wide-shouldered SG-1 chevron clasp hugging the outer rim
        r_out = GATE_R_TOP_CHEV_OUT if is_top else GATE_R_CHEV_OUT
        r_sh = GATE_R_OUT - 0.008
        r_tip = GATE_R_TRACK_IN - 0.016
        w_top = 0.056 if is_top else 0.048
        w_sh = 0.072 if is_top else 0.064
        w_tip = 0.022 if is_top else 0.019
        z_outer = GATE_HALF_Z + 0.014
        z_bevel = GATE_HALF_Z + 0.003

        node.tint = f["chevron_tint"]
        hood_rect = METAL_PLAIN

        for sz in (-1.0, 1.0):
            zf = sz * z_outer
            zb = sz * z_bevel
            z_out_dir = (0.0, 0.0, sz)
            # 6-point tapered SG-1 chevron shield: angled outer cap -> wide shoulders -> inward V-tip
            face_pts = [
                pt(r_out - 0.006, -w_top * 0.86, zf),
                pt(r_out - 0.006, w_top * 0.86, zf),
                pt(r_sh, w_sh * 0.86, zf),
                pt(r_tip, w_tip * 0.84, zf),
                pt(r_tip, -w_tip * 0.84, zf),
                pt(r_sh, -w_sh * 0.86, zf),
            ]
            node.face(face_pts, metal, uv_fit(face_pts, hood_rect, tang, rad),
                      1.02 * under_factor(z_out_dir, 0.82), out=z_out_dir)

            skirt_pairs = [
                (pt(r_out - 0.006, -w_top * 0.86, zf), pt(r_out - 0.006, w_top * 0.86, zf),
                 pt(r_out, w_top, zb), pt(r_out, -w_top, zb), rad, 1.08),
                (pt(r_out - 0.006, w_top * 0.86, zf), pt(r_sh, w_sh * 0.86, zf),
                 pt(r_sh, w_sh, zb), pt(r_out, w_top, zb), add(tang, mul(rad, 0.5)), 0.94),
                (pt(r_sh, w_sh * 0.86, zf), pt(r_tip, w_tip * 0.84, zf),
                 pt(r_tip - 0.004, w_tip, zb), pt(r_sh, w_sh, zb), add(tang, mul(rad, -0.5)), 0.86),
                (pt(r_tip, w_tip * 0.84, zf), pt(r_tip, -w_tip * 0.84, zf),
                 pt(r_tip - 0.004, -w_tip, zb), pt(r_tip - 0.004, w_tip, zb), mul(rad, -1.0), 0.72),
                (pt(r_tip, -w_tip * 0.84, zf), pt(r_sh, -w_sh * 0.86, zf),
                 pt(r_sh, -w_sh, zb), pt(r_tip - 0.004, -w_tip, zb), add(mul(tang, -1.0), mul(rad, -0.5)), 0.86),
                (pt(r_sh, -w_sh * 0.86, zf), pt(r_out - 0.006, -w_top * 0.86, zf),
                 pt(r_out, -w_top, zb), pt(r_sh, -w_sh, zb), add(mul(tang, -1.0), mul(rad, 0.5)), 0.94),
            ]
            for p0, p1, p2, p3, odir, sh in skirt_pairs:
                node.quad(p0, p1, p2, p3, metal,
                          uv_fit([p0, p1, p2, p3], hood_rect, tang, Z),
                          sh * under_factor(odir, 0.65), out=odir)

        # Outer cap & shoulder bridges across the rim
        for p0, p1, p2, p3, odir, sh in (
                (pt(r_out, -w_top, -z_bevel), pt(r_out, w_top, -z_bevel),
                 pt(r_out, w_top, z_bevel), pt(r_out, -w_top, z_bevel), rad, 1.06),
                (pt(r_out, w_top, -z_bevel), pt(r_sh, w_sh, -z_bevel),
                 pt(r_sh, w_sh, z_bevel), pt(r_out, w_top, z_bevel), add(tang, mul(rad, 0.5)), 0.90),
                (pt(r_sh, -w_sh, -z_bevel), pt(r_out, -w_top, -z_bevel),
                 pt(r_out, -w_top, z_bevel), pt(r_sh, -w_sh, z_bevel), add(mul(tang, -1.0), mul(rad, 0.5)), 0.90)):
            node.quad(p0, p1, p2, p3, metal, uv_fit([p0, p1, p2, p3], hood_rect, tang, Z),
                      sh * under_factor(odir, 0.65), out=odir)

        # Iconic Stargate inverted-V / chevron-arrow glowing amber lock core on both faces
        node.tint = f["chevron_glow"]
        r_v_out = r_sh + 0.006
        r_v_mid = r_sh - 0.018
        r_v_in = r_tip + 0.012
        w_v_arm = w_sh * 0.56
        w_v_in = w_sh * 0.28
        for sz in (-1.0, 1.0):
            zg = sz * (z_outer + 0.004)
            z_out_dir = (0.0, 0.0, sz)
            # Two angled V-wings meeting at the inward-pointing chevron tip
            tip_out = pt(r_v_mid, 0.0, zg)
            tip_in = pt(r_v_in, 0.0, zg)
            for st in (-1.0, 1.0):
                wing_o = pt(r_v_out, st * w_v_arm, zg)
                wing_i = pt(r_v_out - 0.022, st * w_v_in, zg)
                sh = 1.12 if st < 0 else 1.02
                node.face([tip_out, wing_o, wing_i, tip_in], stone, PLASTER_UV, sh, out=z_out_dir)

    node.tint = (1.0, 1.0, 1.0)


def build_horizon_disc(node, f):
    """Sculpted double-sided low-poly liquid Stargate puddle with gentle wave facets and caustic shading."""
    mat = f["horizon"]
    segs = HORIZON_SEG
    rad_fracs = (0.0, 0.24, 0.48, 0.74, 1.00)

    def surf(rf, angle):
        # Gentle organic multi-harmonic water surface undulation + tranquil radial luminance
        if rf < 1e-6:
            return 0.0065, 1.24
        edge_damp = math.sin(math.pi * min(1.0, rf))
        wave = (0.50 * math.sin(3.0 * angle + 2.4 * rf)
                + 0.32 * math.cos(5.0 * angle - 3.1 * rf + 0.7)
                + 0.18 * math.sin(2.0 * angle + 5.0 * rf + 1.4))
        z = 0.0035 + 0.0038 * edge_damp + 0.0026 * edge_damp * wave
        base_tone = lerp(1.22, 0.66, rf ** 1.25)
        caustic = 0.12 * edge_damp * wave
        return z, max(0.54, min(1.34, base_tone + caustic))

    for sz in (1.0, -1.0):
        out = (0.0, 0.0, sz)
        z0, t0 = surf(0.0, 0.0)
        p_center = (0.0, 0.0, sz * z0)
        # Inner fan around the puddle center
        rf1 = rad_fracs[1]
        r1 = HORIZON_R * rf1
        for k in range(segs):
            a0 = math.tau * k / segs
            a1 = math.tau * (k + 1) / segs
            z_a, t_a = surf(rf1, a0)
            z_b, t_b = surf(rf1, a1)
            p1 = (r1 * math.cos(a0), r1 * math.sin(a0), sz * z_a)
            p2 = (r1 * math.cos(a1), r1 * math.sin(a1), sz * z_b)
            node.face([p_center, p1, p2], mat, PLASTER_UV, [t0, t_a, t_b], out=out)
        # Concentric faceted liquid-water rings (split into two triangles per cell for organic facet glints)
        for idx in range(1, len(rad_fracs) - 1):
            rfa, rfb = rad_fracs[idx], rad_fracs[idx + 1]
            ra, rb = HORIZON_R * rfa, HORIZON_R * rfb
            for k in range(segs):
                a0 = math.tau * k / segs
                a1 = math.tau * (k + 1) / segs
                c0, s0, c1, s1 = math.cos(a0), math.sin(a0), math.cos(a1), math.sin(a1)
                za0, ta0 = surf(rfa, a0)
                za1, ta1 = surf(rfa, a1)
                zb0, tb0 = surf(rfb, a0)
                zb1, tb1 = surf(rfb, a1)
                p00 = (ra * c0, ra * s0, sz * za0)
                p01 = (ra * c1, ra * s1, sz * za1)
                p11 = (rb * c1, rb * s1, sz * zb1)
                p10 = (rb * c0, rb * s0, sz * zb0)
                if (k + idx) % 2 == 0:
                    node.face([p00, p01, p11], mat, PLASTER_UV, [ta0, ta1, tb1], out=out)
                    node.face([p00, p11, p10], mat, PLASTER_UV, [ta0, tb1, tb0], out=out)
                else:
                    node.face([p00, p01, p10], mat, PLASTER_UV, [ta0, ta1, tb0], out=out)
                    node.face([p01, p11, p10], mat, PLASTER_UV, [ta1, tb1, tb0], out=out)


def build_horizon_shimmer(node, f, glints, z_base=0.0105, z_peak=0.0130):
    """Soft, low-contrast organic water-caustic glints floating cleanly above Horizon."""
    mat = f["horizon"]
    for sz in (1.0, -1.0):
        z_edge = sz * z_base
        z_hi = sz * z_peak
        out = (0.0, 0.0, sz)
        for rc, hw, deg0, span_deg, segs, peak in glints:
            a_start = math.radians(deg0)
            a_span = math.radians(span_deg)
            for s in range(segs):
                u0, u1 = s / segs, (s + 1) / segs
                e0 = math.sin(math.pi * u0)
                e1 = math.sin(math.pi * u1)
                a0 = a_start + a_span * u0
                a1 = a_start + a_span * u1
                r_mid0 = HORIZON_R * (rc + 0.024 * math.sin(2.5 * a0))
                r_mid1 = HORIZON_R * (rc + 0.024 * math.sin(2.5 * a1))
                w0 = HORIZON_R * hw * (0.18 + 0.82 * e0)
                w1 = HORIZON_R * hw * (0.18 + 0.82 * e1)
                c0, s0, c1, s1 = math.cos(a0), math.sin(a0), math.cos(a1), math.sin(a1)
                t0 = peak * (0.64 + 0.36 * e0)
                t1 = peak * (0.64 + 0.36 * e1)
                pi0 = ((r_mid0 - w0) * c0, (r_mid0 - w0) * s0, z_edge)
                pm0 = (r_mid0 * c0, r_mid0 * s0, z_hi)
                po0 = ((r_mid0 + w0) * c0, (r_mid0 + w0) * s0, z_edge)
                pi1 = ((r_mid1 - w1) * c1, (r_mid1 - w1) * s1, z_edge)
                pm1 = (r_mid1 * c1, r_mid1 * s1, z_hi)
                po1 = ((r_mid1 + w1) * c1, (r_mid1 + w1) * s1, z_edge)
                node.face([pi0, pi1, pm1, pm0], mat, PLASTER_UV, [t0 * 0.70, t1 * 0.70, t1, t0], out=out)
                node.face([pm0, pm1, po1, po0], mat, PLASTER_UV, [t0, t1, t1 * 0.70, t0 * 0.70], out=out)


SHIMMER_A_GLINTS = (
    (0.26, 0.048, 12.0, 96.0, 7, 1.08),
    (0.32, 0.042, 188.0, 102.0, 7, 1.04),
    (0.56, 0.038, 60.0, 82.0, 7, 0.98),
    (0.60, 0.038, 222.0, 88.0, 7, 0.96),
    (0.80, 0.026, 130.0, 66.0, 6, 0.88),
)

SHIMMER_B_GLINTS = (
    (0.38, 0.042, 105.0, 88.0, 7, 1.02),
    (0.42, 0.040, 280.0, 92.0, 7, 1.00),
    (0.66, 0.035, 340.0, 78.0, 7, 0.94),
    (0.68, 0.034, 152.0, 76.0, 7, 0.92),
    (0.82, 0.024, 290.0, 64.0, 6, 0.84),
)


def build_water_ripple_wave(node, f, r_center=0.285, half_w=0.032, crest_z=0.030, segs=32):
    """Sculpted 3D liquid ripple wave: dark inner trough -> bright sharp crest -> dark outer trough."""
    mat = f["horizon"]
    # 5-point sinusoidal cross section (r_offset_frac, z, vertex_tone)
    # Dark valleys flanking a bright raised crest make it read unmistakably as a water ripple.
    prof = (
        (-1.00, 0.004, 0.42),
        (-0.48, 0.011, 0.62),
        (0.00, crest_z, 1.48),
        (0.46, 0.013, 0.66),
        (1.00, 0.004, 0.40),
    )
    for sz in (1.0, -1.0):
        out = (0.0, 0.0, sz)
        for p_i in range(len(prof) - 1):
            oa, za, ta = prof[p_i]
            ob, zb, tb = prof[p_i + 1]
            ra = max(0.01, r_center + oa * half_w)
            rb = max(0.01, r_center + ob * half_w)
            for k in range(segs):
                a0 = math.tau * k / segs
                a1 = math.tau * (k + 1) / segs
                c0, s0, c1, s1 = math.cos(a0), math.sin(a0), math.cos(a1), math.sin(a1)
                # Gentle angular highlight variation around the ripple circumference
                g0 = 1.0 + 0.08 * math.sin(3.0 * a0 + 0.6)
                g1 = 1.0 + 0.08 * math.sin(3.0 * a1 + 0.6)
                pts = [
                    (ra * c0, ra * s0, sz * za),
                    (ra * c1, ra * s1, sz * za),
                    (rb * c1, rb * s1, sz * zb),
                    (rb * c0, rb * s0, sz * zb),
                ]
                node.face(pts, mat, PLASTER_UV, [ta * g0, ta * g1, tb * g1, tb * g0], out=out)


# ---------------------------------------------------------------- Ring Platform

def build_ring_platform(node, f):
    """Ceremonial Stargate transport-ring floor dais set cleanly into the DirtPath tile."""
    stone, metal, accent = f["stone"], f["metal"], f["accent"]
    rng = node.rng
    su = stone_uv_factory(node, 0.52)

    # Sunken dark foundation skirt tucked INSIDE PLATFORM_R_OUT so zero stray edge pokes out
    node.tint = f["plinth_tint"]
    y_bed = PLATFORM_H_TRENCH
    r_skirt = PLATFORM_R_OUT - 0.005
    for k in range(PLATFORM_SEG):
        a0 = math.tau * k / PLATFORM_SEG
        a1 = math.tau * (k + 1) / PLATFORM_SEG
        out_r = polar_xz(1.0, 0.5 * (a0 + a1))
        wall = [polar_xz(r_skirt, a0, PLATFORM_SINK),
                polar_xz(r_skirt, a1, PLATFORM_SINK),
                polar_xz(r_skirt, a1, y_bed),
                polar_xz(r_skirt, a0, y_bed)]
        node.face(wall, stone, STONE_TEXEL, 0.48, out=out_r)

    # 16 tight-jointed beveled ceremonial border stones around the outer collar
    n_stones = 16
    joint_a = 0.009
    c = 0.011
    y0, y1 = y_bed - 0.006, PLATFORM_H_RIM
    r_in, r_out = PLATFORM_R_TRENCH_OUT, PLATFORM_R_OUT
    for k in range(n_stones):
        a0 = math.tau * k / n_stones + joint_a
        a1 = math.tau * (k + 1) / n_stones - joint_a
        am = 0.5 * (a0 + a1)
        out_r = polar_xz(1.0, am)
        tone = stone_tone(rng, 0.78, 1.02, 0.04)
        top = [polar_xz(r_in + c, a0, y1), polar_xz(r_in + c, a1, y1),
               polar_xz(r_out - c, a1, y1), polar_xz(r_out - c, a0, y1)]
        node.face(top, stone, su(top, (X, Z)), tone, out=UP)
        o_cham = [polar_xz(r_out - c, a0, y1), polar_xz(r_out - c, a1, y1),
                  polar_xz(r_out, a1, y1 - c), polar_xz(r_out, a0, y1 - c)]
        node.face(o_cham, stone, su(o_cham, (X, Z)), mul(tone, 0.94), out=add(out_r, UP))
        o_wall = [polar_xz(r_out, a0, y0), polar_xz(r_out, a1, y0),
                  polar_xz(r_out, a1, y1 - c), polar_xz(r_out, a0, y1 - c)]
        node.face(o_wall, stone, su(o_wall, (X, Y)), mul(tone, 0.78), out=out_r)
        i_cham = [polar_xz(r_in, a0, y1 - c), polar_xz(r_in, a1, y1 - c),
                  polar_xz(r_in + c, a1, y1), polar_xz(r_in + c, a0, y1)]
        node.face(i_cham, stone, su(i_cham, (X, Z)), mul(tone, 0.80), out=add(mul(out_r, -1.0), UP))
        i_wall = [polar_xz(r_in, a0, y0), polar_xz(r_in, a1, y0),
                  polar_xz(r_in, a1, y1 - c), polar_xz(r_in, a0, y1 - c)]
        node.face(i_wall, stone, su(i_wall, (X, Y)), mul(tone, 0.56), out=mul(out_r, -1.0))
        for a, sgn in ((a0, -1.0), (a1, 1.0)):
            tang_out = (-sgn * math.sin(a), 0.0, sgn * math.cos(a))
            end_pts = [polar_xz(r_in, a, y0), polar_xz(r_out, a, y0),
                       polar_xz(r_out, a, y1 - c), polar_xz(r_out - c, a, y1),
                       polar_xz(r_in + c, a, y1), polar_xz(r_in, a, y1 - c)]
            node.face(end_pts, stone, su(end_pts, (X, Y)), mul(tone, 0.70), out=tang_out)

    # Dark recessed concentric stow trench + visible top edge of the stowed metallic ring
    node.tint = f["chevron_tint"]
    for k in range(PLATFORM_SEG):
        a0 = math.tau * k / PLATFORM_SEG
        a1 = math.tau * (k + 1) / PLATFORM_SEG
        pts = [polar_xz(PLATFORM_R_TRENCH_IN - 0.004, a0, PLATFORM_H_TRENCH),
               polar_xz(PLATFORM_R_TRENCH_IN - 0.004, a1, PLATFORM_H_TRENCH),
               polar_xz(PLATFORM_R_TRENCH_OUT + 0.004, a1, PLATFORM_H_TRENCH),
               polar_xz(PLATFORM_R_TRENCH_OUT + 0.004, a0, PLATFORM_H_TRENCH)]
        node.face(pts, metal, uv_fit(pts, METAL_PLAIN, X, Z), 0.38, out=UP)

    # Flush stowed metallic transport-ring crown peeking cleanly inside the dark trench
    node.tint = f["stowed_tint"]
    rs_in, rs_out = 0.354, 0.394
    ys_top = PLATFORM_H_TRENCH + 0.009
    for k in range(PLATFORM_SEG):
        a0 = math.tau * k / PLATFORM_SEG
        a1 = math.tau * (k + 1) / PLATFORM_SEG
        out_r = polar_xz(1.0, 0.5 * (a0 + a1))
        top = [polar_xz(rs_in, a0, ys_top), polar_xz(rs_in, a1, ys_top),
               polar_xz(rs_out, a1, ys_top), polar_xz(rs_out, a0, ys_top)]
        sh = 0.96 if (k % 2 == 0) else 0.88
        node.face(top, metal, uv_fit(top, METAL_SLATS[k % len(METAL_SLATS)], X, Z), sh, out=UP)
        ow = [polar_xz(rs_out, a0, PLATFORM_H_TRENCH), polar_xz(rs_out, a1, PLATFORM_H_TRENCH),
              polar_xz(rs_out, a1, ys_top), polar_xz(rs_out, a0, ys_top)]
        node.face(ow, metal, uv_fit(ow, METAL_PLAIN, X, Y), 0.68, out=out_r)
        iw = [polar_xz(rs_in, a0, PLATFORM_H_TRENCH), polar_xz(rs_in, a1, PLATFORM_H_TRENCH),
              polar_xz(rs_in, a1, ys_top), polar_xz(rs_in, a0, ys_top)]
        node.face(iw, metal, uv_fit(iw, METAL_PLAIN, X, Y), 0.64, out=mul(out_r, -1.0))

    # 4 diagonal beveled metal emitter anchor clasps with matching amber Stargate jewels
    for k in range(4):
        a = math.pi / 4.0 + k * math.pi / 2.0
        ca, sa = math.cos(a), math.sin(a)
        rad = (ca, 0.0, sa)
        tang = (-sa, 0.0, ca)

        def lp(r, t, y):
            return (r * ca + t * tang[0], y, r * sa + t * tang[2])

        node.tint = f["lug_tint"]
        r0, r1 = PLATFORM_R_TRENCH_OUT - 0.008, 0.486
        w0, w1 = 0.052, 0.068
        yb, yt = PLATFORM_H_TRENCH - 0.006, PLATFORM_H_RIM + 0.012
        top = [lp(r0 + 0.008, -w0 * 0.84, yt), lp(r0 + 0.008, w0 * 0.84, yt),
               lp(r1 - 0.009, w1 * 0.82, yt), lp(r1 - 0.009, -w1 * 0.82, yt)]
        node.face(top, metal, uv_fit(top, METAL_PLAIN, tang, rad), 1.04, out=UP)
        base_ring = [lp(r0, -w0, yb), lp(r0, w0, yb), lp(r1, w1, yb), lp(r1, -w1, yb)]
        outs = (mul(rad, -1.0), tang, rad, mul(tang, -1.0))
        shades = (0.70, 0.86, 0.90, 0.84)
        for j in range(4):
            jn = (j + 1) % 4
            side = [base_ring[j], top[j], top[jn], base_ring[jn]]
            node.face(side, metal, uv_fit(side, METAL_PLAIN, tang, Y), shades[j], out=outs[j])

        # Small chevron-amber emitter inlay on each corner clasp tying it to the Stargate family
        node.tint = f["chevron_glow"]
        rm = 0.5 * (r0 + r1)
        yg = yt + 0.002
        gem = [lp(rm - 0.018, -0.018, yg), lp(rm - 0.018, 0.018, yg),
               lp(rm + 0.018, 0.024, yg), lp(rm + 0.018, -0.024, yg)]
        node.face(gem, stone, PLASTER_UV, 1.05, out=UP)

    # Central embossed metallic medallion deck (BaseMetal concentric-circle block)
    node.tint = f["medallion_tint"]
    r_d = PLATFORM_R_DECK
    r_dc = r_d - 0.014
    y_d = PLATFORM_H_DECK
    u0, v0, u1, v1 = METAL_RING_DISC

    def disc_uv(p):
        return (u0 + (p[0] + r_d) / (2 * r_d) * (u1 - u0),
                v0 + (p[2] + r_d) / (2 * r_d) * (v1 - v0))

    for k in range(PLATFORM_SEG):
        a0 = math.tau * k / PLATFORM_SEG
        a1 = math.tau * (k + 1) / PLATFORM_SEG
        out_r = polar_xz(1.0, 0.5 * (a0 + a1))
        p_c = (0.0, y_d, 0.0)
        p_m0 = polar_xz(r_dc * 0.52, a0, y_d)
        p_m1 = polar_xz(r_dc * 0.52, a1, y_d)
        node.face([p_c, p_m0, p_m1], metal, [disc_uv(p) for p in (p_c, p_m0, p_m1)], 1.00, out=UP)
        p_o0 = polar_xz(r_dc, a0, y_d)
        p_o1 = polar_xz(r_dc, a1, y_d)
        pts = [p_m0, p_o0, p_o1, p_m1]
        node.face(pts, metal, [disc_uv(p) for p in pts], 0.96, out=UP)
        p_b0 = polar_xz(r_d, a0, PLATFORM_H_TRENCH - 0.002)
        p_b1 = polar_xz(r_d, a1, PLATFORM_H_TRENCH - 0.002)
        bev = [p_o0, p_b0, p_b1, p_o1]
        node.face(bev, metal, uv_fit(bev, METAL_PLAIN, X, Z), 0.78, out=add(out_r, UP))

    # Central sculpted metallic keystone hub + faction accent ring
    node.tint = f["lug_tint"]
    r_hub = 0.088
    y_hub = y_d + 0.004
    for k in range(8):
        a0 = math.tau * k / 8 + math.pi / 8
        a1 = math.tau * (k + 1) / 8 + math.pi / 8
        out_r = polar_xz(1.0, 0.5 * (a0 + a1))
        top_tri = [(0.0, y_hub, 0.0), polar_xz(r_hub - 0.010, a0, y_hub),
                   polar_xz(r_hub - 0.010, a1, y_hub)]
        node.face(top_tri, metal, uv_fit(top_tri, METAL_PLAIN, X, Z), 1.02, out=UP)
        bev = [polar_xz(r_hub - 0.010, a0, y_hub), polar_xz(r_hub, a0, y_d),
               polar_xz(r_hub, a1, y_d), polar_xz(r_hub - 0.010, a1, y_hub)]
        node.face(bev, metal, uv_fit(bev, METAL_PLAIN, X, Z), 0.84, out=add(out_r, UP))

    if not f["round_posts"]:
        node.tint = (1.0, 1.0, 1.0)
        r_a0, r_a1 = 0.165, 0.192
        for k in range(16):
            a0 = math.tau * k / 16
            a1 = math.tau * (k + 1) / 16
            pts = [polar_xz(r_a0, a0, y_d + 0.002), polar_xz(r_a0, a1, y_d + 0.002),
                   polar_xz(r_a1, a1, y_d + 0.002), polar_xz(r_a1, a0, y_d + 0.002)]
            node.face(pts, accent, uv_fit(pts, WOOD_GRAIN_TILES[0], X, Z), 0.96, out=UP)

    node.tint = (1.0, 1.0, 1.0)


def build_route_ring(node, f):
    """Sleek luminous runic circuit shown by RingNode only while the pair is live & charged."""
    mat = f["horizon"]
    y_top = ROUTE_RING_RISE
    node.tint = f["route_tint"]

    def add_arc_band(r0, r1, a0, a1, segs, y_hi=y_top, tone=1.02):
        for s in range(segs):
            t0 = lerp(a0, a1, s / segs)
            t1 = lerp(a0, a1, (s + 1) / segs)
            out_r = polar_xz(1.0, 0.5 * (t0 + t1))
            top = [polar_xz(r0, t0, y_hi), polar_xz(r0, t1, y_hi),
                   polar_xz(r1, t1, y_hi), polar_xz(r1, t0, y_hi)]
            node.face(top, mat, PLASTER_UV, tone, out=UP)
            ow = [polar_xz(r1, t0, 0.0), polar_xz(r1, t1, 0.0),
                  polar_xz(r1, t1, y_hi), polar_xz(r1, t0, y_hi)]
            node.face(ow, mat, PLASTER_UV, tone * 0.85, out=out_r)
            iw = [polar_xz(r0, t0, 0.0), polar_xz(r0, t1, 0.0),
                  polar_xz(r0, t1, y_hi), polar_xz(r0, t0, y_hi)]
            node.face(iw, mat, PLASTER_UV, tone * 0.82, out=mul(out_r, -1.0))

    # 8 precision glowing arc runes riding on the stowed ring crown
    for k in range(8):
        a0 = math.tau * k / 8 + 0.12
        a1 = math.tau * (k + 1) / 8 - 0.12
        add_arc_band(0.366, 0.384, a0, a1, 3, y_hi=0.002, tone=1.08)

    # Crisp thin inner runic halo around the central medallion
    add_arc_band(0.228, 0.246, 0.0, math.tau, 24, y_hi=y_top, tone=1.04)

    # Delicate luminous ring crowning the center hub
    add_arc_band(0.042, 0.062, 0.0, math.tau, 8, y_hi=y_top + 0.002, tone=1.10)
    node.tint = (1.0, 1.0, 1.0)


def build_transport_ring_body(node, f):
    """Solid forged BaseMetal Stargate transport ring chassis + 8 exterior clasps."""
    metal = f["metal"]
    rng = node.rng
    ro, ri = TR_R_OUT, TR_R_IN
    rw = ro - 0.008  # recessed horizontal waist groove around the exterior
    h, b = TR_H, TR_BEVEL
    g0, g1 = 0.028, h - 0.028

    profile = [
        (ro, b, 0.90),
        (ro, g0, 0.94),
        (rw, g0 + 0.004, 0.62),
        (rw, g1 - 0.004, 0.62),
        (ro, g1, 0.96),
        (ro, h - b, 0.98),
        (ro - b, h, 1.14),
        (ri + b, h, 1.10),
        (ri, h - b, 0.78),
        (ri, b, 0.68),
        (ri + b, 0.0, 0.56),
        (ro - b, 0.0, 0.60),
    ]
    n_p = len(profile)
    for s in range(TR_SEG):
        a0 = math.tau * s / TR_SEG
        a1 = math.tau * (s + 1) / TR_SEG
        am = 0.5 * (a0 + a1)
        ca, sa = math.cos(am), math.sin(am)
        tang = (-sa, 0.0, ca)
        radial = (ca, 0.0, sa)
        seg_var = rng.uniform(0.92, 1.04)
        slat = METAL_SLATS[s % len(METAL_SLATS)]
        for p_idx in range(n_p):
            r0, y0, sh0 = profile[p_idx]
            r1, y1, sh1 = profile[(p_idx + 1) % n_p]
            dr, dy = r1 - r0, y1 - y0
            nr, ny = dy, -dr
            ln = math.hypot(nr, ny) or 1.0
            nr, ny = nr / ln, ny / ln
            out_dir = (nr * ca, ny, nr * sa)
            pts = [polar_xz(r0, a0, y0), polar_xz(r0, a1, y0),
                   polar_xz(r1, a1, y1), polar_xz(r1, a0, y1)]
            in_groove = (r0 < ro - 0.004 and r1 < ro - 0.004 and y0 >= g0 and y1 <= g1)
            node.tint = f["chevron_tint"] if in_groove else f["gate_tint"]
            uv_rect = METAL_PLAIN if abs(dr) > abs(dy) else slat
            uv = uv_fit(pts, uv_rect, tang, Y if abs(dy) >= abs(dr) else radial)
            node.face(pts, metal, uv, 0.5 * (sh0 + sh1) * seg_var, out=out_dir)

    node.tint = f["chevron_tint"]
    for k in range(TR_RIBS):
        a = math.tau * k / TR_RIBS
        ca, sa = math.cos(a), math.sin(a)
        rad = (ca, 0.0, sa)
        tang = (-sa, 0.0, ca)

        def rp(r, t, y):
            return (r * ca + t * tang[0], y, r * sa + t * tang[2])

        r_in_r, r_out_r = ro - 0.006, ro + 0.017
        w = 0.048
        y0, y1 = b * 0.55, h - b * 0.55
        front = [rp(r_out_r, -w * 0.80, y0 + 0.007), rp(r_out_r, w * 0.80, y0 + 0.007),
                 rp(r_out_r, w * 0.80, y1 - 0.007), rp(r_out_r, -w * 0.80, y1 - 0.007)]
        node.face(front, metal, uv_fit(front, METAL_PLAIN, tang, Y), 1.04, out=rad)
        back = [rp(r_in_r, -w, y0), rp(r_in_r, w, y0), rp(r_in_r, w, y1), rp(r_in_r, -w, y1)]
        outs = (DOWN, tang, UP, mul(tang, -1.0))
        shs = (0.58, 0.86, 1.12, 0.86)
        for j in range(4):
            jn = (j + 1) % 4
            node.quad(back[j], front[j], front[jn], back[jn], metal,
                      uv_fit([back[j], front[j], front[jn], back[jn]], METAL_PLAIN, tang, Y),
                      shs[j], out=outs[j])
    node.tint = (1.0, 1.0, 1.0)


def build_transport_ring_glow(node, f):
    """Dedicated glow child node (separate from BaseMetal so PrefabOptimization never merges them)."""
    glow = f["horizon"]
    ro, ri = TR_R_OUT, TR_R_IN
    rw = ro - 0.008
    h, b = TR_H, TR_BEVEL
    g0, g1 = 0.028, h - 0.028

    node.tint = (1.0, 1.0, 1.0)
    # 1) Bold luminous inner energy liner + angled top/bottom inner glow bevels (visible from iso camera)
    r_in_wall = ri - 0.004
    r_in_bev = ri + b * 0.78
    for s in range(TR_SEG):
        a0 = math.tau * s / TR_SEG
        a1 = math.tau * (s + 1) / TR_SEG
        am = 0.5 * (a0 + a1)
        in_dir = polar_xz(-1.0, am)
        # Inner bore vertical band
        pts = [polar_xz(r_in_wall, a0, b), polar_xz(r_in_wall, a1, b),
               polar_xz(r_in_wall, a1, h - b), polar_xz(r_in_wall, a0, h - b)]
        node.face(pts, glow, PLASTER_UV, 1.0, out=in_dir)
        # Upper inward-facing glow chamfer (catches overhead isometric camera cleanly)
        top_bev = [polar_xz(r_in_wall, a0, h - b), polar_xz(r_in_wall, a1, h - b),
                   polar_xz(r_in_bev, a1, h + 0.002), polar_xz(r_in_bev, a0, h + 0.002)]
        node.face(top_bev, glow, PLASTER_UV, 1.15, out=add(in_dir, UP))
        # Lower inward-facing glow chamfer
        bot_bev = [polar_xz(r_in_bev, a0, -0.001), polar_xz(r_in_bev, a1, -0.001),
                   polar_xz(r_in_wall, a1, b), polar_xz(r_in_wall, a0, b)]
        node.face(bot_bev, glow, PLASTER_UV, 0.92, out=add(in_dir, DOWN))

    # 2) 8 exterior recessed emitter light bars nestled in the waist channel between clasps
    r_glow_out = rw + 0.004
    yw0, yw1 = g0 + 0.004, g1 - 0.004
    for k in range(TR_RIBS):
        a_mid = math.tau * (k + 0.5) / TR_RIBS
        span = 0.155
        for sub_i in range(2):
            a0 = lerp(a_mid - span, a_mid + span, sub_i / 2)
            a1 = lerp(a_mid - span, a_mid + span, (sub_i + 1) / 2)
            out_dir = polar_xz(1.0, 0.5 * (a0 + a1))
            pts = [polar_xz(r_glow_out, a0, yw0), polar_xz(r_glow_out, a1, yw0),
                   polar_xz(r_glow_out, a1, yw1), polar_xz(r_glow_out, a0, yw1)]
            node.face(pts, glow, PLASTER_UV, 1.05, out=out_dir)


# ---------------------------------------------------------------- animations

def spin_animation(position, sway_deg=SWAY_DEG, phase_shift=0.0, pulse=PULSE):
    """Calm 4-second Spin track for counter-drifting water-caustic shimmer layers."""
    body = tm.ld(1, b"Spin") + tm.f32(2, float(SPIN_FRAMERATE))
    for k in range(SPIN_FRAMES):
        phase = math.tau * k / SPIN_FRAMES + phase_shift
        half_ang = math.radians(sway_deg) * math.sin(phase) / 2.0
        q = (0.0, 0.0, math.sin(half_ang), math.cos(half_ang))
        sc_x = 1.0 + pulse * math.sin(phase)
        sc_y = 1.0 + pulse * math.cos(phase)
        sc_z = 1.0 + 0.16 * math.sin(2.0 * phase)
        body += tm.ld(3, tm.vec3_msg(1, position) + tm.quat_msg(2, q) + tm.vec3_msg(3, (sc_x, sc_y, sc_z)))
    return [(10, body)]


def horizon_breathe_animation(position):
    """Gentle 4-second Z-breathing on the faceted Horizon puddle so light shifts across water facets."""
    body = tm.ld(1, b"Spin") + tm.f32(2, float(SPIN_FRAMERATE))
    q = (0.0, 0.0, 0.0, 1.0)
    for k in range(SPIN_FRAMES):
        phase = math.tau * k / SPIN_FRAMES
        sc_z = 1.0 + 0.22 * math.sin(phase)
        body += tm.ld(3, tm.vec3_msg(1, position) + tm.quat_msg(2, q) + tm.vec3_msg(3, (1.0, 1.0, sc_z)))
    return [(10, body)]


def idle_animation(position):
    """1-frame Idle node animation so RingPlatform imports with an IAnimator."""
    frame = (tm.vec3_msg(1, position)
             + tm.quat_msg(2, (0.0, 0.0, 0.0, 1.0))
             + tm.vec3_msg(3, (1.0, 1.0, 1.0)))
    return [(10, tm.ld(1, b"Idle") + tm.f32(2, 1.0) + tm.ld(3, frame))]


# ---------------------------------------------------------------- serialization

def prop(dim, values):
    return {"type": 4, "dim": dim, "data": values}


def rounded(values, digits=5):
    return [round(v, digits) for v in values]


def serialize(nodes, name):
    encoded_nodes = []
    for idx, node in enumerate(nodes):
        out = tm.empty_node(node.name, node.parent)
        out["pos"], out["rot"], out["scl"] = node.position, node.rotation, node.scale
        shift = OFFSET if idx == 0 else (0.0, 0.0, 0.0)
        position, normal, tan, color, uv = [], [], [], [], []
        for material, (verts, indices) in node.parts.items():
            base = len(position) // 3
            for p, n, u, rgb, (tg, w) in verts:
                position += rounded(add(p, shift))
                normal += rounded(n)
                tan += rounded(tg) + [w]
                color += rounded([max(0.0, min(2.0, c)) for c in rgb], 4) + [1.0]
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
    return zlib.compress(tm.encode_model({"version": 1, "name": name, "nodes": encoded_nodes}), 6)


# ---------------------------------------------------------------- assembly

def build_teleporter(faction):
    f = FACTIONS[faction]
    rng = random.Random(SEED)
    name = f"Teleporter.{faction}"
    root = Node(name, rng, parent=-1)
    build_gate_plinth(root, f)
    build_stargate_ring(root, f)
    build_chevrons(root, f)

    hpos = (OFFSET[0], GATE_CY, OFFSET[2])
    horizon = Node("Horizon", rng, parent=0, position=hpos)
    build_horizon_disc(horizon, f)
    horizon.animation = horizon_breathe_animation(hpos)

    shimmer_a = Node("ShimmerA", rng, parent=0, position=hpos)
    build_horizon_shimmer(shimmer_a, f, SHIMMER_A_GLINTS, z_base=0.0102, z_peak=0.0128)
    shimmer_a.animation = spin_animation(hpos, sway_deg=SWAY_DEG, phase_shift=0.0, pulse=PULSE)

    shimmer_b = Node("ShimmerB", rng, parent=0, position=hpos)
    build_horizon_shimmer(shimmer_b, f, SHIMMER_B_GLINTS, z_base=0.0114, z_peak=0.0140)
    shimmer_b.animation = spin_animation(hpos, sway_deg=-SWAY_DEG * 0.85, phase_shift=math.pi * 0.65, pulse=PULSE * 0.85)

    # Hidden transit ripple carrier (cloned on crossing by TeleporterNode.PlayCrossingSplash)
    splash_idx = 4
    splash = Node("Splash", rng, parent=0, position=hpos)
    waves = []
    for w, (hw, cz) in enumerate(((0.036, 0.034), (0.030, 0.028), (0.026, 0.023), (0.022, 0.019))):
        wnode = Node(f"Wave{w}", rng, parent=splash_idx, position=(0.0, 0.0, 0.0))
        build_water_ripple_wave(wnode, f, r_center=0.280, half_w=hw, crest_z=cz, segs=32)
        waves.append(wnode)

    return [root, horizon, shimmer_a, shimmer_b, splash] + waves, name


def build_ring_platform_model(faction):
    f = FACTIONS[faction]
    rng = random.Random(SEED + 1)
    name = f"RingPlatform.{faction}"
    root = Node(name, rng, parent=-1)
    build_ring_platform(root, f)

    rpos = (OFFSET[0], ROUTE_RING_Y, OFFSET[2])
    route = Node("RouteRing", rng, parent=0, position=rpos)
    build_route_ring(route, f)
    route.animation = idle_animation(rpos)

    sweep = Node("TransportRings", rng, parent=0, position=rpos)
    nodes = [root, route, sweep]
    for band in range(TR_COUNT):
        ring_idx = len(nodes)
        rnode = Node(f"Ring{band}", rng, parent=2, position=(0.0, TR_BASE_Y + band * TR_PITCH, 0.0))
        build_transport_ring_body(rnode, f)
        nodes.append(rnode)
        gnode = Node(f"RingGlow{band}", rng, parent=ring_idx, position=(0.0, 0.0, 0.0))
        build_transport_ring_glow(gnode, f)
        nodes.append(gnode)
    return nodes, name


# ---------------------------------------------------------------- validation

def material_whitelist(faction):
    path = GAME_DATA / "StreamingAssets" / "Modding" / "Blueprints.zip"
    if not path.exists():
        return None
    names = set()
    with zipfile.ZipFile(path) as archive:
        for collection in ("Common", faction):
            entry = f"MaterialCollections/MaterialCollection.{collection}.blueprint.json"
            data = json.loads(archive.read(entry))
            for mat in data["MaterialCollectionSpec"]["Materials"]:
                names.add(mat.split("/")[-1])
    return names


def validate(blob, name, faction, required_nodes, required_anim):
    assert blob[0] == 0x78 and blob[1] == 0x9C, f"{name}: missing zlib header"
    model = tm.parse_model(zlib.decompress(blob))
    nodes = model["nodes"]
    names = [n["name"] for n in nodes]
    for req in required_nodes:
        assert req in names, f"{name}: missing required node {req}"
    whitelist = material_whitelist(faction)
    total_verts = total_tris = total_anims = 0
    found_anims = set()
    for node in nodes:
        assert -1 <= node["parent"] < len(nodes), f"{name}: bad parent"
        vc = node["vc"]
        props = node["props"]
        if vc > 0:
            for key, dim in (("position", 3), ("normal", 3), ("tangent", 4), ("color", 4), ("uv0", 2)):
                assert key in props, f"{name}/{node['name']}: missing {key}"
                data = props[key]["data"]
                assert len(data) == vc * dim, f"{name}/{node['name']}: {key} len"
                assert all(math.isfinite(v) for v in data), f"{name}/{node['name']}: non-finite {key}"
            uvs = props["uv0"]["data"]
            assert all(0.0 <= v <= 1.0 for v in uvs), f"{name}/{node['name']}: uv out of [0,1]"
            nrms = props["normal"]["data"]
            for i in range(0, len(nrms), 3):
                ln = math.sqrt(nrms[i] ** 2 + nrms[i + 1] ** 2 + nrms[i + 2] ** 2)
                assert abs(ln - 1.0) < 1e-3, f"{name}/{node['name']}: non-unit normal {ln}"
        for mesh in node["meshes"]:
            mat = mesh["material"]
            assert mat, f"{name}/{node['name']}: empty material"
            if whitelist is not None:
                assert mat in whitelist, f"{name}/{node['name']}: material {mat!r} not in {faction} whitelist"
            idxs = mesh["indices"]
            assert len(idxs) % 3 == 0, f"{name}/{node['name']}: non-triangle index count"
            assert all(0 <= i < vc for i in idxs), f"{name}/{node['name']}: index out of range"
            total_tris += len(idxs) // 3
        for field, raw in node["anims"]:
            if field == 10:
                total_anims += 1
                parts = {f: v for f, _, v in tm.fields(raw)}
                found_anims.add(parts[1].decode())
                frames = sum(1 for f, wt, _ in tm.fields(raw) if f == 3 and wt == 2)
                assert frames > 0, f"{name}/{node['name']}: animation without frames"
        total_verts += vc
    assert required_anim in found_anims, f"{name}: missing animation {required_anim!r}"
    rpos = nodes[0]["props"]["position"]["data"]
    xs, ys, zs = rpos[0::3], rpos[1::3], rpos[2::3]
    assert min(xs) >= -0.01 and max(xs) <= 1.01, f"{name}: X bounds {min(xs):.3f}..{max(xs):.3f}"
    assert min(zs) >= -0.01 and max(zs) <= 1.01, f"{name}: Z bounds {min(zs):.3f}..{max(zs):.3f}"
    assert max(ys) <= 0.995, f"{name}: Y crown {max(ys):.3f} exceeds 0.995"
    print(f"  {name}: {len(nodes)} nodes, {total_verts} verts, {total_tris} tris, "
          f"bounds X[{min(xs):.3f},{max(xs):.3f}] Y[{min(ys):.3f},{max(ys):.3f}] "
          f"Z[{min(zs):.3f},{max(zs):.3f}], OK")


def main():
    for faction in FACTIONS:
        for builder, req_nodes, req_anim in (
                (build_teleporter, ("Horizon", "ShimmerA", "ShimmerB", "Splash", "Wave0", "Wave3"), "Spin"),
                (build_ring_platform_model, ("RouteRing", "TransportRings", "Ring0", "RingGlow0", "Ring4", "RingGlow4"), "Idle")):
            nodes1, name = builder(faction)
            blob1 = serialize(nodes1, name)
            nodes2, _ = builder(faction)
            blob2 = serialize(nodes2, name)
            assert blob1 == blob2, f"{name}: non-deterministic serialization"
            validate(blob1, name, faction, req_nodes, req_anim)
            out = MOD_ROOT / f"{name}.timbermesh"
            out.write_bytes(blob1)
            sha = hashlib.sha256(blob1).hexdigest()[:12]
            print(f"  wrote {out.name} ({len(blob1)} bytes, sha256:{sha})")


if __name__ == "__main__":
    main()
