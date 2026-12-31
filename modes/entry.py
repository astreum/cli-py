from pathlib import Path
from typing import Any, Optional

from astreum.expression import NIL, get_expr_builtin_tag, get_expr_tag, link, symbol
from astreum.machine.environment import Env
from astreum.machine.main import Machine
from astreum.machine.operators.main import OPERATOR_LIST
from astreum.machine.parser import parse
from astreum.machine.tokenizer import tokenize

from modes.evaluation.language import _wrap_as_fn_call
from utils.session import _select_base, load_env_definitions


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
    if get_expr_tag(expr) == "symbol":
        items = [expr]
    else:
        items = _chain_items(expr)
    if (
        len(items) >= 1
        and get_expr_tag(items[-1]) == "symbol"
        and items[-1].value not in OPERATOR_LIST
    ):
        name = items[-1].value
        body = env.get(name)
        if body is not None:
            if get_expr_tag(body) in ("lex", "dyn", "pure"):
                return _chain(items + [symbol("apply")])
            if len(items) >= 2:
                return _wrap_as_fn_call(items[:-1], body)
    return expr


def load_base_env(
    machine: Machine,
    *,
    data_dir: Path,
    configs: dict[str, Any],
    node: Any,
    env_value: Optional[str] = None,
    env: Optional[Env] = None,
) -> Env:
    """Load base environment definitions from env_value into env."""
    target = env if env is not None else Env()
    if env_value is not None:
        source_text, _, _ = _select_base(Path(data_dir), configs, node, env_value)
        load_env_definitions(machine, source_text, target)
    return target


def parse_entry_expression(source: str, env: Env):
    """Parse an entry expression and apply the implicit-call convention."""
    expr, _ = parse(tokenize(source))
    return _prepare_entry(expr, env)


prepare_entry = _prepare_entry
