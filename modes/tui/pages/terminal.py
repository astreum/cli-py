from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence, Tuple

from ..base import BasePage
from ..cards import HORIZONTAL
from ..element import PageElement
from ..frame import FIXED_ROWS
from ..header import build_page_header
from ..styles import RESET, STYLES, Styles


@dataclass(frozen=True)
class TranscriptEntry:
    kind: str
    text: str


def _entry_prefix(kind: str, styles: Styles) -> Tuple[str, str]:
    if kind == "input":
        return "  > ", styles.text_bold
    if kind == "error":
        return "  error: ", styles.error
    if kind == "output":
        return "  ", styles.text
    return "  ", styles.muted


def _wrap_entry(
    kind: str,
    text: str,
    width: int,
    styles: Styles,
) -> List[str]:
    first_prefix, style = _entry_prefix(kind, styles)
    continuation = "  "
    lines: List[str] = []
    paragraphs = text.split("\n")
    first_line = True
    for paragraph in paragraphs:
        remaining = paragraph
        while True:
            prefix = first_prefix if first_line else continuation
            first_line = False
            if len(prefix) > width:
                lines.append(f"{style}{prefix[:width]}{RESET}")
                if not remaining or len(continuation) >= width:
                    break
                continue
            available = width - len(prefix)
            if available <= 0:
                lines.append(f"{style}{prefix[:width]}{RESET}")
                if not remaining or len(continuation) >= width:
                    break
                continue
            chunk = remaining[:available]
            remaining = remaining[available:]
            lines.append(f"{style}{prefix}{chunk}{RESET}")
            if not remaining:
                break
    return lines


def build_transcript_lines(
    entries: Sequence[TranscriptEntry],
    width: int,
    styles: Styles = STYLES,
) -> List[str]:
    """Return wrapped transcript lines for the Terminal viewport."""
    width = max(1, int(width))
    if not entries:
        entries = [
            TranscriptEntry("info", "Type an expression and press Enter."),
            TranscriptEntry(
                "info",
                "Definitions stay in the terminal layer; "
                "move them to main from Environment.",
            ),
        ]
    lines: List[str] = []
    for entry in entries:
        lines.extend(_wrap_entry(entry.kind, entry.text, width, styles))
    return lines


class ReplInput(PageElement):
    MAX_HISTORY = 100

    def __init__(
        self,
        on_submit: Callable[[], None],
        on_clear: Callable[[], None],
    ) -> None:
        super().__init__(label="", input=[""])
        self._on_submit = on_submit
        self._on_clear = on_clear
        self.history: List[str] = []
        self._history = self.history
        self._history_pos: Optional[int] = None

    def _set_text(self, text: str) -> None:
        self.input[0] = text
        self.input_index = (0, len(text))

    def clear_input(self) -> None:
        self.input[0] = ""
        self.input_index = (0, 0)
        self._history_pos = None

    def push_history(self, text: str) -> None:
        if not self.history or self.history[0] != text:
            self.history.insert(0, text)
            del self.history[self.MAX_HISTORY :]
        self._history_pos = None

    def handle_input(self, char: str) -> None:
        if self.input is None:
            return
        if char == "\x0c":
            self._on_clear()
            return
        if not char or not char.isprintable():
            return
        self._history_pos = None
        super().handle_input(char=char)

    def handle_input_enter(self) -> None:
        self._on_submit()

    def navigate_input(self, direction: str) -> bool:
        if direction == "up":
            if not self.history:
                return False
            if self._history_pos is None:
                target = 0
            else:
                if self._history_pos >= len(self.history) - 1:
                    return False
                target = self._history_pos + 1
            self._history_pos = target
            self._set_text(self.history[target])
            return True
        if direction == "down":
            if self._history_pos is None:
                return False
            if self._history_pos > 0:
                target = self._history_pos - 1
                self._history_pos = target
                self._set_text(self.history[target])
                return True
            self._history_pos = None
            self._set_text("")
            return True
        return super().navigate_input(direction)


