#!/usr/bin/env python3
"""Builds the Deep Well models as timbermesh files through the shared codec.

Run from the mod root:

    python3 tools/build_model.py [--out DIR]

Plain Python, no Blender: every face is authored in game coordinates and
written by the codec at the repo root's tools/timbermesh.py, so a rebuild
is byte-stable.
"""

import argparse
import hashlib
import json
import math
import random
import sys
import zipfile
import zlib
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent
sys.path.insert(0, str(ROOT.parent / "tools"))
import timbermesh as tm  # noqa: E402

OUT_DEFAULT = ROOT / "Buildings" / "Water" / "DeepWell"
GAME_DATA = Path.home() / ".local/share/Steam/steamapps/common/Timberborn/Timberborn_Data"
BLUEPRINT = "Buildings/Water/DeepWell/DeepWell.{}.blueprint.json"
SEED = 20261125
MAX_TRIS = 2000
FPS, FRAMES = 24, 120
STROKE = (24, 59, 72, 107)  # frames: lowering starts, bottom reached, raising starts, top reached

# ---------------------------------------------------------------- dimensions
# blocks, centered on the footprint: x right, y up, z back, the front is -z
HALF = 1.5                 # footprint half-width
PLINTH_TOP = 0.04          # flagstone base; also the sitting spot's height
PLINTH_JOINT = 0.014       # joint between flagstones; the bed shows through it
PLINTH_BEVEL, PLINTH_DROP = 0.022, 0.014   # a flagstone's top edge: the bevel's run, and its fall to a foot under the bed
STEP_X = 0.40                # threshold stone half-width; the threshold is a 2*STEP_X square, one herringbone plank long
PLINTH_LAYOUT = "herringbone"   # flagstone pattern: bond, grid, ashlar, modular, rings, herringbone, border
DRUM_R_IN = 0.67           # the mouth; the liquid disc is DeepWellPump's
DRUM_R_BACK = 0.89         # dark backing close behind the flush stones, occludes the chamfer grooves
BLOCK_R_IN, BLOCK_R_OUT = 0.845, 0.925
BLOCK_CHAMFER = 0.022
COURSES, DRUM_H = 3, 0.65
COURSE_H = DRUM_H / COURSES
RIM_R_IN, RIM_R_OUT = 0.60, 1.08   # capstones overhang the mouth and hide the disc edge
RIM_SLABS = 16
CASING_R_OUT, CASING_R_IN = 0.46, 0.35
CASING_TOP = PLINTH_TOP + 0.01   # casing node origin, tucked under the mouth floor; the pump scales the tube
POST_XY, POST_R = 0.64, 0.105
POST_BOTTOM, POST_TOP = 0.715, 1.775
BEAM_R, BEAM_Y = 0.095, 1.855
TIE_HALF, PLATE_HALF = 0.78, 0.72
BRACE_LOW, BRACE_HIGH, BRACE_REACH = 1.375, 1.795, 0.46
EAVE_X, EAVE_Y, APEX_Y = 1.10, 1.825, 2.815   # shingle plane rides ~0.1 above the rafter tops
ROOF_Z, ROOF_STEPS, ROOF_STEP, ROOF_THICK = 1.10, 4, 0.045, 0.13
RIDGE_CAP_R, RIDGE_BOARD_T = 0.17, 0.035   # the apex cap's half-width, and the plank roof's board thickness
ROOF_LIFT = RIDGE_BOARD_T / 2              # lift the shingles so they bury the board ridge's base corners
RIDGE_R, RIDGE_HALF, RIDGE_Y = 0.06, 1.30, 2.635   # sits on the rafter junction, half its thickness proud
ROPE_TOP = RIDGE_Y - RIDGE_R - 0.01
ROPE_R = 0.024
BUCKET_H, BUCKET_BAIL = 0.28, 0.17
BUCKET_R = (0.125, 0.15)
BUCKET_REST = 1.535        # bail apex at rest
BUCKET_LOW = -0.05         # bail apex lowered: the bottom reaches half a tile below the base
TUB = (-0.56, -1.02)       # a bucket waiting on the plinth, left of the sitting spot
SLOT = (1.5, PLINTH_TOP, 0.35)  # game coordinates
SLOT_ROT = (0.0, 1.0, 0.0, 0.0)
OFFSET = (1.5, 0.0, 1.5)
RIM_BOTTOM = PLINTH_TOP + DRUM_H
RIM_TOP = RIM_BOTTOM + 0.125   # capstone thickness, so the rim follows the course count
SLOPE = (APEX_Y - EAVE_Y) / EAVE_X
SLOPE_LEN = math.hypot(EAVE_X, APEX_Y - EAVE_Y)
ROOF_THICK_V = ROOF_THICK / (EAVE_X / SLOPE_LEN)   # the roof slab's vertical depth
ROOF_U = 0.98 / (2 * ROOF_Z)                       # u runs once across the roof's length
ROOF_TOP = RIDGE_Y + RIDGE_R
ROPE_REST = ROPE_TOP - BUCKET_REST

# ---------------------------------------------------------------- materials
# each name is a MaterialCollection entry of the installed game
FACTIONS = {
    "Folktails": {
        "stone": "Plaster_White.Folktails", "wood": "BaseWood_Brown.Folktails",
        "accent": "BaseWood_Brown.Folktails", "stave": "BaseWood_LightBrown.Folktails",
        "roof": "ThatchedRoof.Folktails", "metal": "BaseMetal.Folktails",
        "rope": "ThatchedRoof.Folktails", "rope_uv": (0.500, 0.660),
        "stone_tint": (0.81, 0.84, 0.88), "plinth_tint": (0.64, 0.68, 0.74), "cap_tint": (0.60, 0.70, 0.62),
        "round_frame": True, "rubble": True,
        "blocks": 14,   # stones per course, uniform so every brick is the same size
        "block_tone": (0.80, 1.0, 0.05),   # a stone's tone: low, high, hue swing
        "bands": ((0.227, 0.312), (0.719, 0.805), (0.227, 0.312), (0.719, 0.805)),   # each roof row's cut edge: v below, v above
        "band_top": 0.0, "row_scale": 0.384, "row_tone": (1.0, 0.96, 1.0, 0.97),   # flat batten width, uv per block down a row, tone per row
    },
    "IronTeeth": {
        "stone": "Plaster_White.IronTeeth", "wood": "BaseWood_DarkBrown.IronTeeth",
        "accent": "BaseWood_Indigo.IronTeeth", "stave": "BaseWood_Grey.IronTeeth",
        "roof": "RoofPlanks.IronTeeth", "metal": "BaseMetal.IronTeeth",
        "rope": "BaseMetal.IronTeeth", "rope_uv": (0.625, 0.375),
        "stone_tint": (0.72, 0.78, 0.86), "plinth_tint": (0.64, 0.68, 0.74), "cap_tint": (0.60, 0.70, 0.62),
        "round_frame": False, "rubble": False,
        "blocks": 12, "block_tone": (0.86, 1.0, 0.02),
        "bands": ((0.245, 0.315), (0.495, 0.565), (0.745, 0.815), (0.0, 0.065)),
        "band_top": 0.03 * ROOF_U, "row_scale": ROOF_U, "row_tone": (1.0, 0.97, 1.0, 0.98),
    },
}

# ---------------------------------------------------------------- atlas regions
# measured on the extracted atlases
TEXEL = 0.5                # vanilla density: one uv unit spans two blocks
WOOD_PLAIN = (0.700, 0.010, 0.995, 0.240)
WOOD_TEXEL = (0.850, 0.120)
WOOD_LOG_END = (0.643, 0.175, 0.044)      # center u, center v, radius
WOOD_STAVE = ((0.0705, 0.0986), (0.1035, 0.1201), (0.1211, 0.1533), (0.1562, 0.1826),
              (0.2280, 0.2441), (0.2725, 0.2969), (0.3262, 0.3389), (0.4033, 0.4111))
