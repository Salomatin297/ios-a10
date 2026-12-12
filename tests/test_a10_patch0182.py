"""Contract tests for patch 0182 (probe128), incremental after 0181."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "xnu" / "patches" / "0182-a10-panel-row-stage.patch"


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


class Patch0182ContractTests(unittest.TestCase):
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
        for forbidden in ("sweet_emmc.c", "SweetMali.cpp", "sweet_early.c",
                          "video_console.c"):
            self.assertNotIn(forbidden, self.patch)

    def test_scaled_fit_gathers_into_a_cacheable_row_stage(self):
        self.assertIn("uint32_t *stage = fRowStage;", self.added)
        self.assertIn("*sp++ = row[sx + (int32_t)(acc >> 16)];", self.added)
        self.assertIn("memcpy((void *)(fPixels +", self.added)
        self.assertIn("(size_t)(x1 - x0) * 4);", self.added)
        self.assertIn(
            "volatile uint32_t *dst = (volatile uint32_t *)\n"
            "\t\t\t\t\t\t    (fPixels + (uint64_t)y * fRowBytes);",
            self.added)

    def test_nonfit_copy_is_one_memcpy_per_row(self):
        self.assertIn("memcpy((void *)(fPixels + (uint64_t)(dy + y) * fRowBytes", self.added)
        self.assertIn("(size_t)w * 4);", self.added)
        self.assertIn("for (int32_t x = 0; x < w; x++) {", self.removed)
        self.assertIn("dst[x] = row[x];", self.removed)

    def test_row_stage_is_allocated_once_in_start(self):
        self.assertIn("fRowStage = (uint32_t *)IOMallocData((size_t)fWidth * 4);",
                      self.added)
        self.assertIn("no row stage, scalar panel stores", self.added)

    def test_present_phase_timing_is_added(self):
        for needle in (
            "sweet_fb_phase_wait_ns += sweet_fb_ns_since(t_phase);",
            "sweet_fb_phase_surf_ns += sweet_fb_ns_since(t_phase);",
            "sweet_fb_phase_stats_ns += sweet_fb_ns_since(t_phase);",
            "sweet_fb_phase_copy_ns += sweet_fb_ns_since(t_phase);",
            "sweet_fb_phase_tail_ns += sweet_fb_ns_since(t_phase);",
            "SWEET FB: phase %u wait %llu us surf %llu us stats %llu us copy %llu us tail %llu us fc %u",
        ):
            self.assertIn(needle, self.added)

    def test_panel_output_cache_flush_from_0179_is_kept(self):
        self.assertNotIn("FlushPoC_DcacheRegion", self.removed)
        self.assertNotIn("FlushPoC_DcacheRegion((vm_offset_t)fPixels", self.added)


if __name__ == "__main__":
    unittest.main()
