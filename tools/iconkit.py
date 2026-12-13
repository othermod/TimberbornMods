#!/usr/bin/env python3
"""Icon kit shared by the icon generators: the build-menu canvas, coverage-mask
line-art renderer with the vanilla drop shadow, and save with sprite sidecar.

Import it from a mod's tools with the repo root's tools on the path:

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
    import iconkit

An icon is 112x112 RGBA of muted-gold line art on full transparency: the dark
rounded tile behind every icon is drawn by the build-menu UI. Every icon ships
a sidecar <name>.png.meta.json holding {"isSprite": true}; without it the game
imports the PNG with mipmaps and trilinear filtering and the icon reads soft
in the menu. python3 with PIL.
"""

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

SIZE = 112          # final canvas
SIDECAR = '{\n  "isSprite": true\n}\n'

# Measured vanilla build-menu icon constants (276 muted-gold 112x112 icons).
INK = (187, 161, 107)       # median full-alpha gold RGB
STROKE_TREE = 2.5           # trees: median 2.50 px (range 2.25-2.83 px)
STROKE_PLANT = 3.0          # bushes/crops: median 2.74-3.24 px
STROKE_BUILDING = 3.3       # buildings: median 3.34 px (IQR 3.08-3.62 px)
STROKE_DETAIL = 1.7         # interior veins, ribs, chevrons, hatches
SHADOW_OFFSET = (0, 3)      # drop shadow shift in native px (dx, dy)
SHADOW_SPREAD = 3           # MaxFilter kernel size (1 px spread)
SHADOW_BLUR = 2.5           # Gaussian blur radius in native px
SHADOW_ALPHA = 0.54         # peak drop shadow opacity
COV_SS = 8                  # subpixel grid for exact pixel area coverage


def canvas(ss=1, mode=None):
    """A transparent square canvas and its draw object, supersampled by ss.

    mode passes ImageDraw's blend mode; "RGBA" composites strokes over each
    other instead of replacing them."""
    img = Image.new("RGBA", (SIZE * ss, SIZE * ss), (0, 0, 0, 0))
    return img, ImageDraw.Draw(img, mode)


def mask_canvas(ss=COV_SS):
    """An 8-bit coverage mask and its draw object at SIZE * ss."""
    mask = Image.new("L", (SIZE * ss, SIZE * ss), 0)
    return mask, ImageDraw.Draw(mask)


def _scale_pts(pts, ss):
    return [(x * ss, y * ss) for x, y in pts]


def stroke(d, pts, width=STROKE_TREE, *, ss=COV_SS, caps=True,
           amp=0.0, cycles=2.0, phase=0.0, fill=255):
    """Draws a full-width stroke onto a mask canvas; width is a scalar or
    sequence of full stroke widths in native 112-space pixels."""
    c = wobble(pts, amp, cycles, phase) if amp else list(pts)
    hws = (width * 0.5, width * 0.5) if isinstance(width, (int, float)) \
        else [w * 0.5 for w in width]
    left, right, mid = edges(c, hws, max(len(c) - 1, 1))
    d.polygon(_scale_pts(left + right[::-1], ss), fill=fill)
    if caps:
        for pt, r in ((mid[0], hws[0]), (mid[-1], hws[-1])):
            if r > 0:
                x, y = pt[0] * ss, pt[1] * ss
                rr = r * ss
                d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=fill)