WOOD_STAVE_V = (0.62, 0.92)
WOOD_GRAIN = ((0.030, 0.075), (0.120, 0.168), (0.195, 0.240), (0.262, 0.300), (0.330, 0.372), (0.398, 0.440))
WOOD_GRAIN_TILES = [(a, 0.560, b, 0.940) for a, b in WOOD_GRAIN]   # straight grain inside the dense quadrant, no plank outlines
METAL_PLAIN = (0.505, 0.255, 0.745, 0.495)
STONE_TEXEL = (0.5, 0.5)
STONE_ZONES = ((0.505, 0.745, 0.90, 0.985), (0.025, 0.745, 0.30, 0.872), (0.505, 0.625, 0.975, 0.72),
               (0.75, 0.195, 0.975, 0.305), (0.44, 0.195, 0.55, 0.305), (0.13, 0.315, 0.25, 0.43),
               (0.32, 0.315, 0.42, 0.43))   # plaster windows clear of most embedded pebbles
STONE_ALL = (0.02, 0.02, 0.98, 0.98)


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
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def unit(a):
    length = math.sqrt(dot(a, a))
    return mul(a, 1.0 / length) if length > 1e-12 else (0.0, 0.0, 0.0)


def lerp(a, b, t):
    return a + (b - a) * t


UP, DOWN = (0.0, 1.0, 0.0), (0.0, -1.0, 0.0)
X, Y, Z = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)


def polar(r, a, y=0.0):
    return (r * math.cos(a), y, r * math.sin(a))


def basis(d):
    """Right-handed (e1, e2) with e1 x e2 = d."""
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
        total = add(total, ((p[1] - q[1]) * (p[2] + q[2]), (p[2] - q[2]) * (p[0] + q[0]),
                            (p[0] - q[0]) * (p[1] + q[1])))
    return unit(total)


def triangulate(points, normal):
    """Ear clipping of a simple polygon; triangles wind along the normal."""
    e1, e2 = basis(normal)
    flat = [(dot(p, e1), dot(p, e2)) for p in points]
    area = sum(flat[i][0] * flat[(i + 1) % len(flat)][1] - flat[(i + 1) % len(flat)][0] * flat[i][1]
               for i in range(len(flat)))
    order = list(range(len(flat)))
    if area < 0:
        order.reverse()

    def turn(o, a, b):
        return (flat[a][0] - flat[o][0]) * (flat[b][1] - flat[o][1]) - \
               (flat[a][1] - flat[o][1]) * (flat[b][0] - flat[o][0])

    def inside(p, a, b, c):
        return turn(a, b, p) >= -1e-12 and turn(b, c, p) >= -1e-12 and turn(c, a, p) >= -1e-12

    tris = []
    while len(order) > 3:
        ear = None
        for k in range(len(order)):
            o, a, b = order[k - 1], order[k], order[(k + 1) % len(order)]
            if turn(o, a, b) <= 1e-12:
                continue
            others = [order[j] for j in range(len(order)) if j not in (k - 1, k, (k + 1) % len(order))]
            if not any(inside(p, o, a, b) for p in others):
                ear = k
                break
        if ear is None:
            raise ValueError("polygon does not triangulate")
        tris.append((order[ear - 1], order[ear], order[(ear + 1) % len(order)]))
        del order[ear]
    for k in range(1, len(order) - 1):
        tris.append((order[0], order[k], order[k + 1]))
    return tris


def tangent(points, uvs, normal):
    """Unit tangent orthogonal to the normal, plus the handedness sign of the uv mapping."""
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


# ---------------------------------------------------------------- uv mapping

def uv_fit(corners, rect, axis_u, axis_v):
    """Stretches the rect over the corners' extent along two axes."""
    pu = [dot(c, axis_u) for c in corners]
    pv = [dot(c, axis_v) for c in corners]
    su, sv = (max(pu) - min(pu)) or 1.0, (max(pv) - min(pv)) or 1.0
    return [(rect[0] + (p - min(pu)) / su * (rect[2] - rect[0]),
             rect[1] + (q - min(pv)) / sv * (rect[3] - rect[1])) for p, q in zip(pu, pv)]


def uv_cyl(corners, angles, radius, origin, scale=TEXEL):
    """u once around the wall, v up the wall; both stay inside the atlas."""
    height = max(c[1] for c in corners) - min(c[1] for c in corners)
    turn = min(2 * math.pi * radius * scale, 0.96 - origin[0])
    rise = min(scale, (0.96 - origin[1]) / max(height, 1e-6))
    return [(origin[0] + a / (2 * math.pi) * turn, origin[1] + (c[1] - corners[0][1]) * rise)
            for c, a in zip(corners, angles)]


def flat_rect(uv):
    return (uv[0], uv[1], uv[0], uv[1])


def const(uv):
    return lambda corners, angles, radius: [uv] * len(corners)


# ---------------------------------------------------------------- mesh node

class Node:
    """Faces grouped by material; normals are flat and a tone multiplies the albedo."""

    def __init__(self, name, rng, position=(0.0, 0.0, 0.0), rotation=(0.0, 0.0, 0.0, 1.0)):
        self.name = name
        self.rng = rng
        self.position = position
        self.rotation = rotation
        self.scale = (1.0, 1.0, 1.0)
        self.tint = (1.0, 1.0, 1.0)   # per-element vertex tint, multiplied into the material tint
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
        if dot(normal, out) < 0.0:
            pts.reverse()
            uvs.reverse()
            tones.reverse()
            normal = mul(normal, -1.0)
        verts, indices = self.parts.setdefault(material, [[], []])
        base = len(verts)
        tan = tangent(pts, uvs, normal)
        verts.extend((p, normal, u, (1.0, had(self.tint, t)) if isinstance(t, tuple) else (float(t), self.tint), tan)
                     for p, u, t in zip(pts, uvs, tones))
        for tri in triangulate(pts, normal):
            indices.extend(base + i for i in tri)

def prism(node, start, direction, radius, sides, material, rect, tone=1.0, tone_end=None,
          radius_end=None, caps=(), cap_style="flat", tiles=None, under=1.0):
    """A faceted prism from the ring at `start` along `direction`.

    tone..tone_end runs along the axis, `under` darkens downward faces, caps
    names the capped ends ("start", "end") as a log end or a flat cap.
    """
    axis = unit(direction)
    e1, e2 = basis(axis)
    radius_end = radius if radius_end is None else radius_end
    phase = math.pi / sides

    def ring(r):
        return [add(add(start, mul(e1, r * math.cos(2 * math.pi * k / sides + phase))),
                    mul(e2, r * math.sin(2 * math.pi * k / sides + phase))) for k in range(sides)]

    ring_a, ring_far = ring(radius), add(start, direction)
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
        cap_ring, origin, cap_radius = (ring_b, ring_far, radius_end) if at_end else (ring_a, start, radius)
        local = [(dot(sub(p, origin), e1), dot(sub(p, origin), e2)) for p in cap_ring]
        if cap_style == "log":
            cu, cv, cr = WOOD_LOG_END
            uv = [(cu + p[0] * cr / cap_radius, cv + p[1] * cr / cap_radius) for p in local]
        else:
            uv = [(rect[0] + (0.5 + p[0] / (2 * cap_radius)) * (rect[2] - rect[0]),
                   rect[1] + (0.5 + p[1] / (2 * cap_radius)) * (rect[3] - rect[1])) for p in local]
        node.face(cap_ring, material, uv, tone_end if at_end else tone, out=mul(axis, 1.0 if at_end else -1.0))


def beam(node, a, b, thin, half_thin, half_wide, material, rect, tone=1.0, under=1.0, caps=False, tiles=None):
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
    for corners, out in ((high, d), (low, mul(d, -1.0))):
        if caps:
            node.face(corners, material, uv_fit(corners, rect, e_thin, e_wide), tone * 0.9, out=out)


def sweep(node, points, radius, material, uv, tone=1.0):
    """A triangular tube along a polyline: the bucket's bail."""
    for a, b in zip(points, points[1:]):
        e1, e2 = basis(sub(b, a))
        ring = [add(a, add(mul(e1, radius * math.cos(k * 2 * math.pi / 3 + 0.5)),
                           mul(e2, radius * math.sin(k * 2 * math.pi / 3 + 0.5)))) for k in range(3)]
        far = [add(p, sub(b, a)) for p in ring]
        for k in range(3):
            p, q = ring[k], ring[(k + 1) % 3]
            node.face([p, q, far[(k + 1) % 3], far[k]], material, uv, tone,
                      out=sub(add(p, q), add(a, b)))


def wall(node, top, bottom, radius, sides, material, uv, tone_top, tone_bottom, radius_top=None, inward=False):
    """A faceted wall between two heights; normals point away from the axis unless inward."""
    wall_at(node, 0.0, 0.0, top, bottom, radius, sides, material, uv, tone_top, tone_bottom,
            radius_top, inward)


