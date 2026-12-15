"""Contract tests for patch 0189 (completion flush also skips surfaces)."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "xnu" / "patches" / "0189-a10-mali-skip-completion-surface-flush.patch"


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


class Patch0189ContractTests(unittest.TestCase):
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

    def test_completion_flush_skips_surfaces(self):
        self.assertIn("completion flush can skip surfaces too", self.added)
        self.assertIn("mali_flush_bos(bos, nbo, (req & 1) != 0);", self.removed)
        self.assertIn("mali_flush_bos(bos, nbo, false);", self.added)
        self.assertNotIn("(req & 1) != 0", self.added)

    def test_pre_submit_flush_and_gate_stay(self):
        # 0189 only changes the completion call; the 0188 pre-submit call is
        # not in this hunk and must not be removed.
        self.assertNotIn("surfaces are clean via unlock/swap", self.removed)
        self.assertIn("bool flush_surfaces", self.patch)
        self.assertNotIn("-	mali_flush_bos(bos, nbo, false);", self.patch)

    def test_wait_idle_comment_matches_present_flush(self):
        self.assertIn("not that the surface cache is clean", self.added)
        self.assertIn("present() flushes the presented surface itself", self.added)


if __name__ == "__main__":
    unittest.main()
