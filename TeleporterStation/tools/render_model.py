#!/usr/bin/env python3
"""Textured software preview of a 1x1 TeleporterStation timbermesh model.

Run from the mod root:

    python3 tools/render_model.py MODEL OUT.png [--views iso,front,side,top]
        [--hide NodeA,NodeB] [--horizon R,G,B] [--burst R,G,B]
        [--path] [--size N] [--dist M] [--target X,Y,Z] [--frame N]

Uses cached vanilla atlas textures from tools/render_out/ (falling back to
../DeepWell/tools/render_out/ if already extracted there). Lighting approximates
Timberborn's; an in-game screenshot remains the ground truth for final color.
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
ALT_CACHE = TOOLS.parent.parent / "DeepWell" / "tools" / "render_out"
MAPS = ("_MainTex", "_AmbientOcclusion")
VIEWS = {
    "iso": (35, 30),
    "iso2": (-35, 28),
    "front": (0, 12),
    "side": (90, 16),
    "back": (180, 22),
    "top": (25, 68),
    "low": (25, 8),
}
SUN = np.array([-0.45, 0.80, -0.40])
SUN /= np.linalg.norm(SUN)
SHADOW_RES = 1024
HORIZON_TEXEL = np.array([0.757, 0.706, 0.663])


def _cache_root():
    if (CACHE / "materials.json").exists():
        return CACHE
    if (ALT_CACHE / "materials.json").exists():
        return ALT_CACHE
    return CACHE


def _table():
    path = _cache_root() / "materials.json"
    return json.loads(path.read_text()) if path.exists() else {}


def _tex_path(name):
    for root in (CACHE, ALT_CACHE):
        p = root / "tex" / f"{name}.png"
        if p.exists():
            return p
    return CACHE / "tex" / f"{name}.png"


def ensure_assets(materials):
    """Caches the atlas maps of these materials, reading the game install once."""
    table = _table()
    missing = set()
    for name in materials:
        entry = table.get(name)
        if entry is None or not all(_tex_path(entry[m]).exists()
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
    image[:, :, 0] = 0.46 + 0.20 * n
    image[:, :, 1] = 0.60 + 0.20 * n
    image[:, :, 2] = 0.19 + 0.12 * n
    return image


def _path():
    n = _noise(256, 5)
    image = np.ones((256, 256, 4), np.float32)
    for channel, base in enumerate((0.74, 0.65, 0.49)):
        image[:, :, channel] = base + 0.10 * n
    yy, xx = np.mgrid[0:256, 0:256]
    for cy, cx in ((52, 58), (196, 188), (184, 62), (66, 198), (128, 128)):
        pebble = ((xx - cx) / 10.0) ** 2 + ((yy - cy) / 7.0) ** 2
        image[pebble < 1.0, :3] = (0.50, 0.41, 0.28)
    return image


class Atlas:
    def __init__(self):
        self.levels = {}

    def pyramid(self, source):
        key = source if isinstance(source, str) else id(source)
        if key not in self.levels:
            if isinstance(source, str):
                raw = Image.open(_tex_path(source)).convert("RGBA")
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
        if material in procedural:
            return {"albedo": procedural[material], "tint": [1.0, 1.0, 1.0],
                    "cutout": False, "ao": None}
        entry = _table().get(material)
        if entry is None or "_MainTex" not in entry:
            return None
        return {"albedo": entry["_MainTex"], "tint": entry["tint"],
                "cutout": entry["cutout"], "ao": entry.get("_AmbientOcclusion")}


def _bilinear(image, u, v):
    h, w = image.shape[:2]
    x, y = u * w - 0.5, (1.0 - v) * h - 0.5
    x0, y0 = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
    fx, fy = (x - x0)[:, None], (y - y0)[:, None]
    x0, y0, x1, y1 = x0 % w, y0 % h, (x0 + 1) % w, (y0 + 1) % h
    return (image[y0, x0] * (1 - fx) * (1 - fy) + image[y0, x1] * fx * (1 - fy)
            + image[y1, x0] * (1 - fx) * fy + image[y1, x1] * fx * fy)


class Geo:
    def __init__(self):
        self.pos, self.nrm, self.uv, self.col, self.emit, self.tri, self.mat = [], [], [], [], [], [], []
        self.count = 0

    def add(self, pos, nrm, uv, tri, material, col=None, emit=None):
        pos = np.asarray(pos, np.float64).reshape(-1, 3)
        tri = np.asarray(tri, np.int64).reshape(-1, 3)
        self.pos.append(pos)
        self.nrm.append(np.asarray(nrm, np.float64).reshape(-1, 3))
        self.uv.append(np.asarray(uv, np.float64).reshape(-1, 2))
        col = np.ones((len(pos), 3)) if col is None else np.asarray(col, np.float64)
        if col.ndim == 0:
            col = np.full((len(pos), 3), float(col))
        self.col.append(np.array(np.broadcast_to(col.reshape(-1, 3), (len(pos), 3))))
        emit = np.zeros((len(pos), 3)) if emit is None else np.asarray(emit, np.float64)
        self.emit.append(np.array(np.broadcast_to(emit.reshape(-1, 3), (len(pos), 3))))
        self.tri.append(tri + self.count)
        names = [material] * len(tri) if isinstance(material, str) else list(material)
        self.mat.extend(names)
        self.count += len(pos)

    def face(self, corners, material, col=1.0, uv_scale=None):
        c = np.asarray(corners, np.float64)
        n = np.cross(c[1] - c[0], c[2] - c[0])
        n /= np.linalg.norm(n)
        uv = ([(p[0] * uv_scale, p[2] * uv_scale) for p in c] if uv_scale
              else [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)][:len(c)])
        self.add(c, np.tile(n, (len(c), 1)), uv,
                 [(0, i, i + 1) for i in range(1, len(c) - 1)], material, col)

    def arrays(self):
        return (np.concatenate(self.pos), np.concatenate(self.nrm), np.concatenate(self.uv),
                np.concatenate(self.col), np.concatenate(self.emit),
                np.concatenate(self.tri), np.array(self.mat))


def _rotation(q):
    x, y, z, w = q
    return np.array([
        [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
        [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
        [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def node_frames(node):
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


def load(path, frame=None, hide=frozenset(), horizon_color=None, burst_color=None):
    model = tm.read_timbermesh(path)
    geo, world, hidden = Geo(), [], []
    for idx, node in enumerate(model["nodes"]):
        name = node["name"]
        parent = node["parent"]
        is_hidden = (name in hide) or (parent >= 0 and hidden[parent])
        hidden.append(is_hidden)
        pos, rot, scl = list(node["pos"]), list(node["rot"]), list(node["scl"])
        frames = node_frames(node)
        if frames and frame is not None:
            current = frames[frame % len(frames)]
            pos = current.get("pos", [0.0, 0.0, 0.0])
            rot = current.get("rot", [0.0, 0.0, 0.0, 0.0])
            scl = current.get("scl", [0.0, 0.0, 0.0])
        local = _rotation(rot if any(rot) else [0.0, 0.0, 0.0, 1.0]) @ np.diag(
            scl if any(scl) else [1.0, 1.0, 1.0])
        if parent < 0:
            matrix, origin = local, np.zeros(3)
        else:
            parent_matrix, parent_origin = world[parent]
            matrix, origin = parent_matrix @ local, parent_origin + parent_matrix @ np.array(pos)
        world.append((matrix, origin))
        if is_hidden:
            continue
        props = node["props"]
        if "position" not in props or node["vc"] == 0:
            continue
        col = (np.array(props["color"]["data"]).reshape(-1, 4)[:, :3]
               if "color" in props else np.ones((node["vc"], 3)))
        emit = np.zeros((node["vc"], 3))
        if horizon_color is not None and name == "Horizon":
            tinted = (horizon_color * 0.44) / HORIZON_TEXEL
            col = col * tinted
            emit = np.broadcast_to(horizon_color * 0.22, col.shape).copy()
        elif horizon_color is not None and name in ("ShimmerA", "ShimmerB"):
            sc = (horizon_color * 0.86 + np.array([0.14, 0.14, 0.14])) * 0.66
            col = col * (sc / HORIZON_TEXEL)
            emit = np.broadcast_to(horizon_color * 0.34, col.shape).copy()
        elif horizon_color is not None and name.startswith("Wave"):
            # preview staggered radii for Wave0..Wave3 when Splash is shown
            idx = int(name[4:]) if name[4:].isdigit() else 0
            u = max(0.08, 0.82 - idx * 0.22)
            spread = 1.0 - (1.0 - u) ** 1.55
            xy = 0.10 + (0.98 - 0.10) * spread
            env = (math.sin(math.pi * u) ** 0.75) * (1.0 - 0.30 * u)
            z_sc = 0.10 + (1.35 * (1.0 - idx * 0.14) - 0.10) * env
            matrix = matrix @ np.diag([xy, xy, z_sc])
            wc = (horizon_color * 0.76 + np.array([0.24, 0.24, 0.24])) * 0.82
            col = col * (wc / HORIZON_TEXEL)
            emit = np.broadcast_to(horizon_color * 0.42, col.shape).copy()
        for mesh in node["meshes"]:
            mat = mesh["material"] or ""
            m_col, m_emit = col, emit
            if burst_color is not None and name.startswith("RingGlow"):
                tinted = burst_color / HORIZON_TEXEL
                m_col = col * tinted
                m_emit = np.broadcast_to(burst_color * 0.85, col.shape).copy()
            geo.add(np.array(props["position"]["data"]).reshape(-1, 3) @ matrix.T + origin,
                    np.array(props["normal"]["data"]).reshape(-1, 3) @ matrix.T,
                    np.array(props["uv0"]["data"]).reshape(-1, 2),
                    np.array(mesh["indices"]).reshape(-1, 3), mat, m_col, m_emit)
    return geo


def add_ground(geo, path_under=False, approach_path=True):
    e = 18
    geo.face([(-e, 0, -e), (-e, 0, 1 + e), (1 + e, 0, 1 + e), (1 + e, 0, -e)], "GRASS", uv_scale=1.0)
    if approach_path:
        for z in (-1, -2, -3):
            geo.face([(0.05, 0.008, z), (0.05, 0.008, z + 1),
                      (0.95, 0.008, z + 1), (0.95, 0.008, z)], "PATH", uv_scale=1.0)
    if path_under:
        # approximates the game's 0.04-high DirtPath tile under a RingPlatform
        y = 0.04
        geo.face([(0.0, y, 0.0), (0.0, y, 1.0), (1.0, y, 1.0), (1.0, y, 0.0)], "PATH", uv_scale=1.0)
        geo.face([(0.0, 0.0, 0.0), (0.0, y, 0.0), (1.0, y, 0.0), (1.0, 0.0, 0.0)], "PATH", 0.78, uv_scale=1.0)
        geo.face([(0.0, 0.0, 1.0), (1.0, 0.0, 1.0), (1.0, y, 1.0), (0.0, y, 1.0)], "PATH", 0.72, uv_scale=1.0)
        geo.face([(0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, y, 1.0), (0.0, y, 0.0)], "PATH", 0.75, uv_scale=1.0)
        geo.face([(1.0, 0.0, 0.0), (1.0, y, 0.0), (1.0, y, 1.0), (1.0, 0.0, 1.0)], "PATH", 0.75, uv_scale=1.0)


class Lens:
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
    pos, nrm, uv, col, emit, tri, mat = arrays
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
    def __init__(self, arrays, lens, atlas, procedural, shadows):
        self.a, self.lens, self.atlas = arrays, lens, atlas
        self.procedural, self.shadows = procedural, shadows
        size = lens.height
        self.albedo = np.zeros((size, size, 3))
        self.emit = np.zeros((size, size, 3))
        self.normal = np.zeros((size, size, 3))
        self.world = np.zeros((size, size, 3))
        self.cover = np.zeros((size, size), bool)
        self.level_cache = {}
        self.fallback = {"albedo": _flat((0.75, 0.12, 0.45)), "tint": [1.0, 1.0, 1.0],
                         "cutout": False, "ao": None}

    def __call__(self, t, y, x, b, z):
        pos, nrm, uv, col, emit, tri, mat = self.a
        ids = tri[t]
        corners = pos[ids]
        w = b / ((corners - self.lens.eye) @ self.lens.f)
        w /= w.sum(axis=1, keepdims=True)
        pw, nw = w @ corners, w @ nrm[ids]
        uw, cw, ew = w @ uv[ids], w @ col[ids], w @ emit[ids]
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
            y, x, pw, nw, cw, ew, rgba, uw = (v[keep] for v in (y, x, pw, nw, cw, ew, rgba, uw))
        alb = rgba[:, :3] * np.array(entry["tint"])
        if entry["ao"]:
            alb = alb * _bilinear(self.atlas.pyramid(entry["ao"])[level], uw[:, 0], uw[:, 1])[:, :1]
        self.albedo[y, x] = alb * cw
        self.emit[y, x] = ew
        self.normal[y, x] = nw
        self.world[y, x] = pw
        self.cover[y, x] = True

    def render(self):
        n = self.normal.copy()
        length = np.linalg.norm(n, axis=2, keepdims=True)
        n = np.divide(n, length, out=np.zeros_like(n), where=length > 1e-9)
        ndl = np.clip(n @ SUN, 0.0, 1.0)
        shadow = self._shadow(ndl) if self.shadows else 1.0
        light = 0.28 + 0.24 * (0.5 + 0.5 * n[:, :, 1]) + 0.92 * ndl * shadow
        lin = np.where(self.cover[:, :, None],
                       srgb_to_lin(self.albedo) * light[:, :, None] + srgb_to_lin(self.emit),
                       np.array([0.58, 0.76, 0.68]))
        return (np.clip(1.06 * lin, 0, 1) ** (1 / 2.2) * 255).astype(np.uint8)

    def _shadow(self, ndl):
        # focus shadow map tightly around the 1x1 building so shadows stay razor sharp
        center = np.array([0.5, 0.45, 0.5])
        radius = 1.65
        ortho = Ortho(center + SUN * 5.0, -SUN, 2 * radius)
        smap = np.full((SHADOW_RES, SHADOW_RES), np.inf)

        def store(t, y, x, b, z):
            smap[y, x] = z

        rasterize(self.a, ortho, store, cull=True)
        d = self.world - ortho.eye
        sx = np.clip((SHADOW_RES / 2 + (d @ ortho.r) * ortho.scale).astype(np.int64), 0, SHADOW_RES - 1)
        sy = np.clip((SHADOW_RES / 2 - (d @ ortho.u) * ortho.scale).astype(np.int64), 0, SHADOW_RES - 1)
        bias = 0.008 + 0.025 * np.sqrt(np.clip(1 - ndl * ndl, 0, 1))
        lit = ((d @ ortho.f) - bias) <= smap[sy, sx]
        lit[~self.cover] = True
        return lit.astype(np.float64)


def parse_rgb(text):
    if not text:
        return None
    return np.array([float(v) for v in text.split(",")], dtype=np.float64)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("model")
    parser.add_argument("out")
    parser.add_argument("--views", default="iso,front,side,top")
    parser.add_argument("--hide", default="", help="comma-separated node names to hide")
    parser.add_argument("--horizon", default="", help="R,G,B district color for Horizon+Arms")
    parser.add_argument("--burst", default="", help="R,G,B glow color for TransportRings")
    parser.add_argument("--path-under", action="store_true", help="render a 0.04-high DirtPath tile under 0..1")
    parser.add_argument("--no-ground", action="store_true")
    parser.add_argument("--frame", type=int, default=None)
    parser.add_argument("--size", type=int, default=520)
    parser.add_argument("--dist", type=float, default=2.65)
    parser.add_argument("--fov", type=float, default=30.0)
    parser.add_argument("--target", default="0.5,0.44,0.5")
    parser.add_argument("--ss", type=int, default=2)
    parser.add_argument("--noshadow", action="store_true")
    args = parser.parse_args()

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    hide = {s.strip() for s in args.hide.split(",") if s.strip()}
    geo = load(Path(args.model), args.frame, hide=hide,
               horizon_color=parse_rgb(args.horizon),
               burst_color=parse_rgb(args.burst))
    if not args.no_ground:
        add_ground(geo, path_under=args.path_under, approach_path=True)
    arrays = geo.arrays()
    procedural = {"GRASS": _grass(), "PATH": _path()}
    used = set(arrays[6])
    ensure_assets(sorted(used - set(procedural)))
    atlas = Atlas()
    target = np.array([float(v) for v in args.target.split(",")])
    tiles = []
    for view in args.views.split(","):
        yaw, pitch = VIEWS[view] if view in VIEWS else (float(v) for v in view.split("/"))
        yaw, pitch = math.radians(yaw), math.radians(pitch)
        direction = np.array([math.sin(yaw) * math.cos(pitch), math.sin(pitch),
                              -math.cos(yaw) * math.cos(pitch)])
        lens = Lens(target + direction * args.dist, target, args.fov, args.size * args.ss)
        shade = Shade(arrays, lens, atlas, procedural, not args.noshadow)
        rasterize(arrays, lens, shade, cull=True)
        image = Image.fromarray(shade.render()).resize((args.size, args.size), Image.LANCZOS)
        ImageDraw.Draw(image).text((8, 6), view, fill=(255, 255, 255))
        tiles.append(image)
    sheet = Image.new("RGB", (args.size * len(tiles), args.size))
    for i, tile in enumerate(tiles):
        sheet.paste(tile, (i * args.size, 0))
    sheet.save(out)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
