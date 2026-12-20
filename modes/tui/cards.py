"""Monochrome cards, strips and shared styled-segment composition."""

from __future__ import annotations

from typing import List, Sequence, Tuple

from .styles import RESET, STYLES, Styles

Segment = Tuple[str, str]
Row = Sequence[Segment]

TOP_LEFT = "\u250c"
TOP_RIGHT = "\u2510"
BOTTOM_LEFT = "\u2514"
BOTTOM_RIGHT = "\u2518"
HORIZONTAL = "\u2500"
VERTICAL = "\u2502"


def render_segments(segments: Row, width: int) -> Tuple[str, int]:
    """Compose styled segments up to ``width`` visible columns.

    Each styled segment starts after a reset so bold or background attributes
    cannot leak into the next segment. The final segment's style remains open
    for callers that pad or add trailing content in the same style.
    """
    out: List[str] = []
    used = 0
    for text, style in segments:
        if used >= width:
            break
        room = width - used
        if len(text) > room:
            text = text[:room]
        if text:
            out.append(f"{RESET}{style}{text}" if style else text)
            used += len(text)
    return "".join(out), used


def render_segments_padded(segments: Row, width: int) -> str:
    """Compose segments and pad to exactly ``width`` visible columns."""
    body, used = render_segments(segments, width)
    return body + " " * max(0, width - used)


def build_strip(
    width: int,
    left: Row,
    right: Row = (),
    styles: Styles = STYLES,
) -> List[str]:
    """Return a single-line flat selection strip of exact visible width ``width``."""
    width = max(8, width)
    usable = max(1, width - 4)
    left_len = sum(len(text) for text, _ in left)
    right_len = sum(len(text) for text, _ in right)
    if left_len + right_len <= usable:
        left_body, _ = render_segments(left, left_len)
        right_body, _ = render_segments(right, right_len)
        gap = " " * (usable - left_len - right_len)
        body = left_body + gap + right_body
    elif left_len >= usable:
        body, _ = render_segments(left, usable)
    else:
        left_body, used = render_segments(left, usable)
        right_body, right_used = render_segments(right, usable - used)
        pad = " " * max(0, usable - used - right_used)
        body = left_body + pad + right_body
    return [f"{styles.selection}  {body}  {RESET}"]


def build_card(
    width: int,
    title: str,
    rows: Sequence[Row],
    styles: Styles = STYLES,
    inverted: bool = False,
    focused: bool = False,
) -> List[str]:
    """Return the lines of a card of exact visible width ``width``.

    The first two inner rows are the title and a blank; ``rows`` follow.
    Inverted cards are flat selection rectangles; outlined cards are square
    boxes in the quiet border colour.
    """
    width = max(8, width)
    inner = width - 2
    usable = max(1, width - 4)
    rule = HORIZONTAL * inner

    if inverted:
        # A flat rectangular selection card: the fill spans the exact card
        # width on every line, with square corners and no outline glyphs.
        lines = [f"{styles.selection}{' ' * width}{RESET}"]
        content_rows: List[Row] = [[(title, styles.selection_bold)], []]
        content_rows.extend(rows)
        for row in content_rows:
            body, used = render_segments(row, usable)
            pad = " " * max(0, usable - used)
            lines.append(f"{styles.selection}  {body}{pad}  {RESET}")
        lines.append(f"{styles.selection}{' ' * width}{RESET}")
        return lines

    border_style = styles.heading if focused else styles.border
    title_style = styles.heading if focused else styles.muted
    lines = [f"{border_style}{TOP_LEFT}{rule}{TOP_RIGHT}{RESET}"]
    content_rows = [[(title, title_style)], []]
    content_rows.extend(rows)
    for row in content_rows:
        body, used = render_segments(row, usable)
        pad = " " * max(0, usable - used)
        lines.append(
            f"{styles.border}{VERTICAL}{RESET} {body}{pad} "
            f"{RESET}{styles.border}{VERTICAL}{RESET}"
        )
    lines.append(f"{border_style}{BOTTOM_LEFT}{rule}{BOTTOM_RIGHT}{RESET}")
    return lines
