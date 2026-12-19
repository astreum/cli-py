"""Rounded card boxes in the Cyberspace palette."""

from __future__ import annotations

from typing import List, Sequence, Tuple

from .styles import RESET, STYLES, Styles

Segment = Tuple[str, str]
Row = Sequence[Segment]

TOP_LEFT = "\u256d"
TOP_RIGHT = "\u256e"
BOTTOM_LEFT = "\u2570"
BOTTOM_RIGHT = "\u256f"
HORIZONTAL = "\u2500"
VERTICAL = "\u2502"


def _render_segments(segments: Row, width: int) -> Tuple[str, int]:
    """Compose styled segments up to ``width`` visible columns."""
    out: List[str] = []
    used = 0
    for text, style in segments:
        if used >= width:
            break
        room = width - used
        if len(text) > room:
            text = text[:room]
        if text:
            out.append(f"{style}{text}" if style else text)
            used += len(text)
    return "".join(out), used


def build_card(
    width: int,
    title: str,
    rows: Sequence[Row],
    styles: Styles = STYLES,
    inverted: bool = False,
) -> List[str]:
    """Return the lines of a rounded card of exact visible width ``width``.

    The first two inner rows are the title and a blank; ``rows`` follow.
    Inverted cards are solid cream tiles with clipped corners; outlined
    cards use the quiet border colour on black.
    """
    width = max(8, width)
    inner = width - 2
    usable = max(1, width - 4)
    rule = HORIZONTAL * inner

    if inverted:
        # A solid cream tile with clipped corners: no outline glyphs, so
        # the fill's edge is the card's edge and nothing appears to spill
        # past a border stroke drawn inside the cell.
        lines: List[str] = [
            f" {styles.inv}{' ' * inner}{RESET} "
        ]
        content_rows: List[Row] = [[(title, styles.inv_bold)], []]
        content_rows.extend(rows)
        for row in content_rows:
            body, used = _render_segments(row, usable)
            pad = " " * max(0, usable - used)
            lines.append(f"{styles.inv}  {body}{pad}  {RESET}")
        lines.append(f" {styles.inv}{' ' * inner}{RESET} ")
        return lines

    border_style = styles.border
    title_style = styles.muted
    lines = [f"{border_style}{TOP_LEFT}{rule}{TOP_RIGHT}{RESET}"]
    content_rows = [[(title, title_style)], []]
    content_rows.extend(rows)
    for row in content_rows:
        body, used = _render_segments(row, usable)
        pad = " " * max(0, usable - used)
        lines.append(
            f"{styles.border}{VERTICAL}{RESET} {body}{pad} "
            f"{styles.border}{VERTICAL}{RESET}"
        )
    lines.append(f"{border_style}{BOTTOM_LEFT}{rule}{BOTTOM_RIGHT}{RESET}")
    return lines
