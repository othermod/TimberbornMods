# Icon and thumbnail generation

How the Deep Well build-menu icon and the Workshop preview image are
made and the rules they follow.

## Running it

    python3 tools/make_icon.py

It writes `Buildings/Water/DeepWell/DeepWellIcon.png`. Deploy from the
mod folder so the game folder gets the fresh file.

## Hard rules

- Draw straight at the native sprite size, 112x112. Never supersample and
  downscale. A downscale fades thin lines into the dark menu tile and the icon
  reads dim and soft next to the vanilla icons.
- Flat gold line art on full transparency. No background tile, no baked halo,
  outline, or shadow. The dark menu tile already separates the gold.
- Keep the gold mass up. At the menu's display size the icon needs roughly as
  many solid gold pixels as its vanilla neighbors, so use solid fills where a
  shape is meant to read as filled (the bucket) rather than a hairline outline.
- Ship a `DeepWellIcon.png.meta.json` sidecar next to the PNG containing
  `{"isSprite": true}`. Without it the game imports the icon with mipmaps and
  trilinear filtering, and at the menu's smaller display size it samples a
  blurred mip level, so the icon looks soft no matter how crisp the source is.
  The sidecar sets `generateMipmap = false`. Every sibling mod icon has one.

## Measured vanilla style

Measured on the vanilla icons:

- Canvas 112x112 RGBA, transparent 54 to 74 percent.
- Gold line color (188, 162, 108).
- Stroke core about 4px (measured horizontal run-length median).
- The apparent soft shadow on a light background is the gold's own edge
  anti-aliasing plus the dark tile, not a separate baked layer.

## Thumbnail

    python3 tools/make_thumbnail.py SRC OUT.jpg --crop X0,Y0,X1,Y1 [--tagline TEXT] [--clean]
    python3 tools/make_thumbnail.py SRC OUT.jpg --crop X0,Y0,X1,Y1 --caption TEXT

It cuts a 16:9 crop out of an in-game screenshot, upscales it to 1280x720
with a light sharpen, grade, and vignette, and sets the title (and the
optional tagline) in Lato over a soft shadow. With `--caption TEXT` it
makes a captioned figure instead: the picture beside a text panel, in
the picture's own aspect. The crop of each shipped image is recorded
next to its raw capture; `--clean` writes the textless copy for
the page's gallery.

## Small Well

    python3 tools/build_small_model.py
    python3 tools/make_small_blueprints.py

The first writes `Buildings/Water/SmallWell/SmallWell.<Faction>.Model.timbermesh`
by scaling the Deep Well generator's output to one third; the second
writes the six Small Well blueprints, their template collections and the
recipe, each starting as a copy of the faction's Deep Well blueprint.
The Small Well keeps the sitting pose where the Deep Well works.
`python3 tools/make_small_icon.py` writes `SmallWellIcon.png`, the Deep
Well's icon at 75 percent. Run them from the mod root, then deploy.
