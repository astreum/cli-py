import os
import sys
import time
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple

from utils.config import (
    load_validator_private_key,
    persist_node_latest_block_hash,
    update_node_settings,
)
from utils.latest_block import start_latest_block_hash_poller
from utils.tx_tracker import TransactionTracker, start_transaction_tracker
from astreum import Node, validate_blockchain, verify_blockchain
from astreum.communication.disconnect import disconnect_node
from astreum.communication.node import connect_node
from modes.tui.render import FLASH_STYLES, render_app
from modes.tui.pages.accounts.create import AccountCreatePage
from modes.tui.pages.accounts.list import AccountListPage
from modes.tui.pages.account_find import AccountSearchPage
from modes.tui.pages.menu import MenuPage
from modes.tui.pages.search import SearchPage
from modes.tui.pages.settings import SettingsPage
from modes.tui.pages.storage import StoragePage
from modes.tui.pages.terminal import TerminalPage
from modes.tui.pages.block_view import BlockSearchPage
from modes.tui.pages.transaction import TransactionPage
from modes.tui.pages.transaction_search import TransactionSearchPage

if os.name == "nt":
    import msvcrt
else:
    import select
    import termios
    import tty

HEADER_LINES = [
    " \u2588\u2588\u2588\u2588\u2588\u2557   \u2588\u2588\u2588\u2588\u2588\u2557  \u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2557 \u2588\u2588\u2588\u2588\u2588\u2588\u2557  \u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2557 \u2588\u2588\u2557   \u2588\u2588\u2557 \u2588\u2588\u2588\u2557   \u2588\u2588\u2588\u2557",
    "\u2588\u2588\u2554\u2550\u2550\u2588\u2588\u2557 \u2588\u2588\u2554\u2550\u2550\u2550\u255d  \u255a\u2550\u2550\u2588\u2588\u2554\u2550\u2550\u255d \u2588\u2588\u2554\u2550\u2550\u2588\u2588\u2557 \u2588\u2588\u2554\u2550\u2550\u2550\u2550\u255d \u2588\u2588\u2551   \u2588\u2588\u2551 \u2588\u2588\u2588\u2588\u2557 \u2588\u2588\u2588\u2588\u2551",
    "\u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2551 \u255a\u2588\u2588\u2588\u2588\u2588\u2557     \u2588\u2588\u2551    \u2588\u2588\u2588\u2588\u2588\u2588\u2554\u255d \u2588\u2588\u2588\u2588\u2588\u2557   \u2588\u2588\u2551   \u2588\u2588\u2551 \u2588\u2588\u2554\u2588\u2588\u2588\u2588\u2554\u2588\u2588\u2551",
    "\u2588\u2588\u2554\u2550\u2550\u2588\u2588\u2551  \u255a\u2550\u2550\u2550\u2588\u2588\u2557    \u2588\u2588\u2551    \u2588\u2588\u2554\u2550\u2550\u2588\u2588\u2557 \u2588\u2588\u2554\u2550\u2550\u255d   \u2588\u2588\u2551   \u2588\u2588\u2551 \u2588\u2588\u2551\u255a\u2588\u2588\u2554\u255d\u2588\u2588\u2551",
    "\u2588\u2588\u2551  \u2588\u2588\u2551 \u2588\u2588\u2588\u2588\u2588\u2588\u2554\u255d    \u2588\u2588\u2551    \u2588\u2588\u2551  \u2588\u2588\u2551 \u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2557 \u255a\u2588\u2588\u2588\u2588\u2588\u2588\u2554\u255d \u2588\u2588\u2551 \u255a\u2550\u255d \u2588\u2588\u2551",
    "\u255a\u2550\u255d  \u255a\u2550\u255d \u255a\u2550\u2550\u2550\u2550\u2550\u255d     \u255a\u2550\u255d    \u255a\u2550\u255d  \u255a\u2550\u255d \u255a\u2550\u2550\u2550\u2550\u2550\u2550\u255d  \u255a\u2550\u2550\u2550\u2550\u2550\u255d  \u255a\u2550\u255d     \u255a\u2550\u255d",
    "",
    " \u2588\u2588\u2588\u2588\u2588\u2588\u2557  \u2588\u2588\u2557      \u2588\u2588\u2557",
    "\u2588\u2588\u2554\u2550\u2550\u2550\u2550\u255d  \u2588\u2588\u2551      \u2588\u2588\u2551",
    "\u2588\u2588\u2551       \u2588\u2588\u2551      \u2588\u2588\u2551",
    "\u2588\u2588\u2551       \u2588\u2588\u2551      \u2588\u2588\u2551",
    "\u255a\u2588\u2588\u2588\u2588\u2588\u2588\u2557  \u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2557 \u2588\u2588\u2551",
    " \u255a\u2550\u2550\u2550\u2550\u2550\u255d  \u255a\u2550\u2550\u2550\u2550\u2550\u2550\u255d \u255a\u2550\u255d",
]
class App:
    lines: List[str]
    header_lines: Optional[Tuple[int, int]]
    body_lines: Optional[Tuple[int, int]]
    flash_message: Optional[str]
    flash_level: str

    def __init__(self, *, data_dir: Path, configs: dict[str, Any], node: Node) -> None:
        self.data_dir = data_dir
        self.configs = configs
        self.node = node
        poll_interval = self.configs["cli"]["latest_block_hash_poll_interval"]
        self.stop_latest_block_poller = start_latest_block_hash_poller(
            node=self.node,
            data_dir=self.data_dir,
            poll_interval=poll_interval,
        )
        self.tx_tracker: Optional[TransactionTracker] = None
        self.stop_tx_tracker: Callable[[], None] = lambda: None
        check_window = self.configs["cli"].get("tx_check_window", 64)
        check_stride = self.configs["cli"].get("tx_check_stride", 8)
        try:
            self.tx_tracker, self.stop_tx_tracker = start_transaction_tracker(
                node=self.node,
                data_dir=self.data_dir,
                poll_interval=poll_interval,
                check_window=check_window,
                check_stride=check_stride,
            )
        except Exception as exc:
            self.node.logger.warning("Transaction tracking is off: %s", exc)
        
        self.header_block = HEADER_LINES
        self.pages = {
            "menu": MenuPage(),
            "search": SearchPage(),
            "account_search": AccountSearchPage(),
            "account_list": AccountListPage(),
            "account_create": AccountCreatePage(),
            "block_search": BlockSearchPage(),
            "transaction_search": TransactionSearchPage(),
            "transaction_create": TransactionPage(),
            "terminal": TerminalPage(),
            "storage": StoragePage(),
            "settings": SettingsPage(),
        }

        self.active_view = "menu"
        self.previous_view = None
        self.input_focus = False

        self.lines = []
        self.line_offset = 0
        self.header_lines = None
        self.body_lines = None
        self.flash_message = None
        self.flash_level = "info"
        self.cursor_position = None
        self._run_cli_startup_actions()
        
        self.should_exit = False

    def flash(self, text: str, level: str = "info") -> None:
        if level not in FLASH_STYLES:
            raise ValueError(f"Unknown flash level: {level}")
        self.flash_message = text
        self.flash_level = level

    def flash_now(self, text: str, level: str = "busy") -> None:
        self.flash(text, level)
        render_app(self)

    def clear_flash(self) -> None:
        self.flash_message = None
        self.flash_level = "info"

    def go_to(self, view: str, previous: Optional[str] = None) -> None:
        self.previous_view = previous
        self.active_view = view
        self.clear_flash()

    def _run_cli_startup_actions(self) -> None:
        """Invoke optional CLI startup actions configured via settings."""
        cli_config = self.configs["cli"]

        if cli_config.get("on_startup_connect_node"):
            try:
                connect_node(self.node)
            except Exception:
                pass

        if cli_config.get("on_startup_validate_blockchain"):
            try:
                validator_key, error = load_validator_private_key(self.configs)
                if validator_key is None:
                    pass
                else:
                    validate_blockchain(self.node, validator_key)
            except Exception:
                pass

        if cli_config.get("on_startup_verify_blockchain"):
            try:
                verify_blockchain(self.node)
            except Exception:
                pass

    def handle_special_key(self, code: str):
        direction_map = {
            'H': "up",
            'P': "down",
            'K': "left",
            'M': "right",
            'A': "up",
            'B': "down",
            'D': "left",
            'C': "right",
        }
        direction = direction_map.get(code)
        if direction is None:
            return

        if self.input_focus:
            element = self.element_in_focus()
            if element is None:
                return
            
            element.navigate_input(direction=direction)
        else:
            page = self.pages[self.active_view]
            forward = direction == "down"
            if direction in ("up", "down"):
                if not page.has_selectable():
                    if direction == "up":
                        if self.line_offset > 0:
                            self.line_offset -= 1
                    else:
                        max_offset = max(0, len(self.lines) - self.window_rows)
                        if self.line_offset < max_offset:
                            self.line_offset += 1
                elif self._scroll_inside_focused(direction):
                    return
                page.navigate(forward=forward)
                return

    def _scroll_inside_focused(self, direction: str) -> bool:
        """Scroll within a focused element taller than the window; True if scrolled."""
        page = self.pages[self.active_view]
        if not self.body_lines or not (0 <= page.index < len(page.element_spans)):
            return False
        span_start, span_end = page.element_spans[page.index]
        start = self.body_lines[0] + span_start
        end = self.body_lines[0] + span_end
        if end - start + 1 <= self.window_rows:
            return False
        if direction == "down" and end >= self.line_offset + self.window_rows:
            self.line_offset += 1
            return True
        if direction == "up" and self.line_offset > start:
            self.line_offset -= 1
            return True
        return False

    def handle_enter(self) -> bool:
        element = self.element_in_focus()
        if element is None or not element.selectable:
            return

        if element.options:
            element.cycle_option()

        elif element.input:
            if self.input_focus:
                element.handle_input_enter()

            else:
                self.input_focus = True

        elif element.next:
            self.go_to(element.next, previous=self.active_view)
        
        elif element.action:
            element.action(app=self)

    def handle_delete(self):
        element = self.element_in_focus()
        if element is None:
            return

        if element.input:
            if self.input_focus:
                element.handle_input_delete()
        
    def handle_return(self):
        if self.input_focus:
            self.input_focus = False
            return

        self.go_to(self.previous_view or "menu")
    
    def handle_char(self, key):
        if not self.input_focus:
            return

        element = self.element_in_focus()
        if element is None:
            return
            
        if not hasattr(element, 'handle_input'):
            return

        element.handle_input(char=key)

    def element_in_focus(self) -> Optional["PageElement"]:
        page = self.pages.get(self.active_view)
        if page is None:
            return None
            
        if not hasattr(page, 'elements') or not hasattr(page, 'index'):
            return None
            
        if not isinstance(page.elements, list):
            return None
            
        if not (0 <= page.index < len(page.elements)):
            return None
        
        return page.elements[page.index]


