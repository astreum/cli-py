"""Pure pane visibility, geometry, and layout helpers for Studio."""

from __future__ import annotations

from typing import Dict, Optional, Sequence, Tuple

PANES = ("editor", "terminal", "console")
LAYOUTS = ("rows", "cols", "main_left")
MIN_PANE_ROWS = 3
MIN_PANE_COLS = 12


def _canonical(visible: Sequence[str]) -> Tuple[str, ...]:
    present = set(visible)
    return tuple(pane for pane in PANES if pane in present)


def effective_layout(visible: Sequence[str], preference: str) -> str:
    panes = _canonical(visible)
    if len(panes) <= 1:
        return "single"
    if len(panes) == 2:
        return preference if preference in ("rows", "cols") else "rows"
    return preference if preference in LAYOUTS else "rows"


def next_layout(visible: Sequence[str], preference: str) -> str:
    panes = _canonical(visible)
    if len(panes) <= 1:
        return preference
    current = effective_layout(panes, preference)
    if len(panes) == 2:
        return "cols" if current == "rows" else "rows"
    order = ("rows", "cols", "main_left")
    return order[(order.index(current) + 1) % len(order)]


def next_focus_after_hide(hidden: str, visible: Sequence[str]) -> str:
    panes = set(visible)
    if hidden in PANES:
        start = PANES.index(hidden) + 1
    else:
        start = 0
    for offset in range(len(PANES)):
        candidate = PANES[(start + offset) % len(PANES)]
        if candidate in panes and candidate != hidden:
            return candidate
    return hidden


def content_rect(rect: Tuple[int, int, int, int]) -> Tuple[int, int]:
    """Return the pane content dimensions below its title row."""
    _, _, rows, cols = rect
    return (rows - 1, cols)


def _split(total: int, count: int) -> Optional[list[int]]:
    if count <= 0:
        return []
    base = total // count
    if base <= 0:
        return None
    parts = [base] * count
    parts[-1] = total - base * (count - 1)
    return parts


def _fits(rect: Tuple[int, int, int, int]) -> bool:
    _, _, rows, cols = rect
    return rows >= MIN_PANE_ROWS and cols >= MIN_PANE_COLS


def partition_body(
    body_rows: int,
    body_cols: int,
    visible: Sequence[str],
    layout: str,
) -> Optional[Dict[str, Tuple[int, int, int, int]]]:
    panes = _canonical(visible)
    if not panes or body_rows <= 0 or body_cols <= 0:
        return None
    effective = effective_layout(panes, layout)

    if effective == "single":
        rect = (0, 0, body_rows, body_cols)
    elif effective == "rows":
        separators = len(panes) - 1
        available = body_rows - separators
        heights = _split(available, len(panes))
        if heights is None:
            return None
        rects: Dict[str, Tuple[int, int, int, int]] = {}
        top = 0
        for index, pane in enumerate(panes):
            height = heights[index]
            rects[pane] = (top, 0, height, body_cols)
            top += height + 1
        rect = None
        result = rects
    elif effective == "cols":
        separators = len(panes) - 1
        available = body_cols - separators
        widths = _split(available, len(panes))
        if widths is None:
            return None
        rects = {}
        left = 0
        for index, pane in enumerate(panes):
            width = widths[index]
            rects[pane] = (0, left, body_rows, width)
            left += width + 1
        rect = None
        result = rects
    else:  # main_left, three panes
        if len(panes) != 3:
            return None
        available_cols = body_cols - 1
        left_width = available_cols // 2
        right_width = available_cols - left_width
        if left_width <= 0 or right_width <= 0:
            return None
        available_rows = body_rows - 1
        top_rows = available_rows // 2
        bottom_rows = available_rows - top_rows
        if top_rows <= 0 or bottom_rows <= 0:
            return None
        rect = None
        result = {
            "editor": (0, 0, body_rows, left_width),
            "terminal": (0, left_width + 1, top_rows, right_width),
            "console": (
                top_rows + 1, left_width + 1, bottom_rows, right_width
            ),
        }

    if rect is not None:
        return {panes[0]: rect} if _fits(rect) else None
    if not all(_fits(item) for item in result.values()):
        return None
    return result
