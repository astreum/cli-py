from __future__ import annotations

from pathlib import Path
from typing import Any, List, Optional, Sequence, Tuple

from astreum.expression import str_

from ..base import BasePage
from ..cards import build_strip, render_segments
from ..element import PageElement
from ..header import build_page_header
from ..styles import RESET, STYLES, Styles
from ..tabs import TabStrip
from ..envview import display_path, preview_text, short_hex
from utils.session import SessionError, parse_env_document

LABEL_WIDTH = 9


def _detail_lines(
    label: str,
    content: str,
    width: int,
    styles: Styles,
    content_style: Optional[str] = None,
) -> List[str]:
    label_text = label.ljust(LABEL_WIDTH)
    first_prefix = "  " + label_text
    continuation = " " * (2 + LABEL_WIDTH)
    style = content_style or styles.text
    remaining = content
    lines: List[str] = []
    first = True
    while True:
        if first:
            prefix_len = len(first_prefix)
            if prefix_len > width:
                lines.append(f"  {styles.muted}{label_text[:max(0, width - 2)]}{RESET}")
                if not remaining:
                    break
                first = False
                if len(continuation) > width:
                    break
                continue
            available = width - prefix_len
            if available <= 0:
                lines.append(f"  {styles.muted}{label_text}{RESET}")
                if not remaining:
                    break
                first = False
                if len(continuation) > width:
                    break
                continue
            chunk = remaining[:available]
            remaining = remaining[available:]
            lines.append(
                f"  {styles.muted}{label_text}{RESET}{style}{chunk}{RESET}"
            )
            first = False
        else:
            if len(continuation) > width:
                break
            available = width - len(continuation)
            if available <= 0:
                lines.append(f"{continuation[:width]}{style}{remaining[:1]}{RESET}")
                remaining = remaining[1:]
                if not remaining:
                    break
                continue
            chunk = remaining[:available]
            remaining = remaining[available:]
            lines.append(f"{continuation}{style}{chunk}{RESET}")
        if not remaining:
            break
    return lines


def _plain_lines(
    prefix: str,
    content: str,
    width: int,
    style: str,
    continuation: str = "  ",
) -> List[str]:
    remaining = content
    lines: List[str] = []
    first = True
    while True:
        current_prefix = prefix if first else continuation
        first = False
        if len(current_prefix) > width:
            lines.append(f"{style}{current_prefix[:width]}{RESET}")
            if not remaining or len(continuation) > width:
                break
            continue
        available = width - len(current_prefix)
        if available <= 0:
            lines.append(f"{style}{current_prefix[:width]}{RESET}")
            if not remaining or len(continuation) > width:
                break
            continue
        chunk = remaining[:available]
        remaining = remaining[available:]
        lines.append(f"{style}{current_prefix}{chunk}{RESET}")
        if not remaining:
            break
    return lines


