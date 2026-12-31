from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, List, Optional, Tuple

from astreum.expression import get_expr_tag, link, symbol
from astreum.machine.environment import Env
from astreum.machine.evaluator import evaluation
from astreum.machine.main import Machine, stop_machine
from astreum.machine.operators.apply import handle_stack_apply
from astreum.machine.terminal import TerminalBuffer

from modes.entry import load_base_env, parse_entry_expression
from modes.tui.model import SPECIAL_KEY_NAMES, KeyboardInput
from modes.tui.pages.studio import _key_to_symbol
from modes.tui.render import (
    TERMINAL_RESET,
    FALLBACK_SIZE,
    encode_terminal_row,
)
from utils.session import SessionError


ENTER_SCREEN = "\x1b[?1049h\x1b[?25l"
LEAVE_SCREEN = "\x1b[0m\x1b[?25h\x1b[?1049l"

ACTOR_NAME = "@app"

_DIRECTION_KEYS = {
    "H": "up",
    "P": "down",
    "K": "left",
    "M": "right",
    "A": "up",
    "B": "down",
    "D": "left",
    "C": "right",
}


def _terminal_size() -> Tuple[int, int]:
    """Return (cols, rows) for the real terminal, with a safe fallback."""
    try:
        cols, rows = os.get_terminal_size()
    except (OSError, ValueError):
        cols, rows = FALLBACK_SIZE
    if cols <= 0 or rows <= 0:
        cols, rows = FALLBACK_SIZE
    return cols, rows


def _event_to_key_symbol(event: Tuple[str, str]) -> Optional[str]:
    kind, key = event
    if kind == "special":
        name = SPECIAL_KEY_NAMES.get(key) or _DIRECTION_KEYS.get(key)
        if name is None:
            return None
        return _key_to_symbol(name)
    if key in ("\r", "\n"):
        return "enter"
    if key in ("\x08", "\x7f"):
        return "backspace"
    return _key_to_symbol(key)


def _enqueue_app(machine: Optional[Machine], payload: Any, tag: str) -> bool:
    if machine is None:
        return False
    lock = getattr(machine, "lock", None)
    actors = getattr(machine, "actors", None)
    if lock is None or actors is None:
        return False
    with lock:
        actor = actors.get(ACTOR_NAME)
        if actor is None or getattr(actor, "closed", False):
            return False
        actor.mailbox.put(link(payload, symbol(tag)))
        return True


def _enqueue_key(machine: Optional[Machine], key: str) -> bool:
    key_symbol = _key_to_symbol(key)
    if key_symbol is None:
        return False
    return _enqueue_app(machine, symbol(key_symbol), "key")


def _machine_has_actors(machine: Optional[Machine]) -> bool:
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


def _render_terminal(
    terminal: TerminalBuffer,
    rows: int,
    cols: int,
    *,
    stream: Any = None,
) -> None:
    if stream is None:
        stream = sys.stdout
    snapshot = terminal.snapshot()
    chunks: List[str] = []
    for row in range(rows):
        cells = snapshot[row] if row < len(snapshot) else ()
        encoded = encode_terminal_row(cells, cols)
        chunks.append(f"\x1b[{row + 1};1H{encoded}{TERMINAL_RESET}")
    stream.write("".join(chunks))
    stream.flush()


class _AppWorker:
    def __init__(
        self,
        machine: Machine,
        env: Env,
        form: Any,
    ) -> None:
        self.machine = machine
        self.env = env
        self.form = form
        self.thread: Optional[threading.Thread] = None
        self.error: Optional[str] = None

    def start(self) -> None:
        def worker() -> None:
            error: Optional[str] = None
            try:
                stack: List[Any] = []
                evaluation(self.machine, self.form, stack, self.env)
                if (
                    len(stack) > 1
                    and get_expr_tag(stack[-1]) in ("lex", "dyn", "pure")
                ):
                    handle_stack_apply(self.machine, stack, self.env)
            except Exception as exc:
                error = str(exc) or exc.__class__.__name__
            if error is not None:
                self.error = error

        thread = threading.Thread(
            target=worker, daemon=True, name="terminal-app"
        )
        self.thread = thread
        thread.start()


def _worker_done(machine: Machine, worker: _AppWorker) -> bool:
    thread = worker.thread
    if thread is None or thread.is_alive():
        return False
    if worker.error is not None:
        return True
    return not _machine_has_actors(machine)


