import signal
import sys
from pathlib import Path
from typing import Any, Optional

from astreum.machine.main import Machine
from astreum.machine.environment import Env
from astreum.machine.tokenizer import tokenize
from astreum.machine.parser import parse
from astreum.machine.evaluator import evaluation

from modes.entry import (
    _chain,
    _chain_items,
    _prepare_entry,
    load_base_env,
    parse_entry_expression,
)
from utils.session import SessionError


def _run_expression(machine, expr, env) -> None:
    stack = []
    result = evaluation(machine, expr, stack, env)
    if result:
        for item in result:
            sys.stdout.write(f"{item}\n")
    sys.stdout.flush()


def run_console(
    *,
    data_dir: Path,
    configs: dict[str, Any],
    node: "Node",
    env_value: Optional[str] = None,
    entry_expr_str: Optional[str] = None,
) -> int:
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

    sys.stderr.write("Console mode — enter expressions, Ctrl+C to exit.\n")
    sys.stderr.flush()

    if entry_expr_str is not None:
        try:
            expr = parse_entry_expression(entry_expr_str, env)
            _run_expression(machine, expr, env)
        except Exception as e:
            sys.stderr.write(f"Error: {e}\n")
            sys.stderr.flush()
            return 1

    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue

            try:
                tokens = tokenize(line)
                expr, _ = parse(tokens)
                _run_expression(machine, expr, env)

            except Exception as e:
                sys.stderr.write(f"Error: {e}\n")
                sys.stderr.flush()

    except KeyboardInterrupt:
        sys.stderr.write("\nExiting.\n")
        sys.stderr.flush()

    return 0
