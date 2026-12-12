"""Contract tests for patch 0184 (probe130), incremental after 0183."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "xnu" / "patches" / "0184-a10-cacheable-surfaces-gather.patch"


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


class Patch0184ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = PATCH.read_text(encoding="utf-8")
        cls.added = added_text(cls.patch)
        cls.removed = removed_text(cls.patch)

    def test_only_three_sources_change(self):
        files = [line for line in self.patch.splitlines()
                 if line.startswith("diff --git ")]
        self.assertEqual(files, [
            "diff --git a/iokit/Kernel/arm/SweetFramebuffer.cpp "
            "b/iokit/Kernel/arm/SweetFramebuffer.cpp",
            "diff --git a/iokit/Kernel/arm/SweetMali.cpp "
            "b/iokit/Kernel/arm/SweetMali.cpp",
            "diff --git a/iokit/Kernel/arm/SweetSurface.cpp "
            "b/iokit/Kernel/arm/SweetSurface.cpp",
        ])
        for forbidden in ("sweet_emmc.c", "a10_touch.c", "sweet_early.c",
                          "video_console.c"):
            self.assertNotIn(forbidden, self.patch)

    def test_user_mapping_is_cacheable_by_default(self):
        self.assertIn('PE_parse_boot_argn("sweet_user_wc", &wc, sizeof(wc))',
                      self.added)
        self.assertIn("s->mapCache = sweet_surface_user_wc() ?", self.added)
        self.assertIn("kIOMapWriteCombineCache : kIOMapDefaultCache;", self.added)
        # 0181's unconditional write-combined mapping is replaced.
        self.assertIn("s->mapCache = kIOMapWriteCombineCache;", self.removed)
        self.assertNotIn("s->mapCache = kIOMapWriteCombineCache;", self.added)

    def test_unlock_cleans_before_the_seed_moves(self):
        self.assertIn(
            "bool wrote = !((uintptr_t)options & kIOSurfaceLockReadOnly);",
            self.added)
        self.assertIn("FlushPoC_DcacheRegion((vm_offset_t)base, len);",
                      self.added)
        self.assertIn(
            "IOReturn ret = sweet_surface_seed_out(s, seedOut, wrote);",
            self.added)
        self.assertLess(
            self.added.index("FlushPoC_DcacheRegion((vm_offset_t)base, len);"),
            self.added.index(
                "IOReturn ret = sweet_surface_seed_out(s, seedOut, wrote);"))
        self.assertIn("SWEET SURF: unlock flush id %u len %llu %llu ns",
                      self.added)
        # The old unlock passed the read-only test inline, after the flush
        # would have happened.
        self.assertIn(
            "IOReturn ret = sweet_surface_seed_out(s, seedOut,\n"
            "\t    !((uintptr_t)options & kIOSurfaceLockReadOnly));",
            self.removed)

    def test_gather_benchmark_reads_the_kernel_alias(self):
        for needle in (
            "sweet_fb_gather_bench_logged < 6",
            "SWEET FB: gather bench %u %dx%d bpr %u %u px x8 %llu ns",
            "memcpy(stage, bp, (size_t)bench_px * 4);",
            "(uint64_t)sx * 4;",
        ):
            self.assertIn(needle, self.added)

    def test_scaled_source_rows_are_reused(self):
        for needle in (
            "int32_t last_v = -1;",
            "if (v != last_v) {",
            "reused_rows++;",
            "sweet_fb_phase_reused_rows += reused_rows;",
            "reuse %llu/%llu fc %u",
            "sweet_fb_phase_reused_rows = 0;",
        ):
            self.assertIn(needle, self.added)
        # The reused row still writes every destination row.
        self.assertIn("memcpy((void *)(fPixels +", self.patch)

    def test_completion_surface_flush_only_for_fragment_jobs(self):
        self.assertIn(
            "static void mali_flush_bos(SweetMaliBO **bos, uint32_t nbo, "
            "bool flush_surfaces);", self.added)
        self.assertIn("mali_flush_bos(bos, nbo, true);", self.added)
        self.assertIn("mali_flush_bos(bos, nbo, (req & 1) != 0);", self.added)
        self.assertIn("if (!flush_surfaces) {", self.added)
        self.assertIn("mali_flush_bos(bos, nbo);", self.removed)

    def test_panel_write_back_path_from_0183_is_untouched(self):
        self.assertNotIn('PE_parse_boot_argn("sweetfb_wb"', self.patch)
        self.assertNotIn("kIOMapCopybackCache", self.patch)


if __name__ == "__main__":
    unittest.main()
