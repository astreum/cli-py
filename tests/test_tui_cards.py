import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.cards import build_card
from modes.tui.styles import Styles


def visible(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


class BuildCardTests(unittest.TestCase):
    def setUp(self):
        self.styles = Styles("true")

    def test_shape_and_exact_width(self):
        rows = [
            [("#1,284,993", self.styles.hi)],
            [("0x9f3a…c21e", self.styles.dim)],
            [],
            [("Rate ", self.styles.muted), ("0.01 %/block", self.styles.paper)],
        ]
        lines = build_card(26, "LATEST BLOCK", rows, styles=self.styles)
        self.assertEqual(len(lines), len(rows) + 4)
        for line in lines:
            self.assertEqual(len(visible(line)), 26)
        self.assertEqual(visible(lines[0]), "╭" + "─" * 24 + "╮")
        self.assertEqual(visible(lines[-1]), "╰" + "─" * 24 + "╯")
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
            26, "T", [[("x" * 40, self.styles.paper)]], styles=self.styles
        )
        self.assertEqual(
            visible(lines[3]), "│ " + "x" * 22 + " │"
        )
        self.assertEqual(len(visible(lines[3])), 26)

    def test_inverted_card_is_a_solid_cream_tile(self):
        lines = build_card(
            20,
            "ACCOUNTS",
            [
                [("4 Accounts", self.styles.inv_bold)],
                [("on this node", self.styles.inv_muted)],
            ],
            styles=self.styles,
            inverted=True,
        )
        self.assertEqual(len(lines), 6)
        for line in lines:
            self.assertIn(self.styles.inv, line)
            self.assertEqual(len(visible(line)), 20)
            for glyph in "╭╮╰╯─│":
                self.assertNotIn(glyph, visible(line))
        self.assertIn(self.styles.inv_bold + "ACCOUNTS", lines[1])
        self.assertIn(self.styles.inv_bold + "4 Accounts", lines[3])
        self.assertIn(self.styles.inv_muted + "on this node", lines[4])
        # rounded corners: quadrant blocks carry only the inner quarter
        self.assertEqual(visible(lines[0]), "\u2597" + " " * 18 + "\u2596")
        self.assertEqual(visible(lines[-1]), "\u259d" + " " * 18 + "\u2598")
        self.assertTrue(
            lines[0].startswith(self.styles.fill + "\u2597")
        )
        self.assertIn(self.styles.inv, lines[0])
        self.assertTrue(
            lines[0].endswith(self.styles.fill + "\u2596" + "\x1b[0m")
        )
        self.assertTrue(lines[1].startswith(self.styles.inv))
        self.assertTrue(lines[1].endswith("\x1b[0m"))


if __name__ == "__main__":
    unittest.main()
