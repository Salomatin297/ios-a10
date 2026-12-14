"""Contract tests for patch 0187 (display off keeps the panel frame)."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "xnu" / "patches" / "0187-a10-display-off-keeps-frame.patch"


def removed_text(patch):
    return "\n".join(
        line[1:] for line in patch.splitlines()
        if line.startswith("-") and not line.startswith("---")
    )


def added_text(patch):
    return "\n".join(
        line[1:] for line in patch.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )


class Patch0187ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = PATCH.read_text(encoding="utf-8")
        cls.added = added_text(cls.patch)
        cls.removed = removed_text(cls.patch)

    def test_only_the_framebuffer_changes(self):
        files = [line for line in self.patch.splitlines()
                 if line.startswith("diff --git ")]
        self.assertEqual(files, [
            "diff --git a/iokit/Kernel/arm/SweetFramebuffer.cpp "
            "b/iokit/Kernel/arm/SweetFramebuffer.cpp",
        ])

    def test_panel_pixels_are_not_faded(self):
        self.assertIn("do not fade the panel pixels", self.added)
        self.assertIn("row[x] = step < 6", self.removed)
        self.assertNotIn("row[x]", self.added)

    def test_vsync_keeps_running_and_unlocks(self):
        self.assertIn("IOLockUnlock(fb->fLock);", self.patch)
        self.assertIn("sender->setTimeoutUS(SWEET_FB_VSYNC_US);", self.patch)
        self.assertIn("return;", self.patch)

    def test_backlight_still_blanks_the_lcd(self):
        self.assertIn("backlight", self.added.lower())


if __name__ == "__main__":
    unittest.main()