def wall_at(node, x, z, top, bottom, radius, sides, material, uv, tone_top, tone_bottom,
            radius_top=None, inward=False):
    radius_top = radius if radius_top is None else radius_top
    for k in range(sides):
        a0, a1 = 2 * math.pi * k / sides, 2 * math.pi * (k + 1) / sides
        corners = [add(polar(radius, a0, bottom), (x, 0.0, z)), add(polar(radius, a1, bottom), (x, 0.0, z)),
                   add(polar(radius_top, a1, top), (x, 0.0, z)), add(polar(radius_top, a0, top), (x, 0.0, z))]
        out = polar(-1.0 if inward else 1.0, (a0 + a1) / 2)
        node.face(corners, material, uv(corners, (a0, a1, a1, a0), radius),
                  [tone_bottom, tone_bottom, tone_top, tone_top], out=out)


def annulus(node, y, r_out, r_in, sides, material, uv, tone, down=False):
    annulus_at(node, 0.0, 0.0, y, r_out, r_in, sides, material, uv, tone, down)


def annulus_at(node, x, z, y, r_out, r_in, sides, material, uv, tone, down=False):
    for k in range(sides):
        a0, a1 = 2 * math.pi * k / sides, 2 * math.pi * (k + 1) / sides
        corners = [add(polar(r, a, y), (x, 0.0, z)) for r, a in ((r_out, a0), (r_out, a1), (r_in, a1), (r_in, a0))]
        node.face(corners, material, uv(corners, (a0, a1, a1, a0), r_out), tone, out=DOWN if down else UP)


def disc(node, y, radius, sides, material, uv, tone, down=False):
    disc_at(node, 0.0, 0.0, y, radius, sides, material, uv, tone, down)


def disc_at(node, x, z, y, radius, sides, material, uv, tone, down=False):
    for k in range(sides):
        a0, a1 = 2 * math.pi * k / sides, 2 * math.pi * (k + 1) / sides
        corners = [(x, y, z), add(polar(radius, a1, y), (x, 0.0, z)), add(polar(radius, a0, y), (x, 0.0, z))]
        node.face(corners, material, uv(corners, ((a0 + a1) / 2, a1, a0), radius), tone,
                  out=DOWN if down else UP)


# ---------------------------------------------------------------- stone

def stone_window(node, corners, axes=(X, Y), scale=TEXEL, zones=STONE_ZONES):
    """A corner-to-uv map into a random plaster window sized for `corners`, set in a zone that holds it."""
    low = [min(dot(c, a) for c in corners) for a in axes]
    spans = [max(dot(c, a) for c in corners) - l for a, l in zip(axes, low)]
    s = min(scale, 0.96 / max(max(spans), 1e-6))
    rooms = [z for z in zones if spans[0] * s <= z[2] - z[0] and spans[1] * s <= z[3] - z[1]]
    zone = rooms[node.rng.randrange(len(rooms))] if rooms else STONE_ALL
    origin = [node.rng.uniform(zone[k], zone[k + 2] - span * s) for k, span in enumerate(spans)]
    return lambda cs: [(origin[0] + (dot(c, axes[0]) - low[0]) * s, origin[1] + (dot(c, axes[1]) - low[1]) * s) for c in cs]


def drum_block(node, stone, angle, da, y_bottom, y_top, r_out, tone):
    """One stone: a beveled block on the drum face; neighbors meet flush and the chamfers cut the joint."""
    foot = r_out - BLOCK_CHAMFER
    ca = BLOCK_CHAMFER / r_out
    cy = BLOCK_CHAMFER
    aL, aR = angle - da, angle + da
    faL, faR = aL + ca, aR - ca
    y0, y1 = y_bottom + cy, y_top - cy
    wu, wv = 0.10, 0.14
    ou, ov = node.rng.uniform(0.02, 0.86), node.rng.uniform(0.02, 0.82)
    radial = (math.cos(angle), 0.0, math.sin(angle))
    tangential = (-math.sin(angle), 0.0, math.cos(angle))

    def Q(r, a, y):
        return (r * math.cos(a), y, r * math.sin(a))

    def uv(corners, angles):
        return [(ou + ((a - angle) / da + 1) * 0.5 * wu,
                 ov + (c[1] - y_bottom) / (y_top - y_bottom) * wv)
                for c, a in zip(corners, angles)]

    face = [Q(r_out, faL, y0), Q(r_out, faR, y0), Q(r_out, faR, y1), Q(r_out, faL, y1)]
    node.face(face, stone, uv(face, [faL, faR, faR, faL]),
              [mul(tone, 0.95), mul(tone, 0.95), tone, tone], out=radial)
    for corners, angles, out, shade in (
            ([Q(foot, aL, y_bottom), Q(foot, aR, y_bottom), Q(r_out, faR, y0), Q(r_out, faL, y0)],
             [aL, aR, faR, faL], add(radial, DOWN), 0.72),
            ([Q(r_out, faL, y1), Q(r_out, faR, y1), Q(foot, aR, y_top), Q(foot, aL, y_top)],
             [faL, faR, aR, aL], add(radial, UP), 1.04),
            ([Q(foot, aL, y_top), Q(foot, aL, y_bottom), Q(r_out, faL, y0), Q(r_out, faL, y1)],
             [aL, aL, faL, faL], sub(radial, tangential), 0.9),
            ([Q(r_out, faR, y0), Q(foot, aR, y_bottom), Q(foot, aR, y_top), Q(r_out, faR, y1)],
             [faR, aR, aR, faR], add(radial, tangential), 0.9)):
        node.face(corners, stone, uv(corners, angles), mul(tone, shade), out=out)


def rim_slab(node, stone, a0, a1, r_out, tone, lift):
    """A capstone wedge with a chamfered outer edge."""
    c = 0.03
    y0, y1 = RIM_BOTTOM, RIM_TOP + lift

    def P(r, a, y):
        return polar(r, a, y)

    radial = polar(1.0, (a0 + a1) / 2)
    top = [P(RIM_R_IN, a0, y1), P(RIM_R_IN, a1, y1), P(r_out - c, a1, y1), P(r_out - c, a0, y1)]
    node.face(top, stone, stone_window(node, top, (X, Z), 0.45)(top), tone, out=UP)
    chamfer = [P(r_out - c, a0, y1), P(r_out - c, a1, y1), P(r_out, a1, y1 - c), P(r_out, a0, y1 - c)]
    node.face(chamfer, stone, stone_window(node, chamfer)(chamfer), tone, out=add(radial, UP))
    outer = [P(r_out, a0, y0), P(r_out, a1, y0), P(r_out, a1, y1 - c), P(r_out, a0, y1 - c)]
    node.face(outer, stone, stone_window(node, outer)(outer), mul(tone, 0.9), out=radial)
    inner = [P(RIM_R_IN, a1, y0), P(RIM_R_IN, a0, y0), P(RIM_R_IN, a0, y1), P(RIM_R_IN, a1, y1)]
    node.face(inner, stone, stone_window(node, inner)(inner), mul(tone, 0.55), out=mul(radial, -1.0))
    bottom = [P(RIM_R_IN, a1, y0), P(r_out, a1, y0), P(r_out, a0, y0), P(RIM_R_IN, a0, y0)]
    node.face(bottom, stone, stone_window(node, bottom, (X, Z))(bottom), mul(tone, 0.45), out=DOWN)
    for a, other in ((a0, a1), (a1, a0)):
        corners = [P(RIM_R_IN, a, y0), P(r_out, a, y0), P(r_out, a, y1 - c),
                   P(r_out - c, a, y1), P(RIM_R_IN, a, y1)]
        node.face(corners, stone, stone_window(node, corners)(corners), mul(tone, 0.82),
                  out=sub(polar(1.0, a), polar(1.0, other)))


# ---------------------------------------------------------------- parts

