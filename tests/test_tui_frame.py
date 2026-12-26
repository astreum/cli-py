import re
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.base import BasePage
from modes.tui.element import PageElement
from modes.tui.frame import build_frame, fit_visible, visible_width
from modes.tui.model import App
from modes.tui.pages.menu import MenuPage
from modes.tui.pages.studio import StudioPage
from modes.tui.styles import RESET
from utils.session import create_session


def visible(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def make_app(elements=None, title="Page", view="settings"):
    page = BasePage(title=title)
    page.elements = elements or [PageElement("A"), PageElement("B")]
    app = App.__new__(App)
    app.pages = {"settings": page, "menu": BasePage(title="")}
    app.pages["menu"].elements = [PageElement("M")]
    app.active_view = view
    app.previous_view = None
    app.focus_region = "main"
    app.rail_index = None
    app.input_focus = False
    app.body_offset = 0
    app.flash_message = None
    app.flash_level = "info"
    app.node = SimpleNamespace(
        config=SimpleNamespace(chain="test"),
        is_connected=True,
        peers={},
        latest_block_hash=None,
        latest_block=None,
    )
    return app


class FitVisibleTests(unittest.TestCase):
    def test_plain_text_exact_pad_and_truncate(self):
        self.assertEqual(fit_visible("abcd", 4), "abcd")
        self.assertEqual(fit_visible("ab", 4), "ab  ")
        self.assertEqual(fit_visible("abcdef", 4), "abcd" + RESET)

    def test_styled_text_keeps_codes_and_resets_on_truncation(self):
        line = "\x1b[31mabc\x1b[0m"
        self.assertEqual(fit_visible(line, 2), "\x1b[31mab" + RESET)
        self.assertEqual(fit_visible(line, 3), "\x1b[31mabc" + RESET)
        self.assertEqual(
            fit_visible(line, 4), "\x1b[31mabc\x1b[0m "
        )
        self.assertEqual(visible_width(fit_visible(line, 4)), 4)


class FrameShapeTests(unittest.TestCase):
    def test_size_and_divider(self):
        app = make_app()
        frame = build_frame(app, 80, 24)
        self.assertEqual(len(frame.lines), 24)
        self.assertTrue(all(visible_width(line) == 80 for line in frame.lines))

    def test_active_rail_row_keeps_full_visible_width(self):
        app = make_app()
        frame = build_frame(app, 80, 24)
        self.assertEqual(visible_width(frame.lines[6]), 80)
        self.assertTrue(all(visible_width(line) == 80 for line in frame.lines))

    def test_bands(self):
        app = make_app()
        frame = build_frame(app, 80, 24)
        self.assertEqual(frame.pane_top, 1)
        self.assertEqual(frame.pane_height, 21)
        hint = visible(frame.lines[23])[13:]
        self.assertTrue(hint.startswith("[TAB] Focus"))
        self.assertTrue(hint.rstrip().endswith("\u25cf testnet"))

    def test_chrome_and_page_content_follow_theme(self):
        from modes.tui.styles import STYLES

        self.addCleanup(STYLES.apply_theme, "mono")
        STYLES.apply_theme("paper", "true")
        app = make_app()
        frame = build_frame(app, 80, 24)
        self.assertIn(STYLES.border, frame.lines[1])
        self.assertIn(STYLES.muted, frame.lines[23])
        self.assertIn(STYLES.text, frame.lines[23])

    def test_flash_is_row_zero(self):
        app = make_app()
        app.flash_message = "hello"
        frame = build_frame(app, 80, 24)
        self.assertIn("hello", frame.lines[0])
        self.assertNotIn("hello", frame.lines[1])

    def test_guard_below_floor(self):
        app = make_app()
        frame = build_frame(app, 31, 10)
        self.assertEqual(len(frame.lines), 10)
        self.assertTrue(all(visible_width(line) == 31 for line in frame.lines))
        text = visible("".join(frame.lines))
        self.assertIn("32x8", text)
        self.assertIn("31x10", text)
        self.assertNotIn("\u2502", "".join(frame.lines))

    def test_guard_notice_keeps_the_sizes_on_a_narrow_screen(self):
        app = make_app()
        frame = build_frame(app, 31, 10)
        text = visible("".join(frame.lines))
        self.assertIn("32x8", text)
        self.assertIn("31x10", text)

    def test_guard_notice_keeps_the_size_at_twenty_columns(self):
        app = make_app()
        frame = build_frame(app, 20, 8)
        self.assertIn("20x8", visible("".join(frame.lines)))

    def test_guard_notice_keeps_the_size_at_sixteen_columns(self):
        app = make_app()
        frame = build_frame(app, 16, 8)
        self.assertIn("16x8", visible("".join(frame.lines)))

    def test_cursor_inside_pane(self):
        app = make_app(elements=[PageElement("Name", input=["abc"])])
        app.input_focus = True
        app.pages["settings"].index = 0
        frame = build_frame(app, 80, 24)
        self.assertEqual(frame.cursor, (4, 15))

    def test_cursor_follows_the_input_into_view(self):
        app = make_app(
            elements=[PageElement(f"E{i}") for i in range(30)]
            + [PageElement("Name", input=["abc"])]
        )
        app.input_focus = True
        app.pages["settings"].index = 30
        frame = build_frame(app, 80, 14)
        self.assertIsNotNone(frame.cursor)
        self.assertGreater(app.body_offset, 0)

    def test_content_scrolls_with_body_offset(self):
        app = make_app(elements=[PageElement("A")] + [PageElement(f"E{i}") for i in range(30)])
        build_frame(app, 80, 14)
        app.pages["settings"].index = 2
        app.body_offset = 5
        frame = build_frame(app, 80, 14)
        self.assertEqual(app.pane_height, 11)
        self.assertEqual(app.body_offset, 5)
        self.assertIn("> E1", frame.lines[2])

    def test_render_keeps_the_focused_element_in_view(self):
        elements = [PageElement(f"E{i}") for i in range(30)]
        app = make_app(elements=elements)
        app.pages["settings"].index = 29
        frame = build_frame(app, 80, 14)
        start, end = app.pages["settings"].element_spans[29]
        self.assertGreater(app.body_offset, 0)
        self.assertGreaterEqual(start, app.body_offset)
        self.assertLessEqual(end, app.body_offset + app.pane_height - 1)

    def test_page_change_brings_the_new_focus_into_view(self):
        app = make_app(elements=[PageElement("A")] + [PageElement(f"E{i}") for i in range(30)])
        app.body_offset = 20
        app.active_view = "menu"
        app.pages["menu"].elements = [PageElement("M")]
        build_frame(app, 80, 14)
        self.assertEqual(app.body_offset, 0)

    def test_page_change_without_selectables_starts_at_the_top(self):
        app = make_app(elements=[PageElement(f"E{i}") for i in range(30)])
        app.body_offset = 10
        long_page = BasePage(title="")
        long_page.elements = [PageElement(label="", body="\n".join(["x"] * 30), enabled=False)]
        app.pages["long"] = long_page
        app.go_to("long")
        content = long_page.render()
        frame = build_frame(app, 80, 14)
        self.assertEqual(app.body_offset, 0)
        self.assertEqual(
            visible(frame.lines[1])[13:],
            visible(content[0]).ljust(app.pane_cols),
        )
        self.assertTrue(visible(frame.lines[2])[13:].startswith("  x"))

    def test_menu_page_through_frame(self):
        app = make_app(view="menu")
        page = MenuPage(clock=lambda: datetime(2026, 12, 19, 9, 0, 0))
        app.pages["menu"] = page
        frame = build_frame(app, 100, 30)
        self.assertEqual(page.title, "")
        self.assertEqual(len(page.elements), 1)
        self.assertEqual(app.pane_cols, 87)
        self.assertEqual(app.window_rows, 30)
        text = visible("".join(frame.lines))
        self.assertIn("Hello", text)
        self.assertNotIn("ASTREUM", text)
        self.assertIn("LATEST BLOCK", text)
        self.assertIn("0 Accounts", text)

    def test_cursor_hidden_below_a_tall_input(self):
        app = make_app(elements=[PageElement("Name", input=["x"] * 30)])
        app.input_focus = True
        app.pages["settings"].index = 0
        app.pages["settings"].elements[0].input_index = (20, 0)
        frame = build_frame(app, 80, 14)
        self.assertIsNone(frame.cursor)


class StudioFrameTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        (self.data_dir / "envs").mkdir()
        (self.data_dir / "envs" / "base.aex").write_text(
            "(1 'one def)\n", encoding="utf-8"
        )

    def make_studio(self, cli=None):
        session = create_session(
            self.data_dir,
            {"cli": dict(cli or {}), "node": {}},
            node=None,
        )
        app = App.__new__(App)
        app.data_dir = self.data_dir
        app.session = session
        app.configs = {"cli": dict(cli or {}), "node": {}}
        app.pages = {"studio": StudioPage(), "menu": BasePage(title="")}
        app.pages["menu"].elements = [PageElement("M")]
        app.active_view = "studio"
        app.previous_view = None
        app.focus_region = "main"
        app.rail_index = None
        app.input_focus = True
        app.body_offset = 0
        app.flash_message = None
        app.flash_level = "info"
        app.node = SimpleNamespace(
            config=SimpleNamespace(chain="test"),
            is_connected=True,
            peers={},
            latest_block_hash=None,
            latest_block=None,
        )
        app.pages["studio"].load_elements(app=app)
        return app

    def test_three_pane_frame_fits_and_cursor_inside_editor(self):
        for layout in ("rows", "cols", "main_left"):
            cli = {
                "tui_show_editor": True,
                "tui_show_terminal": True,
                "tui_show_console": True,
                "tui_layout": layout,
            }
            app = self.make_studio(cli)
            frame = build_frame(app, 100, 30)
            self.assertEqual(len(frame.lines), 30)
            self.assertTrue(
                all(visible_width(line) == 100 for line in frame.lines)
            )
            self.assertIsNotNone(frame.cursor)
            row, col = frame.cursor
            self.assertLess(row, 29)
            self.assertLess(col, 100)
            text = visible("".join(frame.lines))
            self.assertIn("EDITOR", text)
            self.assertIn("TERMINAL", text)
            self.assertIn("CONSOLE", text)

    def test_studio_minimum_notice_path(self):
        cli = {
            "tui_show_editor": True,
            "tui_show_terminal": True,
            "tui_show_console": True,
            "tui_layout": "rows",
        }
        app = self.make_studio(cli)
        frame = build_frame(app, 60, 10)
        self.assertEqual(len(frame.lines), 10)
        self.assertTrue(
            all(visible_width(line) == 60 for line in frame.lines)
        )
        text = visible("".join(frame.lines))
        self.assertIn("Panes need a larger terminal.", text)
        self.assertIsNone(frame.cursor)

    def test_no_stale_pane_rows_after_toggle_and_on_enter(self):
        app = self.make_studio(
            {
                "tui_show_editor": True,
                "tui_show_terminal": True,
                "tui_show_console": True,
                "tui_layout": "cols",
            }
        )
        page = app.pages["studio"]
        build_frame(app, 100, 30)
        page._toggle_terminal(app)
        frame = build_frame(app, 100, 30)
        text = visible("".join(frame.lines))
        self.assertNotIn("TERMINAL", text)
        self.assertIn("EDITOR", text)
        page.on_enter(app)
        frame = build_frame(app, 100, 30)
        text = visible("".join(frame.lines))
        self.assertNotIn("TERMINAL", text)
        self.assertIn("CONSOLE", text)
        self.assertIn("EDITOR", text)
