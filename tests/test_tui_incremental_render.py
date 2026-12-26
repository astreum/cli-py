import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.frame import PANE_PAD
from modes.tui.rail import RAIL_WIDTH
from modes.tui.render import CURSOR_STYLE, draw, draw_regions, render_app
from tests.test_tui_apps import StudioAppsBase
from tests.test_tui_partial_render import RecordingStream, Screen, make_app


class IncrementalDrawTests(unittest.TestCase):
    SIZE = (80, 24)

    def render(self, app, stream, size=None, **kwargs):
        with mock.patch(
            "modes.tui.render.os.get_terminal_size",
            return_value=size or self.SIZE,
        ):
            render_app(app, stream=stream, **kwargs)

    def test_first_render_full_then_identical_render_writes_nothing(self):
        app = make_app()
        stream = RecordingStream()
        self.render(app, stream)
        first = stream.text
        self.assertIn("\x1b[2J", first)
        self.assertIn("\033[H", first)
        self.assertEqual(len(app._rendered_rows), self.SIZE[1])
        writes = len(stream.writes)
        flushes = stream.flushes

        self.render(app, stream)
        self.assertEqual(len(stream.writes), writes)
        self.assertEqual(stream.flushes, flushes)
        self.assertEqual(stream.text, first)

    def test_changed_row_emits_only_that_row_with_absolute_position(self):
        app = make_app()
        stream = RecordingStream()
        self.render(app, stream)
        stream.writes.clear()
        stream.flushes = 0

        app.flash_message = "notice"
        self.render(app, stream)
        text = stream.text
        self.assertEqual(len(stream.writes), 1)
        self.assertEqual(stream.flushes, 1)
        self.assertNotIn("\x1b[H", text)
        self.assertNotIn("\x1b[2J", text)
        self.assertNotIn("\n", text)
        self.assertEqual(re.findall(r"\x1b\[(\d+);1H", text), ["1"])
        self.assertIn("notice", text)

    def test_cursor_move_emits_old_and_new_cursor_rows(self):
        app = make_app()
        app.window_cols = 20
        app.window_rows = 5
        app.lines = ["a" * 20, "b" * 20, "c" * 20, "d" * 20, "e" * 20]
        app.cursor_position = (1, 3)
        stream = RecordingStream()
        draw(app, stream=stream)
        full_text = stream.text
        screen = Screen(5, 20)
        screen.feed(full_text)
        stream.writes.clear()
        stream.flushes = 0

        app.cursor_position = (3, 4)
        draw(app, stream=stream, incremental=True)
        text = stream.text
        self.assertEqual(len(stream.writes), 1)
        self.assertEqual(stream.flushes, 1)
        self.assertEqual(re.findall(r"\x1b\[(\d+);1H", text), ["2", "4"])
        self.assertNotIn("\x1b[H", text)
        self.assertNotIn("\n", text)
        self.assertIn(CURSOR_STYLE, text)
        self.assertNotIn(CURSOR_STYLE, "\n".join(app.lines))

        screen.feed(text)
        fresh_stream = RecordingStream()
        draw(app, stream=fresh_stream)
        fresh = Screen(5, 20)
        fresh.feed(fresh_stream.text)
        self.assertEqual(screen.grid, fresh.grid)

    def test_multiple_changed_rows_batched_one_write_flush(self):
        app = make_app()
        app.window_cols = 20
        app.window_rows = 5
        app.lines = ["a" * 20, "b" * 20, "c" * 20, "d" * 20, "e" * 20]
        app.cursor_position = None
        stream = RecordingStream()
        draw(app, stream=stream)
        stream.writes.clear()
        stream.flushes = 0

        app.lines[1] = "B" * 20
        app.lines[4] = "E" * 20
        draw(app, stream=stream, incremental=True)
        self.assertEqual(len(stream.writes), 1)
        self.assertEqual(stream.flushes, 1)
        self.assertEqual(re.findall(r"\x1b\[(\d+);1H", stream.text), ["2", "5"])
        self.assertNotIn("\x1b[H", stream.text)
        self.assertNotIn("\n", stream.text)

    def test_style_only_row_change_rewrites_row(self):
        app = make_app()
        app.window_cols = 20
        app.window_rows = 3
        app.lines = ["a" * 20, "b" * 20, "c" * 20]
        app.cursor_position = None
        stream = RecordingStream()
        draw(app, stream=stream)
        stream.writes.clear()
        stream.flushes = 0

        app.lines[1] = "\x1b[1m" + "b" * 20 + "\x1b[0m"
        draw(app, stream=stream, incremental=True)
        self.assertEqual(re.findall(r"\x1b\[(\d+);1H", stream.text), ["2"])
        self.assertIn("\x1b[1m", stream.text)

    def test_size_change_invalidates_shadow_and_writes_all_rows(self):
        app = make_app()
        stream = RecordingStream()
        self.render(app, stream, size=(80, 24))
        stream.writes.clear()
        stream.flushes = 0

        self.render(app, stream, size=(100, 30))
        text = stream.text
        self.assertIn("\x1b[2J", text)
        self.assertIn("\033[H", text)
        self.assertEqual(text.count("\n"), 29)
        self.assertEqual(len(app._rendered_rows), 30)

        stream.writes.clear()
        stream.flushes = 0
        self.render(app, stream, size=(100, 30))
        self.assertEqual(stream.text, "")
        self.assertEqual(stream.flushes, 0)

    def test_explicit_full_render_writes_all_rows_without_clear(self):
        app = make_app()
        stream = RecordingStream()
        self.render(app, stream)
        stream.writes.clear()
        stream.flushes = 0

        self.render(app, stream, full=True)
        text = stream.text
        self.assertTrue(text.startswith("\033[H"))
        self.assertNotIn("\x1b[2J", text)
        self.assertEqual(text.count("\n"), 23)

    def test_draw_default_remains_full_frame(self):
        app = make_app()
        app.window_cols = 20
        app.window_rows = 2
        app.lines = ["a" * 20, "b" * 20]
        app.cursor_position = None
        out1 = RecordingStream()
        out2 = RecordingStream()
        draw(app, stream=out1)
        draw(app, stream=out2)
        expected = "\033[H" + "a" * 20 + "\n" + "b" * 20
        self.assertEqual(out1.text, expected)
        self.assertEqual(out2.text, expected)

    def test_write_failure_keeps_shadow_and_retries(self):
        app = make_app()
        app.window_cols = 20
        app.window_rows = 3
        app.lines = ["a" * 20, "b" * 20, "c" * 20]
        app.cursor_position = None
        good = RecordingStream()
        draw(app, stream=good)
        app.lines[1] = "B" * 20
        bad = RecordingStream(write_error=OSError("boom"))
        with self.assertRaises(OSError):
            draw(app, stream=bad, incremental=True)
        self.assertEqual(bad.flushes, 0)

        retry = RecordingStream()
        draw(app, stream=retry, incremental=True)
        self.assertEqual(re.findall(r"\x1b\[(\d+);1H", retry.text), ["2"])
        self.assertIn("B" * 20, retry.text)

    def test_full_write_failure_invalidates_shadow_for_retry(self):
        app = make_app()
        app.window_cols = 20
        app.window_rows = 3
        app.lines = ["a" * 20, "b" * 20, "c" * 20]
        app.cursor_position = None
        good = RecordingStream()
        draw(app, stream=good)
        bad = RecordingStream(write_error=OSError("boom"))
        with self.assertRaises(OSError):
            draw(app, stream=bad)
        self.assertIsNone(app._rendered_rows)

        retry = RecordingStream()
        draw(app, stream=retry, incremental=True)
        self.assertTrue(retry.text.startswith("\033[H"))
        self.assertEqual(retry.text.count("\n"), 2)

    def test_draw_regions_updates_shadow_for_next_incremental_frame(self):
        app = make_app()
        app.window_cols = 20
        app.window_rows = 3
        app.lines = ["a" * 20, "b" * 20, "c" * 20]
        app.cursor_position = None
        stream = RecordingStream()
        draw(app, stream=stream)
        screen = Screen(3, 20)
        screen.feed(stream.text)
        stream.writes.clear()
        stream.flushes = 0

        self.assertTrue(
            draw_regions(app, [((1, 2, 1, 5), ["HELLO"])], stream=stream)
        )
        screen.feed(stream.text)
        self.assertIn("HELLO", "".join(cell[0] for cell in screen.grid[1]))

        # A later frame that reverts the row must be emitted, not skipped.
        app.lines[1] = "b" * 20
        stream.writes.clear()
        stream.flushes = 0
        draw(app, stream=stream, incremental=True)
        self.assertEqual(re.findall(r"\x1b\[(\d+);1H", stream.text), ["2"])
        screen.feed(stream.text)

        fresh_stream = RecordingStream()
        draw(app, stream=fresh_stream)
        fresh = Screen(3, 20)
        fresh.feed(fresh_stream.text)
        self.assertEqual(screen.grid, fresh.grid)


