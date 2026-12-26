from __future__ import annotations

import io
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from astreum.expression import get_expr_tag, int_, link, symbol
from astreum.machine.evaluator import evaluation
from astreum.machine.main import stop_machine
from astreum.machine.operators.apply import handle_stack_apply
from astreum.machine.parser import parse
from astreum.machine.terminal import TerminalBuffer
from astreum.machine.tokenizer import tokenize

from ..base import BasePage
from ..cards import (
    BOTTOM_LEFT,
    BOTTOM_RIGHT,
    HORIZONTAL,
    TOP_LEFT,
    TOP_RIGHT,
    VERTICAL,
    build_strip,
    render_segments,
)
from ..editor import EditorElement
from ..frame import FIXED_ROWS, fit_visible
from ..header import build_page_header
from ..render import encode_terminal_row
from ..scan import find_form_at_cursor
from ..studio_layout import (
    MIN_PANE_COLS,
    MIN_PANE_ROWS,
    PANES,
    content_rect,
    effective_layout,
    next_focus_after_hide,
    next_layout,
    partition_body,
)
from ..styles import RESET, STYLES
from ..tabs import TabStrip
from .accounts.list import slugify
from utils.config import resolve_tui_view
from utils.session import SessionError, _definition_parts


HEADER_ROWS = 2
TAB_PLUS = "+"
NAMED_KEYS = (
    "enter",
    "backspace",
    "delete",
    "up",
    "down",
    "left",
    "right",
    "home",
    "end",
    "page_up",
    "page_down",
    "space",
)
PANE_TITLES = {
    "editor": "EDITOR",
    "terminal": "TERMINAL",
    "console": "CONSOLE",
}

SCRIPT_NOTICE = "script format is not runnable here"
NO_PATH_NOTICE = "This buffer has no file path."
UNSAVED_NOTICE = "Unsaved changes. Close again to discard."
LAST_PANE_NOTICE = "At least one pane must stay visible."
PANES_NOTICE = "Panes need a larger terminal."
TOO_SMALL_NOTICE = "Terminal pane is too small."
OPEN_PLACEHOLDER = "path or name\u2026"
RUN_PLACEHOLDER = "Enter eval expression ..."
NO_MATCH_NOTICE = "No match."
CURSOR_NOT_DEFINITION_NOTICE = "Cursor is not on a definition."
RUN_FORM_EMPTY_NOTICE = "Enter a form to run."
RUN_FORM_MULTI_NOTICE = "Run takes exactly one expression."
RUN_FORM_LINK_NOTICE = "Run takes a link expression."
RUN_HINT_SEGMENT = "[CTRL+W] Run  "
EDITOR_HINT = (
    RUN_HINT_SEGMENT + "[CTRL+S] Save  [CTRL+E/R/T] Panes  "
    "[CTRL+O] Commands  [CTRL+K] Close"
)
TERMINAL_HINT = (
    RUN_HINT_SEGMENT + "[CTRL+E/R/T] Panes  "
    "[CTRL+L] Layout  [ESC] Editor"
)
CONSOLE_HINT = (
    "[↑↓] Scroll  [CTRL+E/R/T] Panes  [CTRL+L] Layout  "
    "[CTRL+O] Commands  [ESC] Editor"
)
OPEN_HINT = "[type] Path or name  [ENTER] Open  [ESC] Cancel"
RUN_HINT = "[type] Form  [ENTER] Run  [ESC] Cancel"
PALETTE_HINT = "[type] Filter  [↑↓] Move  [ENTER] Run  [ESC] Close"
PALETTE_PLACEHOLDER = "type to filter\u2026"
PALETTE_TWO_COLUMN_WIDTH = 60
PALETTE_COMMANDS: Tuple[Tuple[str, str], ...] = (
    ("Open document", "open_overlay"),
    ("New buffer", "open_overlay"),
    ("Save", "_save_buffer"),
    ("Run", "open_run_overlay"),
    ("Toggle editor", "_toggle_editor"),
    ("Toggle terminal", "_toggle_terminal"),
    ("Toggle console", "_toggle_console"),
    ("Cycle layout", "_cycle_layout"),
    ("Promote definition", "_promote_definition"),
    ("Close buffer", "close_buffer"),
)
BOX_TEE_LEFT = "\u251c"
BOX_TEE_RIGHT = "\u2524"

VIEW_CONTROLS = {
    "\x05": "_toggle_editor",
    "\x12": "_toggle_console",
    "\x14": "_toggle_terminal",
    "\x0c": "_cycle_layout",
}
RESERVED_KEYS = frozenset(
    ("\x1b", "\t", "\x17", "\x0f", "\x0b", "\x05", "\x12", "\x14", "\x0c")
)


class StudioTab:
    """One Studio workspace tab with its own editor, layout, run, and output."""

    def __init__(
        self,
        path: Optional[Path],
        name: str,
        editor: EditorElement,
        visible_panes: Tuple[str, ...] = ("editor",),
        layout_preference: str = "rows",
        focus_pane: Optional[str] = None,
        dirty: bool = False,
    ) -> None:
        self.path = path
        self.name = name
        self.editor = editor
        if dirty:
            editor._dirty = True
        self.visible_panes = tuple(visible_panes) or ("editor",)
        self.layout_preference = layout_preference
        if focus_pane not in self.visible_panes:
            focus_pane = (
                "editor" if "editor" in self.visible_panes
                else self.visible_panes[0]
            )
        self.focus_pane = focus_pane
        self.console_scroll = 0
        self.editor_scroll = 0
        self.last_cursor_row: Optional[int] = 0
        self.machine: Any = None
        self.env: Any = None
        self.worker: Any = None
        self.worker_error: Optional[str] = None
        self.run_token: Any = None
        self.capture: Optional[io.StringIO] = None
        self.actor_name = "@app"
        self.running = False
        self.status = "idle"
        self.reason: Optional[str] = None
        self.last_delivered_rect: Optional[Tuple[int, int]] = None
        self.pending_keys: List[str] = []
        self.stop_timeout = 2.0

    @property
    def dirty(self) -> bool:
        return bool(self.editor._dirty)

    @dirty.setter
    def dirty(self, value: bool) -> None:
        self.editor._dirty = bool(value)

    @property
    def label(self) -> str:
        return f"{self.name}*" if self.dirty else self.name


def _key_to_symbol(key: str) -> Optional[str]:
    if not isinstance(key, str) or not key:
        return None
    if key in NAMED_KEYS:
        return key
    if len(key) == 1:
        code = ord(key)
        if 32 <= code != 127:
            return "space" if key == " " else key
    return None


def _definition_name(form_text: str) -> Optional[str]:
    try:
        tokens = tokenize(form_text)
        if not tokens:
            return None
        expr, remaining = parse(tokens)
    except Exception:
        return None
    if remaining:
        return None
    parts = _definition_parts(expr)
    return parts[0] if parts is not None else None


def _parse_run_expression(text: str) -> Any:
    if not str(text).strip():
        raise ValueError(RUN_FORM_EMPTY_NOTICE)
    tokens = tokenize(text)
    if not tokens:
        raise ValueError(RUN_FORM_EMPTY_NOTICE)
    expr, remaining = parse(tokens)
    if remaining:
        raise ValueError(RUN_FORM_MULTI_NOTICE)
    if get_expr_tag(expr) != "link":
        raise ValueError(RUN_FORM_LINK_NOTICE)
    return expr


def _looks_like_path(value: str) -> bool:
    """Return True when overlay input names a path rather than a bare env name."""
    return (
        "/" in value
        or "\\" in value
        or value.startswith((".", "~"))
    )


def _same_path(first: Path, second: Path) -> bool:
    try:
        return Path(first).resolve() == Path(second).resolve()
    except OSError:
        return Path(first) == Path(second)


def _sanitize_plain(text: str) -> str:
    return "".join(
        " " if ord(char) < 0x20 or ord(char) == 0x7F else char
        for char in str(text)
    )


