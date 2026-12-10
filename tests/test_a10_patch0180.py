"""Contract tests for scratch patch 0180 (probe118), incremental after 0179."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "xnu" / "patches" / "0180-a10-panel-volatile-stores.patch"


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


class Patch0180ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = PATCH.read_text(encoding="utf-8")
        cls.added = added_text(cls.patch)
        cls.removed = removed_text(cls.patch)

    def test_only_framebuffer_changes_and_no_forbidden_source(self):
        files = [line for line in self.patch.splitlines()
                 if line.startswith("diff --git ")]
        self.assertEqual(files, [
            "diff --git a/iokit/Kernel/arm/SweetFramebuffer.cpp "
            "b/iokit/Kernel/arm/SweetFramebuffer.cpp",
        ])
        self.assertNotIn("sweet_emmc.c", self.patch)
        self.assertNotIn("SweetMali.cpp", self.patch)
        self.assertNotIn("sweet_early.c", self.patch)
        self.assertNotIn("video_console.c", self.patch)

    def test_scaled_fit_dst_is_volatile_uint32(self):
        self.assertIn(
            "volatile uint32_t *dst = "
            "(volatile uint32_t *)(fPixels + (uint64_t)y * fRowBytes);",
            self.added)
        self.assertIn(
            "uint32_t *dst = (uint32_t *)(fPixels + (uint64_t)y * fRowBytes);",
            self.removed)
        self.assertIn("dst[x]", self.patch)

    def test_nonfit_row_memcpy_is_scalar_volatile_copy(self):
        self.assertIn("memcpy((void *)(fPixels", self.removed)
        self.assertNotIn("memcpy((void *)(fPixels", self.added)
        self.assertIn(
            "volatile uint32_t *dst = (volatile uint32_t *)"
            "(fPixels + (uint64_t)(dy + y) * fRowBytes + "
            "(uint64_t)dx * 4);", self.added)
        self.assertIn("const uint32_t *row = (const uint32_t *)", self.added)
        self.assertIn("for (int32_t x = 0; x < w; x++) {", self.added)
        self.assertIn("dst[x] = row[x];", self.added)

    def test_panel_output_cache_flush_from_0179_is_not_in_this_patch(self):
        self.assertNotIn("FlushPoC_DcacheRegion", self.added)
        self.assertNotIn("FlushPoC_DcacheRegion", self.removed)


if __name__ == "__main__":
    unittest.main()
