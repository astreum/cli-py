"""Home view: a compact node dashboard in the Cyberspace palette."""

from __future__ import annotations

from typing import Any, List, Optional, Sequence, Tuple

from astreum import format_astre_amount
from astreum.consensus.block.encoding.decode import get_block_from_storage
from astreum.consensus.block.holders import block_holder
from astreum.consensus.block.rate import calculate_discount_rate

from ..bars import _network_name
from ..base import BasePage
from ..cards import build_card
from ..element import RawElement
from ..styles import RESET, STYLES, Styles
from .accounts.list import load_accounts
from .storage import PLACEHOLDER, format_bytes

Segment = Tuple[str, str]
Row = Sequence[Segment]

LATEST_LABEL_WIDTH = 13
STORAGE_LABEL_WIDTH = 12
NETWORK_LABEL_WIDTH = 5
TWO_COLUMN_MIN = 66
COLUMN_GAP = 2
MIN_COLUMN = 26


def short_hash(value: Any) -> str:
    """Return ``0x`` + first 6 hex + ``…`` + last 4 hex of a hash."""
    if value is None:
        return ""
    if isinstance(value, (bytes, bytearray)):
        text = bytes(value).hex()
    else:
        text = str(value)
        if text[:2].lower() == "0x":
            text = text[2:]
    if not text:
        return ""
    if len(text) <= 12:
        return "0x" + text
    return "0x" + text[:6] + "\u2026" + text[-4:]


def format_rate_percent(rate: Optional[float]) -> str:
    """Return a per-block discount rate as a percent, or a placeholder."""
    if rate is None:
        return PLACEHOLDER
    if 0 < rate < 1e-8:
        return f"{rate * 100:.3e} %/block"
    return f"{rate * 100:.6f} %/block"


def block_discount_rate(block: Any, node: Any) -> Optional[float]:
    """Return the block's discount rate, or None when it is unavailable."""
    try:
        rate = calculate_discount_rate(block, node)
    except Exception:
        return None
    if rate == 0.0:
        previous = getattr(block, "previous_block", None)
        statistics = getattr(previous, "statistics", None)
        if previous is None or statistics is None:
            return None
        if getattr(statistics, "weighted_balance", 0) <= 0:
            return None
    return rate


def format_fees(block: Any) -> str:
    """Return the block's total fees (base + transaction + storage)."""
    total = 0
    for name in ("total_base_fee", "total_transaction_fee", "total_storage_fee"):
        total += getattr(block, name, 0) or 0
    return format_astre_amount(int(total))


def _pair(
    label: str, value: str, label_width: int, styles: Styles
) -> Row:
    return [
        (label.ljust(label_width) + "  ", styles.muted),
        (value, styles.paper),
    ]


def _join_columns(
    left: List[str],
    right: List[str],
    left_width: int,
    right_width: int,
    gap: int = COLUMN_GAP,
) -> List[str]:
    height = max(len(left), len(right))
    blank_left = " " * left_width
    blank_right = " " * right_width
    gap_text = " " * gap
    lines: List[str] = []
    for index in range(height):
        left_line = left[index] if index < len(left) else blank_left
        right_line = right[index] if index < len(right) else blank_right
        lines.append(left_line + gap_text + right_line)
    return lines


