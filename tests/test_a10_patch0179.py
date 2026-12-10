"""Contract tests for scratch patch 0179 (probe117), incremental after 0178."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "xnu" / "patches" / "0179-a10-panel-flush-bo-map.patch"


def added_text(patch):
    return "\n".join(
        line[1:] for line in patch.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )


class Patch0179ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = PATCH.read_text(encoding="utf-8")
        cls.added = added_text(cls.patch)

    def test_only_the_two_intended_sources_change(self):
        files = [line for line in self.patch.splitlines()
                 if line.startswith("diff --git ")]
        self.assertEqual(files, [
            "diff --git a/iokit/Kernel/arm/SweetFramebuffer.cpp "
            "b/iokit/Kernel/arm/SweetFramebuffer.cpp",
            "diff --git a/iokit/Kernel/arm/SweetMali.cpp "
            "b/iokit/Kernel/arm/SweetMali.cpp",
        ])
        self.assertNotIn("sweet_emmc.c", self.patch)
        self.assertNotIn("sweet_early.c", self.patch)
        self.assertNotIn("video_console.c", self.patch)

    def test_panel_is_fully_flushed_after_fit_copy(self):
        self.assertIn('__asm__ volatile ("dsb sy" ::: "memory");', self.added)
        self.assertIn(
            "FlushPoC_DcacheRegion((vm_offset_t)fPixels, "
            "(size_t)fHeight * fRowBytes);", self.added)
        self.assertIn("if (fPixels != 0) {", self.added)

    def test_every_bo_gets_a_persistent_cached_kernel_map(self):
        self.assertIn(
            "bo->kernelMap = md->map(kIOMapWriteCombineCache);", self.added)
        self.assertNotIn(
            "if (OSDynamicCast(IOBufferMemoryDescriptor, md) == NULL) {",
            self.added)
        removed_condition = [
            line for line in self.patch.splitlines()
            if line.startswith("-") and not line.startswith("---") and
            "OSDynamicCast(IOBufferMemoryDescriptor, md) == NULL" in line
        ]
        self.assertTrue(removed_condition)

    def test_flush_prefers_kernel_map_with_safe_fallback(self):
        self.assertIn("if (bo->kernelMap != NULL) {", self.added)
        self.assertIn(
            "va = (vm_offset_t)bo->kernelMap->getVirtualAddress();",
            self.patch)
        self.assertIn("} else {", self.added)
        self.assertIn(
            "OSDynamicCast(IOBufferMemoryDescriptor, bo->md);", self.added)
        self.assertIn("buffer->getBytesNoCopy() != NULL", self.added)

    def test_no_per_job_mapping_or_release(self):
        self.assertNotIn("md->map(", self.added.replace(
            "bo->kernelMap = md->map(kIOMapWriteCombineCache);", ""))
        self.assertNotIn("kernelMap->release()", self.added)
        self.assertNotIn("bo->md->map(", self.added)


if __name__ == "__main__":
    unittest.main()
