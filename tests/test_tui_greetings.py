import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.greetings import (
    UI_STATE_FILE_NAME,
    WELCOME_HOME,
    GreetingRotator,
    consume_first_boot,
    greeting_pool,
)


class FakeClock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now

    def set(self, now):
        self.now = now


class GreetingPoolTests(unittest.TestCase):
    def test_periods_and_boundaries(self):
        self.assertEqual(greeting_pool(0), ("Hi", "Hi, Night Owl"))
        self.assertEqual(greeting_pool(2), ("Hi", "Hi, Night Owl"))
        self.assertEqual(greeting_pool(3), ("Hello", "Good Morning Early Bird"))
        self.assertEqual(greeting_pool(5), ("Hello", "Good Morning Early Bird"))
        self.assertEqual(greeting_pool(6), ("Hello", "Good Morning"))
        self.assertEqual(greeting_pool(11), ("Hello", "Good Morning"))
        self.assertEqual(greeting_pool(12), ("Hi", "Good Afternoon"))
        self.assertEqual(greeting_pool(16), ("Hi", "Good Afternoon"))
        self.assertEqual(greeting_pool(17), ("Hi", "Good Evening"))
        self.assertEqual(greeting_pool(23), ("Hi", "Good Evening"))

    def test_invalid_hour_is_rejected(self):
        with self.assertRaises(ValueError):
            greeting_pool(24)
        with self.assertRaises(ValueError):
            greeting_pool(-1)


class GreetingRotatorTests(unittest.TestCase):
    def test_rotates_on_returns_within_morning_period(self):
        clock = FakeClock(datetime(2026, 12, 19, 9, 0, 0))
        rotator = GreetingRotator(clock=clock)
        self.assertEqual(rotator.on_enter(), "Hello")
        self.assertEqual(rotator.on_enter(), "Good Morning")
        self.assertEqual(rotator.on_enter(), "Hello")

    def test_night_owl_interleaves_with_hi(self):
        clock = FakeClock(datetime(2026, 12, 19, 1, 0, 0))
        rotator = GreetingRotator(clock=clock)
        self.assertEqual(rotator.on_enter(), "Hi")
        self.assertEqual(rotator.on_enter(), "Hi, Night Owl")

    def test_early_bird_interleaves_with_hello(self):
        clock = FakeClock(datetime(2026, 12, 19, 4, 0, 0))
        rotator = GreetingRotator(clock=clock)
        self.assertEqual(rotator.on_enter(), "Hello")
        self.assertEqual(rotator.on_enter(), "Good Morning Early Bird")

    def test_period_change_starts_the_new_pool(self):
        clock = FakeClock(datetime(2026, 12, 19, 11, 59, 59))
        rotator = GreetingRotator(clock=clock)
        self.assertEqual(rotator.on_enter(), "Hello")
        clock.set(datetime(2026, 12, 19, 12, 0, 1))
        self.assertEqual(rotator.on_enter(), "Hi")
        self.assertEqual(rotator.on_enter(), "Good Afternoon")

    def test_first_boot_shows_welcome_home_once(self):
        clock = FakeClock(datetime(2026, 12, 19, 9, 0, 0))
        rotator = GreetingRotator(clock=clock)
        rotator.set_first_boot(True)
        self.assertEqual(rotator.on_enter(), WELCOME_HOME)
        self.assertEqual(rotator.on_enter(), "Hello")
        self.assertEqual(rotator.on_enter(), "Good Morning")
        self.assertEqual(rotator.on_enter(), "Hello")

    def test_first_boot_does_not_repeat_after_period_change(self):
        clock = FakeClock(datetime(2026, 12, 19, 11, 59, 59))
        rotator = GreetingRotator(clock=clock)
        rotator.set_first_boot(True)
        self.assertEqual(rotator.on_enter(), WELCOME_HOME)
        clock.set(datetime(2026, 12, 19, 12, 0, 1))
        self.assertEqual(rotator.on_enter(), "Hi")


class FirstBootStateTests(unittest.TestCase):
    def test_first_call_consumes_and_creates_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            self.assertTrue(consume_first_boot(data_dir))
            self.assertTrue((data_dir / UI_STATE_FILE_NAME).exists())
            self.assertFalse(consume_first_boot(data_dir))

    def test_missing_data_dir_is_not_first_boot(self):
        self.assertFalse(consume_first_boot(None))

    def test_unwritable_state_does_not_raise(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp)
            (data_dir / UI_STATE_FILE_NAME).mkdir()
            self.assertFalse(consume_first_boot(data_dir))


if __name__ == "__main__":
    unittest.main()
