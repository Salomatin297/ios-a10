"""Contract tests for the probe131 sweetgl diagnostics (0185 companion)."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
EAGL = (ROOT / "sweetgl" / "eagl.c").read_text(encoding="utf-8")
SWEETGL = (ROOT / "sweetgl" / "sweetgl.c").read_text(encoding="utf-8")


def prog7_body():
    start = EAGL.index("skip_untextured_prog7(")
    end = EAGL.index("sgl_DrawArrays(", start)
    return EAGL[start:end]


class SweetglProbe131Tests(unittest.TestCase):
    def test_diag_marker_moved_on_from_probe131(self):
        self.assertNotIn("diag-probe131-20261212", SWEETGL)
        self.assertNotIn("diag-probe130-20261212", SWEETGL)

    def test_position_bbox_reads_the_bound_client_array(self):
        start = EAGL.index("prog7_position_bbox(")
        end = EAGL.index("skip_untextured_prog7(", start)
        body = EAGL[start:end]
        self.assertIn('glGetAttribLocation(prog, "vertex_position")', body)
        for query in ("GL_VERTEX_ATTRIB_ARRAY_ENABLED",
                      "GL_VERTEX_ATTRIB_ARRAY_SIZE",
                      "GL_VERTEX_ATTRIB_ARRAY_TYPE",
                      "GL_VERTEX_ATTRIB_ARRAY_STRIDE",
                      "GL_VERTEX_ATTRIB_ARRAY_BUFFER_BINDING",
                      "GL_VERTEX_ATTRIB_ARRAY_POINTER"):
            self.assertIn(query, body)
        # Unknown geometry (VBO, non-float, no pointer) must fail open.
        self.assertIn("buf != 0", body)
        self.assertIn("type != GL_FLOAT", body)
        self.assertIn("return false;", body)
        # Indexed draws honour the element type.
        self.assertIn("GL_UNSIGNED_SHORT", body)
        self.assertIn("GLubyte", body)

    def test_program7_gate_uses_the_vertex_bbox_not_the_scissor(self):
        body = prog7_body()
        self.assertIn(
            "prog7_position_bbox(prog, itype, indices, first, count, bb)",
            body)
        self.assertIn("bbox_known", body)
        self.assertIn("bb[0] <= (GLfloat)vp[0] + eps", body)
        self.assertIn("bb[2] >= (GLfloat)(vp[0] + vp[2]) - eps", body)
        self.assertIn("bb[3] >= (GLfloat)(vp[1] + vp[3]) - eps", body)
        # A disabled/partial scissor alone no longer decides the skip.
        self.assertNotIn("bool full = !scissor_on ||", body)

    def test_program7_gate_logs_bbox_keep_and_skip(self):
        body = prog7_body()
        self.assertIn("keep prog 7 untextured draw %u bbox", body)
        self.assertIn("skip prog 7 untextured full-surface draw %u", body)
        self.assertIn("bbox ?", body)
        self.assertIn("scissor %d %d,%d %dx%d vp %d,%d %dx%d", body)

    def test_textured_and_non_program7_draws_are_untouched(self):
        body = prog7_body()
        self.assertIn("if (prog != 7) {", body)
        self.assertIn("if (tex != 0) {", body)
        self.assertIn("return false;", body)


if __name__ == "__main__":
    unittest.main()
