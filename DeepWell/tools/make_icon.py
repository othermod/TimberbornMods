#!/usr/bin/env python3
"""Regenerates the Deep Well build-menu icon.

Vanilla icon style, measured on the vanilla icons: 112x112 RGBA,
flat muted-gold line art (stroke core ~4px, color (188,162,108)) on full
transparency, no background tile and no baked shadow. Drawn straight at the
native 112x112 size, never supersampled or downscaled. The art is the well from
the front: a gable roof on a winch beam over two posts, a stone drum, and a
bucket hung from the beam on a rope.
"""

from pathlib import Path
import sys

MOD_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import iconkit  # noqa: E402
OUT = MOD_ROOT / "Buildings" / "Water" / "DeepWell" / "DeepWellIcon.png"

GOLD = (188, 162, 108, 255)       # measured vanilla line-art gold
SIZE = 112                        # native menu icon size, drawn at directly
LINE = 5                          # main stroke weight
THIN = 3                          # secondary lines: the rope


def stroke(d, points, width=LINE):
    """Polyline with round caps and joins, vanilla line-art weight."""
    d.line(points, fill=GOLD, width=width, joint="curve")
    for x, y in points:
        r = width / 2
        d.ellipse([x - r, y - r, x + r, y + r], fill=GOLD)


def main() -> None:
    img, d = iconkit.canvas()
    # gable roof on a winch beam
    stroke(d, [(14, 40), (56, 16), (98, 40)])
    stroke(d, [(24, 50), (88, 50)])
    # posts from the beam down to the drum rim
    stroke(d, [(24, 50), (24, 66)])
    stroke(d, [(88, 50), (88, 66)])
    # stone drum
    d.rounded_rectangle([18, 66, 94, 102], radius=6, outline=GOLD, width=LINE)
    # rope from the beam down to a solid bucket hung in the drum mouth
    stroke(d, [(56, 50), (56, 74)], width=THIN)
    d.polygon([(45, 74), (67, 74), (63, 90), (49, 90)], fill=GOLD)
    iconkit.save(img, OUT)


if __name__ == "__main__":
    main()
