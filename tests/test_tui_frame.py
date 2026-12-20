import re
import sys
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.base import BasePage
from modes.tui.element import PageElement
from modes.tui.frame import build_frame, visible_width
from modes.tui.model import App
from modes.tui.pages.menu import MenuPage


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
        app.pages["terminal"] = long_page
        app.go_to("terminal")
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