class KeyboardInput:
    def __init__(self) -> None:
        self._is_windows = os.name == "nt"
        self._fd: Optional[int] = None
        self._old_settings: Optional[List[Any]] = None

    def __enter__(self) -> "KeyboardInput":
        if not self._is_windows:
            self._fd = sys.stdin.fileno()
            self._old_settings = termios.tcgetattr(self._fd)
            tty.setcbreak(self._fd)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if not self._is_windows and self._fd is not None and self._old_settings is not None:
            termios.tcsetattr(self._fd, termios.TCSADRAIN, self._old_settings)

    def read_event(self) -> Optional[Tuple[str, str]]:
        if self._is_windows:
            if not msvcrt.kbhit():
                return None
            key = msvcrt.getwch()
            if key in ("\x00", "\xe0"):
                extended = msvcrt.getwch()
                return ("special", extended)
            return ("char", key)

        if self._fd is None:
            return None

        ready, _, _ = select.select([sys.stdin], [], [], 0)
        if not ready:
            return None

        ch = sys.stdin.read(1)
        if ch == "\x1b":
            ready, _, _ = select.select([sys.stdin], [], [], 0)
            if not ready:
                return ("char", ch)
            next_ch = sys.stdin.read(1)
            if next_ch != "[":
                return ("char", ch)
            if not select.select([sys.stdin], [], [], 0)[0]:
                return ("char", ch)
            arrow = sys.stdin.read(1)
            return ("special", arrow)
        return ("char", ch)


