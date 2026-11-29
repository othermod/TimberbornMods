#!/usr/bin/env python3
"""Textured software preview of a timbermesh model; needs no game or Blender.

Run from the mod root:

    python3 tools/render_model.py MODEL OUT.png [--views iso,front,side]
        [--frame N] [--scene flat|section|none] [--depth N] [--well]
        [--water H] [--size N] [--yaw D --pitch D --dist M] [--nocull]
        [--noshadow]

MODEL is a .timbermesh path. Atlases are read from the game install on
first use and cached under tools/render_out/. The lighting approximates
the game's; an in-game screenshot stays the ground truth.
"""

import argparse
import json
import math
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS.parent.parent / "tools"))
import timbermesh as tm  # noqa: E402

Image.MAX_IMAGE_PIXELS = None

GAME = Path(os.environ.get(
    "GAME_DATA",
    Path.home() / ".local/share/Steam/steamapps/common/Timberborn/Timberborn_Data"))
CACHE = TOOLS / "render_out"
MAPS = ("_MainTex", "_AmbientOcclusion")
VIEWS = {"iso": (35, 32), "front": (0, 10), "side": (90, 14), "back": (180, 20),
         "top": (35, 66), "low": (28, 8), "left": (-35, 14)}
SUN = np.array([-0.45, 0.80, -0.40])
SUN /= np.linalg.norm(SUN)
SHADOW_RES = 1024


# ---------------------------------------------------------------- atlases

def _table():
    path = CACHE / "materials.json"
    return json.loads(path.read_text()) if path.exists() else {}


def ensure_assets(materials):
    """Caches the atlas maps of these materials, reading the game install once."""
    table = _table()
    missing = set()
    for name in materials:
        entry = table.get(name)
        if entry is None or not all((CACHE / "tex" / f"{entry[m]}.png").exists()
                                    for m in MAPS if m in entry):
            missing.add(name)
    if not missing:
        return
    import UnityPy
    files = [GAME / "resources.assets"] + sorted(GAME.glob("sharedassets*.assets"))
    env = UnityPy.load(*map(str, files))
    byid = {o.path_id: o for o in env.objects}
    (CACHE / "tex").mkdir(parents=True, exist_ok=True)
    for obj in env.objects:
        if obj.type.name != "Material":
            continue
        data = obj.read()
        if data.m_Name not in missing:
            continue
        entry = {"tint": [1.0, 1.0, 1.0], "cutout": False}
        for name, val in data.m_SavedProperties.m_Colors:
            if name == "_Color":
                entry["tint"] = [val.r, val.g, val.b]
        for name, val in data.m_SavedProperties.m_Floats:
            if name == "_CutoutWithAlpha":
                entry["cutout"] = val > 0.5
        for item in data.m_SavedProperties.m_TexEnvs:
            name, slot = (item.first, item.second) if hasattr(item, "first") else item
            if name not in MAPS or not slot.m_Texture.path_id:
                continue
            tex = byid[slot.m_Texture.path_id].read()
            path = CACHE / "tex" / f"{tex.m_Name}.png"
            if not path.exists():
                tex.image.save(path)
            entry[name] = tex.m_Name
        table[data.m_Name] = entry
    (CACHE / "materials.json").write_text(json.dumps(table, indent=1, sort_keys=True))


def _noise(size, seed):
    rng = np.random.default_rng(seed)
    out, amp = np.zeros((size, size), np.float32), 1.0
    for octave in range(4):
        n = 2 ** (octave + 2)
        base = rng.random((n, n)).astype(np.float32)
        out += amp * np.asarray(Image.fromarray(base).resize((size, size), Image.BICUBIC))
        amp *= 0.55
    return out / 1.73


def _flat(color):
    image = np.ones((4, 4, 4), np.float32)
    image[:, :, :3] = color
    return image


def _grass():
    n = _noise(256, 3)
    image = np.ones((256, 256, 4), np.float32)
    image[:, :, 0] = 0.50 + 0.22 * n
    image[:, :, 1] = 0.64 + 0.22 * n
    image[:, :, 2] = 0.20 + 0.14 * n
    return image


