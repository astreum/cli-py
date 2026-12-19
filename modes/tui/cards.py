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

# Quadrant blocks that round the corners of a solid cream tile: each cell
# carries the quarter of the fill that touches the tile's interior.
CORNER_TOP_LEFT = "\u2597"     # lower-right quadrant
CORNER_TOP_RIGHT = "\u2596"    # lower-left quadrant
CORNER_BOTTOM_LEFT = "\u259d"  # upper-right quadrant
CORNER_BOTTOM_RIGHT = "\u2598" # upper-left quadrant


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
        # A solid cream tile with smoothly rounded corners: no outline
        # glyphs, and the corner cells carry only the fill quadrant that
        # touches the tile so nothing spills outside its rounded shape.
        middle = f"{styles.inv}{' ' * inner}{RESET}"
        lines: List[str] = [
            f"{styles.fill}{CORNER_TOP_LEFT}{RESET}{middle}"
            f"{styles.fill}{CORNER_TOP_RIGHT}{RESET}"
        ]
        content_rows: List[Row] = [[(title, styles.inv_bold)], []]
        content_rows.extend(rows)
        for row in content_rows:
            body, used = _render_segments(row, usable)
            pad = " " * max(0, usable - used)
            lines.append(f"{styles.inv}  {body}{pad}  {RESET}")
        lines.append(
            f"{styles.fill}{CORNER_BOTTOM_LEFT}{RESET}{middle}"
            f"{styles.fill}{CORNER_BOTTOM_RIGHT}{RESET}"
        )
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
