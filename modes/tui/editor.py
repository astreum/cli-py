from typing import Callable, List, Optional, Tuple

from .element import PageElement
from .styles import RESET, STYLES


class EditorElement(PageElement):
    def __init__(
        self,
        on_control: Optional[Callable[[str], None]] = None,
        on_dirty: Optional[Callable[[], None]] = None,
        **page_element_kwargs,
    ) -> None:
        page_element_kwargs.setdefault("label", "")
        super().__init__(**page_element_kwargs)
        self.on_control = on_control
        self.on_dirty = on_dirty
        self._dirty = False

    def handle_input(self, char: str) -> None:
        code = ord(char)
        if code < 32 or code == 127:
            if self.on_control is not None:
                self.on_control(char)
            return
        if self.input is None:
            return
        super().handle_input(char)
        self._mark_dirty()

    def handle_input_enter(self) -> None:
        if self.input is None:
            return
        row, _ = self.input_index
        if not (0 <= row < len(self.input)):
            return
        super().handle_input_enter()
        self._mark_dirty()

    def handle_input_delete(self) -> None:
        if not self.input:
            return
        row, col = self._cursor_state()
        if col == 0 and row == 0:
            return
        super().handle_input_delete()
        self._mark_dirty()

    def _mark_dirty(self) -> None:
        if not self._dirty:
            self._dirty = True
            if self.on_dirty is not None:
                self.on_dirty()

    def home(self) -> None:
        if not self.input:
            return
        row, _ = self._cursor_state()
        self.input_index = (row, 0)

    def end(self) -> None:
        if not self.input:
            return
        row, _ = self._cursor_state()
        self.input_index = (row, len(self.input[row]))

    def delete_forward(self) -> None:
        if not self.input:
            return
        row, col = self.input_index
        if not (0 <= row < len(self.input)):
            return
        current_line = self.input[row]
        col = max(0, min(col, len(current_line)))
        if col < len(current_line):
            self.input[row] = current_line[:col] + current_line[col + 1:]
            self.input_index = (row, col)
            self._mark_dirty()
            return
        if row >= len(self.input) - 1:
            return
        self.input[row] = current_line + self.input[row + 1]
        del self.input[row + 1]
        self.input_index = (row, col)
        self._mark_dirty()

    def mark_saved(self) -> None:
        self._dirty = False

    def text(self) -> str:
        if not self.input:
            return ""
        return "\n".join(self.input)

    def render_lines(self, width: int) -> List[str]:
        lines = self.input or []
        gutter, text_width, window_start = self._layout(width)
        rendered = []
        for index, line in enumerate(lines):
            number = str(index + 1).rjust(gutter)
            window = line[window_start:window_start + text_width]
            rendered.append(
                f"{STYLES.muted}{number} {RESET}{STYLES.text}{window}{RESET}"
            )
        return rendered

    def cursor_position(self, width: int) -> Tuple[int, int]:
        gutter, _, window_start = self._layout(width)
        row, col = self._cursor_state()
        return (row, gutter + 1 + (col - window_start))

    def _cursor_state(self) -> Tuple[int, int]:
        if not self.input:
            return (0, 0)
        row, col = self.input_index
        row = max(0, min(row, len(self.input) - 1))
        col = max(0, min(col, len(self.input[row])))
        return (row, col)

    def _gutter_width(self) -> int:
        count = len(self.input) if self.input else 1
        return len(str(count))

    def _layout(self, width: int) -> Tuple[int, int, int]:
        gutter = self._gutter_width()
        text_width = max(1, width - gutter - 1)
        _, col = self._cursor_state()
        window_start = max(0, col - text_width + 1)
        return gutter, text_width, window_start
