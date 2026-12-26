import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.rail import (
    RAIL_ITEMS,
    build_rail_cells,
    build_rail_rows,
    rail_index_for_view,
)
from modes.tui.styles import STYLES


def visible(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


class RailItemsTests(unittest.TestCase):
    def test_label_order(self):
        self.assertEqual(
            [item.label for item in RAIL_ITEMS],
            [
                "Home",
                "Search",
                "Accounts",
                "Envs",
                "Studio",
                "Storage",
                "Settings",
                "Quit",
            ],
        )

    def test_views(self):
        self.assertEqual(RAIL_ITEMS[0].view, "menu")
        self.assertEqual(RAIL_ITEMS[1].view, "search")
        self.assertEqual(RAIL_ITEMS[3].view, "environments")
        self.assertEqual(RAIL_ITEMS[4].view, "studio")
        self.assertIsNone(RAIL_ITEMS[7].view)
        self.assertEqual(RAIL_ITEMS[7].label, "Quit")

    def test_view_mapping(self):
        self.assertEqual(rail_index_for_view("menu"), 0)
        self.assertEqual(rail_index_for_view("studio"), 4)
        self.assertEqual(rail_index_for_view("storage"), 5)
        self.assertEqual(rail_index_for_view("settings"), 6)
        self.assertEqual(rail_index_for_view("environments"), 3)
        self.assertEqual(rail_index_for_view("environment"), 3)
        self.assertEqual(rail_index_for_view("block_search"), 1)
        self.assertEqual(rail_index_for_view("account_search"), 1)
        self.assertEqual(rail_index_for_view("transaction_search"), 1)
        self.assertEqual(rail_index_for_view("account_detail"), 2)
        self.assertIsNone(rail_index_for_view("terminal"))
        self.assertIsNone(rail_index_for_view("not_a_page"))


class RailStateTests(unittest.TestCase):
    def test_out_of_range_index_is_ignored(self):
        cells = build_rail_cells(11, active_index=99, focused_index=-1)
        plain = build_rail_cells(11, active_index=None, focused_index=None)
        self.assertEqual(cells, plain)

    def test_title_rule_hidden_when_home_is_active_even_if_focus_moves(self):
        rows = build_rail_rows(24, active_index=0, focused_index=1)
        self.assertEqual(visible(rows[1].cell).strip(), "")
        self.assertFalse(rows[1].separator)
        rows = build_rail_rows(24, active_index=6, focused_index=1)
        self.assertTrue(rows[1].separator)
        rows = build_rail_rows(18, active_index=0, focused_index=1)
        self.assertEqual(visible(rows[1].cell).strip(), "")
        self.assertFalse(rows[1].separator)

    def test_selection_padding_and_neighbor_rules(self):
        rows = build_rail_rows(24, active_index=1, focused_index=None)
        self.assertIsNotNone(rows[4].divider)
        self.assertIsNotNone(rows[3].divider)
        self.assertIsNotNone(rows[5].divider)
        self.assertTrue(rows[7].separator)
        self.assertTrue(rows[9].separator)
        self.assertTrue(rows[11].separator)

    def test_quit_bottom_rule_is_hidden_under_quit_selection(self):
        rows = build_rail_rows(24, active_index=0, focused_index=7)
        self.assertIsNotNone(rows[17].divider)
        self.assertFalse(rows[17].separator)

    def test_rail_chrome_follows_theme(self):
        self.addCleanup(STYLES.apply_theme, "mono")
        STYLES.apply_theme("paper", "true")
        rows = build_rail_rows(24, active_index=5, focused_index=None)
        self.assertIn(STYLES.heading, rows[0].cell)
        self.assertIn(STYLES.border, rows[1].cell)
        self.assertIn(STYLES.text, rows[2].cell)


class RailWidthTests(unittest.TestCase):
    def test_width_follows_the_longest_label(self):
        from modes.tui.rail import CELL_WIDTH

        self.assertTrue(
            all(
                len(visible(cell)) == CELL_WIDTH
                for cell in build_rail_cells(19, None, None)
            )
        )


if __name__ == "__main__":
    unittest.main()
