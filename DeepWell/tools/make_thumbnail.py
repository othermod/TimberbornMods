#!/usr/bin/env python3
"""Cuts the Workshop images out of in-game screenshots.

Run from the mod root:

    python3 tools/make_thumbnail.py SRC OUT.jpg --crop X0,Y0,X1,Y1
        [--size WxH] [--title TEXT] [--tagline TEXT] [--clean]
        [--focus FX,FY] [--text-at FX,FY]
    python3 tools/make_thumbnail.py SRC OUT.jpg --crop X0,Y0,X1,Y1 --caption TEXT [--label TEXT]

The first form makes the preview image: a 16:9 crop, upscaled to the
size with a light sharpen and grade and a vignette centered on --focus,
then, unless --clean is given, the title and the optional tagline set in
cream over a soft shadow at --text-at (fractions of the frame). The
second makes a captioned figure for the page's gallery: the picture
fills the frame beside a text panel, so the crop must have the picture's
aspect (the frame's width minus the panel, over the height). Needs PIL
and the Lato fonts.
"""

import argparse
import subprocess
import sys

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageFont

CREAM = (248, 238, 214)
GOLD = (216, 188, 132)
SHADOW = (36, 25, 11, 200)
PANEL = (30, 25, 19)
PANEL_SHARE = 0.31


def font(weight, size):
    path = subprocess.run(["fc-match", "-f", "%{file}", f"Lato:{weight}"],
                          capture_output=True, text=True, check=True).stdout
    return ImageFont.truetype(path, size)


def photo(source, crop, size, aspect=16 / 9):
    if abs((crop[2] - crop[0]) / (crop[3] - crop[1]) - aspect) > 0.01:
        sys.exit(f"the crop must be {aspect:.3f}, the picture's aspect")
    im = Image.open(source).convert("RGB").crop(crop).resize(size, Image.LANCZOS)
    im = im.filter(ImageFilter.UnsharpMask(radius=1.4, percent=55, threshold=2))
    im = ImageEnhance.Contrast(im).enhance(1.04)
    return ImageEnhance.Color(im).enhance(1.05)


def radial(size, center, r0, r1, low, high=255):
    # a mask that is high inside r0 and falls smoothly to low at r1
    n = 180
    mask = Image.new("L", (n, n))
    pixels = mask.load()
    sx, sy = size[0] / n, size[1] / n
    for y in range(n):
        for x in range(n):
            reach = (((x + 0.5) * sx - center[0]) ** 2 + ((y + 0.5) * sy - center[1]) ** 2) ** 0.5
            t = min(1.0, max(0.0, (reach - r0) / (r1 - r0)))
            pixels[x, y] = int(high - (high - low) * (t * t * (3 - 2 * t)))
    return mask.resize(size, Image.BICUBIC)


def vignette(im, focus):
    w, h = im.size
    dim = ImageEnhance.Brightness(im).enhance(0.5)
    mask = radial(im.size, (focus[0] * w, focus[1] * h), 0.30 * w, 0.82 * w, 185)
    band = Image.new("L", im.size, 255)
    draw = ImageDraw.Draw(band)
    for y in range(h):
        k = max(0.0, (y - h * 0.84) / (h * 0.16))
        draw.line([(0, y), (w, y)], fill=255 - int(70 * k ** 1.5))
    return Image.composite(im, dim, ImageChops.multiply(mask, band))


def text_mask(size, lines):
    mask = Image.new("L", size, 0)
    draw = ImageDraw.Draw(mask)
    for text, face, cx, cy in lines:
        box = draw.textbbox((0, 0), text, font=face)
        x, y = cx - (box[2] - box[0]) / 2 - box[0], cy - (box[3] - box[1]) / 2 - box[1]
        draw.text((x, y), text, font=face, fill=255)
    return mask


def typed(im, title, tagline, at):
    w, h = im.size
    title_size, tag_size = round(w * 0.072), round(w * 0.026)
    cx, cy = at[0] * w, at[1] * h
    lines = [(title, font("black", title_size), cx, cy)]
    if tagline:
        lines.append((tagline, font("bold", tag_size), cx, cy + title_size * 0.78))
    mask = text_mask(im.size, lines)
    shadow = Image.new("RGBA", im.size, SHADOW[:3] + (0,))
    shadow.putalpha(mask.filter(ImageFilter.GaussianBlur(w / 128)).point(lambda v: v * SHADOW[3] // 255))
    moved = Image.new("RGBA", im.size, (0, 0, 0, 0))
    moved.paste(shadow, (0, round(w / 256)))
    fill = Image.new("RGBA", im.size, CREAM + (255,))
    fill.putalpha(mask)
    return Image.alpha_composite(Image.alpha_composite(im, moved), fill)


def wrap(draw, text, face, width):
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if line and draw.textlength(trial, font=face) > width:
            lines.append(line)
            line = word
        else:
            line = trial
    return lines + [line]


def captioned(source, crop, size, label, caption):
    # the picture fills the frame beside a panel that carries the caption
    w, h = size
    panel = round(w * PANEL_SHARE)
    im = Image.new("RGB", size, PANEL)
    picture = (w - panel, h)
    im.paste(vignette(photo(source, crop, picture, picture[0] / h), (0.45, 0.4)), (panel, 0))
    draw = ImageDraw.Draw(im)
    pad, lead = round(w * 0.034), round(w * 0.042)
    label_face, face = font("black", round(w * 0.021)), font("regular", round(w * 0.0275))
    lines = wrap(draw, caption, face, panel - 2 * pad)
    top = (h - len(lines) * lead - (round(w * 0.021) + round(w * 0.036))) / 2
    x = pad
    for char in label.upper():
        draw.text((x, top), char, font=label_face, fill=GOLD)
        x += draw.textlength(char, font=label_face) + w * 0.006
    y = top + round(w * 0.021) + round(w * 0.036)
    for line in lines:
        draw.text((pad, y), line, font=face, fill=CREAM)
        y += lead
    return im


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("source")
    parser.add_argument("out")
    parser.add_argument("--crop", type=lambda s: tuple(int(v) for v in s.split(",")), required=True)
    parser.add_argument("--size", type=lambda s: tuple(int(v) for v in s.split("x")), default=(1280, 720))
    parser.add_argument("--title", default="Deep Well")
    parser.add_argument("--tagline", default="")
    parser.add_argument("--clean", action="store_true", help="no text")
    parser.add_argument("--focus", type=lambda s: tuple(float(v) for v in s.split(",")), default=(0.37, 0.42),
                        help="the vignette's center, fractions of the frame")
    parser.add_argument("--text-at", type=lambda s: tuple(float(v) for v in s.split(",")), default=(0.805, 0.60),
                        help="the title's center, fractions of the frame")
    parser.add_argument("--caption", default="", help="a captioned figure instead of the preview image")
    parser.add_argument("--label", default="Deep Well", help="the caption panel's label")
    args = parser.parse_args()
    if args.caption:
        im = captioned(args.source, args.crop, args.size, args.label, args.caption)
    else:
        im = vignette(photo(args.source, args.crop, args.size), args.focus)
        if not args.clean:
            im = typed(im.convert("RGBA"), args.title, args.tagline, args.text_at).convert("RGB")
    im.save(args.out, quality=92, optimize=True, progressive=True)
    print(f"{args.out}: {im.size[0]}x{im.size[1]}")


if __name__ == "__main__":
    main()
