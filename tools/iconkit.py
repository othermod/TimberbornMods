#!/usr/bin/env python3
"""Icon kit shared by the icon generators: the build-menu canvas, the save
with its sprite sidecar, and the ink helpers of the plant icons.

Import it from a mod's tools with the repo root's tools on the path:

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
    import iconkit

An icon is 112x112 RGBA on full transparency: the dark rounded tile behind
every icon is drawn by the build-menu UI. Every icon ships a sidecar
<name>.png.meta.json holding {"isSprite": true}; without it the game
imports the PNG with mipmaps and trilinear filtering and the icon reads
soft in the menu. python3 with PIL.
"""

import math
from pathlib import Path

from PIL import Image, ImageDraw

SIZE = 112          # final canvas
SIDECAR = '{\n  "isSprite": true\n}\n'


def canvas(ss=1, mode=None):
    """A transparent square canvas and its draw object, supersampled by ss.

    mode passes ImageDraw's blend mode; "RGBA" composites strokes over each
    other instead of replacing them."""
    img = Image.new("RGBA", (SIZE * ss, SIZE * ss), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img, mode)


def save(img, out, ss=1):
    """Downscales a supersampled image to SIZE, writes it with its sidecar,
    and reports the transparent and opaque shares of the alpha channel."""
    if ss > 1:
        img = img.resize((SIZE, SIZE), Image.LANCZOS)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    out.with_name(out.name + ".meta.json").write_text(SIDECAR)
    a = img.getchannel("A").histogram()
    n = SIZE * SIZE
    print(f"wrote {out}  transparent {sum(a[:16]) / n:.1%}  "
          f"opaque {sum(a[240:]) / n:.1%}")


# ---------------------------------------------------------------- ink
# The plant icons: hand-tuned geometry in 112-space, painted supersampled.

GOLD = (186, 160, 107)        # main ink
GOLD_DEEP = (146, 124, 82)    # dark second tone (maroon blush, depth marks)
S = 4                         # supersample factor


def bez(ctrl, n=32):
    """Samples a smooth path through the control points (Catmull-Rom)."""
    if len(ctrl) == 2:
        x0, y0 = ctrl[0]
        x1, y1 = ctrl[1]
        return [(x0 + (x1 - x0) * i / n, y0 + (y1 - y0) * i / n)
                for i in range(n + 1)]
    ext = [ctrl[0]] + list(ctrl) + [ctrl[-1]]
    k = len(ext) - 3
    per = max(2, n // k)
    pts = []
    for i in range(k):
        p0, p1, p2, p3 = ext[i:i + 4]
        m = per + 1 if i == k - 1 else per
        for j in range(m):
            t = j / per
            mt = 1 - t
            x = mt**3 * p1[0] + 3 * mt**2 * t * (p1[0] + (p2[0] - p0[0]) / 6) \
                + 3 * mt * t**2 * (p2[0] - (p3[0] - p1[0]) / 6) + t**3 * p2[0]
            y = mt**3 * p1[1] + 3 * mt**2 * t * (p1[1] + (p2[1] - p0[1]) / 6) \
                + 3 * mt * t**2 * (p2[1] - (p3[1] - p1[1]) / 6) + t**3 * p2[1]
            pts.append((x, y))
    return pts


def wobble(pts, amp, cycles, phase):
    """Adds a fixed sinusoidal drift perpendicular to the path (112-space)."""
    out = []
    m = len(pts) - 1
    for i, (x, y) in enumerate(pts):
        t = i / m
        j = min(max(i, 1), m - 1)
        dx = pts[j + 1][0] - pts[j - 1][0]
        dy = pts[j + 1][1] - pts[j - 1][1]
        L = math.hypot(dx, dy) or 1.0
        o = amp * math.sin(2 * math.pi * cycles * t + phase)
        out.append((x - dy / L * o, y + dx / L * o))
    return out


def resample(pts, n):
    """Resamples a polyline to n points by arclength."""
    dists = [0.0]
    for a, b in zip(pts, pts[1:]):
        dists.append(dists[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    total = dists[-1] or 1.0
    out = []
    k = 0
    for i in range(n):
        d = total * i / (n - 1)
        while k < len(dists) - 2 and dists[k + 1] < d:
            k += 1
        seg = dists[k + 1] - dists[k] or 1.0
        f = (d - dists[k]) / seg
        out.append((pts[k][0] + (pts[k + 1][0] - pts[k][0]) * f,
                    pts[k][1] + (pts[k + 1][1] - pts[k][1]) * f))
    return out


def edges(center, hws, n=48):
    """Offsets a 112-space centerline by half-widths: (left, right, mid)."""
    c = resample(center, n + 1)
    m = len(c) - 1
    left, right = [], []
    for i, (x, y) in enumerate(c):
        t = i / m * (len(hws) - 1)
        k = min(int(t), len(hws) - 2)
        f = t - k
        w = hws[k] + (hws[k + 1] - hws[k]) * f
        j = min(max(i, 1), m - 1)
        dx = c[j + 1][0] - c[j - 1][0]
        dy = c[j + 1][1] - c[j - 1][1]
        L = math.hypot(dx, dy) or 1.0
        left.append((x - dy / L * w, y + dx / L * w))
        right.append((x + dy / L * w, y - dx / L * w))
    return left, right, c


def ws_at(pts, hws):
    """Per-point widths: hws interpolated across the polyline."""
    m = len(pts) - 1
    out = []
    for i in range(len(pts)):
        t = i / m * (len(hws) - 1)
        k = min(int(t), len(hws) - 2)
        f = t - k
        out.append(hws[k] + (hws[k + 1] - hws[k]) * f)
    return out


def _px(pts):
    return [(x * S, y * S) for x, y in pts]


def ink(d, center, hws, color=GOLD, alpha=220, amp=0.0, cycles=2.0,
        phase=0.0, n=48):
    """One tapered ink stroke; center is 112-space, widths are final px."""
    c = bez(center, n) if len(center) > 2 else list(center)
    if amp:
        c = wobble(c, amp, cycles, phase)
    left, right, _ = edges(c, hws, n)
    d.polygon(_px(left) + _px(right)[::-1], fill=color + (alpha,))