class EnvironmentPage(BasePage):
    def __init__(self) -> None:
        super().__init__(title="Environment")
        self._app: Any = None
        self._path: Optional[Path] = None
        self._live = False
        self._active_tab = 0
        self._width = 67
        self._preview_defs = []
        self._preview_error: Optional[str] = None
        self._preview_doc_hash: Optional[bytes] = None

    # -- document selection -------------------------------------------------

    def open_doc(self, app, path: Path) -> None:
        self._app = app
        resolved = Path(path).resolve()
        self._path = resolved
        session = getattr(app, "session", None)
        base_path = getattr(session, "base_path", None) if session is not None else None
        self._live = bool(
            session is not None
            and base_path is not None
            and resolved == Path(base_path).resolve()
        )
        self._active_tab = 0
        self.index = 0
        self._preview_defs = []
        self._preview_error = None
        self._preview_doc_hash = None
        if not self._live:
            try:
                text = resolved.read_text(encoding="utf-8")
            except OSError as exc:
                self._preview_error = f"Failed to read environment: {exc}"
            else:
                self._preview_doc_hash = str_(text).hash()
                try:
                    self._preview_defs = parse_env_document(text)
                except SessionError as exc:
                    self._preview_defs = []
                    self._preview_error = str(exc)
        self._rebuild_elements(app)

    def _rebuild_elements(self, app=None) -> None:
        if app is not None:
            self._app = app
        app = self._app
        if app is None:
            return
        session = getattr(app, "session", None)
        if self._live and session is not None:
            channel_names = tuple(session.channel_names())
            tab_count = 1 + len(channel_names)
            self._active_tab = max(0, min(self._active_tab, tab_count - 1))
            if self._active_tab == 0:
                layer_data = session.base.data
            else:
                layer_data = session.channel(
                    channel_names[self._active_tab - 1]
                ).data
            elements = [PageElement(label="Layer", action=self._cycle_tab)]
            elements.extend(PageElement(label=name) for name in sorted(layer_data))
        elif self._preview_error is not None or self._path is None:
            elements = []
        else:
            elements = [
                PageElement(label=definition.name)
                for definition in self._preview_defs
            ]
        self.elements = elements
        if self.elements:
            self.index = max(0, min(self.index, len(self.elements) - 1))
            self.ensure_focus()
        else:
            self.index = 0

    def load_elements(self, app=None, *args, **kwargs):
        if app is not None:
            self._app = app
        app = self._app
        if app is not None:
            cols = getattr(app, "pane_cols", 0) or 0
            if cols > 0:
                self._width = int(cols)
        if self._path is None:
            self.elements = []
            self.index = 0
            return
        self._rebuild_elements(app)

    # -- navigation hooks ---------------------------------------------------

    def _cycle_tab(self, app=None) -> None:
        if not self._live:
            return
        target_app = app if app is not None else self._app
        session = getattr(target_app, "session", None) if target_app is not None else None
        if session is None:
            return
        count = 1 + len(tuple(session.channel_names()))
        self._active_tab = (self._active_tab + 1) % count
        self.index = 0
        self._rebuild_elements(target_app)

    def handle_horizontal(self, direction: str) -> bool:
        if not self._live or self.index != 0 or direction not in ("left", "right"):
            return False
        session = getattr(self._app, "session", None) if self._app is not None else None
        if session is None:
            return False
        count = 1 + len(tuple(session.channel_names()))
        delta = -1 if direction == "left" else 1
        new_tab = max(0, min(count - 1, self._active_tab + delta))
        if new_tab != self._active_tab:
            self._active_tab = new_tab
            self._rebuild_elements(self._app)
        self.index = 0
        return True

    # -- promotion ----------------------------------------------------------

    def _live_channel_at_tab(self, session) -> Optional[str]:
        if self._active_tab <= 0:
            return None
        names = tuple(session.channel_names())
        index = self._active_tab - 1
        if 0 <= index < len(names):
            return names[index]
        return None

    def handle_key(self, app, key) -> None:
        if key not in ("p", "P"):
            return
        if not self._live or self._active_tab == 0 or self.index < 1:
            return
        session = getattr(app, "session", None) or getattr(self._app, "session", None)
        if session is None:
            return
        channel_name = self._live_channel_at_tab(session)
        if channel_name is None:
            return
        names = sorted(session.channel(channel_name).data)
        binding_index = self.index - 1
        if not (0 <= binding_index < len(names)):
            return
        name = names[binding_index]
        try:
            session.promote(channel_name, name)
        except SessionError as exc:
            app.flash(str(exc), "error")
            return
        app.flash(f"Moved '{name}' to main.", "success")
        self._rebuild_elements(app)
        if self.elements:
            self.index = max(0, min(self.index, len(self.elements) - 1))

    # -- hints --------------------------------------------------------------

    def hint(self, app) -> Optional[str]:
        if self._live:
            if self._active_tab == 0:
                return "[←/→] Layer  [↑/↓] Select  [ESC] Back"
            return "[P] Move to main  [←/→] Layer  [↑/↓] Select  [ESC] Back"
        return "[↑/↓] Select  [ESC] Back"

    # -- rendering ----------------------------------------------------------

    @staticmethod
    def _tab_label(name: str) -> str:
        if not name:
            return name
        return name[0].upper() + name[1:]

    def render_with_cursor(
        self,
        cursor_active: bool = False,
    ) -> Tuple[List[str], None]:
        if self._app is not None:
            self._rebuild_elements(self._app)
        self.ensure_focus()
        width = max(8, self._width)
        styles = STYLES
        session = getattr(self._app, "session", None) if self._app is not None else None
        if self._live and session is not None:
            return self._render_live(session, width, styles)
        return self._render_preview(width, styles)

    def _render_live(self, session, width: int, styles: Styles):
        self._active_tab = max(
            0,
            min(self._active_tab, len(tuple(session.channel_names()))),
        )
        path = self._path
        filename = path.name if path is not None else session.base_name
        data_dir = getattr(self._app, "data_dir", None) if self._app is not None else None
        if path is not None and data_dir is not None:
            subtitle = f"{display_path(path, data_dir)} · live base"
        else:
            subtitle = "live base"
        lines = build_page_header(
            width,
            f"ENVIRONMENT  {filename}",
            f"env {short_hex(session.env_hash())}",
            subtitle=subtitle,
        )
        spans: List[Tuple[int, int]] = []

        channel_names = tuple(session.channel_names())
        labels = [f"Base {len(session.base.data)}"]
        labels.extend(
            f"{self._tab_label(name)} {len(session.channel(name).data)}"
            for name in channel_names
        )
        tab_start = len(lines)
        tab_lines = TabStrip(labels).render(width, self._active_tab, styles)
        lines.extend(tab_lines)
        if tab_lines:
            spans.append((tab_start, len(lines) - 1))
        else:
            spans.append((tab_start, tab_start))

        channel_name = self._live_channel_at_tab(session)
        if channel_name is None:
            layer_data = session.base.data
        else:
            layer_data = session.channel(channel_name).data
        names = sorted(layer_data.keys())

        if not names:
            message = (
                "This environment has no definitions yet."
                if channel_name is None
                else "No definitions in this layer yet."
            )
            shown = message[: max(0, width - 2)]
            lines.append(f"  {styles.muted}{shown}{RESET}")
        else:
            for offset, name in enumerate(names):
                value = layer_data[name]
                focused = self.index == offset + 1
                preview = preview_text(value)
                hash_short = short_hex(value.hash())
                shadows = channel_name is not None and name in session.base.data
                row_start = len(lines)
                if focused:
                    left = [(name, styles.selection_bold)]
                    if preview:
                        left.append(("  " + preview, styles.selection))
                    right = [(hash_short, styles.selection_muted)]
                    if shadows:
                        right.append(("  shadows base", styles.selection_muted))
                    lines.extend(build_strip(width, left, right, styles=styles))
                else:
                    segments = [
                        ("  ", styles.text),
                        (name, styles.text_bold),
                    ]
                    if preview:
                        segments.append(("  " + preview, styles.text))
                    segments.append(("  " + hash_short, styles.muted))
                    if shadows:
                        segments.append(("  shadows base", styles.muted))
                    body, _ = render_segments(segments, width)
                    lines.append(body + (RESET if body else ""))
                if focused:
                    lines.extend(
                        _detail_lines("value", preview, width, styles)
                    )
                    lines.extend(
                        _detail_lines(
                            "hash",
                            "0x" + value.hash().hex(),
                            width,
                            styles,
                        )
                    )
                    if channel_name is not None:
                        source = session.source_for(channel_name, name)
                        if source is None:
                            lines.extend(
                                _detail_lines(
                                    "source",
                                    "(no source recorded)",
                                    width,
                                    styles,
                                    content_style=styles.muted,
                                )
                            )
                        else:
                            lines.extend(
                                _detail_lines("source", source, width, styles)
                            )
                spans.append((row_start, len(lines) - 1))

        self.element_spans = spans
        return lines, None

    def _render_preview(self, width: int, styles: Styles):
        path = self._path
        filename = path.name if path is not None else "environment"
        data_dir = getattr(self._app, "data_dir", None) if self._app is not None else None
        if self._preview_doc_hash is not None:
            doc_meta = f"doc {short_hex(self._preview_doc_hash)}"
        else:
            doc_meta = ""
        if path is not None and data_dir is not None:
            path_text = display_path(path, data_dir)
        else:
            path_text = str(path) if path is not None else "environment"
        subtitle = f"{path_text} · preview — not the active base"
        lines = build_page_header(
            width,
            f"ENVIRONMENT  {filename}",
            doc_meta,
            subtitle=subtitle,
        )
        if self._preview_error is not None:
            lines.extend(
                _plain_lines("  ", self._preview_error, width, styles.error)
            )
            self.element_spans = []
            return lines, None

        definitions = self._preview_defs or []
        if not definitions:
            shown = "No definitions in this document."[: max(0, width - 2)]
            lines.append(f"  {styles.muted}{shown}{RESET}")
            self.element_spans = []
            return lines, None

        spans: List[Tuple[int, int]] = []
        for offset, definition in enumerate(definitions):
            focused = self.index == offset
            row_start = len(lines)
            preview = preview_text(definition.value)
            if focused:
                left = [(definition.name, styles.selection_bold)]
                if preview:
                    left.append(("  " + preview, styles.selection))
                lines.extend(build_strip(width, left, [], styles=styles))
            else:
                segments = [
                    ("  ", styles.text),
                    (definition.name, styles.text_bold),
                ]
                if preview:
                    segments.append(("  " + preview, styles.text))
                body, _ = render_segments(segments, width)
                lines.append(body + (RESET if body else ""))
            if focused:
                lines.extend(
                    _detail_lines("form", str(definition.form), width, styles)
                )
            spans.append((row_start, len(lines) - 1))
        self.element_spans = spans
        return lines, None
