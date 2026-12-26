import os
import sys
from typing import List, Optional, Tuple

from .styles import RESET, STYLES

CURSOR_STYLE = "\x1b[47m\x1b[30m"
CURSOR_RESET = RESET
TERMINAL_RESET = "\x1b[0m"

FLASH_STYLES = {
    "info": "text",
    "success": "success",
    "error": "error",
    "busy": "busy",
}
FLASH_RESET = RESET

FALLBACK_SIZE = (128, 64)

DEFAULT_CELL_STYLE = (None, None, False)


def _sanitize_cell_char(char: str) -> str:
    if not isinstance(char, str) or char == "":
        return " "
    value = char[0]
    code = ord(value)
    if code < 0x20 or code == 0x7F:
        return " "
    return value


def _style_sequence(style) -> str:
    fg, bg, bold = style
    parts = [TERMINAL_RESET]
    if bold:
        parts.append("\x1b[1m")
    if fg is not None:
        parts.append(f"\x1b[38;2;{fg[0]};{fg[1]};{fg[2]}m")
    if bg is not None:
        parts.append(f"\x1b[48;2;{bg[0]};{bg[1]};{bg[2]}m")
    return "".join(parts)


def encode_terminal_row(cells, width: int) -> str:
    """Encode terminal cells as one visible row of SGR text at `width`."""
    if width <= 0:
        return ""
    out: List[str] = []
    current = DEFAULT_CELL_STYLE
    saw_style = False
    for index in range(width):
        if index < len(cells):
            cell = cells[index]
            char = _sanitize_cell_char(getattr(cell, "char", " "))
            fg = getattr(cell, "fg", None)
            bg = getattr(cell, "bg", None)
            bold = bool(getattr(cell, "bold", False))
            style = (fg, bg, bold)
        else:
            char = " "
            style = DEFAULT_CELL_STYLE
        if style != DEFAULT_CELL_STYLE:
            saw_style = True
        if style != current:
            out.append(_style_sequence(style))
            current = style
        out.append(char)
    if saw_style:
        out.append(TERMINAL_RESET)
    return "".join(out)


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


def _terminal_size() -> Tuple[int, int]:
    try:
        cols, rows = os.get_terminal_size()
    except OSError:
        cols, rows = FALLBACK_SIZE
    if cols <= 0 or rows <= 0:
        cols, rows = FALLBACK_SIZE
    return cols, rows


def slice_visible(line: str, start: int, width: int) -> str:
    """Return exactly ``width`` visible columns starting at visible column ``start``."""
    if width <= 0:
        return ""
    start = max(0, start)
    # Imported here because frame imports build_flash_line from this module.
    from .frame import ANSI_RE

    active: List[str] = []
    visible = 0
    index = 0
    length = len(line)
    while index < length and visible < start:
        match = ANSI_RE.match(line, index)
        if match is not None:
            sequence = match.group()
            if sequence in ("\x1b[0m", "\x1b[m"):
                active.clear()
            else:
                active.append(sequence)
            index = match.end()
        else:
            visible += 1
            index += 1

    out: List[str] = list(active)
    slice_visible_count = 0
    while index < length and slice_visible_count < width:
        match = ANSI_RE.match(line, index)
        if match is not None:
            sequence = match.group()
            out.append(sequence)
            if sequence in ("\x1b[0m", "\x1b[m"):
                active.clear()
            else:
                active.append(sequence)
            index = match.end()
            continue
        out.append(line[index])
        slice_visible_count += 1
        index += 1

    truncated = False
    if slice_visible_count >= width:
        scan = index
        while scan < length:
            match = ANSI_RE.match(line, scan)
            if match is not None:
                scan = match.end()
                continue
            truncated = True
            break
    if slice_visible_count < width:
        out.append(" " * (width - slice_visible_count))
    if truncated or active:
        out.append(RESET)
    return "".join(out)


