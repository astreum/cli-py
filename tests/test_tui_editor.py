import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.editor import EditorElement
from modes.tui.styles import RESET, STYLES


def visible(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


class EditorElementTests(unittest.TestCase):
    def test_control_chars_forward_or_swallow_never_insert(self):
        seen = []
        editor = EditorElement(
            label="Editor",
            input=["abc"],
            input_index=(0, 1),
            on_control=seen.append,
        )
        editor.handle_input("\x05")
        self.assertEqual(seen, ["\x05"])
        self.assertEqual(editor.input, ["abc"])
        self.assertEqual(editor.input_index, (0, 1))

        editor.handle_input("\x7f")
        self.assertEqual(seen, ["\x05", "\x7f"])
        self.assertEqual(editor.input, ["abc"])

        silent = EditorElement(label="Editor", input=["abc"], input_index=(0, 1))
        silent.handle_input("\x00")
        self.assertEqual(silent.input, ["abc"])
        self.assertEqual(silent.input_index, (0, 1))

    def test_printable_inserts_and_fires_dirty_once(self):
        dirty_calls = []
        editor = EditorElement(
            label="Editor",
            input=[""],
            on_dirty=lambda: dirty_calls.append(True),
        )
        editor.handle_input("a")
        editor.handle_input("b")
        self.assertEqual(editor.input, ["ab"])
        self.assertEqual(editor.input_index, (0, 2))
        self.assertEqual(len(dirty_calls), 1)

        editor.mark_saved()
        editor.handle_input("c")
        self.assertEqual(editor.input, ["abc"])
        self.assertEqual(len(dirty_calls), 2)

    def test_home_end_move_within_line(self):
        editor = EditorElement(
            label="Editor",
            input=["first", "second"],
            input_index=(1, 5),
        )
        editor.home()
        self.assertEqual(editor.input_index, (1, 0))
        editor.end()
        self.assertEqual(editor.input_index, (1, len("second")))

    def test_delete_forward_deletes_char_then_joins_lines(self):
        editor = EditorElement(
            label="Editor",
            input=["abcd"],
            input_index=(0, 1),
        )
        editor.delete_forward()
        self.assertEqual(editor.input, ["acd"])
        self.assertEqual(editor.input_index, (0, 1))

        joiner = EditorElement(
            label="Editor",
            input=["ab", "cd"],
            input_index=(0, 2),
        )
        joiner.delete_forward()
        self.assertEqual(joiner.input, ["abcd"])
        self.assertEqual(joiner.input_index, (0, 2))

        joiner.input_index = (0, len("abcd"))
        joiner.delete_forward()
        self.assertEqual(joiner.input, ["abcd"])
        self.assertEqual(joiner.input_index, (0, len("abcd")))

    def test_enter_backspace_and_delete_forward_fire_dirty_once(self):
        enter_calls = []
        enter_editor = EditorElement(
            label="Editor",
            input=["ab"],
            input_index=(0, 1),
            on_dirty=lambda: enter_calls.append(True),
        )
        enter_editor.handle_input_enter()
        self.assertEqual(enter_editor.input, ["a", "b"])
        self.assertEqual(enter_editor.input_index, (1, 0))
        self.assertEqual(len(enter_calls), 1)
        enter_editor.handle_input_enter()
        self.assertEqual(len(enter_calls), 1)
        enter_editor.mark_saved()
        enter_editor.handle_input_enter()
        self.assertEqual(len(enter_calls), 2)

        delete_calls = []
        delete_editor = EditorElement(
            label="Editor",
            input=["ab", "cd"],
            input_index=(1, 1),
            on_dirty=lambda: delete_calls.append(True),
        )
        delete_editor.handle_input_delete()
        self.assertEqual(delete_editor.input, ["ab", "d"])
        self.assertEqual(delete_editor.input_index, (1, 0))
        self.assertEqual(len(delete_calls), 1)
        delete_editor.handle_input_delete()
        self.assertEqual(delete_editor.input, ["abd"])
        self.assertEqual(delete_editor.input_index, (0, 2))
        self.assertEqual(len(delete_calls), 1)
        delete_editor.mark_saved()
        delete_editor.handle_input_delete()
        self.assertEqual(delete_editor.input, ["ad"])
        self.assertEqual(len(delete_calls), 2)

        noop_calls = []
        noop_editor = EditorElement(
            label="Editor",
            input=["abc"],
            input_index=(0, 0),
            on_dirty=lambda: noop_calls.append(True),
        )
        noop_editor.handle_input_delete()
        self.assertEqual(noop_editor.input, ["abc"])
        self.assertEqual(noop_calls, [])

        forward_calls = []
        forward_editor = EditorElement(
            label="Editor",
            input=["abcd"],
            input_index=(0, 1),
            on_dirty=lambda: forward_calls.append(True),
        )
        forward_editor.delete_forward()
        self.assertEqual(forward_editor.input, ["acd"])
        self.assertEqual(len(forward_calls), 1)
        forward_editor.delete_forward()
        self.assertEqual(forward_editor.input, ["ad"])
        self.assertEqual(len(forward_calls), 1)
        forward_editor.mark_saved()
        forward_editor.delete_forward()
        self.assertEqual(forward_editor.input, ["a"])
        self.assertEqual(len(forward_calls), 2)
        forward_editor.mark_saved()
        forward_editor.input_index = (0, 1)
        forward_editor.delete_forward()
        self.assertEqual(forward_editor.input, ["a"])
        self.assertEqual(len(forward_calls), 2)

    def test_render_lines_gutter_matches_line_count(self):
        lines = [f"line {index + 1}" for index in range(120)]
        editor = EditorElement(label="Editor", input=lines)
        rendered = editor.render_lines(30)
        self.assertEqual(len(rendered), 120)
        self.assertEqual(visible(rendered[0]), "  1 line 1")
        self.assertEqual(visible(rendered[11]), " 12 line 12")
        self.assertEqual(visible(rendered[119]), "120 line 120")
        self.assertIn(STYLES.muted, rendered[0])
        self.assertTrue(rendered[0].endswith(RESET))

    def test_long_line_horizontal_window_keeps_cursor_visible(self):
        line = "".join(chr(ord("a") + (index % 26)) for index in range(100))
        editor = EditorElement(
            label="Editor",
            input=[line],
            input_index=(0, 90),
        )
        rendered = editor.render_lines(30)
        self.assertEqual(len(rendered), 1)
        shown = visible(rendered[0])
        self.assertLessEqual(len(shown), 30)
        self.assertEqual(shown, "1 " + line[63:91])
        self.assertIn(line[88:91], shown)
        row, column = editor.cursor_position(30)
        self.assertEqual(row, 0)
        self.assertLessEqual(column, 29)

    def test_cursor_position_accounts_for_gutter_and_window(self):
        editor = EditorElement(
            label="Editor",
            input=["x" * 100],
            input_index=(0, 40),
        )
        self.assertEqual(editor.cursor_position(30), (0, 30 - 1))

    def test_text_round_trips_lines(self):
        text = "first line\nsecond line\n"
        editor = EditorElement(label="Editor", input=text.split("\n"))
        self.assertEqual(editor.text(), text)


if __name__ == "__main__":
    unittest.main()