class TerminalPage(BasePage):
    auto_focus_input = True
    build_transcript_lines = staticmethod(build_transcript_lines)

    def __init__(self) -> None:
        super().__init__(title="Terminal")
        self.entries: List[TranscriptEntry] = []
        self.prompt = ReplInput(on_submit=self._submit, on_clear=self.clear_transcript)
        self.elements = [self.prompt]
        self._app = None
        self._width = 67
        self._viewport_rows = 1
        self._scroll_offset: Optional[int] = None

    def _update_layout(self, app) -> None:
        if app is None:
            return
        cols = getattr(app, "pane_cols", 0) or 0
        if cols > 0:
            self._width = int(cols)
        rows = getattr(app, "window_rows", 24) or 24
        self._viewport_rows = max(1, int(rows) - FIXED_ROWS - 4)

    def load_elements(self, app=None, *args, **kwargs):
        if app is not None:
            self._app = app
            self._update_layout(app)
        if not self.elements:
            self.elements = [self.prompt]
        self.ensure_focus()

    def on_enter(self, app=None) -> None:
        if app is not None:
            self._app = app
            self._update_layout(app)

    def clear_transcript(self) -> None:
        self.entries.clear()
        self._scroll_offset = None

    def _header_meta(self) -> str:
        session = getattr(self._app, "session", None) if self._app is not None else None
        if session is None:
            return ""
        env_hash = session.env_hash()
        if isinstance(env_hash, (bytes, bytearray)):
            env_hex = bytes(env_hash).hex()[:8]
        else:
            env_hex = str(env_hash).removeprefix("0x")[:8]
        def_count = len(session.channel("terminal").data)
        return (
            f"base {session.base_name} · env 0x{env_hex} · "
            f"terminal {def_count} defs"
        )

    def _submit(self) -> None:
        if self._app is None:
            return
        text = self.prompt.input[0].strip() if self.prompt.input else ""
        if not text:
            return
        session = getattr(self._app, "session", None)
        if session is None:
            return
        outcome = session.evaluate("terminal", text)
        self.entries.append(TranscriptEntry("input", text))
        if outcome.error is not None:
            self.entries.append(TranscriptEntry("error", outcome.error))
        else:
            for item in outcome.items:
                self.entries.append(TranscriptEntry("output", str(item)))
        self.prompt.clear_input()
        self.prompt.push_history(text)
        self._scroll_offset = None
        self._app.input_focus = True

    def handle_vertical(self, direction: str) -> bool:
        if direction not in ("up", "down"):
            return False
        transcript = build_transcript_lines(self.entries, self._width)
        total = len(transcript)
        max_offset = max(0, total - self._viewport_rows)
        current = (
            max_offset
            if self._scroll_offset is None
            else max(0, min(self._scroll_offset, max_offset))
        )
        if direction == "up":
            new_offset = max(0, current - 1)
        else:
            new_offset = min(max_offset, current + 1)
        self._scroll_offset = new_offset
        return True

    def hint(self, app) -> Optional[str]:
        if getattr(app, "input_focus", False):
            return "[ENTER] Run  [↑/↓] History  [CTRL+L] Clear  [TAB] Focus"
        return "[ENTER] Edit  [↑/↓] Scroll  [ESC] Back  [TAB] Focus"

    def render_with_cursor(self, cursor_active: bool = False):
        self.ensure_focus()
        width = max(1, self._width)
        lines = build_page_header(width, "TERMINAL", self._header_meta())
        transcript = build_transcript_lines(self.entries, width)
        total = len(transcript)
        viewport = self._viewport_rows
        max_offset = max(0, total - viewport)
        if self._scroll_offset is None:
            offset = max_offset
        else:
            offset = max(0, min(self._scroll_offset, max_offset))
            self._scroll_offset = offset
        visible = transcript[offset : offset + viewport]
        if len(visible) < viewport:
            visible = visible + [""] * (viewport - len(visible))
        lines.extend(visible)
        lines.append(f"{STYLES.border}{HORIZONTAL * width}{RESET}")

        prompt_text = self.prompt.input[0] if self.prompt.input else ""
        prefix = "  > "
        if len(prefix) > width:
            prefix = prefix[:width]
        available = max(0, width - len(prefix))
        shown = prompt_text[:available]
        lines.append(f"{STYLES.text_bold}{prefix}{shown}{RESET}")

        prompt_row = 3 + viewport
        self.element_spans = [(prompt_row, prompt_row)]
        cursor_pos = None
        if cursor_active:
            _, col = self.prompt.input_index
            col = max(0, min(col, len(prompt_text)))
            cursor_pos = (prompt_row, 4 + col)
        return lines, cursor_pos
