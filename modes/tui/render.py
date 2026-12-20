import os
import sys
from typing import List, Optional, Tuple

from .styles import RESET, STYLES

CURSOR_STYLE = "\x1b[47m\x1b[30m"
CURSOR_RESET = RESET

FLASH_STYLES = {
    "info": "text",
    "success": "success",
    "error": "error",
    "busy": "busy",
}
FLASH_RESET = RESET

FALLBACK_SIZE = (128, 64)


def _flash_style(level: str) -> str:
    token = FLASH_STYLES[level]
    return getattr(STYLES, token) if token else ""


def build_flash_line(text: Optional[str], level: str, width: int) -> str:
    """Return the flash line, color codes included, in at most `width` characters."""
    if not text:
        return ""
    text = text.replace("\n", " ")
    suffix = "\u2026" if level == "busy" else ""
    style = _flash_style(level)
    overhead = len(style) + len(FLASH_RESET)
    if not style or width - overhead < 1:
        return f"{text}{suffix}"[:width]
    room = width - overhead - len(suffix)
    return f"{style}{text[:room]}{suffix}{FLASH_RESET}"


def scroll_to_span(offset: int, rows: int, start: int, end: int) -> int:
    """Return the line offset that keeps lines start..end inside the window."""
    # Imported here because frame imports build_flash_line from this module.
    from .frame import scroll_to_span as _impl

    return _impl(offset, rows, start, end)


def apply_cursor_overlay(line: str, col: int, width: int) -> str:
    """Style the visible character at column ``col``, ignoring ANSI codes."""
    # Imported here because frame imports build_flash_line from this module.
    from .frame import ANSI_RE

    if col < 0 or col >= width:
        return line

    out: List[str] = []
    active_style: List[str] = []
    visible = 0

    def remember(sequence: str) -> None:
        if sequence in ("\x1b[0m", "\x1b[m"):
            active_style.clear()
        else:
            active_style.append(sequence)

    index = 0
    length = len(line)

    while index < length and visible < col:
        match = ANSI_RE.match(line, index)
        if match is not None:
            sequence = match.group()
            out.append(sequence)
            remember(sequence)
            index = match.end()
        else:
            out.append(line[index])
            visible += 1
            index += 1

    if visible < col:
        out.append(" " * (col - visible))

    # Keep escape codes that sit at the cursor column ahead of the styling.
    while index < length:
        match = ANSI_RE.match(line, index)
        if match is None:
            break
        sequence = match.group()
        out.append(sequence)
        remember(sequence)
        index = match.end()

    char = line[index] if index < length else " "
    out.append(f"{STYLES.cursor}{char}{CURSOR_RESET}")
    if index + 1 < length:
        out.extend(active_style)
        out.append(line[index + 1:])
    return "".join(out)


def draw(app: "App"):
    """Write each frame line as is, padding by visible width only."""
    # Imported here because frame imports build_flash_line from this module.
    from .frame import visible_width

    rows: List[str] = []

    cursor: Optional[Tuple[int, int]] = getattr(app, "cursor_position", None)
    width = app.window_cols

    for line_idx in range(app.window_rows):
        if line_idx < len(app.lines):
            line = app.lines[line_idx]
        else:
            line = ""

        if cursor is not None and line_idx == cursor[0]:
            line = apply_cursor_overlay(line, cursor[1], width)

        padding = width - visible_width(line)
        if padding > 0:
            line += " " * padding

        rows.append(line)

    sys.stdout.write("\033[H" + "\n".join(rows))
    sys.stdout.flush()

def render_app(app) -> None:
    """Build and draw the frame for the current terminal size."""
    # Imported here because frame imports build_flash_line from this module.
    from .frame import build_frame

    try:
        cols, rows = os.get_terminal_size()
    except OSError:
        cols, rows = FALLBACK_SIZE
    if cols <= 0 or rows <= 0:
        cols, rows = FALLBACK_SIZE
    if getattr(app, "_last_size", None) != (cols, rows):
        app._last_size = (cols, rows)
        sys.stdout.write("\x1b[2J")
    frame = build_frame(app, cols, rows)
    app.lines = frame.lines
    app.cursor_position = frame.cursor
    draw(app=app)
