import argparse
import sys
from typing import Any, List, Optional

from astreum import Node
from utils.config import build_node_config, load_config, redact_args, redact_config
from utils.data import ensure_data_dir

from modes.console import run_console
from modes.terminal import run_terminal

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Astreum CLI")
    
    parser.add_argument(
        "--tui",
        dest="tui_mode",
        action="store_true",
        help="Launches TUI",
    )
    parser.add_argument(
        "--headless",
        dest="headless_mode",
        action="store_true",
        help="Run startup actions without launching the TUI",
    )
    parser.add_argument(
        "--eval",
        dest="eval_mode",
        action="store_true",
        help="Enable evaluation mode instead of launching the GUI",
    )
    parser.add_argument(
        "--console",
        dest="console_mode",
        action="store_true",
        help="Launch interactive console REPL",
    )
    parser.add_argument(
        "--terminal",
        dest="terminal_mode",
        action="store_true",
        help="Launch a terminal app renderer (requires --expr)",
    )
    parser.add_argument(
        "--api-port",
        dest="api_port",
        type=int,
        default=None,
        help="Start HTTP API server on the given port (used with --headless)",
    )
    parser.add_argument(
        "--api-host",
        dest="api_host",
        type=str,
        default=None,
        help="Host for the API server (default: 127.0.0.1, used with --headless)",
    )
    parser.add_argument("--script", type=str, help="Path to a script file", default=None)
    parser.add_argument(
        "--expr",
        type=str,
        help="Postfix expression to evaluate (e.g., '(a b main)')",
        default=None,
    )
    parser.add_argument(
        "--api",
        dest="api_enabled",
        action="store_true",
        help="Enable the HTTP API server (default 127.0.0.1:52781)",
    )
    parser.add_argument(
        "--env",
        dest="env_value",
        type=str,
        default=None,
        help="Base environment hash, path, or inline aex source",
    )
    parser.add_argument(
        "--node-default-seed",
        type=str,
        default=None,
        help="Override the node default seed; use 'none' or 'null' to clear.",
    )
    return parser


def _coerce_config_value(raw_value: str) -> Any:
    """Attempt to convert the raw CLI value into a native Python type."""
    lowered = raw_value.lower()
    if lowered in {"true", "false"}:
        return lowered == "true"
    if lowered in {"none", "null"}:
        return None

    try:
        if raw_value.startswith(("0x", "0X")):
            raise ValueError
        return int(raw_value, 10)
    except ValueError:
        pass

    try:
        return float(raw_value)
    except ValueError:
        return raw_value


def _parse_config_overrides(
    parser: argparse.ArgumentParser,
    raw_args: List[str],
) -> dict[str, dict[str, Any]]:
    """Extract --cli-* and --node-* overrides from unknown CLI arguments."""
    overrides: dict[str, dict[str, Any]] = {"cli": {}, "node": {}}
    if not raw_args:
        return overrides

    idx = 0
    arg_count = len(raw_args)
    while idx < arg_count:
        token = raw_args[idx]
        if not token.startswith("--"):
            parser.error(f"Unrecognized argument: {token}")

        option = token
        explicit_value: Optional[str] = None
        if "=" in token:
            option, explicit_value = token.split("=", 1)

        if option.startswith("--cli-"):
            scope = "cli"
            key = option[len("--cli-"):]
        elif option.startswith("--node-"):
            scope = "node"
            key = option[len("--node-"):]
        else:
            parser.error(f"Unknown option {token}")

        if not key:
            parser.error(f"Missing config key in {token}")

        value = explicit_value
        if value is None:
            next_idx = idx + 1
            if next_idx < arg_count and not raw_args[next_idx].startswith("--"):
                value = raw_args[next_idx]
                idx += 1
            else:
                value = "true"

        normalized_key = key.replace("-", "_")
        if normalized_key == "validation_secret_key":
            normalized_key = "validation_secret_key_str"
        overrides[scope][normalized_key] = _coerce_config_value(value)
        idx += 1

    return overrides


def _apply_config_overrides(
    configs: dict[str, Any], overrides: dict[str, dict[str, Any]]
) -> None:
    """Merge parsed overrides into the loaded configuration."""
    for scope, scope_overrides in overrides.items():
        if not scope_overrides:
            continue
        target = configs.setdefault(scope, {})
        target.update(scope_overrides)


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args, unknown_args = parser.parse_known_args(argv)
    config_overrides = _parse_config_overrides(parser, unknown_args)
    
    if args.node_default_seed is not None:
        config_overrides["node"]["default_seed"] = _coerce_config_value(
            args.node_default_seed
        )

    selected_modes = sum(
        bool(flag)
        for flag in (
            args.tui_mode,
            args.headless_mode,
            args.eval_mode,
            args.console_mode,
            args.terminal_mode,
        )
    )
    if selected_modes > 1:
        parser.error(
            "Select only one mode: --tui, --headless, --eval, --console, or --terminal."
        )
    if args.terminal_mode and args.expr is None:
        sys.stderr.write("error: --terminal requires --expr\n")
        sys.stderr.flush()
        return 1

    data_dir = ensure_data_dir()
    configs = load_config(data_dir)
    _apply_config_overrides(configs, config_overrides)

    if args.api_enabled:
        if args.api_port is None:
            args.api_port = configs.get("cli", {}).get("api_port", 52781)
        if args.api_host is None:
            args.api_host = configs.get("cli", {}).get("api_host", "127.0.0.1")
    
    node = Node(config=build_node_config(configs, data_dir))
    
    if args.headless_mode:
        from modes.headless import run_headless
        
        cli_args = argv if argv is not None else sys.argv[1:]
        sys.stdout.write(f"cli args: {redact_args(cli_args)}\n")
        sys.stdout.write(f"node config: {redact_config(configs.get('node', {}))}\n")
        sys.stdout.flush()
        return run_headless(
            data_dir=data_dir,
            configs=configs,
            node=node,
            api_host=args.api_host,
            api_port=args.api_port,
        )
    elif args.tui_mode:
        from modes.tui import run_tui
        
        return run_tui(
            data_dir=data_dir,
            configs=configs,
            node=node,
            env_value=args.env_value,
        )
    
    elif args.eval_mode:
        from modes.evaluation.language import eval_lang
        
        return eval_lang(
            script=args.script,
            entry_expr_str=args.expr,
            data_dir=data_dir,
            configs=configs,
            node=node,
        )

    elif args.console_mode:
        return run_console(
            data_dir=data_dir,
            configs=configs,
            node=node,
            env_value=args.env_value,
            entry_expr_str=args.expr,
        )

    elif args.terminal_mode:
        return run_terminal(
            data_dir=data_dir,
            configs=configs,
            node=node,
            env_value=args.env_value,
            entry_expr_str=args.expr,
        )


if __name__ == "__main__":
    raise SystemExit(main())
