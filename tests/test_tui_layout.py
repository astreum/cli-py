import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.studio_layout import (
    MIN_PANE_COLS,
    MIN_PANE_ROWS,
    PANES,
    content_rect,
    effective_layout,
    next_focus_after_hide,
    next_layout,
    partition_body,
)
from utils.config import (
    TUI_LAYOUTS,
    resolve_tui_fps,
    resolve_tui_view,
)


class LayoutStateTests(unittest.TestCase):
    def test_effective_layout_single_two_three(self):
        self.assertEqual(effective_layout(("editor",), "main_left"), "single")
        self.assertEqual(effective_layout(("editor", "terminal"), "rows"), "rows")
        self.assertEqual(effective_layout(("editor", "terminal"), "cols"), "cols")
        self.assertEqual(
            effective_layout(("editor", "terminal"), "main_left"), "rows"
        )
        self.assertEqual(
            effective_layout(("editor", "terminal", "console"), "main_left"),
            "main_left",
        )
        self.assertEqual(
            effective_layout(("editor", "terminal", "console"), "bogus"),
            "rows",
        )

    def test_cycle_layout_two_and_three_and_single_noop(self):
        self.assertEqual(next_layout(("editor", "terminal"), "rows"), "cols")
        self.assertEqual(next_layout(("editor", "terminal"), "cols"), "rows")
        self.assertEqual(next_layout(("editor", "terminal"), "main_left"), "cols")
        self.assertEqual(
            next_layout(("editor", "terminal", "console"), "rows"), "cols"
        )
        self.assertEqual(
            next_layout(("editor", "terminal", "console"), "cols"),
            "main_left",
        )
        self.assertEqual(
            next_layout(("editor", "terminal", "console"), "main_left"),
            "rows",
        )
        self.assertEqual(next_layout(("editor",), "main_left"), "main_left")

    def test_next_focus_after_hide_cycles_canonical_order(self):
        self.assertEqual(
            next_focus_after_hide("editor", ("terminal", "console")),
            "terminal",
        )
        self.assertEqual(
            next_focus_after_hide("terminal", ("editor", "console")),
            "console",
        )
        self.assertEqual(
            next_focus_after_hide("console", ("editor", "terminal")),
            "editor",
        )
        self.assertEqual(
            next_focus_after_hide("terminal", ("editor",)),
            "editor",
        )


class PartitionTests(unittest.TestCase):
    def test_partition_one_pane_full_body(self):
        rects = partition_body(10, 80, ("editor",), "rows")
        self.assertEqual(rects, {"editor": (0, 0, 10, 80)})
        self.assertEqual(content_rect(rects["editor"]), (9, 80))

    def test_partition_two_panes_rows_and_cols(self):
        rows = partition_body(10, 80, ("editor", "terminal"), "rows")
        self.assertEqual(
            rows,
            {
                "editor": (0, 0, 4, 80),
                "terminal": (5, 0, 5, 80),
            },
        )
        # Separator row is row 4.
        self.assertEqual(sum(r[2] for r in rows.values()) + 1, 10)
        cols = partition_body(10, 80, ("editor", "terminal"), "cols")
        self.assertEqual(
            cols,
            {
                "editor": (0, 0, 10, 39),
                "terminal": (0, 40, 10, 40),
            },
        )
        self.assertEqual(sum(r[3] for r in cols.values()) + 1, 80)
        self.assertEqual(partition_body(10, 80, ("terminal", "editor"), "rows"), rows)

    def test_partition_three_panes_rows_cols_main_left(self):
        rows = partition_body(
            13, 48, ("editor", "terminal", "console"), "rows"
        )
        self.assertEqual(
            rows,
            {
                "editor": (0, 0, 3, 48),
                "terminal": (4, 0, 3, 48),
                "console": (8, 0, 5, 48),
            },
        )
        cols = partition_body(
            10, 40, ("editor", "terminal", "console"), "cols"
        )
        self.assertEqual(
            cols,
            {
                "editor": (0, 0, 10, 12),
                "terminal": (0, 13, 10, 12),
                "console": (0, 26, 10, 14),
            },
        )
        main = partition_body(
            10, 40, ("editor", "terminal", "console"), "main_left"
        )
        self.assertEqual(
            main,
            {
                "editor": (0, 0, 10, 19),
                "terminal": (0, 20, 4, 20),
                "console": (5, 20, 5, 20),
            },
        )
        self.assertEqual(main["editor"][0], 0)
        self.assertEqual(main["editor"][2], 10)
        self.assertEqual(main["terminal"][1], 20)
        self.assertEqual(main["console"][1], 20)
        self.assertEqual(
            main["terminal"][0] + main["terminal"][2] + 1,
            main["console"][0],
        )
        self.assertEqual(
            sum(r[2] for r in rows.values()) + 2, 13
        )
        self.assertEqual(
            sum(r[3] for r in cols.values()) + 2, 40
        )

    def test_partition_below_minimum_returns_none(self):
        self.assertIsNone(
            partition_body(MIN_PANE_ROWS * 2 - 1, 80, ("editor", "terminal"), "rows")
        )
        self.assertIsNone(
            partition_body(10, MIN_PANE_COLS * 2 - 1, ("editor", "terminal"), "cols")
        )
        self.assertIsNone(
            partition_body(10, 20, ("editor", "terminal", "console"), "main_left")
        )
        self.assertIsNone(
            partition_body(1, 1, ("editor",), "rows")
        )

    def test_panes_constant(self):
        self.assertEqual(PANES, ("editor", "terminal", "console"))
        self.assertEqual(TUI_LAYOUTS, ("rows", "cols", "main_left"))


class ConfigResolutionTests(unittest.TestCase):
    def test_resolve_tui_view_defaults_and_normalization(self):
        self.assertEqual(resolve_tui_view({"cli": {}}), (("editor",), "rows"))
        self.assertEqual(
            resolve_tui_view(
                {
                    "cli": {
                        "tui_show_editor": False,
                        "tui_show_terminal": True,
                        "tui_show_console": True,
                        "tui_layout": "main_left",
                    }
                }
            ),
            (("terminal", "console"), "main_left"),
        )
        self.assertEqual(
            resolve_tui_view(
                {
                    "cli": {
                        "tui_show_editor": False,
                        "tui_show_terminal": False,
                        "tui_show_console": False,
                        "tui_layout": "invalid",
                    }
                }
            ),
            (("editor",), "rows"),
        )
        self.assertEqual(
            resolve_tui_view(
                {
                    "cli": {
                        "tui_show_editor": "yes",
                        "tui_show_terminal": 1,
                        "tui_show_console": True,
                        "tui_layout": "cols",
                    }
                }
            ),
            (("editor", "console"), "cols"),
        )

    def test_resolve_tui_fps_clamps_and_defaults(self):
        self.assertEqual(resolve_tui_fps({}), 30)
        self.assertEqual(resolve_tui_fps({"cli": {"tui_fps": 1}}), 5)
        self.assertEqual(resolve_tui_fps({"cli": {"tui_fps": 999}}), 60)
        self.assertEqual(resolve_tui_fps({"cli": {"tui_fps": 45}}), 45)
        self.assertEqual(resolve_tui_fps({"cli": {"tui_fps": True}}), 30)
        self.assertEqual(resolve_tui_fps({"cli": {"tui_fps": "30"}}), 30)
        self.assertEqual(resolve_tui_fps({"cli": {"tui_fps": 12.5}}), 30)


if __name__ == "__main__":
    unittest.main()