def _path():
    n = _noise(256, 5)
    image = np.ones((256, 256, 4), np.float32)
    for channel, base in enumerate((0.80, 0.72, 0.56)):
        image[:, :, channel] = base + 0.10 * n
    yy, xx = np.mgrid[0:256, 0:256]
    for cy, cx in ((64, 64), (192, 192), (192, 64), (64, 192)):
        pebble = ((xx - cx) / 12.0) ** 2 + ((yy - cy) / 8.0) ** 2
        image[pebble < 1.0, :3] = (0.52, 0.42, 0.28)
    return image


class Atlas:
    """Mip pyramids over the cached atlases plus the procedural ground maps."""

    def __init__(self):
        self.levels = {}

    def pyramid(self, source):
        """source: a cached atlas texture name or an RGBA float array."""
        key = source if isinstance(source, str) else id(source)
        if key not in self.levels:
            if isinstance(source, str):
                raw = Image.open(CACHE / "tex" / f"{source}.png").convert("RGBA")
                image = np.asarray(raw).astype(np.float32) / 255.0
            else:
                image = source
            chain = [np.ascontiguousarray(image)]
            while min(chain[-1].shape[:2]) > 4:
                h, w = chain[-1].shape[0] // 2, chain[-1].shape[1] // 2
                chain.append(np.ascontiguousarray(
                    chain[-1][:2 * h, :2 * w].reshape(h, 2, w, 2, -1).mean(axis=(1, 3))))
            self.levels[key] = chain
        return self.levels[key]

    def entry(self, material, procedural):
        """Returns {albedo, tint, cutout, ao}, or None for an unknown material."""
        if material in procedural:
            return {"albedo": procedural[material], "tint": [1.0, 1.0, 1.0], "cutout": False, "ao": None}
        entry = _table().get(material)
        if entry is None or "_MainTex" not in entry:
            return None
        return {"albedo": entry["_MainTex"], "tint": entry["tint"], "cutout": entry["cutout"],
                "ao": entry.get("_AmbientOcclusion")}


def _bilinear(image, u, v):
    """Samples an RGBA float image at uv (u right, v up); wraps outside 0..1."""
    h, w = image.shape[:2]
    x, y = u * w - 0.5, (1.0 - v) * h - 0.5
    x0, y0 = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
    fx, fy = (x - x0)[:, None], (y - y0)[:, None]
    x0, y0, x1, y1 = x0 % w, y0 % h, (x0 + 1) % w, (y0 + 1) % h
    return (image[y0, x0] * (1 - fx) * (1 - fy) + image[y0, x1] * fx * (1 - fy)
            + image[y1, x0] * (1 - fx) * fy + image[y1, x1] * fx * fy)


# ---------------------------------------------------------------- geometry

class Geo:
    """A world-space triangle soup with per-vertex uv, color, and material."""

    def __init__(self, arrays=None):
        self.pos, self.nrm, self.uv, self.col, self.tri, self.mat = [], [], [], [], [], []
        self.count = 0
        if arrays is not None:
            pos, nrm, uv, col, tri, mat = arrays
            self.add(pos, nrm, uv, tri, mat, col)

    def add(self, pos, nrm, uv, tri, material, col=None):
        """pos, nrm, uv: per vertex; tri: (n, 3); material: one name or per triangle."""
        pos = np.asarray(pos, np.float64).reshape(-1, 3)
        tri = np.asarray(tri, np.int64).reshape(-1, 3)
        self.pos.append(pos)
        self.nrm.append(np.asarray(nrm, np.float64).reshape(-1, 3))
        self.uv.append(np.asarray(uv, np.float64).reshape(-1, 2))
        col = np.ones((len(pos), 3)) if col is None else np.asarray(col, np.float64)
        if col.ndim == 0:
            col = np.full((len(pos), 3), float(col))
        self.col.append(np.array(np.broadcast_to(col.reshape(-1, 3), (len(pos), 3))))
        self.tri.append(tri + self.count)
        names = [material] * len(tri) if isinstance(material, str) else list(material)
        self.mat.extend(names)
        self.count += len(pos)

    def face(self, corners, material, col=1.0, uv_scale=None):
        """A convex polygon in front-face order: cross(b - a, c - a) is the normal."""
        c = np.asarray(corners, np.float64)
        n = np.cross(c[1] - c[0], c[2] - c[0])
        n /= np.linalg.norm(n)
        uv = ([(p[0] * uv_scale, p[2] * uv_scale) for p in c] if uv_scale
              else [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)][:len(c)])
        self.add(c, np.tile(n, (len(c), 1)), uv,
                 [(0, i, i + 1) for i in range(1, len(c) - 1)], material, col)

    def arrays(self):
        return (np.concatenate(self.pos), np.concatenate(self.nrm), np.concatenate(self.uv),
                np.concatenate(self.col), np.concatenate(self.tri), np.array(self.mat))