def build_plinth(node, f):
    """The flagstone base and the threshold stone at the front; returns the index range of the flagstone vertices."""
    stone, rng = f["stone"], node.rng
    node.tint = f["plinth_tint"]
    bed, edge = PLINTH_TOP - 0.008, PLINTH_TOP - PLINTH_DROP
    for corners in (
            [(-HALF, bed, -HALF), (HALF, bed, -HALF), (HALF, bed, 0.3), (-HALF, bed, 0.3)],
            [(-HALF, bed, 0.3), (HALF, bed, 0.3), (HALF, bed, HALF), (-HALF, bed, HALF)],
            [(-HALF, bed, -0.3), (-0.3, bed, -0.3), (-0.3, bed, 0.3), (-HALF, bed, 0.3)],
            [(0.3, bed, -0.3), (HALF, bed, -0.3), (HALF, bed, 0.3), (0.3, bed, 0.3)]):
        node.face(corners, stone, STONE_TEXEL, 0.40, out=UP)
    for corners, out, axes, tone in (
            ([(-HALF, 0.0, -HALF), (HALF, 0.0, -HALF), (HALF, edge, -HALF), (-HALF, edge, -HALF)],
             (0.0, -0.2, -1.0), (X, Y), 0.76),
            ([(-HALF, 0.0, HALF), (HALF, 0.0, HALF), (HALF, edge, HALF), (-HALF, edge, HALF)],
             (0.0, -0.2, 1.0), (X, Y), 0.66),
            ([(-HALF, 0.0, -HALF), (-HALF, 0.0, HALF), (-HALF, edge, HALF), (-HALF, edge, -HALF)],
             (-1.0, -0.2, 0.0), (Z, Y), 0.71),
            ([(HALF, 0.0, -HALF), (HALF, 0.0, HALF), (HALF, edge, HALF), (HALF, edge, -HALF)],
             (1.0, -0.2, 0.0), (Z, Y), 0.71)):
        node.face(corners, stone, stone_window(node, corners, axes)(corners), tone, out=out)
    first_stone = len(node.parts[stone][0])

    def slab(xa, xb, za, zb, tone, scale=0.44, lift=0.0):
        """A cut flagstone: its flat top inside a bevel whose foot sits under the joint bed."""
        y0, y1 = edge, PLINTH_TOP + lift
        b = max(0.0, min(PLINTH_BEVEL, (xb - xa) / 2 - 1e-3, (zb - za) / 2 - 1e-3))
        low = [(xa, y0, za), (xb, y0, za), (xb, y0, zb), (xa, y0, zb)]
        high = [(xa + b, y1, za + b), (xb - b, y1, za + b), (xb - b, y1, zb - b), (xa + b, y1, zb - b)]
        uv = stone_window(node, low, (X, Z), scale)
        node.face(high, stone, uv(high), tone, out=UP)
        middle = ((xa + xb) / 2, (y0 + y1) / 2, (za + zb) / 2)
        for k in range(4):
            n = k + 1 if k < 3 else 0
            side = [low[k], high[k], high[n], low[n]]
            out = sub(mul(add(add(low[k], low[n]), add(high[k], high[n])), 0.25), middle)
            node.face(side, stone, uv(side), mul(tone, 0.9), out=out)

    def stone_tone():
        tone, hue = rng.uniform(0.70, 1.0), rng.uniform(-0.07, 0.07)
        return (tone * (1 + hue), tone, tone * (1 - hue))

    rows = (-HALF, -1.0, -0.5, 0.0, 0.5, 1.0, HALF)
    joint = PLINTH_JOINT / 2

    thx0, thx1, thz0, thz1 = -STEP_X + joint, STEP_X - joint, -HALF, -HALF + 2 * STEP_X - joint

    def cut_threshold(xa, xb, za, zb):
        """Trim a stone that meets the threshold along its long axis only, so it gets shorter, never thinner, and leave a joint at the cut."""
        cx0, cx1, cz1 = thx0 - joint, thx1 + joint, thz1 + joint
        if xa >= cx1 or xb <= cx0 or za >= cz1:
            return [(xa, xb, za, zb)]
        if xb - xa >= zb - za:   # long in x: cut the length, keep the z width
            return [p for p in ((xa, min(xb, cx0), za, zb) if xa < cx0 else None,
                                (max(xa, cx1), xb, za, zb) if xb > cx1 else None) if p]
        return [p for p in ((xa, xb, za, min(zb, thz0)) if za < thz0 else None,
                            (xa, xb, max(za, cz1), zb) if zb > cz1 else None) if p]

    def place(xa, xb, za, zb, tonefn=None, scale=0.44):
        for pxa, pxb, pza, pzb in cut_threshold(xa, xb, za, zb):
            if pxb - pxa > 0.0 and pzb - pza > 0.0:
                slab(pxa, pxb, pza, pzb, (tonefn or stone_tone)(), scale)

    def border_tone():
        t = rng.uniform(0.60, 0.76)
        return (t * 0.90, t * 0.96, t * 1.08)

    def frame(o, i, tonefn=None, scale=0.44):
        """A square ring of stones between the outer half-size `o` and the inner `i`."""
        for za, zb in ((i, o), (-o, -i)):
            seg = max(2, round(2 * o / 0.6))
            for s in range(seg):
                place(-o + 2 * o * s / seg + joint, -o + 2 * o * (s + 1) / seg - joint, za + joint, zb - joint, tonefn, scale)
        for xa, xb in ((i, o), (-o, -i)):
            seg = max(2, round(2 * i / 0.6))
            for s in range(seg):
                place(xa + joint, xb - joint, -i + 2 * i * s / seg + joint, -i + 2 * i * (s + 1) / seg - joint, tonefn, scale)

    if PLINTH_LAYOUT == "grid":
        marks = [-HALF + 2 * HALF * i / 6 for i in range(7)]
        for r in range(6):
            for c in range(6):
                place(marks[c] + joint, marks[c + 1] - joint, marks[r] + joint, marks[r + 1] - joint)
    elif PLINTH_LAYOUT == "ashlar":
        marks = [-HALF, -0.5, 0.5, HALF]
        for r in range(3):
            for c in range(3):
                place(marks[c] + joint, marks[c + 1] - joint, marks[r] + joint, marks[r + 1] - joint, scale=0.30)
    elif PLINTH_LAYOUT == "modular":
        # rows of varied height, each a running bond of varied-length stones
        z = -HALF
        while z < HALF - 1e-6:
            zb = min(HALF, z + rng.uniform(0.34, 0.62))
            if HALF - zb < 0.34:
                zb = HALF
            x = -HALF
            while x < HALF - 1e-6:
                xb = min(HALF, x + rng.uniform(0.42, 0.95))
                if HALF - xb < 0.42:
                    xb = HALF
                place(x + joint, xb - joint, z + joint, zb - joint)
                x = xb
            z = zb
    elif PLINTH_LAYOUT == "rings":
        frame(HALF, HALF - 0.5)
        frame(HALF - 0.5, HALF - 1.0)
        for r in range(2):
            for c in range(2):
                place(-0.5 + c * 0.5 + joint, -0.5 + (c + 1) * 0.5 - joint,
                      -0.5 + r * 0.5 + joint, -0.5 + (r + 1) * 0.5 - joint)
    elif PLINTH_LAYOUT == "herringbone":
        W = STEP_X
        xp, zp = W, (-HALF) % W   # phase the lattice so the threshold edges land on plank boundaries
        for m in range(-10, 11):
            for n in range(-10, 11):
                ux, uy = -2 * m - n, -2 * m + n
                for x0, y0, cw, ch in ((ux, uy, 2, 1), (ux - 2, uy, 1, 2)):
                    xa, xb = max(-HALF, x0 * W + xp), min(HALF, (x0 + cw) * W + xp)
                    za, zb = max(-HALF, y0 * W + zp), min(HALF, (y0 + ch) * W + zp)
                    if xb - xa > 0.02 and zb - za > 0.02:
                        place(xa + joint, xb - joint, za + joint, zb - joint, scale=0.30)
    elif PLINTH_LAYOUT == "border":
        # a frame of small contrasting stones around large interior slabs
        frame(HALF, HALF - 0.46, border_tone, 0.22)
        i = HALF - 0.46
        for r in range(2):
            for c in range(2):
                place(-i + i * c + joint, -i + i * (c + 1) - joint,
                      -i + i * r + joint, -i + i * (r + 1) - joint, scale=0.30)
    else:
        # a running bond of half-block rows; the threshold takes the middle of the two front rows
        for r in range(len(rows) - 1):
            za, zb = rows[r] + joint, rows[r + 1] - joint
            runs = (((-HALF, -STEP_X), (STEP_X, HALF)) if r <= 1 else ((-HALF, HALF),))
            for xa, xb in runs:
                count = 2 if r <= 1 else (5 if r % 2 == 0 else 4)
                marks = [(0.48 if r % 2 == 0 else 0.36)] if count == 2 else [i / count for i in range(1, count)]
                cuts = sorted([xa] + [xa + (xb - xa) * m + rng.uniform(-0.05, 0.05) for m in marks] + [xb])
                for i in range(len(cuts) - 1):
                    u0, u1 = cuts[i] + (joint if i else 0.0), cuts[i + 1] - (joint if i < len(cuts) - 2 else 0.0)
                    slab(u0, u1, za, zb, stone_tone())
    slab(-STEP_X + joint, STEP_X - joint, -HALF, -HALF + 2 * STEP_X - joint, (1.0, 0.99, 0.965), 0.24)
    node.tint = (1.0, 1.0, 1.0)
    return first_stone, len(node.parts[stone][0])


