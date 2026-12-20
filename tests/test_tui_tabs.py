import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.styles import STYLES
from modes.tui.tabs import TabStrip


def visible(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


class TabStripTests(unittest.TestCase):
    def render_visible(self, labels, active, width=60):
        strip = TabStrip(labels)
        rendered = strip.render(width, active)
        return rendered, [visible(line) for line in rendered]

    def test_active_first_removes_left_border_and_adjacent_divider(self):
        labels = ("Index", "Discussions", "Interests")
        rendered, lines = self.render_visible(labels, active=0)
        self.assertTrue(lines[1].startswith(" Index "))
        self.assertNotIn("\u2502", lines[1].split("Discussions")[0])
        self.assertIn("Discussions \u2502 Interests", lines[1])
        self.assertIn("\u252c", lines[0])
        self.assertIn("\u2534", lines[2])
        self.assertNotIn("\x1b[30;48", lines[1].split("Discussions")[0])

    def test_active_middle_removes_both_adjacent_dividers(self):
        _, lines = self.render_visible(("A", "B", "C"), active=1)
        self.assertEqual(lines[1].count("\u2502"), 2)
        self.assertNotIn("\u2502", lines[1].split("A")[1].split("C")[0])
        self.assertTrue(lines[0].startswith("\u250c"))
        self.assertTrue(lines[2].startswith("\u2514"))

    def test_active_last_removes_right_border(self):
        _, lines = self.render_visible(("A", "B"), active=1)
        self.assertTrue(lines[1].startswith("\u2502"))
        self.assertFalse(lines[1].endswith("\u2502"))
        self.assertTrue(lines[0].startswith("\u250c"))
        self.assertNotIn("\u2510", lines[0])

    def test_inactive_tabs_keep_dividers_and_borders(self):
        _, lines = self.render_visible(("A", "B", "C"), active=0)
        self.assertEqual(lines[1].count("\u2502"), 2)
        self.assertIn("\u252c", lines[0])
        self.assertIn("\u2534", lines[2])

    def test_active_cell_uses_selection_and_half_blocks_use_text(self):
        strip = TabStrip(("Index", "Discussions"))
        rendered = strip.render(60, 0)
        joined = "\n".join(rendered)
        self.assertIn(STYLES.selection_bold + " Index " + "\x1b[0m", joined)
        self.assertIn(STYLES.text + "\u2584" * 7 + "\x1b[0m", joined)
        self.assertIn(STYLES.text + "\u2580" * 7 + "\x1b[0m", joined)

    def test_render_fits_max_width(self):
        rendered = TabStrip(("Index", "Discussions", "Interests")).render(20, 0)
        for line in rendered:
            self.assertLessEqual(len(visible(line)), 20)

    def test_active_last_tab_stays_visible_when_narrow(self):
        rendered = TabStrip(("Index", "Discussions", "Interests")).render(20, 2)
        joined = "\n".join(visible(line) for line in rendered)
        self.assertIn("Interests", joined)
        for line in rendered:
            self.assertLessEqual(len(visible(line)), 20)


if __name__ == "__main__":
    unittest.main()
