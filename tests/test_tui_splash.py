import io
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.banner import HEADER_LINES
from modes.tui.splash import (
    AUTHOR,
    COPYRIGHT,
    SPLASH_SECONDS,
    STOP_NOTICE,
    STOP_SECONDS,
    build_splash_lines,
    build_stop_lines,
    show_start_screen,
    show_stop_screen,
)


def visible(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


class FakeTTY(io.StringIO):
    def isatty(self):
        return True


class SplashLinesTests(unittest.TestCase):
    def assert_full_frame(self, lines, cols, rows):
        self.assertIsNotNone(lines)
        self.assertEqual(len(lines), rows)
        for line in lines:
            self.assertEqual(len(visible(line)), cols)

    def test_start_page_shows_full_banner_and_credits(self):
        lines = build_splash_lines(80, 24)
        self.assert_full_frame(lines, 80, 24)
        text = visible("\n".join(lines))
        for banner_line in HEADER_LINES:
            if banner_line:
                self.assertIn(banner_line, text)
        self.assertIn(COPYRIGHT, text)
        self.assertIn("Main author: Roy R. O. Okello", text)
        # vertically centered: the block is 16 rows, so 4 blank rows precede it
        self.assertEqual(visible(lines[0]).strip(), "")

    def test_start_page_centers_credits(self):
        lines = build_splash_lines(80, 24)
        copyright_line = next(
            line for line in lines if COPYRIGHT in visible(line)
        )
        stripped = visible(copyright_line)
        left = len(stripped) - len(stripped.lstrip(" "))
        self.assertEqual(left, (80 - len(COPYRIGHT)) // 2)

    def test_start_page_skips_when_terminal_too_small(self):
        self.assertIsNone(build_splash_lines(60, 24))
        self.assertIsNone(build_splash_lines(80, 12))

    def test_start_page_keeps_the_full_banner_at_exactly_banner_width(self):
        lines = build_splash_lines(67, 24)
        self.assert_full_frame(lines, 67, 24)
        text = visible("\n".join(lines))
        for banner_line in HEADER_LINES:
            if banner_line:
                self.assertIn(banner_line, text)

    def test_stop_page_shows_notice_and_credits(self):
        lines = build_stop_lines(80, 24)
        self.assert_full_frame(lines, 80, 24)
        text = visible("\n".join(lines))
        self.assertIn(STOP_NOTICE, text)
        self.assertIn(COPYRIGHT, text)
        self.assertIn(AUTHOR, text)
        for banner_line in HEADER_LINES:
            if banner_line:
                self.assertIn(banner_line, text)

    def test_durations_are_two_seconds(self):
        self.assertEqual(SPLASH_SECONDS, 2.0)
        self.assertEqual(STOP_SECONDS, 2.0)


class SplashShowTests(unittest.TestCase):
    def test_non_tty_skips_without_sleeping(self):
        stream = io.StringIO()
        sleep = mock.Mock()
        with mock.patch("sys.stdout", stream):
            show_start_screen(sleep=sleep)
            show_stop_screen(sleep=sleep)
        self.assertEqual(stream.getvalue(), "")
        sleep.assert_not_called()

    def test_start_screen_writes_frame_and_sleeps(self):
        stream = FakeTTY()
        sleep = mock.Mock()
        with mock.patch("sys.stdout", stream), mock.patch(
            "modes.tui.splash.os.get_terminal_size",
            return_value=os.terminal_size((80, 24)),
        ):
            show_start_screen(sleep=sleep)
        out = stream.getvalue()
        self.assertTrue(out.startswith("\x1b[2J\x1b[H"))
        self.assertIn("\n".join(build_splash_lines(80, 24)), out)
        sleep.assert_called_once_with(2.0)

    def test_stop_screen_writes_notice(self):
        stream = FakeTTY()
        sleep = mock.Mock()
        with mock.patch("sys.stdout", stream), mock.patch(
            "modes.tui.splash.os.get_terminal_size",
            return_value=os.terminal_size((80, 24)),
        ):
            show_stop_screen(sleep=sleep)
        out = visible(stream.getvalue())
        self.assertIn(STOP_NOTICE, out)
        self.assertIn(COPYRIGHT, out)
        sleep.assert_called_once_with(2.0)

    def test_keyboard_press_skips_the_start_wait(self):
        stream = FakeTTY()
        sleep = mock.Mock()
        keyboard = mock.Mock()
        keyboard.read_event.return_value = ("char", "x")
        with mock.patch("sys.stdout", stream), mock.patch(
            "modes.tui.splash.os.get_terminal_size",
            return_value=os.terminal_size((80, 24)),
        ):
            show_start_screen(keyboard=keyboard, sleep=sleep)
        sleep.assert_not_called()

    def test_tiny_tty_writes_nothing(self):
        stream = FakeTTY()
        sleep = mock.Mock()
        with mock.patch("sys.stdout", stream), mock.patch(
            "modes.tui.splash.os.get_terminal_size",
            return_value=os.terminal_size((60, 24)),
        ):
            show_start_screen(sleep=sleep)
        self.assertEqual(stream.getvalue(), "")
        sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
