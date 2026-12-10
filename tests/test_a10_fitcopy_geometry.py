#!/usr/bin/env python3
"""Offline geometry tests for the A10 panel fit copy (scratch patch 0178).

AppleCLCD::present() scales the 1125x2436 compositor surface (BGRA, source
bytes-per-row 4608) into the 720x1560 panel (stride 2880) with a 16.16
fixed-point nearest-neighbour loop.  The output is scanned out directly at
0xEC000000, so a wrong source stride or a tile-major source read as linear
turns vertical lines into diagonals or combs.

These tests port the exact loop and check:

  * a linear 1125x2436 surface with bpr 4608 keeps every vertical line in
    the same output column on every row;
  * rectangle sides stay straight;
  * reading the same buffer with the unaligned 4500-byte stride shears;
  * reading a 16x16 tile-major buffer as linear shears;
  * 0178 waits for the frame sequence and flushes the surface, and the fit
    path now rejects tiled surfaces instead of reading them as linear.

No QEMU, no device, no PIL: plain Python only.
"""

from pathlib import Path
from array import array
import unittest

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "xnu" / "patches" / \
    "0178-a10-mali-present-seq-fit-flush.patch"

SRC_W = 1125
SRC_H = 2436
SRC_BPR = 4608              # what swap reports and what the GPU writes
BAD_BPR = 4500              # 1125 * 4, no row alignment
DST_W = 720
DST_H = 1560
DST_BPR = 2880              # panel stride from AppleCLCD::start
WHITE = 0xFFFFFFFF
BLACK = 0xFF000000


def added_text(patch):
    return "\n".join(
        line[1:] for line in patch.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )


def make_linear(width=SRC_W, height=SRC_H, bpr=SRC_BPR, fill=BLACK):
    px = array("I", [fill]) * (width * height)
    buf = bytearray(bpr * height)
    view = memoryview(buf).cast("I")
    row_px = bpr // 4
    for y in range(height):
        view[y * row_px:y * row_px + width] = px[y * width:(y + 1) * width]
    return buf


def paint_vline(buf, x, bpr=SRC_BPR, color=WHITE):
    px = memoryview(buf).cast("I")
    row_px = bpr // 4
    for y in range(SRC_H):
        if x < SRC_W:
            px[y * row_px + x] = color


def paint_rect(buf, x0, y0, x1, y1, bpr=SRC_BPR, color=WHITE):
    px = memoryview(buf).cast("I")
    row_px = bpr // 4
    for x in range(x0, x1 + 1):
        px[y0 * row_px + x] = color
        px[y1 * row_px + x] = color
    for y in range(y0, y1 + 1):
        px[y * row_px + x0] = color
        px[y * row_px + x1] = color


def make_tiled_16x16(buf, bpr, width=SRC_W, height=SRC_H):
    """Store the same image in 16x16 tile-major order.

    Tile rows first, tiles left to right, then 16 rows of 16 pixels inside
    each tile.  This is the family of layouts the fit copy must not read as
    linear; the exact GPU u-order swizzle inside a tile does not matter for
    the straightness check.
    """
    tiles_x = (width + 15) // 16
    tiles_y = (height + 15) // 16
    out = bytearray(bpr * height)
    src_px = memoryview(buf).cast("I")
    dst_px = memoryview(out).cast("I")
    src_row = bpr // 4
    for ty in range(tiles_y):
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
                    dst_px[tile * 256 + iy * 16 + ix] = \
                        src_px[y * src_row + x]
    return out


def fit_copy(src, src_bpr, dst, dst_bpr=DST_BPR, dst_w=DST_W,
             dst_h=DST_H, src_w=SRC_W, src_h=SRC_H):
    """Exact port of the fixed-point nearest-neighbour loop in present().

    sw=src_w, sh=src_h, sx=sy=pdx=pdy=0, pw=dst_w, ph=dst_h:
        xstep = (sw << 16) / pw
        xacc  = 0
        for y: v = (y * sh) / ph
               acc = xacc
               for x: dst[x] = src[sx + (acc >> 16)]; acc += xstep
    Integer division truncates toward zero (all values are non-negative).
    """
    src_px = memoryview(src).cast("I")
    dst_px = memoryview(dst).cast("I")
    src_row = src_bpr // 4
    dst_row = dst_bpr // 4
    xstep = (src_w << 16) // dst_w
    xacc = 0
    for y in range(dst_h):
        v = (y * src_h) // dst_h
        row = v * src_row
        acc = xacc
        out = y * dst_row
        for x in range(dst_w):
            dst_px[out + x] = src_px[row + (acc >> 16)]
            acc += xstep


