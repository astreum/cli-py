import contextlib
import io
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from astreum.machine.terminal import TerminalBuffer
from modes.tui.frame import PANE_PAD
from modes.tui.pages import studio as studio_module
from modes.tui.pages.studio import HEADER_ROWS, StudioPage
from modes.tui.rail import RAIL_WIDTH
from modes.tui.render import render_app, render_content, shell_signature
from modes.tui.studio_layout import content_rect
from modes.tui.styles import STYLES
from tests.test_tui_apps import (
    LOOP_BODY,
    StudioAppsBase,
    doc_for,
    visible,
    visible_lines,
    wait_until,
)
from tests.test_tui_partial_render import RecordingStream, Screen


def all_panes_cli(layout="rows"):
    return {
        "tui_show_editor": True,
        "tui_show_terminal": True,
        "tui_show_console": True,
        "tui_layout": layout,
    }


class FakeTerminal:
    def __init__(self, char="Q", start_count=1):
        self.mutation_count = start_count
        self.snapshot_calls = 0
        self.char = char
        self.snapshot_count = None

    def snapshot(self):
        self.snapshot_calls += 1
        if self.snapshot_count is not None:
            self.mutation_count = self.snapshot_count
        else:
            self.mutation_count += 1
        cell = SimpleNamespace(char=self.char, fg=None, bg=None, bold=False)
        return [[cell]]


class SpyStringIO(io.StringIO):
    def __init__(self, initial="", append_on_getvalue=""):
        super().__init__()
        self.write(initial)
        self.append_on_getvalue = append_on_getvalue
        self.getvalue_calls = 0
        self.tell_calls = 0

    def tell(self):
        self.tell_calls += 1
        return super().tell()

    def getvalue(self):
        self.getvalue_calls += 1
        if self.append_on_getvalue:
            extra = self.append_on_getvalue
            self.append_on_getvalue = ""
            super().write(extra)
        return super().getvalue()


class BrokenTellStringIO(io.StringIO):
    def tell(self):
        raise RuntimeError("no tell")


class AppendingCapture(io.StringIO):
    def __init__(self, initial=""):
        super().__init__()
        self.write(initial)
        self.getvalue_calls = 0
        self.extra = None

    def getvalue(self):
        self.getvalue_calls += 1
        value = super().getvalue()
        if self.extra is not None:
            extra = self.extra
            self.extra = None
            super().write(extra)
        return value


class CountingTerminal:
    def __init__(self, char="A", count=0):
        self.mutation_count = count
        self.snapshot_calls = 0
        self.char = char

    def snapshot(self):
        self.snapshot_calls += 1
        cell = SimpleNamespace(char=self.char, fg=None, bg=None, bold=False)
        return [[cell]]


class SnapshotMutatingTerminal:
    def __init__(self):
        self.mutation_count = 1
        self.snapshot_calls = 0

    def snapshot(self):
        self.snapshot_calls += 1
        if self.mutation_count == 1:
            self.mutation_count = 2
        char = "F" if self.mutation_count >= 2 else "A"
        cell = SimpleNamespace(char=char, fg=None, bg=None, bold=False)
        return [[cell]]


class BrokenStringIO(io.StringIO):
    def getvalue(self):
        raise RuntimeError("broken stream")


class StudioContentStateTests(StudioAppsBase):
    def test_content_geometry_key_detects_all_view_and_tab_fields(self):
        page, app, session = self.open_page(cli=all_panes_cli())
        page.render_with_cursor()
        self.assertEqual(
            page._rendered_geometry,
            (page._content_geometry_key(), page._tab_row_count()),
        )
        key = page._content_geometry_key()

        def check(mutate):
            nonlocal key
            mutate()
            new_key = page._content_geometry_key()
            self.assertNotEqual(new_key, key)
            key = new_key

        check(lambda: setattr(page, "_width", page._width + 1))
        check(lambda: setattr(page, "_window_rows", page._window_rows + 1))
        check(
            lambda: setattr(
                page.active_tab, "visible_panes", ("editor", "terminal")
            )
        )
        check(
            lambda: setattr(page.active_tab, "layout_preference", "cols")
        )
        check(lambda: setattr(page, "overlay", "palette"))
        check(lambda: setattr(page.tabs[0], "name", "renamed"))
        check(lambda: setattr(page.tabs[0], "dirty", True))

        def add_tab():
            page.tabs.append(page._make_tab(None, "two", "", app=app))

        check(add_tab)
        check(lambda: setattr(page, "active_index", 1))

        def change_rects():
            rect = page.rects["editor"]
            page.rects = {
                **page.rects,
                "editor": (rect[0], rect[1], rect[2], rect[3] + 1),
            }

        check(change_rects)

    def test_full_render_stores_pre_read_markers_and_absent_panes_none(self):
        page, app, session = self.open_page(cli=all_panes_cli())
        terminal = FakeTerminal(char="Q", start_count=1)
        page.active_tab.machine = SimpleNamespace(terminal=terminal)
        capture = SpyStringIO(
            "l0\nl1\nl2\nl3\nl4\nl5\nl6\nl7\nl8\nl9\n",
            append_on_getvalue="NEW\n",
        )
        page.active_tab.capture = capture
        page.active_tab.console_scroll = 2
        pre_len = capture.tell()

        lines, _ = page.render_with_cursor()
        self.assertEqual(page._terminal_seen, (terminal, 1))
        self.assertEqual(terminal.snapshot_calls, 1)
        self.assertEqual(terminal.mutation_count, 2)
        self.assertIn("Q", "\n".join(visible_lines(lines)))
        self.assertEqual(page._console_seen, (capture, pre_len, 2))
        self.assertGreater(capture.tell(), pre_len)
        self.assertEqual(capture.getvalue_calls, 1)
        self.assertIn("l8", "\n".join(visible_lines(lines)))
        self.assertEqual(page.active_tab.console_scroll, 2)

        hidden_page, hidden_app, _ = self.open_page()
        hidden_page.render_with_cursor()
        self.assertIsNone(hidden_page._terminal_seen)
        self.assertIsNone(hidden_page._console_seen)

        hidden_page.active_tab.visible_panes = (
            "editor",
            "terminal",
            "console",
        )
        hidden_page.active_tab.layout_preference = "rows"
        hidden_page.render_with_cursor()
        self.assertEqual(hidden_page._terminal_seen, (None,))
        self.assertEqual(
            hidden_page._console_seen,
            (None, 0, hidden_page.active_tab.console_scroll),
        )

    def test_console_window_pure_and_console_view_wrapper_clamps_scroll(self):
        page, app, session = self.open_page(cli=all_panes_cli())
        capture = io.StringIO()
        capture.write("first\nsecond\n" + "X" * 100 + "\n\x01bad\npartial")
        page.active_tab.capture = capture
        page.active_tab.console_scroll = 99

        lines, clamped = page._console_window(capture, 10, 3, 99)
        self.assertEqual(clamped, 2)
        self.assertEqual(len(lines), 3)
        self.assertEqual(
            [visible(line) for line in lines],
            ["first     ", "second    ", "XXXXXXXXXX"],
        )
        self.assertEqual(page.active_tab.console_scroll, 99)

        lines_tail, clamped_tail = page._console_window(capture, 10, 2, 0)
        self.assertEqual(clamped_tail, 0)
        self.assertEqual(
            [visible(line) for line in lines_tail],
            [" bad      ", "partial   "],
        )
        self.assertNotIn("\x01", "".join(lines_tail))

        wrapped = page._console_view(10, 3)
        self.assertEqual(wrapped, lines)
        self.assertEqual(page.active_tab.console_scroll, 2)

        page.active_tab.console_scroll = 99
        self.assertEqual(page._console_window(capture, 10, 0, 99), ([], 99))
        self.assertEqual(page._console_view(10, 0), [])
        self.assertEqual(page.active_tab.console_scroll, 99)

        blank_lines, blank_scroll = page._console_window(None, 5, 2, 0)
        self.assertEqual(blank_scroll, 0)
        self.assertEqual(blank_lines, [" " * 5, " " * 5])

        broken_lines, broken_scroll = page._console_window(
            BrokenStringIO(), 4, 2, 0
        )
        self.assertEqual(broken_scroll, 0)
        self.assertEqual(broken_lines, [" " * 4, " " * 4])

    def test_invalidate_overlay_and_notice_reset_geometry_and_markers(self):
        page, app, session = self.open_page(cli=all_panes_cli())
        terminal = FakeTerminal("T")
        page.active_tab.machine = SimpleNamespace(terminal=terminal)
        capture = io.StringIO("hello\n")
        page.active_tab.capture = capture
        page.render_with_cursor()
        self.assertIsNotNone(page._rendered_geometry)
        self.assertEqual(page._terminal_seen, (terminal, 1))
        seen_console = page._console_seen
        self.assertIsNotNone(seen_console)

        page._invalidate_render_cache()
        self.assertIsNone(page._rendered_geometry)
        self.assertEqual(page._terminal_seen, (terminal, 1))
        self.assertEqual(page._console_seen, seen_console)

        page.render_with_cursor()
        self.assertIsNotNone(page._rendered_geometry)

        for overlay, opener in (
            ("palette", lambda: page.open_palette(app)),
            ("open", lambda: page.open_overlay(app)),
            ("run", lambda: page.open_run_overlay(app)),
        ):
            with self.subTest(overlay=overlay):
                page.overlay = None
                page._invalidate_render_cache()
                page.render_with_cursor()
                self.assertIsNotNone(page._rendered_geometry)
                terminal.mutation_count = 1
                opener()
                page.render_with_cursor()
                self.assertIsNone(page._rendered_geometry)
                self.assertIsNone(page._terminal_seen)
                self.assertIsNone(page._console_seen)

        page.overlay = None
        page._invalidate_render_cache()
        page.render_with_cursor()
        self.assertIsNotNone(page._rendered_geometry)
        self.assertIsNotNone(page._terminal_seen)
        self.assertIsNotNone(page._console_seen)

        page._width = 30
        page._window_rows = 12
        page.render_with_cursor()
        self.assertIsNone(page._rendered_geometry)
        self.assertIsNone(page._terminal_seen)
        self.assertIsNone(page._console_seen)

        page._width = 87
        page._window_rows = 30
        page.render_with_cursor()
        self.assertIsNotNone(page._rendered_geometry)
        self.assertIsNotNone(page._terminal_seen)
        self.assertIsNotNone(page._console_seen)

    def test_console_marker_includes_tell_length_scroll_and_never_calls_getvalue(self):
        page, app, session = self.open_page(cli=all_panes_cli())
        capture = SpyStringIO("abc\ndef\n")
        page.active_tab.capture = capture
        page.active_tab.console_scroll = 2
        marker = page._console_marker()
        self.assertEqual(marker, (capture, len("abc\ndef\n"), 2))
        self.assertEqual(capture.getvalue_calls, 0)

        page.active_tab.capture = None
        page.active_tab.console_scroll = 4
        self.assertEqual(page._console_marker(), (None, 0, 4))


