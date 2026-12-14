"""Contract tests for the probe134 sweetgl later icon re-reads."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
EAGL = (ROOT / "sweetgl" / "eagl.c").read_text(encoding="utf-8")
SWEETGL = (ROOT / "sweetgl" / "sweetgl.c").read_text(encoding="utf-8")


def function_body(name):
    token = name + "("
    start = EAGL.index(token)
    while not EAGL[EAGL.index(")", start) + 1:].lstrip().startswith("{"):
        start = EAGL.index(token, start + 1)
    end = EAGL.index("\n}\n", start) + 2
    return EAGL[start:end]


class SweetglProbe134Tests(unittest.TestCase):
    def test_diag_marker_moved_on_from_probe134(self):
        self.assertNotIn("diag-probe134-20261213", SWEETGL)
        self.assertNotIn("diag-probe133-20261213", SWEETGL)
        self.assertNotIn("diag-probe132-20261212", SWEETGL)

    def test_tracking_keeps_the_surface_for_later_reads(self):
        self.assertIn("IOSurfaceRef surface;", EAGL)
        self.assertIn("uint64_t import_ms;", EAGL)
        note = function_body("surf_tex_note")
        self.assertIn("CFRetain(s)", note)
        self.assertIn("st->import_ms = sweetgl_now_ms()", note)
        forget = function_body("surf_tex_forget")
        self.assertIn("CFRelease(surf_tex[tex].surface)", forget)

    def test_cpu_census_samples_the_whole_mapping(self):
        body = function_body("surf_tex_cpu_census")
        self.assertIn("IOSurfaceGetBaseAddress(s)", body)
        self.assertIn("IOSurfaceGetBytesPerRow(s)", body)
        self.assertIn("words / 1024 + 1", body)
        self.assertIn("*firstOut = first", body)

    def test_forced_read_reuses_the_framebuffer_readback(self):
        body = function_body("surf_tex_read")
        self.assertIn("const char *tag, int force", body)
        self.assertIn("(!force && surf_tex[tex].sampled)", body)
        self.assertIn("if (!force)", body)
        self.assertIn('sweet_drm_log("sweetgl: %s %s tex', body)
        draw = function_body("probe133_draw_surfaces")
        self.assertIn('"probe133 sample", 0', draw)

    def test_icon_surfaces_are_reread_after_import(self):
        body = function_body("probe134_reread")
        self.assertIn("surf_tex_cpu_census", body)
        self.assertIn("probe134 re-read %llums", body)
        self.assertIn('"probe134 sample", 1', body)
        tick = function_body("probe134_reread_tick")
        self.assertIn("st->w != 180 || st->h != 180", tick)
        self.assertIn("age >= 1500", tick)
        self.assertIn("age >= 6000", tick)
        self.assertIn("probe134_reread(tex, age)", tick)

    def test_tick_runs_before_the_first_sample_read(self):
        draw = function_body("probe133_draw_surfaces")
        self.assertLess(draw.index("probe134_reread_tick()"),
                        draw.index("glGetIntegerv(GL_FRAMEBUFFER_BINDING"))


if __name__ == "__main__":
    unittest.main()
