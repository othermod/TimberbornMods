#!/usr/bin/env python3
"""Builds the custom Compact Power Turbine .timbermesh models for both factions.

Run from the mod root:

    python3 tools/build_model.py [--out DIR]

Plain Python, no Blender: every face is authored in centered local coordinates
(x right, y up, z flow axis: -z inlet, +z outlet), shifted to game tile
coordinates (0..1) on serialization, and encoded through the shared
../tools/timbermesh.py codec with position, normal, tangent, vertex color,
and uv0 properties.

Architecture:
- Rear 1x1x1 (game z 0.0..1.0): strictly flush watertight dam bulkhead with
  beveled masonry courses, a stepped 16-stone keystone arch, flush corner piers,
  recessed top deck with flow arrow, side power-shaft flanges, and a flush
  back trash-rack inlet carrying a coaxial rear power-shaft coupling hub at
  (0.5, 0.5, 0.0). Houses the confined Stage 1 Kaplan runner inside the sealed
  penstock bore.
- Front (game z 1.0..2.0, cantilevered into the blueprint's reserved front
  cell): heavy bolted bulkhead flange leading into a solid, ribbed cast-iron
  pressure barrel (z 1.0..1.58) confining the Stage 2 Kaplan runner, followed
  by 4 open downstream exhaust ports (z 1.58..2.0) framed by swept diagonal
  stator struts converging onto the flush front coaxial power-shaft coupling
  hub at (0.5, 0.5, 2.0).
"""

import argparse
import hashlib
import json
import math
import os
import random
import sys
import zipfile
import zlib
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
MOD_ROOT = TOOLS.parent
sys.path.insert(0, str(MOD_ROOT.parent / "tools"))
import timbermesh as tm  # noqa: E402

GAME_DATA = Path(os.environ.get(
    "GAME_DATA",
    Path.home() / ".local/share/Steam/steamapps/common/Timberborn/Timberborn_Data",
))
OUT_DEFAULT = MOD_ROOT / "Buildings" / "Power" / "CompactPowerTurbine"
SEED = 20261203
OFFSET = (0.5, 0.0, 0.5)
MAX_TRIS = 5200

# ---------------------------------------------------------------- dimensions
# 1x1x1 dam bulkhead centered on x=0, z=0, y in [0, 1].
# -z (z=-0.5, game 0.0) is the flush upstream inlet with rear power hub;
# +z (z=+0.5..+1.5, game 1.0..2.0) is the cantilevered pressure barrel +
# downstream exhaust spider ending in a flush front power hub at z=+1.5 (game 2.0).
HALF = 0.500
PIER_W = 0.095               # flush corner piers & top/bottom coping width (exact 0..1 perimeter)
PANEL_INSET = 0.024          # recessed masonry bed depth behind flush perimeter
SIDE_RECESS = 0.052          # deep side mechanical alcove recess (braced gearbox pocket)
TOP_RECESS = 0.068           # deep top gearbox deck recess (strictly <= 1.000 at rim & hub)

BORE_CY = 0.500
BORE_R = 0.318               # hollow circular penstock bore radius
BORE_SEG = 16                # aligns vertices onto exact 45-degree corners
ARCH_R = 0.392               # 3D beveled keystone voussoir outer radius

# Front cantilevered pressure barrel + downstream exhaust (+z, local 0.50..1.50 -> game 1.00..2.00)
FLANGE_Z0 = HALF - PANEL_INSET
FLANGE_Z1 = HALF + 0.075     # thick bolted cast-iron bulkhead flange (game z=1.075)
FLANGE_R_OUT = 0.442         # stays cleanly inside 0.058..0.942 for stacking/neighbors
FLANGE_BOLTS = 8
FLANGE_BOLT_R = 0.402

BARREL_Z0 = FLANGE_Z1
BARREL_Z1 = HALF + 0.580     # solid confined cast-iron pressure barrel (game z=1.075..1.580)
BARREL_R_IN = 0.320          # tight wall around confined Stage 2 blades
BARREL_R_OUT = 0.392
BARREL_FLANGE_R = 0.422      # front rim collar on barrel exit

FRONT_HUB_Z = HALF + 1.000   # flush front power-shaft mating plane (game z=2.000)
FRONT_HUB_R = 0.135          # matches standard Timberborn power shaft collar diameter
BACK_HUB_R = 0.135           # matching rear power-shaft coupling hub at game z=0.000

# Back inlet assembly (-z, strictly flush inside z >= -0.500)
INLET_Z0 = -HALF + 0.002
INLET_Z1 = -HALF + 0.036
INLET_R_OUT = 0.376
GRATE_XS = (-0.21, -0.105, 0.0, 0.105, 0.21)
GRATE_W = 0.011
GRATE_Z0 = -HALF + 0.014
GRATE_Z1 = -HALF + 0.048

# Confined dual-stage Kaplan runner (#Rotor child node, centered at (0.5, 0.5, 0.5))
ROTOR_POS = (0.5, BORE_CY, 0.5)
SHAFT_Z0 = -HALF + 0.065     # couples cleanly into rear bearing hub
SHAFT_Z1 = HALF + 0.875      # couples cleanly into front bearing housing
SHAFT_R = 0.068
HUB_R = 0.114
BLADE_COUNT = 5
STAGE1_Z = -0.020            # Stage 1 confined inside Tile 1 sealed dam bore (game z=0.48)
STAGE2_Z = HALF + 0.365      # Stage 2 confined inside front pressure barrel near exit (game z=1.365)
BLADE_R0 = 0.104
BLADE_R1 = 0.298             # tight 12..15mm tip clearance inside BORE_R (0.318) & BARREL_R_IN (0.320)
EXHAUST_COLLAR_Z0 = BARREL_Z1 - 0.020   # fluted spinning drive collar visible in open exhaust bay!
EXHAUST_COLLAR_Z1 = HALF + 0.820

ANIM_FPS = 24.0
ANIM_FRAMES = 120            # 2 full revolutions in 5.0s -> exact w=+1 wrap
ANIM_TURNS = 2

# ---------------------------------------------------------------- atlas regions
# Measured on extracted game atlases (Plaster_D_White, BaseMetal_D1/D2, BaseWood_1K_D_*).
TEXEL = 0.5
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

WOOD_GRAIN = (
    (0.030, 0.075), (0.120, 0.168), (0.195, 0.240),
    (0.262, 0.300), (0.330, 0.372), (0.398, 0.440),
)
WOOD_GRAIN_TILES = [(a, 0.560, b, 0.940) for a, b in WOOD_GRAIN]