def build_casing(node, f):
    """Unit-length casing tube, node origin at the top; the pump scales it to the shaft depth."""
    stone = f["stone"]
    faces = lambda corners, angles, radius: uv_cyl(corners, angles, radius, (0.31, 0.52))
    wall(node, 0.0, -1.0, CASING_R_OUT, 16, stone, faces, 0.72, 0.45)
    wall(node, 0.0, -0.84, CASING_R_IN, 16, stone, faces, 0.02, 0.03, inward=True)
    annulus(node, -1.0, CASING_R_OUT, CASING_R_IN, 16, stone, const(STONE_TEXEL), 0.34, down=True)
    disc(node, -0.84, CASING_R_IN, 16, stone, const(STONE_TEXEL), 0.02)


def build_drum(node, f):
    """The mouth, its dark walls and floor, three courses of stone, and the capstones."""
    stone, rng = f["stone"], node.rng
    faces = lambda corners, angles, radius: uv_cyl(corners, angles, radius, (0.41, 0.21))
    base = PLINTH_TOP
    wall(node, RIM_BOTTOM, base, DRUM_R_BACK, 16, stone, const(STONE_TEXEL), 0.34, 0.28)
    wall(node, RIM_BOTTOM, base + 0.03, DRUM_R_IN, 16, stone, faces, 0.66, 0.26, inward=True)
    # the plinth in the middle of the drum is black, so the center reads as a hole
    disc(node, base + 0.03, DRUM_R_IN, 16, stone, const(STONE_TEXEL), 0.02)
    rubble = f["rubble"]
    low, high, hue = f["block_tone"]
    count = f["blocks"]
    span = 2 * math.pi / count
    base_angle = rng.uniform(0.0, span)
    for course in range(COURSES):
        y0 = base + course * COURSE_H
        y1 = base + (course + 1) * COURSE_H
        angle = base_angle + (span / 2 if course % 2 else 0.0)   # running bond: odd courses shift half a brick
        for _ in range(count):
            tone, h = rng.uniform(low, high), rng.uniform(-hue, hue)
            drum_block(node, stone, angle + span / 2, span / 2, y0, y1, BLOCK_R_OUT,
                       (tone * (1 + h), tone, tone * (1 - h)))
            angle += span
    angle = -math.pi / 2 - math.pi / RIM_SLABS   # a slab faces the front, so each post stands mid-slab
    node.tint = f["cap_tint"]
    for _ in range(RIM_SLABS):
        span = 2 * math.pi / RIM_SLABS
        gap = (0.011 if rubble else 0.007) / RIM_R_OUT
        r_out = RIM_R_OUT + (rng.uniform(-0.012, 0.012) if rubble else 0.0)
        lift = rng.uniform(-0.003, 0.003) if rubble else 0.0
        tone, h = rng.uniform(0.95, 1.0), rng.uniform(-0.02, 0.02)
        rim_slab(node, stone, angle + gap, angle + span - gap, r_out, (tone * (1 + h), tone, tone * (1 - h)), lift)
        angle += span
    node.tint = (1.0, 1.0, 1.0)


MOSS_H, MOSS_REACH = 0.14, 0.16   # how far up the drum the moss reaches, and how far past the rim's edge on the flagstones


def apply_moss(node, f, flagstones):
    """Green at the foot of the drum only, in clumps that run on over the flagstones round its base."""
    verts = node.parts[f["stone"]][0]
    rng = node.rng
    waves = [(k, rng.uniform(0.0, 2 * math.pi)) for k in (3, 5, 8)]

    def clump(a):
        v = 0.55 + sum(w * math.sin(k * a + p) for (k, p), w in zip(waves, (0.45, 0.3, 0.2)))
        return max(0.0, min(1.0, v - 0.45)) ** 2

    for i in range(flagstones[0], len(verts)):
        p, n, u, (t, vt), tw = verts[i]
        reach = math.hypot(p[0], p[2])
        if i < flagstones[1]:   # a flagstone: moss only in a skirt past the rim's edge
            k = 0.75 * clump(math.atan2(p[2], p[0])) * max(0.0, 1.0 - (reach - RIM_R_OUT) / MOSS_REACH) ** 2.4
        elif PLINTH_TOP <= p[1] <= PLINTH_TOP + MOSS_H:
            k = (1.0 - (p[1] - PLINTH_TOP) / MOSS_H) ** 1.3 * clump(math.atan2(p[2], p[0]))
        else:
            continue
        if k <= 0.02:
            continue
        k = min(k, 0.85)
        moss = (1.0 - 0.38 * k, 1.0 - 0.2 * k, 1.0 - 0.44 * k)
        verts[i] = (p, n, u, (t, had(vt, moss)), tw)


def build_frame(node, f):
    """Four posts, the beams on them, knee braces, two king-post trusses."""
    wood, accent = f["wood"], f["accent"]
    round_frame = f["round_frame"]
    caps = ("start", "end")
    cap_style = "log" if round_frame else "flat"
    half = POST_R * 0.92
    for px in (-POST_XY, POST_XY):
        for pz in (-POST_XY, POST_XY):
            if round_frame:
                prism(node, (px, POST_BOTTOM, pz), (0.0, POST_TOP - POST_BOTTOM, 0.0), POST_R, 8,
                      wood, WOOD_GRAIN_TILES[0], tone=0.98, tone_end=0.86, tiles=WOOD_GRAIN_TILES)
            else:
                beam(node, (px, POST_BOTTOM, pz), (px, POST_TOP, pz), X, half, half, wood, WOOD_GRAIN_TILES[0],
                     0.94, tiles=WOOD_GRAIN_TILES)
    for pz in (-POST_XY, POST_XY):
        if round_frame:
            prism(node, (-TIE_HALF, BEAM_Y, pz), (2 * TIE_HALF, 0.0, 0.0), BEAM_R, 8, wood, WOOD_GRAIN_TILES[0],
                  tone=0.95, caps=caps, cap_style=cap_style, under=0.55, tiles=WOOD_GRAIN_TILES)
        else:
            beam(node, (-TIE_HALF, BEAM_Y, pz), (TIE_HALF, BEAM_Y, pz), Z, BEAM_R, BEAM_R, wood, WOOD_GRAIN_TILES[0],
                 0.92, under=0.5, caps=True, tiles=WOOD_GRAIN_TILES)
    for px in (-POST_XY, POST_XY):
        if round_frame:
            prism(node, (px, BEAM_Y, -PLATE_HALF), (0.0, 0.0, 2 * PLATE_HALF), BEAM_R, 8, wood, WOOD_GRAIN_TILES[0],
                  tone=0.93, caps=caps, cap_style=cap_style, under=0.55, tiles=WOOD_GRAIN_TILES)
        else:
            beam(node, (px, BEAM_Y, -PLATE_HALF), (px, BEAM_Y, PLATE_HALF), X, BEAM_R, BEAM_R, wood,
                 WOOD_GRAIN_TILES[0], 0.92, under=0.5, caps=True, tiles=WOOD_GRAIN_TILES)
    brace = wood if round_frame else accent
    for px in (-POST_XY, POST_XY):
        for pz in (-POST_XY, POST_XY):
            sx, sz = (1.0 if px > 0 else -1.0), (1.0 if pz > 0 else -1.0)
            beam(node, (px - sx * 0.06, BRACE_LOW, pz), (px - sx * BRACE_REACH, BRACE_HIGH, pz), Z,
                 0.04, 0.05, brace, WOOD_GRAIN_TILES[0], 0.98, under=0.6, tiles=WOOD_GRAIN_TILES)
            beam(node, (px, BRACE_LOW, pz - sz * 0.06), (px, BRACE_HIGH, pz - sz * BRACE_REACH), X,
                 0.04, 0.05, brace, WOOD_GRAIN_TILES[0], 0.98, under=0.6, tiles=WOOD_GRAIN_TILES)
    post_top = RIDGE_Y - RIDGE_R   # the ridge board lands directly on the king posts
    for pz in (-POST_XY, POST_XY):
        beam(node, (0.0, BEAM_Y, pz), (0.0, post_top, pz), Z, 0.055, 0.06, accent, WOOD_GRAIN_TILES[0], 1.0,
             under=0.6, tiles=WOOD_GRAIN_TILES)
        for sx in (-1.0, 1.0):     # the two rafters of the gable end, tops just under the shingle steps
            beam(node, (sx * 0.82, 1.755, pz), (0.0, 2.595, pz), Z, 0.05, 0.075, wood, WOOD_GRAIN_TILES[0], 1.0,
                 under=0.6, tiles=WOOD_GRAIN_TILES)


