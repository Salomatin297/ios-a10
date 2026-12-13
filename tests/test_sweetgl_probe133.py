"""Contract tests for the probe133 sweetgl surface diagnostics."""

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


class SweetglProbe133Tests(unittest.TestCase):
    def test_diag_marker_moved_on_from_probe133(self):
        self.assertNotIn("diag-probe133-20261213", SWEETGL)
        self.assertNotIn("diag-probe132-20261212", SWEETGL)
        self.assertNotIn("diag-probe131-20261212", SWEETGL)

    def test_imported_surfaces_are_tracked_by_texture_name(self):
        self.assertIn("struct surf_tex {", EAGL)
        self.assertIn("static struct surf_tex surf_tex[TEXSZ_MAX];", EAGL)
        self.assertIn("static struct surf_fbo surf_fbos[256];", EAGL)
        body = function_body("surf_tex_note")
        self.assertIn("IOSurfaceGetID(s)", body)
        self.assertIn("st->w", body)
        self.assertIn("st->h", body)
        bind = function_body("bind_surface")
        self.assertIn("surf_tex_note(tex, s", bind)
        self.assertIn("probe133 import tex", bind)

    def test_fbo_attachments_log_the_first_complete_status(self):
        body = function_body("sgl_FramebufferTexture2DEXT")
        self.assertIn("probe133 FBO attach tex", body)
        self.assertIn("glCheckFramebufferStatus(target)", body)
        self.assertIn("surf_fbos[(uint32_t)fb & 255]", body)
        self.assertIn("surf_tex[texture].attached = 1", body)

    def test_uploads_to_surface_textures_are_logged(self):
        body = function_body("sgl_TexSubImage2D")
        self.assertIn("probe133 upload tex", body)
        self.assertIn("while (glGetError() != GL_NO_ERROR)", body)
        self.assertIn("surf %u %dx%d", body)
        self.assertIn("st->uploads++", body)
        image = function_body("sgl_TexImage2D")
        self.assertIn("probe133 teximage tex", image)
        self.assertIn("surf_tex_forget(tex)", image)
        self.assertIn("was_surf", image)

    def test_first_sampling_draw_reads_the_texture_back(self):
        body = function_body("surf_tex_read")
        self.assertIn("glReadPixels", body)
        self.assertIn("glGenFramebuffers(1, &probe133_fbo)", body)
        self.assertIn("lit %zu/%zu", body)
        prep = function_body("draw_prep")
        self.assertIn("probe133_draw_surfaces(prog)", prep)
        self.assertLess(prep.index("probe133_draw_surfaces(prog)"), prep.index("fbfetch_bind"))

    def test_surface_clears_and_draws_are_logged_once(self):
        clear = function_body("sgl_Clear")
        self.assertIn("probe133 clear surface tex", clear)
        self.assertIn("surf_tex[fs->tex].cleared = 1", clear)
        draw = function_body("probe133_draw_surfaces")
        self.assertIn("probe133 draw surface tex", draw)
        self.assertIn("surf_tex[fs->tex].drawn = 1", draw)

    def test_cpu_copies_forget_the_surface_marker(self):
        body = function_body("copy_surface")
        self.assertIn("surf_tex_forget(tex)", body)
        delete = function_body("sgl_DeleteTextures")
        self.assertIn("surf_tex_forget(textures[i])", delete)


if __name__ == "__main__":
    unittest.main()
