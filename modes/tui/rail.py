from dataclasses import dataclass
from typing import List, Optional, Tuple

from .styles import RESET, STYLES, Styles

FULL_BLOCK = "\u2588"
HALF_LEFT = "\u258c"


@dataclass(frozen=True)
class RailItem:
    label: str
    view: Optional[str]


@dataclass(frozen=True)
class RailRow:
    cell: str
    separator: bool = False
    divider: Optional[str] = None


RAIL_ITEMS: Tuple[RailItem, ...] = (
    RailItem("Home", "menu"),
    RailItem("Search", "search"),
    RailItem("Accounts", "account_list"),
    RailItem("Terminal", "terminal"),
    RailItem("Envs", "environments"),
    RailItem("Storage", "storage"),
    RailItem("Settings", "settings"),
    RailItem("Quit", None),
)

LABEL_WIDTH = max(len(item.label) for item in RAIL_ITEMS)
CELL_WIDTH = LABEL_WIDTH + 2
RAIL_WIDTH = CELL_WIDTH + 1
BLANK_CELL = " " * CELL_WIDTH
DASH_CELL = "\u2500" * CELL_WIDTH
RAIL_TITLE = "Astreum"
TITLE_CELL = f" {RAIL_TITLE.ljust(LABEL_WIDTH)} "

PARENT_VIEW = {
    "block_search": "search",
    "account_search": "search",
    "transaction_search": "search",
    "account_detail": "account_list",
    "environment": "environments",
}


def rail_index_for_view(view: str) -> Optional[int]:
    """Return the rail index for a view, or None for unknown views."""
    resolved = PARENT_VIEW.get(view, view)
    for index, item in enumerate(RAIL_ITEMS):
        if item.view == resolved:
            return index
    return None


def build_rail_rows(
    rows: int,
    active_index: Optional[int],
    focused_index: Optional[int],
    styles: Styles = STYLES,
) -> List[RailRow]:
    """Build one row per terminal row, with the active selection cut out.

    Row 0 is the plain ``Astreum`` title (not a link). When the terminal has
    room, a rule separates each item from the next. The selected item removes
    the divider on its right and the rules directly above and below it; those
    rules become half-block edges around the filled selection.
    """
    if rows <= 0:
        return []

    active = active_index if _valid_index(active_index) else None
    focused = focused_index if _valid_index(focused_index) else None
    primary = focused if focused is not None else active
    rule_page = active if active is not None else primary

    padded = rows >= 3 * len(RAIL_ITEMS) + 2
    spaced = rows >= 2 * len(RAIL_ITEMS) + 1
    result: List[RailRow] = [
        RailRow(f"{styles.heading}{TITLE_CELL}{RESET}")
    ]
    rule_cell = f"{styles.border}{DASH_CELL}{RESET}"
    item_rows: dict[int, int] = {}

    def add_item(index: int, row: int) -> None:
        item_rows[index] = row
        if index == primary:
            result.append(
                RailRow(
                    _item_cell(index, active, focused, styles),
                    divider=f"{styles.text}{HALF_LEFT}{RESET}",
                )
            )
        else:
            result.append(RailRow(_item_cell(index, active, focused, styles)))

    if padded:
        for row in range(1, rows):
            if row == 1:
                result.append(
                    RailRow(
                        BLANK_CELL if rule_page == 0 else rule_cell,
                        separator=rule_page != 0,
                    )
                )
                continue
            offset = row - 3
            if offset >= 0 and offset % 3 == 0:
                index = offset // 3
                if index < len(RAIL_ITEMS):
                    add_item(index, row)
                    continue
            result.append(RailRow(BLANK_CELL))
    else:
        step = 2 if spaced else 1
        for row in range(1, rows):
            if row == 1:
                result.append(
                    RailRow(
                        BLANK_CELL if rule_page == 0 else rule_cell,
                        separator=rule_page != 0,
                    )
                )
                continue
            offset = row - 2
            if offset >= 0 and offset % step == 0:
                index = offset // step
                if index < len(RAIL_ITEMS):
                    add_item(index, row)
                    continue
            divider_row = (
                spaced and offset % 2 == 1 and offset < 2 * len(RAIL_ITEMS) - 1
            )
            result.append(
                RailRow(rule_cell if divider_row else BLANK_CELL, separator=divider_row)
            )

    if padded:
        for index in range(len(RAIL_ITEMS) - 1):
            if primary in (index, index + 1):
                continue
            if index in item_rows and index + 1 in item_rows:
                separator_row = item_rows[index] + 1
                if separator_row < len(result):
                    result[separator_row] = RailRow(
                        rule_cell, separator=True
                    )
        last = len(RAIL_ITEMS) - 1
        if last in item_rows and rule_page != last:
            bottom_row = item_rows[last] + 1
            if bottom_row < len(result):
                result[bottom_row] = RailRow(rule_cell, separator=True)

    if primary is not None and primary in item_rows:
        item_row = item_rows[primary]
        edges = [item_row - 1, item_row + 1]
        for edge in edges:
            if not 0 <= edge < len(result):
                continue
            if padded or result[edge].separator or result[edge].cell == BLANK_CELL:
                result[edge] = RailRow(
                    f"{styles.text}{FULL_BLOCK * CELL_WIDTH}{RESET}",
                    divider=f"{styles.text}{HALF_LEFT}{RESET}",
                )

    return result


def build_rail_cells(
    rows: int,
    active_index: Optional[int],
    focused_index: Optional[int],
) -> List[str]:
    """Build one cell per row, in terminal order."""
    return [
        row.cell
        for row in build_rail_rows(rows, active_index, focused_index)
    ]


def _valid_index(index: Optional[int]) -> bool:
    return index is not None and 0 <= index < len(RAIL_ITEMS)


def _item_cell(
    index: int,
    active_index: Optional[int],
    focused_index: Optional[int],
    styles: Styles,
) -> str:
    """Return one fixed-width item cell with its style codes."""
    label = RAIL_ITEMS[index].label
    cell = f" {label.ljust(LABEL_WIDTH)} "
    selection = focused_index if focused_index is not None else active_index
    if index == selection:
        return f"{styles.selection_bold}{cell}{RESET}"
    if index == active_index:
        return f"{styles.text_bold}{cell}{RESET}"
    return f"{styles.text}{cell}{RESET}"