def build_roof(node, f):
    """Two slopes of four stepped rows: a riser is its course's cut edge, the gable ends show the thickness."""
    roof, bands, cap, scale = f["roof"], f["bands"], f["band_top"], f["row_scale"]
    strip, rise = SLOPE_LEN / ROOF_STEPS, ROOF_STEP * ROOF_U   # a row's length, and its riser's uv height
    for side in (1.0, -1.0):
        eave = (side * EAVE_X, EAVE_Y, 0.0)
        along = unit((-side * EAVE_X, APEX_Y - EAVE_Y, 0.0))      # eave to apex
        normal = unit((side * (APEX_Y - EAVE_Y), EAVE_X, 0.0))    # up and outward

        def P(t, o, z):
            return add(add(add(eave, mul(along, t)), mul(normal, o)), (0.0, ROOF_LIFT, z))

        def band(t0, t1, o0, o1, v0, v1, tone, out):
            """A strip across the roof from (t0, o0) to (t1, o1): v runs v0 to v1, u follows the ridge."""
            corners = [P(t0, o0, -ROOF_Z), P(t0, o0, ROOF_Z), P(t1, o1, ROOF_Z), P(t1, o1, -ROOF_Z)]
            node.face(corners, roof, [((p[2] + ROOF_Z) * ROOF_U, v) for p, v in zip(corners, (v0, v0, v1, v1))],
                      tone, out=out)

        for k in range(ROOF_STEPS):                # 0 is the row at the eave
            t0, t1 = k * strip, (k + 1) * strip    # t0 on the eave side, t1 toward the apex
            lift = (k - (ROOF_STEPS - 1)) * ROOF_STEP
            high, tone = bands[k][1], f["row_tone"][k]
            if k < ROOF_STEPS - 1:                 # the step up to the row above closes with that course's cut edge
                below, above = bands[k + 1]
                cut = below + (above - below - rise) / 2
                band(t1, t1, lift + ROOF_STEP, lift, cut + rise, cut, f["row_tone"][k + 1] * 0.85, mul(along, -1.0))
            if cap:                                # a batten's top, lying flat above its riser
                band(t0, t0 + cap / scale, lift, lift, high - cap, high, tone * 0.9, normal)
            band(t0 + cap / scale, t1, lift, lift, high, high + (strip - cap / scale) * scale, tone, normal)
        eave_o = -(ROOF_STEPS - 1) * ROOF_STEP     # the eave edge: hanging straw tips, or the planks' cut ends
        edge = bands[0][1] - cap
        band(0.0, 0.0, eave_o, -ROOF_THICK_V, edge, edge - (ROOF_THICK_V - eave_o) * scale, 0.8, mul(along, -1.0))
        under = [P(SLOPE_LEN, -ROOF_THICK_V, -ROOF_Z), P(SLOPE_LEN, -ROOF_THICK_V, ROOF_Z),
                 P(0.0, -ROOF_THICK_V, ROOF_Z), P(0.0, -ROOF_THICK_V, -ROOF_Z)]
        node.face(under, roof, [(0.02 + (p[2] + ROOF_Z) * ROOF_U / 2, 0.6) for p in under], 0.42,
                  out=mul(normal, -1.0))
        t_cut = -(eave[0] + normal[0] * (-ROOF_THICK_V)) / along[0]   # vertical end cut at the centerline
        section = [(t_cut, -ROOF_THICK_V), (0.0, -ROOF_THICK_V), (0.0, eave_o)]
        for k in range(ROOF_STEPS):
            lift = (k - (ROOF_STEPS - 1)) * ROOF_STEP
            section.append(((k + 1) * strip, lift))
            if k < ROOF_STEPS - 1:
                section.append(((k + 1) * strip, lift + ROOF_STEP))
        for z, out in ((-ROOF_Z, (0.0, 0.0, -1.0)), (ROOF_Z, (0.0, 0.0, 1.0))):
            corners = [P(t, o, z) for t, o in section]
            node.face(corners, roof, uv_fit(corners, (0.5, 0.5, 1.0, 1.0), along, normal), 0.82, out=out)


def build_ridge(node, f):
    """What caps the apex: a rolled thatch cap over a log, or a board ridge over a beam hidden in the roof."""
    wood, roof, tiles = f["wood"], f["roof"], WOOD_GRAIN_TILES
    half = RIDGE_HALF if f["round_frame"] else ROOF_Z - 0.05
    if f["round_frame"]:
        prism(node, (0.0, RIDGE_Y, -half), (0.0, 0.0, 2 * half), RIDGE_R, 8, wood, tiles[0], tone=0.95,
              caps=("start", "end"), cap_style="log", under=0.55, tiles=tiles)
    else:
        beam(node, (0.0, RIDGE_Y, -half), (0.0, RIDGE_Y, half), X, RIDGE_R, RIDGE_R, wood, tiles[0], 1.0,
             under=0.55, tiles=tiles)
    beam(node, (0.0, RIDGE_Y, -0.035), (0.0, RIDGE_Y, 0.035), X, RIDGE_R + 0.012, RIDGE_R + 0.012,
         f["rope"], flat_rect(f["rope_uv"]))
    r = RIDGE_CAP_R
    y0 = APEX_Y - SLOPE * r                      # the cap's feet rest on the two top rows
    z0, z1 = -(ROOF_Z + 0.01), ROOF_Z + 0.01
    if f["round_frame"]:
        section = ((-r, 0.0), (-0.707 * r, 0.672 * r), (0.0, 0.95 * r), (0.707 * r, 0.672 * r), (r, 0.0))
        run = [0.0]
        for (xa, ya), (xb, yb) in zip(section, section[1:]):
            run.append(run[-1] + math.hypot(xb - xa, yb - ya))
        high = f["bands"][-1][1]
        v = [high - 0.015 + run[min(i, 4 - i)] * f["row_scale"] for i in range(5)]
        for i in range(4):
            (xa, ya), (xb, yb) = section[i], section[i + 1]
            corners = [(xa, y0 + ya, z0), (xb, y0 + yb, z0), (xb, y0 + yb, z1), (xa, y0 + ya, z1)]
            node.face(corners, roof, [((p[2] - z0) * ROOF_U, vv) for p, vv in zip(corners, (v[i], v[i + 1], v[i + 1], v[i]))],
                      1.0, out=((xa + xb) / 2, (ya + yb) / 2 - 0.3 * r, 0.0))
        for z, out in ((z0, (0.0, 0.0, -1.0)), (z1, (0.0, 0.0, 1.0))):
            corners = [(x, y0 + y, z) for x, y in section]
            node.face(corners, roof, uv_fit(corners, (0.40, high + 0.02, 0.46, high + 0.12), X, Y), 0.85, out=out)


