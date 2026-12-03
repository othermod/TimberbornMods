#!/usr/bin/env python3
"""Regenerates the Compact Power Turbine build-menu icon.

Vanilla icon style, measured on the vanilla icons: 112x112 RGBA,
flat muted-gold line art (stroke core ~5px, color (188,162,108)) on full
transparency, no background tile and no baked shadow. Drawn straight at the
native 112x112 size, never supersampled or downscaled. The art is the turbine
viewed head-on: a square dam bulkhead frame around a circular pressure shroud,
housing a solid 5-blade Kaplan rotor on a central power-shaft hub.
"""

import math
import sys
from pathlib import Path

MOD_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MOD_ROOT.parent / "tools"))
import iconkit  # noqa: E402

OUT = MOD_ROOT / "Buildings" / "Power" / "CompactPowerTurbine" / "CompactPowerTurbineIcon.png"
GOLD = (188, 162, 108, 255)
CLEAR = (0, 0, 0, 0)
LINE = 5


def main() -> None:
    img, d = iconkit.canvas()
    cx, cy = 56.0, 56.0

    # Square dam bulkhead outer frame
    d.rounded_rectangle([12, 12, 100, 100], radius=8, outline=GOLD, width=LINE)

    # 4 crisp corner bolts tying the bulkhead frame to the circular barrel
    for bx, by in ((23, 23), (89, 23), (23, 89), (89, 89)):
        d.ellipse([bx - 3, by - 3, bx + 3, by + 3], fill=GOLD)

    # Circular pressure barrel shroud
    r_shroud = 35
    d.ellipse([cx - r_shroud, cy - r_shroud, cx + r_shroud, cy + r_shroud],
              outline=GOLD, width=LINE)

    # 5 chunky solid-gold swept Kaplan turbine blades
    r_in = 12.0
    r_out = 28.0
    for k in range(5):
        a0 = -math.pi / 2.0 + math.tau * k / 5.0
        # Curved wide Kaplan blade profile
        pts = [
            (cx + r_in * math.cos(a0 - 0.24), cy + r_in * math.sin(a0 - 0.24)),
            (cx + 21.0 * math.cos(a0 - 0.34), cy + 21.0 * math.sin(a0 - 0.34)),
            (cx + r_out * math.cos(a0 - 0.14), cy + r_out * math.sin(a0 - 0.14)),
            (cx + r_out * math.cos(a0 + 0.34), cy + r_out * math.sin(a0 + 0.34)),
            (cx + 20.0 * math.cos(a0 + 0.32), cy + 20.0 * math.sin(a0 + 0.32)),
            (cx + r_in * math.cos(a0 + 0.18), cy + r_in * math.sin(a0 + 0.18)),
        ]
        d.polygon(pts, fill=GOLD)

    # Central power-shaft coupling hub (bold gold ring with clear axle center)
    r_hub = 12
    r_hole = 5
    d.ellipse([cx - r_hub, cy - r_hub, cx + r_hub, cy + r_hub], fill=GOLD)
    d.ellipse([cx - r_hole, cy - r_hole, cx + r_hole, cy + r_hole], fill=CLEAR)

    iconkit.save(img, OUT)


if __name__ == "__main__":
    main()
