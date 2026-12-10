#!/usr/bin/env python3
"""Render work/probe116-fitcopy-sim.png: fit copy failure modes.

Panels (720x1560 panel each, shown at half size):
  1. linear source, bpr 4608, correct;
  2. same bytes read with bpr 4500 (diagonal shear);
  3. 16x16 tile-major source read as linear (comb/tiles);
  4. tile-major source detiled first, then the same fit copy.
"""
from pathlib import Path
import sys

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import test_a10_fitcopy_geometry as g  # noqa: E402

SRC_W, SRC_H, SRC_BPR = g.SRC_W, g.SRC_H, g.SRC_BPR
DST_W, DST_H, DST_BPR = g.DST_W, g.DST_H, g.DST_BPR


def build_source():
    img = Image.new("RGB", (SRC_W, SRC_H), (8, 10, 32))
    d = ImageDraw.Draw(img)
    # Horizontal bands give the shear something to bend.
    for y in range(0, SRC_H, 32):
        shade = 20 + (y * 60 // SRC_H)
        d.rectangle([0, y, SRC_W, y + 15],
                    fill=(shade, shade + 14, shade + 60))
    # High-frequency comb so a stride error shows as moire.
    for x in range(0, SRC_W, 4):
        d.line([(x, 0), (x, SRC_H)], fill=(24, 40, 96), width=1)
    for x in (40, 600, SRC_W - 2):
        d.line([(x, 0), (x, SRC_H)], fill=(255, 255, 255), width=1)
    d.rectangle([100, 200, 500, 2000], outline=(255, 255, 255), width=1)
    raw = img.convert("RGBA").tobytes("raw", "BGRA")
    src = bytearray(SRC_BPR * SRC_H)
    for y in range(SRC_H):
        src[y * SRC_BPR:y * SRC_BPR + SRC_W * 4] = \
            raw[y * SRC_W * 4:(y + 1) * SRC_W * 4]
    return src


def detile16(tiled, bpr, width=SRC_W, height=SRC_H):
    out = bytearray(bpr * height)
    src_px = memoryview(tiled).cast("I")
    dst_px = memoryview(out).cast("I")
    row = bpr // 4
    tiles_x = (width + 15) // 16
    for ty in range((height + 15) // 16):
        for tx in range(tiles_x):
            tile = ty * tiles_x + tx
            for iy in range(16):
                y = ty * 16 + iy
                if y >= height:
                    break
                for ix in range(16):
                    x = tx * 16 + ix
                    if x >= width:
                        break
                    dst_px[y * row + x] = src_px[tile * 256 + iy * 16 + ix]
    return out


def to_image(buf):
    return Image.frombuffer(
        "RGBA", (DST_W, DST_H), bytes(buf), "raw", "BGRA", 0, 1).convert("RGB")


def fit(src, bpr):
    dst = bytearray(DST_BPR * DST_H)
    g.fit_copy(src, bpr, dst)
    return dst


def main():
    src = build_source()
    linear = fit(src, SRC_BPR)
    bad_stride = fit(src, g.BAD_BPR)
    tiled = g.make_tiled_16x16(src, SRC_BPR)
    tiled_linear = fit(tiled, SRC_BPR)
    detiled = detile16(tiled, SRC_BPR)
    tiled_fixed = fit(detiled, SRC_BPR)

    panels = [
        ("1. linear, bpr 4608 (correct)", linear),
        ("2. same bytes, read bpr 4500", bad_stride),
        ("3. 16x16 tiled read as linear", tiled_linear),
        ("4. 16x16 detiled, then fit", tiled_fixed),
    ]
    scale = 0.5
    pw, ph = int(DST_W * scale), int(DST_H * scale)
    pad, top = 20, 60
    canvas = Image.new("RGB", (pad * 3 + pw * 2, top + pad + ph * 2 + pad),
                       (18, 18, 22))
    draw = ImageDraw.Draw(canvas)
    draw.text((pad, 16), "A10 fit copy 1125x2436 bpr4608 -> 720x1560 stride2880",
              fill=(230, 230, 230))
    for i, (label, buf) in enumerate(panels):
        px = pad + (i % 2) * (pw + pad)
        py = top + (i // 2) * (ph + pad + 18)
        draw.text((px, py - 14), label, fill=(210, 210, 210))
        canvas.paste(to_image(buf).resize((pw, ph), Image.LANCZOS), (px, py))

    out = ROOT.parent / "probe116-fitcopy-sim.png"
    canvas.save(out)
    print("wrote", out, canvas.size)


if __name__ == "__main__":
    main()
