"""Contract tests for patch 0185 (probe131), incremental after 0184."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "xnu" / "patches" / "0185-a10-real-cache-maintenance.patch"


def added_text(patch):
    return "\n".join(
        line[1:] for line in patch.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )


def added_code(patch):
    """Added lines that are not inside a C comment."""
    out = []
    for line in patch.splitlines():
        if not line.startswith("+") or line.startswith("+++"):
            continue
        text = line[1:].strip()
        if text.startswith("*") or text.startswith("/*") or text.startswith("//"):
            continue
        out.append(text)
    return "\n".join(out)


def removed_text(patch):
    return "\n".join(
        line[1:] for line in patch.splitlines()
        if line.startswith("-") and not line.startswith("---")
    )


class Patch0185ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = PATCH.read_text(encoding="utf-8")
        cls.added = added_text(cls.patch)
        cls.code = added_code(cls.patch)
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
                          "video_console.c", "SweetCPU.cpp"):
            self.assertNotIn(forbidden, self.patch)

    def test_real_dcache_loop_replaces_the_noop_helper(self):
        self.assertIn(
            'extern "C" void sweet_flush_dcache(vm_offset_t, size_t);',
            self.added)
        self.assertIn(
            "sweet_flush_dcache(vm_offset_t va, size_t len)", self.added)
        self.assertIn('"dc civac, %0"', self.patch)
        # A DSB before the loop keeps stale stores from surviving it.
        lead = self.patch.index('+	__asm__ volatile ("dsb sy" : : : "memory");')
        self.assertLess(lead, self.patch.index("for (; a < end; a += 64) {"))
        # No call site may still use the no-op xnu helper.
        self.assertNotIn("FlushPoC_DcacheRegion", self.code)
        for old in ("FlushPoC_DcacheRegion(page, PAGE_SIZE);",
                    "FlushPoC_DcacheRegion(va, (size_t)bo->size);",
                    "FlushPoC_DcacheRegion((vm_offset_t)base, len);",
                    "FlushPoC_DcacheRegion(sbase, (size_t)slen);",
                    "FlushPoC_DcacheRegion((vm_offset_t)fPixels,"):
            self.assertIn(old, self.removed)

    def test_bo_kernel_map_matches_the_import_cache_mode(self):
        self.assertIn("bo->kernelMap = md->map(cache);", self.added)
        self.assertIn("bo->kernelMap = md->map(kIOMapWriteCombineCache);",
                      self.removed)
        self.assertIn("fTask, kIOMapDefaultCache, false);", self.added)
        self.assertIn("SWEET MALI: import surface id %u %ux%u %llu bytes",
                      self.added)
        self.assertIn("s->width, s->height,", self.added)

    def test_surface_gather_mapping_experiment(self):
        for needle in (
            "sweet_gather_map",
            "kIOMapCopybackCache",
            "mode = gather_map == 2 ? kIOMapDefaultCache :",
            "mode = kIOMapWriteCombineCache;",
            "if (buffer != NULL && gather_map == 0) {",
        ):
            self.assertIn(needle, self.added)
        self.assertIn("return (uintptr_t)buffer->getBytesNoCopy();", self.patch)

    def test_unlock_scans_surface_content_after_the_flush(self):
        for needle in (
            "sweet_flush_dcache((vm_offset_t)base, len);",
            "proc_selfname(name, sizeof(name));",
            "uint32_t nz = 0, nsamp = 0, first = 0;",
            "SWEET SURF: unlock flush id %u %s len %llu %llu ns nz %u/%u",
            "first %08x",
        ):
            self.assertIn(needle, self.added)
        self.assertLess(
            self.added.index("sweet_flush_dcache((vm_offset_t)base, len);"),
            self.added.index("proc_selfname(name, sizeof(name));"))

    def test_create_log_names_offset_and_cache_mode(self):
        self.assertIn("off %u cache %u", self.added)

    def test_raw_row_gather_and_bench_geometry(self):
        for needle in (
            "fRawStage",
            'PE_parse_boot_argn("sweet_gather_raw",',
            "fRawStage = (uint32_t *)IOMallocData((size_t)cap * 4);",
            "memcpy(fRawStage, row + sx,",
            "*sp++ = fRawStage[",
            "SWEET FB: gather raw id %u %dx%d sw %d raw %llu ns down %llu ns",
            "map %d va 0x%llx phys 0x%llx",
            "kvtophys((vm_offset_t)src)",
        ):
            self.assertIn(needle, self.added)
        self.assertIn("#define SWEET_FB_PHASE_LOG 32", self.patch)
        # The raw path only runs when the source fits the stage.
        self.assertIn("(uint32_t)sw <= cap", self.added)

    def test_panel_and_surface_flushes_use_the_real_helper(self):
        for needle in (
            "sweet_flush_dcache(sbase, (size_t)slen);",
            "sweet_flush_dcache(s->kernelAddress(), (size_t)dlen);",
            "sweet_flush_dcache((vm_offset_t)fPixels, "
            "(size_t)fHeight * fRowBytes);",
        ):
            self.assertIn(needle, self.added)

    def test_panel_write_back_controls_are_untouched(self):
        self.assertNotIn('PE_parse_boot_argn("sweetfb_wb"', self.patch)


if __name__ == "__main__":
    unittest.main()