class PaletteIncrementalRenderTests(StudioAppsBase):
    SIZE = (100, 30)

    def make_shell(self):
        pane_cols = self.SIZE[0] - RAIL_WIDTH - PANE_PAD
        page, app, session = self.open_page(
            "(1 'one def)\n",
            cli={
                "tui_show_editor": True,
                "tui_show_terminal": True,
                "tui_show_console": True,
                "tui_layout": "rows",
            },
            pane_cols=pane_cols,
            window_rows=self.SIZE[1],
        )
        app.node = SimpleNamespace(
            config=SimpleNamespace(chain="test"),
            is_connected=False,
            peers={},
            latest_block_hash=None,
            logger=mock.Mock(),
        )
        app.pages = {"studio": page, "menu": page}
        app.active_view = "studio"
        app.previous_view = "menu"
        app.focus_region = "main"
        app.rail_index = None
        app.body_offset = 0
        app.flash_message = None
        app.flash_level = "info"
        app.lines = []
        app.cursor_position = None
        return page, app

    def render(self, app, stream, full=False):
        with mock.patch(
            "modes.tui.render.os.get_terminal_size",
            return_value=self.SIZE,
        ):
            render_app(app, stream=stream, full=full)

    def assert_incremental_only(self, text):
        self.assertNotIn("\x1b[H", text)
        self.assertNotIn("\x1b[2J", text)
        self.assertNotIn("\n", text)

    def test_palette_arrow_navigation_emits_only_changed_rows(self):
        page, app = self.make_shell()
        page.open_palette(app)
        stream = RecordingStream()
        self.render(app, stream)
        self.assertIn("\x1b[2J", stream.text)
        self.assertIn("\033[H", stream.text)
        screen = Screen(self.SIZE[1], self.SIZE[0])
        screen.feed(stream.text)
        stream.writes.clear()
        stream.flushes = 0

        self.assertTrue(page.handle_vertical(app, "down"))
        self.assertEqual(page._palette_index, 2)
        self.render(app, stream)
        text = stream.text
        self.assertEqual(len(stream.writes), 1)
        self.assertEqual(stream.flushes, 1)
        self.assert_incremental_only(text)
        positions = re.findall(r"\x1b\[(\d+);1H", text)
        self.assertGreaterEqual(len(positions), 1)
        self.assertLessEqual(len(positions), 2)
        self.assertLess(len(positions), self.SIZE[1])
        screen.feed(text)

        fresh_stream = RecordingStream()
        self.render(app, fresh_stream, full=True)
        fresh = Screen(self.SIZE[1], self.SIZE[0])
        fresh.feed(fresh_stream.text)
        self.assertEqual(screen.grid, fresh.grid)

    def test_palette_filter_typing_emits_only_changed_rows(self):
        page, app = self.make_shell()
        page.open_palette(app)
        stream = RecordingStream()
        self.render(app, stream)
        screen = Screen(self.SIZE[1], self.SIZE[0])
        screen.feed(stream.text)
        stream.writes.clear()
        stream.flushes = 0

        page.handle_key(app, "t")
        self.assertEqual(page._palette_filter, "t")
        self.render(app, stream)
        text = stream.text
        self.assertEqual(len(stream.writes), 1)
        self.assertEqual(stream.flushes, 1)
        self.assert_incremental_only(text)
        positions = re.findall(r"\x1b\[(\d+);1H", text)
        self.assertGreaterEqual(len(positions), 1)
        self.assertLess(len(positions), self.SIZE[1])
        screen.feed(text)

        fresh_stream = RecordingStream()
        self.render(app, fresh_stream, full=True)
        fresh = Screen(self.SIZE[1], self.SIZE[0])
        fresh.feed(fresh_stream.text)
        self.assertEqual(screen.grid, fresh.grid)


if __name__ == "__main__":
    unittest.main()
