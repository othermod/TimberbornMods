#!/usr/bin/env python3
"""Draws SpurgeIcon.png in the vanilla tree-icon open line-art register.

Uses iconkit's coverage-mask renderer with vanilla tree line weights
(STROKE_TREE ~2.5 px outer contours, STROKE_DETAIL ~1.7 px interior ribs
and caudex chevrons) and the baked vanilla drop shadow.
"""

import math
import sys
from pathlib import Path

MOD_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import iconkit  # noqa: E402
from iconkit import STROKE_DETAIL, STROKE_TREE, curve, mask_canvas, render_mask, stroke  # noqa: E402

OUT = MOD_ROOT / "NaturalResources" / "Trees" / "Spurge" / "SpurgeIcon.png"


def _open_drop(d, cx, cy, rx, ry, w=1.85):
    """Slender open-outlined sap teardrop matching the line-art weight."""
    n = 32
    pts = [
        (
            cx + rx * math.sin(i / n * math.tau) * (math.sin(i / n * math.pi) ** 0.78),
            cy - ry * math.cos(i / n * math.tau),
        )
        for i in range(n + 1)
    ]
    stroke(d, pts, [w * 0.75, w, w * 1.05, w, w * 0.75], caps=True)


def main():
    mask, d = mask_canvas()
    w = STROKE_TREE
    wd = STROKE_DETAIL

    # Tapered ground baseline tucked cleanly under the flared caudex.
    curve(d, [(44.2, 100.2), (56.0, 100.8), (67.8, 100.2)],
          [wd * 0.85, w * 0.92, wd * 0.85], steps=24)

    # Armored woody caudex flanks with subtle organic scale flare.
    curve(d, [(46.8, 100.0), (47.4, 92.5), (46.2, 87.5), (48.4, 79.5)],
          [w * 0.92, w * 0.96, w * 0.92, w * 0.92], steps=24)
    curve(d, [(65.2, 100.0), (64.6, 92.5), (65.8, 87.5), (63.6, 79.5)],
          [w * 0.92, w * 0.96, w * 0.92, w * 0.92], steps=24)

    # Two nested V-scale chevrons inside the caudex (kinship to SucculentIcon).
    curve(d, [(51.8, 92.2), (56.0, 96.2), (60.2, 92.2)],
          [wd * 0.70, wd * 1.02, wd * 0.70], steps=14)
    curve(d, [(52.2, 84.0), (56.0, 87.6), (59.8, 84.0)],
          [wd * 0.70, wd * 1.02, wd * 0.70], steps=14)

    # Central spire: one continuous rounded arch with pinched seasonal waist.
    spire = [
        (48.4, 79.5), (47.2, 64.0), (49.5, 51.0), (47.8, 35.0),
        (48.6, 20.0), (52.0, 13.8), (56.0, 12.6), (60.0, 13.8),
        (63.4, 20.0), (64.2, 35.0), (62.5, 51.0), (64.8, 64.0), (63.6, 79.5),
    ]
    curve(d, spire,
          [w * 0.92, w, w * 0.94, w, w * 0.96, w * 0.94, w * 0.96, w, w * 0.94, w, w * 0.92],
          steps=96)
    curve(d, [(56.0, 72.5), (55.7, 51.0), (56.1, 25.5)],
          [wd * 0.70, wd, wd * 0.68], steps=28)

    # Left candelabra arm (taller, sweeping smooth arch).
    left_arm = [
        (47.4, 79.0), (34.2, 74.5), (26.4, 62.0), (24.8, 45.0),
        (25.8, 31.0), (28.2, 26.8), (31.4, 26.2), (34.4, 27.6),
        (36.4, 33.0), (36.2, 51.0), (38.2, 64.2), (47.6, 68.0),
    ]
    curve(d, left_arm,
          [w * 0.92, w, w * 0.96, w * 0.96, w * 0.94, w * 0.92, w * 0.94, w * 0.94, w * 0.92, w * 0.90],
          steps=84)
    curve(d, [(31.2, 56.0), (30.7, 45.0), (31.3, 35.5)],
          [wd * 0.68, wd * 0.94, wd * 0.65], steps=18)

    # Right candelabra arm (asymmetric, slightly lower and wider sweep).
    right_arm = [
        (64.6, 76.0), (77.4, 71.2), (85.0, 59.5), (86.6, 46.5),
        (85.4, 36.8), (83.0, 33.2), (80.0, 32.6), (77.2, 34.0),
        (75.5, 39.0), (75.6, 51.0), (73.8, 61.6), (64.4, 65.2),
    ]
    curve(d, right_arm,
          [w * 0.92, w, w * 0.96, w * 0.96, w * 0.94, w * 0.92, w * 0.94, w * 0.94, w * 0.92, w * 0.90],
          steps=84)
    curve(d, [(80.4, 55.5), (80.9, 47.0), (80.2, 40.5)],
          [wd * 0.68, wd * 0.94, wd * 0.65], steps=18)

    # Compact basal pup sprouting from the lower-right caudex.
    pup = [
        (65.6, 94.5), (74.2, 92.2), (78.8, 86.2), (78.6, 80.2),
        (76.4, 77.6), (73.6, 78.2), (71.6, 81.2), (70.4, 84.4), (65.4, 85.8),
    ]
    curve(d, pup,
          [w * 0.88, w * 0.92, w * 0.88, w * 0.84, w * 0.84, w * 0.84, w * 0.84],
          steps=48)

    # Two open-outlined sap drops tucked into the silhouette pockets.
    _open_drop(d, 18.5, 66.2, 3.7, 5.1, w=1.85)
    _open_drop(d, 74.5, 21.8, 3.4, 4.7, w=1.80)

    iconkit.save(render_mask(mask), OUT)


if __name__ == "__main__":
    main()
