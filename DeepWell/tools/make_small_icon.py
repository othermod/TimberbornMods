#!/usr/bin/env python3
"""Regenerates the Small Well build-menu icon.

The Deep Well's icon (tools/make_icon.py) at 75 percent, centered on the
canvas: same gold line art, smaller drawing.
"""

from pathlib import Path
import sys

from PIL import Image

MOD_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(MOD_ROOT.parent / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import iconkit  # noqa: E402
import make_icon  # noqa: E402

OUT = MOD_ROOT / "Buildings" / "Water" / "SmallWell" / "SmallWellIcon.png"
SCALE = 0.75


def main() -> None:
    make_icon.main()   # writes the Deep Well icon, the drawing this one scales
    big = Image.open(make_icon.OUT).convert("RGBA")
    size = round(iconkit.SIZE * SCALE)
    edge = (iconkit.SIZE - size) // 2
    canvas = Image.new("RGBA", (iconkit.SIZE, iconkit.SIZE), (0, 0, 0, 0))
    canvas.alpha_composite(big.resize((size, size), Image.LANCZOS), (edge, edge))
    iconkit.save(canvas, OUT)


if __name__ == "__main__":
    main()
