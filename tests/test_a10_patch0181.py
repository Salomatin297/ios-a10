"""Contract tests for scratch patch 0181 (probe119), incremental after 0180."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "xnu" / "patches" / "0181-a10-mali-cacheable-flush-iosurface.patch"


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


class Patch0181ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = PATCH.read_text(encoding="utf-8")
        cls.added = added_text(cls.patch)
        cls.removed = removed_text(cls.patch)

    def test_only_the_two_intended_sources_change(self):
        files = [line for line in self.patch.splitlines()
                 if line.startswith("diff --git ")]
        self.assertEqual(files, [
            "diff --git a/iokit/Kernel/arm/SweetMali.cpp "
            "b/iokit/Kernel/arm/SweetMali.cpp",
            "diff --git a/iokit/Kernel/arm/SweetSurface.cpp "
            "b/iokit/Kernel/arm/SweetSurface.cpp",
        ])
        self.assertNotIn("sweet_emmc.c", self.patch)
        self.assertNotIn("SweetFramebuffer.cpp", self.patch)
        self.assertNotIn("sweet_early.c", self.patch)
        self.assertNotIn("video_console.c", self.patch)

    def test_flush_prefers_the_cached_bytes_pointer(self):
        self.assertIn(
            "IOBufferMemoryDescriptor *buffer =",
            self.added)
        self.assertIn(
            "if (buffer != NULL && buffer->getBytesNoCopy() != NULL) {",
            self.added)
        self.assertIn(
            "va = (vm_offset_t)buffer->getBytesNoCopy();",
            self.added)
        self.assertIn("} else if (bo->kernelMap != NULL) {", self.added)
        self.assertIn(
            "va = (vm_offset_t)bo->kernelMap->getVirtualAddress();",
            self.patch)
        self.assertLess(
            self.added.index("if (buffer != NULL && buffer->getBytesNoCopy()"),
            self.added.index("} else if (bo->kernelMap != NULL) {"))

    def test_old_map_first_branch_and_comment_are_removed(self):
        self.assertIn("if (bo->kernelMap != NULL) {", self.removed)
        self.assertIn(
            "/* Cached at BO creation: never map/release per submitted job. */",
            self.removed)
        self.assertNotIn(
            "/* Cached at BO creation: never map/release per submitted job. */",
            self.added)

    def test_imported_iosurface_is_mapped_write_combined(self):
        self.assertIn(
            "s->mapCache = kIOMapWriteCombineCache;",
            self.added)
        self.assertIn(
            "s->mapCache = kIOMapDefaultCache;",
            self.removed)
        self.assertNotIn(
            "s->mapCache = kIOMapDefaultCache;",
            self.added)


if __name__ == "__main__":
    unittest.main()