def _paint_if_changed(
    machine: Machine,
    rows: int,
    cols: int,
    last_terminal: Optional[TerminalBuffer],
    last_mutation: int,
    *,
    stream: Any = None,
) -> Tuple[Optional[TerminalBuffer], int]:
    terminal = getattr(machine, "terminal", None)
    if terminal is None:
        return last_terminal, last_mutation
    mutation = terminal.mutation_count
    if terminal is not last_terminal or mutation != last_mutation:
        _render_terminal(terminal, rows, cols, stream=stream)
        return terminal, mutation
    return last_terminal, last_mutation


def _terminal_loop(
    machine: Machine,
    rows: int,
    cols: int,
    worker: _AppWorker,
    *,
    stream: Any = None,
) -> bool:
    """Run the input/render loop. Return True when Ctrl-C requested exit."""
    last_size = (cols, rows)
    last_terminal: Optional[TerminalBuffer] = None
    last_mutation = -1
    with KeyboardInput() as keyboard:
        while True:
            event = keyboard.read_event()
            if event is not None:
                kind, key = event
                if kind == "char" and key == "\x03":
                    return True
                symbol_key = _event_to_key_symbol(event)
                if symbol_key is not None:
                    _enqueue_key(machine, symbol_key)

            new_cols, new_rows = _terminal_size()
            if (new_cols, new_rows) != last_size:
                last_size = (new_cols, new_rows)
                rows, cols = new_rows, new_cols
                machine.resize_terminal(rows, cols)

            last_terminal, last_mutation = _paint_if_changed(
                machine,
                rows,
                cols,
                last_terminal,
                last_mutation,
                stream=stream,
            )

            if _worker_done(machine, worker):
                last_terminal, last_mutation = _paint_if_changed(
                    machine,
                    rows,
                    cols,
                    last_terminal,
                    last_mutation,
                    stream=stream,
                )
                return False

            time.sleep(0.01)


def run_terminal(
    *,
    data_dir: Path,
    configs: dict[str, Any],
    node: Any,
    env_value: Optional[str] = None,
    entry_expr_str: Optional[str] = None,
) -> int:
    if entry_expr_str is None:
        sys.stderr.write("error: --terminal requires --expr\n")
        sys.stderr.flush()
        return 1

    machine = Machine(node=node, meter_limit=None, mode="dynamic")
    base = Env()
    if env_value is not None:
        try:
            load_base_env(
                machine,
                data_dir=data_dir,
                configs=configs,
                node=node,
                env_value=env_value,
                env=base,
            )
        except SessionError as exc:
            sys.stderr.write(f"error: {exc}\n")
            sys.stderr.flush()
            return 1
    env = Env(parent=base)

    try:
        form = parse_entry_expression(entry_expr_str, env)
    except Exception as exc:
        sys.stderr.write(f"Error: {exc}\n")
        sys.stderr.flush()
        return 1

    cols, rows = _terminal_size()
    buffer = TerminalBuffer(rows, cols)
    machine.attach_terminal(buffer)

    worker = _AppWorker(machine, env, form)
    try:
        worker.start()
    except Exception as exc:
        try:
            stop_machine(machine, timeout=2.0)
        except Exception:
            pass
        sys.stderr.write(f"error: App failed to start: {exc}\n")
        sys.stderr.flush()
        return 1

    interrupted = False
    loop_error: Optional[str] = None
    stream = sys.stdout
    stream.write(ENTER_SCREEN)
    stream.flush()
    try:
        try:
            interrupted = _terminal_loop(
                machine, rows, cols, worker, stream=stream
            )
        except KeyboardInterrupt:
            interrupted = True
        except Exception as exc:
            loop_error = str(exc) or exc.__class__.__name__
    finally:
        try:
            try:
                stop_machine(machine, timeout=2.0)
            except Exception:
                pass
            if worker.thread is not None and worker.thread.is_alive():
                worker.thread.join(timeout=2.0)
        finally:
            try:
                stream.write(LEAVE_SCREEN)
                stream.flush()
            except Exception:
                pass

    exit_code = 0
    if loop_error is not None:
        sys.stderr.write(f"Error: {loop_error}\n")
        sys.stderr.flush()
        exit_code = 1
    elif worker.error is not None and not interrupted:
        sys.stderr.write(f"Error: {worker.error}\n")
        sys.stderr.flush()
        exit_code = 1
    return exit_code
