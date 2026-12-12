"""Contract tests for patch 0183 (probe129), incremental after 0182."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "xnu" / "patches" / "0183-a10-panel-wb-touch-backlog.patch"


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


class Patch0183ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = PATCH.read_text(encoding="utf-8")
        cls.added = added_text(cls.patch)
        cls.removed = removed_text(cls.patch)

    def test_only_framebuffer_and_touch_change(self):
        files = [line for line in self.patch.splitlines()
                 if line.startswith("diff --git ")]
        self.assertEqual(files, [
            "diff --git a/iokit/Kernel/arm/SweetFramebuffer.cpp "
            "b/iokit/Kernel/arm/SweetFramebuffer.cpp",
            "diff --git a/bsd/dev/a10_touch.c b/bsd/dev/a10_touch.c",
        ])
        for forbidden in ("sweet_emmc.c", "SweetMali.cpp", "SweetSurface.cpp",
                          "sweet_early.c", "video_console.c"):
            self.assertNotIn(forbidden, self.patch)

    def test_panel_write_back_mapping_is_opt_in(self):
        self.assertIn('PE_parse_boot_argn("sweetfb_wb", &wb, sizeof(wb))',
                      self.added)
        self.assertIn(
            "fMap = fSurface->memory->map(kIOMapCopybackCache);", self.added)
        self.assertIn("SWEET FB: panel write-back mapping", self.added)
        self.assertIn("SWEET FB: panel write-back map failed", self.added)
        # The old write-combined mapping stays the default path.
        self.assertIn("fPixels = fSurface->kernelAddress();", self.added)

    def test_fit_copy_splits_gather_from_panel_time(self):
        for needle in (
            "uint64_t gather_ns = 0;",
            "uint64_t panel_ns = 0;",
            "uint64_t t_gather = mach_absolute_time();",
            "gather_ns += sweet_fb_ns_since(t_gather);",
            "panel_ns += sweet_fb_ns_since(t_gather);",
            "sweet_fb_phase_gather_ns += gather_ns;",
            "sweet_fb_phase_panel_ns += panel_ns;",
            "sweet_fb_phase_copy_ns += gather_ns + panel_ns;",
        ):
            self.assertIn(needle, self.added)

    def test_source_rows_are_prefetched(self):
        self.assertIn("__builtin_prefetch(", self.added)
        self.assertIn("row + sx + (int32_t)(acc >> 16) + 128", self.added)

    def test_direct_copy_counts_as_panel_time(self):
        self.assertIn("uint64_t t_direct = mach_absolute_time();", self.added)
        self.assertIn(
            "uint64_t direct_ns = sweet_fb_ns_since(t_direct);", self.added)
        self.assertIn("sweet_fb_phase_panel_ns += direct_ns;", self.added)

    def test_phase_log_reports_surface_gather_and_panel(self):
        self.assertIn(
            "SWEET FB: phase %u id %u wait %llu us surf %llu us stats %llu us "
            "copy %llu us gather %llu us panel %llu us tail %llu us fc %u",
            self.added)
        self.assertIn("sweet_fb_phase_id = id;", self.added)
        self.assertIn("sweet_fb_phase_id = 0;", self.added)

    def test_touch_queue_holds_the_whole_ic_queue(self):
        self.assertIn("#define A10_TOUCH_MAX_EVENTS       64", self.added)
        self.assertIn("total >= A10_TOUCH_MAX_EVENTS", self.added)

    def test_touch_backlog_is_drained_not_cleared(self):
        self.assertIn("left > A10_TOUCH_MAX_EVENTS / 2", self.added)
        self.assertIn("A10 TOUCH: backlog %d events, ", self.added)
        self.assertIn("event queue overflow", self.removed)
        self.assertNotIn("event queue overflow", self.added)
        # Only the invalid-alignment path may still clear the queue.
        self.assertEqual(self.added.count("SEC_TS_CMD_CLEAR_EVENT"), 0)

    def test_panel_flush_from_0179_is_untouched(self):
        self.assertNotIn("FlushPoC_DcacheRegion((vm_offset_t)fPixels",
                         self.patch)


if __name__ == "__main__":
    unittest.main()
