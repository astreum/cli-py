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
from modes.tui.frame import ANSI_RE
from modes.tui.model import App
from modes.tui.frame import MIN_COLS, MIN_ROWS, PANE_PAD
from modes.tui.rail import RAIL_WIDTH
from modes.tui.render import (
    CURSOR_STYLE,
    FALLBACK_SIZE,
    RESET,
    TERMINAL_RESET,
    apply_cursor_overlay,
    draw,
    draw_regions,
    render_app,
    render_content,
    replace_visible_columns,
    shell_signature,
    slice_visible,
)
from modes.tui.styles import STYLES


class RecordingStream:
    def __init__(self, write_error=None, flush_error=None):
        self.writes = []
        self.flushes = 0
        self.write_error = write_error
        self.flush_error = flush_error

    def write(self, data):
        if self.write_error is not None:
            raise self.write_error
        self.writes.append(data)
        return len(data)

    def flush(self):
        if self.flush_error is not None:
            raise self.flush_error
        self.flushes += 1

    @property
    def text(self):
        return "".join(self.writes)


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


class Screen:
    """Small character/SGR screen emulator for full-vs-partial comparisons."""

    CURSOR_RE = re.compile(r"\x1b\[(\d+);(\d+)H")

    def __init__(self, rows, cols):
        self.rows = rows
        self.cols = cols
        self.grid = [[(" ", ()) for _ in range(cols)] for _ in range(rows)]
        self.row = 0
        self.col = 0
        self.active = ()

    def clear(self):
        self.grid = [[(" ", ()) for _ in range(self.cols)] for _ in range(self.rows)]

    def feed(self, text):
        index = 0
        length = len(text)
        while index < length:
            char = text[index]
            if char == "\x1b":
                if text.startswith("\x1b[2J", index):
                    self.clear()
                    index += 4
                    continue
                if text.startswith("\x1b[H", index):
                    self.row = 0
                    self.col = 0
                    index += 3
                    continue
                match = self.CURSOR_RE.match(text, index)
                if match is not None:
                    self.row = int(match.group(1)) - 1
                    self.col = int(match.group(2)) - 1
                    index = match.end()
                    continue
                match = ANSI_RE.match(text, index)
                if match is not None:
                    sequence = match.group()
                    if sequence in ("\x1b[0m", "\x1b[m"):
                        self.active = ()
                    else:
                        self.active = self.active + (sequence,)
                    index = match.end()
                    continue
                raise ValueError(f"unsupported escape at {index}: {text[index:index+8]!r}")
            if char == "\n":
                self.row += 1
                self.col = 0
                index += 1
                continue
            if char == "\r":
                self.col = 0
                index += 1
                continue
            if 0 <= self.row < self.rows and 0 <= self.col < self.cols:
                self.grid[self.row][self.col] = (char, self.active)
            self.col += 1
            index += 1

    def copy_grid(self):
        return [list(row) for row in self.grid]


