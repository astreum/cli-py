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
    rail_index_for_view,
)


def visible(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


class RailItemsTests(unittest.TestCase):
    def test_label_order(self):
        self.assertEqual(
            [item.label for item in RAIL_ITEMS],
            ["Search", "Accounts", "New Acc", "New Tx", "Terminal", "Storage", "Settings", "Quit"],
        )

    def test_views(self):
        self.assertEqual(RAIL_ITEMS[0].view, "search")
        self.assertIsNone(RAIL_ITEMS[7].view)
        self.assertEqual(RAIL_ITEMS[7].label, "Quit")

    def test_view_mapping(self):
        self.assertEqual(rail_index_for_view("settings"), 6)
        self.assertEqual(rail_index_for_view("block_search"), 0)
        self.assertEqual(rail_index_for_view("account_search"), 0)
        self.assertEqual(rail_index_for_view("transaction_search"), 0)
        self.assertIsNone(rail_index_for_view("menu"))
        self.assertIsNone(rail_index_for_view("not_a_page"))


class RailCellTests(unittest.TestCase):
    def test_blank_after_last_item(self):
        cells = build_rail_cells(10, active_index=None, focused_index=None)
        self.assertEqual(len(cells), 10)
        self.assertEqual(visible(cells[9]), " " * 10)

    def test_active_is_bold(self):
        cells = build_rail_cells(8, active_index=2, focused_index=None)
        self.assertEqual(visible(cells[2]), " New Acc  ")
        self.assertIn("\x1b[1m", cells[2])

    def test_focused_is_reverse(self):
        cells = build_rail_cells(8, active_index=2, focused_index=2)
        self.assertIn("\x1b[7m", cells[2])
        self.assertIn("\x1b[1m", cells[2])
        self.assertEqual(visible(cells[2]), " New Acc  ")

    def test_out_of_range_index_is_ignored(self):
        cells = build_rail_cells(10, active_index=99, focused_index=-1)
        self.assertEqual(visible(cells[0]), " Search   ")
        self.assertEqual(visible(cells[7]), " Quit     ")
        self.assertEqual(visible(cells[8]), " " * 10)
        self.assertEqual(visible(cells[9]), " " * 10)
        self.assertFalse(any("\x1b[" in cell for cell in cells))


class RailWidthTests(unittest.TestCase):
    def test_width_follows_the_longest_label(self):
        from modes.tui.rail import CELL_WIDTH, RAIL_WIDTH

        self.assertEqual(CELL_WIDTH, 10)
        self.assertEqual(RAIL_WIDTH, 11)
        self.assertTrue(all(len(visible(cell)) == CELL_WIDTH for cell in build_rail_cells(17, None, None)))


if __name__ == "__main__":
    unittest.main()