def curve(d, ctrl, width=STROKE_TREE, *, ss=COV_SS, steps=40, caps=True,
          amp=0.0, cycles=2.0, phase=0.0, fill=255):
    """Draws a Catmull-Rom curve through ctrl with full stroke width(s)."""
    pts = bez(ctrl, steps) if len(ctrl) > 2 else bez(ctrl, max(steps // 2, 4))
    stroke(d, pts, width, ss=ss, caps=caps, amp=amp, cycles=cycles,
           phase=phase, fill=fill)


def poly(d, pts, *, ss=COV_SS, fill=255):
    """Draws a filled polygon in native 112-space onto a mask canvas."""
    d.polygon(_scale_pts(pts, ss), fill=fill)


def dot(d, cx, cy, r, *, ss=COV_SS, fill=255):
    """Draws a filled circle in native 112-space onto a mask canvas."""
    x, y, rr = cx * ss, cy * ss, r * ss
    d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=fill)


def render_mask(mask, *, ss=COV_SS, color=INK, shadow=True,
                shadow_offset=SHADOW_OFFSET, shadow_spread=SHADOW_SPREAD,
                shadow_blur=SHADOW_BLUR, shadow_alpha=SHADOW_ALPHA):
    """Converts a subpixel coverage mask to native 112x112 RGBA gold art with
    the measured vanilla black drop shadow baked underneath."""
    cover = mask.resize((SIZE, SIZE), Image.BOX) if ss > 1 else mask
    gold = Image.new("RGBA", (SIZE, SIZE), color + (0,))
    gold.putalpha(cover)
    if not shadow:
        return gold
    sh_src = cover.filter(ImageFilter.MaxFilter(shadow_spread)) \
        if shadow_spread >= 3 else cover
    soft = sh_src.filter(ImageFilter.GaussianBlur(shadow_blur))
    sh_alpha = soft.point(lambda v: min(255, int(round(v * shadow_alpha))))
    shifted = Image.new("L", (SIZE, SIZE), 0)
    shifted.paste(sh_alpha, shadow_offset)
    back = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    back.putalpha(shifted)
    return Image.alpha_composite(back, gold)


def median_stroke_width(img):
    """Measures the median full stroke width (px) of muted-gold line art."""
    w, h = img.size
    px = img.load()
    gold_a = [[0.0] * w for _ in range(h)]
    core = []
    for y in range(h):
        row = gold_a[y]
        for x in range(w):
            r, g, b, a = px[x, y]
            if a > 10 and max(r, g, b) > 70:
                ga = min(a / 255.0, (r * a) / (255.0 * INK[0]))
                row[x] = ga
                if ga >= 0.5:
                    core.append((y, x))
    if len(core) < 10:
        return 0.0
    step = max(1, len(core) // 400)
    dirs = ((1, 0, 1.0), (0, 1, 1.0), (1, 1, math.sqrt(2)), (1, -1, math.sqrt(2)))
    widths = []
    for y, x in core[::step]:
        best = 999.0
        for dy, dx, ds in dirs:
            tot = gold_a[y][x] * ds
            for sgn in (-1, 1):
                ny, nx = y + sgn * dy, x + sgn * dx
                while 0 <= ny < h and 0 <= nx < w and gold_a[ny][nx] > 0.04:
                    tot += gold_a[ny][nx] * ds
                    ny += sgn * dy
                    nx += sgn * dx
            if tot < best:
                best = tot
        widths.append(best)
    widths.sort()
    return widths[len(widths) // 2]


def save(img, out, ss=1):
    """Downscales a supersampled image to SIZE, writes it with its sidecar,
    and reports alpha coverage and measured median stroke width."""
    if ss > 1:
        img = img.resize((SIZE, SIZE), Image.LANCZOS)
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    out.with_name(out.name + ".meta.json").write_text(SIDECAR)
    a = img.getchannel("A").histogram()
    n = SIZE * SIZE
    w50 = median_stroke_width(img)
    print(f"wrote {out}  transparent {sum(a[:16]) / n:.1%}  "
          f"opaque {sum(a[240:]) / n:.1%}  stroke {w50:.2f}px")


# ---------------------------------------------------------------- ink
# Legacy plant-icon ink helpers kept for older generators.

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
    """One tapered ink stroke; center is 112-space, widths are half-widths."""
    c = bez(center, n) if len(center) > 2 else list(center)
    if amp:
        c = wobble(c, amp, cycles, phase)
    left, right, _ = edges(c, hws, n)
    d.polygon(_px(left) + _px(right)[::-1], fill=color + (alpha,))
