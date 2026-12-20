from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional, Tuple

from astreum.expression import str_

from ..base import BasePage
from ..cards import HORIZONTAL, build_strip, render_segments
from ..element import PageElement
from ..envview import display_path, short_hex
from ..header import build_page_header
from ..styles import RESET, STYLES, Styles
from .accounts.list import slugify
from utils.config import update_cli_settings
from utils.session import SessionError, parse_env_document


@dataclass(frozen=True)
class EnvRow:
    path: Path
    name: str
    is_base: bool
    def_count: Optional[int] = None
    doc_hash: Optional[bytes] = None
    error: Optional[str] = None


def scan_env_rows(data_dir: Path, session) -> List[EnvRow]:
    data_dir = Path(data_dir)
    envs_dir = data_dir / "envs"
    paths: List[Path] = []
    if envs_dir.exists():
        paths.extend(
            sorted(
                (p for p in envs_dir.glob("*.aex") if p.is_file()),
                key=lambda p: p.name,
            )
        )
    resolved: List[Path] = []
    seen: set[Path] = set()
    for path in paths:
        resolved_path = path.resolve()
        if resolved_path not in seen:
            seen.add(resolved_path)
            resolved.append(resolved_path)

    base_path: Optional[Path] = None
    if session is not None:
        raw_base = getattr(session, "base_path", None)
        if raw_base is not None:
            base_path = Path(raw_base).resolve()
    if base_path is not None and base_path not in seen:
        seen.add(base_path)
        resolved.append(base_path)

    rows: List[EnvRow] = []
    for path in resolved:
        is_base = base_path is not None and path == base_path
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as exc:
            rows.append(
                EnvRow(
                    path=path,
                    name=path.name,
                    is_base=is_base,
                    error=f"Failed to read environment: {exc}",
                )
            )
            continue
        doc_hash = str_(text).hash()
        try:
            definitions = parse_env_document(text)
        except SessionError as exc:
            rows.append(
                EnvRow(
                    path=path,
                    name=path.name,
                    is_base=is_base,
                    def_count=None,
                    doc_hash=doc_hash,
                    error=str(exc),
                )
            )
        else:
            rows.append(
                EnvRow(
                    path=path,
                    name=path.name,
                    is_base=is_base,
                    def_count=len(definitions),
                    doc_hash=doc_hash,
                )
            )
    return rows