class StudioContentUpdateTests(StudioAppsBase):
    def full_page(
        self,
        layout="rows",
        with_terminal=True,
        with_console=True,
        capture=None,
        initial_console="",
    ):
        page, app, session = self.open_page(cli=all_panes_cli(layout))
        rects = page._partition()
        buffer = None
        if with_terminal:
            rows, cols = content_rect(rects["terminal"])
            buffer = TerminalBuffer(rows, cols)
            page.active_tab.machine = SimpleNamespace(terminal=buffer)
        stream = capture if with_console else None
        if with_console and stream is None:
            stream = io.StringIO()
        if stream is not None and initial_console:
            stream.write(initial_console)
        if with_console:
            page.active_tab.capture = stream
        page.render_with_cursor()
        return page, app, buffer, stream

    def expected_rect(self, page, pane):
        rect = page.rects[pane]
        rows, cols = content_rect(rect)
        base = HEADER_ROWS + page._rendered_geometry[1]
        return (base + rect[0] + 1, rect[1], rows, cols)

    def test_content_updates_read_only_and_requires_full_render_geometry(self):
        fresh_page, fresh_app, _ = self.open_page(cli=all_panes_cli())
        self.assertEqual(fresh_page.content_updates(fresh_app), ([], None))
        self.assertIsNone(fresh_page._terminal_seen)
        self.assertIsNone(fresh_page._console_seen)

        page, app, buffer, capture = self.full_page(initial_console="old\n")
        self.assertIsNotNone(page._terminal_seen)
        self.assertIsNotNone(page._console_seen)

        def assert_read_only_empty():
            term_seen = page._terminal_seen
            cons_seen = page._console_seen
            scroll = page.active_tab.console_scroll
            self.assertEqual(page.content_updates(app), ([], None))
            self.assertEqual(page._terminal_seen, term_seen)
            self.assertEqual(page._console_seen, cons_seen)
            self.assertEqual(page.active_tab.console_scroll, scroll)

        page._invalidate_render_cache()
        buffer.write("X", 0, 0)
        capture.write("new\n")
        assert_read_only_empty()

        page.render_with_cursor()
        buffer.write("Y", 0, 1)
        capture.write("more\n")
        page.overlay = "palette"
        assert_read_only_empty()
        page.overlay = None

        page._invalidate_render_cache()
        page.render_with_cursor()
        buffer.write("Z", 0, 2)
        capture.write("again\n")
        original_width = page._width
        page._width = original_width + 1
        assert_read_only_empty()
        page._width = original_width

        app.active_view = "menu"
        assert_read_only_empty()
        app.active_view = "studio"

        page._width = 30
        page._window_rows = 12
        page.render_with_cursor()
        self.assertIsNone(page.rects)
        self.assertIsNone(page._rendered_geometry)
        assert_read_only_empty()

        hidden_page, hidden_app, _ = self.open_page()
        hidden_page.render_with_cursor()
        self.assertIsNone(hidden_page._terminal_seen)
        self.assertIsNone(hidden_page._console_seen)
        self.assertEqual(hidden_page.content_updates(hidden_app), ([], None))
        self.assertIsNone(hidden_page._terminal_seen)
        self.assertIsNone(hidden_page._console_seen)

    def test_content_updates_terminal_changes_match_view_and_idempotent(self):
        page, app, buffer, capture = self.full_page(
            initial_console="steady\n"
        )
        self.assertEqual(page.content_updates(app), ([], None))
        rect = page.rects["terminal"]
        rows, cols = content_rect(rect)
        expected_rect = self.expected_rect(page, "terminal")

        def expect_terminal_patch():
            patches, pending = page.content_updates(app)
            self.assertEqual(len(patches), 1)
            self.assertEqual(patches[0][0], expected_rect)
            self.assertEqual(patches[0][1], page._terminal_view(cols, rows))
            self.assertIsNone(pending[1])
            self.assertIsNone(pending[2])
            self.assertEqual(pending[0], page._terminal_marker())
            return pending

        before = page._terminal_seen
        buffer.write("B", 0, 1)
        pending = expect_terminal_patch()
        self.assertEqual(page._terminal_seen, before)
        page.commit_content(app, pending)
        self.assertEqual(page._terminal_seen, pending[0])
        self.assertEqual(page.content_updates(app), ([], None))

        buffer.style(0, 0, (255, 0, 0), (0, 0, 0), True)
        pending = expect_terminal_patch()
        page.commit_content(app, pending)
        self.assertEqual(page.content_updates(app), ([], None))

        buffer.clear()
        pending = expect_terminal_patch()
        page.commit_content(app, pending)
        self.assertEqual(page.content_updates(app), ([], None))

        replacement = TerminalBuffer(rows, cols)
        replacement.write("NEW", 0, 0)
        page.active_tab.machine = SimpleNamespace(terminal=replacement)
        pending = expect_terminal_patch()
        self.assertEqual(pending[0], (replacement, replacement.mutation_count))
        page.commit_content(app, pending)
        self.assertEqual(page.content_updates(app), ([], None))

        spy_page, spy_app, _session = self.open_page(cli=all_panes_cli())
        fake = CountingTerminal("A", 0)
        spy_page.active_tab.machine = SimpleNamespace(terminal=fake)
        spy_page.active_tab.capture = io.StringIO("steady\n")
        spy_page.render_with_cursor()
        baseline = fake.snapshot_calls
        self.assertEqual(baseline, 1)
        for _ in range(3):
            self.assertEqual(spy_page.content_updates(spy_app), ([], None))
        self.assertEqual(fake.snapshot_calls, baseline)

    def test_console_updates_changed_content_scroll_and_no_getvalue_when_idle(self):
        spy = SpyStringIO("line1\nline2\n")
        page, app, buffer, capture = self.full_page(capture=spy)
        self.assertIs(capture, spy)
        spy.getvalue_calls = 0
        spy.tell_calls = 0
        self.assertEqual(page.content_updates(app), ([], None))
        self.assertEqual(spy.getvalue_calls, 0)
        self.assertGreater(spy.tell_calls, 0)

        rect = page.rects["console"]
        rows, cols = content_rect(rect)
        console_rect = self.expected_rect(page, "console")

        def expect_console_patch(capture_stream, pre_len):
            patches, pending = page.content_updates(app)
            self.assertEqual(len(patches), 1)
            self.assertEqual(patches[0][0], console_rect)
            expected_lines, clamped = page._console_window(
                capture_stream, cols, rows, page.active_tab.console_scroll
            )
            self.assertEqual(patches[0][1], expected_lines)
            self.assertIsNone(pending[0])
            self.assertEqual(pending[1], (capture_stream, pre_len, clamped))
            self.assertEqual(pending[2], clamped)
            return pending, expected_lines

        def check_and_commit(capture_stream, pre_len):
            before = page._console_seen
            pending, expected_lines = expect_console_patch(capture_stream, pre_len)
            self.assertEqual(page._console_seen, before)
            page.commit_content(app, pending)
            self.assertEqual(page._console_seen, pending[1])
            self.assertEqual(page.active_tab.console_scroll, pending[2])
            capture_stream.getvalue_calls = 0
            self.assertEqual(page.content_updates(app), ([], None))
            self.assertEqual(capture_stream.getvalue_calls, 0)
            self.assertEqual(page._console_view(cols, rows), expected_lines)

        spy.write("partial")
        check_and_commit(spy, spy.tell())

        spy.write("\n")
        check_and_commit(spy, spy.tell())

        spy.write("\n")
        check_and_commit(spy, spy.tell())

        replacement = SpyStringIO("replacement\ntext")
        page.active_tab.capture = replacement
        check_and_commit(replacement, replacement.tell())

    def test_console_scroll_clamps_only_in_pending_until_commit(self):
        text = "".join(f"l{index}\n" for index in range(10))
        page, app, buffer, capture = self.full_page(initial_console=text)
        rect = page.rects["console"]
        rows, cols = content_rect(rect)
        max_scroll = max(0, 10 - rows)
        self.assertGreater(max_scroll, 0)
        old_seen = page._console_seen

        page.active_tab.console_scroll = 99
        patches, pending = page.content_updates(app)
        self.assertEqual(len(patches), 1)
        expected_lines, clamped = page._console_window(capture, cols, rows, 99)
        self.assertEqual(clamped, max_scroll)
        self.assertEqual(patches[0][1], expected_lines)
        self.assertEqual(page.active_tab.console_scroll, 99)
        self.assertEqual(page._console_seen, old_seen)
        self.assertEqual(
            pending[1], (capture, capture.tell(), clamped)
        )
        self.assertEqual(pending[2], clamped)

        page.commit_content(app, pending)
        self.assertEqual(page.active_tab.console_scroll, clamped)
        self.assertEqual(page._console_seen, pending[1])
        self.assertEqual(page.content_updates(app), ([], None))

        new_scroll = clamped - 1
        page.active_tab.console_scroll = new_scroll
        patches2, pending2 = page.content_updates(app)
        self.assertEqual(len(patches2), 1)
        expected2, clamped2 = page._console_window(
            capture, cols, rows, new_scroll
        )
        self.assertEqual(clamped2, new_scroll)
        self.assertEqual(patches2[0][1], expected2)
        self.assertEqual(page.active_tab.console_scroll, new_scroll)
        self.assertEqual(page._console_seen, pending[1])
        self.assertEqual(pending2[1], (capture, capture.tell(), new_scroll))
        self.assertEqual(pending2[2], new_scroll)
        page.commit_content(app, pending2)
        self.assertEqual(page.active_tab.console_scroll, new_scroll)
        self.assertEqual(page.content_updates(app), ([], None))

    def test_geometry_key_uses_stored_tab_rows_without_tabstrip_render(self):
        page, app, buffer, capture = self.full_page()
        stored_rows = page._rendered_geometry[1]
        rect = page.rects["terminal"]
        rows, cols = content_rect(rect)
        expected_top = HEADER_ROWS + stored_rows + rect[0] + 1
        buffer.write("Z", 0, 0)
        with mock.patch.object(
            page,
            "_tab_row_count",
            side_effect=AssertionError("must not compute tab rows"),
        ), mock.patch.object(
            studio_module.TabStrip,
            "render",
            side_effect=AssertionError("must not render tabs"),
        ):
            patches, pending = page.content_updates(app)
        self.assertEqual(len(patches), 1)
        self.assertEqual(
            patches[0][0], (expected_top, rect[1], rows, cols)
        )
        self.assertEqual(patches[0][1], page._terminal_view(cols, rows))

    def test_direct_state_changes_without_invalidation_disable_partial_updates(self):
        def add_active_tab(page, app):
            page.tabs.append(page._make_tab(None, "second", "", app=app))
            page.active_index = 1

        def change_rects(page, app):
            rect = page.rects["editor"]
            page.rects = {
                **page.rects,
                "editor": (rect[0], rect[1], rect[2], rect[3] + 1),
            }

        cases = [
            (
                "visible_panes",
                lambda page, app: setattr(
                    page.active_tab, "visible_panes", ("editor",)
                ),
            ),
            (
                "layout_preference",
                lambda page, app: setattr(
                    page.active_tab, "layout_preference", "cols"
                ),
            ),
            ("active_tab", add_active_tab),
            (
                "overlay",
                lambda page, app: setattr(page, "overlay", "palette"),
            ),
            (
                "tab_label",
                lambda page, app: setattr(page.tabs[0], "name", "changed"),
            ),
            (
                "tab_dirty",
                lambda page, app: setattr(page.tabs[0], "dirty", True),
            ),
            ("rects", change_rects),
        ]
        for name, mutate in cases:
            with self.subTest(case=name):
                page, app, buffer, capture = self.full_page()
                buffer.write("Z", 0, 0)
                capture.write("new\n")
                mutate(page, app)
                term_seen = page._terminal_seen
                cons_seen = page._console_seen
                scroll = page.active_tab.console_scroll
                self.assertEqual(page.content_updates(app), ([], None))
                self.assertEqual(page._terminal_seen, term_seen)
                self.assertEqual(page._console_seen, cons_seen)
                self.assertEqual(page.active_tab.console_scroll, scroll)

    def test_host_append_capture_stop_and_non_stringio_capture(self):
        page, app, buffer, capture = self.full_page()
        page._append_console(["hello"])
        self.assertIsNone(page._rendered_geometry)
        self.assertEqual(page.active_tab.console_scroll, 0)
        self.assertEqual(page.content_updates(app), ([], None))
        lines, _ = page.render_with_cursor()
        self.assertIn("hello", "\n".join(visible_lines(lines)))
        self.assertIsNotNone(page._rendered_geometry)
        self.assertEqual(page.content_updates(app), ([], None))

        stop_page, stop_app, stop_buffer, stop_capture = self.full_page(
            initial_console="old\n"
        )
        self.assertIsNotNone(stop_page._console_seen)
        stop_page._stop_app(stop_app, flash=False)
        self.assertIsNone(stop_page.active_tab.capture)
        self.assertIsNone(stop_page.active_tab.machine)
        self.assertIsNone(stop_page._rendered_geometry)
        self.assertEqual(stop_page.content_updates(stop_app), ([], None))
        stop_page.render_with_cursor()
        self.assertEqual(stop_page._terminal_seen, (None,))
        self.assertEqual(
            stop_page._console_seen,
            (None, 0, stop_page.active_tab.console_scroll),
        )
        self.assertEqual(stop_page.content_updates(stop_app), ([], None))

        broken_page, broken_app, _ = self.open_page(cli=all_panes_cli())
        rects = broken_page._partition()
        rows, cols = content_rect(rects["terminal"])
        broken_buffer = TerminalBuffer(rows, cols)
        broken_page.active_tab.machine = SimpleNamespace(
            terminal=broken_buffer
        )
        broken_capture = BrokenTellStringIO()
        broken_capture.write("console\n")
        broken_page.active_tab.capture = broken_capture
        lines, _ = broken_page.render_with_cursor()
        self.assertIn("console", "\n".join(visible_lines(lines)))
        self.assertIsNone(broken_page._console_seen)
        self.assertEqual(broken_page._terminal_seen, (broken_buffer, 0))
        with self.assertRaises(RuntimeError):
            broken_page.content_updates(broken_app)

        broken_app.pages = {"studio": broken_page}
        broken_app.active_view = "studio"
        broken_app._last_size = (100, 32)
        broken_app.window_cols = 100
        broken_app.window_rows = 32
        broken_app.pane_top = 1
        broken_app.body_offset = 0
        broken_app._shell_signature = shell_signature(broken_app)
        term_before = broken_page._terminal_seen
        cons_before = broken_page._console_seen
        out = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=(100, 32)
        ):
            self.assertFalse(render_content(broken_app, stream=out))
        self.assertEqual(out.text, "")
        self.assertEqual(out.flushes, 0)
        self.assertEqual(broken_page._terminal_seen, term_before)
        self.assertEqual(broken_page._console_seen, cons_before)

    def test_terminal_mutation_during_snapshot_is_caught_next_tick(self):
        page, app, buffer, capture = self.full_page()
        fake = SnapshotMutatingTerminal()
        page.active_tab.machine = SimpleNamespace(terminal=fake)
        expected_rect = self.expected_rect(page, "terminal")
        old_seen = page._terminal_seen

        patches, pending = page.content_updates(app)
        self.assertEqual(len(patches), 1)
        self.assertEqual(patches[0][0], expected_rect)
        self.assertIn("F", "\n".join(visible_lines(patches[0][1])))
        self.assertEqual(fake.mutation_count, 2)
        self.assertEqual(pending[0], (fake, 1))
        self.assertEqual(page._terminal_seen, old_seen)
        page.commit_content(app, pending)
        self.assertEqual(page._terminal_seen, (fake, 1))

        patches2, pending2 = page.content_updates(app)
        self.assertEqual(len(patches2), 1)
        self.assertEqual(patches2[0][0], expected_rect)
        self.assertIn("F", "\n".join(visible_lines(patches2[0][1])))
        self.assertEqual(pending2[0], (fake, 2))
        self.assertEqual(fake.snapshot_calls, 2)
        page.commit_content(app, pending2)
        self.assertEqual(page._terminal_seen, (fake, 2))
        self.assertEqual(page.content_updates(app), ([], None))
        self.assertEqual(fake.snapshot_calls, 2)

    def test_console_append_during_window_read_is_caught_next_tick(self):
        capture = AppendingCapture("line1\n")
        page, app, buffer, active_capture = self.full_page(capture=capture)
        self.assertIs(active_capture, capture)
        self.assertEqual(page._console_seen, (capture, len("line1\n"), 0))
        capture.extra = "final\n"
        capture.write("dirty\n")
        dirty_len = len("line1\ndirty\n")
        self.assertEqual(capture.tell(), dirty_len)

        patches, pending = page.content_updates(app)
        self.assertEqual(len(patches), 1)
        first_text = "\n".join(visible_lines(patches[0][1]))
        self.assertIn("dirty", first_text)
        self.assertNotIn("final", first_text)
        self.assertEqual(pending[1], (capture, dirty_len, 0))
        self.assertGreater(capture.tell(), dirty_len)
        page.commit_content(app, pending)
        self.assertEqual(page._console_seen, (capture, dirty_len, 0))

        patches2, pending2 = page.content_updates(app)
        self.assertEqual(len(patches2), 1)
        second_text = "\n".join(visible_lines(patches2[0][1]))
        self.assertIn("final", second_text)
        final_len = capture.tell()
        self.assertEqual(pending2[1], (capture, final_len, 0))
        page.commit_content(app, pending2)
        self.assertEqual(page.content_updates(app), ([], None))

    def test_commit_content_only_overwrites_provided_slots(self):
        page, app, session = self.open_page(cli=all_panes_cli())
        page._terminal_seen = ("term-old",)
        page._console_seen = ("console-old",)
        page.active_tab.console_scroll = 7

        page.commit_content(app, None)
        self.assertEqual(page._terminal_seen, ("term-old",))
        self.assertEqual(page._console_seen, ("console-old",))
        self.assertEqual(page.active_tab.console_scroll, 7)

        term_marker = ("term-new",)
        page.commit_content(app, (term_marker, None, None))
        self.assertEqual(page._terminal_seen, term_marker)
        self.assertEqual(page._console_seen, ("console-old",))
        self.assertEqual(page.active_tab.console_scroll, 7)

        console_marker = ("console-new",)
        page.commit_content(app, (None, console_marker, 3))
        self.assertEqual(page._terminal_seen, term_marker)
        self.assertEqual(page._console_seen, console_marker)
        self.assertEqual(page.active_tab.console_scroll, 3)