def box(geo, lo, hi, material, tones, uv_scale=1.0):
    """An axis-aligned box with outward-wound faces; tones: top, front, back, left, right, bottom."""
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    top, front, back, left, right, bottom = tones
    geo.face([(x0, y1, z0), (x0, y1, z1), (x1, y1, z1), (x1, y1, z0)], material, top, uv_scale)
    geo.face([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)], material, bottom, uv_scale)
    geo.face([(x0, y0, z0), (x0, y1, z0), (x1, y1, z0), (x1, y0, z0)], material, front, uv_scale)
    geo.face([(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], material, back, uv_scale)
    geo.face([(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)], material, left, uv_scale)
    geo.face([(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)], material, right, uv_scale)


def _rotation(q):
    x, y, z, w = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def node_frames(node):
    """The transforms of a node's NodeAnimation, or None when it has none."""
    for number, raw in node["anims"]:
        if number != 10:
            continue
        frames = []
        for field, _, value in tm.fields(raw):
            if field == 3:
                frame = {}
                for sub, _, item in tm.fields(value):
                    if sub == 1:
                        frame["pos"] = tm.vec(item, 3)
                    elif sub == 2:
                        frame["rot"] = tm.vec(item, 4)
                    elif sub == 3:
                        frame["scl"] = tm.vec(item, 3)
                frames.append(frame)
        return frames
    return None


def load(path, frame=None):
    """Returns (arrays, [(node name, world matrix, world origin)])."""
    model = tm.read_timbermesh(path)
    geo, world, nodes = Geo(), [], []
    for node in model["nodes"]:
        pos, rot, scl = list(node["pos"]), list(node["rot"]), list(node["scl"])
        frames = node_frames(node)
        if frames and frame is not None:
            current = frames[frame % len(frames)]
            pos = current.get("pos", [0.0, 0.0, 0.0])
            rot = current.get("rot", [0.0, 0.0, 0.0, 0.0])
            scl = current.get("scl", [0.0, 0.0, 0.0])
        local = _rotation(rot if any(rot) else [0.0, 0.0, 0.0, 1.0]) @ np.diag(
            scl if any(scl) else [1.0, 1.0, 1.0])
        if node["parent"] < 0:
            matrix, origin = local, np.zeros(3)
        else:
            parent_matrix, parent_origin = world[node["parent"]]
            matrix, origin = parent_matrix @ local, parent_origin + parent_matrix @ np.array(pos)
        world.append((matrix, origin))
        nodes.append((node["name"], matrix, origin))
        props = node["props"]
        if "position" not in props:
            continue
        col = (np.array(props["color"]["data"]).reshape(-1, 4)[:, :3] if "color" in props else None)
        for mesh in node["meshes"]:
            geo.add(np.array(props["position"]["data"]).reshape(-1, 3) @ matrix.T + origin,
                    np.array(props["normal"]["data"]).reshape(-1, 3) @ matrix.T,
                    np.array(props["uv0"]["data"]).reshape(-1, 2),
                    np.array(mesh["indices"]).reshape(-1, 3), mesh["material"] or "", col)
    return geo.arrays(), nodes


# ---------------------------------------------------------------- scenes

def ground(geo, scene, depth, path):
    """Flat grass, or a voxel section cut one cell in front of the footprint."""
    if scene == "none":
        return
    if scene == "flat":
        e = 60
        geo.face([(-e, 0, -e), (-e, 0, 3 + e), (3 + e, 0, 3 + e), (3 + e, 0, -e)], "GRASS",
                 uv_scale=1.0)
    else:
        depth = max(1, depth)
        solid = {(x, y, z) for x in range(-3, 6) for z in range(0, 7) for y in range(-depth, 0)
                 if not (z < 1 or (x == 1 and z == 1))}
        for x, y, z in sorted(solid):
            if (x, y + 1, z) not in solid:
                geo.face([(x, y + 1, z), (x, y + 1, z + 1), (x + 1, y + 1, z + 1), (x + 1, y + 1, z)],
                         "GRASS", uv_scale=1.0)
            walls = (
                ((x, y, z - 1), [(x, y, z), (x, y + 1, z), (x + 1, y + 1, z), (x + 1, y, z)], 0.78),
                ((x, y, z + 1), [(x, y, z + 1), (x + 1, y, z + 1), (x + 1, y + 1, z + 1), (x, y + 1, z + 1)], 0.9),
                ((x - 1, y, z), [(x, y, z), (x, y, z + 1), (x, y + 1, z + 1), (x, y + 1, z)], 0.86),
                ((x + 1, y, z), [(x + 1, y, z), (x + 1, y + 1, z), (x + 1, y + 1, z + 1), (x + 1, y, z + 1)], 0.66),
                ((x, y - 1, z), [(x, y, z), (x + 1, y, z), (x + 1, y, z + 1), (x, y, z + 1)], 0.5),
            )
            for neighbor, corners, tone in walls:
                if neighbor not in solid:
                    geo.face(corners, "ROCK", tone, uv_scale=0.4)
    for x, z in path:
        geo.face([(x, 0.004, z), (x, 0.004, z + 1), (x + 1, 0.004, z + 1), (x + 1, 0.004, z)],
                 "PATH", uv_scale=1.0)


def well_extras(geo, water, nodes):
    """The pump's liquid disc at height `water` and a sitting-spot marker."""
    center = np.array([1.5, water, 1.5])
    n = 14
    ring = [np.array([1.5 + math.cos(2 * math.pi * i / n) * 0.62, water,
                      1.5 + math.sin(2 * math.pi * i / n) * 0.62]) for i in range(n)]
    for i in range(n):
        geo.face([center, ring[(i + 1) % n], ring[i]], "WATER")
    for name, _, origin in nodes:
        if name.startswith("#Slot"):
            x, y, z = origin
            box(geo, (x - 0.16, y, z - 0.13), (x + 0.16, y + 0.46, z + 0.15), "MARKER",
                (0.95, 0.85, 0.9, 0.9, 0.75, 0.6))


# ---------------------------------------------------------------- rasterizer

class Lens:
    """A square perspective view."""

    def __init__(self, eye, target, fov, size):
        self.eye = np.array(eye, np.float64)
        forward = np.array(target, np.float64) - self.eye
        self.f = forward / np.linalg.norm(forward)
        self.r = np.cross([0.0, 1.0, 0.0], self.f)
        self.r /= np.linalg.norm(self.r)
        self.u = np.cross(self.f, self.r)
        self.focal = (size / 2) / math.tan(math.radians(fov) / 2)
        self.width = self.height = size

    def project(self, points):
        d = points - self.eye
        z = d @ self.f
        safe = np.where(np.abs(z) < 1e-6, 1e-6, z)
        return np.stack([self.width / 2 + (d @ self.r) / safe * self.focal,
                         self.height / 2 - (d @ self.u) / safe * self.focal], axis=-1), z


class Ortho:
    """A square directional view, for the shadow pass."""

    def __init__(self, origin, forward, size):
        self.eye = np.array(origin, np.float64)
        self.f = np.array(forward, np.float64) / np.linalg.norm(forward)
        up = [0.0, 1.0, 0.0] if abs(self.f[1]) < 0.95 else [1.0, 0.0, 0.0]
        self.r = np.cross(up, self.f)
        self.r /= np.linalg.norm(self.r)
        self.u = np.cross(self.f, self.r)
        self.scale = SHADOW_RES / size
        self.width = self.height = SHADOW_RES

    def project(self, points):
        d = points - self.eye
        return np.stack([self.width / 2 + (d @ self.r) * self.scale,
                          self.height / 2 - (d @ self.u) * self.scale], axis=-1), d @ self.f


def rasterize(arrays, lens, fragment=None, cull=True):
    """Z-buffers the soup; fragment(t, y, x, barycentric, depth) shades the survivors."""
    pos, nrm, uv, col, tri, mat = arrays
    depth = np.full((lens.height, lens.width), np.inf)
    corners = pos[tri]
    facing = np.einsum("ij,ij->i", np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0]),
                       lens.eye - corners[:, 0])
    keep = ~((facing <= 1e-12) & cull)
    screen, view_z = lens.project(corners.reshape(-1, 3))
    screen, view_z = screen.reshape(-1, 3, 2), view_z.reshape(-1, 3)
    for t in range(len(tri)):
        if not keep[t] or np.any(view_z[t] <= 0.02):
            continue
        (x0, y0), (x1, y1), (x2, y2) = screen[t]
        minx = max(0, int(math.floor(min(x0, x1, x2))))
        maxx = min(lens.width - 1, int(math.ceil(max(x0, x1, x2))))
        miny = max(0, int(math.floor(min(y0, y1, y2))))
        maxy = min(lens.height - 1, int(math.ceil(max(y0, y1, y2))))
        if maxx < minx or maxy < miny:
            continue
        area = (x1 - x0) * (y2 - y0) - (x2 - x0) * (y1 - y0)
        if abs(area) < 1e-9:
            continue
        gx, gy = np.meshgrid(np.arange(minx, maxx + 1) + 0.5, np.arange(miny, maxy + 1) + 0.5)
        sign = 1.0 if area > 0 else -1.0
        b0 = sign * ((x1 - gx) * (y2 - gy) - (x2 - gx) * (y1 - gy)) / abs(area)
        b1 = sign * ((x2 - gx) * (y0 - gy) - (x0 - gx) * (y2 - gy)) / abs(area)
        b2 = 1.0 - b0 - b1
        inside = (b0 >= -1e-7) & (b1 >= -1e-7) & (b2 >= -1e-7)
        if not inside.any():
            continue
        z = 1.0 / np.maximum(b0 / view_z[t, 0] + b1 / view_z[t, 1] + b2 / view_z[t, 2], 1e-9)
        sub = depth[miny:maxy + 1, minx:maxx + 1]
        zi = z[inside]
        yy, xx = np.nonzero(inside)
        closer = zi < sub[yy, xx]
        if not closer.any():
            continue
        b0i, b1i = b0[inside][closer], b1[inside][closer]
        yy, xx, zi = yy[closer], xx[closer], zi[closer]
        sub[yy, xx] = zi
        if fragment is not None:
            fragment(t, miny + yy, minx + xx, np.stack([b0i, b1i, 1.0 - b0i - b1i], axis=1), zi)


