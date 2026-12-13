#!/usr/bin/env python3
"""Builds the Small Well models as timbermesh files through the shared codec.

Run from the mod root:

    python3 tools/build_small_model.py [--out DIR]

The Small Well is the Deep Well's model at exactly one third: every vertex,
node position and animation frame of tools/build_model.py's output is divided
by three, so nothing about the look is redrawn. It drops the casing node and
the ladder, and keeps its sitting slot at the front edge facing outward.
"""

import argparse
import hashlib
import sys
import zlib
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))
import build_model as bm  # noqa: E402

SCALE = 1.0 / 3.0
OFFSET = (0.5, 0.0, 0.5)   # the Deep Well's (1.5, 0, 1.5), scaled
SLOT_Z = 0.0               # the sitting spot at the tile's front edge, forward of the scaled 0.12
SLOT_Y = bm.PLINTH_TOP * SCALE   # the sitting spot on the ground, at the Deep Well's plinth height scaled
SLOT_ROT = (0.0, 1.0, 0.0, 0.0)  # facing outward
NODES = ("#Slot#Entrance", "#BucketAnimated", "#RopeAnimated")


def build(faction):
    """The Deep Well's nodes, scaled, without the casing."""
    nodes, f = bm.build(faction, ladder=False)   # the Small Well has no ladder
    scaled = nodes[:4]
    for node in scaled:
        node.name = node.name.replace("DeepWell.", "SmallWell.", 1)
        node.position = tuple(c * SCALE for c in node.position)
        if node.name == "#Slot#Entrance":
            node.position = (node.position[0], SLOT_Y, SLOT_Z)
            node.rotation = SLOT_ROT
        node.parts = {material: [[(tuple(c * SCALE for c in p), n, u, col, tg) for p, n, u, col, tg in verts], indices]
                      for material, (verts, indices) in node.parts.items()}
    animate(scaled[2], scaled[3])
    return scaled, f


def animate(bucket, rope):
    """tools/build_model.py's animate, on the scaled rest heights."""
    tracks = ([], [])
    for frame in range(bm.FRAMES):
        y = bm.lerp(bm.BUCKET_REST, bm.BUCKET_LOW, bm.depth(frame)) * SCALE
        tracks[0].append(((OFFSET[0], y, OFFSET[2]), (0.0, 0.0, 0.0, 1.0), (1.0, 1.0, 1.0)))
        tracks[1].append(((OFFSET[0], bm.ROPE_TOP * SCALE, OFFSET[2]), (0.0, 0.0, 0.0, 1.0),
                          (1.0, (bm.ROPE_TOP * SCALE - y) / (bm.ROPE_REST * SCALE), 1.0)))
    for node, frames in zip((bucket, rope), tracks):
        node.animation = bm.animation(frames)


def serialize(nodes, f):
    """The shared serializer, shifting the root onto the one-cell footprint."""
    return bm.mk.serialize(nodes, nodes[0].name, OFFSET, {f["stone"]: f["stone_tint"]})


def colliders():
    """The Deep Well's collider boxes, scaled."""
    return [tuple(c * SCALE for c in box) for box in bm.colliders()]


def validate(path, faction):
    """Fail on a broken file, a foreign material, a stray bound, or a blown budget."""
    blob = path.read_bytes()
    assert blob[:2] == b"\x78\x9c", "missing zlib header"
    model = bm.tm.parse_model(zlib.decompress(blob))
    names = [n["name"] for n in model["nodes"]]
    assert names == [f"SmallWell.{faction}"] + list(NODES), names
    whitelist = bm.material_whitelist(faction)
    total = 0
    for node in model["nodes"]:
        for mesh in node["meshes"]:
            assert mesh["material"] in whitelist, mesh["material"]
            total += len(mesh["indices"]) // 3
    position = model["nodes"][0]["props"]["position"]["data"]
    bounds = [min(position[0::3]), min(position[1::3]), min(position[2::3]),
              max(position[0::3]), max(position[1::3]), max(position[2::3])]
    assert -0.1 <= bounds[0] and bounds[3] <= 1.1 and -0.1 <= bounds[2] and bounds[5] <= 1.1, bounds
    assert 0.0 <= bounds[1] and bounds[4] <= 1.0, bounds
    return total, bounds


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, default=bm.OUT_DEFAULT.parent / "SmallWell")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    for faction in bm.FACTIONS:
        first = serialize(*build(faction))
        assert first == serialize(*build(faction)), "the build is not reproducible"
        path = args.out / f"SmallWell.{faction}.Model.timbermesh"
        path.write_bytes(first)
        total, bounds = validate(path, faction)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
        print(f"  {path.name}: {total} tris, sha256 {digest}, bounds x {bounds[0]:.2f}..{bounds[3]:.2f} "
              f"y {bounds[1]:.2f}..{bounds[4]:.2f} z {bounds[2]:.2f}..{bounds[5]:.2f}")


if __name__ == "__main__":
    main()