class RenderPrimitivesTests(unittest.TestCase):
    def test_terminal_size_uses_fallback_for_errors_and_nonpositive(self):
        from modes.tui.render import _terminal_size

        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=(80, 24)
        ):
            self.assertEqual(_terminal_size(), (80, 24))
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", side_effect=OSError
        ):
            self.assertEqual(_terminal_size(), FALLBACK_SIZE)
        for bad in ((0, 10), (10, -1)):
            with mock.patch(
                "modes.tui.render.os.get_terminal_size", return_value=bad
            ):
                self.assertEqual(_terminal_size(), FALLBACK_SIZE)

    def test_slice_visible_handles_plain_ansi_truncation_and_padding(self):
        self.assertEqual(slice_visible("abcdef", 2, 3), "cde\x1b[0m")
        self.assertEqual(slice_visible("short", 0, 8), "short   ")
        self.assertEqual(slice_visible("abcdef", 3, 4), "def ")
        self.assertEqual(
            slice_visible("\x1b[1mABCD\x1b[0m", 1, 2),
            "\x1b[1mBC\x1b[0m",
        )
        self.assertEqual(
            slice_visible("ab\x1b[31mCDEF\x1b[0m", 1, 4),
            "b\x1b[31mCDE\x1b[0m",
        )
        self.assertEqual(slice_visible("abc", 5, 2), "  ")
        self.assertEqual(slice_visible("abcdef", 2, 0), "")
        self.assertEqual(slice_visible("abcdef", -3, 2), "ab\x1b[0m")

    def test_replace_visible_columns_preserves_width_style_and_siblings(self):
        def plain(text):
            return ANSI_RE.sub("", text)

        replaced = replace_visible_columns("abcdef", 2, 2, "XY")
        self.assertEqual(plain(replaced), "abXYef")
        self.assertEqual(len(plain(replaced)), 6)

        replaced = replace_visible_columns("ab", 5, 3, "Z")
        self.assertEqual(plain(replaced), "ab   Z  ")
        self.assertEqual(len(plain(replaced)), max(2, 8))

        replaced = replace_visible_columns("****", 0, 2, "WXYZ")
        self.assertEqual(plain(replaced), "WX**")

        self.assertEqual(
            replace_visible_columns("\x1b[1mABCD\x1b[0m", 1, 2, "xy"),
            "\x1b[1mA\x1b[0mxy\x1b[1mD\x1b[0m",
        )

    def test_shell_signature_tracks_chrome_and_badge_presence_only(self):
        signature = shell_signature(SimpleNamespace())
        self.assertEqual(
            signature,
            (None, None, None, False, None, "info", False, False, None),
        )

        app = make_app()
        base = shell_signature(app)
        app.active_view = "other"
        self.assertNotEqual(shell_signature(app), base)
        app.active_view = "menu"
        app.focus_region = "rail"
        self.assertNotEqual(shell_signature(app), base)
        app.focus_region = "main"
        app.rail_index = 1
        self.assertNotEqual(shell_signature(app), base)
        app.rail_index = None
        app.input_focus = True
        self.assertNotEqual(shell_signature(app), base)
        app.input_focus = False
        app.flash_message = "hi"
        self.assertNotEqual(shell_signature(app), base)
        app.flash_message = None
        app.flash_level = "error"
        self.assertNotEqual(shell_signature(app), base)
        app.flash_level = "info"
        app.node.is_connected = True
        self.assertNotEqual(shell_signature(app), base)
        app.node.is_connected = False
        app.node.peers = {"a": 1}
        self.assertNotEqual(shell_signature(app), base)
        app.node.peers = {"a": 1, "b": 2}
        self.assertEqual(
            shell_signature(app),
            (
                "menu",
                "main",
                None,
                False,
                None,
                "info",
                False,
                True,
                "test",
            ),
        )
        app.node.config.chain = "main"
        self.assertNotEqual(shell_signature(app), base)

    def test_draw_and_render_app_use_supplied_stream_and_store_signature(self):
        app = make_app()
        app.window_cols = 20
        app.window_rows = 2
        app.lines = ["a" * 20, "b" * 20]
        app.cursor_position = None
        out = RecordingStream()
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            draw(app, stream=out)
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual(len(out.writes), 1)
        self.assertEqual(out.flushes, 1)
        self.assertEqual(out.writes[0], "\033[H" + "a" * 20 + "\n" + "b" * 20)

        app = make_app()
        out = RecordingStream()
        stdout = io.StringIO()
        signature = shell_signature(app)
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=(80, 24)
        ), contextlib.redirect_stdout(stdout):
            render_app(app, stream=out)
        self.assertEqual(stdout.getvalue(), "")
        self.assertEqual((app.window_cols, app.window_rows), (80, 24))
        self.assertEqual(len(app.lines), 24)
        self.assertTrue(app.cursor_position is None or len(app.cursor_position) == 2)
        self.assertEqual(app._last_size, (80, 24))
        self.assertEqual(app._shell_signature, signature)
        self.assertIn("\x1b[2J", out.text)
        self.assertIn("\033[H", out.text)

        out_same = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=(80, 24)
        ), contextlib.redirect_stdout(stdout):
            render_app(app, stream=out_same)
        self.assertEqual(stdout.getvalue(), "")
        self.assertNotIn("\x1b[2J", out_same.text)

        out2 = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=(120, 30)
        ), contextlib.redirect_stdout(stdout):
            render_app(app, stream=out2)
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("\x1b[2J", out2.text)
        self.assertEqual(app._last_size, (120, 30))

    def test_render_app_stores_signature_only_after_success_and_before_build(self):
        app = make_app()
        app._shell_signature = ("sentinel",)
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=(80, 24)
        ), mock.patch("modes.tui.render.draw", side_effect=OSError("boom")):
            with self.assertRaises(OSError):
                render_app(app)
        self.assertEqual(app._shell_signature, ("sentinel",))

        app = make_app()
        app.flash_message = "before"
        from modes.tui.frame import build_frame as real_build_frame

        def flipping_build(app_arg, cols, rows):
            app_arg.flash_message = "after"
            return real_build_frame(app_arg, cols, rows)

        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=(80, 24)
        ), mock.patch("modes.tui.frame.build_frame", side_effect=flipping_build):
            render_app(app, stream=RecordingStream())
        self.assertEqual(app.flash_message, "after")
        self.assertNotEqual(app._shell_signature, shell_signature(app))
        self.assertEqual(app._shell_signature[4], "before")