def replace_visible_columns(line: str, start: int, width: int, segment: str) -> str:
    """Replace visible columns ``[start, start + width)`` with ``segment``."""
    # Imported here because frame imports build_flash_line from this module.
    from .frame import visible_width

    start = max(0, start)
    if width <= 0:
        return line
    total = visible_width(line)
    prefix = slice_visible(line, 0, start) if start > 0 else ""
    replacement = slice_visible(segment, 0, width)
    suffix = (
        slice_visible(line, start + width, total - (start + width))
        if total > start + width
        else ""
    )
    return prefix + replacement + suffix


def draw_regions(app, patches, *, stream=None) -> bool:
    """Draw only addressed screen rectangles, validating before mutating."""
    normalized: List[Tuple[int, int, int, str]] = []
    window_rows = app.window_rows
    window_cols = app.window_cols
    try:
        patch_iter = iter(patches)
    except TypeError as exc:
        raise ValueError("patches must be iterable") from exc
    for patch in patch_iter:
        if not isinstance(patch, (list, tuple)) or len(patch) != 2:
            raise ValueError("patch must be a (rect, lines) pair")
        rect, lines = patch
        if not isinstance(rect, (list, tuple)) or len(rect) != 4:
            raise ValueError("rect must contain 4 values")
        for value in rect:
            if not isinstance(value, int) or isinstance(value, bool):
                raise ValueError("rect values must be ints")
        top, left, rows, cols = rect
        if rows < 0 or cols < 0:
            raise ValueError("rect rows and cols must be non-negative")
        if not isinstance(lines, (list, tuple)) or isinstance(lines, (str, bytes)):
            raise ValueError("lines must be a list or tuple of strings")
        for line in lines:
            if not isinstance(line, str):
                raise ValueError("each line must be a str")

        clip_top = max(top, 0)
        clip_bottom = min(top + rows, window_rows)
        clip_left = max(left, 0)
        clip_right = min(left + cols, window_cols)
        if clip_bottom <= clip_top or clip_right <= clip_left:
            continue
        clip_width = clip_right - clip_left
        for screen_row in range(clip_top, clip_bottom):
            source_index = screen_row - top
            line = lines[source_index] if 0 <= source_index < len(lines) else ""
            segment = slice_visible(line, clip_left - left, clip_width)
            normalized.append((screen_row, clip_left, clip_width, segment))

    if not normalized:
        return False

    highest = max(row for row, _, _, _ in normalized)
    while len(app.lines) <= highest:
        app.lines.append("")
    for row, col, width, segment in normalized:
        app.lines[row] = replace_visible_columns(
            app.lines[row], col, width, segment
        )

    if stream is None:
        stream = sys.stdout
    cursor = getattr(app, "cursor_position", None)
    chunks: List[str] = []
    for row, col, width, segment in normalized:
        output_segment = segment
        if cursor is not None:
            cursor_row, cursor_col = cursor
            if cursor_row == row and col <= cursor_col < col + width:
                output_segment = apply_cursor_overlay(
                    segment, cursor_col - col, width
                )
        chunks.append(
            f"\x1b[{row + 1};{col + 1}H"
            f"{TERMINAL_RESET}{output_segment}{TERMINAL_RESET}"
        )
    stream.write("".join(chunks))
    stream.flush()
    shadow = getattr(app, "_rendered_rows", None)
    if isinstance(shadow, list) and len(shadow) == app.window_rows:
        for row in {row for row, _, _, _ in normalized}:
            shadow[row] = _render_screen_row(app, row)
    return True