def build_bucket(node, f):
    """Staves, two iron bands and a bail; the node's origin is the bail apex."""
    stave, metal = f["stave"], f["metal"]
    r_bottom, r_top = BUCKET_R
    y_bottom, y_top = -BUCKET_BAIL - BUCKET_H, -BUCKET_BAIL
    thickness = 0.016
    tiles = [(u0, WOOD_STAVE_V[0], u1, WOOD_STAVE_V[1]) for u0, u1 in WOOD_STAVE]
    prism(node, (0.0, y_bottom, 0.0), (0.0, BUCKET_H, 0.0), r_bottom, 10, stave, WOOD_PLAIN,
          tone=0.9, tone_end=1.0, radius_end=r_top, tiles=tiles)
    annulus(node, y_top, r_top, r_top - thickness, 10, stave, const(WOOD_TEXEL), 1.0)
    wall(node, y_top, y_bottom + 0.02, r_bottom - thickness, 10, stave, const(WOOD_TEXEL),
         0.5, 0.2, radius_top=r_top - thickness, inward=True)
    disc(node, y_bottom + 0.02, r_bottom - thickness, 10, stave, const(WOOD_TEXEL), 0.15)
    disc(node, y_bottom, r_bottom, 10, stave, const(WOOD_TEXEL), 0.4, down=True)
    for y in (y_bottom + 0.055, y_top - 0.055):
        radius = lerp(r_bottom, r_top, (y - y_bottom) / BUCKET_H) + 0.008
        prism(node, (0.0, y - 0.015, 0.0), (0.0, 0.03, 0.0), radius, 10, metal, METAL_PLAIN, tone=0.62)
    points = [(-(r_top + 0.006) * math.cos(math.pi * k / 6), y_top + BUCKET_BAIL * math.sin(math.pi * k / 6), 0.0)
              for k in range(7)]
    sweep(node, points, 0.014, f["rope"], f["rope_uv"], 0.95)


def build_tub(node, f):
    """A spare bucket at rest on the plinth: the hanging one's twin, without a bail."""
    stave, metal = f["stave"], f["metal"]
    x, z = TUB
    r_bottom, r_top, height, thickness = 0.125, 0.155, 0.22, 0.016
    y0 = PLINTH_TOP - 0.004
    tiles = [(u0, WOOD_STAVE_V[0], u1, WOOD_STAVE_V[1]) for u0, u1 in WOOD_STAVE]
    prism(node, (x, y0, z), (0.0, height, 0.0), r_bottom, 8, stave, WOOD_PLAIN, tone=0.92, tone_end=1.0,
          radius_end=r_top, tiles=tiles)
    dark = const(WOOD_TEXEL)
    annulus_at(node, x, z, y0 + height, r_top, r_top - thickness, 8, stave, dark, 1.0)
    wall_at(node, x, z, y0 + height, y0 + 0.025, r_bottom - thickness, 8, stave, dark, 0.5, 0.2,
            radius_top=r_top - thickness, inward=True)
    disc_at(node, x, z, y0 + 0.025, r_bottom - thickness, 8, stave, dark, 0.15)
    y = y0 + height - 0.05
    prism(node, (x, y - 0.014, z), (0.0, 0.028, 0.0), lerp(r_bottom, r_top, (y - y0) / height) + 0.008, 8,
          metal, METAL_PLAIN, tone=0.62)


# ---------------------------------------------------------------- animation

def smooth(t):
    return t * t * (3.0 - 2.0 * t)


def depth(frame):
    """0 at rest, 1 at the bottom."""
    start, bottom, rise, top = STROKE
    if frame < start:
        return 0.0
    if frame < bottom:
        return smooth((frame - start) / (bottom - start))
    if frame < rise:
        return 1.0
    if frame < top:
        return 1.0 - smooth((frame - rise) / (top - rise))
    return 0.0


def animation(frames):
    body = tm.ld(1, b"Default") + tm.f32(2, float(FPS))
    for position, rotation, scale in frames:
        body += tm.ld(3, tm.vec3_msg(1, position) + tm.quat_msg(2, rotation) + tm.vec3_msg(3, scale))
    return [(10, body)]


def animate(bucket, rope):
    """One timeline drives both: the rope follows the bucket."""
    tracks = ([], [])
    for frame in range(FRAMES):
        y = lerp(BUCKET_REST, BUCKET_LOW, depth(frame))
        tracks[0].append(((OFFSET[0], y, OFFSET[2]), (0.0, 0.0, 0.0, 1.0), (1.0, 1.0, 1.0)))
        tracks[1].append(((OFFSET[0], ROPE_TOP, OFFSET[2]), (0.0, 0.0, 0.0, 1.0),
                          (1.0, (ROPE_TOP - y) / ROPE_REST, 1.0)))
    for node, frames in zip((bucket, rope), tracks):
        node.animation = animation(frames)


# ---------------------------------------------------------------- assembly

def build(faction):
    f = FACTIONS[faction]
    rng = random.Random(SEED)
    static = Node(f"DeepWell.{faction}", rng)
    flagstones = build_plinth(static, f)
    build_drum(static, f)
    apply_moss(static, f, flagstones)
    build_frame(static, f)
    build_roof(static, f)
    build_ridge(static, f)
    build_tub(static, f)
    x, z = OFFSET[0], OFFSET[2]
    slot = Node("#Slot#Entrance", rng, SLOT, SLOT_ROT)
    bucket = Node("#BucketAnimated", rng, (x, BUCKET_REST, z))
    rope = Node("#RopeAnimated", rng, (x, ROPE_TOP, z))
    casing = Node("#Casing", rng, (x, CASING_TOP, z))
    casing.scale = (1.0, 0.001, 1.0)   # collapsed until the pump measures the shaft
    build_bucket(bucket, f)
    prism(rope, (0.0, -ROPE_REST, 0.0), (0.0, ROPE_REST, 0.0), ROPE_R, 4, f["rope"], flat_rect(f["rope_uv"]))
    build_casing(casing, f)
    animate(bucket, rope)
    return [static, slot, bucket, rope, casing], f


def prop(dim, values):
    return {"type": 4, "dim": dim, "data": values}


def rounded(values, digits=5):
    return [round(v, digits) for v in values]


def serialize(nodes, f):
    model = []
    for index, node in enumerate(nodes):
        out = tm.empty_node(node.name, -1 if index == 0 else 0)
        out["pos"], out["rot"], out["scl"] = node.position, node.rotation, node.scale
        shift = OFFSET if index == 0 else (0.0, 0.0, 0.0)
        position, normal, tan, color, uv = [], [], [], [], []
        for material, (verts, indices) in node.parts.items():
            base = len(position) // 3
            tint = f["stone_tint"] if material == f["stone"] else (1.0, 1.0, 1.0)
            for p, n, u, (t, vt), (tg, w) in verts:
                position += rounded(add(p, shift))
                normal += rounded(n)
                tan += rounded(tg) + [w]
                color += rounded([c * t * v for c, v in zip(tint, vt)], 4) + [1.0]
                uv += rounded(u)
            out["meshes"].append({"material": material, "indices": [base + i for i in indices]})
        out["vc"] = len(position) // 3
        if position:
            out["props"] = {"position": prop(3, position), "normal": prop(3, normal),
                            "tangent": prop(4, tan), "color": prop(4, color), "uv0": prop(2, uv)}
        else:
            out["props"] = {"position": prop(3, []), "normal": prop(3, []), "tangent": prop(4, [])}
        out["anims"] = node.animation or []
        model.append(out)
    return tm.encode_model({"nodes": model})


def colliders():
    """Boxes that follow the silhouette, in the blueprint's frame."""
    x, z = OFFSET[0], OFFSET[2]
    return sorted(((x, PLINTH_TOP / 2, z, 2 * HALF, PLINTH_TOP, 2 * HALF),
                   (x, RIM_TOP / 2, z, 2 * RIM_R_OUT, RIM_TOP, 2 * RIM_R_OUT),
                   (x, (EAVE_Y + ROOF_TOP) / 2, z, 2 * EAVE_X, ROOF_TOP - EAVE_Y, 2 * ROOF_Z)))


# ---------------------------------------------------------------- validation

def material_whitelist(faction):
    """The names the game's MaterialRepository holds for this faction."""
    path = GAME_DATA / "StreamingAssets" / "Modding" / "Blueprints.zip"
    names = set()
    with zipfile.ZipFile(path) as archive:
        for collection in ("Common", faction):
            entry = f"MaterialCollections/MaterialCollection.{collection}.blueprint.json"
            spec = json.loads(archive.read(entry))["MaterialCollectionSpec"]
            names |= {m.rsplit("/", 1)[-1] for m in spec["Materials"]}
    return names