class MenuPage(BasePage):
    def __init__(self) -> None:
        super().__init__(title="ASTREUM")
        self._block_hash: Any = None
        self._block: Any = None
        self._card = RawElement(lines=[])
        self.elements = [self._card]

    def load_elements(self, app=None, *args, **kwargs):
        if app is None:
            app = kwargs.get("app")
        if app is None:
            return
        block = self._latest_block(app)
        cols = max(1, int(getattr(app, "pane_cols", 67) or 0))
        self._card.lines = self._dashboard_lines(app, block, cols)
        self.elements = [self._card]

    def render_with_cursor(self, cursor_active: bool = False):
        lines, cursor = super().render_with_cursor(cursor_active)
        if lines and self.title:
            lines[0] = f"{STYLES.hi}{self.title}{RESET}"
        return lines, cursor

    def _latest_block(self, app):
        node = getattr(app, "node", None)
        if node is None:
            return None
        latest_hash = getattr(node, "latest_block_hash", None)
        if latest_hash is None:
            return None
        if latest_hash != self._block_hash:
            self._block_hash = latest_hash
            try:
                self._block = get_block_from_storage(
                    node, latest_hash, contact=block_holder(node, latest_hash)
                )
            except Exception:
                self._block = None
        return self._block

    def _dashboard_lines(self, app, block, cols: int) -> List[str]:
        node = getattr(app, "node", None)
        latest_hash = getattr(node, "latest_block_hash", None)
        latest_rows = self._latest_rows(node, block, latest_hash)
        accounts_rows = self._accounts_rows(app)
        storage_rows = self._storage_rows(node)
        network_rows = self._network_rows(node)

        if cols >= TWO_COLUMN_MIN:
            right_w = max(MIN_COLUMN, (cols - COLUMN_GAP) // 3)
            right_w = min(right_w, cols - COLUMN_GAP - MIN_COLUMN)
            left_w = cols - COLUMN_GAP - right_w
            left = build_card(left_w, "LATEST BLOCK", latest_rows)
            left.append(" " * left_w)
            left.extend(build_card(left_w, "STORAGE", storage_rows))
            right = build_card(
                right_w, "ACCOUNTS", accounts_rows, inverted=True
            )
            right.append(" " * right_w)
            right.extend(build_card(right_w, "NETWORK", network_rows))
            return _join_columns(left, right, left_w, right_w)

        width = max(8, cols)
        lines = build_card(width, "LATEST BLOCK", latest_rows)
        for card in (
            build_card(width, "ACCOUNTS", accounts_rows, inverted=True),
            build_card(width, "STORAGE", storage_rows),
            build_card(width, "NETWORK", network_rows),
        ):
            lines.append("")
            lines.extend(card)
        return lines

    @staticmethod
    def _latest_rows(node, block, latest_hash) -> List[Row]:
        styles = STYLES
        if block is None:
            height_text = "No block"
            hash_text = ""
            rate_text = PLACEHOLDER
            tx_text = PLACEHOLDER
            fee_text = PLACEHOLDER
        else:
            height_text = f"#{block.height:,}"
            hash_text = short_hash(latest_hash)
            rate_text = format_rate_percent(block_discount_rate(block, node))
            tx_text = str(getattr(block, "transaction_count", PLACEHOLDER))
            fee_text = format_fees(block)
        return [
            [(height_text, styles.hi)],
            [(hash_text, styles.dim)],
            [],
            _pair("Discount Rate", rate_text, LATEST_LABEL_WIDTH, styles),
            _pair("Transactions", tx_text, LATEST_LABEL_WIDTH, styles),
            _pair("Total Fees", fee_text, LATEST_LABEL_WIDTH, styles),
        ]

    @staticmethod
    def _accounts_rows(app) -> List[Row]:
        styles = STYLES
        count = len(load_accounts(getattr(app, "data_dir", None)))
        noun = "Account" if count == 1 else "Accounts"
        return [
            [(f"{count} {noun}", styles.inv_bold)],
            [("on this node", styles.inv_muted)],
        ]

    @staticmethod
    def _storage_rows(node) -> List[Row]:
        styles = STYLES
        config = getattr(node, "config", None)
        hot = getattr(node, "hot_storage_size", None) or 0
        hot_limit = getattr(config, "hot_storage_limit", None)
        cold = getattr(node, "cold_storage_size", None) or 0
        cold_limit = getattr(config, "cold_storage_limit", None)

        def usage(used, limit):
            limit_text = (
                format_bytes(limit) if limit is not None else "Not set"
            )
            return f"{format_bytes(used)} / {limit_text}"

        return [
            _pair(
                "Hot Storage",
                usage(hot, hot_limit),
                STORAGE_LABEL_WIDTH,
                styles,
            ),
            _pair(
                "Cold Storage",
                usage(cold, cold_limit),
                STORAGE_LABEL_WIDTH,
                styles,
            ),
        ]

    @staticmethod
    def _network_rows(node) -> List[Row]:
        styles = STYLES
        config = getattr(node, "config", None)
        chain = getattr(config, "chain", None)
        name = _network_name(chain) if chain else "No chain"
        peers = len(getattr(node, "peers", None) or ())
        status = (
            "Connected" if getattr(node, "is_connected", False) else "Offline"
        )
        return [
            [(f"\u25cf {name}", styles.paper)],
            _pair("Peers", str(peers), NETWORK_LABEL_WIDTH, styles),
            [(status, styles.paper)],
        ]