def render_content(app, *, stream=None) -> bool:
    """Run one content tick, writing only changed page content regions."""
    size = _terminal_size()
    if getattr(app, "_last_size", None) != size:
        render_app(app, stream=stream, full=True)
        return True
    if shell_signature(app) != getattr(app, "_shell_signature", None):
        render_app(app, stream=stream, full=True)
        return True
    # Imported here because frame imports build_flash_line from this module.
    from .frame import MIN_COLS, MIN_ROWS

    if size[0] < MIN_COLS or size[1] < MIN_ROWS:
        return False
    pages = getattr(app, "pages", None)
    page = pages.get(app.active_view) if isinstance(pages, dict) else None
    hook = getattr(page, "content_updates", None)
    if not callable(hook):
        return False
    try:
        patches, pending = hook(app)
        from .rail import RAIL_WIDTH
        from .frame import PANE_PAD

        pane_top = getattr(app, "pane_top", 0)
        body_offset = getattr(app, "body_offset", 0)
        converted = []
        for ((page_top, page_left, rows, cols), lines) in patches:
            converted.append(
                (
                    (
                        pane_top + page_top - body_offset,
                        RAIL_WIDTH + PANE_PAD + page_left,
                        rows,
                        cols,
                    ),
                    lines,
                )
            )
        drawn = draw_regions(app, converted, stream=stream)
        if not drawn:
            return False
    except Exception:
        return False
    commit = getattr(page, "commit_content", None)
    if callable(commit):
        try:
            commit(app, pending)
        except Exception:
            pass
    return True


def shell_signature(app) -> tuple:
    """Return a cheap tuple of chrome-visible shell state."""
    node = getattr(app, "node", None)
    config = getattr(node, "config", None) if node is not None else None
    return (
        getattr(app, "active_view", None),
        getattr(app, "focus_region", None),
        getattr(app, "rail_index", None),
        bool(getattr(app, "input_focus", False)),
        getattr(app, "flash_message", None),
        getattr(app, "flash_level", "info"),
        bool(getattr(node, "is_connected", False)),
        bool(getattr(node, "peers", None)),
        getattr(config, "chain", None) if config is not None else None,
    )


def _render_screen_row(app, line_idx: int) -> str:
    """Return one final padded screen row with the cursor overlay applied."""
    # Imported here because frame imports build_flash_line from this module.
    from .frame import visible_width

    if line_idx < len(app.lines):
        line = app.lines[line_idx]
    else:
        line = ""

    cursor: Optional[Tuple[int, int]] = getattr(app, "cursor_position", None)
    width = app.window_cols
    if cursor is not None and line_idx == cursor[0]:
        line = apply_cursor_overlay(line, cursor[1], width)

    padding = width - visible_width(line)
    if padding > 0:
        line += " " * padding
    return line


def _render_screen_rows(app) -> List[str]:
    return [
        _render_screen_row(app, line_idx)
        for line_idx in range(app.window_rows)
    ]


def draw(app: "App", *, stream=None, incremental: bool = False):
    """Write each frame line as is, padding by visible width only.

    With ``incremental``, only rows that differ from the last rendered screen
    are written using absolute cursor positioning. The first frame and size
    changes fall back to a full frame.
    """
    if stream is None:
        stream = sys.stdout

    rows = _render_screen_rows(app)
    shadow = getattr(app, "_rendered_rows", None)
    if incremental and isinstance(shadow, list) and len(shadow) == len(rows):
        changed = [
            (index, row)
            for index, row in enumerate(rows)
            if row != shadow[index]
        ]
        if not changed:
            return
        chunks = [
            f"\x1b[{index + 1};1H{row}" for index, row in changed
        ]
        stream.write("".join(chunks))
        stream.flush()
        app._rendered_rows = rows
        return

    app._rendered_rows = None
    stream.write("\033[H" + "\n".join(rows))
    stream.flush()
    app._rendered_rows = rows


def render_app(app, *, stream=None, full: bool = False) -> None:
    """Build and draw the frame for the current terminal size.

    After the first frame and size clear, only changed screen rows are written
    unless ``full`` requests a complete frame.
    """
    # Imported here because frame imports build_flash_line from this module.
    from .frame import build_frame

    if stream is None:
        stream = sys.stdout

    signature = shell_signature(app)
    cols, rows = _terminal_size()
    size_changed = getattr(app, "_last_size", None) != (cols, rows)
    if size_changed:
        app._last_size = (cols, rows)
        app._rendered_rows = None
        stream.write("\x1b[2J")
    frame = build_frame(app, cols, rows)
    app.lines = frame.lines
    app.cursor_position = frame.cursor
    draw(
        app=app,
        stream=stream,
        incremental=not size_changed and not full,
    )
    app._shell_signature = signature

