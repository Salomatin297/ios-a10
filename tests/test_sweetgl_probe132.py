"""Contract tests for the probe132 sweetgl diagnostics (0185 companion)."""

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


class SweetglProbe132Tests(unittest.TestCase):
    def test_diag_marker_moved_on_from_probe132(self):
        self.assertNotIn("diag-probe132-20261212", SWEETGL)
        self.assertNotIn("diag-probe131-20261212", SWEETGL)
        self.assertNotIn("diag-probe130-20261212", SWEETGL)

    def test_surfaces_import_first_and_copy_only_as_fallback(self):
        start = EAGL.index("bool can_copy = !multi;")
        end = EAGL.index("uint32_t handle = 0;", start)
        gate = EAGL[start:end]
        self.assertNotIn("pitch % 64", gate)
        self.assertIn("copy_format", gate)
        self.assertIn("upload_format(fourcc", gate)

        start = EAGL.index("if (img.res == NULL) {")
        end = EAGL.index("_mesa_EGLImageTargetTexture2DOES", start)
        fallback = EAGL[start:end]
        self.assertIn("can_copy && copy_format != 0", fallback)
        self.assertIn("failed, CPU copy", fallback)
        self.assertIn("return copy_surface(s, target, copy_format, copy_type", fallback)

    def test_w30r_surfaces_map_to_30_bit_rgb(self):
        self.assertIn("case 'w30r':", EAGL)
        self.assertIn(
            "return gl_format(GL_RGB10_A2, GL_UNSIGNED_INT_2_10_10_10_REV, internalformat);",
            EAGL)
        self.assertIn("return PIPE_FORMAT_B10G10R10A2_UNORM;", EAGL)
        self.assertIn("*internalformat = GL_RGB10_A2;", EAGL)
        upload = EAGL[EAGL.index("upload_format(uint32_t fourcc"):]
        self.assertIn(
            "case 'w30r': *format = GL_RGBA; *type = GL_UNSIGNED_INT_2_10_10_10_REV; break;",
            upload)

    def test_copy_drains_stale_errors_before_upload(self):
        body = function_body("copy_surface")
        self.assertIn("while (glGetError() != GL_NO_ERROR)", body)
        self.assertIn("drained %u stale GL error", body)
        self.assertLess(body.index("while (glGetError()"), body.index("glTexSubImage2D"))
        # One drain loop plus exactly one error read for this copy's upload
        # (the third textual hit is the comment explaining the drain).
        self.assertEqual(body.count("while (glGetError() != GL_NO_ERROR)"), 1)
        self.assertEqual(body.count("GLenum e = glGetError();"), 1)

    def test_refresh_reuses_the_texture_storage(self):
        body = function_body("copy_surface")
        self.assertIn("bool in_place = cp != NULL && cp->surface == s", body)
        for field in ("cp->alloc_w", "cp->alloc_h", "cp->ifmt", "cp->format", "cp->type"):
            self.assertIn(field, body)
        self.assertIn("glTexSubImage2D(target, 0, 0, 0", body)
        self.assertIn("glTexImage2D(target, 0, ifmt", body)
        self.assertLess(body.index("if (in_place)"), body.index("glTexSubImage2D"))

    def test_render_target_refresh_keeps_gpu_content(self):
        body = function_body("copy_refresh")
        self.assertIn("c->render_target && c->empty", body)
        self.assertIn("surface_is_empty(base, pitch, h)", body)
        self.assertIn("keep GPU content surf %u tex %u", body)
        self.assertIn("return;", body)
        fb = function_body("sgl_FramebufferTexture2DEXT")
        self.assertIn("copies[texture].render_target = 1", fb)
        self.assertIn("attachment == GL_COLOR_ATTACHMENT0", fb)

    def test_nop_blur_mip_draws_are_skipped(self):
        body = function_body("skip_nop_program")
        self.assertIn("nop_programs[prog]", body)
        self.assertIn("skip 0x26 nop draw", body)
        link = function_body("sgl_LinkProgramARB")
        self.assertIn("texfn_link(H(program), nop_shaders, n_nop_shaders, nop_programs)", link)
        self.assertIn("texfn_link(H(program), vblur_shaders, n_vblur_shaders, vblur_programs)", link)
        for draw in ("sgl_DrawArrays", "sgl_DrawElements"):
            body = function_body(draw)
            self.assertIn("skip_nop_program()", body)
            self.assertLess(body.index("skip_nop_program()"), body.index("draw_prep"))

    def test_variable_blur_uses_eight_taps_and_a_16_px_cap(self):
        self.assertIn('"  r = min(r, 16.);\\n"', EAGL)
        self.assertIn('"  for (int i = 1; i <= 8; i++) {\\n"', EAGL)
        self.assertIn('"    mediump float f = float(i) / 8.;\\n"', EAGL)
        self.assertNotIn("i <= 24", EAGL)
        for draw in ("sgl_DrawArrays", "sgl_DrawElements"):
            body = function_body(draw)
            self.assertIn("note_vblur_program();", body)

    def test_vblur_radius_is_logged_once_per_program(self):
        body = function_body("note_vblur_program")
        self.assertIn('glGetUniformLocation(prog, "minmax_dir")', body)
        self.assertIn("static uint8_t shown[PROG_MAX]", body)
        self.assertIn("vblur prog %d minmax_dir", body)


if __name__ == "__main__":
    unittest.main()
