from __future__ import annotations

from typing import Any, List, Optional, Tuple

from astreum import format_astre_amount
from astreum.storage.workers.claim_schedule import claim_cost, profit_floor

from ..base import BasePage
from ..element import PageElement
from ..styles import RESET, STYLES

LABEL_WIDTH = 21
TRACKING_OFF = "Tracking is off."
PLACEHOLDER = "Not measured"


def format_bytes(n: int) -> str:
    """Return a byte count in B, KB, MB or GB (base 1000, one decimal place)."""
    if n < 1000:
        return f"{n} B"
    for unit, size in (("GB", 10**9), ("MB", 10**6), ("KB", 10**3)):
        if n >= size:
            return f"{n / size:.1f} {unit}"
    return f"{n} B"


def format_discount_rate(rate: float) -> str:
    """Return a per-block discount rate as a fraction and a percent."""
    if 0 < rate < 1e-8:
        return f"{rate:.3e} /block ({rate * 100:.3e} %/block)"
    return f"{rate:.8f} /block ({rate * 100:.6f} %/block)"


def _rows(rows: List[Tuple[str, Any]]) -> str:
    return "\n".join(f"{label:<{LABEL_WIDTH}}{value}" for label, value in rows)


def _signed_amount(amount: int) -> str:
    if amount < 0:
        return "-" + format_astre_amount(-amount)
    return format_astre_amount(amount)


class _TextElement(PageElement):
    """A disabled element that draws only its body, with no label line."""

    def __init__(self, text: str) -> None:
        super().__init__(label="", body=text, enabled=False)

    def render(self, focus: bool = False) -> List[str]:
        return [
            f"  {STYLES.text}{line}{RESET}" if line else "  "
            for line in self.body.split("\n")
        ]


