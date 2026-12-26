from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from cryptography.hazmat.primitives.asymmetric import ed25519

from astreum import (
    create_transaction,
    format_astre_amount,
    parse_astre_amount,
    send_transaction,
)
from astreum.consensus.block.encoding.decode import get_block_from_storage
from astreum.consensus.block.holders import block_holder
from astreum.consensus.constants import TREASURY_ADDRESS
from astreum.consensus.transaction import TransactionCode
from astreum.consensus.transaction.auth import validator_account_address
from astreum.consensus.transaction.treasury.record import (
    BondType,
    load_user_record,
)
from astreum.expression import NIL, ZERO32, bytes_, link

from ...base import BasePage
from ...cards import (
    BOTTOM_LEFT,
    BOTTOM_RIGHT,
    HORIZONTAL,
    TOP_LEFT,
    TOP_RIGHT,
    VERTICAL,
    build_card,
    render_segments_padded,
)
from ...element import PageElement
from ...styles import RESET, STYLES
from ...tabs import TabStrip

FORM_VALUE_COL = 2
LABEL_WIDTH = 20

TAB_FIELDS = (
    ("Transfer", (("Recipient", "input"), ("Amount", "input"))),
    ("Deposit", (("Amount", "input"),)),
    ("Issue", (("Amount", "input"), ("Bond Type", "option"))),
    ("Coupon", (("Bond Tx ID", "input"), ("Amount", "input"))),
    ("Redeem", (("Bond Tx ID", "input"), ("Amount", "input"))),
    ("Buy", (("Bond Tx ID", "input"), ("Amount", "input"))),
    ("Claim", (("Bond Tx ID", "input"),)),
)
TX_TABS = tuple(name for name, _ in TAB_FIELDS)
TAB_FIELD_MAP = dict(TAB_FIELDS)

CODE_BY_TAB = {
    "Transfer": TransactionCode.TRANSFER,
    "Deposit": TransactionCode.TREASURY_DEPOSIT,
    "Issue": TransactionCode.TREASURY_ISSUE,
    "Coupon": TransactionCode.TREASURY_COUPON,
    "Redeem": TransactionCode.TREASURY_REDEEM,
    "Buy": TransactionCode.TREASURY_BUY,
    "Claim": TransactionCode.TREASURY_CLAIM,
}


@dataclass(frozen=True)
class AccountTarget:
    name: str
    public_key_hex: str
    address: bytes


@dataclass(frozen=True)
class BodySnapshot:
    status: str = "loading"
    error: str = ""
    block_hash: Optional[bytes] = None
    block_height: Optional[int] = None
    chain_id: Optional[int] = None
    balance: int = 0
    counter: int = 0
    code_hash: Optional[bytes] = None
    data_hash: Optional[bytes] = None
    channels_hash: Optional[bytes] = None
    auth_algo: Optional[bytes] = None
    auth_key: Optional[bytes] = None


@dataclass(frozen=True)
class TreasurySnapshot:
    status: str = "waiting"
    error: str = ""
    balance: int = 0
    bonds_root_hash: Optional[bytes] = None
    total_coupons_paid: int = 0
    issued: int = 0
    defaulted: int = 0


def account_target(name: str, public_key_hex: str) -> AccountTarget:
    raw_hex = public_key_hex.strip().removeprefix("0x")
    public_bytes = bytes.fromhex(raw_hex)
    return AccountTarget(
        name=name,
        public_key_hex=raw_hex,
        address=validator_account_address(public_bytes),
    )


def load_body_snapshot(node: Any, address: bytes) -> tuple[BodySnapshot, Any]:
    """Load the account body fields from the latest block without trie scans."""
    head_hash = getattr(node, "latest_block_hash", None)
    if head_hash is None:
        return BodySnapshot(status="error", error="No block loaded."), None
    try:
        block = get_block_from_storage(
            node, head_hash, contact=block_holder(node, head_hash)
        )
    except Exception:
        return BodySnapshot(
            status="error", error="Latest block not loaded yet."
        ), None

    accounts = getattr(block, "accounts", None)
    accounts_hash = getattr(block, "accounts_hash", None)
    if accounts is None or accounts_hash is None or accounts_hash == ZERO32:
        return BodySnapshot(status="error", error="Block has no accounts."), None

    try:
        account = accounts.get_account(address, node)
    except Exception as exc:
        return BodySnapshot(
            status="error", error=f"Failed to load account: {exc}"
        ), None
    if account is None:
        return BodySnapshot(status="error", error="Account not found."), None

    return (
        BodySnapshot(
            status="ready",
            block_hash=getattr(block, "expr_id", None) or head_hash,
            block_height=getattr(block, "height", None),
            chain_id=getattr(block, "chain_id", None),
            balance=account.balance,
            counter=account.counter,
            code_hash=account.code_hash,
            data_hash=account.data_hash,
            channels_hash=account.channels_hash,
            auth_algo=account.auth_algo,
            auth_key=account.auth_key,
        ),
        block,
    )


