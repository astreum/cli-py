from dataclasses import dataclass
from typing import List, Optional, Tuple

BOLD = "\x1b[1m"
REVERSE = "\x1b[7m"
RESET = "\x1b[0m"


@dataclass(frozen=True)
class RailItem:
    label: str
    view: Optional[str]


RAIL_ITEMS: Tuple[RailItem, ...] = (
    RailItem("Search", "search"),
    RailItem("Accounts", "account_list"),
    RailItem("New Acc", "account_create"),
    RailItem("New Tx", "transaction_create"),
    RailItem("Terminal", "terminal"),
    RailItem("Storage", "storage"),
    RailItem("Settings", "settings"),
    RailItem("Quit", None),
)

LABEL_WIDTH = max(len(item.label) for item in RAIL_ITEMS)
CELL_WIDTH = LABEL_WIDTH + 2
RAIL_WIDTH = CELL_WIDTH + 1
BLANK_CELL = " " * CELL_WIDTH
DASH_CELL = "\u2500" * CELL_WIDTH

PARENT_VIEW = {
    "block_search": "search",
    "account_search": "search",
    "transaction_search": "search",
}


def rail_index_for_view(view: str) -> Optional[int]:
    """Return the rail index for a view, or None for the home view and unknowns."""
    resolved = PARENT_VIEW.get(view, view)
    for index, item in enumerate(RAIL_ITEMS):
        if item.view == resolved:
            return index
    return None


def build_rail_cells(
    rows: int,
    active_index: Optional[int],
    focused_index: Optional[int],
) -> List[str]:
    """Build one label cell per row, in item order.

    When the terminal has room, a rule separates each item from the next, so
    an item and its divider take the same two rows as a bar and its rule.
    """
    spaced = rows >= 2 * len(RAIL_ITEMS) + 1
    first = 1 if spaced else 0
    step = 2 if spaced else 1
    cells: List[str] = []
    for row in range(rows):
        offset = row - first
        if offset >= 0 and offset % step == 0:
            index = offset // step
            if index < len(RAIL_ITEMS):
                cells.append(_item_cell(index, active_index, focused_index))
                continue
        divider_row = spaced and row % 2 == 0 and 2 <= row <= 2 * len(RAIL_ITEMS)
        cells.append(DASH_CELL if divider_row else BLANK_CELL)
    return cells


def _item_cell(
    index: int,
    active_index: Optional[int],
    focused_index: Optional[int],
) -> str:
    """Return one fixed-width item cell with its style codes."""
    codes = ""
    if index == active_index:
        codes += BOLD
    if index == focused_index:
        codes += REVERSE
    label = RAIL_ITEMS[index].label
    cell = f" {label.ljust(LABEL_WIDTH)} "
    if codes:
        return f"{codes}{cell}{RESET}"
    return cell
