"""sweetgl must force Mesa Panfrost render/import resources to linear."""

import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
FIXUP = ROOT / "sweetgl" / "mesa-fixup.py"


def load_fixup():
    spec = importlib.util.spec_from_file_location("mesa_fixup", FIXUP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LinearModifierPatchTests(unittest.TestCase):
    def test_patches_apply_and_force_drm_format_mod_linear(self):
        mf = load_fixup()
        old_import = """   uint64_t mod = whandle->modifier == DRM_FORMAT_MOD_INVALID
                     ? DRM_FORMAT_MOD_LINEAR
                     : whandle->modifier;
"""
        old_render = """   uint64_t chosen_mod = modifier != DRM_FORMAT_MOD_INVALID
                            ? modifier
                            : panfrost_best_modifier(screen, pres, fmt);
"""
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "pan_resource.c"
            p.write_text(old_import + old_render, encoding="utf-8")
            mf.patch(
                p, old_import,
                "   uint64_t mod = DRM_FORMAT_MOD_LINEAR;\n",
                "test import")
            mf.patch(
                p, old_render,
                "   uint64_t chosen_mod = DRM_FORMAT_MOD_LINEAR;\n",
                "test render")
            out = p.read_text(encoding="utf-8")

        self.assertIn("uint64_t mod = DRM_FORMAT_MOD_LINEAR;", out)
        self.assertIn("uint64_t chosen_mod = DRM_FORMAT_MOD_LINEAR;", out)
        self.assertNotIn("DRM_FORMAT_MOD_ARM_16X16_BLOCK_U_INTERLEAVED",
                         out)
        self.assertNotIn("DRM_FORMAT_MOD_ARM_AFBC", out)

    def test_mesa_fixup_contains_the_two_sweetgl_overrides(self):
        text = FIXUP.read_text(encoding="utf-8")
        self.assertIn("force IOSurface imports linear", text)
        self.assertIn("force render targets linear", text)
        self.assertIn("uint64_t mod = DRM_FORMAT_MOD_LINEAR;", text)
        self.assertIn("uint64_t chosen_mod = DRM_FORMAT_MOD_LINEAR;", text)
        self.assertIn("whandle->modifier", text)
        self.assertIn("panfrost_best_modifier(screen, pres, fmt);", text)


if __name__ == "__main__":
    unittest.main()