def load_treasury_snapshot(
    node: Any, block: Any, address: bytes
) -> TreasurySnapshot:
    """Load one treasury user record without enumerating bonds."""
    if block is None:
        return TreasurySnapshot(status="absent")
    accounts = getattr(block, "accounts", None)
    if accounts is None:
        return TreasurySnapshot(status="absent")
    try:
        treasury_account = accounts.get_account(TREASURY_ADDRESS, node)
    except Exception as exc:
        return TreasurySnapshot(
            status="error", error=f"Failed to load treasury: {exc}"
        )
    if treasury_account is None or getattr(treasury_account, "data", None) is None:
        return TreasurySnapshot(status="absent")
    try:
        record = load_user_record(
            node,
            treasury_account.data,
            address,
            contact=getattr(block, "contact", None),
        )
    except Exception as exc:
        return TreasurySnapshot(
            status="error", error=f"Failed to load treasury: {exc}"
        )
    if record is None:
        return TreasurySnapshot(status="absent")
    return TreasurySnapshot(
        status="ready",
        balance=record.balance,
        bonds_root_hash=record.bonds_root_hash,
        total_coupons_paid=record.total_coupons_paid,
        issued=record.issued,
        defaulted=record.defaulted,
    )


def _balanced_chunks(text: str, usable: int) -> list[str]:
    usable = max(1, usable)
    if len(text) <= usable:
        return [text]
    count = (len(text) + usable - 1) // usable
    size = (len(text) + count - 1) // count
    return [text[i : i + size] for i in range(0, len(text), size)]


def _hex_text(value: Optional[bytes]) -> str:
    if value is None:
        return "None"
    return "0x" + value.hex()


