import signal
import sys
from pathlib import Path
from typing import Any, Optional

from astreum.machine.main import Machine
from astreum.machine.environment import Env
from astreum.machine.tokenizer import tokenize
from astreum.machine.parser import parse
from astreum.machine.evaluator import evaluation

from utils.session import SessionError, _select_base, load_env_definitions


def run_console(
    *,
    data_dir: Path,
    configs: dict[str, Any],
    node: "Node",
    env_value: Optional[str] = None,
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

    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue

            try:
                tokens = tokenize(line)
                expr, _ = parse(tokens)
                
                stack = []
                result = evaluation(machine, expr, stack, env)
                
                if result:
                    for item in result:
                        sys.stdout.write(f"{item}\n")
                sys.stdout.flush()

            except Exception as e:
                sys.stderr.write(f"Error: {e}\n")
                sys.stderr.flush()

    except KeyboardInterrupt:
        sys.stderr.write("\nExiting.\n")
        sys.stderr.flush()

    return 0
