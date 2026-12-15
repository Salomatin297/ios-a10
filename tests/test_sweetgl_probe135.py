"""Contract tests for the probe135 icon fill and the probe136 flush."""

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


class SweetglProbe135Tests(unittest.TestCase):
    def test_diag_marker_moved_to_probe137(self):
        self.assertNotIn("diag-probe136-20261214", SWEETGL)
        self.assertNotIn("diag-probe135-20261214", SWEETGL)

    def test_only_the_blank_icon_geometry_is_filled(self):
        body = function_body("icon_placeholder_fill")
        self.assertIn("w != 180 || h != 180 || fourcc != 0", body)
        self.assertIn("pitch < w * 4", body)
        self.assertIn("IOSurfaceGetID(s)", body)

    def test_existing_content_is_never_overwritten(self):
        body = function_body("icon_placeholder_fill")
        self.assertIn("if (words[px] != 0)", body)
        self.assertIn("if (px < pixels)", body)
        self.assertIn("IOSurfaceUnlock(s, 0, NULL)", body)

    def test_lock_and_unlock_flush_the_cpu_writes(self):
        body = function_body("icon_placeholder_fill")
        lock = body.index("IOSurfaceLock(s, 0, NULL)")
        write = body.index("p[0] = 255;")
        unlock = body.index("IOSurfaceUnlock(s, 0, NULL)", write)
        self.assertLess(lock, write)
        self.assertLess(write, unlock)
        self.assertIn("recheck", body.lower())

    def test_pixels_use_the_sampled_byte_order(self):
        body = function_body("icon_placeholder_fill")
        self.assertIn("argb ? BYTE_ABGR : gl_format_in == GL_BGRA_EXT ? BYTE_BGRA : BYTE_RGBA", body)
        self.assertIn("if (order == BYTE_ABGR) {", body)
        self.assertIn("} else if (order == BYTE_BGRA) {", body)
        self.assertIn("p[0] = 255;     /* A */", body)
        self.assertIn("p[1] = (uint8_t)b;", body)
        self.assertIn("p[2] = (uint8_t)g;", body)
        self.assertIn("p[3] = (uint8_t)r;", body)
        self.assertIn("p[0] = (uint8_t)b;", body)
        self.assertIn("p[1] = (uint8_t)g;", body)
        self.assertIn("p[2] = (uint8_t)r;", body)
        self.assertIn("p[0] = (uint8_t)r;", body)
        self.assertIn("p[2] = (uint8_t)b;", body)
        self.assertIn("p[3] = 255;     /* A */", body)

    def test_colours_differ_per_surface(self):
        body = function_body("icon_placeholder_fill")
        self.assertIn("colors[id & 7]", body)
        self.assertIn("filled[nfilled++] = id", body)

    def test_flush_submits_without_waiting_for_the_gpu(self):
        body = function_body("sgl_Flush")
        self.assertIn("glFlush();", body)
        self.assertNotIn("glFinish();", body)
        self.assertIn("flush avg", EAGL)

    def test_fill_runs_before_the_egl_image_import(self):
        bind = function_body("bind_surface")
        self.assertIn("GLenum in_format = format, in_type = type;", bind)
        fill = bind.index("icon_placeholder_fill(s, w, h, pitch, fourcc, argb, in_format, in_type)")
        import_at = bind.index("sweet_drm_import_iosurface(")
        self.assertLess(fill, import_at)
        self.assertNotIn("if (argb) {\n\t\ticon_placeholder_fill", bind)


if __name__ == "__main__":
    unittest.main()