CONSOLE_LOOP_BODY = """(
  terminal.clear
  0 0 "title" terminal.write
  0 0 0xff0000 () 1 terminal.style
  "boot" println
  0
  '(0)
  '(
    '@app receive
    'key
    '(
      drop
      2 0 "K" terminal.write
      2 0 0xffaa00 () 1 terminal.style
      "key-console" println
    )
    '(
      'resize
      '(
        drop
        terminal.clear
        terminal.size head 1 - terminal.size tail 1 - "G" terminal.write
        terminal.size head 1 - terminal.size tail 1 - 0x00ff00 () 1 terminal.style
        0 0 "R" terminal.write
      )
      '(drop)
      match
    )
    match
  )
  '(0)
  rec
)"""


class StudioPartialRenderIntegrationTests(StudioAppsBase):
    def make_shell(
        self,
        layout="rows",
        shell_rows=30,
        shell_cols=100,
        with_terminal=True,
        with_console=True,
        capture=None,
        initial_console="",
        initial_terminal="",
        content="(1 'one def)\n",
    ):
        pane_cols = shell_cols - RAIL_WIDTH - PANE_PAD
        page, app, session = self.open_page(
            content,
            cli=all_panes_cli(layout),
            pane_cols=pane_cols,
            window_rows=shell_rows,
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
        app._test_size = (shell_cols, shell_rows)
        rects = page._partition()
        buffer = None
        if with_terminal:
            rows, cols = content_rect(rects["terminal"])
            buffer = TerminalBuffer(rows, cols)
            if initial_terminal:
                buffer.write(initial_terminal, 0, 0)
            page.active_tab.machine = SimpleNamespace(terminal=buffer)
        stream = capture if with_console else None
        if with_console:
            if stream is None:
                stream = io.StringIO()
            if initial_console:
                stream.write(initial_console)
            page.active_tab.capture = stream
        return page, app, buffer, stream

    def render_full(self, page, app, stream=None, size=None):
        out = stream if stream is not None else RecordingStream()
        size = size or app._test_size
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=size
        ):
            render_app(app, stream=out, full=True)
        return out

    def render_tick(self, page, app, stream=None, size=None):
        out = stream if stream is not None else RecordingStream()
        size = size or app._test_size
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=size
        ):
            result = render_content(app, stream=out)
        return result, out

    def feed_screen(self, text, size):
        screen = Screen(size[1], size[0])
        screen.feed(text)
        return screen

    def content_screen_rect(self, page, app, pane):
        rect = page.rects[pane]
        rows, cols = content_rect(rect)
        base = HEADER_ROWS + page._rendered_geometry[1]
        page_top = base + rect[0] + 1
        screen_top = app.pane_top + page_top - app.body_offset
        screen_left = RAIL_WIDTH + PANE_PAD + rect[1]
        return (screen_top, screen_left, rows, cols)

    def assert_partial_only(self, text):
        self.assertNotIn("\x1b[H", text)
        self.assertNotIn("\x1b[2J", text)
        self.assertNotIn("\n", text)

    def assert_cells_outside_unchanged(self, before, after, rects):
        rows = len(before)
        cols = len(before[0])
        for row in range(rows):
            for col in range(cols):
                inside = any(
                    top <= row < top + height
                    and left <= col < left + width
                    for top, left, height, width in rects
                )
                if not inside:
                    self.assertEqual(
                        after[row][col],
                        before[row][col],
                        f"cell {(row, col)} outside content rects changed",
                    )

    def partial_matches_full_after_recovery(
        self, page, app, buffer, capture, recovered_stream, size=None
    ):
        size = size or app._test_size
        screen = self.feed_screen(recovered_stream.text, size)
        buffer.write("POST", 0, 0)
        capture.write("post-line\n")
        result, out = self.render_tick(page, app, size=size)
        self.assertTrue(result)
        self.assert_partial_only(out.text)
        screen.feed(out.text)
        fresh = self.feed_screen(
            self.render_full(page, app, size=size).text, size
        )
        self.assertEqual(screen.grid, fresh.grid)

    def test_partial_render_matches_full_render_across_layouts(self):
        for layout in ("rows", "cols", "main_left"):
            with self.subTest(layout=layout):
                page, app, buffer, capture = self.make_shell(
                    layout=layout, initial_console="old\n"
                )
                full_out = self.render_full(page, app)
                screen = self.feed_screen(full_out.text, app._test_size)
                before = screen.copy_grid()
                self.assertIsNotNone(app.cursor_position)
                cursor = app.cursor_position
                rects = [
                    self.content_screen_rect(page, app, "terminal"),
                    self.content_screen_rect(page, app, "console"),
                ]
                self.assertFalse(
                    any(
                        top <= cursor[0] < top + height
                        and left <= cursor[1] < left + width
                        for top, left, height, width in rects
                    )
                )
                buffer.write("HELLO", 0, 0)
                buffer.style(0, 0, (255, 0, 0), (0, 0, 0), True)
                capture.write("fresh console line\n")
                result, out = self.render_tick(page, app)
                self.assertTrue(result)
                self.assert_partial_only(out.text)
                screen.feed(out.text)
                after = screen.copy_grid()
                partial_lines = list(app.lines)
                partial_cursor = app.cursor_position

                fresh_out = self.render_full(page, app)
                fresh_screen = self.feed_screen(
                    fresh_out.text, app._test_size
                )
                self.assertEqual(after, fresh_screen.grid)
                self.assertEqual(
                    visible_lines(partial_lines), visible_lines(app.lines)
                )
                self.assertEqual(partial_cursor, app.cursor_position)
                self.assert_cells_outside_unchanged(before, after, rects)
                self.assertEqual(
                    after[cursor[0]][cursor[1]],
                    before[cursor[0]][cursor[1]],
                )

    def test_idle_studio_content_ticks_write_nothing_and_do_not_snapshot_or_getvalue(self):
        capture = SpyStringIO("steady\n")
        page, app, buffer, capture = self.make_shell(capture=capture)
        fake = CountingTerminal("A", 0)
        page.active_tab.machine = SimpleNamespace(terminal=fake)
        self.render_full(page, app)
        baseline = fake.snapshot_calls
        self.assertEqual(baseline, 1)
        capture.getvalue_calls = 0
        with mock.patch.object(
            studio_module.TabStrip,
            "render",
            side_effect=AssertionError("idle tick must not render tabs"),
        ), mock.patch(
            "modes.tui.frame.build_frame",
            side_effect=AssertionError("idle tick must not build frame"),
        ):
            for _ in range(3):
                result, out = self.render_tick(page, app)
                self.assertFalse(result)
                self.assertEqual(out.text, "")
                self.assertEqual(out.flushes, 0)
        self.assertEqual(fake.snapshot_calls, baseline)
        self.assertEqual(capture.getvalue_calls, 0)

    def test_changed_terminal_and_console_share_one_partial_write(self):
        page, app, buffer, capture = self.make_shell(
            initial_console="old\n"
        )
        self.render_full(page, app)
        terminal_rect = self.content_screen_rect(page, app, "terminal")
        console_rect = self.content_screen_rect(page, app, "console")
        buffer.write("BOTH", 0, 0)
        capture.write("console-update\n")
        result, out = self.render_tick(page, app)
        self.assertTrue(result)
        self.assertEqual(len(out.writes), 1)
        self.assertEqual(out.flushes, 1)
        for top, left, _height, _width in (terminal_rect, console_rect):
            self.assertIn(f"\x1b[{top + 1};{left + 1}H", out.text)
        self.assert_partial_only(out.text)
        self.assertEqual(page._terminal_seen, page._terminal_marker())
        self.assertEqual(page._console_seen, page._console_marker())

    def test_studio_write_failure_leaves_markers_and_retries_idempotently(self):
        page, app, buffer, capture = self.make_shell(
            initial_console="old\n"
        )
        full_out = self.render_full(page, app)
        screen = self.feed_screen(full_out.text, app._test_size)
        buffer.write("FAIL", 0, 0)
        capture.write("failed-line\n")
        term_before = page._terminal_seen
        cons_before = page._console_seen
        scroll = page.active_tab.console_scroll
        bad = RecordingStream(write_error=OSError("boom"))
        result, bad_out = self.render_tick(page, app, stream=bad)
        self.assertFalse(result)
        self.assertEqual(bad.writes, [])
        self.assertEqual(bad.flushes, 0)
        self.assertEqual(page._terminal_seen, term_before)
        self.assertEqual(page._console_seen, cons_before)
        self.assertEqual(page.active_tab.console_scroll, scroll)
        intended_lines = list(app.lines)

        good = RecordingStream()
        result2, good_out = self.render_tick(page, app, stream=good)
        self.assertTrue(result2)
        self.assertEqual(app.lines, intended_lines)
        self.assertEqual(page._terminal_seen, page._terminal_marker())
        self.assertEqual(page._console_seen, page._console_marker())
        screen.feed(good_out.text)
        fresh = self.feed_screen(
            self.render_full(page, app).text, app._test_size
        )
        self.assertEqual(screen.grid, fresh.grid)

    def test_overlay_pause_emits_nothing_and_close_shows_accumulated(self):
        page, app, buffer, capture = self.make_shell(
            initial_console="old\n"
        )
        self.render_full(page, app)
        page.open_palette(app)
        self.assertIsNone(page._rendered_geometry)
        self.render_full(page, app)
        term_before = page._terminal_seen
        cons_before = page._console_seen
        scroll = page.active_tab.console_scroll
        buffer.write("PAUSED", 0, 0)
        capture.write("paused-line\n")
        result, out = self.render_tick(page, app)
        self.assertFalse(result)
        self.assertEqual(out.text, "")
        self.assertEqual(out.flushes, 0)
        self.assertEqual(page._terminal_seen, term_before)
        self.assertEqual(page._console_seen, cons_before)
        self.assertEqual(page.active_tab.console_scroll, scroll)
        self.assertNotIn("paused-line", "\n".join(visible_lines(app.lines)))

        page.close_palette(app)
        self.assertIsNone(page._rendered_geometry)
        self.render_full(page, app)
        plain = "\n".join(visible_lines(app.lines))
        self.assertIn("PAUSED", plain)
        self.assertIn("paused-line", plain)
        result2, out2 = self.render_tick(page, app)
        self.assertFalse(result2)
        self.assertEqual(out2.text, "")

    def test_hidden_inactive_and_below_min_emit_nothing_and_commit_nothing(self):
        page, app, buffer, capture = self.make_shell(
            initial_console="base\n"
        )
        self.render_full(page, app)

        page._toggle_console(app)
        self.assertIsNone(page._rendered_geometry)
        self.render_full(page, app)
        self.assertIsNone(page._console_seen)
        capture.write("hidden-console\n")
        term_before = page._terminal_seen
        cons_before = page._console_seen
        scroll = page.active_tab.console_scroll
        result, out = self.render_tick(page, app)
        self.assertFalse(result)
        self.assertEqual(out.text, "")
        self.assertEqual(page._terminal_seen, term_before)
        self.assertEqual(page._console_seen, cons_before)
        self.assertEqual(page.active_tab.console_scroll, scroll)
        self.assertNotIn("hidden-console", "\n".join(visible_lines(app.lines)))

        page._toggle_console(app)
        self.assertIsNone(page._rendered_geometry)
        self.render_full(page, app)
        self.assertIn("hidden-console", "\n".join(visible_lines(app.lines)))

        page._toggle_terminal(app)
        self.assertIsNone(page._rendered_geometry)
        self.render_full(page, app)
        self.assertIsNone(page._terminal_seen)
        buffer.write("HIDDEN-T", 0, 0)
        term_before = page._terminal_seen
        cons_before = page._console_seen
        result, out = self.render_tick(page, app)
        self.assertFalse(result)
        self.assertEqual(out.text, "")
        self.assertEqual(page._terminal_seen, term_before)
        self.assertEqual(page._console_seen, cons_before)
        self.assertNotIn("HIDDEN-T", "\n".join(visible_lines(app.lines)))

        page._toggle_terminal(app)
        self.assertIsNone(page._rendered_geometry)
        self.render_full(page, app)
        self.assertIn("HIDDEN-T", "\n".join(visible_lines(app.lines)))

        capture.write("inactive\n")
        buffer.write("X", 0, 1)
        term_before = page._terminal_seen
        cons_before = page._console_seen
        app.active_view = "menu"
        self.assertEqual(page.content_updates(app), ([], None))
        app._shell_signature = shell_signature(app)
        with mock.patch(
            "modes.tui.render.os.get_terminal_size",
            return_value=app._test_size,
        ):
            inactive_out = RecordingStream()
            self.assertFalse(render_content(app, stream=inactive_out))
        self.assertEqual(inactive_out.text, "")
        self.assertEqual(page._terminal_seen, term_before)
        self.assertEqual(page._console_seen, cons_before)
        app.active_view = "studio"

        below = (20, 6)
        self.render_full(page, app, size=below)
        term_before = page._terminal_seen
        cons_before = page._console_seen
        scroll = page.active_tab.console_scroll
        buffer.write("BELOW", 0, 2)
        capture.write("below-line\n")
        with mock.patch.object(
            page, "content_updates", wraps=page.content_updates
        ) as hook_spy:
            result, out = self.render_tick(page, app, size=below)
        self.assertFalse(result)
        self.assertEqual(out.text, "")
        self.assertEqual(out.flushes, 0)
        self.assertEqual(hook_spy.call_count, 0)
        self.assertEqual(page._terminal_seen, term_before)
        self.assertEqual(page._console_seen, cons_before)
        self.assertEqual(page.active_tab.console_scroll, scroll)

        grow_out = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size",
            return_value=app._test_size,
        ):
            self.assertTrue(render_content(app, stream=grow_out))
        self.assertIn("\x1b[2J", grow_out.text)
        self.assertIsNotNone(page._rendered_geometry)
        plain = "\n".join(visible_lines(app.lines))
        self.assertIn("BELOW", plain)
        self.assertIn("below-line", plain)
        result2, out2 = self.render_tick(page, app)
        self.assertFalse(result2)
        self.assertEqual(out2.text, "")

    def test_resize_and_signature_paths_restore_full_render_and_geometry(self):
        page, app, buffer, capture = self.make_shell(
            initial_console="line\n"
        )
        self.render_full(page, app)
        old_rects = dict(page.rects)
        new_size = (120, 34)
        out = RecordingStream()
        stdout = io.StringIO()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=new_size
        ), contextlib.redirect_stdout(stdout):
            self.assertTrue(render_content(app, stream=out))
        self.assertEqual(stdout.getvalue(), "")
        self.assertIn("\x1b[2J", out.text)
        self.assertIn("\x1b[H", out.text)
        self.assertEqual(app._last_size, new_size)
        self.assertEqual(page._width, new_size[0] - RAIL_WIDTH - PANE_PAD)
        self.assertEqual(page._window_rows, new_size[1])
        self.assertNotEqual(page.rects, old_rects)
        self.assertIsNotNone(page._rendered_geometry)

        screen = self.feed_screen(out.text, new_size)
        new_terminal_rect = self.content_screen_rect(page, app, "terminal")
        buffer.write("NEW", 0, 0)
        capture.write("new-line\n")
        result, out2 = self.render_tick(page, app, size=new_size)
        self.assertTrue(result)
        self.assert_partial_only(out2.text)
        self.assertIn(
            f"\x1b[{new_terminal_rect[0] + 1};{new_terminal_rect[1] + 1}H",
            out2.text,
        )
        screen.feed(out2.text)
        fresh = self.feed_screen(
            self.render_full(page, app, size=new_size).text, new_size
        )
        self.assertEqual(screen.grid, fresh.grid)

        app.flash_message = "flash!"
        result3, out3 = self.render_tick(page, app, size=new_size)
        self.assertTrue(result3)
        self.assertTrue(out3.text.startswith("\x1b[H"))
        self.assertNotIn("\x1b[2J", out3.text)

        below = (20, 6)
        result4, out4 = self.render_tick(page, app, size=below)
        self.assertTrue(result4)
        self.assertIn("\x1b[2J", out4.text)
        app.flash_message = None
        out5 = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=below
        ), mock.patch.object(
            page, "content_updates", wraps=page.content_updates
        ) as hook_spy:
            self.assertTrue(render_content(app, stream=out5))
        self.assertTrue(out5.text.startswith("\x1b[H"))
        self.assertNotIn("\x1b[2J", out5.text)
        self.assertEqual(hook_spy.call_count, 0)

        grow_out = RecordingStream()
        with mock.patch(
            "modes.tui.render.os.get_terminal_size", return_value=new_size
        ):
            self.assertTrue(render_content(app, stream=grow_out))
        self.assertIn("\x1b[2J", grow_out.text)
        self.assertEqual(app._last_size, new_size)
        self.assertEqual(page._width, new_size[0] - RAIL_WIDTH - PANE_PAD)
        self.assertEqual(page._window_rows, new_size[1])
        self.assertIsNotNone(page._rendered_geometry)
        grow_screen = self.feed_screen(grow_out.text, new_size)
        fresh_grow = self.feed_screen(
            self.render_full(page, app, size=new_size).text, new_size
        )
        self.assertEqual(grow_screen.grid, fresh_grow.grid)

    def test_edge_transitions_invalidate_geometry_before_partial_updates(self):
        # toggle pane hide/show
        page, app, buffer, capture = self.make_shell(
            initial_console="old\n"
        )
        self.render_full(page, app)
        buffer.write("PEND", 0, 0)
        capture.write("pending-line\n")
        term_before = page._terminal_seen
        cons_before = page._console_seen
        scroll = page.active_tab.console_scroll
        page._toggle_console(app)
        self.assertIsNone(page._rendered_geometry)
        result, out = self.render_tick(page, app)
        self.assertFalse(result)
        self.assertEqual(out.text, "")
        self.assertEqual(page._terminal_seen, term_before)
        self.assertEqual(page._console_seen, cons_before)
        self.assertEqual(page.active_tab.console_scroll, scroll)
        page._toggle_console(app)
        self.assertIsNone(page._rendered_geometry)
        recovered = self.render_full(page, app)
        self.assertIn("pending-line", "\n".join(visible_lines(app.lines)))
        self.partial_matches_full_after_recovery(
            page, app, buffer, capture, recovered
        )

        # layout cycle
        page, app, buffer, capture = self.make_shell(
            initial_console="old\n"
        )
        self.render_full(page, app)
        buffer.write("PEND", 0, 0)
        capture.write("pending-line\n")
        term_before = page._terminal_seen
        cons_before = page._console_seen
        page._cycle_layout(app)
        self.assertIsNone(page._rendered_geometry)
        result, out = self.render_tick(page, app)
        self.assertFalse(result)
        self.assertEqual(out.text, "")
        self.assertEqual(page._terminal_seen, term_before)
        self.assertEqual(page._console_seen, cons_before)
        recovered = self.render_full(page, app)
        self.partial_matches_full_after_recovery(
            page, app, buffer, capture, recovered
        )

        # tab switch
        page, app, buffer, capture = self.make_shell(
            initial_console="old\n"
        )
        second = page._make_tab(None, "two", "", app=app)
        page.tabs.append(second)
        rows, cols = content_rect(page._partition()["terminal"])
        second_buffer = TerminalBuffer(rows, cols)
        second_capture = io.StringIO("second-old\n")
        second.machine = SimpleNamespace(terminal=second_buffer)
        second.capture = second_capture
        self.render_full(page, app)
        page.cycle_buffer(app)
        self.assertEqual(page.active_index, 1)
        self.assertIs(page.active_tab, second)
        self.assertIsNone(page._rendered_geometry)
        second_buffer.write("SECOND", 0, 0)
        second_capture.write("second-pending\n")
        term_before = page._terminal_seen
        cons_before = page._console_seen
        result, out = self.render_tick(page, app)
        self.assertFalse(result)
        self.assertEqual(out.text, "")
        self.assertEqual(page._terminal_seen, term_before)
        self.assertEqual(page._console_seen, cons_before)
        recovered = self.render_full(page, app)
        self.assertIn(
            "second-pending", "\n".join(visible_lines(app.lines))
        )
        self.partial_matches_full_after_recovery(
            page, app, second_buffer, second_capture, recovered
        )

        # overlay open/close
        page, app, buffer, capture = self.make_shell(
            initial_console="old\n"
        )
        self.render_full(page, app)
        page.open_palette(app)
        self.assertIsNone(page._rendered_geometry)
        self.render_full(page, app)
        self.assertIsNone(page._rendered_geometry)
        buffer.write("OVER", 0, 0)
        capture.write("over-line\n")
        term_before = page._terminal_seen
        cons_before = page._console_seen
        result, out = self.render_tick(page, app)
        self.assertFalse(result)
        self.assertEqual(out.text, "")
        self.assertEqual(page._terminal_seen, term_before)
        self.assertEqual(page._console_seen, cons_before)
        page.close_palette(app)
        self.assertIsNone(page._rendered_geometry)
        recovered = self.render_full(page, app)
        self.assertIn("over-line", "\n".join(visible_lines(app.lines)))
        self.partial_matches_full_after_recovery(
            page, app, buffer, capture, recovered
        )

        # focus set
        page, app, buffer, capture = self.make_shell(
            initial_console="old\n"
        )
        page._set_focus(app, "terminal")
        self.render_full(page, app)
        buffer.write("PEND", 0, 0)
        capture.write("pending-line\n")
        term_before = page._terminal_seen
        cons_before = page._console_seen
        page._set_focus(app, "console")
        self.assertIsNone(page._rendered_geometry)
        result, out = self.render_tick(page, app)
        self.assertFalse(result)
        self.assertEqual(out.text, "")
        self.assertEqual(page._terminal_seen, term_before)
        self.assertEqual(page._console_seen, cons_before)
        recovered = self.render_full(page, app)
        self.partial_matches_full_after_recovery(
            page, app, buffer, capture, recovered
        )

        # editor dirty
        page, app, buffer, capture = self.make_shell(
            initial_console="old\n"
        )
        self.render_full(page, app)
        buffer.write("PEND", 0, 0)
        capture.write("pending-line\n")
        term_before = page._terminal_seen
        cons_before = page._console_seen
        page.editor.handle_input("x")
        self.assertIsNone(page._rendered_geometry)
        result, out = self.render_tick(page, app)
        self.assertFalse(result)
        self.assertEqual(out.text, "")
        self.assertEqual(page._terminal_seen, term_before)
        self.assertEqual(page._console_seen, cons_before)
        recovered = self.render_full(page, app)
        self.assertIn("x", page.editor.text())
        self.partial_matches_full_after_recovery(
            page, app, buffer, capture, recovered
        )

        # host console append
        page, app, buffer, capture = self.make_shell(
            initial_console="old\n"
        )
        self.render_full(page, app)
        buffer.write("PEND", 0, 0)
        term_before = page._terminal_seen
        cons_before = page._console_seen
        page._append_console(["host-line"])
        self.assertIsNone(page._rendered_geometry)
        result, out = self.render_tick(page, app)
        self.assertFalse(result)
        self.assertEqual(out.text, "")
        self.assertEqual(page._terminal_seen, term_before)
        self.assertEqual(page._console_seen, cons_before)
        recovered = self.render_full(page, app)
        self.assertIn("host-line", "\n".join(visible_lines(app.lines)))
        self.partial_matches_full_after_recovery(
            page, app, buffer, capture, recovered
        )

        # stop app
        page, app, buffer, capture = self.make_shell(
            initial_console="old\n"
        )
        self.render_full(page, app)
        buffer.write("PEND", 0, 0)
        term_before = page._terminal_seen
        cons_before = page._console_seen
        page._stop_app(app, flash=False)
        self.assertIsNone(page._rendered_geometry)
        self.assertIsNone(page.active_tab.machine)
        self.assertIsNone(page.active_tab.capture)
        result, out = self.render_tick(page, app)
        self.assertFalse(result)
        self.assertEqual(out.text, "")
        self.assertEqual(page._terminal_seen, term_before)
        self.assertEqual(page._console_seen, cons_before)
        self.render_full(page, app)
        self.assertIsNotNone(page._rendered_geometry)
        self.assertEqual(page._terminal_seen, (None,))
        self.assertEqual(
            page._console_seen,
            (None, 0, page.active_tab.console_scroll),
        )
        rows, cols = content_rect(page.rects["terminal"])
        new_buffer = TerminalBuffer(rows, cols)
        new_capture = io.StringIO("after-stop\n")
        page.active_tab.machine = SimpleNamespace(terminal=new_buffer)
        page.active_tab.capture = new_capture
        self.render_full(page, app)
        new_buffer.write("POST", 0, 0)
        new_capture.write("post-line\n")
        self.assertTrue(self.render_tick(page, app)[0])
        self.assertEqual(page._terminal_seen, page._terminal_marker())
        self.assertEqual(page._console_seen, page._console_marker())

    def test_console_scroll_marker_and_neighbor_integrity(self):
        text = "".join(f"line-{index}\n" for index in range(20))
        page, app, buffer, capture = self.make_shell(
            initial_console=text
        )
        full_out = self.render_full(page, app)
        screen = self.feed_screen(full_out.text, app._test_size)
        before = screen.copy_grid()
        console_rect = self.content_screen_rect(page, app, "console")
        self.assertIsNotNone(app.cursor_position)
        cursor = app.cursor_position
        console_rows, console_cols = content_rect(page.rects["console"])
        max_scroll = max(0, 20 - console_rows)

        page._set_focus(app, "console")
        self.assertIsNone(page._rendered_geometry)
        self.render_full(page, app)
        screen = self.feed_screen(
            self.render_full(page, app).text, app._test_size
        )
        before = screen.copy_grid()
        cursor = app.cursor_position
        console_rect = self.content_screen_rect(page, app, "console")

        page.active_tab.console_scroll = 3
        expected_lines, clamped = page._console_window(
            capture, console_cols, console_rows, 3
        )
        self.assertEqual(clamped, 3)
        result, out = self.render_tick(page, app)
        self.assertTrue(result)
        self.assert_partial_only(out.text)
        screen.feed(out.text)
        after = screen.copy_grid()
        self.assert_cells_outside_unchanged(
            before, after, [console_rect]
        )
        self.assertIn(
            f"\x1b[{console_rect[0] + 1};{console_rect[1] + 1}H",
            out.text,
        )
        self.assertEqual(page.active_tab.console_scroll, clamped)
        self.assertEqual(page._console_seen, page._console_marker())
        fresh = self.feed_screen(
            self.render_full(page, app).text, app._test_size
        )
        self.assertEqual(after, fresh.grid)

        # clamped scroll commits only after a successful draw
        screen = self.feed_screen(
            self.render_full(page, app).text, app._test_size
        )
        before_fail = screen.copy_grid()
        page.active_tab.console_scroll = 99
        old_seen = page._console_seen
        bad = RecordingStream(write_error=OSError("boom"))
        result_bad, _ = self.render_tick(page, app, stream=bad)
        self.assertFalse(result_bad)
        self.assertEqual(page.active_tab.console_scroll, 99)
        self.assertEqual(page._console_seen, old_seen)
        self.assertEqual(screen.grid, before_fail)
        retry = RecordingStream()
        result_retry, retry_out = self.render_tick(page, app, stream=retry)
        self.assertTrue(result_retry)
        self.assert_partial_only(retry_out.text)
        self.assertEqual(page.active_tab.console_scroll, max_scroll)
        self.assertEqual(page._console_seen, page._console_marker())
        screen.feed(retry_out.text)
        after_retry = screen.copy_grid()
        self.assert_cells_outside_unchanged(
            before_fail, after_retry, [console_rect]
        )
        fresh_retry = self.feed_screen(
            self.render_full(page, app).text, app._test_size
        )
        self.assertEqual(after_retry, fresh_retry.grid)

    def test_running_actor_writes_partial_without_full_home_sequence(self):
        page, app, _buffer, _capture = self.make_shell(
            content=doc_for(CONSOLE_LOOP_BODY),
            with_terminal=False,
            with_console=False,
        )
        with contextlib.redirect_stdout(io.StringIO()):
            self.run_main_form(page, app)
        self.assertTrue(page.active_tab.running)
        machine = page.active_tab.machine
        capture = page.active_tab.capture
        try:
            self.assertTrue(
                wait_until(lambda: "boot" in capture.getvalue())
            )
            self.assertTrue(
                wait_until(lambda: machine.terminal.grid[0][0].char == "t")
            )
            initial_out = self.render_full(page, app)
            screen = self.feed_screen(
                initial_out.text, app._test_size
            )
            self.assertIn("boot", "\n".join(visible_lines(app.lines)))
            self.assertIn("title", "\n".join(visible_lines(app.lines)))

            page.handle_key(app, "k")
            page.poll(app, 100.0)
            self.assertTrue(
                wait_until(lambda: machine.terminal.grid[2][0].char == "K")
            )
            self.assertTrue(
                wait_until(
                    lambda: "key-console" in capture.getvalue()
                )
            )
            result, out = self.render_tick(page, app)
            self.assertTrue(result)
            self.assert_partial_only(out.text)
            self.assertIn("K", out.text)
            self.assertIn("key-console", out.text)
            screen.feed(out.text)
            partial_grid = screen.copy_grid()
            partial_lines = list(app.lines)
            fresh = self.feed_screen(
                self.render_full(page, app).text, app._test_size
            )
            self.assertEqual(partial_grid, fresh.grid)
            self.assertEqual(
                visible_lines(partial_lines), visible_lines(app.lines)
            )

            spy_capture = SpyStringIO(capture.getvalue())
            page.active_tab.capture = spy_capture
            machine.console_stream = spy_capture
            self.render_full(page, app)
            spy_capture.getvalue_calls = 0
            original_snapshot = machine.terminal.snapshot
            snapshot_calls = [0]

            def counting_snapshot():
                snapshot_calls[0] += 1
                return original_snapshot()

            with mock.patch.object(
                machine.terminal,
                "snapshot",
                side_effect=counting_snapshot,
            ):
                for _ in range(3):
                    idle_result, idle_out = self.render_tick(page, app)
                    self.assertFalse(idle_result)
                    self.assertEqual(idle_out.text, "")
                    self.assertEqual(idle_out.flushes, 0)
            self.assertEqual(snapshot_calls[0], 0)
            self.assertEqual(spy_capture.getvalue_calls, 0)
        finally:
            page._stop_app(app, flash=False)
        self.assertFalse(page.active_tab.running)
        self.assertIsNone(page.active_tab.machine)
        self.assertIsNone(page.active_tab.capture)


if __name__ == "__main__":
    unittest.main()
