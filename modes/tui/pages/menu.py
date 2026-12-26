"""Home view: a compact monochrome dashboard.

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

from ..base import BasePage
from ..cards import build_card, build_strip
from ..element import RawElement
from ..globe import GLOBE_LINES, GLOBE_WIDTH
from ..greetings import GreetingRotator
from ..styles import RESET, STYLES, Styles
from .accounts.list import load_accounts
from .storage import PLACEHOLDER, format_bytes

Segment = Tuple[str, str]
Row = Sequence[Segment]

LATEST_LABEL_WIDTH = 13
STORAGE_LABEL_WIDTH = 12
NETWORK_LABEL_WIDTH = 8
TWO_COLUMN_MIN = 66
COLUMN_GAP = 2
GLOBE_GAP = 2
MIN_STORAGE_WIDTH = 34
HOME_REFRESH_SECONDS = 2.0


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
    peers_text: str = "0"
    upload_text: str = "0 B"
    download_text: str = "0 B"
    relay_text: str = "Not set"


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
    def __init__(
        self,
        refresh_interval: float = HOME_REFRESH_SECONDS,
        clock=None,
    ) -> None:
        super().__init__(title="")
        self._block_hash: Any = None
        self._block: Any = None
        self._card = RawElement(lines=[])
        self.elements = [self._card]
        self._refresh_interval = refresh_interval
        self._snapshot: Optional[HomeSnapshot] = None
        self._snapshot_version = 0
        self._drawn_snapshot_version = 0
        self._lock = threading.Lock()
        self._stop_event: Optional[threading.Event] = None
        self._thread: Optional[threading.Thread] = None
        self._lines_key: Optional[Tuple[int, int, int]] = None
        self._greeter = GreetingRotator(clock=clock)
        self._heading: Optional[str] = None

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
        self._greeter.set_first_boot(bool(getattr(app, "first_boot", False)))
        if self._heading is None:
            self._heading = self._greeter.on_enter()
        cols = max(1, int(getattr(app, "pane_cols", 67) or 0))
        if self._thread is not None and self._thread.is_alive():
            with self._lock:
                snapshot = self._snapshot
                version = self._snapshot_version
            if snapshot is None:
                snapshot = HomeSnapshot()
            key = (version, cols, STYLES.revision)
            if key != self._lines_key or not self._card.lines:
                self._card.lines = self._lines_from_snapshot(snapshot, cols)
                self._lines_key = key
                with self._lock:
                    self._drawn_snapshot_version = version
        else:
            snapshot = self._collect_snapshot(app)
            self._card.lines = self._lines_from_snapshot(snapshot, cols)
            self._lines_key = None
        self.elements = [self._card]

    def poll(self, app=None, now=None) -> bool:
        thread = self._thread
        if thread is None or not thread.is_alive():
            return False
        with self._lock:
            return self._snapshot_version != self._drawn_snapshot_version

    def on_enter(self, app=None) -> None:
        """Advance the greeting when the user returns to Home."""
        self._heading = self._greeter.on_enter()

    def render_with_cursor(self, cursor_active: bool = False):
        lines, cursor = super().render_with_cursor(cursor_active)
        if self._heading is None:
            self._heading = self._greeter.on_enter()
        heading = f"{STYLES.heading}{self._heading}{RESET}"
        lines = [heading, ""] + lines
        self.element_spans = [
            (start + 2, end + 2) for start, end in self.element_spans
        ]
        if cursor is not None:
            cursor = (cursor[0] + 2, cursor[1])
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
        peers_text, upload_text, download_text, relay_text = self._network_texts(
            node
        )
        return HomeSnapshot(
            accounts=accounts,
            height_text=height_text,
            hash_text=hash_text,
            rate_text=rate_text,
            transactions_text=tx_text,
            fees_text=fee_text,
            hot_text=hot_text,
            cold_text=cold_text,
            peers_text=peers_text,
            upload_text=upload_text,
            download_text=download_text,
            relay_text=relay_text,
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
    def _network_texts(node) -> Tuple[str, str, str, str]:
        peers = getattr(node, "peers", None) or {}
        if hasattr(peers, "values"):
            peer_list = list(peers.values())
        else:
            peer_list = list(peers)
        upload = 0
        download = 0
        for peer in peer_list:
            upload += int(getattr(peer, "total_network_upload", 0) or 0)
            download += int(getattr(peer, "total_network_download", 0) or 0)
        relay = getattr(node, "relay_ip_address", None) or "Not set"
        return (
            str(len(peer_list)),
            format_bytes(upload),
            format_bytes(download),
            str(relay),
        )

    # -- card assembly (main thread only) -------------------------------------

    def _latest_card(
        self, latest_rows: List[Row], width: int, styles: Styles
    ) -> List[str]:
        usable = max(1, width - 4)
        left_needed = max(
            (sum(len(text) for text, _ in row) for row in latest_rows),
            default=0,
        )
        if usable < left_needed + GLOBE_GAP + GLOBE_WIDTH:
            return build_card(width, "LATEST BLOCK", latest_rows, styles=styles)
        left_w = usable - GLOBE_GAP - GLOBE_WIDTH
        height = max(len(latest_rows), len(GLOBE_LINES))
        combined: List[Row] = []
        for index in range(height):
            row: List[Segment] = (
                list(latest_rows[index]) if index < len(latest_rows) else []
            )
            used = sum(len(text) for text, _ in row)
            if used < left_w:
                row.append((" " * (left_w - used), ""))
            if index < len(GLOBE_LINES):
                row.append((" " * GLOBE_GAP, ""))
                row.append((GLOBE_LINES[index], styles.text))
            combined.append(row)
        return build_card(width, "LATEST BLOCK", combined, styles=styles)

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
        storage_rows: List[Row] = [
            _pair("Hot Storage", snap.hot_text, STORAGE_LABEL_WIDTH, styles),
            _pair("Cold Storage", snap.cold_text, STORAGE_LABEL_WIDTH, styles),
        ]
        network_rows: List[Row] = [
            _pair("Peers", snap.peers_text, NETWORK_LABEL_WIDTH, styles),
            _pair("Upload", snap.upload_text, NETWORK_LABEL_WIDTH, styles),
            _pair("Download", snap.download_text, NETWORK_LABEL_WIDTH, styles),
            _pair("Relay", snap.relay_text, NETWORK_LABEL_WIDTH, styles),
        ]

        width = max(8, cols)
        accounts_strip = build_strip(
            width,
            [(f"{snap.accounts} {noun}", styles.selection_bold)],
            [("on this node", styles.selection_muted)],
            styles=styles,
        )
        if cols >= TWO_COLUMN_MIN:
            lines = self._latest_card(latest_rows, cols, styles)
            lines.append("")
            lines.extend(accounts_strip)
            lines.append("")
            storage_w = max(MIN_STORAGE_WIDTH, (cols - COLUMN_GAP) // 2)
            network_w = cols - COLUMN_GAP - storage_w
            row_count = max(len(storage_rows), len(network_rows))
            storage_rows = storage_rows + [[] for _ in range(row_count - len(storage_rows))]
            network_rows = network_rows + [[] for _ in range(row_count - len(network_rows))]
            storage = build_card(
                storage_w, "STORAGE", storage_rows, styles=styles
            )
            network = build_card(
                network_w, "NETWORK", network_rows, styles=styles
            )
            lines.extend(
                _join_columns(storage, network, storage_w, network_w)
            )
            return lines

        lines = self._latest_card(latest_rows, width, styles)
        lines.append("")
        lines.extend(accounts_strip)
        for card in (
            build_card(width, "STORAGE", storage_rows, styles=styles),
            build_card(width, "NETWORK", network_rows, styles=styles),
        ):
            lines.append("")
            lines.extend(card)
        return lines
