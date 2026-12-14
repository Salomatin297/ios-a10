"""Contract tests for patch 0188 (skip pre-submit surface cache flushes)."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "xnu" / "patches" / "0188-a10-mali-skip-preflush-surfaces.patch"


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


class Patch0188ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = PATCH.read_text(encoding="utf-8")
        cls.added = added_text(cls.patch)
        cls.removed = removed_text(cls.patch)

    def test_only_the_mali_driver_changes(self):
        files = [line for line in self.patch.splitlines()
                 if line.startswith("diff --git ")]
        self.assertEqual(files, [
            "diff --git a/iokit/Kernel/arm/SweetMali.cpp "
            "b/iokit/Kernel/arm/SweetMali.cpp",
        ])

    def test_pre_submit_flush_skips_surfaces(self):
        self.assertIn("mali_flush_bos(bos, nbo, false);", self.added)
        self.assertIn("mali_flush_bos(bos, nbo, true);", self.removed)
        self.assertNotIn("mali_flush_bos(bos, nbo, true);", self.added)

    def test_completion_flush_keeps_fragment_surfaces(self):
        self.assertIn("mali_flush_bos(bos, nbo, (req & 1) != 0);", self.patch)

    def test_flush_time_is_measured_per_queue_window(self):
        self.assertIn("g_q_flush_abs", self.added)
        self.assertIn("cache flush %llu ms", self.added)
        self.assertIn("absolutetime_to_nanoseconds(g_q_flush_abs", self.added)
        self.assertIn("g_q_flush_abs = 0;", self.added)


if __name__ == "__main__":
    unittest.main()