class StoragePage(BasePage):
    def __init__(self) -> None:
        super().__init__(title="Storage", elements=[])
        self._last_height: Optional[int] = None

    def load_elements(self, app: "App", *args, **kwargs):
        node = app.node
        config = getattr(node, "config", None)
        tracker = getattr(app, "tx_tracker", None)
        stats = tracker.stats() if tracker is not None else None
        self.elements = [
            *self._section("ROLE", self._role(node, config)),
            *self._section("SPACE", self._space(node, config)),
            *self._section("CLAIM WORKER", self._worker(node)),
            *self._section("INDEX", self._index(node)),
            *self._section("CLAIMS", self._claims(stats)),
            *self._section("EARNINGS", self._earnings(stats)),
            *self._section(
                "PROFITABILITY (CONFIG)", self._profit_config(node, config)
            ),
            *self._section(
                "PROFITABILITY (CURRENT)", self._profit_current(node)
            ),
            *self._section(
                "BOND AUTOMATION", self._bond_automation(node, config)
            ),
            *self._section("BOND BOOK", self._bond_book(node)),
        ]

    @staticmethod
    def _section(title: str, body: str) -> List[PageElement]:
        return [
            PageElement(label=title, header=True),
            _TextElement(body),
        ]

    @staticmethod
    def _role(node, config) -> str:
        provider = getattr(node, "is_storage_provider", False)
        folder = getattr(config, "cold_storage_path", None)
        return _rows(
            [
                ("Long Term Provider", "On" if provider else "Off"),
                ("Cold Storage Folder", folder or "Disabled"),
            ]
        )

    @staticmethod
    def _space(node, config) -> str:
        def usage(size_name: str, limit_name: str) -> str:
            used = getattr(node, size_name, None) or 0
            limit = getattr(config, limit_name, None)
            limit_text = format_bytes(limit) if limit is not None else "Not set"
            return f"{format_bytes(used)} / {limit_text}"

        return _rows(
            [
                ("Hot Storage", usage("hot_storage_size", "hot_storage_limit")),
                ("Cold Storage", usage("cold_storage_size", "cold_storage_limit")),
            ]
        )

    @staticmethod
    def _worker(node) -> str:
        band = getattr(node, "storage_claim_band", None)
        rate = getattr(node, "storage_claim_hash_rate", None)
        delay = getattr(node, "storage_claim_inclusion_delay", None)
        status = getattr(node, "storage_claim_status", None) or {}

        fair = status.get("fair_interval")
        fair_text = str(fair) if fair is not None else PLACEHOLDER
        due = status.get("queue_min_due")
        eta = status.get("next_due_eta_blocks")
        if due is not None:
            due_text = f"#{due}"
            if eta is not None:
                due_text += f" (in ~{eta} blocks)"
        else:
            due_text = PLACEHOLDER
        queue_len = status.get("queue_len")
        queue_text = str(queue_len) if queue_len is not None else PLACEHOLDER
        in_flight = status.get("in_flight")
        if in_flight:
            in_flight_text = (
                f"{in_flight.get('status')} at #{in_flight.get('sent_height')} "
                f"(age {in_flight.get('age_blocks')} blocks, "
                f"tries {in_flight.get('attempts')})"
            )
        elif in_flight is None and "in_flight" in status:
            in_flight_text = "None"
        else:
            in_flight_text = PLACEHOLDER
        build_total = status.get("build_total")
        build_done = status.get("build_done")
        build_elapsed = status.get("build_elapsed_s")
        if build_total:
            build_text = (
                f"{build_done}/{build_total} "
                f"({build_elapsed:.1f} s)" if build_elapsed is not None else f"{build_done}/{build_total}"
            )
        else:
            build_text = PLACEHOLDER
        record_time = getattr(node, "storage_claim_record_ema", None)
        record_text = (
            f"{record_time:.2f} s" if record_time is not None else PLACEHOLDER
        )
        proof = getattr(node, "storage_claim_proof_ema", None)
        pow_time = getattr(node, "storage_claim_pow_ema", None)
        if proof is not None or pow_time is not None:
            proof_text = (
                f"{proof:.2f} s / "
                f"{pow_time:.2f} s" if proof is not None and pow_time is not None
                else (f"{proof:.2f} s / {PLACEHOLDER}" if proof is not None else f"{PLACEHOLDER} / {pow_time:.2f} s")
            )
        else:
            proof_text = PLACEHOLDER
        drop_reason = status.get("last_drop_reason")
        return _rows(
            [
                ("Band", band if band is not None else "Not set"),
                ("Hash Rate", f"{rate:.1f} /s" if rate else "Not measured"),
                ("Inclusion Delay", f"{delay} blocks" if delay is not None else "Not measured"),
                ("Fair Interval", fair_text),
                ("Next Due", due_text),
                ("Queue Depth", queue_text),
                ("In-Flight", in_flight_text),
                ("Build", build_text),
                ("Record Read", record_text),
                ("Proof / PoW", proof_text),
                ("Last Drop", drop_reason or PLACEHOLDER),
            ]
        )

    def _index(self, node) -> str:
        block = getattr(node, "latest_block", None)
        height = getattr(block, "height", None)
        if height is not None:
            self._last_height = height
        shown_height = height if height is not None else self._last_height
        announce = getattr(node, "startup_announce", None)
        if not getattr(node, "is_storage_provider", False):
            announce_text = "Off"
        elif announce is None:
            announce_text = "Waiting"
        elif announce == "done":
            announce_text = "Done"
        else:
            announce_text = "Running"
        queued = getattr(node, "new_record_ids", None)
        return _rows(
            [
                ("Latest Block", f"#{shown_height}" if shown_height is not None else "Not loaded"),
                ("Peers", len(getattr(node, "peers", None) or ())),
                ("Index Entries", len(getattr(node, "storage_index", None) or ())),
                ("Known Providers", len(getattr(node, "storage_providers", None) or ())),
                ("Index Requested", "Yes" if getattr(node, "index_requested", False) else "No"),
                ("Startup Announce", announce_text),
                ("New Records Queued", len(queued) if queued is not None else "Off"),
            ]
        )

    @staticmethod
    def _claims(stats) -> str:
        if stats is None:
            return TRACKING_OFF
        return _rows(
            [
                ("Sent", stats.sent),
                ("Succeeded", stats.succeeded),
                ("Failed", stats.failed),
                ("Not Included", stats.not_included),
                ("Stale", stats.stale),
                ("Waiting for Check", stats.waiting),
                (
                    "Next Check",
                    f"#{stats.next_check_height}"
                    if stats.next_check_height is not None
                    else "None",
                ),
            ]
        )

    @staticmethod
    def _earnings(stats) -> str:
        if stats is None:
            return TRACKING_OFF
        text = _rows(
            [
                ("Earned", format_astre_amount(stats.earned)),
                ("Fees Paid", format_astre_amount(stats.fees)),
                ("Net", _signed_amount(stats.net)),
            ]
        )
        window: Optional[int] = stats.check_window
        if window is not None:
            text += f"\nChecks run {window} blocks after a claim is sent."
        return text

    @staticmethod
    def _profit_config(node, config) -> str:
        snapshot = getattr(node, "storage_profitability", None)
        target = getattr(config, "storage_target_return", None)
        if target is None:
            target_text = PLACEHOLDER
        else:
            per_year = ((1 + target / 100) ** 365 - 1) * 100
            target_text = f"{target:.4f} %/day ({per_year:.2f} %/yr)"

        if snapshot is None:
            floor_text = PLACEHOLDER
        else:
            floor_text = f"{profit_floor(max(1, snapshot.get('income_block', 0)), snapshot.get('service_block', 0))} blocks"

        band = getattr(node, "storage_claim_band", 1) or 1
        bytes_per_claim = getattr(node, "storage_claim_bytes_per_claim", 0) or 0
        bid = getattr(node, "storage_claim_bid", 1) or 1
        try:
            cost_text = format_astre_amount(claim_cost(bid, bytes_per_claim, band))
        except Exception:
            cost_text = PLACEHOLDER

        if snapshot is None:
            proofs_text = PLACEHOLDER
        else:
            proofs_text = str(snapshot.get("proofs_budget", PLACEHOLDER))

        blocks = getattr(node, "storage_blocks_per_day", None)
        blocks_text = PLACEHOLDER if blocks is None else f"{blocks:.1f}"

        return _rows(
            [
                ("Target Return", target_text),
                ("Profit Floor", floor_text),
                ("Cost / Claim", cost_text),
                ("Proofs / Claim", proofs_text),
                ("Blocks / Day", blocks_text),
            ]
        )

    @staticmethod
    def _profit_current(node) -> str:
        snapshot = getattr(node, "storage_profitability", None)

        def measured(key, fmt=lambda value: str(value)):
            if snapshot is None:
                return PLACEHOLDER
            value = snapshot.get(key)
            if value is None:
                return PLACEHOLDER
            return fmt(value)

        def astre(key):
            # Release 0.66.6 published float day totals; accept both int and
            # float snapshot values until the next library release.
            return measured(key, lambda value: format_astre_amount(int(value)))

        balance = snapshot.get("balance", 0) if snapshot is not None else 0
        if snapshot is None:
            growth_text = PLACEHOLDER
        elif not balance:
            growth_text = "no balance yet"
        else:
            growth_text = f"{snapshot.get('growth', 0.0):.4f} %/day"

        return _rows(
            [
                ("Discount Rate", measured("discount_rate", format_discount_rate)),
                ("Held Records", measured("held_records")),
                ("Held Bytes", measured("held_bytes", format_bytes)),
                ("Income / Block", astre("income_block")),
                ("Service / Block", astre("service_block")),
                ("Income / Day", astre("income_day")),
                ("Service / Day", astre("service_day")),
                ("Stable Income / Day", astre("stable_income_day")),
                ("At-Risk Income / Day", astre("at_risk_income_day")),
                ("Lanes At Risk", measured("lanes_at_risk")),
                ("Lane Losses", measured("lane_losses")),
                (
                    "Avg Lane Lifetime",
                    measured(
                        "avg_lane_lifetime",
                        lambda value: f"{value} blocks" if value else PLACEHOLDER,
                    ),
                ),
                (
                    "Avg Lane Lifetime (s)",
                    measured(
                        "avg_lane_lifetime_seconds",
                        lambda value: f"{value} s" if value else PLACEHOLDER,
                    ),
                ),
                ("Account Balance", astre("balance")),
                ("Balance Growth", growth_text),
                (
                    "Target Return",
                    measured("target_return", lambda value: f"{value:.4f} %/day"),
                ),
                ("Verdict", measured("verdict")),
                ("Target Gap", astre("target_gap")),
                ("Face Value", astre("face_value")),
                ("Arrears", astre("arrears")),
                ("Bond Price", astre("bond_price")),
            ]
        )

    @staticmethod
    def _bond_automation(node, config) -> str:
        snapshot = getattr(node, "storage_profitability", None)
        autopay = "On" if getattr(config, "storage_bond_autopay", False) else "Off"

        def measured(key, fmt=lambda value: str(value)):
            if snapshot is None:
                return PLACEHOLDER
            value = snapshot.get(key)
            return PLACEHOLDER if value is None else fmt(value)

        return _rows(
            [
                ("Autopay", autopay),
                (
                    "Runway Target",
                    measured(
                        "target_runway", lambda value: f"{int(value)} blocks"
                    ),
                ),
                (
                    "Worst Runway",
                    measured(
                        "worst_runway", lambda value: f"{int(value)} blocks"
                    ),
                ),
            ]
        )

    @staticmethod
    def _bond_book(node) -> str:
        snapshot = getattr(node, "storage_profitability", None)
        rows = snapshot.get("bond_rows") if snapshot is not None else None
        if not rows:
            return "No open bonds."

        lines: List[str] = []
        for row in rows:
            bond_id = row.get("bond_id")
            if isinstance(bond_id, (bytes, bytearray)):
                label = bytes(bond_id).hex()[:8]
            else:
                label = str(bond_id)
            price = row.get("redemption_price")
            break_even = row.get("redemption_break_even")
            lifetime = row.get("expected_life")
            redeem_cost = row.get("redeem_cost")
            redeem = "yes" if row.get("redeem") else "no"
            if redeem_cost is not None:
                redeem += f" (cost {format_astre_amount(int(redeem_cost))})"
            parts = [
                f"face value {format_astre_amount(int(row.get('face_value', 0)))}",
                (
                    "coupon "
                    f"{format_astre_amount(int(row.get('coupon_per_block', 0)))}"
                    "/block"
                ),
                f"runway {int(row.get('runway', 0))} blocks",
                "price "
                + (
                    "unknown"
                    if price is None
                    else format_astre_amount(int(price))
                ),
                "break-even "
                + (
                    "unknown"
                    if break_even is None
                    else f"{float(break_even):.1f} blocks"
                ),
                "life "
                + (
                    "unknown"
                    if lifetime is None
                    else f"{int(lifetime)} blocks"
                ),
                "redeem " + redeem,
            ]
            lines.append(f"{label}: " + "; ".join(parts))
        return "\n".join(lines)
