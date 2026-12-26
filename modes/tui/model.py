import os
import select
import sys
import time
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple

from utils.config import (
    load_validator_private_key,
    persist_node_latest_block_hash,
    resolve_tui_fps,
    update_node_settings,
)
from utils.latest_block import start_latest_block_hash_poller
from utils.session import SessionError, create_session
from utils.tx_tracker import TransactionTracker, start_transaction_tracker
from astreum import Node, validate_blockchain, verify_blockchain
from astreum.communication.disconnect import disconnect_node
from astreum.communication.node import connect_node
from modes.tui.keys import MAX_SEQUENCE, parse_key
from modes.tui.greetings import consume_first_boot
from modes.tui.rail import RAIL_ITEMS, rail_index_for_view
from modes.tui.render import FLASH_STYLES, render_app, render_content
from modes.tui.splash import show_start_screen, show_stop_screen
from modes.tui.styles import DEFAULT_THEME, STYLES
from modes.tui.pages.accounts.detail import AccountDetailPage
from modes.tui.pages.accounts.list import AccountListPage
from modes.tui.pages.account_find import AccountSearchPage
from modes.tui.pages.menu import MenuPage
from modes.tui.pages.search import SearchPage
from modes.tui.pages.settings import SettingsPage
from modes.tui.pages.storage import StoragePage
from modes.tui.pages.environment import EnvironmentPage
from modes.tui.pages.environments import EnvironmentsPage
from modes.tui.pages.studio import StudioPage
from modes.tui.pages.block_view import BlockSearchPage
from modes.tui.pages.transaction_search import TransactionSearchPage

if os.name == "nt":
    import msvcrt
else:
    import termios
    import tty


# Named special keys shared by Windows extended codes and CSI sequences.
# H and F map to home/end only on POSIX, where they are not arrow codes.
SPECIAL_KEY_NAMES = {
    "G": "home",
    "O": "end",
    "S": "delete",
    "I": "page_up",
    "Q": "page_down",
    "1~": "home",
    "7~": "home",
    "4~": "end",
    "3~": "delete",
    "5~": "page_up",
    "6~": "page_down",
}
if os.name != "nt":
    SPECIAL_KEY_NAMES.update({"H": "home", "F": "end"})


