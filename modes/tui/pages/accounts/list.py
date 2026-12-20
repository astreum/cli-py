import re
from pathlib import Path
from typing import Optional

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from ...base import BasePage
from ...cards import (
    BOTTOM_LEFT,
    BOTTOM_RIGHT,
    HORIZONTAL,
    TOP_LEFT,
    TOP_RIGHT,
    VERTICAL,
    render_segments_padded,
)
from ...element import PageElement
from ...styles import RESET, STYLES

FORM_VALUE_COL = 2


def slugify(name: str) -> str:
    cleaned = re.sub(r"\s+", "_", name.strip())
    slug = re.sub(r"[^0-9a-zA-Z_-]+", "_", cleaned)
    slug = slug.strip("_")
    if not slug:
        slug = "account"
    return slug


def load_accounts(data_dir: Optional[Path]) -> list[tuple[str, str]]:
    """Return (display_name, short_public_hex) pairs for detected accounts."""
    if data_dir is None:
        return []

    accounts_dir = data_dir / "accounts"
    if not accounts_dir.exists():
        return []

    entries: list[tuple[str, str]] = []
    for account_file in sorted(accounts_dir.glob("*.txt")):
        try:
            private_hex = account_file.read_text().strip()
            private_bytes = bytes.fromhex(private_hex.removeprefix("0x"))
        except (OSError, ValueError):
            continue
        try:
            private_key = ed25519.Ed25519PrivateKey.from_private_bytes(private_bytes)
            public_key = private_key.public_key()
            public_bytes = public_key.public_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PublicFormat.Raw,
            )
        except ValueError:
            continue

        display_name = account_file.stem
        full_hex = public_bytes.hex()
        entries.append((display_name, full_hex))

    return entries


def _form_card(width: int, rows) -> list[str]:
    width = max(8, width)
    inner = width - 2
    usable = max(1, width - 4)
    styles = STYLES
    border = styles.text
    rule = HORIZONTAL * inner
    lines = [f"{border}{TOP_LEFT}{rule}{TOP_RIGHT}{RESET}"]
    for segments in rows:
        body = render_segments_padded(segments, usable)
        lines.append(
            f"{border}{VERTICAL}{RESET} {body} {RESET}{border}{VERTICAL}{RESET}"
        )
    lines.append(f"{border}{BOTTOM_LEFT}{rule}{BOTTOM_RIGHT}{RESET}")
    return lines


def _account_card(width: int, name: str, chunks: list[str], focused: bool):
    width = max(8, width)
    inner = width - 2
    usable = max(1, width - 4)
    styles = STYLES
    if focused:
        lines = [f"{styles.selection}{' ' * width}{RESET}"]
        lines.append(
            f"{styles.selection}  {render_segments_padded([(name, styles.selection_bold)], usable)}  {RESET}"
        )
        for chunk in chunks:
            lines.append(
                f"{styles.selection}  {render_segments_padded([(chunk, styles.selection)], usable)}  {RESET}"
            )
        lines.append(f"{styles.selection}{' ' * width}{RESET}")
        return lines

    border = styles.border
    top_rule = HORIZONTAL * inner
    lines = [f"{border}{TOP_LEFT}{top_rule}{TOP_RIGHT}{RESET}"]
    lines.append(
        f"{border}{VERTICAL}{RESET} "
        f"{render_segments_padded([(name, styles.muted)], usable)} "
        f"{RESET}{border}{VERTICAL}{RESET}"
    )
    for chunk in chunks:
        lines.append(
            f"{border}{VERTICAL}{RESET} "
            f"{render_segments_padded([(chunk, styles.text)], usable)} "
            f"{RESET}{border}{VERTICAL}{RESET}"
        )
    lines.append(f"{border}{BOTTOM_LEFT}{top_rule}{BOTTOM_RIGHT}{RESET}")
    return lines


