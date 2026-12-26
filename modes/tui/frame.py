import re
from dataclasses import dataclass
from typing import List, Optional, Tuple

from .bars import build_hint_line
from .rail import RAIL_WIDTH, build_rail_rows, rail_index_for_view
from .render import build_flash_line
from .styles import RESET, STYLES

MIN_COLS = 32
MIN_ROWS = 8
PANE_PAD = 2
FIXED_ROWS = 3

DIVIDER = "\u2502"
RULE = "\u2500"
JUNCTION = "\u251c"
LEFT_JOIN = "\u2524"
CROSS = "\u253c"

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


@dataclass
class Frame:
    lines: List[str]
    cursor: Optional[Tuple[int, int]]
    pane_top: int
    pane_height: int


def visible_width(text: str) -> int:
    """Return the number of visible characters, ignoring SGR escape codes."""
    return len(ANSI_RE.sub("", text))


def fit_visible(text: str, width: int) -> str:
    """Fit ``text`` to exactly ``width`` visible columns.

    Escape sequences are kept intact and count as zero width. When the text is
    cut, a reset is appended so the style cannot bleed into the next row.
    """
    if width <= 0:
        return ""
    if "\x1b" not in text:
        if len(text) == width:
            return text
        if len(text) < width:
            return text + " " * (width - len(text))
        return text[:width] + RESET
    out: List[str] = []
    visible = 0
    index = 0
    length = len(text)
    while index < length and visible < width:
        if text[index] == "\x1b":
            match = ANSI_RE.match(text, index)
            if match is not None:
                out.append(match.group())
                index = match.end()
                continue
            out.append(text[index])
            visible += 1
            index += 1
            continue
        next_escape = text.find("\x1b", index)
        if next_escape == -1:
            next_escape = length
        take = min(next_escape - index, width - visible)
        out.append(text[index : index + take])
        visible += take
        index += take
        if index < next_escape:
            break
    result = "".join(out)
    if index < length:
        result += RESET
    if visible < width:
        result += " " * (width - visible)
    return result


def scroll_to_span(offset: int, rows: int, start: int, end: int) -> int:
    """Return the line offset that keeps lines start..end inside the window."""
    if end - start + 1 > rows:
        return max(start, min(offset, end - rows + 1))
    if start < offset:
        return start
    if end >= offset + rows:
        return end - rows + 1
    return offset


def build_frame(app, cols: int, rows: int) -> Frame:
    app.window_cols = cols
    app.window_rows = rows
    app.pane_cols = max(0, cols - RAIL_WIDTH - PANE_PAD)

    if cols < MIN_COLS or rows < MIN_ROWS:
        notice = f"Terminal too small: need {MIN_COLS}x{MIN_ROWS}, have {cols}x{rows}"
        if len(notice) > cols:
            notice = f"Need {MIN_COLS}x{MIN_ROWS}, have {cols}x{rows}"
        if len(notice) > cols:
            notice = f"{cols}x{rows} need {MIN_COLS}x{MIN_ROWS}"
        lines = [" " * cols] * rows
        center = rows // 2
        if 0 <= center < rows:
            lines[center] = f"{STYLES.heading}{notice.center(cols)[:cols]}{RESET}"
        app.pane_top = 0
        app.pane_height = 0
        app.content_height = 0
        app.body_offset = 0
        return Frame(lines=lines, cursor=None, pane_top=0, pane_height=0)

    page = app.pages.get(app.active_view)
    if page is None:
        page = app.pages["menu"]
    page.load_elements(app=app)
    content, page_cursor = page.render_with_cursor(cursor_active=app.input_focus)

    pane_height = rows - FIXED_ROWS
    app.pane_top = 1
    app.pane_height = pane_height
    app.content_height = len(content)
    if page.has_selectable() and 0 <= page.index < len(page.element_spans):
        span_start, span_end = page.element_spans[page.index]
        app.body_offset = scroll_to_span(app.body_offset, pane_height, span_start, span_end)
    app.body_offset = max(0, min(app.body_offset, max(0, len(content) - pane_height)))

    pane_cols = app.pane_cols

    pane_rows: List[str] = []
    flash = build_flash_line(app.flash_message, app.flash_level, pane_cols)
    pane_rows.append(fit_visible(flash, pane_cols))
    for i in range(pane_height):
        index = app.body_offset + i
        line = content[index] if index < len(content) else ""
        pane_rows.append(fit_visible(line, pane_cols))
    pane_rows.append(f"{STYLES.border}{RULE * (pane_cols + PANE_PAD)}{RESET}")
    hint = build_hint_line(app, pane_cols)
    pane_rows.append(fit_visible(hint, pane_cols))

    active_index = rail_index_for_view(app.active_view)
    focused_index = app.rail_index if app.focus_region == "rail" else None
    rail_rows = build_rail_rows(rows, active_index, focused_index)

    rule_rows = {1 + pane_height}
    lines = []
    for r in range(rows):
        rail_row = rail_rows[r]
        cell = rail_row.cell
        separator = rail_row.separator
        if rail_row.divider is not None:
            divider = rail_row.divider
        else:
            if r in rule_rows and separator:
                glyph = CROSS
            elif r in rule_rows:
                glyph = JUNCTION
            elif separator:
                glyph = LEFT_JOIN
            else:
                glyph = DIVIDER
            divider = f"{STYLES.border}{glyph}{RESET}"
        pad = "" if r in rule_rows else " " * PANE_PAD
        lines.append(cell + divider + pad + pane_rows[r])

    cursor: Optional[Tuple[int, int]] = None
    if app.focus_region == "main" and page_cursor is not None:
        page_row, page_col = page_cursor
        rel_row = page_row - app.body_offset
        row = 1 + rel_row
        col = RAIL_WIDTH + PANE_PAD + page_col
        if 0 <= rel_row < pane_height and page_col < pane_cols:
            cursor = (row, col)

    return Frame(lines=lines, cursor=cursor, pane_top=1, pane_height=pane_height)
