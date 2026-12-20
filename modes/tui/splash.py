"""Start and stop title screens for the TUI.

Both screens draw a full bare frame: the complete ASTREUM + CLI banner and
the credits, centered on black, with no rail and no hint bar.
"""

from __future__ import annotations

import os
import sys
import time
from typing import Callable, List, Optional

from .banner import HEADER_LINES
from .frame import visible_width
from .render import FALLBACK_SIZE
from .styles import RESET, STYLES, Styles

SPLASH_SECONDS = 2.0
STOP_SECONDS = 2.0
COPYRIGHT = "\u00a9 2026 Astreum"
AUTHOR = "Main author: Roy R. O. Okello"
STOP_NOTICE = "* node stopped *"
BANNER_WIDTH = max(len(line) for line in HEADER_LINES)
BANNER_HEIGHT = len(HEADER_LINES)
POLL_SECONDS = 0.02

Builder = Callable[[int, int], Optional[List[str]]]


def _banner(styles: Styles) -> List[str]:
    return [
        f"{styles.heading}{line}{RESET}" if line else "" for line in HEADER_LINES
    ]


def _center(block: List[str], cols: int, rows: int) -> Optional[List[str]]:
    if cols < BANNER_WIDTH or rows < len(block):
        return None
    top = max(0, (rows - len(block)) // 2)
    frame: List[str] = [" " * cols] * top
    for line in block:
        width = visible_width(line)
        if width > cols:
            frame.append(line[:cols])
            continue
        left = max(0, (cols - width) // 2)
        right = cols - left - width
        frame.append(" " * left + line + " " * right)
    frame.extend([" " * cols] * (rows - len(frame)))
    return frame


def build_splash_lines(
    cols: int, rows: int, styles: Styles = STYLES
) -> Optional[List[str]]:
    """Return the start screen rows, or None when the terminal is too small."""
    block = _banner(styles)
    block.extend(
        [
            "",
            f"{styles.muted}{COPYRIGHT}{RESET}",
            f"{styles.text}{AUTHOR}{RESET}",
        ]
    )
    return _center(block, cols, rows)


def build_stop_lines(
    cols: int, rows: int, styles: Styles = STYLES
) -> Optional[List[str]]:
    """Return the stop screen rows, or None when the terminal is too small."""
    block = _banner(styles)
    block.extend(
        [
            "",
            f"{styles.text_bold}{STOP_NOTICE}{RESET}",
            "",
            f"{styles.muted}{COPYRIGHT}{RESET}",
            f"{styles.text}{AUTHOR}{RESET}",
        ]
    )
    return _center(block, cols, rows)


def _show(
    builder: Builder,
    seconds: float,
    *,
    sleep: Optional[Callable[[float], None]] = None,
    keyboard=None,
) -> None:
    sleep = time.sleep if sleep is None else sleep
    stream = sys.stdout
    if not stream.isatty():
        return
    try:
        cols, rows = os.get_terminal_size()
    except OSError:
        cols, rows = FALLBACK_SIZE
    if cols <= 0 or rows <= 0:
        cols, rows = FALLBACK_SIZE
    lines = builder(cols, rows)
    if lines is None:
        return
    stream.write("\x1b[2J\x1b[H" + "\n".join(lines))
    stream.flush()
    if keyboard is None:
        sleep(seconds)
        return
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if keyboard.read_event() is not None:
            break
        sleep(POLL_SECONDS)


def show_start_screen(keyboard=None, sleep=None) -> None:
    """Show the start screen for ~2 s (any key skips), when on a TTY."""
    _show(
        build_splash_lines,
        SPLASH_SECONDS,
        sleep=sleep,
        keyboard=keyboard,
    )


def show_stop_screen(sleep=None) -> None:
    """Show the stop screen for ~2 s, when on a TTY."""
    _show(build_stop_lines, STOP_SECONDS, sleep=sleep)
