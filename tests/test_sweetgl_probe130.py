"""Contract tests for the probe130 sweetgl diagnostics (0184 companion)."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
EAGL = (ROOT / "sweetgl" / "eagl.c").read_text(encoding="utf-8")
SWEETGL = (ROOT / "sweetgl" / "sweetgl.c").read_text(encoding="utf-8")


class SweetglProbe130Tests(unittest.TestCase):
    def test_program7_skip_checks_the_real_binding_and_the_scissor(self):
        start = EAGL.index("skip_untextured_prog7(")
        end = EAGL.index("sgl_DrawArrays(", start)
        body = EAGL[start:end]
        self.assertIn("GL_TEXTURE_BINDING_2D", body)
        self.assertIn("GL_SCISSOR_TEST", body)
        self.assertIn("GL_SCISSOR_BOX", body)
        self.assertIn("GL_VIEWPORT", body)
        # A narrow scissor (the 150x150 icon mask) must be drawn.
        self.assertIn("if (!full) {", body)
        self.assertIn("return false;", body)

    def test_program7_skip_keeps_the_untextured_full_surface_case(self):
        start = EAGL.index("skip_untextured_prog7(")
        end = EAGL.index("sgl_DrawArrays(", start)
        body = EAGL[start:end]
        self.assertIn("skip prog 7 untextured full-surface draw", body)
        self.assertIn("keep prog 7 untextured draw", body)

    def test_empty_copied_surfaces_are_refreshed_periodically(self):
        self.assertIn("#define EMPTY_REFRESH_MS 250", EAGL)
        self.assertIn("#define EMPTY_REFRESH_MAX 24", EAGL)
        self.assertIn("surface_is_empty(", EAGL)
        self.assertIn("late content surf %u", EAGL)
        self.assertIn("empty refresh surf %u", EAGL)
        # A normal seed change keeps refreshing without the periodic path.
        self.assertIn("IOSurfaceGetSeed(c->surface)", EAGL)

    def test_first_surface_copy_is_logged_without_trace(self):
        self.assertIn("copy surf %u tex %u %zux%zu pitch %zu", EAGL)
        self.assertIn('strcmp(why, "refresh") != 0', EAGL)

    def test_diag_marker_is_probe130(self):
        self.assertIn("diag-probe130-20261212", SWEETGL)
        self.assertNotIn("diag-probe126-20261212", SWEETGL)


if __name__ == "__main__":
    unittest.main()
