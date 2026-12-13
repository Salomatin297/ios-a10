"""Contract tests for patch 0186 (probe134), incremental after 0185."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "xnu" / "patches" / "0186-a10-surface-icon-tracking.patch"


def added_text(patch):
    return "\n".join(
        line[1:] for line in patch.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )


class Patch0186ContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = PATCH.read_text(encoding="utf-8")
        cls.added = added_text(cls.patch)

    def test_only_sweetsurface_changes(self):
        files = [line for line in self.patch.splitlines()
                 if line.startswith("diff --git ")]
        self.assertEqual(files, [
            "diff --git a/iokit/Kernel/arm/SweetSurface.cpp "
            "b/iokit/Kernel/arm/SweetSurface.cpp",
        ])
        for forbidden in ("sweet_emmc.c", "a10_touch.c", "sweet_early.c",
                          "video_console.c", "SweetCPU.cpp",
                          "SweetFramebuffer.cpp", "SweetMali.cpp"):
            self.assertNotIn(forbidden, self.patch)

    def test_only_icon_surfaces_are_tracked(self):
        self.assertIn("s->width == 180 && s->height == 180", self.added)
        self.assertIn("logged >= 400", self.added)
        self.assertIn("probe134 %s %s id %u arg %u nz %u first %08x",
                      self.added)

    def test_census_samples_the_kernel_mapping(self):
        for needle in (
            "sweet_surface_probe134_census(SweetSurface *s",
            "uintptr_t base = s->kernelAddress();",
            "s->memory != NULL ? (size_t)s->memory->getLength() : 0",
            "words / 1024 + 1",
            "*firstOut = first;",
        ):
            self.assertIn(needle, self.added)

    def test_create_lookup_and_port_handoff_are_logged(self):
        for needle in (
            'sweet_surface_probe134_log("create", s, (uint32_t)ret, 0, 0);',
            'sweet_surface_probe134_log("lookup", s, 0, 0, 0);',
            'sweet_surface_probe134_log("lookup-port", s, 0, 0, 0);',
            'sweet_surface_probe134_log("send-port", s, 0, 0, 0);',
        ):
            self.assertIn(needle, self.added)

    def test_every_icon_lock_and_unlock_is_logged_with_content(self):
        lock = self.added.index('sweet_surface_probe134_log("lock", s,')
        unlock = self.added.index('sweet_surface_probe134_log("unlock", s,')
        self.assertIn("sweet_surface_probe134_census(s, &nz, &first);",
                      self.added)
        self.assertIn("wrote ? 1 : (uint32_t)(uintptr_t)options,",
                      self.added)
        # The unlock log sits between the unchanged flush/census block and
        # the seed update, so it reports what the writer actually left.
        seed = self.patch.index(
            "IOReturn ret = sweet_surface_seed_out(s, seedOut, wrote);")
        self.assertLess(
            self.patch.index('+\t\tsweet_surface_probe134_log("unlock", s,'),
            seed)
        self.assertLess(
            self.patch.index('+\t\tsweet_surface_probe134_log("lock", s,'),
            seed)
        self.assertTrue(lock < unlock)

    def test_existing_unlock_census_is_kept(self):
        removed = "\n".join(
            line[1:] for line in self.patch.splitlines()
            if line.startswith("-") and not line.startswith("---")
        )
        self.assertNotIn("SWEET SURF: unlock flush id", removed)
        self.assertNotIn("sweet_flush_dcache", removed)


if __name__ == "__main__":
    unittest.main()
