import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.styles import DEFAULT_THEME, RESET, THEMES, Styles, detect_color_mode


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
    def test_default_theme_is_mono(self):
        styles = Styles()
        self.assertEqual(styles.theme, DEFAULT_THEME)
        self.assertEqual(DEFAULT_THEME, "mono")

    def test_mono_uses_standard_ansi_and_no_truecolor(self):
        styles = Styles("mono")
        self.assertEqual(styles.text, "\x1b[97m")
        self.assertEqual(styles.muted, "\x1b[90m")
        self.assertEqual(styles.heading, "\x1b[1;97m")
        self.assertEqual(styles.selection, "\x1b[30;107m")
        self.assertNotIn("38;2;", styles.text)
        self.assertNotIn("48;2;", styles.selection)

    def test_paper_truecolor_codes(self):
        styles = Styles("paper", "true")
        self.assertEqual(styles.text, "\x1b[38;2;232;224;192m")
        self.assertEqual(styles.heading, "\x1b[1;38;2;251;251;222m")
        self.assertEqual(styles.muted, "\x1b[38;2;160;152;128m")
        self.assertEqual(styles.border, "\x1b[38;2;58;56;48m")
        self.assertEqual(
            styles.selection, "\x1b[38;2;10;10;10m\x1b[48;2;236;228;192m"
        )
        self.assertEqual(styles.selection_bold, "\x1b[1m" + styles.selection)
        self.assertEqual(
            styles.selection_muted,
            "\x1b[38;2;74;70;56m\x1b[48;2;236;228;192m",
        )

    def test_every_theme_and_mode_defines_semantic_tokens(self):
        names = (
            "text",
            "text_bold",
            "heading",
            "muted",
            "border",
            "selection",
            "selection_bold",
            "selection_muted",
            "success",
            "error",
            "busy",
            "cursor",
        )
        self.assertEqual(THEMES, ("mono", "paper"))
        for theme in THEMES:
            for mode in ("true", "256", "16"):
                styles = Styles(theme, mode)
                for name in names:
                    self.assertTrue(getattr(styles, name), (theme, mode, name))
                self.assertEqual(styles.reset, RESET)

    def test_paper_modes_differ(self):
        self.assertNotEqual(
            Styles("paper", "true").selection, Styles("paper", "256").selection
        )
        self.assertNotEqual(
            Styles("paper", "256").selection, Styles("paper", "16").selection
        )
        self.assertNotEqual(
            Styles("paper", "true").text, Styles("paper", "16").text
        )

    def test_unknown_theme_falls_back_to_default(self):
        styles = Styles("nope")
        self.assertEqual(styles.theme, DEFAULT_THEME)

    def test_apply_theme_updates_in_place(self):
        styles = Styles("mono")
        styles.apply_theme("paper", "true")
        self.assertEqual(styles.theme, "paper")
        self.assertEqual(styles.text, "\x1b[38;2;232;224;192m")
        styles.apply_theme("mono")
        self.assertEqual(styles.text, "\x1b[97m")

    def test_apply_theme_invalid_mode_does_not_mutate_state(self):
        styles = Styles("mono")
        before = (styles.theme, styles.mode, styles.text)
        with self.assertRaises(ValueError):
            styles.apply_theme("paper", "bogus")
        self.assertEqual((styles.theme, styles.mode, styles.text), before)

    def test_apply_theme_bumps_revision(self):
        styles = Styles("mono")
        revision = styles.revision
        styles.apply_theme("paper", "true")
        self.assertGreater(styles.revision, revision)


if __name__ == "__main__":
    unittest.main()
