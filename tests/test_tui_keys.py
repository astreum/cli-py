import io
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.keys import MAX_SEQUENCE, parse_key
from modes.tui.model import KeyboardInput


class ParseKeyTests(unittest.TestCase):
    def test_plain_character(self):
        self.assertEqual(parse_key("a"), (("char", "a"), 1))
        self.assertEqual(parse_key("ab"), (("char", "a"), 1))

    def test_arrow(self):
        self.assertEqual(parse_key("\x1b[A"), (("special", "A"), 3))

    def test_shift_tab(self):
        self.assertEqual(parse_key("\x1b[Z"), (("special", "Z"), 3))

    def test_parameterized_sequence_keeps_parameters(self):
        self.assertEqual(parse_key("\x1b[1;5A"), (("special", "1;5A"), 6))
        self.assertEqual(parse_key("\x1b[9;5u"), (("special", "9;5u"), 6))

    def test_incomplete_sequences_return_none(self):
        self.assertIsNone(parse_key(""))
        self.assertIsNone(parse_key("\x1b"))
        self.assertIsNone(parse_key("\x1b["))
        self.assertIsNone(parse_key("\x1b[1;5"))

    def test_escape_without_bracket_is_a_character(self):
        self.assertEqual(parse_key("\x1bx"), (("char", "\x1b"), 1))

    def test_malformed_csi_recovers_the_escape(self):
        self.assertEqual(parse_key("\x1b[\x01abc"), (("char", "\x1b"), 1))


class ReadEventTests(unittest.TestCase):
    def read(self, data):
        keyboard = KeyboardInput()
        keyboard._is_windows = False
        keyboard._fd = 0
        fake = io.StringIO(data)
        with mock.patch("modes.tui.model.sys.stdin", fake), \
             mock.patch("modes.tui.model.select.select",
                        side_effect=lambda *a, **k: ([True], [], [])):
            if not hasattr(keyboard, "_pending"):
                keyboard._pending = ""
            return keyboard.read_event()

    def test_shift_tab_event(self):
        self.assertEqual(self.read("\x1b[Z"), ("special", "Z"))

    def test_tab_event(self):
        self.assertEqual(self.read("\t"), ("char", "\t"))

    def test_lone_escape_event(self):
        keyboard = KeyboardInput()
        keyboard._is_windows = False
        keyboard._fd = 0
        keyboard._pending = "\x1b"
        with mock.patch("modes.tui.model.select.select", return_value=([], [], [])):
            self.assertEqual(keyboard.read_event(), ("char", "\x1b"))

    def test_burst_keeps_the_following_character(self):
        keyboard = KeyboardInput()
        keyboard._is_windows = False
        keyboard._fd = 0
        fake = io.StringIO("\x1b[Ab")
        with mock.patch("modes.tui.model.sys.stdin", fake), \
             mock.patch("modes.tui.model.select.select",
                        side_effect=lambda *a, **k: ([True], [], [])):
            self.assertEqual(keyboard.read_event(), ("special", "A"))
            self.assertEqual(keyboard.read_event(), ("char", "b"))

    def test_runaway_sequence_hits_the_cap(self):
        keyboard = KeyboardInput()
        keyboard._is_windows = False
        keyboard._fd = 0
        fake = io.StringIO("\x1b[" + "0" * 20)
        with mock.patch("modes.tui.model.sys.stdin", fake), \
             mock.patch("modes.tui.model.select.select",
                        side_effect=lambda *a, **k: ([True], [], [])):
            self.assertEqual(keyboard.read_event(), ("char", "\x1b"))
            self.assertEqual(len(keyboard._pending), MAX_SEQUENCE - 1)


if __name__ == "__main__":
    unittest.main()
