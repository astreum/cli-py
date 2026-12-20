import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from astreum.expression import int_
from modes.tui.frame import visible_width
from modes.tui.pages.terminal import (
    ReplInput,
    TerminalPage,
    TranscriptEntry,
    build_transcript_lines,
)
from modes.tui.styles import STYLES
from utils.session import EvalOutcome, create_session

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def visible(text):
    return ANSI_RE.sub("", text)


class FakeSession:
    def __init__(self, evaluate=None, base_name="base.aex", env_bytes=None):
        self.base_name = base_name
        self.channel_data = {}
        self.evaluate = evaluate or mock.Mock(return_value=EvalOutcome())
        if env_bytes is None:
            env_bytes = bytes.fromhex("9f3c2a8e" + "00" * 28)
        self._env_hash = env_bytes

    def env_hash(self):
        return self._env_hash

    def channel(self, name):
        return SimpleNamespace(data=self.channel_data)


def make_app(session, pane_cols=80, window_rows=24, input_focus=True):
    return SimpleNamespace(
        pane_cols=pane_cols,
        window_rows=window_rows,
        session=session,
        input_focus=input_focus,
        flash=mock.Mock(),
    )


class ReplInputTests(unittest.TestCase):
    def setUp(self):
        self.submits = 0
        self.clears = 0
        self.prompt = ReplInput(
            on_submit=self._submit,
            on_clear=self._clear,
        )

    def _submit(self):
        self.submits += 1

    def _clear(self):
        self.clears += 1

    def test_enter_calls_submit_without_newline(self):
        self.prompt.handle_input_enter()
        self.assertEqual(self.submits, 1)
        self.assertEqual(self.prompt.input, [""])

    def test_printable_inserts_at_cursor_and_moves_cursor(self):
        self.prompt.input = ["ac"]
        self.prompt.input_index = (0, 1)
        self.prompt.handle_input("b")
        self.assertEqual(self.prompt.input, ["abc"])
        self.assertEqual(self.prompt.input_index, (0, 2))

    def test_control_chars_ignored_and_ctrl_l_calls_clear_only(self):
        self.prompt.input = ["xy"]
        self.prompt.input_index = (0, 1)
        self.prompt.handle_input("\x01")
        self.assertEqual(self.prompt.input, ["xy"])
        self.assertEqual(self.prompt.input_index, (0, 1))
        self.assertEqual(self.clears, 0)
        self.prompt.handle_input("\x0c")
        self.assertEqual(self.clears, 1)
        self.assertEqual(self.prompt.input, ["xy"])
        self.assertEqual(self.prompt.input_index, (0, 1))

    def test_backspace_and_left_right_cursor(self):
        self.prompt.input = ["abc"]
        self.prompt.input_index = (0, 2)
        self.prompt.handle_input_delete()
        self.assertEqual(self.prompt.input, ["ac"])
        self.assertEqual(self.prompt.input_index, (0, 1))
        self.prompt.input = ["ab"]
        self.prompt.input_index = (0, 2)
        self.assertTrue(self.prompt.navigate_input("left"))
        self.assertEqual(self.prompt.input_index, (0, 1))
        self.assertTrue(self.prompt.navigate_input("right"))
        self.assertEqual(self.prompt.input_index, (0, 2))
        self.assertFalse(self.prompt.navigate_input("right"))

    def test_history_collapses_consecutive_duplicates_and_caps_at_100(self):
        self.prompt.push_history("a")
        self.prompt.push_history("a")
        self.prompt.push_history("b")
        self.assertEqual(self.prompt.history, ["b", "a"])
        prompt = ReplInput(lambda: None, lambda: None)
        for index in range(101):
            prompt.push_history(f"e{index}")
        self.assertEqual(len(prompt.history), 100)
        self.assertEqual(prompt.history[0], "e100")
        self.assertEqual(prompt.history[-1], "e1")

    def test_up_down_recall_history_and_return_to_empty(self):
        self.prompt.push_history("first")
        self.prompt.push_history("second")
        self.assertTrue(self.prompt.navigate_input("up"))
        self.assertEqual(self.prompt.input, ["second"])
        self.assertEqual(self.prompt.input_index, (0, 6))
        self.assertTrue(self.prompt.navigate_input("up"))
        self.assertEqual(self.prompt.input, ["first"])
        self.assertEqual(self.prompt.input_index, (0, 5))
        self.assertFalse(self.prompt.navigate_input("up"))
        self.assertEqual(self.prompt.input, ["first"])
        self.assertTrue(self.prompt.navigate_input("down"))
        self.assertEqual(self.prompt.input, ["second"])
        self.assertTrue(self.prompt.navigate_input("down"))
        self.assertEqual(self.prompt.input, [""])
        self.assertEqual(self.prompt.input_index, (0, 0))


class TerminalPageTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)

    def real_session(self, content=""):
        if content:
            envs = self.data_dir / "envs"
            envs.mkdir(parents=True, exist_ok=True)
            (envs / "base.aex").write_text(content, encoding="utf-8")
        return create_session(
            self.data_dir, {"cli": {}, "node": {}}, node=None
        )

    def make_page(self, session, pane_cols=80, window_rows=24, input_focus=True):
        page = TerminalPage()
        app = make_app(
            session,
            pane_cols=pane_cols,
            window_rows=window_rows,
            input_focus=input_focus,
        )
        page.load_elements(app=app)
        return page, app

    def test_header_meta_and_empty_state(self):
        session = self.real_session()
        session.channel("terminal").data["x"] = int_(1)
        page, app = self.make_page(session)
        lines, _ = page.render_with_cursor()
        env_hex = session.env_hash().hex()[:8]
        self.assertIn("TERMINAL", lines[0])
        self.assertIn("base base.aex", lines[0])
        self.assertIn(f"env 0x{env_hex}", lines[0])
        self.assertIn("terminal 1 defs", lines[0])
        self.assertIn(STYLES.muted, lines[2])
        self.assertIn("Type an expression and press Enter.", lines[2])
        self.assertIn(STYLES.muted, lines[3])
        self.assertIn(
            "Definitions stay in the terminal layer; move them to main from Environment.",
            lines[3],
        )
        self.assertEqual(visible_width(lines[1]), 80)
        self.assertEqual(visible_width(lines[-2]), 80)
        self.assertEqual(visible(lines[-1]), "  > ")

    def test_submit_evaluates_appends_entries_clears_and_records_history(self):
        session = FakeSession(
            evaluate=mock.Mock(return_value=EvalOutcome(items=(int_(3),)))
        )
        page, app = self.make_page(session, input_focus=False)
        page.prompt.input = ["(1 2 +)"]
        page.prompt.input_index = (0, 9)
        page._submit()
        session.evaluate.assert_called_once_with("terminal", "(1 2 +)")
        self.assertEqual(
            page.entries,
            [
                TranscriptEntry("input", "(1 2 +)"),
                TranscriptEntry("output", "3"),
            ],
        )
        self.assertEqual(page.prompt.input, [""])
        self.assertEqual(page.prompt.input_index, (0, 0))
        self.assertEqual(page.prompt.history[0], "(1 2 +)")
        self.assertTrue(app.input_focus)
        rendered = page.render()
        self.assertTrue(any("  > (1 2 +)" in visible(line) for line in rendered))
        self.assertTrue(any("  3" in visible(line) for line in rendered))

    def test_blank_submit_does_nothing(self):
        session = FakeSession()
        page, app = self.make_page(session)
        page.prompt.input = ["   "]
        page._submit()
        session.evaluate.assert_not_called()
        self.assertEqual(page.entries, [])
        self.assertEqual(page.prompt.input, ["   "])

    def test_error_submit_renders_error_entry(self):
        session = FakeSession(
            evaluate=mock.Mock(return_value=EvalOutcome(error="expected ')'"))
        )
        page, app = self.make_page(session)
        page.prompt.input = ["(1"]
        page._submit()
        self.assertEqual(
            page.entries,
            [
                TranscriptEntry("input", "(1"),
                TranscriptEntry("error", "expected ')'"),
            ],
        )
        rendered = page.render()
        error_lines = [line for line in rendered if "error:" in visible(line)]
        self.assertEqual(len(error_lines), 1)
        self.assertIn("  error: expected ')'", visible(error_lines[0]))
        self.assertIn(STYLES.error, error_lines[0])

    def test_transcript_wraps_at_width_with_two_space_continuation(self):
        entries = [
            TranscriptEntry("input", "x" * 50),
            TranscriptEntry("output", "y" * 50),
        ]
        helper = build_transcript_lines(entries, 20)
        self.assertTrue(helper)
        for line in helper:
            self.assertLessEqual(visible_width(line), 20)
        self.assertTrue(any(visible(line).startswith("  ") for line in helper[1:]))
        joined = "".join(visible(line).lstrip(" ").lstrip(">") for line in helper)
        self.assertEqual(joined.count("x"), 50)
        self.assertEqual(joined.count("y"), 50)
        self.assertIn("  ", visible(helper[1]))

        session = FakeSession()
        page, app = self.make_page(session, pane_cols=20)
        page.entries = entries
        rendered = page.render()
        self.assertEqual(rendered[2 : 2 + len(helper)], helper)

    def test_scroll_pins_to_bottom_and_up_down_clamps(self):
        session = FakeSession(
            evaluate=mock.Mock(return_value=EvalOutcome())
        )
        page, app = self.make_page(session, pane_cols=40, window_rows=10)
        self.assertEqual(page._viewport_rows, 3)
        page.entries = [
            TranscriptEntry("output", f"line{index}") for index in range(20)
        ]
        lines = page.render()
        self.assertIn("line19", visible(lines[4]))
        self.assertTrue(page.handle_vertical("up"))
        lines = page.render()
        self.assertIn("line16", visible(lines[2]))
        for _ in range(100):
            page.handle_vertical("up")
        self.assertEqual(page._scroll_offset, 0)
        for _ in range(100):
            page.handle_vertical("down")
        self.assertEqual(page._scroll_offset, 17)
        page.prompt.input = ["(9)"]
        page._submit()
        self.assertIsNone(page._scroll_offset)
        self.assertTrue(
            any("  > (9)" in visible(line) for line in page.render())
        )
        self.assertLessEqual(page._scroll_offset or 0, 17)

    def test_ctrl_l_clears_transcript_not_prompt_or_session(self):
        session = self.real_session("(1 'one def)\n")
        page, app = self.make_page(session)
        page.entries = [TranscriptEntry("output", "hi")]
        page._scroll_offset = 5
        page.prompt.input = ["abc"]
        page.prompt.input_index = (0, 3)
        before_base = dict(session.base.data)
        before_channel = dict(session.channel("terminal").data)
        page.prompt.handle_input("\x0c")
        self.assertEqual(page.entries, [])
        self.assertIsNone(page._scroll_offset)
        self.assertEqual(page.prompt.input, ["abc"])
        self.assertEqual(page.prompt.input_index, (0, 3))
        self.assertEqual(session.base.data, before_base)
        self.assertEqual(session.channel("terminal").data, before_channel)

    def test_prompt_cursor_position_while_editing(self):
        session = FakeSession()
        page, app = self.make_page(session, window_rows=24)
        self.assertEqual(page._viewport_rows, 17)
        page.prompt.input = ["abc"]
        page.prompt.input_index = (0, 1)
        _, cursor = page.render_with_cursor(cursor_active=True)
        self.assertEqual(cursor, (20, 5))

    def test_header_def_count_refreshes_after_submission(self):
        def evaluate(channel, text):
            session.channel_data["x"] = int_(1)
            return EvalOutcome()

        session = FakeSession(evaluate=evaluate)
        page, app = self.make_page(session)
        self.assertIn("terminal 0 defs", page.render()[0])
        page.prompt.input = ["(1 'x def)"]
        page._submit()
        self.assertIn("terminal 1 defs", page.render()[0])

    def test_on_enter_accepts_app_and_refreshes_counts(self):
        session = FakeSession()
        page, app = self.make_page(session)
        self.assertIn("terminal 0 defs", page.render()[0])
        session.channel_data["x"] = int_(1)
        page.on_enter(app)
        self.assertIn("terminal 1 defs", page.render()[0])

    def test_hints_editing_and_not_editing(self):
        page = TerminalPage()
        self.assertTrue(TerminalPage.auto_focus_input)
        self.assertEqual(
            page.hint(SimpleNamespace(input_focus=True)),
            "[ENTER] Run  [↑/↓] History  [CTRL+L] Clear  [TAB] Focus",
        )
        self.assertEqual(
            page.hint(SimpleNamespace(input_focus=False)),
            "[ENTER] Edit  [↑/↓] Scroll  [ESC] Back  [TAB] Focus",
        )


if __name__ == "__main__":
    unittest.main()