def frames_of(node):
    for number, raw in node["anims"]:
        if number == 10:
            return [{sub: tm.vec(item, 4) for sub, _, item in tm.fields(value)}
                    for field, _, value in tm.fields(raw) if field == 3]
    return []


def validate(path, faction):
    """Every rule the model must keep."""
    blob = path.read_bytes()
    assert blob[:2] == b"\x78\x9c", "missing zlib header"
    model = tm.parse_model(zlib.decompress(blob))
    names = [n["name"] for n in model["nodes"]]
    assert names == [f"DeepWell.{faction}", "#Slot#Entrance", "#BucketAnimated", "#RopeAnimated",
                     "#Casing"], names
    assert all(n["parent"] == 0 for n in model["nodes"][1:]), "every child hangs on the root"
    root, slot, bucket, rope, casing = model["nodes"]
    for node in model["nodes"]:
        rest = SLOT_ROT if node is slot else (0.0, 0.0, 0.0, 1.0)
        rest_scl = (1.0, 0.001, 1.0) if node is casing else (1.0, 1.0, 1.0)
        assert all(abs(a - b) < 1e-6 for a, b in zip(node["scl"], rest_scl)), f"{node['name']}: scale"
        assert all(abs(a - b) < 1e-6 for a, b in zip(node["rot"], rest)), f"{node['name']}: rest rotation"
    assert all(abs(a - b) < 1e-4 for a, b in zip(slot["pos"], SLOT)), f"slot at {slot['pos']}, expected {SLOT}"

    allowed = material_whitelist(faction)
    total, report, bounds = 0, {}, [math.inf] * 3 + [-math.inf] * 3
    for node in model["nodes"]:
        props = node["props"]
        count = node["vc"]
        if count == 0:
            assert node is slot and not node["meshes"], "an empty node that is not the slot"
            continue
        assert set(props) == {"position", "normal", "tangent", "color", "uv0"}, f"{node['name']}: {list(props)}"
        for name, p in props.items():
            assert len(p["data"]) == count * p["dim"] and p["type"] == 4, f"{node['name']}: {name} size"
            assert all(math.isfinite(v) for v in p["data"]), f"{node['name']}: NaN in {name}"
        assert all(0.0 <= v <= 1.0 for v in props["uv0"]["data"]), f"{node['name']}: uv outside the atlas"
        position, normal = props["position"]["data"], props["normal"]["data"]
        reach = 0.0
        for i in range(count):
            p = position[3 * i:3 * i + 3]
            n = normal[3 * i:3 * i + 3]
            assert abs(math.sqrt(sum(v * v for v in n)) - 1.0) < 1e-3, "normal length"
            reach = max(reach, math.hypot(p[0], p[2]))
            if node is root:
                bounds = [min(bounds[k], p[k]) for k in range(3)] + [max(bounds[3 + k], p[k]) for k in range(3)]
        if node is bucket:
            assert reach < CASING_R_IN - 0.02, f"the bucket ({reach:.3f}) does not fit the casing"
            assert abs(min(position[1::3]) + BUCKET_BAIL + BUCKET_H) < 1e-3, "bucket bottom"
        for mesh in node["meshes"]:
            assert mesh["material"] in allowed, f"{mesh['material']} is outside the {faction} material collections"
            idx = mesh["indices"]
            assert len(idx) % 3 == 0 and all(0 <= i < count for i in idx), "index range"
            for t in range(0, len(idx), 3):
                a, b, c = (position[3 * i:3 * i + 3] for i in idx[t:t + 3])
                e1, e2 = [b[k] - a[k] for k in range(3)], [c[k] - a[k] for k in range(3)]
                facing = (e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0])
                n = [sum(normal[3 * i + k] for i in idx[t:t + 3]) for k in range(3)]
                assert sum(facing[k] * n[k] for k in range(3)) > 1e-12, \
                    f"{node['name']}: a back face in {mesh['material']}"
            total += len(idx) // 3
            report[mesh["material"]] = report.get(mesh["material"], 0) + len(idx) // 3
    assert -0.02 <= bounds[0] and bounds[3] <= 3.02, f"x bounds {bounds[0]:.3f}..{bounds[3]:.3f}"
    assert -0.30 <= bounds[2] and bounds[5] <= 3.30, f"z bounds {bounds[2]:.3f}..{bounds[5]:.3f}"
    assert -0.01 <= bounds[1] and bounds[4] <= 3.8, f"y bounds {bounds[1]:.3f}..{bounds[4]:.3f}"
    casing_pos = casing["props"]["position"]["data"]
    casing_reach = max(math.hypot(casing_pos[i], casing_pos[i + 2]) for i in range(0, len(casing_pos), 3))
    assert abs(casing_reach - CASING_R_OUT) < 0.01, "casing radius"
    casing_y = casing_pos[1::3]
    assert abs(min(casing_y) + 1.0) < 1e-3 and abs(max(casing_y)) < 1e-3, "the casing tube is not unit length"
    assert total <= MAX_TRIS, f"{total} triangles over budget"

    # every frame: the rope ends on the bail apex
    tracks = [frames_of(n) for n in (bucket, rope)]
    assert all(len(t) == FRAMES for t in tracks), "animation length"
    for bf, rf in zip(*tracks):
        y = bf[1][1]
        assert abs(ROPE_TOP - ROPE_REST * rf[3][1] - y) < 2e-3, f"rope misses the bail apex at bucket y {y}"
    bottom = BUCKET_LOW - BUCKET_BAIL - BUCKET_H
    assert abs(tracks[0][STROKE[1]][1][1] - BUCKET_LOW) < 1e-4, "the bucket never reaches the bottom"
    assert abs(tracks[0][STROKE[3]][1][1] - BUCKET_REST) < 1e-4, "the bucket never returns to rest"
    assert abs(tracks[0][0][1][1] - bucket["pos"][1]) < 1e-4, "the node pose is not the rest pose"
    assert abs(tracks[1][0][3][1] - 1.0) < 1e-4, "first frame is not rest"
    assert abs(bottom + 0.5) < 2e-3, f"the lowered bottom sits at {bottom:.3f}, not half a tile down"

    # the blueprint carries this model and colliders that follow the silhouette
    blueprint = json.loads((ROOT / BLUEPRINT.format(faction)).read_text())
    finished = blueprint["Children"]["#Finished"]
    assert finished["TimbermeshSpec"]["Model"] == f"Buildings/Water/DeepWell/DeepWell.{faction}.Model"
    entrance = blueprint["BlockObjectSpec"]["Entrance"]
    assert (entrance["HasEntrance"], entrance["Coordinates"]["X"], entrance["Coordinates"]["Y"]) == (True, 1, -1)
    boxes = sorted((c["Center"]["X"], c["Center"]["Y"], c["Center"]["Z"], c["Size"]["X"], c["Size"]["Y"], c["Size"]["Z"])
                   for c in finished["CollidersSpec"]["BoxColliders"])
    expected = sorted(tuple(round(v, 3) for v in box) for box in colliders())
    same = len(boxes) == len(expected) and all(
        all(abs(a - b) < 1e-3 for a, b in zip(x, y)) for x, y in zip(boxes, expected))
    assert same, f"colliders {boxes} do not match the silhouette {expected}"
    return total, report, bounds


def main():
    global PLINTH_LAYOUT
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=OUT_DEFAULT)
    parser.add_argument("--plinth",
                        choices=("bond", "grid", "ashlar", "modular", "rings", "herringbone", "border"),
                        default=PLINTH_LAYOUT)
    args = parser.parse_args()
    PLINTH_LAYOUT = args.plinth
    args.out.mkdir(parents=True, exist_ok=True)
    for faction in FACTIONS:
        first = serialize(*build(faction))
        assert first == serialize(*build(faction)), "the build is not reproducible"
        path = args.out / f"DeepWell.{faction}.Model.timbermesh"
        path.write_bytes(zlib.compress(first, 6))
        total, report, bounds = validate(path, faction)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        print(f"  {path.name}: {total} tris, sha256 {digest}, bounds x {bounds[0]:.2f}..{bounds[3]:.2f} "
              f"y {bounds[1]:.2f}..{bounds[4]:.2f} z {bounds[2]:.2f}..{bounds[5]:.2f}")
        for material, tris in sorted(report.items(), key=lambda kv: -kv[1]):
            print(f"    {material}: {tris}")


if __name__ == "__main__":
    main()