class DrawRegionsTests(unittest.TestCase):
    def make_app(self, rows=5, cols=20):
        app = make_app()
        app.window_rows = rows
        app.window_cols = cols
        app.lines = [" " * cols for _ in range(rows)]
        app.cursor_position = None
        return app

    def test_draw_regions_emits_addressed_reset_rows_in_one_write_flush(self):
        app = self.make_app()
        out = RecordingStream()
        patches = [
            ((0, 0, 1, 3), ["abc"]),
            ((2, 4, 2, 3), ["DEF", "GHI"]),
        ]
        self.assertTrue(draw_regions(app, patches, stream=out))
        self.assertEqual(len(out.writes), 1)
        self.assertEqual(out.flushes, 1)
        expected = (
            "\x1b[1;1H" + TERMINAL_RESET + "abc" + TERMINAL_RESET
            + "\x1b[3;5H" + TERMINAL_RESET + "DEF" + TERMINAL_RESET
            + "\x1b[4;5H" + TERMINAL_RESET + "GHI" + TERMINAL_RESET
        )
        self.assertEqual(out.text, expected)
        self.assertNotIn("\x1b[H", out.text)
        self.assertNotIn("\x1b[2J", out.text)
        self.assertNotIn("\n", out.text)

    def test_draw_regions_clips_pads_and_extends_lines_without_shortening(self):
        app = self.make_app()
        app.lines = [str(index) * 20 for index in range(6)]
        out = RecordingStream()
        self.assertTrue(
            draw_regions(
                app,
                [((-1, 19, 3, 4), ["A", "BCDEF"])],
                stream=out,
            )
        )
        self.assertEqual(len(app.lines), 6)
        self.assertEqual(ANSI_RE.sub("", app.lines[0]), "0" * 19 + "B")
        self.assertEqual(ANSI_RE.sub("", app.lines[1]), "1" * 19 + " ")
        self.assertEqual(ANSI_RE.sub("", app.lines[2]), "2" * 20)
        self.assertIn("\x1b[1;20H", out.text)
        self.assertIn("\x1b[2;20H", out.text)
        self.assertNotIn("\x1b[3;20H", out.text)

        out2 = RecordingStream()
        self.assertTrue(
            draw_regions(
                app,
                [((3, -2, 1, 5), ["ABCDEF"])],
                stream=out2,
            )
        )
        self.assertEqual(ANSI_RE.sub("", app.lines[3]), "CDE" + "3" * 17)

        out3 = RecordingStream()
        self.assertTrue(
            draw_regions(
                app,
                [((4, 0, 1, 5), ["AB"])],
                stream=out3,
            )
        )
        self.assertEqual(ANSI_RE.sub("", app.lines[4]), "AB   " + "4" * 15)

        app2 = make_app()
        app2.window_rows = 5
        app2.window_cols = 20
        app2.lines = ["x" * 20, "y" * 20]
        app2.cursor_position = None
        self.assertTrue(
            draw_regions(
                app2,
                [((4, 0, 1, 3), ["XYZ"])],
                stream=RecordingStream(),
            )
        )
        self.assertEqual(len(app2.lines), 5)
        self.assertEqual(app2.lines[2], "")
        self.assertEqual(app2.lines[3], "")
        self.assertEqual(ANSI_RE.sub("", app2.lines[4]), "XYZ")

    def test_draw_regions_splices_app_lines_and_keeps_outside_cells_unchanged(self):
        app = self.make_app()
        app.lines = [
            "\x1b[1mAAAA\x1b[0m" + "B" * 16,
            "C" * 20,
            "D" * 20,
            "E" * 20,
            "F" * 20,
        ]
        full = RecordingStream()
        draw(app, stream=full)
        screen = Screen(5, 20)
        screen.feed(full.text)
        before = screen.copy_grid()

        out = RecordingStream()
        self.assertTrue(
            draw_regions(
                app,
                [((1, 2, 2, 4), ["WXYZ", "1234"])],
                stream=out,
            )
        )
        screen.feed(out.text)

        self.assertEqual(
            app.lines[1], replace_visible_columns("C" * 20, 2, 4, "WXYZ")
        )
        self.assertEqual(
            app.lines[2], replace_visible_columns("D" * 20, 2, 4, "1234")
        )
        for row in range(5):
            for col in range(20):
                if 1 <= row <= 2 and 2 <= col <= 5:
                    expected_char = (
                        "WXYZ"[col - 2] if row == 1 else "1234"[col - 2]
                    )
                    self.assertEqual(screen.grid[row][col][0], expected_char)
                else:
                    self.assertEqual(screen.grid[row][col], before[row][col])
        self.assertNotIn(STYLES.cursor, "\n".join(app.lines))

    def test_draw_regions_applies_cursor_overlay_inside_and_not_outside(self):
        app = self.make_app(rows=3, cols=10)
        app.lines = ["a" * 10, "b" * 10, "c" * 10]
        app.cursor_position = (1, 4)
        out = RecordingStream()
        self.assertTrue(
            draw_regions(
                app, [((1, 2, 1, 5), ["HELLO"])], stream=out
            )
        )
        overlay = apply_cursor_overlay("HELLO", 2, 5)
        self.assertEqual(
            out.text,
            "\x1b[2;3H" + TERMINAL_RESET + overlay + TERMINAL_RESET,
        )
        self.assertIn(STYLES.cursor, out.text)
        self.assertEqual(
            app.lines[1], replace_visible_columns("b" * 10, 2, 5, "HELLO")
        )
        self.assertNotIn(STYLES.cursor, app.lines[1])

        app2 = self.make_app(rows=3, cols=10)
        app2.lines = ["a" * 10, "b" * 10, "c" * 10]
        app2.cursor_position = (1, 8)
        out2 = RecordingStream()
        self.assertTrue(
            draw_regions(
                app2, [((1, 2, 1, 5), ["HELLO"])], stream=out2
            )
        )
        self.assertEqual(
            out2.text,
            "\x1b[2;3H" + TERMINAL_RESET + "HELLO" + TERMINAL_RESET,
        )
        self.assertNotIn(STYLES.cursor, out2.text)

    def test_draw_regions_malformed_second_patch_raises_before_mutation(self):
        bad_patches = [
            ((0, 0, 1), ["x"]),
            ((0, 0, 1, 5, 6), ["x"]),
            ((0, 0, 1, "5"), ["x"]),
            ((0, 0, True, 5), ["x"]),
            ((0, 0, -1, 5), ["x"]),
            ((0, 0, 1, -2), ["x"]),
            ("abcd", ["x"]),
            ((0, 0, 1, 5), "hello"),
            ((0, 0, 1, 5), b"hello"),
            ((0, 0, 1, 5), None),
            ((0, 0, 1, 5), 5),
            ((0, 0, 1, 5), ["ok", 5]),
            ((0, 0, 1, 5),),
        ]
        for bad in bad_patches:
            with self.subTest(bad=bad):
                app = self.make_app(rows=3, cols=10)
                app.lines = ["1234567890"] * 3
                before = list(app.lines)
                out = RecordingStream()
                with self.assertRaises(ValueError):
                    draw_regions(
                        app,
                        [((0, 0, 1, 5), ["HELLO"]), bad],
                        stream=out,
                    )
                self.assertEqual(app.lines, before)
                self.assertEqual(out.writes, [])
                self.assertEqual(out.flushes, 0)

    def test_draw_regions_write_failure_keeps_spliced_lines_and_retries(self):
        app = self.make_app(rows=3, cols=10)
        app.lines = ["a" * 10, "b" * 10, "c" * 10]
        patch = ((1, 2, 1, 5), ["HELLO"])
        expected = replace_visible_columns("b" * 10, 2, 5, "HELLO")
        bad = RecordingStream(write_error=OSError("boom"))
        with self.assertRaises(OSError):
            draw_regions(app, [patch], stream=bad)
        self.assertEqual(app.lines[1], expected)
        self.assertEqual(bad.flushes, 0)

        good = RecordingStream()
        self.assertTrue(draw_regions(app, [patch], stream=good))
        self.assertEqual(app.lines[1], expected)
        self.assertEqual(
            good.text,
            "\x1b[2;3H" + TERMINAL_RESET + "HELLO" + TERMINAL_RESET,
        )

    def test_draw_regions_empty_clip_returns_false_without_write(self):
        cases = [
            [((0, 0, 0, 5), ["x"])],
            [((0, 0, 2, 0), ["x"])],
            [((10, 0, 1, 5), ["x"])],
            [((0, 30, 1, 5), ["x"])],
            [((-3, 0, 2, 5), ["x"])],
            [],
            [((0, 0, 0, 0), [])],
        ]
        for patches in cases:
            with self.subTest(patches=patches):
                app = self.make_app(rows=3, cols=10)
                app.lines = ["1234567890"] * 3
                before = list(app.lines)
                out = RecordingStream()
                self.assertFalse(draw_regions(app, patches, stream=out))
                self.assertEqual(app.lines, before)
                self.assertEqual(out.writes, [])
                self.assertEqual(out.flushes, 0)