class StudioPage(BasePage):
    auto_focus_input = True

    def __init__(self) -> None:
        super().__init__(title="Studio")
        self._app: Any = None
        self._loaded = False
        self._attached = False
        self.notice: Optional[str] = None
        self.overlay: Optional[str] = None
        self._open_filter = ""
        self._open_index = 0
        self._open_scroll = 0
        self._palette_filter = ""
        self._palette_index = 0
        self._run_form = ""
        self._close_pending = False
        self._width = 67
        self._window_rows = 24
        self.rects: Optional[Dict[str, Tuple[int, int, int, int]]] = None
        self._render_cache: dict[str, Any] = {}
        self._rendered_geometry: Optional[Tuple[Any, int]] = None
        self._terminal_seen: Optional[Tuple[Any, ...]] = None
        self._console_seen: Optional[Tuple[Any, ...]] = None
        self.tabs: List[StudioTab] = [
            self._make_tab(None, "untitled", "")
        ]
        self.active_index = 0
        self.elements: List[EditorElement] = [self.editor]
        self.index = 0

    # -- active tab views ---------------------------------------------------

    @property
    def active_tab(self) -> StudioTab:
        return self.tabs[self.active_index]

    @property
    def active_buffer(self) -> StudioTab:
        return self.active_tab

    @property
    def editor(self) -> EditorElement:
        return self.active_tab.editor

    @property
    def dirty(self) -> bool:
        return bool(self.active_tab.editor._dirty)

    # -- lifecycle ----------------------------------------------------------

    def _invalidate_render_cache(self) -> None:
        self._render_cache.clear()
        self._rendered_geometry = None

    def _update_layout(self, app) -> None:
        if app is None:
            return
        cols = getattr(app, "pane_cols", 0) or 0
        if cols > 0:
            self._width = int(cols)
        rows = getattr(app, "window_rows", 0) or 0
        if rows > 0:
            self._window_rows = int(rows)

    def _default_view(
        self, app=None
    ) -> Tuple[Tuple[str, ...], str]:
        target = app if app is not None else self._app
        configs = getattr(target, "configs", None) if target is not None else None
        return resolve_tui_view(configs)

    def _make_tab(
        self,
        path: Optional[Path],
        name: str,
        text: str,
        *,
        dirty: bool = False,
        app=None,
    ) -> StudioTab:
        editor = EditorElement(
            label="Editor",
            input=text.split("\n"),
            on_control=self._on_control,
            on_dirty=self._on_dirty,
        )
        editor.input_index = (0, 0)
        editor.mark_saved()
        visible, layout = self._default_view(app)
        return StudioTab(
            path=path,
            name=name,
            editor=editor,
            visible_panes=visible,
            layout_preference=layout,
            dirty=dirty,
        )

    def _ensure_loaded(self, app) -> None:
        if self._loaded:
            return
        session = getattr(app, "session", None)
        base_path = getattr(session, "base_path", None) if session is not None else None
        base_name = getattr(session, "base_name", None) if session is not None else None
        if session is not None and base_path is not None:
            path = Path(base_path)
            try:
                text = path.read_text(encoding="utf-8")
            except OSError as exc:
                self.notice = f"Failed to read base env: {exc}"
                tab = self._make_tab(None, "untitled", "", app=app)
            else:
                tab = self._make_tab(
                    path, base_name or path.name, text, app=app
                )
        else:
            tab = self._make_tab(None, "untitled", "", app=app)
        self.tabs = [tab]
        self.active_index = 0
        self._loaded = True

    def _sync_elements(self) -> None:
        self.elements = [self.editor]
        self.index = 0

    def load_elements(self, app=None, *args, **kwargs):
        if app is not None:
            self._app = app
            self._update_layout(app)
            self._attached = True
            self._ensure_loaded(app)
        self._sync_elements()
        self.ensure_focus()
        target = app if app is not None else self._app
        if (
            target is not None
            and getattr(target, "focus_region", "main") == "main"
        ):
            self._sync_input_focus(app)

    def on_enter(self, app=None) -> None:
        self.overlay = None
        self._open_filter = ""
        self._open_index = 0
        self._open_scroll = 0
        self._palette_filter = ""
        self._palette_index = 0
        self._run_form = ""
        self._close_pending = False
        target = app if app is not None else self._app
        if target is not None:
            self._stop_all_apps(target)
        if app is not None:
            self._app = app
            self._attached = True
            self._update_layout(app)
            self._ensure_loaded(app)
        if not self.tabs:
            self.tabs = [self._make_tab(None, "untitled", "", app=target)]
            self.active_index = 0
        self.active_index = max(
            0, min(self.active_index, len(self.tabs) - 1)
        )
        self._sync_elements()
        self._sync_input_focus(target)
        self._invalidate_render_cache()

    def on_leave(self, app=None) -> None:
        target = app if app is not None else self._app
        if target is not None:
            self._stop_all_apps(target)
        self._invalidate_render_cache()

    # -- app runtime --------------------------------------------------------

    def _terminal_rect(
        self, rects
    ) -> Optional[Tuple[int, int, int, int]]:
        if rects is None:
            return None
        return rects.get("terminal")

    def _terminal_content_dims(
        self, rects=None
    ) -> Optional[Tuple[int, int]]:
        if rects is None:
            rects = self._partition()
        rect = self._terminal_rect(rects)
        if rect is None:
            return None
        return content_rect(rect)

    def _partition(self):
        self.rects = partition_body(
            self._body_rows(),
            self._width,
            self.active_tab.visible_panes,
            self.active_tab.layout_preference,
        )
        return self.rects

    def _is_paused(self, app=None) -> bool:
        target = app if app is not None else self._app
        if target is not None:
            active_view = getattr(target, "active_view", "studio")
            if active_view != "studio":
                return True
            if (
                getattr(target, "page_hidden", False)
                or getattr(target, "page_visible", True) is False
                or getattr(self, "hidden", False)
            ):
                return True
        if self.overlay is not None:
            return True
        if "terminal" not in self.active_tab.visible_panes:
            return True
        rects = self._partition()
        if rects is None or "terminal" not in rects:
            return True
        rows, cols = content_rect(rects["terminal"])
        if rows < 1 or cols < 1:
            return True
        return False

    def _can_forward_keys(self, app=None) -> bool:
        if self.active_tab.focus_pane != "terminal" or self.overlay is not None:
            return False
        if not self.active_tab.running or self.active_tab.machine is None:
            return False
        if not self._app_alive():
            return False
        return not self._is_paused(app)

    def _forward_key(self, app, symbol_key: str) -> bool:
        if not self._can_forward_keys(app):
            return False
        key_symbol = _key_to_symbol(symbol_key)
        if key_symbol is None:
            return False
        self.active_tab.pending_keys.append(key_symbol)
        return True

    def _enqueue_app(self, payload: Any, tag: str) -> bool:
        machine = self.active_tab.machine
        if machine is None:
            return False
        with machine.lock:
            actor = machine.actors.get(self.active_tab.actor_name)
            if actor is None or actor.closed:
                return False
            actor.mailbox.put(link(payload, symbol(tag)))
            return True

    def _enqueue_resize(self, rows: int, cols: int) -> bool:
        return self._enqueue_app(link(int_(rows), int_(cols)), "resize")

    def _enqueue_key(self, key: str) -> bool:
        key_symbol = _key_to_symbol(key)
        if key_symbol is None:
            return False
        return self._enqueue_app(symbol(key_symbol), "key")

    def _actor_alive(self, name: str) -> bool:
        machine = self.active_tab.machine
        if machine is None:
            return False
        lock = getattr(machine, "lock", None)
        actors = getattr(machine, "actors", None)
        if lock is None or actors is None:
            return False
        with lock:
            actor = actors.get(name)
            return actor is not None and not getattr(actor, "closed", False)

    def _app_alive(self) -> bool:
        return self._actor_alive(self.active_tab.actor_name)

    def _machine_has_actors(self, machine) -> bool:
        if machine is None:
            return False
        lock = getattr(machine, "lock", None)
        actors = getattr(machine, "actors", None)
        if lock is None or actors is None:
            return False
        with lock:
            return any(
                not getattr(actor, "closed", False)
                for actor in actors.values()
            )

    def _clear_app_run(self, *, keep_capture: bool = False) -> None:
        tab = self.active_tab
        tab.machine = None
        tab.env = None
        tab.worker = None
        tab.worker_error = None
        tab.run_token = None
        if not keep_capture:
            tab.capture = None
        tab.running = False
        tab.last_delivered_rect = None
        tab.pending_keys = []

    def _start_app(self, machine, env, form, rows, cols) -> bool:
        tab = self.active_tab
        buffer = TerminalBuffer(rows, cols)
        machine.attach_terminal(buffer)
        tab.machine = machine
        tab.env = env
        tab.last_delivered_rect = (rows, cols)
        tab.pending_keys = []
        tab.worker_error = None
        token = object()
        tab.run_token = token

        def worker() -> None:
            error = None
            try:
                stack = []
                evaluation(machine, form, stack, env)
                if (
                    len(stack) > 1
                    and get_expr_tag(stack[-1]) in ("lex", "dyn", "pure")
                ):
                    handle_stack_apply(machine, stack, env)
            except Exception as exc:
                error = str(exc) or exc.__class__.__name__
            if tab.run_token is token:
                tab.worker_error = error

        thread = threading.Thread(
            target=worker, daemon=True, name="studio-run"
        )
        tab.worker = thread
        tab.running = True
        tab.status = "running"
        tab.reason = None
        try:
            thread.start()
        except Exception as exc:
            reason = f"App failed to start: {exc}"
            tab.run_token = None
            try:
                stop_machine(machine, timeout=tab.stop_timeout)
            except Exception:
                pass
            self._clear_app_run()
            tab.status = "failed"
            tab.reason = reason
            return False
        return True

    def _stop_tab_app(
        self, tab: StudioTab, app=None, *, flash: bool = True
    ) -> bool:
        machine = tab.machine
        had_run = (
            machine is not None
            or tab.capture is not None
            or tab.running
            or tab.worker is not None
        )
        if not had_run:
            tab.run_token = None
            tab.worker = None
            tab.worker_error = None
            tab.capture = None
            return True
        tab.run_token = None
        clean = True
        if machine is not None:
            try:
                clean = bool(stop_machine(machine, timeout=tab.stop_timeout))
            except Exception:
                clean = False
        if not clean and flash:
            self._flash(app, "App did not stop cleanly.", "error")
        tab.machine = None
        tab.env = None
        tab.worker = None
        tab.worker_error = None
        tab.run_token = None
        tab.capture = None
        tab.running = False
        tab.last_delivered_rect = None
        tab.pending_keys = []
        tab.status = "stopped" if clean else "stop_failed"
        tab.reason = None if clean else "App did not stop cleanly."
        tab.console_scroll = 0
        if tab is self.active_tab:
            self._close_pending = False
        self._invalidate_render_cache()
        return clean

    def _stop_app(
        self, app=None, *, flash: bool = True, tab=None
    ) -> bool:
        return self._stop_tab_app(
            tab if tab is not None else self.active_tab,
            app,
            flash=flash,
        )

    def _stop_all_apps(self, app=None, *, flash: bool = True) -> bool:
        clean = True
        for tab in list(self.tabs):
            if not self._stop_tab_app(tab, app, flash=flash):
                clean = False
        return clean

    def _ensure_terminal_focus(self, app) -> None:
        if "terminal" not in self.active_tab.visible_panes:
            self.active_tab.visible_panes = tuple(
                pane for pane in PANES
                if pane in self.active_tab.visible_panes or pane == "terminal"
            )
        self.active_tab.focus_pane = "terminal"
        self._partition()
        self._sync_input_focus(app)
        self._invalidate_render_cache()

    def _finish_run(self, app, *, error: Optional[str] = None) -> None:
        tab = self.active_tab
        machine = tab.machine
        tab.run_token = None
        tab.worker = None
        if machine is not None:
            try:
                stop_machine(machine, timeout=tab.stop_timeout)
            except Exception:
                pass
        tab.machine = None
        tab.env = None
        tab.running = False
        tab.last_delivered_rect = None
        tab.pending_keys = []
        tab.worker_error = None
        tab.status = "stopped"
        tab.console_scroll = 0
        if error is not None:
            tab.reason = error
            self._append_console([error])
            self._flash(app, error, "error")
        else:
            reason = "App stopped."
            tab.reason = reason
            self._flash(app, reason, "error")
        self._invalidate_render_cache()

    def _poll_app(self, app, paused: bool) -> bool:
        tab = self.active_tab
        if tab.machine is None or not tab.running:
            return False
        machine = tab.machine
        worker = tab.worker
        worker_alive = worker is not None and worker.is_alive()
        if not worker_alive and tab.worker_error is not None:
            self._finish_run(app, error=tab.worker_error)
            return True
        if not worker_alive and not self._machine_has_actors(machine):
            self._finish_run(app)
            return True
        if paused:
            tab.pending_keys.clear()
            return False
        changed = False
        rects = self._partition()
        dims = (
            self._terminal_content_dims(rects)
            if "terminal" in tab.visible_panes and rects is not None
            else None
        )
        rows, cols = dims if dims is not None else (None, None)
        if rows is not None and cols is not None:
            rect = (rows, cols)
            if (
                isinstance(rows, int)
                and isinstance(cols, int)
                and not isinstance(rows, bool)
                and not isinstance(cols, bool)
                and rows > 0
                and cols > 0
                and rect != tab.last_delivered_rect
            ):
                machine.resize_terminal(rows, cols)
                tab.last_delivered_rect = rect
                if self._enqueue_resize(rows, cols):
                    changed = True
        if tab.pending_keys:
            queued = tab.pending_keys
            tab.pending_keys = []
            for key_symbol in queued:
                if self._enqueue_app(symbol(key_symbol), "key"):
                    changed = True
        return changed

    def _load_pane_blocks(self, rects):
        blocks = {}
        editor_cursor = None
        editor_rect = None
        terminal_marker = None
        console_marker = None
        for pane, rect in rects.items():
            rect_cols = rect[3]
            content_rows, content_cols = content_rect(rect)
            title = self._pane_title_line(
                pane, pane == self.active_tab.focus_pane, rect_cols
            )
            if pane == "editor":
                content, cursor = self._editor_view_cached(
                    content_cols, content_rows
                )
                blocks[pane] = [title, *content]
                editor_cursor = cursor
                editor_rect = rect
            elif pane == "terminal":
                terminal_marker = self._terminal_marker()
                blocks[pane] = [
                    title,
                    *self._terminal_view(content_cols, content_rows),
                ]
            else:
                try:
                    console_marker = self._console_marker()
                except Exception:
                    console_marker = None
                blocks[pane] = [
                    title,
                    *self._console_view(content_cols, content_rows),
                ]
        self._terminal_seen = terminal_marker
        self._console_seen = console_marker
        return blocks, editor_cursor, editor_rect

    def _pane_title_line(self, pane: str, focused: bool, width: int) -> str:
        width = max(1, int(width))
        marker = "\u25b8 " if focused else "  "
        style = STYLES.heading if focused else STYLES.muted
        return fit_visible(f"{style}{marker}{PANE_TITLES[pane]}{RESET}", width)

    def _compose_pane_area(self, rects, blocks, body_rows, body_cols):
        lines: List[str] = []
        for row in range(body_rows):
            covering = []
            for pane, rect in rects.items():
                top, left, rect_rows, rect_cols = rect
                if top <= row < top + rect_rows:
                    covering.append(
                        (
                            left,
                            rect_cols,
                            blocks[pane][row - top],
                        )
                    )
            if not covering:
                lines.append(
                    fit_visible(
                        f"{STYLES.border}{HORIZONTAL * body_cols}{RESET}",
                        body_cols,
                    )
                )
                continue
            covering.sort(key=lambda item: item[0])
            parts: List[str] = []
            cursor = 0
            for index, (left, width, local) in enumerate(covering):
                if left > cursor:
                    gap = left - cursor
                    glyph = "│" if index > 0 else "─"
                    parts.append(
                        f"{STYLES.border}{glyph * gap}{RESET}"
                    )
                parts.append(fit_visible(local, width))
                cursor = left + width
            if cursor < body_cols:
                gap = body_cols - cursor
                parts.append(f"{STYLES.border}{'─' * gap}{RESET}")
            lines.append(fit_visible("".join(parts), body_cols))
        return lines

    # -- buffer helpers -----------------------------------------------------

    def _make_buffer(
        self, path: Optional[Path], name: str, text: str
    ) -> StudioTab:
        return self._make_tab(path, name, text, app=self._app)

    def _sync_input_focus(self, app=None) -> None:
        target = app if app is not None else self._app
        if target is None:
            return
        in_main = getattr(target, "focus_region", "main") == "main"
        target.input_focus = (
            self.overlay is None
            and self.active_tab.focus_pane == "editor"
            and in_main
        )

    def _set_focus(self, app, pane: str) -> None:
        if pane not in self.active_tab.visible_panes:
            pane = (
                "editor" if "editor" in self.active_tab.visible_panes
                else self.active_tab.visible_panes[0]
            )
        self.active_tab.focus_pane = pane
        self._invalidate_render_cache()
        self._sync_input_focus(app)

    def _set_notice(self, text: Optional[str]) -> None:
        self.notice = text
        self._close_pending = False

    def _after_activate(self, app=None) -> None:
        target = app if app is not None else self._app
        tab = self.active_tab
        if tab.focus_pane not in tab.visible_panes:
            tab.focus_pane = (
                "editor" if "editor" in tab.visible_panes
                else tab.visible_panes[0]
            )
        self._sync_elements()
        self._close_pending = False
        self.notice = None
        self._partition()
        self._sync_input_focus(target)
        self._invalidate_render_cache()

    # -- editor callbacks ---------------------------------------------------

    def _on_dirty(self) -> None:
        self.active_tab.last_cursor_row = None
        self._invalidate_render_cache()

    def _on_control(self, char: str) -> None:
        action = VIEW_CONTROLS.get(char)
        if action is not None:
            getattr(self, action)(self._app)
        elif char == "\x17":
            self.open_run_overlay(self._app)
        elif char == "\x13":
            self._save_buffer(self._app)
        elif char == "\x10":
            self._promote_definition(self._app)
        elif char == "\x02":
            self.cycle_buffer(self._app)
        elif char == "\x0b":
            self.close_buffer(self._app)
        elif char == "\x0f":
            self.open_palette(self._app)

    # -- actions ------------------------------------------------------------

    def _flash(self, app, text: str, level: str = "info") -> None:
        target = app if app is not None else self._app
        if target is None:
            return
        flash = getattr(target, "flash", None)
        if callable(flash):
            flash(text, level)

    def _append_console(self, lines) -> None:
        tab = self.active_tab
        if tab.capture is None:
            tab.capture = io.StringIO()
        for line in lines:
            if line is None:
                continue
            text = str(line)
            if not text.endswith("\n"):
                text += "\n"
            tab.capture.write(text)
        tab.console_scroll = 0
        self._invalidate_render_cache()

    def _toggle_pane(self, pane: str, app=None) -> None:
        target = app if app is not None else self._app
        tab = self.active_tab
        visible = tab.visible_panes
        if pane in visible:
            if len(visible) == 1:
                self._set_notice(LAST_PANE_NOTICE)
                return
            new_visible = tuple(p for p in PANES if p in visible and p != pane)
            new_focus = (
                next_focus_after_hide(pane, new_visible)
                if tab.focus_pane == pane
                else tab.focus_pane
            )
            tab.visible_panes = new_visible
            if new_focus not in new_visible:
                new_focus = (
                    "editor" if "editor" in new_visible else new_visible[0]
                )
            tab.focus_pane = new_focus
            if self.notice == LAST_PANE_NOTICE:
                self._set_notice(None)
            self._partition()
            self._invalidate_render_cache()
            self._sync_input_focus(target)
        else:
            new_visible = tuple(
                p for p in PANES if p in visible or p == pane
            )
            tab.visible_panes = new_visible
            if self.notice == LAST_PANE_NOTICE:
                self._set_notice(None)
            self._partition()
            self._invalidate_render_cache()
            self._sync_input_focus(target)

    def _toggle_editor(self, app=None) -> None:
        self._toggle_pane("editor", app)

    def _toggle_terminal(self, app=None) -> None:
        self._toggle_pane("terminal", app)

    def _toggle_console(self, app=None) -> None:
        self._toggle_pane("console", app)

    def _cycle_layout(self, app=None) -> None:
        tab = self.active_tab
        visible = tab.visible_panes
        if len(visible) < 2:
            return
        new_layout = next_layout(visible, tab.layout_preference)
        tab.layout_preference = new_layout
        if self.notice == LAST_PANE_NOTICE:
            self._set_notice(None)
        self._partition()
        self._invalidate_render_cache()

    def _submit_run_form(self, app) -> None:
        if app is None:
            app = self._app
        if app is None:
            return
        text = self._run_form
        self.close_run_overlay(app)
        try:
            form_expr = _parse_run_expression(text)
        except Exception as exc:
            message = str(exc)
            self._append_console([message])
            self._flash(app, message, "error")
            return
        session = getattr(app, "session", None)
        if session is None:
            message = "Session is unavailable."
            self._append_console([message])
            self._flash(app, message, "error")
            return
        self._stop_app(app)
        source = self.editor.text()
        capture = io.StringIO()
        self.active_tab.capture = capture
        create = getattr(session, "create_app_machine", None)
        if not callable(create):
            message = "App machine support is unavailable."
            self._append_console([message])
            self._flash(app, message, "error")
            return
        try:
            created = create(source, console_stream=capture)
        except Exception as exc:
            message = str(exc)
            if "Invalid definition form" in message:
                self._set_notice(SCRIPT_NOTICE)
            else:
                self._set_notice(None)
            self._append_console([message])
            self._flash(app, message, "error")
            return
        self._set_notice(None)
        if not isinstance(created, tuple) or len(created) != 2:
            message = "App machine could not be created."
            self._append_console([message])
            self._flash(app, message, "error")
            return
        machine, env = created
        self._ensure_terminal_focus(app)
        rects = self._partition()
        terminal_rect = self._terminal_rect(rects)
        if terminal_rect is None:
            self._append_console([TOO_SMALL_NOTICE])
            self._flash(app, TOO_SMALL_NOTICE, "error")
            return
        term_rows, term_cols = content_rect(terminal_rect)
        if term_rows < 2 or term_cols < MIN_PANE_COLS:
            self._append_console([TOO_SMALL_NOTICE])
            self._flash(app, TOO_SMALL_NOTICE, "error")
            return
        if not self._start_app(
            machine, env, form_expr, term_rows, term_cols
        ):
            reason = self.active_tab.reason or "App failed to start."
            self.active_tab.capture = capture
            self._append_console([reason])
            self._flash(app, reason, "error")
            return
        self.active_tab.capture = capture
        self.active_tab.console_scroll = 0
        self._invalidate_render_cache()

    def _promote_definition(self, app=None) -> None:
        if app is None:
            app = self._app
        row, col = self.editor.input_index
        form_text = find_form_at_cursor(
            list(self.editor.input or []), row, col
        )
        if form_text is None:
            self._set_notice(CURSOR_NOT_DEFINITION_NOTICE)
            return
        name = _definition_name(form_text)
        if name is None:
            self._set_notice(CURSOR_NOT_DEFINITION_NOTICE)
            return
        session = getattr(app, "session", None) if app is not None else None
        if session is None:
            return
        self._set_notice(None)
        outcome = session.evaluate("studio", form_text)
        error = getattr(outcome, "error", None)
        if error is not None:
            self._append_console([str(error)])
            self._flash(app, str(error), "error")
            return
        try:
            session.promote("studio", name)
        except SessionError as exc:
            self._append_console([str(exc)])
            self._flash(app, str(exc), "error")
            return
        message = f"Moved '{name}' to main."
        self._append_console([message])
        self._flash(app, message, "success")

    def _save_buffer(self, app) -> None:
        if app is None:
            app = self._app
        buf = self.active_tab
        if buf.path is None:
            self._set_notice(NO_PATH_NOTICE)
            return
        path = Path(buf.path)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(buf.editor.text(), encoding="utf-8")
        except OSError as exc:
            self._set_notice(f"Failed to save {buf.name}: {exc}")
            return
        buf.editor.mark_saved()
        self._set_notice(None)
        if app is not None:
            flash = getattr(app, "flash", None)
            if callable(flash):
                flash(f"Saved {buf.name}.", "success")

    def cycle_buffer(self, app=None) -> None:
        if len(self.tabs) <= 1:
            return
        self.active_index = (self.active_index + 1) % len(self.tabs)
        self._after_activate(app)

    def close_buffer(self, app=None) -> None:
        if not self.tabs:
            return
        if self.dirty:
            if not (
                self._close_pending and self.notice == UNSAVED_NOTICE
            ):
                self._close_pending = True
                self.notice = UNSAVED_NOTICE
                return
        target = app if app is not None else self._app
        closing = self.active_tab
        if (
            closing.running
            or closing.machine is not None
            or closing.capture is not None
        ):
            self._stop_tab_app(closing, app)
        if len(self.tabs) <= 1:
            self.tabs = [
                self._make_tab(None, "untitled", "", app=target)
            ]
            self.active_index = 0
        else:
            del self.tabs[self.active_index]
            if self.active_index >= len(self.tabs):
                self.active_index = len(self.tabs) - 1
        self._after_activate(app)

    # -- open-create overlay ------------------------------------------------

    def _data_dir(self) -> Optional[Path]:
        app = self._app
        data_dir = getattr(app, "data_dir", None) if app is not None else None
        if data_dir is not None:
            return Path(data_dir)
        session = getattr(app, "session", None) if app is not None else None
        base_path = (
            getattr(session, "base_path", None) if session is not None else None
        )
        if base_path is not None:
            path = Path(base_path)
            if path.parent.name == "envs":
                return path.parent.parent
        return None

    def _env_rows(self) -> List[str]:
        data_dir = self._data_dir()
        if data_dir is None:
            return []
        envs_dir = data_dir / "envs"
        try:
            if not envs_dir.is_dir():
                return []
            return sorted(
                path.name
                for path in envs_dir.glob("*.aex")
                if path.is_file()
            )
        except OSError:
            return []

    def _filtered_open_rows(self) -> List[str]:
        rows = self._env_rows()
        needle = self._open_filter.strip().lower()
        if not needle:
            return rows
        return [name for name in rows if needle in name.lower()]

    def open_overlay(self, app=None) -> None:
        if app is not None:
            self._app = app
        self.overlay = "open"
        self._open_filter = ""
        self._open_index = 0
        self._open_scroll = 0
        self._close_pending = False
        self._invalidate_render_cache()
        self._sync_input_focus(app)

    def close_overlay(self, app=None) -> None:
        self.overlay = None
        self._open_filter = ""
        self._open_index = 0
        self._open_scroll = 0
        self._invalidate_render_cache()
        self._sync_input_focus(app)

    def open_run_overlay(self, app=None) -> None:
        if app is not None:
            self._app = app
        self.overlay = "run"
        self._run_form = ""
        self._close_pending = False
        self._invalidate_render_cache()
        self._sync_input_focus(app)

    def close_run_overlay(self, app=None) -> None:
        self.overlay = None
        self._run_form = ""
        self._invalidate_render_cache()
        self._sync_input_focus(app)

    def _run_form_backspace(self) -> None:
        if self._run_form:
            self._run_form = self._run_form[:-1]

    def _handle_run_key(self, app, key) -> None:
        if key in ("\r", "\n"):
            self._submit_run_form(app)
            return
        if key == "\x1b":
            self.close_run_overlay(app)
            return
        if key in ("\x08", "\x7f"):
            self._run_form_backspace()
            return
        if len(key) == 1 and 32 <= ord(key) != 127:
            self._run_form += key

    def _reset_open_selection(self) -> None:
        self._open_index = 0
        self._open_scroll = 0

    def _open_backspace(self) -> None:
        if self._open_filter:
            self._open_filter = self._open_filter[:-1]
            self._reset_open_selection()

    def _handle_overlay_key(self, app, key) -> None:
        if key in ("\r", "\n"):
            self._resolve_open(app)
            return
        if key == "\x1b":
            self.close_overlay(app)
            return
        if key in ("\x08", "\x7f"):
            self._open_backspace()
            return
        if len(key) == 1 and 32 <= ord(key) != 127:
            self._open_filter += key
            self._reset_open_selection()

    def _resolve_target(self, raw: str) -> Optional[Path]:
        raw = raw.strip()
        if not raw:
            return None
        data_dir = self._data_dir()
        if _looks_like_path(raw):
            path = Path(raw).expanduser()
            if path.is_absolute():
                return path
            return data_dir / path if data_dir is not None else path
        stem = raw[:-4] if raw.lower().endswith(".aex") else raw
        name = slugify(stem)
        if not name.endswith(".aex"):
            name = f"{name}.aex"
        envs_dir = (
            data_dir / "envs" if data_dir is not None else Path("envs")
        )
        return envs_dir / name

    def _resolve_open(self, app) -> None:
        raw = self._open_filter.strip()
        if raw:
            target = self._resolve_target(raw)
            if target is not None:
                self._open_resolved_path(target, app)
            return
        rows = self._filtered_open_rows()
        data_dir = self._data_dir()
        if rows and data_dir is not None:
            index = max(0, min(self._open_index, len(rows) - 1))
            self._open_resolved_path(
                data_dir / "envs" / rows[index], app
            )
            return
        target = self._resolve_target(self._open_filter)
        if target is None:
            return
        self._open_resolved_path(target, app)

    def _open_resolved_path(self, path: Path, app=None) -> bool:
        text = ""
        try:
            exists = path.exists()
        except OSError as exc:
            self._flash(app, f"Failed to read {path.name}: {exc}", "error")
            return False
        if exists:
            try:
                text = path.read_text(encoding="utf-8")
            except OSError as exc:
                self._flash(
                    app, f"Failed to read {path.name}: {exc}", "error"
                )
                return False
        target_index: Optional[int] = None
        for index, buf in enumerate(self.tabs):
            if buf.path is not None and _same_path(buf.path, path):
                target_index = index
                break
        if target_index is None:
            target = app if app is not None else self._app
            self.tabs.append(
                self._make_tab(path, path.name, text, app=target)
            )
            target_index = len(self.tabs) - 1
        self.active_index = target_index
        self.overlay = None
        self._open_filter = ""
        self._open_index = 0
        self._open_scroll = 0
        self._after_activate(app)
        return True

    def open_document(self, app, target: str) -> bool:
        raw = (target or "").strip()
        if not raw:
            return False
        path = self._resolve_target(raw)
        if path is None:
            return False
        return self._open_resolved_path(path, app)

    # -- command palette ----------------------------------------------------

    def open_palette(self, app=None) -> None:
        if app is not None:
            self._app = app
        self.overlay = "palette"
        self._palette_filter = ""
        self._palette_index = 0
        self._invalidate_render_cache()
        self._sync_input_focus(app)

    def close_palette(self, app=None) -> None:
        self.overlay = None
        self._palette_filter = ""
        self._palette_index = 0
        self._invalidate_render_cache()
        self._sync_input_focus(app)

    def _filtered_palette_commands(self) -> List[Tuple[str, str]]:
        needle = self._palette_filter.strip().lower()
        if not needle:
            return list(PALETTE_COMMANDS)
        return [
            (name, action)
            for name, action in PALETTE_COMMANDS
            if needle in name.lower()
        ]

    def _reset_palette_selection(self) -> None:
        self._palette_index = 0

    def _palette_columns(self, width: int) -> int:
        return 2 if width >= PALETTE_TWO_COLUMN_WIDTH else 1

    def _move_palette(self, delta: int) -> None:
        commands = self._filtered_palette_commands()
        if not commands:
            self._palette_index = 0
            return
        self._palette_index = (self._palette_index + delta) % len(commands)

    def _palette_backspace(self) -> None:
        if self._palette_filter:
            self._palette_filter = self._palette_filter[:-1]
            self._reset_palette_selection()

    def _handle_palette_key(self, app, key) -> None:
        if key in ("\r", "\n"):
            self._run_palette_selected(app)
            return
        if key == "\x1b":
            self.close_palette(app)
            return
        if key in ("\x08", "\x7f"):
            self._palette_backspace()
            return
        if len(key) == 1 and 32 <= ord(key) != 127:
            self._palette_filter += key
            self._reset_palette_selection()

    def _run_palette_selected(self, app) -> None:
        commands = self._filtered_palette_commands()
        if not commands:
            return
        index = max(0, min(self._palette_index, len(commands) - 1))
        _, action_name = commands[index]
        self.close_palette(app)
        action = getattr(self, action_name)
        action(app)

    # -- tabs ---------------------------------------------------------------

    def tab_labels(self) -> List[str]:
        labels = [buf.label for buf in self.tabs]
        labels.append(TAB_PLUS)
        return labels

    def _tab_lines(self, width: int) -> List[str]:
        width = max(1, int(width))
        rendered = TabStrip(self.tab_labels()).render(
            width, self.active_index, STYLES
        )
        return [fit_visible(line, width) for line in rendered]

    def _tab_row_count(self, width: Optional[int] = None) -> int:
        width = self._width if width is None else width
        return len(self._tab_lines(width))

    # -- page hooks ---------------------------------------------------------

    def handle_delete(self, app=None) -> bool:
        if self.overlay == "palette":
            self._palette_backspace()
            return True
        if self.overlay == "open":
            self._open_backspace()
            return True
        if self.overlay == "run":
            self._run_form_backspace()
            return True
        if self.active_tab.focus_pane == "terminal":
            self._forward_key(app, "backspace")
            return True
        if self.active_tab.focus_pane == "console":
            return True
        return False

    def handle_enter(self, app) -> bool:
        if self.overlay == "palette":
            self._run_palette_selected(app)
            return True
        if self.overlay == "open":
            self._resolve_open(app)
            return True
        if self.overlay == "run":
            self._submit_run_form(app)
            return True
        if self.active_tab.focus_pane == "terminal":
            self._forward_key(app, "enter")
            return True
        if self.active_tab.focus_pane == "console":
            return True
        return False

    def _handle_host_control(self, app, key) -> bool:
        action = VIEW_CONTROLS.get(key)
        if action is not None:
            getattr(self, action)(app)
            return True
        if key == "\x17":
            self.open_run_overlay(app)
            return True
        if key == "\x0f":
            self.open_palette(app)
            return True
        if key == "\x0b":
            self.close_buffer(app)
            return True
        if key == "\r" or key == "\n":
            return self.handle_enter(app)
        return False

    def handle_key(self, app, key) -> None:
        if self.overlay == "palette":
            self._handle_palette_key(app, key)
            return
        if self.overlay == "open":
            self._handle_overlay_key(app, key)
            return
        if self.overlay == "run":
            self._handle_run_key(app, key)
            return
        if key == "\x1b":
            self.handle_escape(app)
            return
        if key == "\t":
            return
        if self._handle_host_control(app, key):
            return
        if self.active_tab.focus_pane == "editor":
            return
        if self.active_tab.focus_pane == "console":
            return
        if self.active_tab.focus_pane == "terminal":
            if len(key) == 1 and 32 <= ord(key) != 127:
                if key == " ":
                    self._forward_key(app, "space")
                else:
                    self._forward_key(app, key)
            elif key in ("\r", "\n"):
                self._forward_key(app, "enter")
            return

    def handle_vertical(
        self, direction_or_app, maybe_direction=None
    ) -> bool:
        if maybe_direction is None:
            direction = direction_or_app
            app = self._app
        else:
            app = direction_or_app
            direction = maybe_direction
        if self.overlay == "palette":
            if direction not in ("up", "down"):
                return False
            step = self._palette_columns(self._width)
            self._move_palette(-step if direction == "up" else step)
            return True
        if direction not in ("up", "down"):
            return False
        if self.overlay == "run":
            return True
        if self.overlay == "open":
            rows = self._filtered_open_rows()
            if rows:
                delta = -1 if direction == "up" else 1
                self._open_index = max(
                    0, min(len(rows) - 1, self._open_index + delta)
                )
            return True
        if self.active_tab.focus_pane == "editor":
            return self.editor.navigate_input(direction)
        if self.active_tab.focus_pane == "terminal":
            if self.active_tab.running and self.active_tab.machine is not None:
                self._forward_key(app, direction)
            return True
        if self.active_tab.focus_pane == "console":
            self._scroll_console(1 if direction == "up" else -1)
            return True
        return False

    def handle_horizontal(
        self, direction_or_app, maybe_direction=None
    ) -> bool:
        if maybe_direction is None:
            direction = direction_or_app
            app = self._app
        else:
            app = direction_or_app
            direction = maybe_direction
        if direction not in ("left", "right"):
            return False
        if self.overlay is not None:
            return True
        if self.active_tab.focus_pane == "terminal":
            self._forward_key(app, direction)
            return True
        if self.active_tab.focus_pane == "console":
            return True
        return False

    def handle_special_key(self, app, name) -> bool:
        if self.overlay == "palette":
            if name not in ("home", "end", "delete", "page_up", "page_down"):
                return False
            if name in ("page_up", "page_down"):
                step = self._palette_columns(self._width)
                self._move_palette(-step if name == "page_up" else step)
            return True
        if name not in ("home", "end", "delete", "page_up", "page_down"):
            return False
        if self.overlay == "run":
            return True
        if self.overlay == "open":
            return True
        if self.active_tab.focus_pane == "terminal":
            if self.active_tab.running and self.active_tab.machine is not None:
                self._forward_key(app, name)
            return True
        if self.active_tab.focus_pane == "console":
            if name == "page_up":
                self._scroll_console(max(1, self._console_rows()))
            elif name == "page_down":
                self._scroll_console(-max(1, self._console_rows()))
            return True
        if self.active_tab.focus_pane != "editor":
            return False
        if name == "home":
            self.editor.home()
        elif name == "end":
            self.editor.end()
        elif name == "delete":
            self.editor.delete_forward()
        elif name == "page_up":
            self._scroll_editor(-max(1, self._editor_content_rows()))
        elif name == "page_down":
            self._scroll_editor(max(1, self._editor_content_rows()))
        return True

    def handle_escape(self, app) -> bool:
        if self.overlay == "palette":
            self.close_palette(app)
            return True
        if self.overlay == "open":
            self.close_overlay(app)
            return True
        if self.overlay == "run":
            self.close_run_overlay(app)
            return True
        if self.active_tab.focus_pane != "editor":
            if "editor" in self.active_tab.visible_panes:
                self._set_focus(app, "editor")
                return True
            if app is not None:
                go_to = getattr(app, "go_to", None)
                if callable(go_to):
                    go_to(getattr(app, "previous_view", None) or "menu")
            return True
        if app is not None:
            go_to = getattr(app, "go_to", None)
            if callable(go_to):
                go_to(getattr(app, "previous_view", None) or "menu")
        return True

    def hint(self, app=None) -> Optional[str]:
        if self.overlay == "palette":
            return PALETTE_HINT
        if self.overlay == "open":
            return OPEN_HINT
        if self.overlay == "run":
            return RUN_HINT
        if self.active_tab.focus_pane == "terminal":
            hint = TERMINAL_HINT
        elif self.active_tab.focus_pane == "console":
            hint = CONSOLE_HINT
        else:
            hint = EDITOR_HINT
        if self.active_tab.running:
            hint = hint.replace(RUN_HINT_SEGMENT, "", 1)
        return hint

    # -- scrolling ----------------------------------------------------------

    def _scroll_editor(self, delta: int) -> None:
        total = len(self.editor.input or [])
        rows = max(1, self._editor_content_rows())
        max_scroll = max(0, total - rows)
        current = max(0, min(self.active_tab.editor_scroll, max_scroll))
        self.active_tab.editor_scroll = max(0, min(max_scroll, current + delta))
        self._invalidate_render_cache()

    def _console_lines(self) -> List[str]:
        stream = self.active_tab.capture
        if stream is None:
            return []
        try:
            text = stream.getvalue()
        except Exception:
            return []
        if not text:
            return []
        lines = text.split("\n")
        if len(lines) > 1 and lines[-1] == "":
            lines.pop()
        return lines

    def _scroll_console(self, delta: int) -> None:
        rows = self._console_rows()
        if rows <= 0:
            self.active_tab.console_scroll = 0
            return
        lines = self._console_lines()
        max_scroll = max(0, len(lines) - rows)
        current = max(0, min(self.active_tab.console_scroll, max_scroll))
        self.active_tab.console_scroll = max(0, min(max_scroll, current + delta))

    def _terminal_marker(self) -> tuple:
        machine = self.active_tab.machine
        terminal = (
            getattr(machine, "terminal", None)
            if machine is not None
            else None
        )
        if terminal is None:
            return (None,)
        return (terminal, terminal.mutation_count)

    def _console_marker(self) -> tuple:
        tab = self.active_tab
        capture = tab.capture
        if capture is None:
            return (None, 0, tab.console_scroll)
        return (capture, capture.tell(), tab.console_scroll)

    def _console_window(
        self, stream, width: int, rows: int, scroll: int
    ) -> Tuple[List[str], int]:
        if rows <= 0:
            return [], scroll
        lines: List[str] = []
        if stream is not None:
            try:
                text = stream.getvalue()
            except Exception:
                text = ""
            if text:
                lines = text.split("\n")
                if len(lines) > 1 and lines[-1] == "":
                    lines.pop()
        max_scroll = max(0, len(lines) - rows)
        clamped = max(0, min(scroll, max_scroll))
        end = len(lines) - clamped
        start = max(0, end - rows)
        window = lines[start:end]
        out: List[str] = []
        for line in window:
            plain = _sanitize_plain(line)
            out.append(fit_visible(f"{STYLES.text}{plain}{RESET}", width))
        blank = fit_visible("", width)
        while len(out) < rows:
            out.append(blank)
        return out[:rows], clamped

    # -- geometry -----------------------------------------------------------

    def _content_geometry_key(self) -> tuple:
        return (
            self._width,
            self._window_rows,
            self.active_index,
            self.active_tab,
            self.active_tab.visible_panes,
            self.active_tab.layout_preference,
            self.overlay,
            tuple(tab.label for tab in self.tabs),
            tuple(sorted((self.rects or {}).items())),
        )

    def _pane_height(self) -> int:
        return max(1, self._window_rows - FIXED_ROWS)

    def _body_rows(self) -> int:
        return max(
            1,
            self._pane_height()
            - HEADER_ROWS
            - self._tab_row_count()
            - 1,
        )

    def _split_cols_widths(self, width: Optional[int] = None) -> Tuple[int, int]:
        total = max(1, self._width if width is None else int(width))
        left = total // 2
        right = total - left
        return max(1, left), max(1, right)

    def _editor_content_rows(self) -> int:
        rects = self._partition()
        if rects is not None and "editor" in rects:
            return max(1, content_rect(rects["editor"])[0])
        return max(1, self._body_rows() - 2)

    def _editor_content_cols(self) -> int:
        rects = self._partition()
        if rects is not None and "editor" in rects:
            return max(1, content_rect(rects["editor"])[1])
        return max(1, self._width)

    def _editor_width(self) -> int:
        return self._editor_content_cols()

    def _editor_rows(self) -> int:
        return self._editor_content_rows()

    def _console_rows(self) -> int:
        rects = self._partition()
        if rects is not None and "console" in rects:
            return max(1, content_rect(rects["console"])[0])
        return 0

    # -- rendering ----------------------------------------------------------

    def _header_meta(self) -> str:
        parts = [f"base {self.active_tab.name}"]
        session = getattr(self._app, "session", None) if self._app is not None else None
        if session is not None:
            env_hash = getattr(session, "env_hash", None)
            if callable(env_hash):
                value = env_hash()
                if isinstance(value, (bytes, bytearray)):
                    hex_text = bytes(value).hex()[:8]
                else:
                    hex_text = str(value).removeprefix("0x")[:8]
                parts.append(f"env 0x{hex_text}")
        visible = self.active_tab.visible_panes
        if visible == ("editor",):
            return " · ".join(parts)
        base_meta = " · ".join(parts)
        extra = [f"panes {','.join(visible)}"]
        if len(visible) >= 2:
            extra.append(
                f"layout {effective_layout(visible, self.active_tab.layout_preference)}"
            )
        meta = base_meta + " · " + " · ".join(extra)
        max_meta = max(0, self._width - len("STUDIO") - 1)
        if len(meta) > max_meta and len(extra) == 2:
            meta = base_meta + " · " + extra[0] + " ·" + extra[1]
        return meta

    def _echo_line(self, width: int) -> str:
        width = max(1, int(width))
        if self.notice is None:
            return ""
        text = f"  {self.notice}"[:width]
        return f"{STYLES.busy}{text}{RESET}"

    def _editor_view(
        self, editor_width: int, editor_rows: int
    ) -> Tuple[List[str], Optional[Tuple[int, int]]]:
        raw_lines = self.editor.render_lines(editor_width)
        total = len(raw_lines)
        cursor_row, cursor_col = self.editor.cursor_position(editor_width)
        max_scroll = max(0, total - editor_rows)
        scroll = max(0, min(self.active_tab.editor_scroll, max_scroll))
        if self.active_tab.last_cursor_row is None or cursor_row != self.active_tab.last_cursor_row:
            if cursor_row < scroll:
                scroll = cursor_row
            elif cursor_row >= scroll + editor_rows:
                scroll = cursor_row - editor_rows + 1
            scroll = max(0, min(scroll, max_scroll))
            self.active_tab.last_cursor_row = cursor_row
        self.active_tab.editor_scroll = scroll
        visible = raw_lines[scroll : scroll + editor_rows]
        while len(visible) < editor_rows:
            visible.append("")
        fitted = [fit_visible(line, editor_width) for line in visible]
        cursor = None
        if scroll <= cursor_row < scroll + editor_rows:
            cursor = (cursor_row - scroll, cursor_col)
        return fitted, cursor

    def _editor_view_cached(
        self, editor_width: int, editor_rows: int
    ) -> Tuple[List[str], Optional[Tuple[int, int]]]:
        key = (
            id(self.editor),
            self.editor.text(),
            self.editor.input_index,
            self.active_tab.editor_scroll,
            self.active_tab.last_cursor_row,
            editor_width,
            editor_rows,
        )
        cached = self._render_cache.get("editor")
        if cached is not None and cached[0] == key:
            return cached[1], cached[2]
        lines, cursor = self._editor_view(editor_width, editor_rows)
        self._render_cache["editor"] = (key, lines, cursor)
        return lines, cursor

    def _terminal_view(self, width: int, rows: int) -> List[str]:
        machine = self.active_tab.machine
        terminal = (
            getattr(machine, "terminal", None)
            if machine is not None
            else None
        )
        if terminal is not None:
            snapshot = terminal.snapshot()
            lines: List[str] = []
            for row in range(rows):
                cells = snapshot[row] if row < len(snapshot) else ()
                lines.append(
                    fit_visible(encode_terminal_row(cells, width), width)
                )
            return lines
        blank = fit_visible("", width)
        return [blank for _ in range(max(0, rows))]

    def _console_view(self, width: int, rows: int) -> List[str]:
        lines, clamped = self._console_window(
            self.active_tab.capture,
            width,
            rows,
            self.active_tab.console_scroll,
        )
        self.active_tab.console_scroll = clamped
        return lines

    def _render_open_overlay(self, width: int, rows: int) -> List[str]:
        rows = max(1, rows)
        lines: List[str] = []
        if self._open_filter:
            lines.append(f"{STYLES.text}  {self._open_filter}{RESET}")
        else:
            lines.append(f"{STYLES.muted}  {OPEN_PLACEHOLDER}{RESET}")
        list_rows = max(0, rows - 2)
        if list_rows > 0:
            visible = self._filtered_open_rows()
            if not visible:
                self._open_scroll = 0
                lines.append(f"{STYLES.muted}  {NO_MATCH_NOTICE}{RESET}")
            else:
                self._open_index = max(
                    0, min(self._open_index, len(visible) - 1)
                )
                if self._open_index >= self._open_scroll + list_rows:
                    self._open_scroll = self._open_index - list_rows + 1
                if self._open_index < self._open_scroll:
                    self._open_scroll = self._open_index
                max_scroll = max(0, len(visible) - list_rows)
                self._open_scroll = max(
                    0, min(self._open_scroll, max_scroll)
                )
                window = visible[
                    self._open_scroll : self._open_scroll + list_rows
                ]
                for offset, name in enumerate(window):
                    position = self._open_scroll + offset
                    if position == self._open_index:
                        lines.extend(
                            build_strip(
                                width,
                                [(name, STYLES.selection_bold)],
                                [],
                                styles=STYLES,
                            )
                        )
                    else:
                        body, _ = render_segments(
                            [
                                ("  ", STYLES.text),
                                (name, STYLES.text_bold),
                            ],
                            width,
                        )
                        lines.append(body + (RESET if body else ""))
        while len(lines) < rows - 1:
            lines.append("")
        if rows >= 2:
            lines.append(self._echo_line(width))
        return [fit_visible(line, width) for line in lines]

    def _palette_box_line(self, content: str, width: int) -> str:
        inner = max(0, int(width) - 2)
        body = fit_visible(content, inner)
        return (
            f"{STYLES.border}{VERTICAL}{RESET}{body}"
            f"{STYLES.border}{VERTICAL}{RESET}"
        )

    def _palette_cell_widths(self, usable: int, cols: int) -> List[int]:
        if usable <= 0:
            return [0] * cols
        base = usable // cols
        widths = [base] * cols
        widths[-1] += usable - base * cols
        return widths

    def _palette_grid_line(
        self,
        row_index: int,
        commands: List[Tuple[str, str]],
        cols: int,
        widths: List[int],
        inner: int,
        selected_row: bool,
        width: int,
    ) -> str:
        texts: List[str] = []
        positions: List[Optional[int]] = []
        for col_index in range(cols):
            cell_width = widths[col_index]
            position = row_index * cols + col_index
            if position < len(commands):
                label = commands[position][0]
                text = ("  " + label)[:cell_width].ljust(cell_width)
                positions.append(position)
            else:
                text = " " * cell_width
                positions.append(None)
            texts.append(text)
        if selected_row:
            segments = []
            for text, position in zip(texts, positions):
                if position == self._palette_index:
                    style = STYLES.selection_bold
                else:
                    style = STYLES.selection_muted
                segments.append((text, style))
            strip = build_strip(inner, segments, [], styles=STYLES)[0]
            return (
                f"{STYLES.border}{VERTICAL}{RESET}{strip}"
                f"{STYLES.border}{VERTICAL}{RESET}"
            )
        body = "  " + "".join(texts) + "  "
        return self._palette_box_line(
            f"{STYLES.text}{body}{RESET}", width
        )

    def _render_palette(self, width: int, rows: int) -> List[str]:
        rows = max(1, rows)
        width = max(1, int(width))
        inner = max(0, width - 2)
        top = (
            f"{STYLES.border}{TOP_LEFT}{HORIZONTAL * inner}"
            f"{TOP_RIGHT}{RESET}"
        )
        separator = (
            f"{STYLES.border}{BOX_TEE_LEFT}{HORIZONTAL * inner}"
            f"{BOX_TEE_RIGHT}{RESET}"
        )
        bottom = (
            f"{STYLES.border}{BOTTOM_LEFT}{HORIZONTAL * inner}"
            f"{BOTTOM_RIGHT}{RESET}"
        )
        if self._palette_filter:
            filter_content = (
                f"  {STYLES.text}{self._palette_filter}{RESET}"
            )
        else:
            filter_content = (
                f"  {STYLES.muted}{PALETTE_PLACEHOLDER}{RESET}"
            )
        filter_line = self._palette_box_line(filter_content, width)

        commands = self._filtered_palette_commands()
        if commands:
            self._palette_index = (
                max(0, self._palette_index) % len(commands)
            )
        else:
            self._palette_index = 0
        cols = self._palette_columns(width)
        usable = max(0, inner - 4)
        widths = self._palette_cell_widths(usable, cols)
        command_lines: List[str] = []
        if not commands:
            command_lines.append(
                self._palette_box_line(
                    f"  {STYLES.muted}{NO_MATCH_NOTICE}{RESET}", width
                )
            )
        else:
            grid_rows = (len(commands) + cols - 1) // cols
            selected_row = self._palette_index // cols
            for row_index in range(grid_rows):
                command_lines.append(
                    self._palette_grid_line(
                        row_index,
                        commands,
                        cols,
                        widths,
                        inner,
                        row_index == selected_row,
                        width,
                    )
                )

        box = [top, filter_line, separator]
        box.extend(command_lines)
        box.append(bottom)
        if rows == 1:
            return [fit_visible(box[0], width)]
        available = max(0, rows - 1)
        lines = box[:available]
        while len(lines) < available:
            lines.append("")
        lines.append(self._echo_line(width))
        return [fit_visible(line, width) for line in lines]

    def _render_run_overlay(self, width: int, rows: int) -> List[str]:
        rows = max(1, rows)
        width = max(1, int(width))
        inner = max(0, width - 2)
        top = (
            f"{STYLES.border}{TOP_LEFT}{HORIZONTAL * inner}"
            f"{TOP_RIGHT}{RESET}"
        )
        bottom = (
            f"{STYLES.border}{BOTTOM_LEFT}{HORIZONTAL * inner}"
            f"{BOTTOM_RIGHT}{RESET}"
        )
        if self._run_form:
            content = f"  {STYLES.text}> {self._run_form}{RESET}"
        else:
            content = f"  {STYLES.muted}{RUN_PLACEHOLDER}{RESET}"
        prompt_line = self._palette_box_line(content, width)
        box = [top, prompt_line, bottom]
        if rows == 1:
            return [fit_visible(box[0], width)]
        available = max(0, rows - 1)
        lines = box[:available]
        while len(lines) < available:
            lines.append("")
        lines.append(self._echo_line(width))
        return [fit_visible(line, width) for line in lines]

    def render_with_cursor(self, cursor_active: bool = False):
        self.ensure_focus()
        width = max(1, self._width)
        lines = [
            fit_visible(line, width)
            for line in build_page_header(width, "STUDIO", self._header_meta())
        ]
        tab_lines = self._tab_lines(width)
        lines.extend(tab_lines)
        body_rows = self._body_rows()
        cursor_pos: Optional[Tuple[int, int]] = None
        self.element_spans = []

        overlay_rows = body_rows + 1
        if self.overlay == "palette":
            lines.extend(self._render_palette(width, overlay_rows))
            self._rendered_geometry = None
            self._terminal_seen = None
            self._console_seen = None
            return lines, cursor_pos
        if self.overlay == "open":
            lines.extend(self._render_open_overlay(width, overlay_rows))
            self._rendered_geometry = None
            self._terminal_seen = None
            self._console_seen = None
            return lines, cursor_pos
        if self.overlay == "run":
            lines.extend(self._render_run_overlay(width, overlay_rows))
            self._rendered_geometry = None
            self._terminal_seen = None
            self._console_seen = None
            return lines, cursor_pos

        rects = self._partition()
        if rects is None:
            notice = (
                f"{STYLES.busy}{PANES_NOTICE}{RESET}"
            )
            lines.append(fit_visible(notice, width))
            for _ in range(max(0, body_rows - 1)):
                lines.append(fit_visible("", width))
            lines.append(fit_visible(self._echo_line(width), width))
            self._rendered_geometry = None
            self._terminal_seen = None
            self._console_seen = None
            return lines, cursor_pos

        blocks, editor_cursor, editor_rect = self._load_pane_blocks(rects)
        lines.extend(
            self._compose_pane_area(rects, blocks, body_rows, width)
        )
        if "editor" in rects and "editor" in blocks:
            editor_start = (
                HEADER_ROWS
                + len(tab_lines)
                + editor_rect[0]
                + 1
            )
            content_rows, _ = content_rect(editor_rect)
            self.element_spans = [
                (editor_start, editor_start + content_rows - 1)
            ]
        input_ok = (
            getattr(self._app, "input_focus", True)
            if self._app is not None
            else True
        )
        if (
            cursor_active
            and input_ok
            and self.overlay is None
            and self.active_tab.focus_pane == "editor"
            and editor_rect is not None
            and editor_cursor is not None
        ):
            content_rows, content_cols = content_rect(editor_rect)
            cur_row, cur_col = editor_cursor
            if 0 <= cur_row < content_rows and 0 <= cur_col < content_cols:
                cursor_pos = (
                    HEADER_ROWS
                    + len(tab_lines)
                    + editor_rect[0]
                    + 1
                    + cur_row,
                    editor_rect[1] + cur_col,
                )
        lines.append(fit_visible(self._echo_line(width), width))
        self._rendered_geometry = (
            self._content_geometry_key(),
            self._tab_row_count(),
        )
        return lines, cursor_pos

    # -- page hooks for polling --------------------------------------------

    def content_updates(self, app):
        if (
            getattr(app, "active_view", None) != "studio"
            or self.overlay is not None
            or self.rects is None
            or self._rendered_geometry is None
            or self._content_geometry_key() != self._rendered_geometry[0]
        ):
            return [], None
        base = HEADER_ROWS + self._rendered_geometry[1]
        rects = self.rects
        tab = self.active_tab
        patches: List[Tuple[Tuple[int, int, int, int], List[str]]] = []
        terminal_marker = None
        console_marker = None
        console_scroll = None

        if "terminal" in rects and "terminal" in tab.visible_panes:
            rect = rects["terminal"]
            rows, cols = content_rect(rect)
            if rows > 0 and cols > 0:
                marker = self._terminal_marker()
                if marker != self._terminal_seen:
                    lines = self._terminal_view(cols, rows)
                    patches.append(
                        ((base + rect[0] + 1, rect[1], rows, cols), lines)
                    )
                    terminal_marker = marker

        if "console" in rects and "console" in tab.visible_panes:
            rect = rects["console"]
            rows, cols = content_rect(rect)
            if rows > 0 and cols > 0:
                marker = self._console_marker()
                if marker != self._console_seen:
                    capture, length, _scroll = marker
                    lines, clamped = self._console_window(
                        capture, cols, rows, tab.console_scroll
                    )
                    patches.append(
                        ((base + rect[0] + 1, rect[1], rows, cols), lines)
                    )
                    console_marker = (capture, length, clamped)
                    console_scroll = clamped

        if not patches:
            return [], None
        return patches, (terminal_marker, console_marker, console_scroll)

    def commit_content(self, app, pending) -> None:
        if pending is None:
            return
        terminal_marker, console_marker, console_scroll = pending
        if terminal_marker is not None:
            self._terminal_seen = terminal_marker
        if console_marker is not None:
            self._console_seen = console_marker
        if console_scroll is not None:
            self.active_tab.console_scroll = console_scroll

    def poll(self, app, now=None) -> bool:
        target = app if app is not None else self._app
        if target is None:
            return False
        self._update_layout(target)
        self._partition()
        if not self.active_tab.running or self.active_tab.machine is None:
            return False
        paused = self._is_paused(target)
        return self._poll_app(target, paused)
