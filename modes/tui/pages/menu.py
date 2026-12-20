"""Home view: a compact node dashboard in the Cyberspace palette.

The dashboard data is collected into an immutable snapshot.  In the running
TUI a background daemon thread refreshes that snapshot on an interval, so
rendering (and sidebar navigation) only reads cached data on the main
thread.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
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
HOME_REFRESH_SECONDS = 2.0


def short_hash(value: Any) -> str:
    """Return ``0x`` + first 6 hex + ``â€¦`` + last 4 hex of a hash."""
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


@dataclass(frozen=True)
class HomeSnapshot:
    """Preformatted dashboard data swapped between the refresher and UI."""

    accounts: int = 0
    height_text: str = "No block"
    hash_text: str = ""
    rate_text: str = PLACEHOLDER
    transactions_text: str = PLACEHOLDER
    fees_text: str = PLACEHOLDER
    hot_text: str = "0 B / Not set"
    cold_text: str = "0 B / Not set"
    chain_text: str = "\u25cf No chain"
    peers_text: str = "0"
    status_text: str = "Offline"


def _pair(
    label: str, value: str, label_width: int, styles: Styles
) -> Row:
    return [
        (label.ljust(label_width) + "  ", styles.muted),
        (value, styles.text),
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
    def __init__(self, refresh_interval: float = HOME_REFRESH_SECONDS) -> None:
        super().__init__(title="ASTREUM")
        self._block_hash: Any = None
        self._block: Any = None
        self._card = RawElement(lines=[])
        self.elements = [self._card]
        self._refresh_interval = refresh_interval
        self._snapshot: Optional[HomeSnapshot] = None
        self._snapshot_version = 0
        self._lock = threading.Lock()
        self._stop_event: Optional[threading.Event] = None
        self._thread: Optional[threading.Thread] = None
        self._lines_key: Optional[Tuple[int, int]] = None

    # -- background refresher -------------------------------------------------

    def start_refresher(self, app) -> None:
        """Start the daemon thread that keeps the dashboard snapshot fresh."""
        if self._thread is not None and self._thread.is_alive():
            return
        stop_event = threading.Event()
        thread = threading.Thread(
            target=self._refresh_loop,
            args=(app, stop_event),
            name="astreum-home-refresher",
            daemon=True,
        )
        self._stop_event = stop_event
        self._thread = thread
        thread.start()

    def stop_refresher(self, timeout: float = 0.5) -> None:
        stop_event = self._stop_event
        thread = self._thread
        if stop_event is not None:
            stop_event.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=timeout)
        self._stop_event = None
        self._thread = None

    def _refresh_loop(self, app, stop_event: threading.Event) -> None:
        interval = self._refresh_interval
        if interval <= 0:
            interval = HOME_REFRESH_SECONDS
        while not stop_event.is_set():
            try:
                snapshot = self._collect_snapshot(app)
            except Exception:
                snapshot = HomeSnapshot()
            with self._lock:
                self._snapshot = snapshot
                self._snapshot_version += 1
            if stop_event.wait(interval):
                break

    # -- rendering ------------------------------------------------------------

    def load_elements(self, app=None, *args, **kwargs):
        if app is None:
            app = kwargs.get("app")
        if app is None:
            return
        cols = max(1, int(getattr(app, "pane_cols", 67) or 0))
        if self._thread is not None and self._thread.is_alive():
            with self._lock:
                snapshot = self._snapshot
                version = self._snapshot_version
            if snapshot is None:
                snapshot = HomeSnapshot()
            key = (version, cols)
            if key != self._lines_key or not self._card.lines:
                self._card.lines = self._lines_from_snapshot(snapshot, cols)
                self._lines_key = key
        else:
            snapshot = self._collect_snapshot(app)
            self._card.lines = self._lines_from_snapshot(snapshot, cols)
            self._lines_key = None
        self.elements = [self._card]

    def render_with_cursor(self, cursor_active: bool = False):
        lines, cursor = super().render_with_cursor(cursor_active)
        if lines and self.title:
            lines[0] = f"{STYLES.heading}{self.title}{RESET}"
        return lines, cursor

    # -- data collection (worker thread, or synchronous without a thread) -----

    def _collect_snapshot(self, app) -> HomeSnapshot:
        node = getattr(app, "node", None)
        latest_hash = getattr(node, "latest_block_hash", None)
        block = self._latest_block(node, latest_hash)
        accounts = len(load_accounts(getattr(app, "data_dir", None)))

        hash_text = short_hash(latest_hash)
        if block is None:
            height_text = "No block"
            rate_text = PLACEHOLDER
            tx_text = PLACEHOLDER
            fee_text = PLACEHOLDER
        else:
            height_text = f"#{block.height:,}"
            rate_text = format_rate_percent(block_discount_rate(block, node))
            tx_text = str(getattr(block, "transaction_count", PLACEHOLDER))
            fee_text = format_fees(block)

        config = getattr(node, "config", None)
        hot_text, cold_text = self._storage_texts(node, config)
        chain_text, peers_text, status_text = self._network_texts(node, config)
        return HomeSnapshot(
            accounts=accounts,
            height_text=height_text,
            hash_text=hash_text,
            rate_text=rate_text,
            transactions_text=tx_text,
            fees_text=fee_text,
            hot_text=hot_text,
            cold_text=cold_text,
            chain_text=chain_text,
            peers_text=peers_text,
            status_text=status_text,
        )

    def _latest_block(self, node, latest_hash):
        if node is None or latest_hash is None:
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

    @staticmethod
    def _storage_texts(node, config) -> Tuple[str, str]:
        hot = getattr(node, "hot_storage_size", None) or 0
        hot_limit = getattr(config, "hot_storage_limit", None)
        cold = getattr(node, "cold_storage_size", None) or 0
        cold_limit = getattr(config, "cold_storage_limit", None)

        def usage(used, limit):
            limit_text = (
                format_bytes(limit) if limit is not None else "Not set"
            )
            return f"{format_bytes(used)} / {limit_text}"

        return usage(hot, hot_limit), usage(cold, cold_limit)

    @staticmethod
    def _network_texts(node, config) -> Tuple[str, str, str]:
        chain = getattr(config, "chain", None)
        name = _network_name(chain) if chain else "No chain"
        peers = len(getattr(node, "peers", None) or ())
        status = (
            "Connected" if getattr(node, "is_connected", False) else "Offline"
        )
        return f"\u25cf {name}", str(peers), status

    # -- card assembly (main thread only) -------------------------------------

    def _lines_from_snapshot(
        self, snap: HomeSnapshot, cols: int
    ) -> List[str]:
        styles = STYLES
        latest_rows: List[Row] = [
            [(snap.height_text, styles.heading)],
            [(snap.hash_text, styles.muted)],
            [],
            _pair("Discount Rate", snap.rate_text, LATEST_LABEL_WIDTH, styles),
            _pair(
                "Transactions",
                snap.transactions_text,
                LATEST_LABEL_WIDTH,
                styles,
            ),
            _pair("Total Fees", snap.fees_text, LATEST_LABEL_WIDTH, styles),
        ]
        noun = "Account" if snap.accounts == 1 else "Accounts"
        accounts_rows: List[Row] = [
            [(f"{snap.accounts} {noun}", styles.selection_bold)],
            [("on this node", styles.selection_muted)],
        ]
        storage_rows: List[Row] = [
            _pair("Hot Storage", snap.hot_text, STORAGE_LABEL_WIDTH, styles),
            _pair("Cold Storage", snap.cold_text, STORAGE_LABEL_WIDTH, styles),
        ]
        network_rows: List[Row] = [
            [(snap.chain_text, styles.text)],
            _pair("Peers", snap.peers_text, NETWORK_LABEL_WIDTH, styles),
            [(snap.status_text, styles.text)],
        ]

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