class EnvironmentsPage(BasePage):
    def __init__(self) -> None:
        super().__init__(title="Environments")
        self._app: Any = None
        self._width = 67
        self._rows: List[EnvRow] = []
        self._new_input = PageElement(label="New environment", input=[""])
        self._create = PageElement(label="Create", action=self._handle_create)
        self.elements = [self._new_input, self._create]
        self._initialized = False

    def _rebuild_rows(self) -> None:
        row_elements = [
            PageElement(
                label=row.name,
                action=(lambda app, p=row.path: self._open_row(app, p)),
            )
            for row in self._rows
        ]
        self.elements = [self._new_input, self._create, *row_elements]
        if self.elements:
            self.index = max(0, min(self.index, len(self.elements) - 1))
            self.ensure_focus()
        else:
            self.index = 0

    def load_elements(self, app=None, *args, **kwargs):
        if app is not None:
            self._app = app
            cols = getattr(app, "pane_cols", 0) or 0
            if cols > 0:
                self._width = int(cols)
        app = self._app
        if app is not None and not self._initialized:
            self._rows = scan_env_rows(
                Path(app.data_dir), getattr(app, "session", None)
            )
            self._initialized = True
            self._rebuild_rows()
        elif not self.elements:
            self._rebuild_rows()

    def on_enter(self, app=None) -> None:
        target = app if app is not None else self._app
        if target is None:
            return
        self._app = target
        cols = getattr(target, "pane_cols", 0) or 0
        if cols > 0:
            self._width = int(cols)
        self._rows = scan_env_rows(
            Path(target.data_dir), getattr(target, "session", None)
        )
        self._initialized = True
        self._rebuild_rows()

    def _open_row(self, app, path: Path) -> None:
        pages = getattr(app, "pages", {})
        page = pages.get("environment") if isinstance(pages, dict) else None
        if page is None:
            return
        page.open_doc(app, path)
        app.go_to("environment", previous="environments")

    def _handle_create(self, app=None) -> None:
        app = app if app is not None else self._app
        if app is None:
            return
        raw = self._new_input.input[0] if self._new_input.input else ""
        name = raw.strip()
        if not name:
            app.flash("Enter an environment name.", "error")
            return
        slug = slugify(name)
        target = Path(app.data_dir) / "envs" / f"{slug}.aex"
        if target.exists():
            app.flash(f"Environment '{slug}.aex' already exists.", "error")
            return
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("", encoding="utf-8")
        except OSError as exc:
            app.flash(f"Failed to create environment: {exc}", "error")
            return

        self._new_input.input = [""]
        self._new_input.input_index = (0, 0)
        self._rows = scan_env_rows(
            Path(app.data_dir), getattr(app, "session", None)
        )
        self._rebuild_rows()
        resolved = target.resolve()
        for offset, row in enumerate(self._rows):
            if row.path.resolve() == resolved:
                self.index = 2 + offset
                break
        app.flash(f"Environment '{slug}.aex' created.", "success")

    def handle_key(self, app, key) -> None:
        if key not in ("b", "B"):
            return
        if self.index < 2:
            return
        row_index = self.index - 2
        if not (0 <= row_index < len(self._rows)):
            return
        row = self._rows[row_index]
        if row.is_base:
            app.flash("Already the base environment.", "info")
            return
        data_dir = Path(app.data_dir)
        value = display_path(row.path, data_dir)
        try:
            update_cli_settings(data_dir, {"base_env": value})
        except (OSError, ValueError, AttributeError, TypeError) as exc:
            app.flash(f"Failed to update settings: {exc}", "error")
            return
        app.configs.setdefault("cli", {})["base_env"] = value
        app.flash(f"Base env set to '{row.name}'. Restart to apply.", "success")

    def hint(self, app) -> Optional[str]:
        if getattr(app, "input_focus", False):
            return "[TAB] Focus  [ESC] Done"
        if self.index == 1:
            return "[ENTER] Create  [TAB] Focus"
        if self.index >= 2:
            return "[ENTER] Open  [B] Use as base  [TAB] Focus"
        return None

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

    def _field_segments(
        self,
        fields: List[Tuple[str, str]],
        styles: Styles,
        focused: bool,
    ) -> List[Tuple[str, str]]:
        separator_style = styles.selection if focused else styles.text
        segments: List[Tuple[str, str]] = []
        for index, (text, style) in enumerate(fields):
            if index:
                segments.append(("  ", separator_style))
            segments.append((text, style))
        return segments

    def _row_lines(
        self,
        row: EnvRow,
        width: int,
        data_dir: Path,
        focused: bool,
        styles: Styles,
    ) -> List[str]:
        available = max(1, width - (4 if focused else 2))
        base_badge = [(("BASE"), styles.selection_bold)] if row.is_base else []
        unreadable = row.error is not None or row.def_count is None
        defs_text = "unreadable" if unreadable else f"{row.def_count} defs"
        if unreadable:
            defs_style = styles.error
        else:
            defs_style = styles.selection_muted if focused else styles.muted
        name_style = styles.selection_bold if focused else styles.text
        required: List[Tuple[str, str]] = [
            *base_badge,
            (row.name, name_style),
            (defs_text, defs_style),
        ]
        separator_len = 2

        def total(fields: List[Tuple[str, str]]) -> int:
            if not fields:
                return 0
            return sum(len(text) for text, _ in fields) + separator_len * (
                len(fields) - 1
            )

        fields = list(required)
        muted_style = styles.selection_muted if focused else styles.muted
        if row.doc_hash is not None:
            candidate = fields + [(f"doc {short_hex(row.doc_hash)}", muted_style)]
            if total(candidate) <= available:
                fields = candidate
        path_text = display_path(row.path, data_dir)
        candidate = fields + [(path_text, muted_style)]
        if total(candidate) <= available:
            fields = candidate

        segments = self._field_segments(fields, styles, focused)
        if focused:
            return build_strip(width, segments, [], styles=styles)
        body, _ = render_segments([("  ", styles.text), *segments], width)
        return [body + (RESET if body else "")]

    def render_with_cursor(
        self,
        cursor_active: bool = False,
    ) -> Tuple[List[str], Optional[Tuple[int, int]]]:
        self.ensure_focus()
        styles = STYLES
        width = max(8, self._width)
        session = getattr(self._app, "session", None) if self._app is not None else None
        if session is not None:
            base_name = getattr(session, "base_name", "")
            env_hash_fn = getattr(session, "env_hash", None)
            if callable(env_hash_fn):
                meta = f"base {base_name} · env {short_hex(env_hash_fn())}"
            elif base_name:
                meta = f"base {base_name}"
            else:
                meta = ""
        else:
            meta = ""
        lines = build_page_header(width, "ENVIRONMENTS", meta)

        input_element = self._new_input
        input_focused = self.index == 0
        create_focused = self.index == 1
        value = input_element.input[0] if input_element.input else ""
        input_text = value if value else "name…"
        prefix = "  NEW ENV  "
        button = "[ Create ]"
        if len(prefix) >= width:
            lines.append(f"{styles.text}{prefix[:width]}{RESET}")
        elif len(prefix) + len(button) + 1 <= width:
            max_value = width - len(prefix) - len(button) - 1
            shown_value = input_text[: max(0, max_value)]
            gap = width - len(prefix) - len(shown_value) - len(button)
            value_style = (
                styles.heading
                if input_focused
                else (styles.muted if not value else styles.text)
            )
            button_style = styles.heading if create_focused else styles.muted
            lines.append(
                f"  {styles.muted}NEW ENV{RESET}  "
                f"{value_style}{shown_value}{RESET}"
                f"{' ' * gap}"
                f"{button_style}{button}{RESET}"
            )
        else:
            max_value = max(0, width - len(prefix))
            shown_value = input_text[:max_value]
            value_style = (
                styles.heading
                if input_focused
                else (styles.muted if not value else styles.text)
            )
            lines.append(
                f"  {styles.muted}NEW ENV{RESET}  "
                f"{value_style}{shown_value}{RESET}"
            )

        rule_line = f"{styles.border}{HORIZONTAL * width}{RESET}"
        lines.append(rule_line)

        spans: List[Tuple[int, int]] = [(2, 2), (2, 2)]
        cursor_pos: Optional[Tuple[int, int]] = None
        if (
            cursor_active
            and input_focused
            and input_element.input is not None
        ):
            row, col = input_element.input_index
            row = max(0, min(row, len(input_element.input) - 1))
            col = max(0, min(col, len(input_element.input[row])))
            cursor_pos = (2, len(prefix) + col)

        data_dir = (
            Path(self._app.data_dir) if self._app is not None else Path(".")
        )
        if not self._rows:
            message = "No environments yet."[: max(0, width - 2)]
            lines.append(f"  {styles.muted}{message}{RESET}")
        else:
            for offset, row in enumerate(self._rows):
                focused = self.index == 2 + offset
                row_line = len(lines)
                lines.extend(
                    self._row_lines(row, width, data_dir, focused, styles)
                )
                spans.append((row_line, row_line))

        self.element_spans = spans
        return lines, cursor_pos