def white_columns(buf, y, width=DST_W, bpr=DST_BPR):
    px = memoryview(buf).cast("I")
    row = y * (bpr // 4)
    return tuple(x for x in range(width) if px[row + x] == WHITE)


class LinearFitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Full-height lines and a rectangle are separate sources so each
        # test knows exactly which columns to expect.
        cls.lines = make_linear()
        for x in (40, 600, SRC_W - 2):
            paint_vline(cls.lines, x)
        cls.dst_lines = bytearray(DST_BPR * DST_H)
        fit_copy(cls.lines, SRC_BPR, cls.dst_lines)

        cls.rect = make_linear()
        paint_rect(cls.rect, 100, 200, 500, 2000)
        cls.dst_rect = bytearray(DST_BPR * DST_H)
        fit_copy(cls.rect, SRC_BPR, cls.dst_rect)

    def test_vertical_lines_are_row_independent(self):
        baseline = white_columns(self.dst_lines, 0)
        self.assertTrue(baseline)
        for y in range(0, DST_H, 37):
            self.assertEqual(white_columns(self.dst_lines, y), baseline,
                             "vertical line moved at row %d" % y)

    def test_rectangle_sides_are_straight(self):
        # Rows 200..1200 map inside the rectangle (source y 312..1873):
        # only the two vertical sides are white, at the same columns.
        baseline = white_columns(self.dst_rect, 300)
        self.assertEqual(len(baseline), 2, baseline)
        for y in range(200, 1201, 23):
            self.assertEqual(white_columns(self.dst_rect, y), baseline,
                             "rectangle edge moved at row %d" % y)

    def test_every_source_pixel_read_stays_inside_the_surface(self):
        # The kernel guard is last = (sy+sh-1)*bpr + (sx+sw)*4.
        last = (SRC_H - 1) * SRC_BPR + SRC_W * 4
        self.assertLessEqual(last, len(self.lines))
        self.assertEqual(len(self.dst_lines), DST_H * DST_BPR)


class BrokenLayoutTests(unittest.TestCase):
    def test_wrong_source_stride_4500_shears_verticals(self):
        src = make_linear()
        paint_vline(src, 600)
        dst = bytearray(DST_BPR * DST_H)
        fit_copy(src, BAD_BPR, dst)          # buffer is really 4608-aligned
        top = white_columns(dst, 100)
        bottom = white_columns(dst, 1400)
        self.assertTrue(top)
        self.assertTrue(bottom)
        self.assertNotEqual(top, bottom,
                            "4500-byte stride did not shear the line")
        self.assertGreater(max(abs(a - b) for a in top for b in bottom), 20)

    def test_tiled_16x16_read_as_linear_shears_verticals(self):
        src = make_linear()
        paint_vline(src, 600)
        tiled = make_tiled_16x16(src, SRC_BPR)
        dst = bytearray(DST_BPR * DST_H)
        fit_copy(tiled, SRC_BPR, dst)
        xs = []
        rows_with_line = 0
        for y in range(DST_H):
            cols = white_columns(dst, y)
            if cols:
                rows_with_line += 1
                xs.extend(cols)
        # A correct linear read shows the line on every row at one column.
        # A tile-major buffer read as linear shows it only where the tile
        # happens to land, and at wildly different columns.
        self.assertTrue(xs)
        self.assertLess(rows_with_line, DST_H // 2,
                        "tiled line looked continuous")
        self.assertGreater(max(xs) - min(xs), 8,
                           "tiled line did not drift horizontally")

    def test_4500_buffer_would_be_read_out_of_bounds(self):
        # If the surface really were 4500 bytes per row but the driver used
        # the reported 4608, the last row would run past the allocation.
        small = bytearray(BAD_BPR * SRC_H)
        self.assertLess(len(small), (SRC_H - 1) * SRC_BPR + SRC_W * 4)


class PatchContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = PATCH.read_text(encoding="utf-8")
        cls.added = added_text(cls.patch)

    def test_patch_is_incremental_and_touches_only_the_two_sources(self):
        files = [line for line in self.patch.splitlines()
                 if line.startswith("diff --git ")]
        self.assertEqual(files, [
            "diff --git a/iokit/Kernel/arm/SweetFramebuffer.cpp "
            "b/iokit/Kernel/arm/SweetFramebuffer.cpp",
            "diff --git a/iokit/Kernel/arm/SweetMali.cpp "
            "b/iokit/Kernel/arm/SweetMali.cpp",
        ])
        self.assertNotIn("sweet_emmc.c", self.patch)

    def test_sequence_is_captured_in_swap_and_waited_in_present(self):
        capture = self.added.index("fPendingSeq = sweet_mali_seq();")
        wait = self.added.index("sweet_mali_wait_seq(seq);")
        self.assertLess(capture, wait)
        self.assertIn("fPendingSeq = sweet_mali_seq();", self.added)
        self.assertIn("fb->fPresentSeq = fb->fPendingSeq;", self.added)
        # Old marker stays for CI, but only as the queue-off fallback.
        self.assertIn("sweet_mali_wait_idle();", self.added)

    def test_present_flushes_the_surface_itself(self):
        self.assertIn("FlushPoC_DcacheRegion(sbase, (size_t)slen);",
                      self.added)
        self.assertIn("SWEET FB: flush surface %u len %llu", self.added)

    def test_fit_path_rejects_tiled_surfaces(self):
        self.assertIn("s->elementWidth == 1 && s->elementHeight == 1",
                      self.added)
        self.assertIn("elem %ux%u", self.added)
        self.assertIn("SWEET FB: geom %u %ux%u bpr %u", self.added)

    def test_surface_bo_diagnostic_is_present(self):
        self.assertIn("flush surface bo id %u %llu bytes va 0x%llx",
                      self.added)
        self.assertIn("flush job %u bos, %u surface", self.added)
        self.assertIn("surface bos %llu", self.added)

    def test_panel_dump_is_present(self):
        self.assertIn("panel dump after first fit copy", self.added)
        self.assertIn("SWEET FB: panel row %u%s", self.added)


if __name__ == "__main__":
    unittest.main()