# ---------------------------------------------------------------- factions
# Shared dam-bulkhead + caged-nacelle architecture; faction craft in materials and trim.
FACTIONS = {
    "Folktails": {
        "stone": "Plaster_White.Folktails",
        "timber": "BaseWood_Brown.Folktails",
        "accent": "BaseWood_LightBrown.Folktails",
        "metal": "BaseMetal.Folktails",
        "stone_tint": (0.95, 0.90, 0.82),      # warm sandstone dam masonry
        "arch_tint": (0.86, 0.80, 0.71),       # sculpted arch voussoirs
        "pier_tint": (0.82, 0.77, 0.69),       # heavier cut-stone piers
        "damp_tint": (0.56, 0.64, 0.50),       # subtle mossy waterline near y=0
        "timber_tint": (1.16, 1.06, 0.94),     # warm structural timber tie-beams
        "metal_tint": (0.78, 0.75, 0.71),      # dark forged iron flange, cage, diffuser
        "trim_tint": (1.16, 0.96, 0.60),       # burnished brass bolts & accents
        "blade_tint": (1.28, 1.02, 0.58),      # gleaming bronze Kaplan blades
        "hub_tint": (1.14, 0.92, 0.56),
        "band_mat": "metal",
        "band_tint": (1.18, 0.96, 0.58),       # brass diffuser band & hub ring
        "arrow_tint": (1.24, 1.00, 0.58),
        "block_tone": (0.88, 1.02, 0.03),
    },
    "IronTeeth": {
        "stone": "Plaster_White.IronTeeth",
        "timber": "BaseWood_DarkBrown.IronTeeth",
        "accent": "BaseWood_Indigo.IronTeeth",
        "metal": "BaseMetal.IronTeeth",
        "stone_tint": (0.75, 0.79, 0.85),      # cool industrial dam concrete
        "arch_tint": (0.64, 0.70, 0.77),
        "pier_tint": (0.60, 0.65, 0.72),
        "damp_tint": (0.45, 0.50, 0.57),       # dark wet concrete base
        "timber_tint": (1.06, 1.04, 1.02),     # dark heavy beams
        "metal_tint": (0.70, 0.75, 0.82),      # heavy cast-iron flange, cage, diffuser
        "trim_tint": (1.06, 1.10, 1.16),       # bright steel bolts
        "blade_tint": (1.18, 1.22, 1.28),      # bright machined steel Kaplan blades
        "hub_tint": (1.04, 1.08, 1.14),
        "band_mat": "accent",
        "band_tint": (1.18, 1.20, 1.24),       # signature Iron Teeth indigo collar bands
        "arrow_tint": (1.14, 1.18, 1.24),
        "block_tone": (0.90, 1.02, 0.02),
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


X, Y, Z = (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)
UP, DOWN = Y, (0.0, -1.0, 0.0)
RIGHT, LEFT = X, (-1.0, 0.0, 0.0)
FWD, BACK = Z, (0.0, 0.0, -1.0)


def polar_xy(r, a, z=0.0, cy=BORE_CY):
    return (r * math.cos(a), cy + r * math.sin(a), z)


def square_ray_xy(half_s, a, z=0.0, cy=BORE_CY):
    ca, sa = math.cos(a), math.sin(a)
    scale = half_s / max(abs(ca), abs(sa))
    return (ca * scale, cy + sa * scale, z)


def basis(d):
    seed = Y if abs(d[1]) < 0.9 else X
    e1 = unit(cross(seed, d))
    return e1, unit(cross(d, e1))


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
        return turn(a, b, p) >= -1e-12 and turn(b, c, p) >= -1e-12 and turn(c, a, p) >= -1e-12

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


def wood_uv(corners, tile, axis_across, axis_along):
    return uv_fit(corners, tile, axis_across, axis_along)


def damp_color(base_rgb, damp_rgb, y, height=0.30):
    if y >= height:
        return base_rgb
    t = max(0.0, min(1.0, (height - y) / height))
    t = t * t * 0.68
    return lerp3(base_rgb, damp_rgb, t)


def mottle(rng, lo_hi_swing):
    lo, hi, swing = lo_hi_swing
    v = rng.uniform(lo, hi)
    return (
        v + rng.uniform(-swing, swing),
        v + rng.uniform(-swing, swing),
        v + rng.uniform(-swing, swing),
    )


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

    def box(self, x0, x1, y0, y1, z0, z1, material, uv_fn, shade=1.0, skip=()):
        faces = (
            ("-x", [(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)], LEFT, 0.86),
            ("+x", [(x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1)], RIGHT, 0.86),
            ("-y", [(x0, y0, z1), (x1, y0, z1), (x1, y0, z0), (x0, y0, z0)], DOWN, 0.60),
            ("+y", [(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)], UP, 1.04),
            ("-z", [(x1, y0, z0), (x0, y0, z0), (x0, y1, z0), (x1, y1, z0)], BACK, 0.90),
            ("+z", [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], FWD, 0.95),
        )
        for tag, pts, normal, fsh in faces:
            if tag in skip:
                continue
            tone = mul(shade, fsh) if isinstance(shade, tuple) else shade * fsh
            self.face(pts, material, uv_fn(tag, pts), tone, out=normal)


def wood_box_uv(tile, along_axis):
    def fn(tag, pts):
        if tag in ("-x", "+x"):
            return wood_uv(pts, tile, Z if along_axis == "y" else Y, Y if along_axis == "y" else Z)
        if tag in ("-y", "+y"):
            return wood_uv(pts, tile, X if along_axis == "z" else Z, Z if along_axis == "z" else X)
        return wood_uv(pts, tile, X if along_axis == "y" else Y, Y if along_axis == "y" else X)
    return fn


def metal_box_uv(rect=METAL_PLAIN):
    def fn(tag, pts):
        if tag in ("-x", "+x"):
            return uv_fit(pts, rect, Z, Y)
        if tag in ("-y", "+y"):
            return uv_fit(pts, rect, X, Z)
        return uv_fit(pts, rect, X, Y)
    return fn


def stone_box_uv(node):
    def fn(tag, pts):
        axes = (Z, Y) if tag in ("-x", "+x") else ((X, Z) if tag in ("-y", "+y") else (X, Y))
        return stone_window(node, pts, axes)(pts)
    return fn


def add_hex_bolt(node, cx, cy, z0, z1, r, angle_off, mat, tint, dir_sign=1.0):
    """Chunky 6-sided bolt head facing +Z (dir_sign=+1) or -Z (dir_sign=-1)."""
    node.tint = tint
    ring0 = [(cx + r * math.cos(angle_off + math.tau * s / 6),
              cy + r * math.sin(angle_off + math.tau * s / 6), z0) for s in range(6)]
    ring1 = [(cx + r * 0.84 * math.cos(angle_off + math.tau * s / 6),
              cy + r * 0.84 * math.sin(angle_off + math.tau * s / 6), z1) for s in range(6)]
    out_face = FWD if dir_sign > 0 else BACK
    node.face(ring1, mat, uv_fit(ring1, METAL_PLAIN, X, Y), 1.08, out=out_face)
    for s in range(6):
        sn = (s + 1) % 6
        sa_m = angle_off + math.tau * (s + 0.5) / 6
        out_s = (math.cos(sa_m), math.sin(sa_m), 0.15 * dir_sign)
        side = [ring0[s], ring0[sn], ring1[sn], ring1[s]]
        node.face(side, mat, uv_fit(side, METAL_PLAIN, X, Z), 0.82, out=out_s)


# ---------------------------------------------------------------- geometry builders

def build_dam_bulkhead_frame(node, f):
    """Heavy cut-stone & riveted-iron 1x1x1 dam piers (exact 0..1 perimeter for seamless stacking)."""
    stone = f["stone"]
    metal = f["metal"]
    timber = f["timber"]
    band_mat = f[f["band_mat"]]
    w = PIER_W
    h = HALF
    tiles = WOOD_GRAIN_TILES
    cap_h = 0.088
    mid_lo, mid_hi = 0.455, 0.545   # mid-height riveted cast-iron tension collar on every corner pier

    # 4 corner piers: cast-iron corner shoes/caps + mid-height iron clamp collars + cut-stone blocks
    for idx, (sx, sz) in enumerate(((-1, -1), (1, -1), (1, 1), (-1, 1))):
        x0, x1 = (-h, -h + w) if sx < 0 else (h - w, h)
        z0, z1 = (-h, -h + w) if sz < 0 else (h - w, h)

        # Bottom iron shoe (0 .. cap_h)
        node.tint = f["metal_tint"]
        node.box(x0, x1, 0.0, cap_h, z0, z1, metal, metal_box_uv(METAL_PLAIN), shade=0.84)

        # Lower cut-stone pier shaft (cap_h .. mid_lo) split into 2 courses
        for c in range(2):
            yc0 = lerp(cap_h, mid_lo, c / 2.0)
            yc1 = lerp(cap_h, mid_lo, (c + 1) / 2.0)
            base = had(f["pier_tint"], mottle(node.rng, f["block_tone"]))
            tone = damp_color(base, f["damp_tint"], 0.5 * (yc0 + yc1))
            node.tint = (1.0, 1.0, 1.0)
            node.box(x0, x1, yc0, yc1, z0, z1, stone, stone_box_uv(node),
                     shade=tone, skip=("-y", "+y"))

        # Mid-height riveted iron clamp collar tying side tension straps around the block
        node.tint = f["metal_tint"]
        node.box(x0, x1, mid_lo, mid_hi, z0, z1, metal, metal_box_uv(METAL_SLATS[idx % 4]),
                 shade=0.92, skip=("-y", "+y"))

        # Upper cut-stone pier shaft (mid_hi .. 1 - cap_h) split into 2 courses
        for c in range(2):
            yc0 = lerp(mid_hi, 1.0 - cap_h, c / 2.0)
            yc1 = lerp(mid_hi, 1.0 - cap_h, (c + 1) / 2.0)
            base = had(f["pier_tint"], mottle(node.rng, f["block_tone"]))
            node.tint = (1.0, 1.0, 1.0)
            node.box(x0, x1, yc0, yc1, z0, z1, stone, stone_box_uv(node),
                     shade=base, skip=("-y", "+y"))

        # Top iron corner cap (1 - cap_h .. 1.0)
        node.tint = f["metal_tint"]
        node.box(x0, x1, 1.0 - cap_h, 1.0, z0, z1, metal, metal_box_uv(METAL_PLAIN), shade=0.94)

    # Heavy horizontal tie-lintels (top & bottom, front & back) in faction timber + central iron keystone strap
    for idx, (sy, sz) in enumerate(((0, -1), (0, 1), (1, -1), (1, 1))):
        y0, y1 = (0.0, cap_h) if sy == 0 else (1.0 - cap_h, 1.0)
        z0, z1 = (-h, -h + w) if sz < 0 else (h - w, h)
        # Left & right timber lintel halves flanking a flush central cast-iron keystone block!
        kw = 0.088
        node.tint = f["timber_tint"]
        tile = tiles[idx % len(tiles)]
        node.box(-h + w, -kw, y0, y1, z0, z1, timber, wood_box_uv(tile, "x"),
                 shade=0.96, skip=("-x", "+x"))
        node.box(kw, h - w, y0, y1, z0, z1, timber, wood_box_uv(tiles[(idx + 1) % len(tiles)], "x"),
                 shade=0.96, skip=("-x", "+x"))
        # Central cast-iron keystone clamp flush at +/-0.500
        node.tint = f["metal_tint"]
        node.box(-kw, kw, y0, y1, z0, z1, metal, metal_box_uv(METAL_PLAIN),
                 shade=0.94, skip=("-x", "+x"))

    # Horizontal side coping beams along Z (top & bottom, left & right): stone coping + central iron clamp
    for idx, (sy, sx) in enumerate(((0, -1), (0, 1), (1, -1), (1, 1))):
        y0, y1 = (0.0, cap_h) if sy == 0 else (1.0 - cap_h, 1.0)
        x0, x1 = (-h, -h + w) if sx < 0 else (h - w, h)
        kw = 0.088
        base = had(f["pier_tint"], mottle(node.rng, f["block_tone"]))
        tone = damp_color(base, f["damp_tint"], 0.5 * (y0 + y1))
        node.tint = (1.0, 1.0, 1.0)
        node.box(x0, x1, y0, y1, -h + w, -kw, stone, stone_box_uv(node),
                 shade=tone, skip=("-z", "+z"))
        node.box(x0, x1, y0, y1, kw, h - w, stone, stone_box_uv(node),
                 shade=tone, skip=("-z", "+z"))
        node.tint = f["metal_tint"]
        node.box(x0, x1, y0, y1, -kw, kw, metal, metal_box_uv(METAL_PLAIN),
                 shade=0.92, skip=("-z", "+z"))
    node.tint = (1.0, 1.0, 1.0)


def build_side_and_top_walls(node, f):
    """Deeply recessed braced side gearbox bays, flat bottom, and recessed mechanical top deck."""
    stone = f["stone"]
    metal = f["metal"]
    timber = f["timber"]
    band_mat = f[f["band_mat"]]
    w = PIER_W
    cap_h = 0.088
    inner = HALF - w + 0.002

    # Closed watertight bottom
    node.tint = (1.0, 1.0, 1.0)
    bot = [(-inner, 0.002, inner), (inner, 0.002, inner),
           (inner, 0.002, -inner), (-inner, 0.002, -inner)]
    node.face(bot, stone, stone_window(node, bot, (X, Z))(bot),
              mul(f["damp_tint"], 0.62), out=DOWN)

    # ---------------- LEFT & RIGHT SIDES: deeply recessed mechanical gearbox bulkhead ----------------
    y_lo, y_hi = cap_h - 0.002, 1.0 - cap_h + 0.002
    for sx in (-1, 1):
        out_n = RIGHT if sx > 0 else LEFT
        x_back = sx * (HALF - SIDE_RECESS)         # deep recessed cast-iron/stone inner bay wall
        x_mid = sx * (HALF - 0.022)                # structural rib / strap outer face (recessed 22mm)
        x_hub_face = sx * (HALF - 0.001)           # flush power-shaft mating face

        # 1) Recessed beveled masonry backing inside the side bay (darkened for recessed AO!)
        node.tint = (1.0, 1.0, 1.0)
        for c in range(3):
            yc0 = lerp(y_lo, y_hi, c / 3.0)
            yc1 = lerp(y_lo, y_hi, (c + 1) / 3.0)
            split_z = -0.08 if c % 2 == 0 else 0.08
            for z0, z1 in ((-inner, split_z), (split_z, inner)):
                pts = [(x_back, yc0, z0), (x_back, yc0, z1),
                       (x_back, yc1, z1), (x_back, yc1, z0)]
                base = had(f["stone_tint"], mottle(node.rng, f["block_tone"]))
                cols = [mul(damp_color(base, f["damp_tint"], p[1]), 0.72) for p in pts]
                node.face(pts, stone, stone_window(node, pts, (Z, Y))(pts), cols, out=out_n)

        # 2) Inner chamfered stone reveal framing the recessed alcove around all 4 edges
        bev_in = 0.028
        x_rim = sx * (HALF - 0.004)
        reveals = (
            ([(x_rim, y_lo, -inner), (x_rim, y_lo, inner),
              (x_back, y_lo + bev_in, inner - bev_in), (x_back, y_lo + bev_in, -inner + bev_in)], UP, 0.96),
            ([(x_rim, y_hi, inner), (x_rim, y_hi, -inner),
              (x_back, y_hi - bev_in, -inner + bev_in), (x_back, y_hi - bev_in, inner - bev_in)], DOWN, 0.62),
            ([(x_rim, y_lo, -inner), (x_rim, y_hi, -inner),
              (x_back, y_hi - bev_in, -inner + bev_in), (x_back, y_lo + bev_in, -inner + bev_in)], FWD, 0.80),
            ([(x_rim, y_hi, inner), (x_rim, y_lo, inner),
              (x_back, y_lo + bev_in, inner - bev_in), (x_back, y_hi - bev_in, inner - bev_in)], BACK, 0.80),
        )
        node.tint = f["metal_tint"]
        for rpts, rn, rsh in reveals:
            node.face(rpts, metal, uv_fit(rpts, METAL_PLAIN, Z, Y), rsh, out=add(out_n, rn))

        # 3) Horizontal riveted cast-iron tension belt & vertical central spine tying the piers to the gearbox!
        x0_b, x1_b = (x_mid, x_back) if sx < 0 else (x_back, x_mid)
        node.tint = f["metal_tint"]
        # Mid-height horizontal iron tension band (matches the mid-height corner pier collars!)
        node.box(x0_b, x1_b, 0.455, 0.545, -inner, inner, metal, metal_box_uv(METAL_SLATS[0]),
                 shade=0.92, skip=("-z", "+z", "+x" if sx < 0 else "-x"))
        # Vertical iron transmission spine (matches the top/bottom center iron clamps!)
        node.box(x0_b, x1_b, y_lo, y_hi, -0.048, 0.048, metal, metal_box_uv(METAL_SLATS[1]),
                 shade=0.90, skip=("-y", "+y", "+x" if sx < 0 else "-x"))

        # 4) 4 heavy diagonal structural X-braces from the 4 corners into the central gearbox boss!
        x_diag_out = sx * (HALF - 0.028)
        for dy_s in (-1, 1):
            for dz_s in (-1, 1):
                # Strut runs from corner (y_c, z_c) inward to gearbox radius
                y_c = BORE_CY + dy_s * (inner - 0.010)
                z_c = dz_s * (inner - 0.010)
                y_i = BORE_CY + dy_s * 0.140
                z_i = dz_s * 0.140
                d_vec = unit((0.0, y_i - y_c, z_i - z_c))
                p_vec = (0.0, -d_vec[2], d_vec[1])
                hw = 0.026
                f_pts = [
                    (x_diag_out, y_c - hw * p_vec[1], z_c - hw * p_vec[2]),
                    (x_diag_out, y_c + hw * p_vec[1], z_c + hw * p_vec[2]),
                    (x_diag_out, y_i + hw * p_vec[1], z_i + hw * p_vec[2]),
                    (x_diag_out, y_i - hw * p_vec[1], z_i - hw * p_vec[2]),
                ]
                b_pts = [(x_back, p[1], p[2]) for p in f_pts]
                node.tint = f["timber_tint"] if f["band_mat"] == "metal" else f["metal_tint"]
                mat_d = timber if f["band_mat"] == "metal" else metal
                uv_d = WOOD_GRAIN_TILES[0] if f["band_mat"] == "metal" else METAL_PLAIN
                node.face(f_pts, mat_d, uv_fit(f_pts, uv_d, p_vec, d_vec), 0.94, out=out_n)
                s1 = [b_pts[1], b_pts[2], f_pts[2], f_pts[1]]
                s2 = [b_pts[3], b_pts[0], f_pts[0], f_pts[3]]
                node.face(s1, mat_d, uv_fit(s1, uv_d, X, d_vec), 0.78, out=p_vec)
                node.face(s2, mat_d, uv_fit(s2, uv_d, X, d_vec), 0.78, out=mul(p_vec, -1.0))

        # 5) Stepped 6-bolt circular cast-iron side gearbox boss + flush power-shaft coupling flange
        boss_r = 0.228
        hub_r_out, hub_r_in = 0.165, 0.078
        x_boss = sx * (HALF - 0.016)
        u0, v0, u1, v1 = METAL_RING_DISC

        def disc_uv_zy(p, rad_m):
            return (u0 + (p[2] + rad_m) / (2 * rad_m) * (u1 - u0),
                    v0 + (p[1] - BORE_CY + rad_m) / (2 * rad_m) * (v1 - v0))

        for k in range(12):
            a0 = math.tau * k / 12
            a1 = math.tau * (k + 1) / 12
            am = 0.5 * (a0 + a1)
            rad_n = (0.0, math.sin(am), math.cos(am))
            tang_zy = (0.0, math.cos(am), -math.sin(am))
            # Outer stepped gearbox housing skirt (x_back -> x_boss)
            pb0 = (x_back, BORE_CY + (boss_r + 0.012) * math.sin(a0), (boss_r + 0.012) * math.cos(a0))
            pb1 = (x_back, BORE_CY + (boss_r + 0.012) * math.sin(a1), (boss_r + 0.012) * math.cos(a1))
            pf0 = (x_boss, BORE_CY + boss_r * math.sin(a0), boss_r * math.cos(a0))
            pf1 = (x_boss, BORE_CY + boss_r * math.sin(a1), boss_r * math.cos(a1))
            node.tint = f["metal_tint"]
            skirt = [pb0, pb1, pf1, pf0]
            node.face(skirt, metal, uv_fit(skirt, METAL_SLATS[k % 4], tang_zy, X), 0.80, out=rad_n)
            # Bolted flange ring between hub_r_out and boss_r at x_boss
            ph0 = (x_boss, BORE_CY + hub_r_out * math.sin(a0), hub_r_out * math.cos(a0))
            ph1 = (x_boss, BORE_CY + hub_r_out * math.sin(a1), hub_r_out * math.cos(a1))
            flange_q = [ph0, pf0, pf1, ph1]
            node.face(flange_q, metal, uv_fit(flange_q, METAL_PLAIN, Z, Y), 0.94, out=out_n)

            # Flush power-shaft coupling collar rising from x_boss to x_hub_face (x = +/-0.499)
            p_o0 = (x_hub_face, BORE_CY + hub_r_out * math.sin(a0), hub_r_out * math.cos(a0))
            p_o1 = (x_hub_face, BORE_CY + hub_r_out * math.sin(a1), hub_r_out * math.cos(a1))
            p_i0 = (x_hub_face, BORE_CY + hub_r_in * math.sin(a0), hub_r_in * math.cos(a0))
            p_i1 = (x_hub_face, BORE_CY + hub_r_in * math.sin(a1), hub_r_in * math.cos(a1))
            ring = [p_i0, p_o0, p_o1, p_i1]
            node.face(ring, metal, [disc_uv_zy(p, hub_r_out) for p in ring], 1.00, out=out_n)
            rim = [ph0, p_o0, p_o1, ph1]
            node.face(rim, metal, uv_fit(rim, METAL_PLAIN, tang_zy, X), 0.78, out=rad_n)

            # Recessed contrasting brass/indigo drive core
            x_core = x_hub_face - sx * 0.005
            p_c = (x_core, BORE_CY, 0.0)
            p_m0 = (x_core, p_i0[1], p_i0[2])
            p_m1 = (x_core, p_i1[1], p_i1[2])
            node.tint = f["band_tint"]
            u_rect = METAL_PLAIN if f["band_mat"] == "metal" else WOOD_GRAIN_TILES[0]
            node.face([p_c, p_m0, p_m1], band_mat, uv_fit([p_c, p_m0, p_m1], u_rect, Z, Y), 0.94, out=out_n)
            node.tint = f["metal_tint"]
            lip = [p_i0, p_m0, p_m1, p_i1]
            node.face(lip, metal, uv_fit(lip, METAL_PLAIN, tang_zy, X), 0.62, out=mul(rad_n, -1.0))

        # 6 bright hex bolt heads around the side gearbox boss (strictly inside +/-0.498!)
        node.tint = f["trim_tint"]
        x_b1 = sx * (HALF - 0.003)
        for b in range(6):
            ba = math.tau * b / 6.0 + math.pi / 6.0
            cy_b = BORE_CY + 0.196 * math.sin(ba)
            cz_b = 0.196 * math.cos(ba)
            br = 0.015
            r0 = [(x_boss, cy_b + br * math.sin(ba + math.tau * s / 6),
                   cz_b + br * math.cos(ba + math.tau * s / 6)) for s in range(6)]
            r1 = [(x_b1, cy_b + br * 0.82 * math.sin(ba + math.tau * s / 6),
                   cz_b + br * 0.82 * math.cos(ba + math.tau * s / 6)) for s in range(6)]
            node.face(r1, metal, uv_fit(r1, METAL_PLAIN, Z, Y), 1.08, out=out_n)
            for s in range(6):
                sn = (s + 1) % 6
                sa_m = ba + math.tau * (s + 0.5) / 6
                side_b = [r0[s], r0[sn], r1[sn], r1[s]]
                node.face(side_b, metal, uv_fit(side_b, METAL_PLAIN, X, Y), 0.82,
                          out=(0.15 * sx, math.sin(sa_m), math.cos(sa_m)))

    # ---------------- TOP DECK: deeply recessed cast-iron bevel-gear bay + flush hub + 3D chevron ----------------
    y_floor = 1.0 - TOP_RECESS           # deep recessed mechanical floor at y = 0.932
    y_brace = 0.974                      # diagonal torque braces & side manifold ribs
    y_hub = 0.999                        # flush top power-shaft coupling face

    # 1) Deep recessed dark cast-iron floor
    node.tint = f["metal_tint"]
    for ix, (x0, x1) in enumerate(((-inner, 0.0), (0.0, inner))):
        for iz, (z0, z1) in enumerate(((-inner, 0.0), (0.0, inner))):
            pts = [(x0, y_floor, z0), (x1, y_floor, z0), (x1, y_floor, z1), (x0, y_floor, z1)]
            node.face(pts, metal, uv_fit(pts, METAL_SLATS[(ix + iz) % 4], X, Z), 0.56, out=UP)

    # 2) Inner chamfered bevel walls stepping down from the y=1.0 coping rim to y_floor
    bev_t = 0.026
    y_rim = 0.998
    top_reveals = (
        ([(-inner, y_rim, -inner), (inner, y_rim, -inner),
          (inner - bev_t, y_floor, -inner + bev_t), (-inner + bev_t, y_floor, -inner + bev_t)], FWD, 0.82),
        ([(inner, y_rim, inner), (-inner, y_rim, inner),
          (-inner + bev_t, y_floor, inner - bev_t), (inner - bev_t, y_floor, inner - bev_t)], BACK, 0.82),
        ([(-inner, y_rim, inner), (-inner, y_rim, -inner),
          (-inner + bev_t, y_floor, -inner + bev_t), (-inner + bev_t, y_floor, inner - bev_t)], RIGHT, 0.78),
        ([(inner, y_rim, -inner), (inner, y_rim, inner),
          (inner - bev_t, y_floor, inner - bev_t), (inner - bev_t, y_floor, -inner + bev_t)], LEFT, 0.78),
    )
    for rpts, rn, rsh in top_reveals:
        node.face(rpts, metal, uv_fit(rpts, METAL_PLAIN, X, Z), rsh, out=add(UP, rn))

    # 3) Side cooling/inspection grille ribs flanking the central gearbox (x = +/-0.24..+/-0.35)
    for sx in (-1, 1):
        gx0, gx1 = (0.235, 0.355) if sx > 0 else (-0.355, -0.235)
        for rz in (-0.17, -0.06, 0.05, 0.16):
            node.box(gx0, gx1, y_floor, y_floor + 0.032, rz - 0.020, rz + 0.020,
                     metal, metal_box_uv(METAL_PLAIN), shade=0.84, skip=("-y",))

    # 4) 4 heavy diagonal cast-iron torque arms radiating from the top gearbox to the 4 corner piers!
    for sx in (-1, 1):
        for sz in (-1, 1):
            xc, zc = sx * (inner - 0.012), sz * (inner - 0.012)
            xi, zi = sx * 0.155, sz * 0.155
            d_vec = unit((xi - xc, 0.0, zi - zc))
            p_vec = (-d_vec[2], 0.0, d_vec[0])
            hw = 0.032
            top_p = [
                (xc - hw * p_vec[0], y_brace, zc - hw * p_vec[2]),
                (xc + hw * p_vec[0], y_brace, zc + hw * p_vec[2]),
                (xi + hw * p_vec[0], y_brace, zi + hw * p_vec[2]),
                (xi - hw * p_vec[0], y_brace, zi - hw * p_vec[2]),
            ]
            bot_p = [(p[0], y_floor, p[2]) for p in top_p]
            node.tint = f["metal_tint"]
            node.face(top_p, metal, uv_fit(top_p, METAL_PLAIN, p_vec, d_vec), 0.96, out=UP)
            s1 = [bot_p[1], bot_p[2], top_p[2], top_p[1]]
            s2 = [bot_p[3], bot_p[0], top_p[0], top_p[3]]
            node.face(s1, metal, uv_fit(s1, METAL_PLAIN, d_vec, Y), 0.76, out=p_vec)
            node.face(s2, metal, uv_fit(s2, METAL_PLAIN, d_vec, Y), 0.76, out=mul(p_vec, -1.0))

            # Corner mounting bolt head on each diagonal torque arm (flush <= 0.992)
            bx, bz = lerp(xc, xi, 0.28), lerp(zc, zi, 0.28)
            node.tint = f["trim_tint"]
            br = 0.016
            r0 = [(bx + br * math.cos(math.tau * s / 6), y_brace, bz + br * math.sin(math.tau * s / 6)) for s in range(6)]
            r1 = [(bx + br * 0.84 * math.cos(math.tau * s / 6), y_brace + 0.016, bz + br * 0.84 * math.sin(math.tau * s / 6)) for s in range(6)]
            node.face(r1, metal, uv_fit(r1, METAL_PLAIN, X, Z), 1.08, out=UP)
            for s in range(6):
                sn = (s + 1) % 6
                sa_m = math.tau * (s + 0.5) / 6
                node.face([r0[s], r0[sn], r1[sn], r1[s]], metal, uv_fit([r0[s], r0[sn], r1[sn], r1[s]], METAL_PLAIN, X, Y),
                          0.82, out=(math.cos(sa_m), 0.2, math.sin(sa_m)))

    # 5) Stepped cylindrical top bevel-gear boss + flush power-shaft coupling hub at y = 0.999
    top_boss_r = 0.215
    top_r_out, top_r_in = 0.165, 0.078
    y_boss = 0.984
    u0, v0, u1, v1 = METAL_RING_DISC

    def disc_uv_xz(p, rad_m):
        return (u0 + (p[0] + rad_m) / (2 * rad_m) * (u1 - u0),
                v0 + (p[2] + rad_m) / (2 * rad_m) * (v1 - v0))

    for k in range(12):
        a0 = math.tau * k / 12
        a1 = math.tau * (k + 1) / 12
        am = 0.5 * (a0 + a1)
        ca, sa = math.cos(am), math.sin(am)
        rad_n = (ca, 0.0, sa)
        tang = (-sa, 0.0, ca)
        # Stepped outer gearbox drum rising from y_floor to y_boss
        pb0 = ((top_boss_r + 0.014) * math.cos(a0), y_floor, (top_boss_r + 0.014) * math.sin(a0))
        pb1 = ((top_boss_r + 0.014) * math.cos(a1), y_floor, (top_boss_r + 0.014) * math.sin(a1))
        pt0 = (top_boss_r * math.cos(a0), y_boss, top_boss_r * math.sin(a0))
        pt1 = (top_boss_r * math.cos(a1), y_boss, top_boss_r * math.sin(a1))
        node.tint = f["metal_tint"]
        node.face([pb0, pb1, pt1, pt0], metal, uv_fit([pb0, pb1, pt1, pt0], METAL_SLATS[k % 4], tang, Y), 0.80, out=rad_n)
        # Flange shoulder between top_r_out and top_boss_r
        ph0 = (top_r_out * math.cos(a0), y_boss, top_r_out * math.sin(a0))
        ph1 = (top_r_out * math.cos(a1), y_boss, top_r_out * math.sin(a1))
        node.face([ph0, pt0, pt1, ph1], metal, uv_fit([ph0, pt0, pt1, ph1], METAL_PLAIN, X, Z), 0.94, out=UP)
        # Flush top power-shaft coupling ring at y = 0.999
        p_o0 = (top_r_out * math.cos(a0), y_hub, top_r_out * math.sin(a0))
        p_o1 = (top_r_out * math.cos(a1), y_hub, top_r_out * math.sin(a1))
        p_i0 = (top_r_in * math.cos(a0), y_hub, top_r_in * math.sin(a0))
        p_i1 = (top_r_in * math.cos(a1), y_hub, top_r_in * math.sin(a1))
        ring_q = [p_i0, p_o0, p_o1, p_i1]
        node.face(ring_q, metal, [disc_uv_xz(p, top_r_out) for p in ring_q], 1.04, out=UP)
        node.face([ph0, ph1, p_o1, p_o0], metal, uv_fit([ph0, ph1, p_o1, p_o0], METAL_PLAIN, tang, Y), 0.78, out=rad_n)
        # Recessed contrasting brass/indigo drive core
        y_core = y_hub - 0.006
        p_c = (0.0, y_core, 0.0)
        p_m0 = (p_i0[0], y_core, p_i0[2])
        p_m1 = (p_i1[0], y_core, p_i1[2])
        node.tint = f["band_tint"]
        u_rect = METAL_PLAIN if f["band_mat"] == "metal" else WOOD_GRAIN_TILES[0]
        node.face([p_c, p_m0, p_m1], band_mat, uv_fit([p_c, p_m0, p_m1], u_rect, X, Z), 0.96, out=UP)
        node.tint = f["metal_tint"]
        node.face([p_i0, p_m0, p_m1, p_i1], metal, uv_fit([p_i0, p_m0, p_m1, p_i1], METAL_PLAIN, tang, Y),
                  0.62, out=(-ca, 0.0, -sa))

    # 6) Raised 3D beveled directional flow arrow fore and aft of the top gearbox boss (strictly <= 0.996)
    y_arr0, y_arr1 = y_floor, 0.996
    node.tint = f["arrow_tint"]
    # Rear sculpted tail spine (z = -0.365 .. -0.215)
    sw = 0.056
    tail_poly = [(-sw, -0.365), (sw, -0.365), (sw, -0.215), (-sw, -0.215)]
    tail_top = [(px, y_arr1, pz) for px, pz in tail_poly]
    node.face(tail_top, metal, uv_fit(tail_top, METAL_PLAIN, X, Z), 1.06, out=UP)
    for i in range(4):
        ax, az = tail_poly[i]
        bx, bz = tail_poly[(i + 1) % 4]
        out_e = unit((bz - az, 0.0, -(bx - ax)))
        side = [(ax, y_arr0, az), (bx, y_arr0, bz), (bx, y_arr1, bz), (ax, y_arr1, az)]
        node.face(side, metal, uv_fit(side, METAL_PLAIN, X, Y), 0.72, out=out_e)

    # Bold forward chevron arrowhead (z = +0.218 .. +0.372)
    hw = 0.210
    head_poly = [(-hw, 0.218), (hw, 0.218), (0.0, 0.372)]
    head_top = [(px, y_arr1, pz) for px, pz in head_poly]
    node.face(head_top, metal, uv_fit(head_top, METAL_PLAIN, X, Z), 1.10, out=UP)
    for i in range(3):
        ax, az = head_poly[i]
        bx, bz = head_poly[(i + 1) % 3]
        out_e = unit((bz - az, 0.0, -(bx - ax)))
        side = [(ax, y_arr0, az), (bx, y_arr0, bz), (bx, y_arr1, bz), (ax, y_arr1, az)]
        node.face(side, metal, uv_fit(side, METAL_PLAIN, X, Y), 0.74, out=out_e)
    node.tint = (1.0, 1.0, 1.0)


def build_end_bulkheads_and_bore(node, f):
    """3D beveled keystone arches & masonry spandrels on front/back faces + hollow riveted bore."""
    stone = f["stone"]
    metal = f["metal"]
    inner_sq = HALF - PIER_W + 0.002
    z_front_bed = HALF - PANEL_INSET
    z_back_bed = -HALF + PANEL_INSET

    # Front (+Z) and Back (-Z) faceplates with 3D beveled radial arch voussoirs
    for z_bed, dir_z, out_n, face_sh in ((z_front_bed, 1.0, FWD, 0.96), (z_back_bed, -1.0, BACK, 0.92)):
        z_arch = z_bed + dir_z * 0.014      # arch voussoirs step proudly forward out of the mortar bed
        z_span = z_bed + dir_z * 0.006
        for k in range(BORE_SEG):
            a0 = math.tau * k / BORE_SEG
            a1 = math.tau * (k + 1) / BORE_SEG
            am = 0.5 * (a0 + a1)
            rad_n = (math.cos(am), math.sin(am), 0.0)

            # 1) 3D beveled radial keystone voussoir (BORE_R .. ARCH_R)
            da = 0.012
            p_b0 = polar_xy(BORE_R, a0, z_bed)
            p_b1 = polar_xy(BORE_R, a1, z_bed)
            p_a0 = polar_xy(ARCH_R, a0, z_bed)
            p_a1 = polar_xy(ARCH_R, a1, z_bed)

            q_b0 = polar_xy(BORE_R + 0.008, a0 + da, z_arch)
            q_b1 = polar_xy(BORE_R + 0.008, a1 - da, z_arch)
            q_a0 = polar_xy(ARCH_R - 0.009, a0 + da, z_arch)
            q_a1 = polar_xy(ARCH_R - 0.009, a1 - da, z_arch)

            arch_base = had(f["arch_tint"], mottle(node.rng, f["block_tone"]))
            arch_col = damp_color(arch_base, f["damp_tint"], BORE_CY + ARCH_R * math.sin(am))
            node.tint = (1.0, 1.0, 1.0)
            face_v = [q_b0, q_a0, q_a1, q_b1]
            node.face(face_v, stone, stone_window(node, face_v, (X, Y))(face_v),
                      mul(arch_col, face_sh), out=out_n)
            # Outer chamfer of voussoir stone (gives crisp carved radial arch shadow line!)
            outer_ch = [p_a0, p_a1, q_a1, q_a0]
            node.face(outer_ch, stone, stone_window(node, outer_ch, (X, Y))(outer_ch),
                      mul(arch_col, 0.78), out=add(out_n, rad_n))
            inner_ch = [p_b0, q_b0, q_b1, p_b1]
            node.face(inner_ch, stone, stone_window(node, inner_ch, (X, Y))(inner_ch),
                      mul(arch_col, 0.72), out=add(out_n, mul(rad_n, -1.0)))
            # Radial joint chamfers between stones
            j0 = [p_b0, p_a0, q_a0, q_b0]
            j1 = [p_b1, q_b1, q_a1, p_a1]
            t0 = (math.sin(a0), -math.cos(a0), 0.0)
            t1 = (-math.sin(a1), math.cos(a1), 0.0)
            node.face(j0, stone, stone_window(node, j0, (X, Y))(j0),
                      mul(arch_col, 0.66), out=add(out_n, t0))
            node.face(j1, stone, stone_window(node, j1, (X, Y))(j1),
                      mul(arch_col, 0.66), out=add(out_n, t1))

            # 2) Outer masonry spandrel fill (ARCH_R .. inner square)
            p_s0 = square_ray_xy(inner_sq, a0, z_span)
            p_s1 = square_ray_xy(inner_sq, a1, z_span)
            p_ao0 = polar_xy(ARCH_R, a0, z_span)
            p_ao1 = polar_xy(ARCH_R, a1, z_span)
            span_pts = [p_ao0, p_s0, p_s1, p_ao1]
            span_base = had(f["stone_tint"], mottle(node.rng, f["block_tone"]))
            span_cols = [mul(damp_color(span_base, f["damp_tint"], p[1]), face_sh * 0.94) for p in span_pts]
            node.face(span_pts, stone, stone_window(node, span_pts, (X, Y))(span_pts),
                      span_cols, out=out_n)

    # Riveted metal penstock bore liner (z_back_bed .. z_front_bed) with interior AO gradient
    node.tint = f["metal_tint"]
    z_rings = (z_back_bed, -0.16, 0.16, z_front_bed)
    ring_ao = (0.76, 0.40, 0.44, 0.80)
    for rz in range(len(z_rings) - 1):
        za, zb = z_rings[rz], z_rings[rz + 1]
        ao_a, ao_b = ring_ao[rz], ring_ao[rz + 1]
        for k in range(BORE_SEG):
            a0 = math.tau * k / BORE_SEG
            a1 = math.tau * (k + 1) / BORE_SEG
            am = 0.5 * (a0 + a1)
            in_n = (-math.cos(am), -math.sin(am), 0.0)
            tang = (-math.sin(am), math.cos(am), 0.0)
            pts = [polar_xy(BORE_R, a0, za), polar_xy(BORE_R, a1, za),
                   polar_xy(BORE_R, a1, zb), polar_xy(BORE_R, a0, zb)]
            wall_bias = 0.88 + 0.12 * (-math.sin(am))
            cols = [ao_a * wall_bias, ao_a * wall_bias, ao_b * wall_bias, ao_b * wall_bias]
            node.face(pts, metal, uv_fit(pts, METAL_SLATS[k % len(METAL_SLATS)], tang, Z),
                      cols, out=in_n)

    # Internal 4-arm intake stator spider at z = -0.34..-0.26 (right behind trash rack, clears Stage 1 blades!)
    z_sp0, z_sp1 = -0.35, -0.26
    r_sleeve = 0.094
    for k in range(4):
        a = k * math.pi / 2.0 + math.pi / 4.0
        ca, sa = math.cos(a), math.sin(a)
        rad = (ca, sa, 0.0)
        tang = (-sa, ca, 0.0)
        hw = 0.020
        r0, r1 = r_sleeve - 0.008, BORE_R + 0.004

        def sp(r, t, z):
            return (r * ca + t * tang[0], BORE_CY + r * sa + t * tang[1], z)

        front = [sp(r0, -hw, z_sp1), sp(r1, -hw, z_sp1), sp(r1, hw, z_sp1), sp(r0, hw, z_sp1)]
        back = [sp(r0, -hw, z_sp0), sp(r1, -hw, z_sp0), sp(r1, hw, z_sp0), sp(r0, hw, z_sp0)]
        s_a = [sp(r0, hw, z_sp0), sp(r1, hw, z_sp0), sp(r1, hw, z_sp1), sp(r0, hw, z_sp1)]
        s_b = [sp(r0, -hw, z_sp0), sp(r1, -hw, z_sp0), sp(r1, -hw, z_sp1), sp(r0, -hw, z_sp1)]
        node.face(front, metal, uv_fit(front, METAL_PLAIN, rad, tang), 0.58, out=FWD)
        node.face(back, metal, uv_fit(back, METAL_PLAIN, rad, tang), 0.64, out=BACK)
        node.face(s_a, metal, uv_fit(s_a, METAL_PLAIN, rad, Z), 0.56, out=tang)
        node.face(s_b, metal, uv_fit(s_b, METAL_PLAIN, rad, Z), 0.56, out=mul(tang, -1.0))

    # Fixed rear bearing sleeve bridging the back hub into the intake spider (z = -0.42 .. -0.23)
    z_sl0, z_sl1 = -0.42, -0.23
    for k in range(12):
        a0 = math.tau * k / 12
        a1 = math.tau * (k + 1) / 12
        am = 0.5 * (a0 + a1)
        out_r = (math.cos(am), math.sin(am), 0.0)
        pts = [polar_xy(r_sleeve, a0, z_sl0), polar_xy(r_sleeve, a1, z_sl0),
               polar_xy(r_sleeve, a1, z_sl1), polar_xy(r_sleeve, a0, z_sl1)]
        node.face(pts, metal, uv_fit(pts, METAL_PLAIN, Z, Y), 0.66, out=out_r)
    node.tint = (1.0, 1.0, 1.0)


def build_cantilevered_nacelle(node, f):
    """Confined cast-iron pressure barrel (z=1.0..1.58) + open downstream exhaust spider & front hub (z=1.58..2.0)."""
    metal = f["metal"]
    band_mat = f[f["band_mat"]]

    # 1. Revolved bolted bulkhead flange + solid confined pressure barrel + flared discharge collar
    z_f0, z_f1 = FLANGE_Z0, FLANGE_Z1
    z_b1 = BARREL_Z1
    z_c0, z_c1 = lerp(z_f1, z_b1, 0.34), lerp(z_f1, z_b1, 0.58)
    z_rim0 = z_b1 - 0.052
    r_f = FLANGE_R_OUT
    r_b = BARREL_R_OUT
    r_in = BARREL_R_IN

    barrel_profile = [
        # Bulkhead mounting flange
        (r_f,             z_f0,          0.72, False),
        (r_f,             z_f1 - 0.014,  0.86, False),
        (r_f - 0.014,     z_f1,          0.98, False),
        (r_b,             z_f1,          0.94, False),
        # Solid confined pressure barrel with raised faction stiffening band
        (r_b,             z_c0,          0.92, False),
        (r_b + 0.018,     z_c0 + 0.010,  1.04, True),    # bold raised collar band (brass / indigo)
        (r_b + 0.018,     z_c1 - 0.010,  1.04, True),
        (r_b,             z_c1,          0.92, False),
        (r_b,             z_rim0,        0.94, False),
        # Front bolted exit collar on the pressure barrel (slightly flared)
        (BARREL_FLANGE_R, z_rim0 + 0.012, 0.98, False),
        (BARREL_FLANGE_R, z_b1 - 0.014,  1.02, False),
        (BARREL_FLANGE_R - 0.014, z_b1,  1.08, False),
        (r_in + 0.022,    z_b1,          0.98, False),   # smooth flared discharge mouth
        (r_in,            z_b1 - 0.045,  0.80, False),
        (r_in,            z_f1,          0.56, False),   # dark interior AO around Stage 2 blades
        (BORE_R,          z_f0,          0.52, False),
    ]
    for k in range(BORE_SEG):
        a0 = math.tau * k / BORE_SEG
        a1 = math.tau * (k + 1) / BORE_SEG
        am = 0.5 * (a0 + a1)
        ca, sa = math.cos(am), math.sin(am)
        tang = (-sa, ca, 0.0)
        radial = (ca, sa, 0.0)
        dir_l = 0.94 + 0.08 * sa
        slat = METAL_SLATS[k % len(METAL_SLATS)]
        for pi in range(len(barrel_profile) - 1):
            ra, za, sha, ba = barrel_profile[pi]
            rb, zb, shb, bb = barrel_profile[pi + 1]
            dr, dz = rb - ra, zb - za
            nr, nz = dz, -dr
            ln = math.hypot(nr, nz) or 1.0
            out_n = (nr / ln * ca, nr / ln * sa, nz / ln)
            pts = [polar_xy(ra, a0, za), polar_xy(ra, a1, za),
                   polar_xy(rb, a1, zb), polar_xy(rb, a0, zb)]
            if ba and bb:
                node.tint = f["band_tint"]
                u_rect = METAL_PLAIN if f["band_mat"] == "metal" else WOOD_GRAIN_TILES[0]
                node.face(pts, band_mat, uv_fit(pts, u_rect, tang, Z),
                          0.5 * (sha + shb) * dir_l, out=out_n)
            else:
                node.tint = f["metal_tint"]
                u_rect = slat if abs(dz) >= abs(dr) else METAL_PLAIN
                node.face(pts, metal, uv_fit(pts, u_rect, tang, Z if abs(dz) >= abs(dr) else radial),
                          0.5 * (sha + shb) * dir_l, out=out_n)

    # 8 hex bolts on the rear bulkhead flange + 8 hex bolts on the barrel's front exit collar
    for b in range(FLANGE_BOLTS):
        ba = math.tau * b / FLANGE_BOLTS + math.pi / FLANGE_BOLTS
        cx, cy = FLANGE_BOLT_R * math.cos(ba), BORE_CY + FLANGE_BOLT_R * math.sin(ba)
        add_hex_bolt(node, cx, cy, z_f1 - 0.002, z_f1 + 0.022, 0.019, ba, metal, f["trim_tint"], dir_sign=1.0)

    r_front_bolt = 0.5 * (BARREL_FLANGE_R - 0.014 + r_in + 0.022)
    for b in range(8):
        ba = math.tau * b / 8
        if b % 2 == 1:
            # Diagonal positions carry the 4 swept exhaust struts; put 8 bolts cleanly flanking them
            continue
        for off in (-0.24, 0.24):
            a_b = ba + off
            cx, cy = r_front_bolt * math.cos(a_b), BORE_CY + r_front_bolt * math.sin(a_b)
            add_hex_bolt(node, cx, cy, z_b1 - 0.002, z_b1 + 0.016, 0.015, a_b, metal, f["trim_tint"], dir_sign=1.0)

    # 4 heavy axial stiffening ribs along the outside of the pressure barrel at N/S/E/W
    node.tint = f["metal_tint"]
    for g in range(4):
        ga = g * math.pi / 2.0
        ca, sa = math.cos(ga), math.sin(ga)
        rad = (ca, sa, 0.0)
        tang = (-sa, ca, 0.0)
        dir_l = 0.94 + 0.08 * sa
        hw = 0.020
        r0, r1 = r_b - 0.006, BARREL_FLANGE_R - 0.008
        za, zb = z_f1 - 0.004, z_rim0 + 0.014

        def brp(r, t, z):
            return (r * ca + t * tang[0], BORE_CY + r * sa + t * tang[1], z)

        p_o = [brp(r1, -hw, za), brp(r1, hw, za), brp(r1, hw, zb), brp(r1, -hw, zb)]
        p_l = [brp(r0, -hw, za), brp(r1, -hw, za), brp(r1, -hw, zb), brp(r0, -hw, zb)]
        p_r = [brp(r0, hw, za), brp(r1, hw, za), brp(r1, hw, zb), brp(r0, hw, zb)]
        node.face(p_o, metal, uv_fit(p_o, METAL_PLAIN, tang, Z), 1.00 * dir_l, out=rad)
        node.face(p_l, metal, uv_fit(p_l, METAL_PLAIN, rad, Z), 0.84 * dir_l, out=mul(tang, -1.0))
        node.face(p_r, metal, uv_fit(p_r, METAL_PLAIN, rad, Z), 0.84 * dir_l, out=tang)

    # 2. Open downstream exhaust cage (z = BARREL_Z1 .. FRONT_HUB_Z, game z = 1.58..2.00)
    # 4 swept diagonal cast-iron stator arms converge from the barrel exit collar onto the front bearing hub,
    # leaving wide-open top, side, and bottom exhaust ports showing the exit blades & spinning drive collar!
    r_brg = FRONT_HUB_R * 0.96
    zh_b = HALF + 0.840
    zh_f = FRONT_HUB_Z
    node.tint = f["metal_tint"]
    for g in range(4):
        ga = math.pi / 4.0 + g * math.pi / 2.0
        ca, sa = math.cos(ga), math.sin(ga)
        rad = (ca, sa, 0.0)
        tang = (-sa, ca, 0.0)
        dir_l = 0.94 + 0.08 * sa

        def esp(r, t, z):
            return (r * ca + t * tang[0], BORE_CY + r * sa + t * tang[1], z)

        # Swept arch from barrel exit collar (seated cleanly inside the rim) -> front bearing hub
        arm_st = (
            (z_b1 - 0.025,       r_in + 0.015,      BARREL_FLANGE_R - 0.028, 0.028),
            (lerp(z_b1, zh_f, 0.34), 0.285,         0.338,                   0.026),
            (lerp(z_b1, zh_f, 0.68), 0.175,         0.230,                   0.025),
            (zh_f - 0.045,       r_brg - 0.012,     r_brg + 0.008,           0.024),
        )
        for si in range(len(arm_st) - 1):
            za, ria, roa, wa = arm_st[si]
            zb, rib, rob, wb = arm_st[si + 1]
            # Approximate outer normal of the converging strut
            dr_o, dz_o = rob - roa, zb - za
            nr, nz = dz_o, -dr_o
            ln = math.hypot(nr, nz) or 1.0
            n_out = (nr / ln * ca, nr / ln * sa, nz / ln)
            p_o = [esp(roa, -wa, za), esp(roa, wa, za), esp(rob, wb, zb), esp(rob, -wb, zb)]
            p_i = [esp(ria, -wa, za), esp(ria, wa, za), esp(rib, wb, zb), esp(rib, -wb, zb)]
            p_l = [esp(ria, -wa, za), esp(roa, -wa, za), esp(rob, -wb, zb), esp(rib, -wb, zb)]
            p_r = [esp(ria, wa, za), esp(roa, wa, za), esp(rob, wb, zb), esp(rib, wb, zb)]
            node.face(p_o, metal, uv_fit(p_o, METAL_SLATS[g % 4], tang, Z), 1.02 * dir_l, out=n_out)
            node.face(p_i, metal, uv_fit(p_i, METAL_PLAIN, tang, Z), 0.68 * dir_l, out=mul(n_out, -1.0))
            node.face(p_l, metal, uv_fit(p_l, METAL_PLAIN, rad, Z), 0.86 * dir_l, out=mul(tang, -1.0))
            node.face(p_r, metal, uv_fit(p_r, METAL_PLAIN, rad, Z), 0.86 * dir_l, out=tang)

    # 3. Front bearing housing + flush coaxial power-shaft coupling hub at z = FRONT_HUB_Z (game z = 2.000)
    hub_r_in = 0.072
    u0, v0, u1, v1 = METAL_RING_DISC

    def disc_uv_xy(p, rad_max):
        return (u0 + (p[0] + rad_max) / (2 * rad_max) * (u1 - u0),
                v0 + (p[1] - BORE_CY + rad_max) / (2 * rad_max) * (v1 - v0))

    fh_profile = [
        (SHAFT_R + 0.012, zh_b,        0.74),
        (r_brg,           zh_b + 0.03, 0.88),
        (r_brg,           zh_f - 0.05, 0.96),
        (FRONT_HUB_R,     zh_f - 0.03, 1.00),
        (FRONT_HUB_R,     zh_f,        1.04),
    ]
    for k in range(12):
        a0 = math.tau * k / 12
        a1 = math.tau * (k + 1) / 12
        am = 0.5 * (a0 + a1)
        ca, sa = math.cos(am), math.sin(am)
        tang = (-sa, ca, 0.0)
        dir_l = 0.94 + 0.08 * sa
        node.tint = f["metal_tint"]
        for pi in range(len(fh_profile) - 1):
            ra, za, sha = fh_profile[pi]
            rb, zb, shb = fh_profile[pi + 1]
            dr, dz = rb - ra, zb - za
            nr, nz = dz, -dr
            ln = math.hypot(nr, nz) or 1.0
            out_n = (nr / ln * ca, nr / ln * sa, nz / ln)
            pts = [polar_xy(ra, a0, za), polar_xy(ra, a1, za),
                   polar_xy(rb, a1, zb), polar_xy(rb, a0, zb)]
            node.face(pts, metal, uv_fit(pts, METAL_PLAIN, tang, Z), 0.5 * (sha + shb) * dir_l, out=out_n)

        # Flush power-shaft coupling ring face at z = FRONT_HUB_Z (game z = 2.000)
        p_o0, p_o1 = polar_xy(FRONT_HUB_R, a0, zh_f), polar_xy(FRONT_HUB_R, a1, zh_f)
        p_i0, p_i1 = polar_xy(hub_r_in, a0, zh_f), polar_xy(hub_r_in, a1, zh_f)
        ring_q = [p_i0, p_o0, p_o1, p_i1]
        node.face(ring_q, metal, [disc_uv_xy(p, FRONT_HUB_R) for p in ring_q], 1.02, out=FWD)

        # Contrasting axle socket core
        p_c = (0.0, BORE_CY, zh_f - 0.006)
        p_m0, p_m1 = polar_xy(hub_r_in, a0, zh_f - 0.006), polar_xy(hub_r_in, a1, zh_f - 0.006)
        node.tint = f["band_tint"]
        u_rect = METAL_PLAIN if f["band_mat"] == "metal" else WOOD_GRAIN_TILES[0]
        node.face([p_c, p_m0, p_m1], band_mat, uv_fit([p_c, p_m0, p_m1], u_rect, X, Y), 0.96, out=FWD)
        node.tint = f["metal_tint"]
        lip = [p_i0, p_m0, p_m1, p_i1]
        node.face(lip, metal, uv_fit(lip, METAL_PLAIN, tang, Z), 0.64, out=(-ca, -sa, 0.0))

    node.tint = (1.0, 1.0, 1.0)


def build_inlet_grate(node, f):
    """Flush upstream (-Z) bolted cast-iron bellmouth intake collar, 8 bolts, trash rack & coaxial rear hub."""
    metal = f["metal"]
    band_mat = f[f["band_mat"]]

    # Stepped bolted cast-iron bellmouth collar (flush inside z >= -0.500, curving inward into the bore)
    z0 = -HALF + 0.008
    z_f = -HALF + 0.024
    z_bell = -HALF + 0.088
    bell_profile = [
        (0.412, z_f,           0.76, False),
        (0.402, z0 + 0.006,    0.92, False),
        (0.354, z0 + 0.006,    1.00, True),    # contrasting intake lip ring (brass / indigo)
        (0.340, z0 + 0.022,    0.92, False),
        (BORE_R, z_bell,       0.70, False),   # smooth hydro bellmouth funnel into bore
    ]
    for k in range(BORE_SEG):
        a0 = math.tau * k / BORE_SEG
        a1 = math.tau * (k + 1) / BORE_SEG
        am = 0.5 * (a0 + a1)
        ca, sa = math.cos(am), math.sin(am)
        tang = (-sa, ca, 0.0)
        radial = (ca, sa, 0.0)
        dir_l = 0.94 + 0.08 * sa
        for pi in range(len(bell_profile) - 1):
            ra, za, sha, ba = bell_profile[pi]
            rb, zb, shb, bb = bell_profile[pi + 1]
            dr, dz = rb - ra, zb - za
            # Profile runs outer -> mouth -> deeper into +Z; outward normal in (r, z) is (-dz, +dr)
            nr, nz = -dz, dr
            ln = math.hypot(nr, nz) or 1.0
            out_n = (nr / ln * ca, nr / ln * sa, nz / ln)
            pts = [polar_xy(ra, a0, za), polar_xy(ra, a1, za),
                   polar_xy(rb, a1, zb), polar_xy(rb, a0, zb)]
            if ba and bb:
                node.tint = f["band_tint"]
                u_rect = METAL_PLAIN if f["band_mat"] == "metal" else WOOD_GRAIN_TILES[0]
                node.face(pts, band_mat, uv_fit(pts, u_rect, tang, radial),
                          0.5 * (sha + shb) * dir_l, out=out_n)
            else:
                node.tint = f["metal_tint"]
                node.face(pts, metal, uv_fit(pts, METAL_PLAIN, tang, Z if abs(dz) >= abs(dr) else radial),
                          0.5 * (sha + shb) * dir_l, out=out_n)

    # 8 bright hex bolts arrayed around the intake collar (recessed cleanly inside z >= -0.498)
    for b in range(8):
        ba = math.tau * b / 8.0 + math.pi / 8.0
        cx, cy = 0.382 * math.cos(ba), BORE_CY + 0.382 * math.sin(ba)
        add_hex_bolt(node, cx, cy, z0 + 0.008, -HALF + 0.002, 0.015, ba, metal, f["trim_tint"], dir_sign=-1.0)

    # 5 vertical iron trash-rack bars clipped cleanly into the bellmouth intake
    node.tint = f["metal_tint"]
    r_clip = BORE_R + 0.022
    for bx in GRATE_XS:
        hy = math.sqrt(max(0.01, r_clip * r_clip - bx * bx))
        node.box(bx - GRATE_W, bx + GRATE_W,
                 BORE_CY - hy, BORE_CY + hy,
                 GRATE_Z0 + 0.010, GRATE_Z1 + 0.006,
                 metal, metal_box_uv(METAL_PLAIN), shade=0.86, skip=("-y", "+y"))

    # Two horizontal cross-tie bars at y = 0.37 and y = 0.63 + central horizontal hub strut
    for ty in (BORE_CY - 0.135, BORE_CY, BORE_CY + 0.135):
        hx = math.sqrt(max(0.01, r_clip * r_clip - (ty - BORE_CY) ** 2))
        node.box(-hx, hx, ty - 0.012, ty + 0.012,
                 GRATE_Z1 - 0.004, GRATE_Z1 + 0.016,
                 metal, metal_box_uv(METAL_PLAIN), shade=0.80, skip=("-x", "+x"))

    # Centered coaxial rear power-shaft coupling hub flush at z = -HALF (game z = 0.000)
    # Supported by the trash-rack bars and tied internally into the central bearing sleeve
    band_mat = f[f["band_mat"]]
    zb_f = -HALF
    zb_b = -HALF + 0.085
    r_brg = BACK_HUB_R * 0.92
    hub_r_in = 0.072
    u0, v0, u1, v1 = METAL_RING_DISC

    def disc_uv_back(p):
        return (u0 + (p[0] + BACK_HUB_R) / (2 * BACK_HUB_R) * (u1 - u0),
                v0 + (p[1] - BORE_CY + BACK_HUB_R) / (2 * BACK_HUB_R) * (v1 - v0))

    for k in range(12):
        a0 = math.tau * k / 12
        a1 = math.tau * (k + 1) / 12
        am = 0.5 * (a0 + a1)
        ca, sa = math.cos(am), math.sin(am)
        tang = (-sa, ca, 0.0)
        out_r = (ca, sa, 0.0)
        node.tint = f["metal_tint"]
        # Cylindrical rear hub collar
        side_a = [polar_xy(BACK_HUB_R, a0, zb_f), polar_xy(BACK_HUB_R, a1, zb_f),
                  polar_xy(BACK_HUB_R, a1, zb_f + 0.030), polar_xy(BACK_HUB_R, a0, zb_f + 0.030)]
        side_b = [polar_xy(BACK_HUB_R, a0, zb_f + 0.030), polar_xy(BACK_HUB_R, a1, zb_f + 0.030),
                  polar_xy(r_brg, a1, zb_b), polar_xy(r_brg, a0, zb_b)]
        node.face(side_a, metal, uv_fit(side_a, METAL_PLAIN, tang, Z), 0.90, out=out_r)
        node.face(side_b, metal, uv_fit(side_b, METAL_PLAIN, tang, Z), 0.78, out=out_r)
        # Flush back mating ring face at z = -0.500 (game z = 0.000)
        p_o0, p_o1 = polar_xy(BACK_HUB_R, a0, zb_f), polar_xy(BACK_HUB_R, a1, zb_f)
        p_i0, p_i1 = polar_xy(hub_r_in, a0, zb_f), polar_xy(hub_r_in, a1, zb_f)
        ring_q = [p_i0, p_o0, p_o1, p_i1]
        node.face(ring_q, metal, [disc_uv_back(p) for p in ring_q], 0.98, out=BACK)
        # Contrasting axle socket core
        p_c = (0.0, BORE_CY, zb_f + 0.006)
        p_m0, p_m1 = polar_xy(hub_r_in, a0, zb_f + 0.006), polar_xy(hub_r_in, a1, zb_f + 0.006)
        node.tint = f["band_tint"]
        u_rect = METAL_PLAIN if f["band_mat"] == "metal" else WOOD_GRAIN_TILES[0]
        node.face([p_c, p_m0, p_m1], band_mat, uv_fit([p_c, p_m0, p_m1], u_rect, X, Y), 0.94, out=BACK)
        node.tint = f["metal_tint"]
        lip = [p_i0, p_m0, p_m1, p_i1]
        node.face(lip, metal, uv_fit(lip, METAL_PLAIN, tang, Z), 0.62, out=(-ca, -sa, 0.0))

    node.tint = (1.0, 1.0, 1.0)


def build_rotor(node, f):
    """Confined dual-stage 5-blade Kaplan rotor (Stage 1 in Tile 1, Stage 2 in pressure barrel) + fluted exhaust collar."""
    metal = f["metal"]
    band_mat = f[f["band_mat"]]
    s_seg = 12

    # 1. Through-running drive shaft from rear bearing hub to front bearing housing
    node.tint = f["metal_tint"]
    for k in range(s_seg):
        a0 = math.tau * k / s_seg
        a1 = math.tau * (k + 1) / s_seg
        am = 0.5 * (a0 + a1)
        out_r = (math.cos(am), math.sin(am), 0.0)
        pts = [polar_xy(SHAFT_R, a0, SHAFT_Z0, cy=0.0),
               polar_xy(SHAFT_R, a1, SHAFT_Z0, cy=0.0),
               polar_xy(SHAFT_R, a1, SHAFT_Z1, cy=0.0),
               polar_xy(SHAFT_R, a0, SHAFT_Z1, cy=0.0)]
        node.face(pts, metal, uv_fit(pts, METAL_PLAIN, Z, Y), 0.78, out=out_r)

    # 2. Continuous sculpted rotor hub spanning Stage 1 (Tile 1) -> Stage 2 (pressure barrel) -> exhaust tailcone
    hub_profile = [
        (SHAFT_R,       STAGE1_Z - 0.17,   0.76, False),
        (HUB_R,         STAGE1_Z - 0.12,   0.92, False),
        (HUB_R,         STAGE1_Z + 0.14,   0.94, False),
        (HUB_R * 0.86,  STAGE1_Z + 0.24,   0.86, False),   # inter-stage waist
        (HUB_R * 0.86,  STAGE2_Z - 0.22,   0.86, False),
        (HUB_R,         STAGE2_Z - 0.14,   0.96, False),
        (HUB_R,         STAGE2_Z + 0.13,   1.02, False),
        (HUB_R + 0.008, EXHAUST_COLLAR_Z0, 1.06, True),    # bold spinning collar band at barrel exit
        (HUB_R + 0.008, EXHAUST_COLLAR_Z0 + 0.065, 1.06, True),
        (HUB_R * 0.96,  EXHAUST_COLLAR_Z0 + 0.080, 1.04, False),
        (HUB_R * 0.84,  EXHAUST_COLLAR_Z1 - 0.055, 1.08, False),
        (SHAFT_R + 0.006, EXHAUST_COLLAR_Z1,       0.98, False),
    ]
    for k in range(s_seg):
        a0 = math.tau * k / s_seg
        a1 = math.tau * (k + 1) / s_seg
        am = 0.5 * (a0 + a1)
        ca, sa = math.cos(am), math.sin(am)
        tang = (-sa, ca, 0.0)
        for pi in range(len(hub_profile) - 1):
            r0, z0, sh0, b0 = hub_profile[pi]
            r1, z1, sh1, b1 = hub_profile[pi + 1]
            dr, dz = r1 - r0, z1 - z0
            nr, nz = dz, -dr
            ln = math.hypot(nr, nz) or 1.0
            out_n = (nr / ln * ca, nr / ln * sa, nz / ln)
            pts = [polar_xy(r0, a0, z0, cy=0.0), polar_xy(r0, a1, z0, cy=0.0),
                   polar_xy(r1, a1, z1, cy=0.0), polar_xy(r1, a0, z1, cy=0.0)]
            if b0 and b1:
                node.tint = f["band_tint"]
                u_rect = METAL_PLAIN if f["band_mat"] == "metal" else WOOD_GRAIN_TILES[0]
                node.face(pts, band_mat, uv_fit(pts, u_rect, tang, Z),
                          0.5 * (sh0 + sh1), out=out_n)
            else:
                node.tint = f["hub_tint"]
                node.face(pts, metal, uv_fit(pts, METAL_PLAIN, tang, Z),
                          0.5 * (sh0 + sh1), out=out_n)

    # 3. 6 sculpted helical/axial drive flutes on the rotating exhaust tailcone (z = 1.64..1.80)
    # Makes the rotation read unmistakably from high isometric and side views through the open exhaust ports!
    node.tint = f["blade_tint"]
    fz0, fz1 = EXHAUST_COLLAR_Z0 + 0.075, EXHAUST_COLLAR_Z1 - 0.025
    for fl in range(6):
        fa = math.tau * fl / 6.0
        ca, sa = math.cos(fa), math.sin(fa)
        rad = (ca, sa, 0.0)
        tang = (-sa, ca, 0.0)
        hw = 0.015
        r_in0, r_out0 = HUB_R * 0.86, HUB_R + 0.036
        r_in1, r_out1 = SHAFT_R + 0.004, HUB_R * 0.94

        def flp(r, t, z):
            return (r * ca + t * tang[0], r * sa + t * tang[1], z)

        p_o = [flp(r_out0, -hw, fz0), flp(r_out0, hw, fz0), flp(r_out1, hw * 0.8, fz1), flp(r_out1, -hw * 0.8, fz1)]
        p_l = [flp(r_in0, -hw, fz0), flp(r_out0, -hw, fz0), flp(r_out1, -hw * 0.8, fz1), flp(r_in1, -hw * 0.8, fz1)]
        p_r = [flp(r_in0, hw, fz0), flp(r_out0, hw, fz0), flp(r_out1, hw * 0.8, fz1), flp(r_in1, hw * 0.8, fz1)]
        p_e = [flp(r_in1, -hw * 0.8, fz1), flp(r_out1, -hw * 0.8, fz1), flp(r_out1, hw * 0.8, fz1), flp(r_in1, hw * 0.8, fz1)]
        node.face(p_o, metal, uv_fit(p_o, METAL_PLAIN, tang, Z), 1.14, out=rad)
        node.face(p_l, metal, uv_fit(p_l, METAL_PLAIN, rad, Z), 0.96, out=mul(tang, -1.0))
        node.face(p_r, metal, uv_fit(p_r, METAL_PLAIN, rad, Z), 0.96, out=tang)
        node.face(p_e, metal, uv_fit(p_e, METAL_PLAIN, tang, rad), 1.06, out=FWD)

    # 4. Two confined 5-blade Kaplan hydrofoil stages (Stage 1 inside Tile 1 bore, Stage 2 inside front pressure barrel)
    # Indexed 36 deg apart so both stages sweep the confined water column cleanly!
    stations = (
        (BLADE_R0, 0.068, 0.017, 45.0, -0.018),
        (0.165,    0.098, 0.015, 36.0, -0.004),
        (0.235,    0.120, 0.013, 28.0,  0.010),
        (0.278,    0.112, 0.010, 23.0,  0.018),
        (BLADE_R1, 0.072, 0.008, 20.0,  0.020),
    )

    def blade_section(angle, z_center, st):
        r, hc, ht, pitch_deg, zs = st
        ca, sa = math.cos(angle), math.sin(angle)
        rad = (ca, sa, 0.0)
        tang = (-sa, ca, 0.0)
        p_rad = math.radians(pitch_deg)
        cp, sp = math.cos(p_rad), math.sin(p_rad)
        c_vec = add(mul(tang, cp), mul(Z, sp))
        n_vec = add(mul(tang, -sp), mul(Z, cp))
        center = (r * ca, r * sa, z_center + zs)
        le = add(center, mul(c_vec, -hc))
        te = add(center, mul(c_vec,  hc))
        mf = add(add(center, mul(c_vec, -hc * 0.12)), mul(n_vec,  ht))
        mb = add(add(center, mul(c_vec, -hc * 0.12)), mul(n_vec, -ht * 0.85))
        return (le, mf, te, mb), rad, c_vec, n_vec

    node.tint = f["blade_tint"]
    for z_stage, angle_off in ((STAGE1_Z, 0.0), (STAGE2_Z, math.pi / BLADE_COUNT)):
        for b in range(BLADE_COUNT):
            ba = angle_off + math.tau * b / BLADE_COUNT
            ring_data = [blade_section(ba, z_stage, st) for st in stations]
            for si in range(len(ring_data) - 1):
                (le0, mf0, te0, mb0), rad0, c0, n0 = ring_data[si]
                (le1, mf1, te1, mb1), rad1, c1, n1 = ring_data[si + 1]
                tip_gain = lerp(0.86, 1.14, si / (len(ring_data) - 2))
                q_f1 = [le0, mf0, mf1, le1]
                q_f2 = [mf0, te0, te1, mf1]
                node.face(q_f1, metal, uv_fit(q_f1, METAL_PLAIN, c0, rad0), 1.12 * tip_gain, out=add(n0, mul(c0, -0.3)))
                node.face(q_f2, metal, uv_fit(q_f2, METAL_PLAIN, c0, rad0), 1.00 * tip_gain, out=add(n0, mul(c0,  0.2)))
                q_b1 = [le0, mb0, mb1, le1]
                q_b2 = [mb0, te0, te1, mb1]
                node.face(q_b1, metal, uv_fit(q_b1, METAL_PLAIN, c0, rad0), 0.86 * tip_gain, out=add(mul(n0, -1.0), mul(c0, -0.3)))
                node.face(q_b2, metal, uv_fit(q_b2, METAL_PLAIN, c0, rad0), 0.78 * tip_gain, out=add(mul(n0, -1.0), mul(c0,  0.2)))

            (le, mf, te, mb), rad, c_v, n_v = ring_data[-1]
            node.face([le, mf, te, mb], metal, uv_fit([le, mf, te, mb], METAL_PLAIN, c_v, n_v), 1.12, out=rad)

    node.tint = (1.0, 1.0, 1.0)


def rotor_spin_animation(position):
    """Smooth 2-turn NodeAnimation around Z (CW from front, matching blade pitch)."""
    frames = b""
    for i in range(ANIM_FRAMES):
        angle = -ANIM_TURNS * math.tau * (i + 1) / ANIM_FRAMES
        half = 0.5 * angle
        quat = (0.0, 0.0, math.sin(half), math.cos(half))
        frame = (tm.vec3_msg(1, position)
                 + tm.quat_msg(2, quat)
                 + tm.vec3_msg(3, (1.0, 1.0, 1.0)))
        frames += tm.ld(3, frame)
    return [(10, tm.ld(1, b"Default") + tm.f32(2, ANIM_FPS) + frames)]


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


def build_turbine(faction):
    f = FACTIONS[faction]
    rng = random.Random(SEED)
    name = f"CompactPowerTurbine.{faction}.Model"
    root = Node(name, rng, parent=-1)
    build_dam_bulkhead_frame(root, f)
    build_side_and_top_walls(root, f)
    build_end_bulkheads_and_bore(root, f)
    build_cantilevered_nacelle(root, f)
    build_inlet_grate(root, f)

    rotor = Node(f"{name}#Rotor", rng, parent=0, position=ROTOR_POS)
    build_rotor(rotor, f)
    rotor.animation = rotor_spin_animation(ROTOR_POS)
    return [root, rotor], name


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


def validate(blob, name, faction):
    assert blob[0] == 0x78 and blob[1] == 0x9C, f"{name}: missing zlib header"
    model = tm.parse_model(zlib.decompress(blob))
    nodes = model["nodes"]
    assert len(nodes) == 2, f"{name}: expected 2 nodes, got {len(nodes)}"
    body, rotor = nodes
    assert body["parent"] == -1 and rotor["parent"] == 0
    assert tuple(body["scl"]) == (1.0, 1.0, 1.0)
    assert tuple(body["rot"]) == (0.0, 0.0, 0.0, 1.0)
    assert tuple(body["pos"]) == (0.0, 0.0, 0.0)
    assert tuple(rotor["scl"]) == (1.0, 1.0, 1.0)
    assert tuple(rotor["rot"]) == (0.0, 0.0, 0.0, 1.0)
    assert tuple(rotor["pos"]) == ROTOR_POS

    whitelist = material_whitelist(faction)
    total_verts = total_tris = 0
    mats = set()
    for node in nodes:
        vc = node["vc"]
        total_verts += vc
        for pname in ("position", "normal", "tangent", "color", "uv0"):
            p = node["props"][pname]
            assert len(p["data"]) == vc * tm.PROP_DIMS[pname]
            assert all(math.isfinite(x) for x in p["data"]), f"{name}: non-finite in {pname}"
        ns = node["props"]["normal"]["data"]
        for i in range(0, len(ns), 3):
            ln = math.sqrt(ns[i] ** 2 + ns[i + 1] ** 2 + ns[i + 2] ** 2)
            assert abs(ln - 1.0) < 1e-3, f"{name}: non-unit normal {ln}"
        uvs = node["props"]["uv0"]["data"]
        assert all(-1e-4 <= u <= 1.0 + 1e-4 for u in uvs), f"{name}: uv out of atlas"
        for mesh in node["meshes"]:
            mat = mesh["material"]
            mats.add(mat)
            if whitelist is not None:
                assert mat in whitelist, f"{name}: unknown material {mat}"
            idx = mesh["indices"]
            assert len(idx) % 3 == 0 and max(idx) < vc
            total_tris += len(idx) // 3

    # Body bounds: strictly 0..1 on X and Y, 0.000..2.000 on Z (flush rear + front shaft mating faces)
    bp = body["props"]["position"]["data"]
    xs, ys, zs = bp[0::3], bp[1::3], bp[2::3]
    assert -1e-4 <= min(xs) and max(xs) <= 1.0 + 1e-4, (min(xs), max(xs))
    assert -1e-4 <= min(ys) and max(ys) <= 1.0 + 1e-4, (min(ys), max(ys))
    assert abs(min(zs) - 0.0) < 1e-4 and abs(max(zs) - 2.0) < 1e-4, (min(zs), max(zs))

    # Front projection (z > 1.02) stays cleanly clear of X/Y tile edges so stacked/adjacent structures never clip
    for i in range(0, len(bp), 3):
        if bp[i + 2] > 1.02:
            assert 0.04 <= bp[i] <= 0.96 and 0.04 <= bp[i + 1] <= 0.96, (
                f"{name}: front nacelle vertex {(bp[i], bp[i+1], bp[i+2])} crowds tile edge")

    # Rotor bounds: blade tips stay clear of bore & barrel walls, shaft meets front bearing cleanly
    rp = rotor["props"]["position"]["data"]
    r_max = max(math.hypot(rp[i], rp[i + 1]) for i in range(0, len(rp), 3))
    rz_max = max(rp[2::3])
    assert r_max < BORE_R - 0.008, f"{name}: rotor radius {r_max} hits bore {BORE_R}"
    assert rz_max < FRONT_HUB_Z - 0.05, f"{name}: rotor {rz_max} exceeds front hub {FRONT_HUB_Z}"

    # Animation check: 120 frames, seamless wrap to identity quat (0,0,0,1)
    assert len(rotor["anims"]) == 1 and rotor["anims"][0][0] == 10
    frames = []
    for f_num, _, val in tm.fields(rotor["anims"][0][1]):
        if f_num == 3:
            frames.append(val)
    assert len(frames) == ANIM_FRAMES
    last_rot = None
    for f_num, _, val in tm.fields(frames[-1]):
        if f_num == 2:
            last_rot = tm.vec(val, 4)
    assert abs(last_rot[2]) < 1e-5 and abs(last_rot[3] - 1.0) < 1e-5, last_rot

    assert total_tris <= MAX_TRIS, f"{name}: {total_tris} tris exceeds budget {MAX_TRIS}"
    return total_verts, total_tris, sorted(mats), (min(xs), max(xs), min(ys), max(ys), min(zs), max(zs))


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=OUT_DEFAULT)
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for faction in FACTIONS:
        nodes1, name = build_turbine(faction)
        blob1 = serialize(nodes1, name)
        nodes2, _ = build_turbine(faction)
        blob2 = serialize(nodes2, name)
        assert blob1 == blob2, f"{name}: non-deterministic output"
        vc, tc, mats, bounds = validate(blob1, name, faction)
        out_path = args.out / f"CompactPowerTurbine.{faction}.Model.timbermesh"
        out_path.write_bytes(blob1)
        sha = hashlib.sha256(blob1).hexdigest()[:10]
        print(f"ok {faction}: verts={vc} tris={tc}/{MAX_TRIS} sha={sha} "
              f"bounds=({bounds[0]:.3f}..{bounds[1]:.3f}, {bounds[2]:.3f}..{bounds[3]:.3f}, "
              f"{bounds[4]:.3f}..{bounds[5]:.3f}) mats={mats}")


if __name__ == "__main__":
    main()