class AccountDetailPage(BasePage):
    def __init__(self) -> None:
        super().__init__(title="Account")
        self._width = 67
        self._tabs = TabStrip(TX_TABS)
        self._lock = threading.Lock()
        self._generation = 0
        self._target: Optional[AccountTarget] = None
        self._body = BodySnapshot()
        self._treasury = TreasurySnapshot()
        self._content_version = 0
        self._rendered_version = 0
        self._active_tab = 0
        self._values: dict[str, dict[str, str]] = {}
        self._bond_types: dict[str, str] = {}
        self._reset_form()
        self._rebuild_controls()

    def _reset_form(self) -> None:
        self._active_tab = 0
        self._values = {
            tab: {label: "" for label, kind in fields if kind == "input"}
            for tab, fields in TAB_FIELDS
        }
        self._bond_types = {tab: "Secured" for tab in TX_TABS}

    def load_elements(self, app=None, *args, **kwargs):
        if app is not None:
            cols = getattr(app, "pane_cols", 0)
            if cols and cols > 0:
                self._width = cols

    def _save_current_values(self) -> None:
        if not self.elements:
            return
        tab = TX_TABS[self._active_tab]
        for element in self.elements[1:-1]:
            if element.input is not None:
                self._values[tab][element.label] = " ".join(element.input)
            elif element.options:
                self._bond_types[tab] = element.selected_option or "Secured"

    def _rebuild_controls(self) -> None:
        tab = TX_TABS[self._active_tab]
        controls: list[PageElement] = []
        for label, kind in TAB_FIELD_MAP[tab]:
            if kind == "option":
                options = ["Secured", "Unsecured"]
                selected = options.index(self._bond_types.get(tab, "Secured"))
                controls.append(
                    PageElement(label=label, options=options, selected=selected)
                )
            else:
                value = self._values.get(tab, {}).get(label, "")
                controls.append(PageElement(label=label, input=[value]))
        self.elements = [
            PageElement(label="Tx Type", action=self._cycle_tab),
            *controls,
            PageElement(label="Send", action=self._submit),
        ]
        if not (0 <= self.index < len(self.elements)):
            self.index = 0

    def _step(self, delta: int) -> None:
        count = len(self.elements)
        if count == 0:
            return
        target = self.index + delta
        while 0 <= target < count:
            if self.elements[target].selectable:
                self.index = target
                return
            target += delta

    def _cycle_tab(self, app=None) -> None:
        new_index = min(len(TX_TABS) - 1, self._active_tab + 1)
        if new_index == self._active_tab:
            return
        self._save_current_values()
        self._active_tab = new_index
        self._rebuild_controls()

    def handle_horizontal(self, direction: str) -> bool:
        if self.index != 0 or direction not in ("left", "right"):
            return False
        delta = -1 if direction == "left" else 1
        new_index = max(0, min(len(TX_TABS) - 1, self._active_tab + delta))
        if new_index != self._active_tab:
            self._save_current_values()
            self._active_tab = new_index
            self._rebuild_controls()
        return True

    def open_account(self, app, name: str, public_key_hex: str) -> None:
        target = account_target(name, public_key_hex)
        self._reset_form()
        self.index = 0
        self._rebuild_controls()
        with self._lock:
            self._generation += 1
            generation = self._generation
            self._target = target
            self._body = BodySnapshot(status="loading")
            self._treasury = TreasurySnapshot(status="waiting")
            self._content_version += 1
        self._start_worker(getattr(app, "node", None), target, generation)

    def _start_worker(self, node, target: AccountTarget, generation: int) -> None:
        thread = threading.Thread(
            target=self._run_load,
            args=(generation, node, target.address),
            daemon=True,
            name="astreum-account-detail",
        )
        thread.start()

    def _publish_body(self, generation: int, body: BodySnapshot) -> bool:
        with self._lock:
            if generation != self._generation:
                return False
            self._body = body
            self._content_version += 1
            return True

    def _publish_treasury(
        self, generation: int, treasury: TreasurySnapshot
    ) -> bool:
        with self._lock:
            if generation != self._generation:
                return False
            self._treasury = treasury
            self._content_version += 1
            return True

    def _run_load(self, generation: int, node, address: bytes) -> None:
        body, block = load_body_snapshot(node, address)
        if not self._publish_body(generation, body):
            return
        if body.status != "ready":
            return
        if not self._publish_treasury(
            generation, TreasurySnapshot(status="loading")
        ):
            return
        treasury = load_treasury_snapshot(node, block, address)
        self._publish_treasury(generation, treasury)

    def _refresh(self, app) -> None:
        with self._lock:
            target = self._target
            if target is None:
                return
            self._generation += 1
            generation = self._generation
            self._body = BodySnapshot(status="loading")
            self._treasury = TreasurySnapshot(status="waiting")
            self._content_version += 1
        self._start_worker(getattr(app, "node", None), target, generation)

    def _parse_hex32(self, text: str, label: str) -> bytes:
        value = text.strip()
        if not value:
            raise ValueError(f"{label} is required.")
        raw = value.removeprefix("0x")
        try:
            parsed = bytes.fromhex(raw)
        except ValueError as exc:
            raise ValueError(f"{label} must be valid hex.") from exc
        if len(parsed) != 32:
            raise ValueError(f"{label} must be 32 bytes.")
        return parsed

    def _parse_amount(self, text: str, *, allow_zero: bool) -> int:
        value = text.strip()
        if not value:
            raise ValueError("Amount is required.")
        try:
            amount = parse_astre_amount(value)
        except ValueError as exc:
            raise ValueError(f"Invalid amount: {value}") from exc
        if allow_zero:
            if amount < 0:
                raise ValueError("Amount must be zero or greater.")
        elif amount <= 0:
            raise ValueError("Amount must be greater than zero.")
        return amount

    def _private_key(self, data_dir: Path, name: str):
        path = data_dir / "accounts" / f"{name}.txt"
        private_hex = path.read_text().strip()
        private_bytes = bytes.fromhex(private_hex.removeprefix("0x"))
        return ed25519.Ed25519PrivateKey.from_private_bytes(private_bytes)

    def _submit(self, app=None) -> None:
        if app is None:
            return
        with self._lock:
            body = self._body
            target = self._target
        if target is None:
            return
        if body.status != "ready":
            app.flash("Body details are not loaded yet.", "error")
            return

        self._save_current_values()
        tab = TX_TABS[self._active_tab]
        values = self._values[tab]
        try:
            if tab == "Transfer":
                recipient = self._parse_hex32(
                    values.get("Recipient", ""), "Recipient"
                )
                amount = self._parse_amount(
                    values.get("Amount", ""), allow_zero=True
                )
            elif tab == "Claim":
                recipient = TREASURY_ADDRESS
                amount = 0
            else:
                recipient = TREASURY_ADDRESS
                amount = self._parse_amount(
                    values.get("Amount", ""), allow_zero=False
                )

            bond_id: Optional[bytes] = None
            if tab in ("Coupon", "Redeem", "Buy", "Claim"):
                bond_id = self._parse_hex32(
                    values.get("Bond Tx ID", ""), "Bond Tx ID"
                )
        except ValueError as exc:
            app.flash(str(exc), "error")
            return

        try:
            private_key = self._private_key(app.data_dir, target.name)
        except (OSError, ValueError) as exc:
            app.flash(f"Failed to load account key: {exc}", "error")
            return

        kwargs: dict[str, Any] = {
            "chain_id": body.chain_id,
            "sender": target.address,
            "counter": body.counter,
            "recipient": recipient,
            "code": CODE_BY_TAB[tab],
            "amount": amount,
            "cost_limit": 0,
            "base_fee": 1,
            "secret_key": private_key,
        }
        if tab == "Issue":
            bond_type = self._bond_types.get(tab, "Secured")
            kwargs["bond_type"] = (
                BondType.SECURED
                if bond_type == "Secured"
                else BondType.UNSECURED
            )
        elif tab in ("Coupon", "Redeem"):
            kwargs["bond_transaction_id"] = bond_id
        elif tab in ("Buy", "Claim"):
            kwargs["data"] = link(bytes_(bond_id), NIL)

        try:
            tx = create_transaction(**kwargs)
            tx_hash = send_transaction(app.node, tx)
        except Exception as exc:
            app.flash(f"Send failed: {exc}", "error")
            return

        tx_hex = (
            tx_hash.hex() if isinstance(tx_hash, (bytes, bytearray)) else str(tx_hash)
        )
        app.flash(f"Transaction sent: 0x{tx_hex[:16]}", "success")
        for label, kind in TAB_FIELD_MAP[tab]:
            if kind == "input":
                self._values[tab][label] = ""
        self._rebuild_controls()
        self._refresh(app)

    def _snapshots(self):
        with self._lock:
            return self._target, self._body, self._treasury

    def _snapshots_with_version(self):
        with self._lock:
            version = self._content_version
            self._rendered_version = version
            return self._target, self._body, self._treasury, version

    def poll(self, app=None, now=None) -> bool:
        with self._lock:
            return self._content_version != self._rendered_version

    def _body_rows(self, body: BodySnapshot, usable: int, styles) -> list:
        if body.status == "loading":
            return [[("Loading body...", styles.muted)]]
        if body.status != "ready":
            return [[(body.error or "Failed to load body.", styles.text)]]
        rows = [
            [
                (f"{'Balance':<{LABEL_WIDTH}}", styles.muted),
                (format_astre_amount(body.balance), styles.text),
            ],
            [
                (f"{'Counter':<{LABEL_WIDTH}}", styles.muted),
                (str(body.counter), styles.text),
            ],
        ]
        rows.extend(self._hash_rows("Code Hash", body.code_hash, usable, styles))
        rows.extend(self._hash_rows("Data Hash", body.data_hash, usable, styles))
        rows.extend(
            self._hash_rows("Channels Hash", body.channels_hash, usable, styles)
        )
        rows.extend(self._hash_rows("Auth Algo", body.auth_algo, usable, styles))
        if body.auth_key is None:
            rows.append(
                [
                    (f"{'Auth Key':<{LABEL_WIDTH}}", styles.muted),
                    ("None", styles.text),
                ]
            )
        else:
            rows.extend(self._hash_rows("Auth Key", body.auth_key, usable, styles))
        return rows

    def _hash_rows(self, label: str, value: Optional[bytes], usable: int, styles):
        rows = [[(label, styles.muted)]]
        for chunk in _balanced_chunks(_hex_text(value), max(1, usable - 2)):
            rows.append([("  " + chunk, styles.text)])
        return rows

    def _treasury_rows(
        self, treasury: TreasurySnapshot, usable: int, styles
    ) -> list:
        if treasury.status == "waiting":
            return [[("Waiting for body...", styles.muted)]]
        if treasury.status == "loading":
            return [[("Loading treasury...", styles.muted)]]
        if treasury.status == "absent":
            return [[("No treasury record.", styles.muted)]]
        if treasury.status != "ready":
            return [[(treasury.error or "Failed to load treasury.", styles.text)]]
        rows = [
            [
                (f"{'Stake Balance':<{LABEL_WIDTH}}", styles.muted),
                (format_astre_amount(treasury.balance), styles.text),
            ],
            [
                (f"{'Total Coupons Paid':<{LABEL_WIDTH}}", styles.muted),
                (format_astre_amount(treasury.total_coupons_paid), styles.text),
            ],
            [
                (f"{'Issued':<{LABEL_WIDTH}}", styles.muted),
                (format_astre_amount(treasury.issued), styles.text),
            ],
            [
                (f"{'Defaulted':<{LABEL_WIDTH}}", styles.muted),
                (format_astre_amount(treasury.defaulted), styles.text),
            ],
        ]
        if treasury.bonds_root_hash is None:
            rows.append(
                [
                    (f"{'Bonds Root Hash':<{LABEL_WIDTH}}", styles.muted),
                    ("None", styles.text),
                ]
            )
        else:
            rows.extend(
                self._hash_rows(
                    "Bonds Root Hash",
                    treasury.bonds_root_hash,
                    usable,
                    styles,
                )
            )
        return rows

    def render_with_cursor(self, cursor_active: bool = False):
        self.ensure_focus()
        styles = STYLES
        width = max(8, self._width)
        inner = width - 2
        usable = max(1, width - 4)
        target, body, treasury, _ = self._snapshots_with_version()

        lines: list[str] = []
        if target is not None:
            lines.append(f"{styles.heading}{target.name}{RESET}")
            for chunk in _balanced_chunks("0x" + target.public_key_hex, width):
                lines.append(f"{styles.muted}{chunk}{RESET}")
        else:
            lines.append(f"{styles.heading}Account{RESET}")
        lines.append("")

        lines.extend(
            build_card(
                width,
                "BODY DETAILS",
                self._body_rows(body, usable, styles),
                styles=styles,
            )
        )
        lines.append("")
        lines.extend(
            build_card(
                width,
                "TREASURY DETAILS",
                self._treasury_rows(treasury, usable, styles),
                styles=styles,
            )
        )
        border = styles.border
        top_rule = HORIZONTAL * inner
        lines.append("")
        lines.append(f"{styles.heading}Send a Transaction{RESET}")
        tab_top = len(lines)
        lines.extend(
            self._tabs.render(usable, self._active_tab, styles)
        )
        spans: list[tuple[int, int]] = [(tab_top, len(lines) - 1)]
        lines.append("")

        lines.append(f"{border}{TOP_LEFT}{top_rule}{TOP_RIGHT}{RESET}")

        cursor_pos = None
        controls = self.elements[1:-1]
        for offset, element in enumerate(controls, start=1):
            focused = self.index == offset
            label_style = styles.heading if focused else styles.muted
            label_row = len(lines)
            lines.append(
                f"{border}{VERTICAL}{RESET} "
                f"{render_segments_padded([(element.label, label_style)], usable)} "
                f"{RESET}{border}{VERTICAL}{RESET}"
            )
            if element.options:
                choices = "  ".join(
                    f"[{'x' if i == element.selected else ' '}] {name}"
                    for i, name in enumerate(element.options)
                )
                value = choices
                value_style = styles.heading if focused else styles.text
            else:
                value = " ".join(element.input) if element.input else ""
                value_style = styles.heading if focused else styles.text
            value_row = len(lines)
            lines.append(
                f"{border}{VERTICAL}{RESET} "
                f"{render_segments_padded([(value, value_style)], usable)} "
                f"{RESET}{border}{VERTICAL}{RESET}"
            )
            spans.append((label_row, value_row))
            if (
                cursor_active
                and focused
                and element.input is not None
                and not element.options
            ):
                row, col = element.input_index
                row = max(0, min(row, len(element.input) - 1))
                col = max(0, min(col, len(element.input[row])))
                text_offset = (
                    sum(len(line) for line in element.input[:row])
                    + row
                    + col
                )
                cursor_pos = (value_row, FORM_VALUE_COL + text_offset)

        send_focused = self.index == len(self.elements) - 1
        send_row = len(lines)
        lines.append(
            f"{border}{VERTICAL}{RESET} "
            f"{render_segments_padded([('[>] Send', styles.heading if send_focused else styles.muted)], usable)} "
            f"{RESET}{border}{VERTICAL}{RESET}"
        )
        spans.append((send_row, send_row))
        lines.append(f"{border}{BOTTOM_LEFT}{top_rule}{BOTTOM_RIGHT}{RESET}")

        self.element_spans = spans
        return lines, cursor_pos
