import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.styles import RESET, Styles, detect_color_mode


class DetectColorModeTests(unittest.TestCase):
    def test_colorterm_truecolor(self):
        self.assertEqual(detect_color_mode({"COLORTERM": "truecolor"}), "true")
        self.assertEqual(detect_color_mode({"COLORTERM": "24bit"}), "true")

    def test_windows_terminal_is_truecolor(self):
        self.assertEqual(detect_color_mode({"WT_SESSION": "abc"}), "true")

    def test_256_color_term(self):
        self.assertEqual(detect_color_mode({"TERM": "xterm-256color"}), "256")

    def test_plain_or_dumb_term_is_16(self):
        self.assertEqual(detect_color_mode({"TERM": "dumb"}), "16")
        self.assertEqual(detect_color_mode({}), "16")

    def test_default_reads_the_process_environment(self):
        with mock.patch.dict(os.environ, {"COLORTERM": "truecolor"}, clear=True):
            self.assertEqual(detect_color_mode(), "true")
        with mock.patch.dict(os.environ, {"TERM": "xterm-256color"}, clear=True):
            self.assertEqual(detect_color_mode(), "256")
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(detect_color_mode(), "16")


class StylesTests(unittest.TestCase):
    def test_truecolor_codes(self):
        styles = Styles("true")
        self.assertEqual(styles.paper, "\x1b[38;2;232;224;192m")
        self.assertEqual(styles.hi, "\x1b[1;38;2;251;251;222m")
        self.assertEqual(styles.muted, "\x1b[38;2;160;152;128m")
        self.assertEqual(styles.dim, "\x1b[38;2;110;105;92m")
        self.assertEqual(styles.border, "\x1b[38;2;58;56;48m")
        self.assertEqual(styles.fill, "\x1b[38;2;236;228;192m")
        self.assertEqual(styles.inv, "\x1b[38;2;10;10;10m\x1b[48;2;236;228;192m")
        self.assertEqual(styles.inv_bold, "\x1b[1m" + styles.inv)
        self.assertEqual(
            styles.inv_muted, "\x1b[38;2;74;70;56m\x1b[48;2;236;228;192m"
        )

    def test_every_mode_defines_the_palette(self):
        names = (
            "paper",
            "paper_bold",
            "hi",
            "hi_bold",
            "muted",
            "dim",
            "border",
            "fill",
            "inv",
            "inv_bold",
            "inv_muted",
        )
        for mode in ("true", "256", "16"):
            styles = Styles(mode)
            for name in names:
                self.assertTrue(getattr(styles, name), (mode, name))
            self.assertEqual(styles.reset, RESET)
            if mode == "16":
                self.assertEqual(styles.inv, "\x1b[30;107m")
            else:
                self.assertIn("48;", styles.inv)
        self.assertNotEqual(Styles("true").inv, Styles("256").inv)
        self.assertNotEqual(Styles("256").inv, Styles("16").inv)
        self.assertNotEqual(Styles("true").paper, Styles("16").paper)


if __name__ == "__main__":
    unittest.main()