def shutdown_node(app: App) -> list[str]:
    """Stop the node and save the claim values of a long term provider.

    Returns:
        The error lines to show the user. Empty when all steps succeed.
    """
    if not app.node.is_connected:
        return []
    try:
        app.flash_now("Stopping node")
    except Exception:
        pass
    try:
        claim_values = disconnect_node(app.node)
    except Exception as exc:
        return [f"Failed to stop the node: {exc}"]
    if not getattr(app.node, "is_storage_provider", False):
        return []
    values = {key: value for key, value in claim_values.items() if value is not None}
    if not values:
        return []
    try:
        update_node_settings(app.data_dir, values)
    except (OSError, ValueError, TypeError) as exc:
        return [f"Failed to save the claim values: {exc}"]
    return []


def run_tui(*, data_dir: Path, configs: dict[str, Any], node: Node) -> int:
    app = App(data_dir=data_dir, configs=configs, node=node)

    sys.stdout.write(f"\033[?1049h\033[?25l")
    sys.stdout.flush()
    render_app(app)

    try:
        with KeyboardInput() as keyboard:
            last_render = time.time()
            while not app.should_exit:
                updated = False

                event = keyboard.read_event()
                if event is not None:
                    kind, key = event
                    if kind == "special":
                        app.handle_special_key(key)
                    elif key in ("\r", "\n"):
                        app.handle_enter()
                    elif key == "\x1b":
                        app.handle_return()
                    elif key in ("\x08", "\x7f"):
                        app.handle_delete()
                    else:
                        app.handle_char(key)
                    updated = True

                now = time.time()
                if now - last_render >= 1.0:
                    updated = True
                    last_render = now

                if updated:
                    render_app(app)

                time.sleep(0.01)

    except KeyboardInterrupt:
        pass
    finally:
        errors: list[str] = []
        try:
            try:
                if hasattr(app, "stop_latest_block_poller"):
                    app.stop_latest_block_poller()
                if hasattr(app, "stop_tx_tracker"):
                    app.stop_tx_tracker()
                errors = shutdown_node(app)
            except KeyboardInterrupt:
                errors = ["Node stop interrupted. The claim values are not saved."]
            latest_hash = app.node.latest_block_hash
            if latest_hash is not None:
                persist_node_latest_block_hash(
                    data_dir=app.data_dir,
                    latest_block_hash=latest_hash,
                    logger=app.node.logger,
                )
        finally:
            sys.stdout.write(f"\033[?1049l\033[?25h")
            sys.stdout.flush()
            for line in errors:
                print(line, file=sys.stderr)

    return 0
