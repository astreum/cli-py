"""Time-of-day greetings for the Home heading.

Each period of the day owns a pool of complete greetings.  The heading
interleaves between them when the user returns to Home from another page,
so it stays still while Home remains on screen.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Callable, Optional, Tuple

WELCOME_HOME = "Welcome Home"
UI_STATE_FILE_NAME = "ui_state.json"


def greeting_pool(hour: int) -> Tuple[str, ...]:
    """Return the greetings interleaved for the given local hour."""
    if not 0 <= hour <= 23:
        raise ValueError(f"hour must be 0-23, got {hour}")
    if hour < 3:
        return ("Hi", "Hi, Night Owl")
    if hour < 6:
        return ("Hello", "Good Morning Early Bird")
    if hour < 12:
        return ("Hello", "Good Morning")
    if hour < 17:
        return ("Hi", "Good Afternoon")
    return ("Hi", "Good Evening")


def consume_first_boot(data_dir: Optional[Path]) -> bool:
    """Return True once on the first TUI run, then mark the state file."""
    if data_dir is None:
        return False
    path = Path(data_dir) / UI_STATE_FILE_NAME
    try:
        if path.exists():
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}\n", encoding="utf-8")
    except OSError:
        return False
    return True


class GreetingRotator:
    """Pick a greeting for the current period on each return to Home."""

    def __init__(self, clock: Optional[Callable[[], datetime]] = None) -> None:
        self._clock = clock or datetime.now
        self._pool: Tuple[str, ...] = ()
        self._index = 0
        self._started = False
        self._first_boot = False

    def set_first_boot(self, first_boot: bool) -> None:
        self._first_boot = bool(first_boot)

    def on_enter(self) -> str:
        """Return the greeting for a visit to Home and move to the next."""
        now = self._clock()
        pool = greeting_pool(now.hour)
        if not self._started:
            self._started = True
            self._pool = pool
            if self._first_boot:
                self._index = -1
                return WELCOME_HOME
            self._index = 0
            return pool[0]
        if pool != self._pool:
            self._pool = pool
            self._index = 0
            return pool[0]
        self._index = (self._index + 1) % len(pool)
        return pool[self._index]