class App:
    lines: List[str]
    flash_message: Optional[str]
    flash_level: str
    # Defaults keep hand-built App instances in the page region; __init__ sets them too.
    focus_region: str = "main"
    rail_index: Optional[int] = None

    def __init__(
        self,
        *,
        data_dir: Path,
        configs: dict[str, Any],
        node: Node,
        env_value: Optional[str] = None,
    ) -> None:
        self.data_dir = data_dir
        self.configs = configs
        self.node = node
        self.session = create_session(
            data_dir, configs, node, env_value=env_value
        )
        self.session.channel("studio")
        self.first_boot = consume_first_boot(self.data_dir)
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

        self.pages = {
            "menu": MenuPage(),
            "search": SearchPage(),
            "account_search": AccountSearchPage(),
            "account_list": AccountListPage(),
            "account_detail": AccountDetailPage(),
            "block_search": BlockSearchPage(),
            "transaction_search": TransactionSearchPage(),
            "environments": EnvironmentsPage(),
            "environment": EnvironmentPage(),
            "studio": StudioPage(),
            "storage": StoragePage(),
            "settings": SettingsPage(),
        }

        self.active_view = "menu"
        self.previous_view = None
        self.input_focus = False
        self.focus_region = "main"
        self.rail_index = None
        self.body_offset = 0
        self.pane_cols = 0
        self.pane_top = 0
        self.pane_height = 0
        self.content_height = 0

        self.lines = []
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
        if view != self.active_view:
            pages = getattr(self, "pages", None)
            old_page = (
                pages.get(self.active_view) if isinstance(pages, dict) else None
            )
            leave = getattr(old_page, "on_leave", None)
            if callable(leave):
                leave(self)
            self.body_offset = 0
            page = pages.get(view) if isinstance(pages, dict) else None
            hook = getattr(page, "on_enter", None)
            if callable(hook):
                hook(self)
        self.previous_view = previous
        self.active_view = view
        pages = getattr(self, "pages", None)
        page = pages.get(view) if isinstance(pages, dict) else None
        self.input_focus = bool(getattr(page, "auto_focus_input", False))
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

    def toggle_focus(self) -> None:
        if self.focus_region == "rail":
            self.focus_region = "main"
            return
        self.focus_region = "rail"
        index = rail_index_for_view(self.active_view)
        self.rail_index = 0 if index is None else index
        self.input_focus = False

    def move_rail(self, delta: int) -> None:
        current = self.rail_index or 0
        self.rail_index = (current + delta) % len(RAIL_ITEMS)

    def activate_rail(self) -> None:
        item = RAIL_ITEMS[self.rail_index or 0]
        if item.view is None:
            self.should_exit = True
        else:
            self.go_to(item.view, previous=self.active_view)
        self.focus_region = "main"

    def handle_special_key(self, code: str):
        name = SPECIAL_KEY_NAMES.get(code)
        if name is not None and self.focus_region == "main":
            page = self.pages.get(self.active_view)
            hook = getattr(page, "handle_special_key", None)
            if callable(hook) and hook(self, name):
                return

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

        if self.focus_region == "rail":
            if direction in ("up", "down"):
                self.move_rail(-1 if direction == "up" else 1)
            return

        if self.input_focus:
            element = self.element_in_focus()
            if element is None:
                return
            
            element.navigate_input(direction=direction)
        else:
            page = self.pages[self.active_view]
            if direction in ("left", "right"):
                hook = getattr(page, "handle_horizontal", None)
                if callable(hook) and hook(direction):
                    return
            if direction in ("up", "down"):
                hook = getattr(page, "handle_vertical", None)
                if callable(hook) and hook(direction):
                    return
            forward = direction == "down"
            if direction in ("up", "down"):
                if not page.has_selectable():
                    if direction == "up":
                        if self.body_offset > 0:
                            self.body_offset -= 1
                    else:
                        max_offset = max(0, self.content_height - self.pane_height)
                        if self.body_offset < max_offset:
                            self.body_offset += 1
                else:
                    if self._scroll_inside_focused(direction):
                        return
                    previous_index = page.index
                    page.navigate(forward=forward)
                    if (
                        direction == "up"
                        and page.index == previous_index
                        and self.body_offset > 0
                    ):
                        self.body_offset -= 1
                return

    def _scroll_inside_focused(self, direction: str) -> bool:
        """Scroll toward the focused element; True if the viewport moved."""
        page = self.pages[self.active_view]
        if not (0 <= page.index < len(page.element_spans)):
            return False
        if self.pane_height <= 0:
            return False
        span_start, span_end = page.element_spans[page.index]
        if direction == "down" and span_end >= self.body_offset + self.pane_height:
            self.body_offset += 1
            return True
        if direction == "up" and self.body_offset > span_start:
            self.body_offset -= 1
            return True
        return False

    def handle_enter(self) -> bool:
        if self.focus_region == "rail":
            self.activate_rail()
            return

        if not self.input_focus:
            page = self.pages.get(self.active_view)
            hook = getattr(page, "handle_enter", None)
            if callable(hook) and hook(self):
                return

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
        if (
            not self.input_focus
            and getattr(self, "focus_region", "main") == "main"
        ):
            pages = getattr(self, "pages", None)
            page = (
                pages.get(self.active_view)
                if isinstance(pages, dict)
                else None
            )
            hook = getattr(page, "handle_delete", None)
            if callable(hook) and hook(self):
                return

        element = self.element_in_focus()
        if element is None:
            return

        if element.input:
            if self.input_focus:
                element.handle_input_delete()
        
    def handle_return(self):
        if self.focus_region == "rail":
            self.focus_region = "main"
            return

        page = self.pages.get(self.active_view)
        hook = getattr(page, "handle_escape", None)
        if callable(hook) and hook(self):
            return

        if self.input_focus:
            self.input_focus = False
            return

        self.go_to(self.previous_view or "menu")
    
    def handle_char(self, key):
        if not self.input_focus:
            if getattr(self, "focus_region", "main") != "main":
                return
            pages = getattr(self, "pages", None)
            page = (
                pages.get(getattr(self, "active_view", None))
                if isinstance(pages, dict)
                else None
            )
            hook = getattr(page, "handle_key", None)
            if callable(hook):
                hook(self, key)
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
        self._pending = ""

    def __enter__(self) -> "KeyboardInput":
        if not self._is_windows:
            self._fd = sys.stdin.fileno()
            self._old_settings = termios.tcgetattr(self._fd)
            tty.setcbreak(self._fd)
            # Disable IXON (POSIX only; not reachable on Windows tests) so
            # Ctrl+S (XOFF) and Ctrl+Q (XON) reach the app instead of
            # freezing terminal output.
            settings = termios.tcgetattr(self._fd)
            settings[0] &= ~termios.IXON
            termios.tcsetattr(self._fd, termios.TCSANOW, settings)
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

        while True:
            parsed = parse_key(self._pending)
            if parsed is not None:
                (kind, key), consumed = parsed
                self._pending = self._pending[consumed:]
                return (kind, key)

            if len(self._pending) >= MAX_SEQUENCE:
                self._pending = self._pending[1:]
                return ("char", "\x1b")

            ready, _, _ = select.select([sys.stdin], [], [], 0)
            if not ready:
                if self._pending.startswith("\x1b"):
                    self._pending = self._pending[1:]
                    return ("char", "\x1b")
                return None

            ch = sys.stdin.read(1)
            if ch == "":
                if self._pending.startswith("\x1b"):
                    self._pending = self._pending[1:]
                    return ("char", "\x1b")
                return None
            self._pending += ch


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


