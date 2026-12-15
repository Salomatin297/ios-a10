"""Contract tests for probe137: skip large untextured scissor-off prog7 draws."""

from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
EAGL = (ROOT / "sweetgl" / "eagl.c").read_text(encoding="utf-8")
SWEETGL = (ROOT / "sweetgl" / "sweetgl.c").read_text(encoding="utf-8")


def prog7_body():
    start = EAGL.index("skip_untextured_prog7(")
    end = EAGL.index("sgl_DrawArrays(", start)
    return EAGL[start:end]


class SweetglProbe137Tests(unittest.TestCase):
    def test_diag_marker_is_probe137(self):
        self.assertIn("diag-probe137-20261215", SWEETGL)
        self.assertNotIn("diag-probe136-20261214", SWEETGL)

    def test_large_scissor_off_draws_are_skipped(self):
        body = prog7_body()
        self.assertIn("if (!scissor_on && bbox_known &&", body)
        self.assertIn("bb[2] - bb[0] > 160.0f || bb[3] - bb[1] > 160.0f", body)
        self.assertIn("skip prog 7 untextured large draw %u", body)
        self.assertIn("return true;", body)

    def test_gate_stays_inside_the_not_full_branch(self):
        body = prog7_body()
        not_full = body.index("if (!full) {")
        large = body.index("if (!scissor_on && bbox_known &&")
        kept = body.index("static unsigned kept;")
        self.assertLess(not_full, large)
        self.assertLess(large, kept)

    def test_small_scissor_enabled_and_unknown_bbox_draws_stay(self):
        body = prog7_body()
        # Scissor-enabled draws (the 150x150 icon masks) are never large-skipped.
        self.assertIn("!scissor_on && bbox_known", body)
        # Unknown bbox must fail open and keep the existing keep log.
        self.assertIn("keep prog 7 untextured draw %u bbox ?", body)
        self.assertIn("return false;", body)
        # The full-surface skip is unchanged.
        self.assertIn("skip prog 7 untextured full-surface draw %u", body)


if __name__ == "__main__":
    unittest.main()
