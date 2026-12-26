import contextlib
import io
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.base import BasePage
from modes.tui.element import PageElement
from modes.tui.model import App
from modes.tui.render import (
    CURSOR_STYLE,
    apply_cursor_overlay,
    draw,
    encode_terminal_row,
    render_app,
)
from astreum.machine.terminal import TerminalCell


def make_app():
    page = BasePage(title="")
    page.elements = [PageElement("A")]
    app = App.__new__(App)
    app.pages = {"menu": page}
    app.active_view = "menu"
    app.previous_view = None
    app.focus_region = "main"
    app.rail_index = None
    app.input_focus = False
    app.body_offset = 0
    app.flash_message = None
    app.flash_level = "info"
    app.node = SimpleNamespace(
        config=SimpleNamespace(chain="test"),
        is_connected=False,
        peers={},
        latest_block_hash=None,
        latest_block=None,
    )
    app.lines = []
    app.cursor_position = None
    return app


def render(app, size=(80, 24)):
    out = io.StringIO()
    with mock.patch("modes.tui.render.os.get_terminal_size", return_value=size), \
         contextlib.redirect_stdout(out):
        render_app(app)
    return out.getvalue()


class RenderTests(unittest.TestCase):
    def test_frame_fills_the_terminal(self):
        app = make_app()
        render(app)
        self.assertEqual((app.window_cols, app.window_rows), (80, 24))
        self.assertEqual(len(app.lines), 24)

    def test_terminal_size_is_used_as_is(self):
        app = make_app()
        render(app, size=(300, 200))
        self.assertEqual((app.window_cols, app.window_rows), (300, 200))
        self.assertEqual(len(app.lines), 200)

    def test_oserror_uses_the_fallback(self):
        app = make_app()
        out = io.StringIO()
        with mock.patch("modes.tui.render.os.get_terminal_size", side_effect=OSError), \
             contextlib.redirect_stdout(out):
            render_app(app)
        self.assertEqual((app.window_cols, app.window_rows), (128, 64))

    def test_size_change_clears_the_screen(self):
        app = make_app()
        render(app, size=(80, 24))
        out = render(app, size=(120, 30))
        self.assertIn("\x1b[2J", out)

    def test_no_clear_without_size_change(self):
        app = make_app()
        render(app, size=(80, 24))
        out = render(app, size=(80, 24))
        self.assertNotIn("\x1b[2J", out)

    def test_draw_writes_styled_lines_without_slicing(self):
        app = make_app()
        app.window_cols = 20
        app.window_rows = 1
        app.lines = ["\x1b[1m" + "x" * 20 + "\x1b[0m"]
        app.cursor_position = None
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            draw(app)
        visible = re.sub(r"\x1b\[[0-9;]*m", "", out.getvalue())
        self.assertIn("x" * 20, visible)

    def test_draw_has_no_trailing_newline(self):
        app = make_app()
        app.window_cols = 20
        app.window_rows = 3
        app.lines = ["a" * 20, "b" * 20, "c" * 20]
        app.cursor_position = None
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            draw(app)
        text = out.getvalue()
        self.assertFalse(text.endswith("\n"))
        self.assertEqual(text.count("\n"), 2)
        self.assertTrue(text.startswith("\033[H"))

    def test_cursor_overlay_skips_ansi(self):
        result = apply_cursor_overlay("\x1b[1mAB", 1, 10)
        self.assertTrue(result.startswith("\x1b[1mA"))
        self.assertIn(f"{CURSOR_STYLE}B", result)

    def test_cursor_overlay_pads_past_the_end(self):
        result = apply_cursor_overlay("A", 3, 10)
        self.assertIn("  \x1b[47m", result)

    def test_cursor_overlay_restores_active_style_after_cursor(self):
        result = apply_cursor_overlay("\x1b[1mABC", 1, 10)
        self.assertTrue(result.endswith("\x1b[1mC"))

    def test_cursor_overlay_at_line_end_leaves_no_open_style(self):
        result = apply_cursor_overlay("\x1b[1mA", 0, 10)
        self.assertTrue(result.endswith("\x1b[0m"))

    def test_encode_terminal_row_bold_and_truecolor(self):
        plain = [
            TerminalCell("A", None, None, False),
            TerminalCell("B", None, None, False),
        ]
        self.assertEqual(encode_terminal_row(plain, 2), "AB")
        bold = [TerminalCell("X", None, None, True)]
        self.assertIn("\x1b[1m", encode_terminal_row(bold, 1))
        styled = [
            TerminalCell("R", (255, 0, 0), (0, 17, 34), True),
            TerminalCell("D", None, None, False),
        ]
        encoded = encode_terminal_row(styled, 2)
        self.assertIn("\x1b[38;2;255;0;0m", encoded)
        self.assertIn("\x1b[48;2;0;17;34m", encoded)
        self.assertIn("\x1b[1m", encoded)
        self.assertIn("\x1b[0m", encoded)
        self.assertTrue(encoded.endswith("\x1b[0m"))
        self.assertEqual(
            encoded,
            "\x1b[0m\x1b[1m\x1b[38;2;255;0;0m\x1b[48;2;0;17;34mR"
            "\x1b[0mD\x1b[0m",
        )
        unstyled = [TerminalCell("U", None, None, False)]
        self.assertEqual(encode_terminal_row(unstyled, 1), "U")

    def test_encode_terminal_row_clips_pads_and_sanitizes(self):
        cells = [
            TerminalCell("\x1b", None, None, False),
            TerminalCell("\n", None, None, False),
            TerminalCell("\t", None, None, False),
            TerminalCell("\x7f", None, None, False),
            TerminalCell("X", (1, 2, 3), None, False),
        ]
        encoded = encode_terminal_row(cells, 4)
        visible = re.sub(r"\x1b\[[0-9;]*m", "", encoded)
        self.assertEqual(visible, "    ")
        self.assertNotIn("\n", visible)
        self.assertNotIn("\t", visible)
        self.assertNotIn("\x7f", visible)
        clipped = encode_terminal_row(cells, 6)
        visible = re.sub(r"\x1b\[[0-9;]*m", "", clipped)
        self.assertEqual(visible, "    X ")
        self.assertEqual(len(visible), 6)
        mixed = [
            TerminalCell("A", (255, 0, 0), None, False),
            TerminalCell("B", (0, 255, 0), None, False),
        ]
        encoded = encode_terminal_row(mixed, 3)
        self.assertGreaterEqual(encoded.count("\x1b[0m"), 3)
        self.assertTrue(encoded.endswith("\x1b[0m"))
        self.assertIn("\x1b[38;2;255;0;0m", encoded)
        self.assertIn("\x1b[38;2;0;255;0m", encoded)
        self.assertEqual(encode_terminal_row(cells, 0), "")


if __name__ == "__main__":
    unittest.main()
