import signal
import sys
from pathlib import Path
from typing import Any, Optional

from astreum.expression import NIL, get_expr_builtin_tag, get_expr_tag, link, symbol
from astreum.machine.main import Machine
from astreum.machine.environment import Env
from astreum.machine.tokenizer import tokenize
from astreum.machine.parser import parse
from astreum.machine.evaluator import evaluation
from astreum.machine.operators.main import OPERATOR_LIST

from modes.evaluation.language import _wrap_as_fn_call
from utils.session import SessionError, _select_base, load_env_definitions


def _chain_items(expr):
    items = []
    current = expr
    while (
        get_expr_builtin_tag(current) == "link"
        and not (current.head is None and current.tail is None)
    ):
        items.append(current.head)
        current = current.tail
    return items


def _chain(items):
    result = NIL
    for item in reversed(items):
        result = link(item, result)
    return result


def _prepare_entry(expr, env):
    items = _chain_items(expr)
    if (
        len(items) >= 2
        and get_expr_tag(items[-1]) == "symbol"
        and items[-1].value not in OPERATOR_LIST
    ):
        name = items[-1].value
        body = env.get(name)
        if body is not None:
            if get_expr_tag(body) in ("lex", "dyn", "pure"):
                return _chain(items + [symbol("apply")])
            return _wrap_as_fn_call(items[:-1], body)
    return expr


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
            source_text, _, _ = _select_base(
                Path(data_dir), configs, node, env_value
            )
            load_env_definitions(machine, source_text, base)
        except SessionError as exc:
            sys.stderr.write(f"error: {exc}\n")
            sys.stderr.flush()
            return 1
    env = Env(parent=base)

    sys.stderr.write("Console mode — enter expressions, Ctrl+C to exit.\n")
    sys.stderr.flush()

    if entry_expr_str is not None:
        try:
            expr, _ = parse(tokenize(entry_expr_str))
            _run_expression(machine, _prepare_entry(expr, env), env)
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
