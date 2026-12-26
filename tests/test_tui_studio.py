import io
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from astreum.machine.environment import Env
from astreum.machine.evaluator import evaluation
from astreum.machine.main import Machine
from modes.tui.frame import build_frame, visible_width
from modes.tui.model import App
from modes.tui.pages.studio import (
    StudioTab,
    CONSOLE_HINT,
    EDITOR_HINT,
    TERMINAL_HINT,
    StudioPage,
)
from modes.tui.rail import rail_index_for_view
from modes.tui.styles import RESET, STYLES
from modes.tui.tabs import HALF_BOTTOM, HALF_TOP
from utils.session import EvalOutcome, create_session, parse_env_document

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def visible(text):
    return ANSI_RE.sub("", text)


def visible_lines(lines):
    return [visible(line) for line in lines]


class FakeStudioChannel:
    def __init__(self):
        self.data = {}


class FakeSession:
    def __init__(self, base_path=None, base_name="base.aex"):
        self.base_path = Path(base_path) if base_path is not None else None
        self.base_name = base_name
        self.run_calls = []
        self.evaluate_calls = []
        self.create_calls = []
        self.next_outcome = EvalOutcome()
        self.next_data = None
        self.studio = FakeStudioChannel()
        self.env = bytes.fromhex("9f3c2a8e" + "00" * 28)

    def queue_run(self, outcome, data=None):
        self.next_outcome = outcome
        self.next_data = data

    def run_document(self, channel, source):
        self.run_calls.append((channel, source))
        outcome = self.next_outcome
        self.next_outcome = EvalOutcome()
        if self.next_data is not None:
            self.studio.data = dict(self.next_data)
        self.next_data = None
        return outcome

    def evaluate(self, channel, source):
        self.evaluate_calls.append((channel, source))
        return self.next_outcome

    def create_app_machine(self, source, *, console_stream):
        definitions = parse_env_document(source)
        machine = Machine(
            node=None,
            mode="dynamic",
            meter_limit=None,
            console_stream=console_stream,
        )
        env = Env()
        for definition in definitions:
            evaluation(machine, definition.form, [], env)
        self.create_calls.append((source, console_stream))
        return machine, env

    def env_hash(self):
        return self.env

    def channel(self, name):
        return self.studio


class StudioPageTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        self.flashes = []
        self.go_tos = []

    def write_base(self, content, name="base.aex"):
        envs = self.data_dir / "envs"
        envs.mkdir(parents=True, exist_ok=True)
        path = envs / name
        path.write_text(content, encoding="utf-8")
        return path

    def make_session(self, base_path=None, base_name="base.aex"):
        return FakeSession(base_path=base_path, base_name=base_name)

    def make_app(self, session, pane_cols=87, window_rows=30, previous_view="environments"):
        def flash(text, level="info"):
            self.flashes.append((text, level))

        def go_to(view, *args, **kwargs):
            self.go_tos.append(view)

        return SimpleNamespace(
            data_dir=self.data_dir,
            pane_cols=pane_cols,
            window_rows=window_rows,
            session=session,
            flash=flash,
            go_to=go_to,
            previous_view=previous_view,
            configs={"cli": {}, "node": {}},
            active_view="studio",
            focus_region="main",
            input_focus=False,
        )

    def open_page(
        self,
        content="(1 'one def)\n(2 'two def)\n",
        pane_cols=87,
        window_rows=30,
    ):
        path = self.write_base(content)
        session = self.make_session(base_path=path)
        app = self.make_app(session, pane_cols=pane_cols, window_rows=window_rows)
        page = StudioPage()
        page.load_elements(app=app)
        return page, app, session, path

    def open_inline_page(self, pane_cols=87, window_rows=30):
        session = self.make_session(base_path=None, base_name="inline")
        app = self.make_app(session, pane_cols=pane_cols, window_rows=window_rows)
        page = StudioPage()
        page.load_elements(app=app)
        return page, app, session

    def open_real_page(
        self, content="", pane_cols=87, window_rows=30, env_value=None
    ):
        path = None
        if env_value is None:
            path = self.write_base(content)
        session = create_session(
            self.data_dir,
            {"cli": {}, "node": {}},
            node=None,
            env_value=env_value,
        )
        app = self.make_app(
            session, pane_cols=pane_cols, window_rows=window_rows
        )
        page = StudioPage()
        page.load_elements(app=app)
        return page, app, session, path

    def open_overlay(self, page, app):
        page.editor.handle_input("\x0f")
        self.assertEqual(page.overlay, "palette")
        self.assertFalse(app.input_focus)
        self.type_into_palette(page, app, "open")
        self.assertTrue(page.handle_enter(app))
        self.assertEqual(page.overlay, "open")
        self.assertFalse(app.input_focus)

    def type_into_overlay(self, page, app, text):
        for char in text:
            page.handle_key(app, char)

    def open_palette(self, page, app):
        page.editor.handle_input("\x0f")
        self.assertEqual(page.overlay, "palette")
        self.assertFalse(app.input_focus)

    def type_into_palette(self, page, app, text):
        for char in text:
            page.handle_key(app, char)

    def open_run_form(self, page, app):
        page.editor.handle_input("\x17")
        self.assertEqual(page.overlay, "run")
        self.assertFalse(app.input_focus)

    def type_run_form(self, page, app, text):
        for char in text:
            page.handle_key(app, char)

    def submit_run_form(self, page, app, text):
        self.open_run_form(page, app)
        self.type_run_form(page, app, text)
        self.assertTrue(page.handle_enter(app))
        self.assertIsNone(page.overlay)

    def poll_until(self, page, app, predicate, timeout=3.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            page.poll(app, time.monotonic())
            if predicate():
                return True
            time.sleep(0.005)
        page.poll(app, time.monotonic())
        return predicate()


class StudioPageTests(StudioPageTestBase):
    def test_first_enter_loads_base_doc_into_editor(self):
        page, app, session, path = self.open_page(
            "(1 'one def)\n(2 'two def)\n"
        )
        lines, _ = page.render_with_cursor()
        header = visible(lines[0])
        self.assertIn("STUDIO", header)
        self.assertIn("base.aex", header)
        plain = visible_lines(lines)
        self.assertIn("1 (1 'one def)", plain[6])
        self.assertIn("2 (2 'two def)", plain[7])
        self.assertEqual(page.elements, [page.editor])
        self.assertEqual(page.index, 0)
        self.assertTrue(page.editor.selectable)
        self.assertEqual(page.active_tab.focus_pane, "editor")
        self.assertEqual(page.active_tab.visible_panes, ("editor",))
        self.assertEqual(page.active_tab.layout_preference, "rows")
        self.assertEqual(page.hint(app), EDITOR_HINT)
        self.assertNotIn("panes", visible(lines[0]))
        self.assertIs(page.handle_enter(app), False)

    def test_typing_inserts_and_marks_dirty_not_in_header(self):
        page, app, session, path = self.open_page("one\ntwo")
        before = visible_lines(page.render_with_cursor()[0])
        self.assertFalse(page.dirty)
        page.editor.handle_input("x")
        self.assertTrue(page.dirty)
        self.assertTrue(page.editor._dirty)
        after = visible_lines(page.render_with_cursor()[0])
        self.assertEqual(before[:2], after[:2])
        self.assertIn("xone", after[6])

    def test_ctrl_w_opens_run_form_and_focuses_terminal(self):
        content = "(1 'one def)\n(2 'two def)\n"
        page, app, session, path = self.open_page(content)
        self.open_run_form(page, app)
        plain = visible_lines(page.render_with_cursor()[0])
        joined = "\n".join(plain)
        self.assertIn("Enter eval expression ...", joined)
        self.type_run_form(page, app, "(1 println)")
        self.assertTrue(page.handle_enter(app))
        self.assertIsNone(page.overlay)
        self.assertEqual(session.run_calls, [])
        self.assertEqual(len(session.create_calls), 1)
        self.assertEqual(session.create_calls[0][0], content)
        self.assertEqual(page.editor.text(), content)
        self.assertEqual(page.active_tab.focus_pane, "terminal")
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        self.assertEqual(page.active_tab.layout_preference, "rows")
        self.assertFalse(app.input_focus)
        self.assertIsInstance(page.active_tab.capture, io.StringIO)
        self.assertTrue(
            self.poll_until(
                page, app, lambda: "1\n" in page.active_tab.capture.getvalue()
            )
        )
        self.assertIn("1", page._console_lines())
        self.assertFalse(hasattr(page.active_tab, "result"))
        lines = page.render_with_cursor()[0]
        for line in lines:
            self.assertLessEqual(visible_width(line), 87)
        self.assertEqual(page.hint(app), TERMINAL_HINT)
        self.assertNotIn("[CTRL+R] Run", page.hint(app))
        self.assertNotIn("[CTRL+T] View", page.hint(app))

    def test_run_keeps_layout_preference(self):
        page, app, session, path = self.open_page()
        page.active_tab.visible_panes = ("editor", "terminal")
        page.active_tab.layout_preference = "cols"
        page.active_tab.focus_pane = "editor"
        self.submit_run_form(page, app, "(1 println)")
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        self.assertEqual(page.active_tab.layout_preference, "cols")
        self.assertEqual(page.active_tab.focus_pane, "terminal")

    def test_ctrl_w_from_terminal_opens_run_form(self):
        page, app, session, path = self.open_page()
        self.submit_run_form(page, app, "(1 println)")
        self.assertTrue(
            self.poll_until(page, app, lambda: not page.active_tab.running)
        )
        self.assertEqual(len(session.create_calls), 1)
        page.handle_key(app, "\x17")
        self.assertEqual(page.overlay, "run")
        self.type_run_form(page, app, "(2 println)")
        self.assertTrue(page.handle_enter(app))
        self.assertEqual(len(session.create_calls), 2)
        self.assertEqual(page.active_tab.focus_pane, "terminal")
        self.assertEqual(page.editor.text(), "(1 'one def)\n(2 'two def)\n")

    def test_terminal_focus_swallows_printables_without_app(self):
        page, app, session, path = self.open_page()
        page.active_tab.focus_pane = "terminal"
        app.input_focus = False
        before = page.editor.text()
        page.handle_key(app, "x")
        page.handle_key(app, "q")
        self.assertIsNone(page.overlay)
        self.assertEqual(session.run_calls, [])
        self.assertEqual(session.evaluate_calls, [])
        self.assertEqual(page.editor.text(), before)
        self.assertIs(page.handle_enter(app), True)
        page.handle_key(app, "\x0f")
        self.assertEqual(page.overlay, "palette")

    def test_eval_error_writes_console_flashes_and_stops(self):
        page, app, session, path = self.open_page()
        with mock.patch(
            "modes.tui.pages.studio.evaluation",
            side_effect=RuntimeError("boom"),
        ):
            self.submit_run_form(page, app, "(1 println)")
        capture = page.active_tab.capture
        self.assertTrue(
            self.poll_until(
                page, app, lambda: not page.active_tab.running
            )
        )
        self.assertEqual(page.active_tab.status, "stopped")
        self.assertEqual(page.active_tab.reason, "boom")
        self.assertIn(("boom", "error"), self.flashes)
        self.assertEqual(page._console_lines(), ["boom"])
        terminal = page._terminal_view(40, 3)
        self.assertTrue(
            all(not visible(line).strip() for line in terminal)
        )
        page._toggle_console(app)
        plain = visible_lines(page.render_with_cursor()[0])
        joined = "\n".join(plain)
        self.assertIn("boom", joined)
        self.assertNotIn("✓ 0 defs → studio", joined)
        self.assertEqual(plain[-1].strip(), "")
        self.assertIs(capture, page.active_tab.capture)

    def test_loader_form_rejects_with_script_notice(self):
        error = "Invalid definition form: ((1 2 +) calc_sum def)"
        page, app, session, path = self.open_page()
        page.editor.input = ["((1 2 +) calc_sum def)"]
        self.submit_run_form(page, app, "(1 println)")
        self.assertEqual(page.notice, "script format is not runnable here")
        self.assertIn((error, "error"), self.flashes)
        self.assertEqual(page._console_lines(), [error])
        plain = visible_lines(page.render_with_cursor()[0])
        self.assertIn("script format is not runnable here", plain[-1])
        self.assertNotIn("Invalid definition form", plain[-1])
        page.editor.input = ["(1 'one def)", "(2 'two def)"]
        self.submit_run_form(page, app, "(1 println)")
        self.assertIsNone(page.notice)
        self.assertTrue(
            self.poll_until(
                page, app, lambda: "1\n" in page.active_tab.capture.getvalue()
            )
        )
        self.assertEqual(page._console_lines(), ["1"])
        self.assertFalse(hasattr(page.active_tab, "result"))

    def test_default_startup_view_and_header_meta(self):
        page, app, session, path = self.open_page()
        self.assertEqual(page.active_tab.visible_panes, ("editor",))
        self.assertEqual(page.active_tab.layout_preference, "rows")
        self.assertEqual(page.active_tab.focus_pane, "editor")
        header = visible(page.render_with_cursor()[0][0])
        self.assertNotIn("panes", header)
        self.assertNotIn("layout", header)
        page._toggle_terminal(app)
        header = visible(page.render_with_cursor()[0][0])
        self.assertIn("panes editor,terminal", header)
        self.assertIn("layout rows", header)

    def test_editor_ctrl_controls_and_no_ctrl_v(self):
        page, app, session, path = self.open_page("one\ntwo")
        self.assertTrue(app.input_focus)
        page.editor.handle_input("\x16")
        self.assertEqual(page.active_tab.visible_panes, ("editor",))
        self.assertEqual(page.active_tab.focus_pane, "editor")
        page.editor.handle_input("\x14")
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        page.editor.handle_input("\x12")
        self.assertEqual(
            page.active_tab.visible_panes, ("editor", "terminal", "console")
        )
        page.editor.handle_input("\x0c")
        self.assertEqual(page.active_tab.layout_preference, "cols")
        page.editor.handle_input("\x04")
        page.editor.handle_input("\x0e")
        self.assertEqual(
            page.active_tab.visible_panes, ("editor", "terminal", "console")
        )
        self.assertEqual(page.active_tab.focus_pane, "editor")
        self.assertTrue(app.input_focus)
        page.editor.handle_input("\x05")
        self.assertEqual(page.active_tab.visible_panes, ("terminal", "console"))
        self.assertEqual(page.active_tab.focus_pane, "terminal")
        self.assertFalse(app.input_focus)

    def test_hints_exact_and_no_old_view_wording(self):
        page, app, session, path = self.open_page("one\ntwo")
        self.assertEqual(
            page.hint(app),
            "[CTRL+W] Run  [CTRL+S] Save  [CTRL+E/R/T] Panes  "
            "[CTRL+O] Commands  [CTRL+K] Close",
        )
        for old in (
            "[CTRL+T] View",
            "[CTRL+V] View",
            "[CTRL+R] Run",
            "[CTRL+D/T/N] Panes",
            "[CTRL+K] Commands",
        ):
            self.assertNotIn(old, page.hint(app))
        page.active_tab.focus_pane = "terminal"
        self.assertEqual(
            page.hint(app),
            "[CTRL+W] Run  [CTRL+E/R/T] Panes  "
            "[CTRL+L] Layout  [ESC] Editor",
        )
        page.active_tab.running = True
        self.assertEqual(
            page.hint(app),
            "[CTRL+E/R/T] Panes  [CTRL+L] Layout  [ESC] Editor",
        )
        page.active_tab.focus_pane = "editor"
        self.assertEqual(
            page.hint(app),
            "[CTRL+S] Save  [CTRL+E/R/T] Panes  "
            "[CTRL+O] Commands  [CTRL+K] Close",
        )
        page.active_tab.running = False
        page.active_tab.focus_pane = "console"
        self.assertEqual(
            page.hint(app),
            "[↑↓] Scroll  [CTRL+E/R/T] Panes  [CTRL+L] Layout  "
            "[CTRL+O] Commands  [ESC] Editor",
        )

    def test_esc_ladder(self):
        page, app, session, path = self.open_page()
        page._toggle_terminal(app)
        page.active_tab.focus_pane = "terminal"
        app.input_focus = False
        self.assertTrue(page.handle_escape(app))
        self.assertEqual(page.active_tab.focus_pane, "editor")
        self.assertTrue(app.input_focus)
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))

        page._toggle_editor(app)
        self.assertEqual(page.active_tab.visible_panes, ("terminal",))
        self.assertEqual(page.active_tab.focus_pane, "terminal")
        self.assertTrue(page.handle_escape(app))
        self.assertEqual(self.go_tos, ["environments"])
        self.assertEqual(page.active_tab.visible_panes, ("terminal",))
        app.previous_view = None
        self.assertTrue(page.handle_escape(app))
        self.assertEqual(self.go_tos, ["environments", "menu"])

        page._toggle_editor(app)
        page.active_tab.focus_pane = "editor"
        app.input_focus = True
        self.assertTrue(page.handle_escape(app))
        self.assertEqual(self.go_tos[-1], "menu")

    def test_run_form_console_clips_and_scrolls_without_terminal_result(self):
        page, app, session, path = self.open_page(
            "(1 'one def)\n", pane_cols=30, window_rows=30
        )
        items = [str(index) for index in range(12)]
        form = "(" + " ".join(f"{item} println" for item in items) + ")"
        self.submit_run_form(page, app, form)
        self.assertTrue(
            self.poll_until(
                page, app, lambda: not page.active_tab.running
            )
        )
        self.assertEqual(page.active_tab.focus_pane, "terminal")
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        self.assertIsNone(page.active_tab.machine)
        self.assertEqual(page._console_lines(), items)
        terminal = page._terminal_view(20, 2)
        self.assertTrue(
            all(not visible(line).strip() for line in terminal)
        )

        page._toggle_console(app)
        page._set_focus(app, "console")
        lines = page.render_with_cursor()[0]
        for line in lines:
            self.assertLessEqual(visible_width(line), 30)
        plain = visible_lines(lines)
        joined = "\n".join(plain)
        self.assertIn("CONSOLE", joined)
        self.assertTrue(any(line.strip() == "11" for line in plain))
        self.assertFalse(any(line.strip() == "0" for line in plain))
        self.assertGreaterEqual(len(page._console_lines()), page._console_rows())

        self.assertEqual(page.active_tab.console_scroll, 0)
        self.assertTrue(page.handle_special_key(app, "page_up"))
        self.assertGreater(page.active_tab.console_scroll, 0)
        scrolled = page.active_tab.console_scroll
        self.assertTrue(page.handle_special_key(app, "page_down"))
        self.assertLess(page.active_tab.console_scroll, scrolled)

    def test_ctrl_s_saves_buffer_and_clears_dirty(self):
        content = "(1 'one def)\n(2 'two def)"
        path = self.write_base(content)
        session = self.make_session(base_path=path)
        app = self.make_app(session)
        page = StudioPage()
        page.load_elements(app=app)
        page.editor.handle_input("x")
        self.assertTrue(page.dirty)
        page.editor.handle_input("\x13")
        self.assertEqual(path.read_text(encoding="utf-8"), page.editor.text())
        self.assertIn("x", page.editor.text())
        self.assertEqual(self.flashes, [("Saved base.aex.", "success")])
        self.assertFalse(page.dirty)
        self.assertFalse(page.editor._dirty)

    def test_ctrl_s_without_path_flashes_notice(self):
        page, app, session = self.open_inline_page()
        page.editor.handle_input("x")
        page.editor.handle_input("\x13")
        self.assertEqual(page.notice, "This buffer has no file path.")
        self.assertEqual(self.flashes, [])
        self.assertTrue(page.dirty)
        plain = visible_lines(page.render_with_cursor()[0])
        self.assertIn("This buffer has no file path.", plain[-1])

    def test_render_fits_narrow_panes(self):
        page, app, session, path = self.open_page(
            "(1 'one def)\n(" + "y" * 60 + " 'long def)\n",
            pane_cols=40,
            window_rows=30,
        )
        page.active_tab.capture = io.StringIO(
            "v" * 70 + "\n" + "p" * 50 + "\n"
        )
        cases = (
            (("editor",), "rows"),
            (("editor", "terminal"), "rows"),
            (("editor", "terminal"), "cols"),
            (("editor", "terminal", "console"), "rows"),
            (("editor", "terminal", "console"), "cols"),
            (("editor", "terminal", "console"), "main_left"),
        )
        for panes, layout in cases:
            page.active_tab.visible_panes = panes
            page.active_tab.layout_preference = layout
            lines, _ = page.render_with_cursor()
            self.assertTrue(lines)
            for line in lines:
                self.assertLessEqual(
                    visible_width(line),
                    40,
                    f"{panes} {layout}: {visible(line)!r}",
                )

        long_line = "z" * 60
        path = self.write_base(long_line)
        session = self.make_session(base_path=path)
        app = self.make_app(session, pane_cols=87, window_rows=30)
        page = StudioPage()
        page.load_elements(app=app)
        page.active_tab.capture = io.StringIO("value\n")
        page.active_tab.visible_panes = ("editor", "terminal")
        page.active_tab.layout_preference = "cols"
        lines = page.render_with_cursor()[0]
        plain = visible_lines(lines)
        for line in lines:
            self.assertLessEqual(visible_width(line), 87)
        split_row = plain[6]
        self.assertEqual(len(split_row), 87)
        self.assertEqual(split_row[:43], "1 " + long_line[:41])
        self.assertNotIn("value", split_row[43:])
        self.assertEqual(page._console_lines(), ["value"])
        page._toggle_console(app)
        lines = page.render_with_cursor()[0]
        for line in lines:
            self.assertLessEqual(visible_width(line), 87)
        joined = "\n".join(visible_lines(lines))
        self.assertIn("value", joined)

    def test_ctrl_v_does_not_alter_pane_view(self):
        page, app, session, path = self.open_page()
        page._toggle_terminal(app)
        page.active_tab.focus_pane = "terminal"
        app.input_focus = False
        before_visible = page.active_tab.visible_panes
        before_layout = page.active_tab.layout_preference
        page.handle_key(app, "\x16")
        page.editor.handle_input("\x16")
        self.assertEqual(page.active_tab.visible_panes, before_visible)
        self.assertEqual(page.active_tab.layout_preference, before_layout)
        self.assertEqual(page.active_tab.focus_pane, "terminal")

    def test_terminal_ctrl_t_toggles_terminal_and_moves_focus(self):
        page, app, session, path = self.open_page()
        page._toggle_terminal(app)
        page.active_tab.focus_pane = "terminal"
        app.input_focus = False
        page.handle_key(app, "\x14")
        self.assertEqual(page.active_tab.visible_panes, ("editor",))
        self.assertEqual(page.active_tab.focus_pane, "editor")
        self.assertTrue(app.input_focus)
        page.handle_key(app, "\x14")
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        self.assertEqual(page.active_tab.focus_pane, "editor")

    def test_on_enter_preserves_tab_layout_and_focus(self):
        page, app, session, path = self.open_page("one\ntwo")
        page.active_tab.visible_panes = ("editor", "terminal")
        page.active_tab.layout_preference = "cols"
        page.active_tab.focus_pane = "terminal"
        app.input_focus = False
        page.on_enter(app)
        self.assertEqual(
            page.active_tab.visible_panes, ("editor", "terminal")
        )
        self.assertEqual(page.active_tab.layout_preference, "cols")
        self.assertEqual(page.active_tab.focus_pane, "terminal")
        self.assertFalse(app.input_focus)
        self.assertEqual(page.hint(app), TERMINAL_HINT)
        page._set_focus(app, "editor")
        self.assertEqual(page.hint(app), EDITOR_HINT)
        self.assertIs(page.handle_enter(app), False)
        _, cursor = page.render_with_cursor(cursor_active=True)
        self.assertIsNotNone(cursor)
        page.editor.handle_input("x")
        self.assertEqual(page.editor.input[0], "xone")
        self.assertTrue(page.dirty)

    def test_special_keys_route_to_focused_surface(self):
        content = "\n".join(f"line {index}" for index in range(1, 50))
        page, app, session, path = self.open_page(
            content, pane_cols=87, window_rows=20
        )
        self.assertTrue(page.handle_special_key(app, "end"))
        self.assertEqual(page.editor.input_index, (0, len("line 1")))
        self.assertTrue(page.handle_special_key(app, "home"))
        self.assertEqual(page.editor.input_index, (0, 0))
        self.assertTrue(page.handle_special_key(app, "delete"))
        self.assertEqual(page.editor.input[0], "ine 1")
        self.assertTrue(page.dirty)

        page.render_with_cursor()
        page.handle_special_key(app, "page_down")
        self.assertGreater(page.active_tab.editor_scroll, 0)
        scrolled = page.active_tab.editor_scroll
        page.handle_special_key(app, "page_up")
        self.assertLess(page.active_tab.editor_scroll, scrolled)

        page.active_tab.capture = io.StringIO(
            "\n".join(f"v-{i}" for i in range(30)) + "\n"
        )
        page.active_tab.focus_pane = "terminal"
        app.input_focus = False
        self.assertEqual(page.active_tab.focus_pane, "terminal")
        editor_before = page.editor.input[:]
        self.assertTrue(page.handle_special_key(app, "page_down"))
        self.assertEqual(page.active_tab.console_scroll, 0)
        self.assertTrue(page.handle_special_key(app, "home"))
        self.assertTrue(page.handle_special_key(app, "end"))
        self.assertTrue(page.handle_special_key(app, "delete"))
        self.assertEqual(page.editor.input, editor_before)

        page._toggle_console(app)
        page._set_focus(app, "console")
        page.render_with_cursor()
        self.assertTrue(page.handle_special_key(app, "page_up"))
        self.assertGreater(page.active_tab.console_scroll, 0)
        scrolled_console = page.active_tab.console_scroll
        self.assertTrue(page.handle_special_key(app, "page_down"))
        self.assertLess(page.active_tab.console_scroll, scrolled_console)


    # -- phase 2: buffers, tabs, and the open overlay ------------------------

    def test_tab_strip_labels_active_and_plus_tab(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        self.write_base("(2 'two def)\n", name="scratch.aex")
        self.open_overlay(page, app)
        self.type_into_overlay(page, app, "scratch")
        self.assertTrue(page.handle_enter(app))
        self.assertEqual(page.active_index, 1)
        page.editor.handle_input("\x02")
        self.assertEqual(page.active_index, 0)
        page.editor.handle_input("x")
        self.assertEqual(
            page.tab_labels(), ["base.aex*", "scratch.aex", "+"]
        )
        lines, _ = page.render_with_cursor()
        plain = visible_lines(lines)
        top, middle, bottom = plain[2], plain[3], plain[4]
        first_cell = " base.aex* "
        self.assertIn(first_cell, middle)
        self.assertIn(" scratch.aex ", middle)
        self.assertIn(" + ", middle)
        self.assertTrue(top.startswith(HALF_BOTTOM * len(first_cell)))
        self.assertTrue(bottom.startswith(HALF_TOP * len(first_cell)))
        self.assertIn(
            f"{STYLES.selection_bold}{first_cell}{RESET}", lines[3]
        )

    def test_ctrl_b_cycles_buffers_preserving_state(self):
        page, app, session, path = self.open_page("alpha\nbeta")
        page.editor.handle_input("x")
        page.handle_vertical("down")
        self.assertEqual(page.editor.input_index, (1, 1))
        self.assertTrue(page.dirty)

        self.open_overlay(page, app)
        self.type_into_overlay(page, app, "scratch")
        self.assertTrue(page.handle_enter(app))
        self.assertEqual(page.active_index, 1)
        self.assertFalse(page.dirty)
        page.editor.handle_input("h")
        page.editor.handle_input("i")
        page.editor.handle_input("\x1b")  # escape via on_control is swallowed
        self.assertEqual(page.editor.input_index, (0, 2))
        self.assertTrue(page.dirty)

        page.editor.handle_input("\x02")
        self.assertEqual(page.active_index, 0)
        self.assertEqual(page.editor.input, ["xalpha", "beta"])
        self.assertEqual(page.editor.input_index, (1, 1))
        self.assertTrue(page.dirty)
        self.assertIs(page.elements[0], page.editor)
        self.assertEqual(page.index, 0)

        page.editor.handle_input("\x02")
        self.assertEqual(page.active_index, 1)
        self.assertEqual(page.editor.input, ["hi"])
        self.assertEqual(page.editor.input_index, (0, 2))
        self.assertTrue(page.dirty)
        self.assertIs(page.elements[0], page.tabs[1].editor)

    def test_plus_opens_overlay_with_envs_list_and_input(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        self.write_base("(2 'two def)\n", name="other.aex")
        self.write_base("(3 'three def)\n", name="scratch.aex")
        self.assertEqual(page.tab_labels()[-1], "+")
        self.open_overlay(page, app)
        lines, _ = page.render_with_cursor()
        plain = visible_lines(lines)
        self.assertTrue(any("path or name…" in line for line in plain))
        for name in ("base.aex", "other.aex", "scratch.aex"):
            self.assertTrue(
                any(line.strip() == name for line in plain[5:]), name
            )
        self.assertEqual(
            page.hint(app),
            "[type] Path or name  [ENTER] Open  [ESC] Cancel",
        )
        self.assertTrue(page.handle_escape(app))
        self.assertIsNone(page.overlay)
        self.assertTrue(app.input_focus)
        page.open_overlay(app)
        self.assertEqual(page.overlay, "open")
        self.assertFalse(app.input_focus)

    def test_enter_on_list_row_opens_that_document(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        other = self.write_base(
            "(2 'two def)\n(3 'three def)\n", name="other.aex"
        )
        self.open_overlay(page, app)
        self.assertTrue(page.handle_vertical("down"))
        raw_lines = page.render_with_cursor()[0]
        other_rows = [
            raw
            for raw, line in zip(raw_lines, visible_lines(raw_lines))
            if line.strip() == "other.aex"
        ]
        self.assertEqual(len(other_rows), 1)
        self.assertIn(STYLES.selection_bold, other_rows[0])

        self.assertTrue(page.handle_enter(app))
        self.assertIsNone(page.overlay)
        self.assertEqual(len(page.tabs), 2)
        self.assertEqual(page.active_index, 1)
        self.assertEqual(page.active_tab.name, "other.aex")
        self.assertEqual(page.active_tab.path, other)
        self.assertEqual(
            page.editor.text(), "(2 'two def)\n(3 'three def)\n"
        )
        self.assertIs(page.elements[0], page.editor)
        self.assertEqual(page.index, 0)
        self.assertTrue(app.input_focus)
        lines, _ = page.render_with_cursor()
        self.assertIn(
            f"{STYLES.selection_bold} other.aex {RESET}", lines[3]
        )

    def test_typed_bare_name_targets_envs_path_created_on_save(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        self.open_overlay(page, app)
        self.type_into_overlay(page, app, "ideas")
        plain = visible_lines(page.render_with_cursor()[0])
        self.assertTrue(any(line.strip() == "ideas" for line in plain))
        self.assertTrue(page.handle_enter(app))
        self.assertIsNone(page.overlay)
        target = self.data_dir / "envs" / "ideas.aex"
        self.assertEqual(len(page.tabs), 2)
        self.assertEqual(page.active_index, 1)
        self.assertEqual(page.active_tab.name, "ideas.aex")
        self.assertEqual(page.active_tab.path, target)
        self.assertFalse(target.exists())
        self.assertEqual(page.editor.text(), "")
        self.assertFalse(page.dirty)

        page.editor.handle_input("i")
        page.editor.handle_input("d")
        self.assertTrue(page.dirty)
        page.editor.handle_input("\x13")
        self.assertTrue(target.exists())
        self.assertEqual(target.read_text(encoding="utf-8"), "id")
        self.assertEqual(page.editor.text(), "id")
        self.assertFalse(page.dirty)
        self.assertIn(("Saved ideas.aex.", "success"), self.flashes)

    def test_typed_bare_name_with_aex_extension_targets_envs_path(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        self.open_overlay(page, app)
        self.type_into_overlay(page, app, "ideas.aex")
        self.assertTrue(page.handle_enter(app))
        self.assertIsNone(page.overlay)
        target = self.data_dir / "envs" / "ideas.aex"
        self.assertEqual(len(page.tabs), 2)
        self.assertEqual(page.active_index, 1)
        self.assertEqual(page.active_tab.name, "ideas.aex")
        self.assertEqual(page.active_tab.path, target)
        self.assertFalse(target.exists())
        self.assertFalse((self.data_dir / "ideas.aex").exists())
        self.assertEqual(page.editor.text(), "")
        self.assertFalse(page.dirty)

    def test_typed_bare_name_prefers_typed_target_over_filtered_row(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        old = self.write_base("(9 'old def)\n", name="notes-old.aex")
        self.open_overlay(page, app)
        self.type_into_overlay(page, app, "notes")
        plain = visible_lines(page.render_with_cursor()[0])
        self.assertTrue(any(line.strip() == "notes-old.aex" for line in plain))
        original_text = page.editor.text()
        self.assertTrue(page.handle_enter(app))
        target = self.data_dir / "envs" / "notes.aex"
        self.assertEqual(len(page.tabs), 2)
        self.assertEqual(page.active_index, 1)
        self.assertEqual(page.active_tab.name, "notes.aex")
        self.assertEqual(page.active_tab.path, target)
        self.assertEqual(page.editor.text(), "")
        self.assertFalse(target.exists())
        self.assertEqual(page.tabs[0].editor.text(), original_text)

        page.editor.handle_input("n")
        page.editor.handle_input("\x13")
        self.assertTrue(target.exists())
        self.assertEqual(target.read_text(encoding="utf-8"), "n")
        self.assertEqual(old.read_text(encoding="utf-8"), "(9 'old def)\n")

    def test_typed_path_opens_or_defers_creation(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        deep = self.data_dir / "envs" / "deep"
        deep.mkdir(parents=True, exist_ok=True)
        existing = deep / "existing.aex"
        existing.write_text("(9 'nine def)", encoding="utf-8")

        self.open_overlay(page, app)
        self.type_into_overlay(page, app, "envs/deep/existing.aex")
        self.assertTrue(page.handle_enter(app))
        self.assertIsNone(page.overlay)
        self.assertEqual(page.active_tab.name, "existing.aex")
        self.assertEqual(page.active_tab.path, existing)
        self.assertEqual(page.editor.text(), "(9 'nine def)")

        self.open_overlay(page, app)
        self.type_into_overlay(page, app, "envs/deep/new/x.aex")
        self.assertTrue(page.handle_enter(app))
        target = self.data_dir / "envs" / "deep" / "new" / "x.aex"
        self.assertEqual(len(page.tabs), 3)
        self.assertEqual(page.active_index, 2)
        self.assertEqual(page.active_tab.name, "x.aex")
        self.assertEqual(page.active_tab.path, target)
        self.assertFalse(target.exists())
        self.assertFalse(target.parent.exists())

        page.editor.handle_input("n")
        page.editor.handle_input("e")
        page.editor.handle_input("w")
        page.editor.handle_input("\x13")
        self.assertTrue(target.exists())
        self.assertEqual(target.read_text(encoding="utf-8"), "new")
        self.assertTrue(target.parent.is_dir())

    def test_overlay_filter_narrows_rows_and_empty_list_message(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        self.write_base("(2 'two def)\n", name="other.aex")
        self.write_base("(3 'three def)\n", name="scratch.aex")
        self.open_overlay(page, app)
        self.type_into_overlay(page, app, "ba")
        plain = visible_lines(page.render_with_cursor()[0])
        self.assertTrue(any(line.strip() == "base.aex" for line in plain))
        self.assertFalse(any("other.aex" in line for line in plain))
        self.assertFalse(any("scratch.aex" in line for line in plain))
        self.assertEqual(
            page.hint(app),
            "[type] Path or name  [ENTER] Open  [ESC] Cancel",
        )

        self.type_into_overlay(page, app, "zzz")
        raw_lines = page.render_with_cursor()[0]
        plain = visible_lines(raw_lines)
        no_match = [
            raw
            for raw, line in zip(raw_lines, plain)
            if line.strip() == "No match."
        ]
        self.assertEqual(len(no_match), 1)
        self.assertIn(STYLES.muted, no_match[0])
        self.assertFalse(any(line.strip() == "base.aex" for line in plain))

    def test_close_dirty_requires_second_press(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        self.open_overlay(page, app)
        self.type_into_overlay(page, app, "scratch")
        self.assertTrue(page.handle_enter(app))
        page.editor.handle_input("x")

        self.open_overlay(page, app)
        self.type_into_overlay(page, app, "notes")
        self.assertTrue(page.handle_enter(app))
        self.assertEqual(len(page.tabs), 3)
        self.assertEqual(page.active_tab.name, "notes.aex")
        self.assertFalse(page.dirty)

        page.editor.handle_input("\x0b")
        self.assertIsNone(page.notice)
        self.assertEqual(len(page.tabs), 2)
        self.assertEqual(page.active_tab.name, "scratch.aex")

        page.editor.handle_input("\x0b")
        self.assertEqual(
            page.notice, "Unsaved changes. Close again to discard."
        )
        self.assertEqual(len(page.tabs), 2)
        self.assertEqual(page.active_tab.name, "scratch.aex")
        plain = visible_lines(page.render_with_cursor()[0])
        self.assertIn(
            "Unsaved changes. Close again to discard.", plain[-1]
        )

        page.editor.handle_input("\x0b")
        self.assertEqual(len(page.tabs), 1)
        self.assertEqual(page.active_tab.name, "base.aex")
        self.assertIsNone(page.notice)
        self.assertFalse(
            (self.data_dir / "envs" / "scratch.aex").exists()
        )

    def test_last_buffer_close_keeps_an_untitled_buffer(self):
        page, app, session, path = self.open_page("one\ntwo")
        self.assertEqual(len(page.tabs), 1)
        page.editor.handle_input("\x0b")
        self.assertIsNone(page.notice)
        self.assertEqual(len(page.tabs), 1)
        self.assertEqual(page.active_index, 0)
        self.assertEqual(page.active_tab.name, "untitled")
        self.assertIsNone(page.active_tab.path)
        self.assertEqual(page.editor.text(), "")
        self.assertFalse(page.dirty)
        self.assertIs(page.elements[0], page.editor)
        self.assertEqual(page.index, 0)
        self.assertFalse(
            (self.data_dir / "envs" / "untitled.aex").exists()
        )

        page.editor.handle_input("z")
        page.editor.handle_input("\x0b")
        self.assertEqual(
            page.notice, "Unsaved changes. Close again to discard."
        )
        self.assertEqual(len(page.tabs), 1)
        page.editor.handle_input("\x0b")
        self.assertEqual(len(page.tabs), 1)
        self.assertEqual(page.active_tab.name, "untitled")
        self.assertEqual(page.editor.text(), "")
        self.assertFalse(page.dirty)

    def test_esc_closes_overlay_without_changes(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        self.write_base("(2 'two def)\n", name="other.aex")
        page.editor.handle_input("q")
        before_buffers = list(page.tabs)
        before_text = page.editor.text()
        before_index = page.active_index
        self.open_overlay(page, app)
        self.type_into_overlay(page, app, "zz")
        self.assertTrue(page.handle_vertical("down"))
        page._toggle_terminal(app)
        page.active_tab.focus_pane = "terminal"
        app.input_focus = False

        self.assertTrue(page.handle_escape(app))
        self.assertIsNone(page.overlay)
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        self.assertEqual(page.active_tab.focus_pane, "terminal")
        self.assertFalse(app.input_focus)
        self.assertEqual(page.tabs, before_buffers)
        self.assertEqual(page.active_index, before_index)
        self.assertEqual(page.editor.text(), before_text)
        self.assertTrue(page.dirty)
        self.assertEqual(self.go_tos, [])

        self.assertTrue(page.handle_escape(app))
        self.assertEqual(page.active_tab.focus_pane, "editor")
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        self.assertTrue(app.input_focus)

    def test_dirty_reflects_editor_mark_saved_without_page_setter(self):
        page, app, session, path = self.open_page("one")
        self.assertIsInstance(page.active_tab, StudioTab)
        self.assertFalse(page.dirty)
        self.assertFalse(page.active_tab.dirty)
        page.editor.handle_input("x")
        self.assertTrue(page.dirty)
        self.assertTrue(page.active_tab.dirty)
        page.editor.mark_saved()
        self.assertFalse(page.dirty)
        self.assertFalse(page.active_tab.dirty)
        with self.assertRaises(AttributeError):
            page.dirty = False

    def test_open_existing_unreadable_file_flashes_and_keeps_buffers(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        self.write_base("(2 'two def)\n", name="broken.aex")
        before = list(page.tabs)
        self.open_overlay(page, app)
        self.type_into_overlay(page, app, "broken")
        real_read_text = Path.read_text

        def read_text(self_path, *args, **kwargs):
            if self_path.name == "broken.aex":
                raise OSError("permission denied")
            return real_read_text(self_path, *args, **kwargs)

        with mock.patch.object(Path, "read_text", read_text):
            self.assertTrue(page.handle_enter(app))
        self.assertEqual(page.tabs, before)
        self.assertEqual(page.active_index, 0)
        self.assertEqual(page.active_tab.name, "base.aex")
        self.assertEqual(page.overlay, "open")
        plain = visible_lines(page.render_with_cursor()[0])
        self.assertTrue(any(line.strip() == "broken" for line in plain))
        errors = [item for item in self.flashes if item[1] == "error"]
        self.assertEqual(len(errors), 1)
        self.assertIn("broken.aex", errors[0][0])
        self.assertFalse(
            any(
                buf.path is not None and buf.path.name == "broken.aex"
                for buf in page.tabs
            )
        )
        with mock.patch.object(Path, "read_text", read_text):
            self.assertFalse(page.open_document(app, "envs/broken.aex"))
        self.assertEqual(page.tabs, before)
        errors = [item for item in self.flashes if item[1] == "error"]
        self.assertEqual(len(errors), 2)
        self.assertIn("broken.aex", errors[1][0])

    def test_overlay_owns_every_key_while_open(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        self.write_base("(2 'two def)\n", name="other.aex")
        self.write_base("(3 'three def)\n", name="scratch.aex")
        text_before = page.editor.text()
        buffers_before = list(page.tabs)
        self.open_overlay(page, app)

        self.assertTrue(page.handle_vertical("down"))
        raw_lines = page.render_with_cursor()[0]
        other_rows = [
            raw
            for raw, line in zip(raw_lines, visible_lines(raw_lines))
            if line.strip() == "other.aex"
        ]
        self.assertEqual(len(other_rows), 1)
        self.assertIn(STYLES.selection_bold, other_rows[0])

        self.type_into_overlay(page, app, "ot")
        plain = visible_lines(page.render_with_cursor()[0])
        self.assertTrue(any(line.strip() == "other.aex" for line in plain))
        self.assertFalse(any(line.strip() == "base.aex" for line in plain))
        self.assertFalse(any("scratch.aex" in line for line in plain))

        for key in ("\x17", "\x13", "\x02", "\x0f", "\x0b"):
            page.handle_key(app, key)
        self.assertEqual(page.overlay, "open")
        self.assertEqual(len(page.tabs), 1)
        self.assertEqual(page.active_index, 0)
        self.assertEqual(self.flashes, [])

        for name in ("home", "end", "delete", "page_up", "page_down"):
            self.assertTrue(page.handle_special_key(app, name))
        self.assertEqual(page.editor.text(), text_before)
        self.assertEqual(page.editor.input_index, (0, 0))
        self.assertEqual(page.active_tab.editor_scroll, 0)

        self.assertTrue(page.handle_vertical("up"))
        self.assertEqual(page.editor.text(), text_before)
        self.assertEqual(page.tabs, buffers_before)
        self.assertEqual(page.active_index, 0)

    def test_on_enter_preserves_buffers(self):
        page, app, session, path = self.open_page("one\ntwo")
        self.open_overlay(page, app)
        self.type_into_overlay(page, app, "scratch")
        self.assertTrue(page.handle_enter(app))
        page.editor.handle_input("s")
        saved = list(page.tabs)
        page.active_tab.visible_panes = ("editor", "terminal")
        page.active_tab.focus_pane = "terminal"
        app.input_focus = False

        page.on_enter(app)
        self.assertEqual(page.tabs, saved)
        self.assertEqual(page.active_index, 1)
        self.assertEqual(page.editor.text(), "s")
        self.assertTrue(page.dirty)
        self.assertEqual(
            page.active_tab.visible_panes, ("editor", "terminal")
        )
        self.assertEqual(page.active_tab.focus_pane, "terminal")
        self.assertFalse(app.input_focus)
        self.assertEqual(
            page.tab_labels(), ["base.aex", "scratch.aex*", "+"]
        )

    def test_run_form_output_fills_console_not_terminal_pane(self):
        page, app, session, path = self.open_page(
            "(1 'one def)\n", pane_cols=87, window_rows=30
        )
        tab_rows = page._tab_row_count()
        body_rows = page._body_rows()
        items = [str(index) for index in range(body_rows + 5)]
        form = "(" + " ".join(f"{item} println" for item in items) + ")"
        self.submit_run_form(page, app, form)
        self.assertTrue(
            self.poll_until(
                page, app, lambda: not page.active_tab.running
            )
        )
        self.assertEqual(page._console_lines(), items)
        terminal = page._terminal_view(80, 5)
        self.assertTrue(
            all(not visible(line).strip() for line in terminal)
        )
        page._toggle_console(app)
        page._set_focus(app, "console")
        lines, _ = page.render_with_cursor()
        plain = visible_lines(lines)
        self.assertEqual(len(lines), 2 + tab_rows + body_rows + 1)
        content_rows = page._console_rows()
        title_index = next(
            index
            for index, line in enumerate(plain)
            if index >= 2 + tab_rows and "CONSOLE" in line
        )
        console_rows = plain[
            title_index + 1 : title_index + 1 + content_rows
        ]
        self.assertEqual(len(console_rows), content_rows)
        self.assertEqual(console_rows[-1].strip(), items[-1])
        first_visible = len(items) - content_rows
        self.assertEqual(
            console_rows[0].strip(), items[first_visible]
        )
        below_header = plain[2:]
        self.assertEqual(
            sum("base.aex" in line for line in below_header), 1
        )
        self.assertTrue(
            any("base.aex" in line for line in below_header[:tab_rows])
        )

    def test_tab_strip_fits_all_views_at_87_and_40(self):
        for cols in (87, 40):
            page, app, session, path = self.open_page(
                "(1 'one def)\n", pane_cols=cols
            )
            self.open_overlay(page, app)
            self.type_into_overlay(page, app, "scratch")
            self.assertTrue(page.handle_enter(app))
            page.editor.handle_input("\x02")
            page.editor.handle_input("x")
            self.assertEqual(
                page.tab_labels(), ["base.aex*", "scratch.aex", "+"]
            )
            for panes, layout in (
                (("editor",), "rows"),
                (("editor", "terminal"), "rows"),
                (("editor", "terminal"), "cols"),
                (("editor", "terminal", "console"), "rows"),
                (("editor", "terminal", "console"), "cols"),
                (("editor", "terminal", "console"), "main_left"),
            ):
                page.active_tab.visible_panes = panes
                page.active_tab.layout_preference = layout
                lines, _ = page.render_with_cursor()
                self.assertTrue(lines)
                for line in lines:
                    self.assertLessEqual(
                        visible_width(line),
                        cols,
                        f"{cols} {panes} {layout}: {visible(line)!r}",
                    )
                strip = visible_lines(lines)[2:5]
                self.assertTrue(
                    any("base.aex*" in line for line in strip),
                    f"{cols} {panes} {layout}: {strip}",
                )
                self.assertTrue(
                    any("scratch.aex" in line for line in strip)
                )
                self.assertTrue(any("+" in line for line in strip))


    # -- promote definition --------------------------------------------------

    def test_ctrl_p_promotes_def_at_cursor(self):
        form_text = "('(n m +) 'calc_sum def)"
        page, app, session, path = self.open_real_page("")
        page.editor.input = [form_text]
        page.editor.input_index = (0, 5)
        page.editor.handle_input("\x10")
        self.assertEqual(
            self.flashes, [("Moved 'calc_sum' to main.", "success")]
        )
        self.assertEqual(
            page._console_lines(), ["Moved 'calc_sum' to main."]
        )
        self.assertEqual(page.editor.text(), form_text)
        self.assertNotIn("calc_sum", session.channel("studio").data)
        self.assertIsNone(session.source_for("studio", "calc_sum"))
        self.assertIn("calc_sum", session.base.data)
        self.assertIn("calc_sum", path.read_text(encoding="utf-8"))

    def test_ctrl_p_refusals_flash_exact_texts(self):
        base_text = "(1 'x def)\n"
        page, app, session, path = self.open_real_page(base_text)
        page.editor.input = ["(2 'x def)"]
        page.editor.input_index = (0, 2)
        page.editor.handle_input("\x10")
        self.assertEqual(
            self.flashes,
            [("Cannot promote 'x': already defined in base.", "error")],
        )
        self.assertEqual(
            page._console_lines(),
            ["Cannot promote 'x': already defined in base."],
        )
        self.assertEqual(path.read_text(encoding="utf-8"), base_text)
        self.assertIn("x", session.channel("studio").data)

        self.flashes.clear()
        page.editor.input = ["(1 'one def)  (2 'two def)"]
        page.editor.input_index = (0, 13)
        with mock.patch.object(session, "promote") as promote:
            page.editor.handle_input("\x10")
        promote.assert_not_called()
        self.assertEqual(page.notice, "Cursor is not on a definition.")
        self.assertEqual(self.flashes, [])

        self.flashes.clear()
        inline_page, inline_app, inline_session, _ = self.open_real_page(
            env_value="(1 'base def)"
        )
        inline_page.editor.input = ["(2 'x def)"]
        inline_page.editor.input_index = (0, 2)
        inline_page.editor.handle_input("\x10")
        self.assertEqual(
            self.flashes,
            [("Cannot promote 'x': base env is not file-backed.", "error")],
        )
        self.assertEqual(
            inline_page._console_lines(),
            ["Cannot promote 'x': base env is not file-backed."],
        )
        self.assertIn("x", inline_session.channel("studio").data)
        self.assertEqual(inline_page.editor.text(), "(2 'x def)")

    # -- routed delete hook: overlay filter backspace -------------------------

    def test_overlay_backspace_edits_filter_and_refilters(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        self.write_base("(2 'two def)\n", name="runner.aex")
        self.write_base("(3 'three def)\n", name="run.aex")
        self.open_overlay(page, app)
        self.type_into_overlay(page, app, "runn")
        plain = visible_lines(page.render_with_cursor()[0])
        self.assertTrue(any(line.strip() == "runner.aex" for line in plain))
        self.assertFalse(any(line.strip() == "run.aex" for line in plain))
        self.assertFalse(any(line.strip() == "base.aex" for line in plain))
        self.assertFalse(any("No match." in line for line in plain))

        self.assertTrue(page.handle_delete(app))
        self.assertEqual(page._open_filter, "run")
        self.assertEqual(page.overlay, "open")
        plain = visible_lines(page.render_with_cursor()[0])
        self.assertTrue(any(line.strip() == "runner.aex" for line in plain))
        self.assertTrue(any(line.strip() == "run.aex" for line in plain))
        self.assertFalse(any(line.strip() == "base.aex" for line in plain))
        self.assertFalse(any("No match." in line for line in plain))

        page.close_overlay(app)
        page.open_overlay(app)
        self.assertTrue(page.handle_delete(app))
        self.assertEqual(page._open_filter, "")
        self.assertEqual(page.overlay, "open")


    # -- phase 2: command palette -------------------------------------------

    PALETTE_COMMANDS = (
        "Open document",
        "New buffer",
        "Save",
        "Run",
        "Toggle editor",
        "Toggle terminal",
        "Toggle console",
        "Cycle layout",
        "Promote definition",
        "Close buffer",
    )
    PALETTE_HINT = (
        "[type] Filter  [↑↓] Move  [ENTER] Run  [ESC] Close"
    )

    def test_ctrl_k_opens_palette_with_builtin_commands(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        editor_before = page.editor.text()
        self.open_palette(page, app)
        raw = page.render_with_cursor()[0]
        plain = visible_lines(raw)
        joined = "\n".join(plain)
        positions = [
            joined.index(name) for name in self.PALETTE_COMMANDS
        ]
        self.assertEqual(positions, sorted(positions))
        self.assertNotIn("Eval definition", joined)
        self.assertEqual(page.hint(app), self.PALETTE_HINT)
        self.assertEqual(page._palette_filter, "")
        self.assertEqual(page._palette_index, 0)
        self.assertEqual(page.editor.text(), editor_before)
        self.assertEqual(page.editor.input_index, (0, 0))

    def test_palette_toggle_and_layout_commands_apply_state(self):
        page, app, session, path = self.open_page("one\ntwo")
        self.open_palette(page, app)
        joined = "\n".join(visible_lines(page.render_with_cursor()[0]))
        self.assertNotIn("Cycle view", joined)
        for name in (
            "Toggle editor",
            "Toggle terminal",
            "Toggle console",
            "Cycle layout",
        ):
            self.assertIn(name, joined)
        self.type_into_palette(page, app, "terminal")
        self.assertEqual(
            [name for name, _ in page._filtered_palette_commands()],
            ["Toggle terminal"],
        )
        self.assertTrue(page.handle_enter(app))
        self.assertIsNone(page.overlay)
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        self.assertEqual(page.active_tab.focus_pane, "editor")
        self.assertTrue(app.input_focus)

        self.open_palette(page, app)
        self.type_into_palette(page, app, "layout")
        self.assertTrue(page.handle_enter(app))
        self.assertEqual(page.active_tab.layout_preference, "cols")
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))

        self.open_palette(page, app)
        self.type_into_palette(page, app, "console")
        self.assertTrue(page.handle_enter(app))
        self.assertEqual(
            page.active_tab.visible_panes, ("editor", "terminal", "console")
        )
        self.assertEqual(page.active_tab.layout_preference, "cols")

    def test_typing_filters_live(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        self.open_palette(page, app)
        self.type_into_palette(page, app, "run")
        joined = "\n".join(visible_lines(page.render_with_cursor()[0]))
        self.assertEqual(page._palette_filter, "run")
        self.assertIn("Run", joined)
        for name in self.PALETTE_COMMANDS:
            if name != "Run":
                self.assertNotIn(name, joined)

        self.assertTrue(page.handle_escape(app))
        self.assertEqual(page.overlay, None)
        self.assertTrue(app.input_focus)
        self.open_palette(page, app)
        self.type_into_palette(page, app, "RUN")
        joined = "\n".join(visible_lines(page.render_with_cursor()[0]))
        self.assertEqual(page._palette_filter, "RUN")
        self.assertIn("Run", joined)
        for name in self.PALETTE_COMMANDS:
            if name != "Run":
                self.assertNotIn(name, joined)

    def test_arrows_move_selection_wraps(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        editor_before = page.editor.text()
        self.open_palette(page, app)
        self.assertEqual(page._palette_index, 0)
        raw = page.render_with_cursor()[0]
        self.assertEqual(
            sum(
                1
                for line in raw
                if f"{STYLES.selection_bold}  Open document" in line
            ),
            1,
        )

        self.assertTrue(page.handle_vertical("down"))
        self.assertEqual(page._palette_index, 2)
        raw = page.render_with_cursor()[0]
        self.assertTrue(
            any(
                f"{STYLES.selection_bold}  Save" in line
                for line in raw
            )
        )
        self.assertTrue(
            any(
                f"{STYLES.selection_muted}  Run" in line
                for line in raw
            )
        )

        self.assertTrue(page.handle_vertical("up"))
        self.assertEqual(page._palette_index, 0)
        raw = page.render_with_cursor()[0]
        self.assertTrue(
            any(
                f"{STYLES.selection_bold}  Open document" in line
                for line in raw
            )
        )
        self.assertTrue(page.handle_vertical("up"))
        self.assertEqual(page._palette_index, 8)
        raw = page.render_with_cursor()[0]
        self.assertTrue(
            any(
                f"{STYLES.selection_bold}  Promote definition" in line
                for line in raw
            )
        )
        self.assertTrue(
            any(
                f"{STYLES.selection_muted}  Close buffer" in line
                for line in raw
            )
        )
        self.assertTrue(page.handle_vertical("down"))
        self.assertEqual(page._palette_index, 0)
        self.assertEqual(page.editor.text(), editor_before)
        self.assertEqual(page.editor.input_index, (0, 0))

    def test_palette_vertical_move_in_single_column_steps_rows(self):
        page, app, session, path = self.open_page(
            "(1 'one def)\n", pane_cols=50
        )
        self.open_palette(page, app)
        self.assertEqual(page.overlay, "palette")
        self.assertTrue(page.handle_vertical("down"))
        self.assertEqual(page._palette_index, 1)
        self.assertTrue(page.handle_vertical("down"))
        self.assertEqual(page._palette_index, 2)
        self.assertTrue(page.handle_vertical("up"))
        self.assertEqual(page._palette_index, 1)

    def test_enter_runs_selected_command_and_closes(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        self.open_palette(page, app)
        self.type_into_palette(page, app, "save")
        seen = []

        def save_spy(target):
            seen.append((target, page.overlay))

        with mock.patch.object(
            page, "_save_buffer", side_effect=save_spy
        ):
            self.assertTrue(page.handle_enter(app))
        self.assertEqual(seen, [(app, None)])
        self.assertIsNone(page.overlay)
        self.assertTrue(app.input_focus)
        self.assertEqual(page._palette_filter, "")

    def test_esc_closes_palette_first_on_the_ladder(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        page._toggle_terminal(app)
        page.active_tab.focus_pane = "terminal"
        page.open_palette(app)
        app.input_focus = False
        self.assertTrue(page.handle_escape(app))
        self.assertIsNone(page.overlay)
        self.assertEqual(page.active_tab.focus_pane, "terminal")
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        self.assertFalse(app.input_focus)
        self.assertEqual(self.go_tos, [])

        self.assertTrue(page.handle_escape(app))
        self.assertEqual(page.active_tab.focus_pane, "editor")
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        self.assertTrue(app.input_focus)

    def test_palette_swallows_unmatched_keys(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        self.open_palette(page, app)
        text_before = page.editor.text()
        buffers_before = list(page.tabs)
        for key in (
            "\x17",
            "\x13",
            "\x05",
            "\x12",
            "\x02",
            "\x0f",
            "\x16",
            "\x14",
            "\x04",
            "\x0e",
            "\x0c",
            "\x0b",
            "\t",
        ):
            page.handle_key(app, key)
        self.assertEqual(page.overlay, "palette")
        self.assertEqual(page._palette_filter, "")
        self.assertEqual(page.editor.text(), text_before)
        self.assertEqual(page.tabs, buffers_before)
        self.assertEqual(page.active_index, 0)
        self.assertEqual(session.run_calls, [])
        self.assertEqual(session.evaluate_calls, [])
        self.assertEqual(self.flashes, [])
        self.assertIsNone(page.notice)

        for name in ("home", "end", "delete", "page_up", "page_down"):
            self.assertTrue(page.handle_special_key(app, name))
        self.assertEqual(page.overlay, "palette")
        self.assertEqual(page.editor.text(), text_before)
        self.assertEqual(page.editor.input_index, (0, 0))
        self.assertEqual(page.active_tab.editor_scroll, 0)
        self.assertEqual(page.active_tab.console_scroll, 0)

    def test_palette_single_column_when_narrow(self):
        for cols, expected_rows in ((87, 5), (50, 10)):
            page, app, session, path = self.open_page(
                "(1 'one def)\n", pane_cols=cols
            )
            self.open_palette(page, app)
            lines = page.render_with_cursor()[0]
            for line in lines:
                self.assertLessEqual(
                    visible_width(line),
                    cols,
                    f"{cols}: {visible(line)!r}",
                )
            plain = visible_lines(lines)
            command_rows = [
                line
                for line in plain
                if any(name in line for name in self.PALETTE_COMMANDS)
            ]
            self.assertEqual(len(command_rows), expected_rows, f"{cols}")
            if cols == 87:
                self.assertIn("Open document", command_rows[0])
                self.assertIn("New buffer", command_rows[0])
                self.assertIn("Close buffer", command_rows[-1])
            else:
                for row, name in zip(command_rows, self.PALETTE_COMMANDS):
                    self.assertIn(name, row)
                    self.assertEqual(
                        sum(
                            1
                            for other in self.PALETTE_COMMANDS
                            if other in row
                        ),
                        1,
                    )
            joined = "\n".join(command_rows)
            positions = [
                joined.index(name) for name in self.PALETTE_COMMANDS
            ]
            self.assertEqual(positions, sorted(positions))

    def test_new_buffer_command_opens_overlay_fresh(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        self.write_base("(2 'two def)\n", name="other.aex")
        self.open_palette(page, app)
        self.type_into_palette(page, app, "new")
        self.assertTrue(page.handle_enter(app))
        self.assertEqual(page.overlay, "open")
        self.assertEqual(page._open_filter, "")
        self.assertEqual(page._open_index, 0)
        self.assertEqual(page._open_scroll, 0)
        self.assertFalse(app.input_focus)
        plain = visible_lines(page.render_with_cursor()[0])
        self.assertTrue(any("path or name…" in line for line in plain))
        self.assertTrue(any(line.strip() == "other.aex" for line in plain))
        self.assertFalse(
            any("Open document" in line for line in plain)
        )
        self.assertEqual(
            page.hint(app),
            "[type] Path or name  [ENTER] Open  [ESC] Cancel",
        )

    def test_palette_close_dirty_requires_second_invocation(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        page.editor.handle_input("x")
        self.assertTrue(page.dirty)
        self.open_palette(page, app)
        self.type_into_palette(page, app, "close")
        self.assertTrue(page.handle_enter(app))
        self.assertEqual(
            page.notice, "Unsaved changes. Close again to discard."
        )
        self.assertIsNone(page.overlay)
        self.assertTrue(app.input_focus)
        self.assertTrue(page.dirty)
        self.assertEqual(page.active_tab.name, "base.aex")

        self.open_palette(page, app)
        self.type_into_palette(page, app, "close")
        self.assertTrue(page.handle_enter(app))
        self.assertIsNone(page.overlay)
        self.assertFalse(page.dirty)
        self.assertEqual(page.active_tab.name, "untitled")
        self.assertEqual(page.editor.text(), "")

    def test_palette_backspace_edits_filter_and_refilters(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        self.open_palette(page, app)
        self.type_into_palette(page, app, "runx")
        raw = page.render_with_cursor()[0]
        plain = visible_lines(raw)
        self.assertFalse(
            any("Run" in line for line in plain)
        )
        no_match = [
            line for line in raw if "No match." in visible(line)
        ]
        self.assertEqual(len(no_match), 1)
        self.assertIn(STYLES.muted, no_match[0])

        self.assertTrue(page.handle_delete(app))
        self.assertEqual(page._palette_filter, "run")
        self.assertEqual(page.overlay, "palette")
        plain = visible_lines(page.render_with_cursor()[0])
        self.assertTrue(any("Run" in line for line in plain))
        for name in self.PALETTE_COMMANDS:
            if name != "Run":
                self.assertFalse(
                    any(name in line for line in plain), name
                )

    def test_palette_empty_matches_show_no_match_and_enter_does_nothing(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        self.open_palette(page, app)
        self.type_into_palette(page, app, "zzz")
        raw = page.render_with_cursor()[0]
        plain = visible_lines(raw)
        no_match = [
            line for line in raw if "No match." in visible(line)
        ]
        self.assertEqual(len(no_match), 1)
        self.assertIn(STYLES.muted, no_match[0])
        for name in self.PALETTE_COMMANDS:
            self.assertFalse(
                any(name in line for line in plain), name
            )
        self.assertTrue(page.handle_enter(app))
        self.assertEqual(page.overlay, "palette")
        self.assertEqual(page._palette_filter, "zzz")
        self.assertEqual(page.editor.text(), "(1 'one def)\n")
        self.assertEqual(session.run_calls, [])
        self.assertEqual(self.flashes, [])

    def test_palette_commands_reuse_existing_flows(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        cases = (
            ("open", "Open document", "open_overlay"),
            ("new", "New buffer", "open_overlay"),
            ("save", "Save", "_save_buffer"),
            ("run", "Run", "open_run_overlay"),
            ("editor", "Toggle editor", "_toggle_editor"),
            ("terminal", "Toggle terminal", "_toggle_terminal"),
            ("console", "Toggle console", "_toggle_console"),
            ("layout", "Cycle layout", "_cycle_layout"),
            ("promote", "Promote definition", "_promote_definition"),
            ("close", "Close buffer", "close_buffer"),
        )
        for typed, label, target in cases:
            self.open_palette(page, app)
            self.type_into_palette(page, app, typed)
            filtered = page._filtered_palette_commands()
            self.assertEqual(
                [name for name, _ in filtered], [label], typed
            )
            with mock.patch.object(page, target) as spy:
                self.assertTrue(page.handle_enter(app))
            spy.assert_called_once_with(app)
            self.assertIsNone(page.overlay)
            self.assertTrue(app.input_focus)

    def test_palette_save_close_and_open_reuse_real_flows(self):
        page, app, session, path = self.open_page("(1 'one def)\n")
        self.write_base("(2 'two def)\n", name="other.aex")
        page.editor.handle_input("x")
        self.assertTrue(page.dirty)
        self.open_palette(page, app)
        self.type_into_palette(page, app, "save")
        self.assertTrue(page.handle_enter(app))
        self.assertFalse(page.dirty)
        self.assertEqual(
            path.read_text(encoding="utf-8"), "x(1 'one def)\n"
        )
        self.assertEqual(
            self.flashes, [("Saved base.aex.", "success")]
        )
        self.assertEqual(page.active_tab.focus_pane, "editor")
        self.assertTrue(app.input_focus)

        self.open_palette(page, app)
        self.type_into_palette(page, app, "open")
        self.assertTrue(page.handle_enter(app))
        self.assertEqual(page.overlay, "open")
        self.assertEqual(page._open_filter, "")
        self.assertFalse(app.input_focus)
        self.type_into_overlay(page, app, "other")
        self.assertTrue(page.handle_enter(app))
        self.assertEqual(page.active_tab.name, "other.aex")
        self.assertTrue(app.input_focus)

        self.open_palette(page, app)
        self.type_into_palette(page, app, "close")
        self.assertTrue(page.handle_enter(app))
        self.assertIsNone(page.overlay)
        self.assertEqual(len(page.tabs), 1)
        self.assertEqual(page.active_tab.name, "base.aex")
        self.assertEqual(page.active_tab.focus_pane, "editor")
        self.assertTrue(app.input_focus)

    def test_palette_run_reuses_real_flow(self):
        content = "(1 'one def)\n(2 'two def)\n"
        page, app, session, path = self.open_page(content)
        self.open_palette(page, app)
        self.type_into_palette(page, app, "run")
        self.assertTrue(page.handle_enter(app))
        self.assertEqual(page.overlay, "run")
        self.assertEqual(page._run_form, "")
        plain = visible_lines(page.render_with_cursor()[0])
        self.assertIn("Enter eval expression ...", "\n".join(plain))
        self.type_run_form(page, app, "(1 println)")
        self.assertTrue(page.handle_enter(app))
        self.assertIsNone(page.overlay)
        self.assertEqual(session.run_calls, [])
        self.assertEqual(len(session.create_calls), 1)
        self.assertEqual(page.active_tab.focus_pane, "terminal")
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        self.assertFalse(app.input_focus)
        self.assertTrue(page.active_tab.running)
        self.assertEqual(
            page.hint(app),
            "[CTRL+E/R/T] Panes  [CTRL+L] Layout  [ESC] Editor",
        )
        self.assertTrue(
            self.poll_until(
                page, app, lambda: "1\n" in page.active_tab.capture.getvalue()
            )
        )


class StudioAppFocusIntegrationTests(unittest.TestCase):
    BASE_TEXT = "(1 'one def)\n(2 'two def)\n"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        self.node = SimpleNamespace(logger=mock.Mock())
        for target, kwargs in (
            (
                "modes.tui.model.start_latest_block_hash_poller",
                {"return_value": mock.Mock()},
            ),
            (
                "modes.tui.model.start_transaction_tracker",
                {"return_value": (mock.Mock(), mock.Mock())},
            ),
            ("modes.tui.model.App._run_cli_startup_actions", {}),
        ):
            patcher = mock.patch(target, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)

    def make_app(self):
        configs = {
            "cli": {"latest_block_hash_poll_interval": 10.0},
            "node": {},
        }
        return App(data_dir=self.data_dir, configs=configs, node=self.node)

    def open_studio(self):
        app = self.make_app()
        (self.data_dir / "envs" / "base.aex").write_text(
            self.BASE_TEXT, encoding="utf-8"
        )
        app.go_to("studio", previous="menu")
        build_frame(app, 100, 30)
        return app, app.pages["studio"]

    def send(self, app, key):
        app.handle_char(key)
        return build_frame(app, 100, 30)

    def rail_round_trip_to_studio(self, app):
        app.toggle_focus()
        self.assertEqual(app.focus_region, "rail")
        build_frame(app, 100, 30)
        app.rail_index = rail_index_for_view("studio")
        app.handle_enter()
        self.assertEqual(app.focus_region, "main")
        return build_frame(app, 100, 30)

    def test_terminal_focus_survives_rail_activation_round_trip(self):
        app, page = self.open_studio()
        self.assertTrue(app.input_focus)
        self.send(app, "\x17")
        self.assertEqual(page.overlay, "run")
        for key in "(1 println)":
            page.handle_key(app, key)
        app.handle_enter()
        build_frame(app, 100, 30)
        self.assertEqual(page.active_tab.focus_pane, "terminal")
        self.assertFalse(app.input_focus)
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        page.editor.input_index = (0, 3)
        before = page.editor.text()
        capture_before = page.active_tab.capture
        self.assertIsNotNone(capture_before)
        for _ in range(100):
            page.poll(app, time.monotonic())
            if "1\n" in capture_before.getvalue():
                break
            time.sleep(0.005)
        self.assertEqual(capture_before.getvalue(), "1\n")

        frame = self.rail_round_trip_to_studio(app)
        self.assertEqual(page.active_tab.focus_pane, "terminal")
        self.assertFalse(app.input_focus)
        self.assertIsNone(frame.cursor)

        self.send(app, "x")
        self.send(app, "\x13")
        app.handle_enter()
        build_frame(app, 100, 30)
        app.handle_delete()
        build_frame(app, 100, 30)
        self.assertEqual(page.editor.text(), before)
        self.assertEqual(page.editor.input_index, (0, 3))
        self.assertIs(page.active_tab.capture, capture_before)
        self.assertEqual(capture_before.getvalue(), "1\n")
        self.assertIsNone(page.overlay)
        self.assertIsNone(app.flash_message)
        self.assertIsNone(page.notice)
        self.assertEqual(page.active_tab.focus_pane, "terminal")

        app.handle_return()
        frame = build_frame(app, 100, 30)
        self.assertEqual(page.active_tab.focus_pane, "editor")
        self.assertTrue(app.input_focus)
        self.assertIsNotNone(frame.cursor)
        page.editor.input_index = (0, 0)
        self.send(app, "z")
        self.assertTrue(page.editor.input[0].startswith("z(1 "))

    def test_palette_focus_survives_rail_activation_round_trip(self):
        app, page = self.open_studio()
        self.send(app, "\x0f")
        self.assertEqual(page.overlay, "palette")
        self.assertFalse(app.input_focus)
        before = page.editor.text()
        editor_input_before = list(page.editor.input)

        self.rail_round_trip_to_studio(app)
        self.assertEqual(page.overlay, "palette")
        self.assertFalse(app.input_focus)
        for key in "savex":
            self.send(app, key)
        self.assertEqual(page._palette_filter, "savex")
        self.assertEqual(page.editor.input, editor_input_before)
        app.handle_delete()
        build_frame(app, 100, 30)
        self.assertEqual(page._palette_filter, "save")
        self.assertEqual(page.editor.input, editor_input_before)

        app.handle_enter()
        build_frame(app, 100, 30)
        self.assertIsNone(page.overlay)
        self.assertEqual(page.active_tab.focus_pane, "editor")
        self.assertTrue(app.input_focus)
        self.assertEqual(page.editor.text(), before)
        self.assertEqual(app.flash_message, "Saved base.aex.")

    def test_open_overlay_focus_survives_rail_activation_round_trip(self):
        app, page = self.open_studio()
        self.send(app, "\x0f")
        self.assertEqual(page.overlay, "palette")
        self.assertFalse(app.input_focus)
        for key in "open":
            self.send(app, key)
        app.handle_enter()
        build_frame(app, 100, 30)
        self.assertEqual(page.overlay, "open")
        self.assertFalse(app.input_focus)
        editor_input_before = list(page.editor.input)

        self.rail_round_trip_to_studio(app)
        self.assertEqual(page.overlay, "open")
        self.assertFalse(app.input_focus)
        for key in "notes":
            self.send(app, key)
        self.assertEqual(page._open_filter, "notes")
        self.assertEqual(page.editor.input, editor_input_before)

        app.handle_enter()
        build_frame(app, 100, 30)
        self.assertIsNone(page.overlay)
        target = self.data_dir / "envs" / "notes.aex"
        self.assertEqual(page.active_tab.path, target)
        self.assertEqual(page.active_tab.name, "notes.aex")
        self.assertEqual(page.editor.text(), "")
        self.assertEqual(page.tabs[0].editor.input, editor_input_before)
        self.assertTrue(app.input_focus)

    def test_plain_tab_round_trip_restores_editor_focus_and_cursor(self):
        app, page = self.open_studio()
        page.editor.input_index = (0, 0)
        before = list(page.editor.input)
        app.toggle_focus()
        build_frame(app, 100, 30)
        self.assertEqual(app.focus_region, "rail")
        self.assertFalse(app.input_focus)
        self.assertEqual(page.active_tab.focus_pane, "editor")
        app.toggle_focus()
        self.assertEqual(app.focus_region, "main")
        frame = build_frame(app, 100, 30)
        self.assertTrue(app.input_focus)
        self.assertIsNotNone(frame.cursor)

        self.send(app, "a")
        self.assertEqual(page.editor.input[0], "a" + before[0])
        self.assertTrue(page.dirty)
        line_count = len(page.editor.input)
        app.handle_enter()
        build_frame(app, 100, 30)
        self.assertEqual(len(page.editor.input), line_count + 1)
        page.editor.input = ["ab"]
        page.editor.input_index = (0, 1)
        app.handle_delete()
        build_frame(app, 100, 30)
        self.assertEqual(page.editor.input[0], "b")


if __name__ == "__main__":
    unittest.main()