def srgb_to_lin(c):
    return np.power(np.maximum(c, 0.0), 2.2)


def _mip_level(pos, uv, ids, lens, chain):
    screen, _ = lens.project(pos[ids])
    h, w = chain[0].shape[:2]
    a = np.array([[screen[1, 0] - screen[0, 0], screen[2, 0] - screen[0, 0]],
                  [screen[1, 1] - screen[0, 1], screen[2, 1] - screen[0, 1]]])
    d = np.array([[uv[ids[1], 0] - uv[ids[0], 0], uv[ids[2], 0] - uv[ids[0], 0]],
                  [uv[ids[1], 1] - uv[ids[0], 1], uv[ids[2], 1] - uv[ids[0], 1]]])
    pixels = abs(np.linalg.det(a))
    if pixels < 1e-9:
        return len(chain) - 1
    texels = abs(np.linalg.det(d)) * h * w
    return int(np.clip(round(0.5 * math.log2(max(texels, 1e-12) / pixels)), 0, len(chain) - 1))


class Shade:
    """G-buffer filler, then lighting with one sun shadow map."""

    def __init__(self, arrays, lens, atlas, procedural, shadows):
        self.a, self.lens, self.atlas = arrays, lens, atlas
        self.procedural, self.shadows = procedural, shadows
        size = lens.height
        self.albedo = np.zeros((size, size, 3))
        self.normal = np.zeros((size, size, 3))
        self.world = np.zeros((size, size, 3))
        self.cover = np.zeros((size, size), bool)
        self.level_cache = {}
        self.fallback = {"albedo": _flat((0.75, 0.12, 0.45)), "tint": [1.0, 1.0, 1.0],
                         "cutout": False, "ao": None}

    def __call__(self, t, y, x, b, z):
        pos, nrm, uv, col, tri, mat = self.a
        ids = tri[t]
        corners = pos[ids]
        w = b / ((corners - self.lens.eye) @ self.lens.f)
        w /= w.sum(axis=1, keepdims=True)
        pw, nw = w @ corners, w @ nrm[ids]
        uw, cw = w @ uv[ids], w @ col[ids]
        entry = self.atlas.entry(mat[t], self.procedural) or self.fallback
        chain = self.atlas.pyramid(entry["albedo"])
        if t not in self.level_cache:
            self.level_cache[t] = _mip_level(pos, uv, ids, self.lens, chain)
        level = self.level_cache[t]
        rgba = _bilinear(chain[level], uw[:, 0], uw[:, 1])
        if entry["cutout"]:
            keep = rgba[:, 3] >= 0.5
            if not keep.any():
                return
            y, x, pw, nw, cw, rgba, uw = (v[keep] for v in (y, x, pw, nw, cw, rgba, uw))
        alb = rgba[:, :3] * np.array(entry["tint"])
        if entry["ao"]:
            alb = alb * _bilinear(self.atlas.pyramid(entry["ao"])[level], uw[:, 0], uw[:, 1])[:, :1]
        self.albedo[y, x] = alb * cw
        self.normal[y, x] = nw
        self.world[y, x] = pw
        self.cover[y, x] = True

    def render(self):
        n = self.normal.copy()
        length = np.linalg.norm(n, axis=2, keepdims=True)
        n = np.divide(n, length, out=np.zeros_like(n), where=length > 1e-9)
        ndl = np.clip(n @ SUN, 0.0, 1.0)
        shadow = self._shadow(ndl) if self.shadows else 1.0
        light = 0.27 + 0.25 * (0.5 + 0.5 * n[:, :, 1]) + 0.95 * ndl * shadow
        lin = np.where(self.cover[:, :, None], srgb_to_lin(self.albedo) * light[:, :, None],
                       np.array([0.62, 0.80, 0.70]))
        return (np.clip(1.08 * lin, 0, 1) ** (1 / 2.2) * 255).astype(np.uint8)

    def _shadow(self, ndl):
        pos, tri = self.a[0], self.a[4]
        points = pos[tri].reshape(-1, 3)
        center = points.mean(axis=0)
        radius = float(np.linalg.norm(points - center, axis=1).max())
        ortho = Ortho(center + SUN * (radius + 4.0), -SUN, 2 * radius * 1.02)
        smap = np.full((SHADOW_RES, SHADOW_RES), np.inf)

        def store(t, y, x, b, z):
            smap[y, x] = z

        rasterize(self.a, ortho, store, cull=True)
        d = self.world - ortho.eye
        sx = np.clip((SHADOW_RES / 2 + (d @ ortho.r) * ortho.scale).astype(np.int64), 0, SHADOW_RES - 1)
        sy = np.clip((SHADOW_RES / 2 - (d @ ortho.u) * ortho.scale).astype(np.int64), 0, SHADOW_RES - 1)
        bias = 0.012 + 0.05 * np.sqrt(np.clip(1 - ndl * ndl, 0, 1))
        lit = ((d @ ortho.f) - bias) <= smap[sy, sx]
        lit[~self.cover] = True
        return lit.astype(np.float64)