class AccountListPage(BasePage):
    def __init__(self) -> None:
        super().__init__(title="Accounts")
        self._width = 67

    def load_elements(self, app=None, *args, **kwargs):
        if app is not None:
            cols = getattr(app, "pane_cols", 0)
            if cols and cols > 0:
                self._width = cols
        if self.elements == []:
            data_dir = getattr(app, "data_dir", None) if app is not None else None
            self._rebuild(load_accounts(data_dir))

    def _rebuild(self, accounts: list[tuple[str, str]]) -> None:
        self.elements = [
            PageElement(label="Name", input=[""]),
            PageElement(label="Create Account", action=self.handle_submit),
            *[
                PageElement(
                    label=name,
                    body=f"0x{pub_hex}",
                    action=(
                        lambda app, n=name, p=pub_hex: self._open_account(
                            app, n, p
                        )
                    ),
                )
                for name, pub_hex in accounts
            ],
        ]
        self.index = 0

    def _open_account(self, app, name: str, public_key_hex: str) -> None:
        pages = getattr(app, "pages", {})
        page = pages.get("account_detail")
        if page is None:
            return
        page.open_account(app, name, public_key_hex)
        app.go_to("account_detail", previous="account_list")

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

    def handle_submit(self, app: "App"):
        accounts_dir = app.data_dir / "accounts"
        name_element = self.elements[0]
        name = name_element.input[0] if name_element.input else ""
        slug = slugify(name)

        candidate_path = accounts_dir / f"{slug}.txt"
        if candidate_path.exists():
            app.flash(f"Account name `{name}` already in use!", "error")
            return

        private_key = ed25519.Ed25519PrivateKey.generate()
        private_bytes = private_key.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
        try:
            accounts_dir.mkdir(parents=True, exist_ok=True)
            candidate_path.write_text("0x" + private_bytes.hex())
        except OSError as exc:
            app.flash(f"Failed to save account: {exc}", "error")
            return

        self._rebuild(load_accounts(app.data_dir))
        app.flash(f"Account '{slug}' created.", "success")

    def render_with_cursor(self, cursor_active: bool = False):
        self.ensure_focus()
        styles = STYLES
        width = max(8, self._width)
        lines = [f"{styles.heading}Accounts{RESET}", ""]
        spans = []
        cursor_pos = None

        if len(self.elements) >= 2:
            name_element = self.elements[0]
            name_focused = self.index == 0
            submit_focused = self.index == 1
            value = " ".join(name_element.input) if name_element.input else ""
            input_style = styles.heading if name_focused else styles.text
            button_style = styles.heading if submit_focused else styles.muted
            form_lines = _form_card(
                width,
                [
                    [("New", styles.text_bold)],
                    [(value, input_style)],
                    [("[+] Create Account", button_style)],
                ],
            )
            form_start = len(lines)
            lines.extend(form_lines)
            spans.append((form_start + 2, form_start + 2))
            spans.append((form_start + 3, form_start + 3))
            if (
                cursor_active
                and name_focused
                and name_element.input is not None
            ):
                row, col = name_element.input_index
                row = max(0, min(row, len(name_element.input) - 1))
                col = max(0, min(col, len(name_element.input[row])))
                offset = (
                    sum(len(line) for line in name_element.input[:row])
                    + row
                    + col
                )
                cursor_pos = (form_start + 2, FORM_VALUE_COL + offset)
            lines.append("")
            account_elements = self.elements[2:]
        else:
            account_elements = []

        if account_elements:
            usable = max(1, width - 4)
            for offset, element in enumerate(account_elements):
                focused = self.index == offset + 2
                body = element.body or ""
                if body:
                    chunk_count = max(
                        1, (len(body) + usable - 1) // usable
                    )
                    chunk_size = (
                        len(body) + chunk_count - 1
                    ) // chunk_count
                    chunks = [
                        body[i : i + chunk_size]
                        for i in range(0, len(body), chunk_size)
                    ]
                else:
                    chunks = []
                card = _account_card(
                    width,
                    element.label,
                    chunks,
                    focused,
                )
                start = len(lines)
                lines.extend(card)
                spans.append((start, len(lines) - 1))
                if offset < len(account_elements) - 1:
                    lines.append("")
        else:
            lines.append(f"{styles.muted}  No accounts yet.{RESET}")

        self.element_spans = spans
        return lines, cursor_pos
