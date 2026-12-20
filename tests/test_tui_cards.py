import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.cards import build_card, build_strip
from modes.tui.styles import Styles


def visible(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


class BuildCardTests(unittest.TestCase):
    def setUp(self):
        self.styles = Styles()

    def test_shape_and_exact_width(self):
        rows = [
            [("#1,284,993", self.styles.heading)],
            [("0x9f3a…c21e", self.styles.muted)],
            [],
            [("Rate ", self.styles.muted), ("0.01 %/block", self.styles.text)],
        ]
        lines = build_card(26, "LATEST BLOCK", rows, styles=self.styles)
        self.assertEqual(len(lines), len(rows) + 4)
        for line in lines:
            self.assertEqual(len(visible(line)), 26)
        self.assertEqual(visible(lines[0]), "┌" + "─" * 24 + "┐")
        self.assertEqual(visible(lines[-1]), "└" + "─" * 24 + "┘")
        self.assertEqual(visible(lines[1]), "│ LATEST BLOCK" + " " * 10 + " │")
        self.assertEqual(visible(lines[2]), "│" + " " * 24 + "│")
        self.assertEqual(
            visible(lines[3]), "│ #1,284,993" + " " * 12 + " │"
        )
        self.assertIn("0x9f3a…c21e", visible(lines[4]))
        self.assertIn("Rate 0.01 %/block", visible(lines[6]))

    def test_outlined_borders_use_border_style(self):
        lines = build_card(20, "T", [], styles=self.styles)
        self.assertTrue(lines[0].startswith(self.styles.border))
        self.assertTrue(lines[1].startswith(self.styles.border))
        self.assertIn(self.styles.muted + "T", lines[1])

    def test_long_text_is_truncated_to_usable_width(self):
        lines = build_card(
            26, "T", [[("x" * 40, self.styles.text)]], styles=self.styles
        )
        self.assertEqual(
            visible(lines[3]), "│ " + "x" * 22 + " │"
        )
        self.assertEqual(len(visible(lines[3])), 26)

    def test_inverted_card_is_a_flat_cream_rectangle(self):
        lines = build_card(
            20,
            "ACCOUNTS",
            [
                [("4 Accounts", self.styles.selection_bold)],
                [("on this node", self.styles.selection_muted)],
            ],
            styles=self.styles,
            inverted=True,
        )
        self.assertEqual(len(lines), 6)
        for line in lines:
            self.assertIn(self.styles.selection, line)
            self.assertEqual(len(visible(line)), 20)
            for glyph in "╭╮╰╯─│┌┐└┘▗▖▝▘":
                self.assertNotIn(glyph, visible(line))
        self.assertIn(self.styles.selection_bold + "ACCOUNTS", lines[1])
        self.assertIn(self.styles.selection_bold + "4 Accounts", lines[3])
        self.assertIn(self.styles.selection_muted + "on this node", lines[4])
        # flat rectangle: top and bottom rows are full-width cream fill
        self.assertEqual(visible(lines[0]), " " * 20)
        self.assertEqual(visible(lines[-1]), " " * 20)
        self.assertTrue(lines[0].startswith(self.styles.selection))
        self.assertTrue(lines[0].endswith("\x1b[0m"))
        self.assertTrue(lines[1].startswith(self.styles.selection))
        self.assertTrue(lines[1].endswith("\x1b[0m"))

    def test_strip_resets_bold_before_muted_segment(self):
        line = build_strip(
            30,
            [("4 Accounts", self.styles.selection_bold)],
            [("on this node", self.styles.selection_muted)],
            styles=self.styles,
        )[0]
        self.assertIn(
            f"\x1b[0m{self.styles.selection_muted}on this node", line
        )
        self.assertEqual(len(visible(line)), 30)


if __name__ == "__main__":
    unittest.main()
