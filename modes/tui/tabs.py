"""Segmented tab strip with an active tab that replaces border lines."""

from __future__ import annotations

from typing import Iterable

from .cards import (
    BOTTOM_LEFT,
    BOTTOM_RIGHT,
    HORIZONTAL,
    TOP_LEFT,
    TOP_RIGHT,
    VERTICAL,
)
from .styles import RESET, STYLES, Styles

HALF_BOTTOM = "\u2584"
HALF_TOP = "\u2580"
TEE_DOWN = "\u252c"
TEE_UP = "\u2534"


class TabStrip:
    """Render tabs where the active tab removes adjacent border lines."""

    def __init__(self, labels: Iterable[str], styles: Styles = STYLES) -> None:
        self.labels = tuple(labels)
        self.styles = styles

    def _fit(self, max_width: int, active: int):
        cells = [
            (index, f" {label} ", len(label) + 2)
            for index, label in enumerate(self.labels)
        ]
        if not cells:
            return []
        if self._measured_width(cells, active) <= max_width:
            return cells

        active_valid = 0 <= active < len(cells)
        best = None
        best_key = None
        for start in range(len(cells)):
            for end in range(start, len(cells)):
                if active_valid and not (start <= active <= end):
                    continue
                candidate = cells[start : end + 1]
                if self._measured_width(candidate, active) > max_width:
                    continue
                if active_valid:
                    key = (
                        -len(candidate),
                        abs(active - (start + end) / 2),
                        start,
                    )
                else:
                    key = (-len(candidate), start)
                if best_key is None or key < best_key:
                    best_key = key
                    best = candidate
        return best if best is not None else []

    def _measured_width(self, cells, active: int) -> int:
        width = sum(cell_width for _, _, cell_width in cells)
        for position in range(1, len(cells)):
            previous = cells[position - 1][0]
            current = cells[position][0]
            if previous != active and current != active:
                width += 1
        if cells[0][0] != active:
            width += 1
        if cells[-1][0] != active:
            width += 1
        return width

    def render(
        self,
        max_width: int,
        active: int = 0,
        styles: Styles | None = None,
    ) -> list[str]:
        styles = self.styles if styles is None else styles
        cells = self._fit(max(1, max_width), active)
        if not cells:
            return []

        first_active = cells[0][0] == active
        last_active = cells[-1][0] == active
        has_left_border = not first_active
        has_right_border = not last_active

        top = []
        middle = []
        bottom = []
        border = styles.border

        if has_left_border:
            top.append(f"{border}{TOP_LEFT}{RESET}")
            middle.append(f"{border}{VERTICAL}{RESET}")
            bottom.append(f"{border}{BOTTOM_LEFT}{RESET}")

        previous_index = None
        for index, cell, width in cells:
            if previous_index is not None:
                if previous_index != active and index != active:
                    top.append(f"{border}{TEE_DOWN}{RESET}")
                    middle.append(f"{border}{VERTICAL}{RESET}")
                    bottom.append(f"{border}{TEE_UP}{RESET}")
            if index == active:
                top.append(f"{styles.text}{HALF_BOTTOM * width}{RESET}")
                middle.append(f"{styles.selection_bold}{cell}{RESET}")
                bottom.append(f"{styles.text}{HALF_TOP * width}{RESET}")
            else:
                top.append(f"{border}{HORIZONTAL * width}{RESET}")
                middle.append(f"{styles.text}{cell}{RESET}")
                bottom.append(f"{border}{HORIZONTAL * width}{RESET}")
            previous_index = index

        if has_right_border:
            top.append(f"{border}{TOP_RIGHT}{RESET}")
            middle.append(f"{border}{VERTICAL}{RESET}")
            bottom.append(f"{border}{BOTTOM_RIGHT}{RESET}")

        return ["".join(top), "".join(middle), "".join(bottom)]