class FakePage:
    def __init__(self):
        self.load_calls = 0
        self.render_calls = 0
        self.hook_calls = 0
        self.commits = []
        self.hook = lambda app: ([], None)
        self.commit_impl = None

    def load_elements(self, app=None, *args, **kwargs):
        self.load_calls += 1

    def render_with_cursor(self, cursor_active=False):
        self.render_calls += 1
        return ["page"], None

    def has_selectable(self):
        return False

    def content_updates(self, app):
        self.hook_calls += 1
        return self.hook(app)

    def commit_content(self, app, pending):
        if self.commit_impl is not None:
            self.commit_impl(app, pending)
        else:
            self.commits.append(pending)


class BarePage:
    def __init__(self):
        self.load_calls = 0
        self.render_calls = 0

    def load_elements(self, app=None, *args, **kwargs):
        self.load_calls += 1

    def render_with_cursor(self, cursor_active=False):
        self.render_calls += 1
        return ["page"], None

    def has_selectable(self):
        return False


def make_app_with_page(page, active_view="p"):
    app = make_app()
    app.pages = {"p": page, "menu": BarePage()}
    app.active_view = active_view
    return app


class RenderContentTests(unittest.TestCase):
    SIZE = (80, 24)
    GUARD_SIZE = (20, 6)

    def full_render(self, app, size=None):
        out = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size",
            return_value=size or self.SIZE,
        ):
            render_app(app, stream=out)
        return out

    def test_render_content_without_hook_returns_false_no_writes(self):
        app = make_app_with_page(BarePage())
        self.full_render(app)
        out = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=self.SIZE
        ):
            self.assertFalse(render_content(app, stream=out))
        self.assertEqual(out.text, "")
        self.assertEqual(out.flushes, 0)

    def test_render_content_size_change_full_renders_with_clear_on_supplied_stream(self):
        page = FakePage()
        app = make_app_with_page(page)
        self.full_render(app)
        self.assertEqual(app._last_size, self.SIZE)
        renders_before = page.render_calls
        loads_before = page.load_calls

        out = RecordingStream()
        stdout = io.StringIO()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=(100, 30)
        ), contextlib.redirect_stdout(stdout):
            self.assertTrue(render_content(app, stream=out))
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("\x1b[2J", out.text)
        self.assertIn("\033[H", out.text)
        self.assertEqual(app._last_size, (100, 30))
        self.assertEqual(page.load_calls, loads_before + 1)
        self.assertEqual(page.render_calls, renders_before + 1)
        self.assertEqual(page.hook_calls, 0)

    def test_render_content_signature_change_full_renders_including_patch_free_chrome(self):
        app = make_app_with_page(FakePage())
        self.full_render(app)
        page = app.pages["p"]
        page.hook_calls = 0

        app.flash_message = "notice"
        out = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=self.SIZE
        ):
            self.assertTrue(render_content(app, stream=out))
        self.assertTrue(out.text.startswith("\x1b[H"))
        self.assertEqual(page.hook_calls, 0)

        app.node.is_connected = True
        out = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=self.SIZE
        ):
            self.assertTrue(render_content(app, stream=out))
        self.assertTrue(out.text.startswith("\x1b[H"))
        self.assertEqual(page.hook_calls, 0)

        app.node.peers = {"peer": True}
        out = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=self.SIZE
        ):
            self.assertTrue(render_content(app, stream=out))
        self.assertTrue(out.text.startswith("\x1b[H"))
        self.assertEqual(page.hook_calls, 0)

    def test_render_content_guard_skips_page_without_writes(self):
        page = FakePage()

        def raising_hook(app):
            raise AssertionError("hook must not be called below guard")

        page.hook = raising_hook
        app = make_app_with_page(page)
        self.full_render(app, size=self.GUARD_SIZE)
        out = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size",
            return_value=self.GUARD_SIZE,
        ):
            self.assertFalse(render_content(app, stream=out))
        self.assertEqual(out.text, "")
        self.assertEqual(out.flushes, 0)
        self.assertEqual(page.hook_calls, 0)

    def test_render_content_signature_change_below_guard_full_renders(self):
        page = FakePage()
        app = make_app_with_page(page)
        self.full_render(app, size=self.GUARD_SIZE)
        page.hook_calls = 0
        stdout = io.StringIO()

        app.node.is_connected = True
        out = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size",
            return_value=self.GUARD_SIZE,
        ), contextlib.redirect_stdout(stdout):
            self.assertTrue(render_content(app, stream=out))
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("\033[H", out.text)
        self.assertIn(f"{self.GUARD_SIZE[0]}x{self.GUARD_SIZE[1]}", out.text)
        self.assertEqual(page.hook_calls, 0)

        app.node.peers = {"a": 1}
        out2 = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size",
            return_value=self.GUARD_SIZE,
        ), contextlib.redirect_stdout(stdout):
            self.assertTrue(render_content(app, stream=out2))
        self.assertIn("\033[H", out2.text)
        self.assertEqual(page.hook_calls, 0)

    def test_render_content_calls_hook_and_converts_page_rects_to_screen(self):
        page = FakePage()
        token = ("pending-token",)
        page.hook = lambda app: ([((2, 3, 1, 5), ["HELLO"])], token)
        app = make_app_with_page(page)
        self.full_render(app)
        self.assertEqual(app.pane_top, 1)
        app.body_offset = 1
        before_row = app.lines[2]
        page.hook_calls = 0
        commit_seen = []
        page.commit_impl = lambda app_arg, pending: commit_seen.append(
            (pending, len(out.writes))
        )

        out = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=self.SIZE
        ):
            self.assertTrue(render_content(app, stream=out))
        self.assertEqual(page.hook_calls, 1)
        screen_left = RAIL_WIDTH + PANE_PAD + 3
        self.assertIn(
            f"\x1b[3;{screen_left + 1}H"
            + TERMINAL_RESET
            + "HELLO"
            + TERMINAL_RESET,
            out.text,
        )
        self.assertNotIn("\x1b[H", out.text)
        self.assertNotIn("\x1b[2J", out.text)
        self.assertNotIn("\n", out.text)
        self.assertEqual(commit_seen, [(token, 1)])
        self.assertEqual(
            app.lines[2],
            replace_visible_columns(before_row, screen_left, 5, "HELLO"),
        )

    def test_render_content_does_not_commit_when_draw_false_raises_or_hook_raises(self):
        token = ("token",)
        screen_left = RAIL_WIDTH + PANE_PAD + 3

        def setup():
            page = FakePage()
            page.hook = lambda app: ([((2, 3, 1, 5), ["HELLO"])], token)
            app = make_app_with_page(page)
            self.full_render(app)
            app.body_offset = 1
            return app, page

        # draw_regions returns False
        app, page = setup()
        before = list(app.lines)
        out = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=self.SIZE
        ), mock.patch(
            "modes.tui.render.draw_regions", return_value=False
        ):
            self.assertFalse(render_content(app, stream=out))
        self.assertEqual(out.text, "")
        self.assertEqual(page.commits, [])
        self.assertEqual(app.lines, before)
        out_ok = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=self.SIZE
        ):
            self.assertTrue(render_content(app, stream=out_ok))
        self.assertEqual(page.commits, [token])
        self.assertIn("HELLO", ANSI_RE.sub("", app.lines[2]))

        # draw_regions raises
        app, page = setup()
        before = list(app.lines)
        out = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=self.SIZE
        ), mock.patch(
            "modes.tui.render.draw_regions", side_effect=RuntimeError("boom")
        ):
            self.assertFalse(render_content(app, stream=out))
        self.assertEqual(out.text, "")
        self.assertEqual(page.commits, [])
        self.assertEqual(app.lines, before)
        out_ok = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=self.SIZE
        ):
            self.assertTrue(render_content(app, stream=out_ok))
        self.assertEqual(page.commits, [token])

        # malformed negative patch rect
        app, page = setup()
        page.hook = lambda app: ([((2, 3, -1, 5), ["HELLO"])], token)
        before = list(app.lines)
        out = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=self.SIZE
        ):
            self.assertFalse(render_content(app, stream=out))
        self.assertEqual(out.text, "")
        self.assertEqual(page.commits, [])
        self.assertEqual(app.lines, before)
        page.hook = lambda app: ([((2, 3, 1, 5), ["HELLO"])], token)
        out_ok = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=self.SIZE
        ):
            self.assertTrue(render_content(app, stream=out_ok))
        self.assertEqual(page.commits, [token])

        # bad page rect shape
        app, page = setup()
        page.hook = lambda app: ([((2, 3, 1), ["HELLO"])], token)
        before = list(app.lines)
        out = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=self.SIZE
        ):
            self.assertFalse(render_content(app, stream=out))
        self.assertEqual(out.text, "")
        self.assertEqual(page.commits, [])
        self.assertEqual(app.lines, before)

        # hook raises
        app, page = setup()

        def boom(app_arg):
            raise RuntimeError("hook boom")

        page.hook = boom
        before = list(app.lines)
        out = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=self.SIZE
        ):
            self.assertFalse(render_content(app, stream=out))
        self.assertEqual(out.text, "")
        self.assertEqual(page.commits, [])
        self.assertEqual(app.lines, before)
        page.hook = lambda app: ([((2, 3, 1, 5), ["HELLO"])], token)
        out_ok = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=self.SIZE
        ):
            self.assertTrue(render_content(app, stream=out_ok))
        self.assertEqual(page.commits, [token])
        self.assertIn(
            f"\x1b[3;{screen_left + 1}H", out_ok.text
        )

    def test_render_content_write_failure_keeps_lines_retries_without_commit(self):
        page = FakePage()
        token = ("token",)
        page.hook = lambda app: ([((2, 3, 1, 5), ["HELLO"])], token)
        app = make_app_with_page(page)
        self.full_render(app)
        app.body_offset = 1
        screen_left = RAIL_WIDTH + PANE_PAD + 3
        before_row = app.lines[2]
        intended = replace_visible_columns(before_row, screen_left, 5, "HELLO")

        bad = RecordingStream(write_error=OSError("boom"))
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=self.SIZE
        ):
            self.assertFalse(render_content(app, stream=bad))
        self.assertEqual(page.commits, [])
        self.assertEqual(app.lines[2], intended)

        good = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=self.SIZE
        ):
            self.assertTrue(render_content(app, stream=good))
        self.assertEqual(page.commits, [token])
        self.assertEqual(app.lines[2], intended)
        self.assertIn("HELLO", good.text)

    def test_render_content_commit_exception_keeps_screen_write_and_returns_true(self):
        page = FakePage()
        token = ("token",)
        page.hook = lambda app: ([((2, 3, 1, 5), ["HELLO"])], token)

        def raising_commit(app_arg, pending):
            raise RuntimeError("commit boom")

        page.commit_impl = raising_commit
        app = make_app_with_page(page)
        self.full_render(app)
        app.body_offset = 1
        out = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=self.SIZE
        ):
            self.assertTrue(render_content(app, stream=out))
        self.assertIn("HELLO", out.text)
        self.assertIn("HELLO", ANSI_RE.sub("", app.lines[2]))

    def test_render_content_missing_page_or_noncallable_hook_returns_false(self):
        size_patch = mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=self.SIZE
        )
        cases = []
        page_none = FakePage()
        page_none.content_updates = None
        cases.append(make_app_with_page(page_none))
        bare = make_app_with_page(BarePage())
        cases.append(bare)
        missing = make_app_with_page(FakePage())
        missing.active_view = "unknown"
        cases.append(missing)
        no_pages = make_app_with_page(FakePage())
        no_pages.pages = None
        cases.append(no_pages)

        for app in cases:
            with self.subTest(app=app):
                app._last_size = self.SIZE
                app._shell_signature = shell_signature(app)
                out = RecordingStream()
                with size_patch:
                    self.assertFalse(render_content(app, stream=out))
                self.assertEqual(out.text, "")
                self.assertEqual(out.flushes, 0)


if __name__ == "__main__":
    unittest.main()