def run_tui(
    *,
    data_dir: Path,
    configs: dict[str, Any],
    node: Node,
    env_value: Optional[str] = None,
) -> int:
    theme = str(configs.get("cli", {}).get("theme", DEFAULT_THEME))
    STYLES.apply_theme(theme)
    try:
        app = App(
            data_dir=data_dir,
            configs=configs,
            node=node,
            env_value=env_value,
        )
    except SessionError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 1
    home_page = None
    pages = getattr(app, "pages", None)
    if isinstance(pages, dict):
        candidate = pages.get("menu")
        if hasattr(candidate, "start_refresher"):
            home_page = candidate
            home_page.start_refresher(app)

    sys.stdout.write(f"\033[?1049h\033[?25l")
    sys.stdout.flush()

    try:
        with KeyboardInput() as keyboard:
            show_start_screen(keyboard=keyboard)
            render_app(app)
            last_content = time.monotonic()
            while not app.should_exit:
                shell_updated = False
                now = time.monotonic()
                pages = getattr(app, "pages", None)
                page = (
                    pages.get(app.active_view)
                    if isinstance(pages, dict)
                    else None
                )
                poll = getattr(page, "poll", None)
                if callable(poll) and poll(app, now):
                    shell_updated = True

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
                    elif key == "\t":
                        app.toggle_focus()
                    else:
                        app.handle_char(key)
                    shell_updated = True

                now = time.monotonic()
                fps = resolve_tui_fps(getattr(app, "configs", None))
                period = 1.0 / fps
                if shell_updated:
                    render_app(app)
                    last_content = now
                elif not app.should_exit and now - last_content >= period:
                    render_content(app)
                    last_content = now

                remaining = last_content + period - time.monotonic()
                sleep_time = min(0.01, remaining)
                time.sleep(max(0.0, sleep_time))

    except KeyboardInterrupt:
        pass
    finally:
        errors: list[str] = []
        try:
            try:
                pages = getattr(app, "pages", None)
                active_page = (
                    pages.get(getattr(app, "active_view", None))
                    if isinstance(pages, dict)
                    else None
                )
                leave = getattr(active_page, "on_leave", None)
                if callable(leave):
                    leave(app)
            except Exception:
                pass
            if home_page is not None:
                try:
                    home_page.stop_refresher()
                except Exception:
                    pass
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
            try:
                show_stop_screen()
            except KeyboardInterrupt:
                pass
        finally:
            sys.stdout.write(f"\033[?1049l\033[?25h")
            sys.stdout.flush()
            for line in errors:
                print(line, file=sys.stderr)

    return 0
