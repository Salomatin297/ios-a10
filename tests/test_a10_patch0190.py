"""Contract tests for patch 0190 (composed pixel colour-order scan)."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "xnu" / "patches" / "0190-a10-framebuffer-color-order-scan.patch"


def added_text(patch):
    return "\n".join(
        line[1:] for line in patch.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )


def removed_text(patch):
    return "\n".join(
        line[1:] for line in patch.splitlines()
        if line.startswith("-") and not line.startswith("---")
    )


class Patch0190ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = PATCH.read_text(encoding="utf-8")
        cls.added = added_text(cls.patch)
        cls.removed = removed_text(cls.patch)
        lines = [line[1:] for line in cls.patch.splitlines()
                 if line.startswith("+") and not line.startswith("+++")]
        cls.func = "\n".join(lines)

    def test_only_the_framebuffer_changes(self):
        files = [line for line in self.patch.splitlines()
                 if line.startswith("diff --git ")]
        self.assertEqual(files, [
            "diff --git a/iokit/Kernel/arm/SweetFramebuffer.cpp "
            "b/iokit/Kernel/arm/SweetFramebuffer.cpp",
        ])

    def test_palette_is_the_known_placeholder_centres(self):
        for colour in ("0x5b, 0x8b, 0xd7", "0x5f, 0xba, 0x75",
                       "0xdd, 0x63, 0x5c", "0xdd, 0x9b, 0x3f",
                       "0xab, 0x71, 0xc8", "0x5c, 0xac, 0xba",
                       "0xdd, 0x5a, 0x73", "0xdd, 0xbd, 0x3f"):
            self.assertIn(colour, self.added)

    def test_both_byte_orders_are_counted(self):
        self.assertIn("sweet_fb_color_scan(", self.added)
        self.assertIn("panel order: memory bytes B,G,R", self.added)
        self.assertIn("RGBA order: memory bytes R,G,B", self.added)
        self.assertIn("p[2], pal[k][0]", self.added)
        self.assertIn("p[0], pal[k][0]", self.added)
        self.assertIn("bgr_hits", self.added)
        self.assertIn("rgb_hits", self.added)
        self.assertIn("bgr_best <= 12", self.added)
        self.assertIn("rgb_best <= 12", self.added)

    def test_scan_is_sampled_bounded_and_milestone_triggered(self):
        self.assertIn("#define SWEET_FB_COLOR_SCANS 12", self.added)
        self.assertIn("sweet_fb_color_scans < SWEET_FB_COLOR_SCANS", self.added)
        self.assertIn("color_present == 1 || (color_present % 8) == 0", self.added)
        self.assertIn("y += 4", self.added)
        self.assertIn("x += 4", self.added)

    def test_scans_composed_surface_and_panel(self):
        self.assertIn("SWEET FB: color scan %u fc %u surf", self.added)
        self.assertIn("SWEET FB: color scan %u fc %u panel", self.added)
        self.assertIn("sweet_fb_color_scan((const uint8_t *)fPixels", self.added)
        self.assertIn("(const uint8_t *)(src + s->offset)", self.added)
        self.assertIn("sw == (int32_t)s->width && sh == (int32_t)s->height", self.added)

    def test_copy_and_flush_paths_are_unchanged(self):
        self.assertNotIn("mali_flush_bos", self.added)
        self.assertNotIn("sweet_flush_dcache", self.removed)
        self.assertIn("sweet_fb_fit_copies++;", self.patch)
        self.assertNotIn("sweet_fb_fit_copies++;", self.removed)


if __name__ == "__main__":
    unittest.main()