# ---------------------------------------------------------------- main

def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("model")
    parser.add_argument("out")
    parser.add_argument("--views", default="iso", help="comma list of names or yaw/pitch pairs")
    parser.add_argument("--frame", type=int, default=None, help="NodeAnimation frame to pose")
    parser.add_argument("--scene", default="flat", choices=("flat", "section", "none"))
    parser.add_argument("--depth", type=int, default=3, help="shaft depth of the section scene")
    parser.add_argument("--well", action="store_true", help="liquid disc, path, sitting-spot marker")
    parser.add_argument("--water", type=float, default=0.7, help="liquid disc height, 0 hides it")
    parser.add_argument("--size", type=int, default=760)
    parser.add_argument("--yaw", type=float, default=None)
    parser.add_argument("--pitch", type=float, default=None)
    parser.add_argument("--dist", type=float, default=9.5)
    parser.add_argument("--fov", type=float, default=30.0)
    parser.add_argument("--target", default="1.5,1.15,1.5")
    parser.add_argument("--ss", type=int, default=2, help="supersampling factor")
    parser.add_argument("--nocull", action="store_true")
    parser.add_argument("--noshadow", action="store_true")
    args = parser.parse_args()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    (CACHE / "tex").mkdir(parents=True, exist_ok=True)
    arrays, nodes = load(Path(args.model), args.frame)
    geo = Geo(arrays)
    procedural = {"GRASS": _grass(), "PATH": _path(), "ROCK": "CliffDetail",
                  "MARKER": _flat((0.96, 0.84, 0.50)), "WATER": _flat((0.36, 0.62, 0.66))}
    path = [(1, z) for z in (-1, -2, -3, -4)] if args.well and args.scene == "flat" else []
    ground(geo, args.scene, args.depth, path)
    if args.well:
        well_extras(geo, args.water, nodes)
    arrays = geo.arrays()
    used = set(arrays[5])
    ensure_assets(sorted(used - set(procedural)) + (["WaterSource"] if "ROCK" in used else []))
    atlas = Atlas()
    target = np.array([float(v) for v in args.target.split(",")])
    tiles = []
    for view in args.views.split(","):
        yaw, pitch = VIEWS[view] if view in VIEWS else (float(v) for v in view.split("/"))
        yaw = args.yaw if args.yaw is not None else yaw
        pitch = args.pitch if args.pitch is not None else pitch
        yaw, pitch = math.radians(yaw), math.radians(pitch)
        direction = np.array([math.sin(yaw) * math.cos(pitch), math.sin(pitch),
                              -math.cos(yaw) * math.cos(pitch)])
        lens = Lens(target + direction * args.dist, target, args.fov, args.size * args.ss)
        shade = Shade(arrays, lens, atlas, procedural, not args.noshadow)
        rasterize(arrays, lens, shade, cull=not args.nocull)
        image = Image.fromarray(shade.render()).resize((args.size, args.size), Image.LANCZOS)
        ImageDraw.Draw(image).text((8, 6), f"{view} frame {args.frame}", fill=(255, 255, 255))
        tiles.append(image)
    sheet = Image.new("RGB", (args.size * len(tiles), args.size))
    for i, tile in enumerate(tiles):
        sheet.paste(tile, (i * args.size, 0))
    sheet.save(out)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
