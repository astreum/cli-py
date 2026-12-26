import json
import logging
import os
from pathlib import Path
from typing import Any, Optional

from cryptography.hazmat.primitives.asymmetric import ed25519


SETTINGS_FILE_NAME = "settings.json"
LATEST_BLOCK_HASH_FILE_NAME = "latest_block_hash.bin"
REDACTED = "<redacted>"

TUI_LAYOUTS = ("rows", "cols", "main_left")
TUI_PANES = ("editor", "terminal", "console")
TUI_FPS_MIN = 5
TUI_FPS_MAX = 60
TUI_DEFAULT_FPS = 30


def redact_config(node_config: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of the node settings with secret values masked.

    Args:
        node_config: Node settings. A key whose name contains "secret" is masked.

    Returns:
        A new dict. The input dict is not changed.
    """
    return {
        key: REDACTED if "secret" in str(key).lower() and value is not None else value
        for key, value in node_config.items()
    }


def redact_args(args: list[str]) -> list[str]:
    """Return a copy of the arguments with secret option values masked.

    Handles `--option value` and `--option=value`. An option is secret when
    its name contains "secret".

    Args:
        args: Command-line arguments.

    Returns:
        A new list. The input list is not changed.
    """
    result: list[str] = []
    mask_next = False
    for token in args:
        if mask_next and not token.startswith("--"):
            result.append(REDACTED)
            mask_next = False
            continue
        mask_next = False
        if token.startswith("--"):
            name, sep, _ = token.partition("=")
            if "secret" in name.lower():
                if sep:
                    result.append(f"{name}={REDACTED}")
                else:
                    result.append(token)
                    mask_next = True
                continue
        result.append(token)
    return result


def load_config(data_dir: Path) -> dict[str, Any]:
    """Load the app configuration stored in `settings.json` if present."""
    config = {}

    settings_path = data_dir / SETTINGS_FILE_NAME
    if settings_path.exists():
        config = json.loads(settings_path.read_text(encoding="utf-8"))
    
    top_configs = ["cli", "node"]

    for k in top_configs:
        if k not in config:
            config[k] = {}

    default_cli_configs = {
        "api_host": "127.0.0.1",
        "api_port": 52781,
        "tx_check_window": 64,
        "tx_check_stride": 8,
        "on_startup_connect_node": True,
        "on_startup_validate_blockchain": True,
        "on_startup_verify_blockchain": False,
        "latest_block_hash_poll_interval": 10.0,
        "theme": "mono",
        "tui_fps": TUI_DEFAULT_FPS,
        "tui_show_editor": True,
        "tui_show_terminal": False,
        "tui_show_console": False,
        "tui_layout": "rows",
    }
    
    for k, v in default_cli_configs.items():
        if k not in config["cli"]:
            config["cli"][k] = v

    default_node_configs = {
        # "validation_secret_key": None,
        "cold_storage_path": str(data_dir / "storage"),
    }

    for k, v in default_node_configs.items():
        if k not in config["node"]:
            config["node"][k] = v

    if "latest_block_hash" in config["node"]:
        config["node"].pop("latest_block_hash", None)

    return config


def save_config(data_dir: Path, config: dict[str, Any]) -> None:
    """Persist the configuration to disk."""
    settings_path = data_dir / SETTINGS_FILE_NAME
    settings_path.write_text(
        json.dumps(config, indent=2, sort_keys=True),
        encoding="utf-8",
    )


def _cli_config(configs: Any) -> dict[str, Any]:
    if not isinstance(configs, dict):
        return {}
    cli = configs.get("cli")
    if isinstance(cli, dict):
        return cli
    if "cli" not in configs and any(
        str(key).startswith("tui_") or key == "theme" for key in configs
    ):
        return configs
    return {}


def resolve_tui_view(configs: Any) -> tuple[tuple[str, ...], str]:
    """Return normalized visible panes and layout preference from configs."""
    cli = _cli_config(configs)

    def flag(key: str, default: bool) -> bool:
        value = cli.get(key, default)
        return value if isinstance(value, bool) else default

    flags = {
        "editor": flag("tui_show_editor", True),
        "terminal": flag("tui_show_terminal", False),
        "console": flag("tui_show_console", False),
    }
    visible = tuple(pane for pane in TUI_PANES if flags[pane])
    if not visible:
        visible = ("editor",)
    layout = cli.get("tui_layout", "rows")
    if not isinstance(layout, str) or layout not in TUI_LAYOUTS:
        layout = "rows"
    return visible, layout


def resolve_tui_fps(configs: Any) -> int:
    """Return the clamped TUI frame rate, or 30 when missing/invalid."""
    cli = _cli_config(configs)
    value = cli.get("tui_fps", TUI_DEFAULT_FPS)
    if isinstance(value, bool) or not isinstance(value, int):
        return TUI_DEFAULT_FPS
    if value < TUI_FPS_MIN:
        return TUI_FPS_MIN
    if value > TUI_FPS_MAX:
        return TUI_FPS_MAX
    return value


def _update_settings_section(
    data_dir: Path, section: str, values: dict[str, Any]
) -> None:
    """Set keys under ``section`` in `settings.json` and keep all other keys.

    The new file is written to `settings.json.tmp` and then moved over
    `settings.json`, so a failed write does not change the old file.

    Args:
        data_dir: The directory that holds `settings.json`.
        section: The top-level settings section to update (``"node"`` or
            ``"cli"``).
        values: The keys to set.

    Raises:
        ValueError: The file is not valid JSON, or its root or its section
            value is not a JSON object.
        OSError: The file cannot be read or written.
    """
    settings_path = data_dir / SETTINGS_FILE_NAME
    data: Any = {}
    if settings_path.exists():
        data = json.loads(settings_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("settings.json must hold a JSON object")
    target = data.setdefault(section, {})
    if not isinstance(target, dict):
        raise ValueError(f'settings.json "{section}" must be a JSON object')
    target.update(values)

    tmp_path = settings_path.with_name(SETTINGS_FILE_NAME + ".tmp")
    try:
        tmp_path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")
        os.replace(tmp_path, settings_path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def update_node_settings(data_dir: Path, values: dict[str, Any]) -> None:
    """Set keys under `node` in `settings.json` and keep all other keys.

    The new file is written to `settings.json.tmp` and then moved over
    `settings.json`, so a failed write does not change the old file.

    Args:
        data_dir: The directory that holds `settings.json`.
        values: The `node` keys to set.

    Raises:
        ValueError: The file is not valid JSON, or its root or its `node`
            value is not a JSON object.
        OSError: The file cannot be read or written.
    """
    _update_settings_section(data_dir, "node", values)


def update_cli_settings(data_dir: Path, values: dict[str, Any]) -> None:
    """Set keys under `cli` in `settings.json` and keep all other keys.

    The new file is written to `settings.json.tmp` and then moved over
    `settings.json`, so a failed write does not change the old file.

    Args:
        data_dir: The directory that holds `settings.json`.
        values: The `cli` keys to set.

    Raises:
        ValueError: The file is not valid JSON, or its root or its `cli`
            value is not a JSON object.
        OSError: The file cannot be read or written.
    """
    _update_settings_section(data_dir, "cli", values)


def load_validator_private_key(
    configs: dict[str, Any],
) -> tuple[Optional[ed25519.Ed25519PrivateKey], Optional[str]]:
    """Load the validator secret key from config, returning an error on failure."""
    node_config = configs.get("node", {})
    secret_hex = node_config.get("validation_secret_key_str")
    if not secret_hex:
        secret_hex = node_config.get("validation_secret_key")
    if not secret_hex:
        return None, "validation secret key is not configured"

    try:
        secret_bytes = bytes.fromhex(secret_hex)
    except ValueError:
        return None, "validation secret key is not valid hex"

    try:
        private_key = ed25519.Ed25519PrivateKey.from_private_bytes(secret_bytes)
    except ValueError:
        return None, "validation secret key is not a valid Ed25519 key"

    return private_key, None


def load_node_latest_block_hash(data_dir: Path) -> Optional[bytes]:
    """Load the latest block hash from the local state file if available."""
    state_path = data_dir / LATEST_BLOCK_HASH_FILE_NAME
    if not state_path.exists():
        return None
    data = state_path.read_bytes()
    if not data:
        return None
    return data


def load_or_create_storage_key(data_dir: Path) -> str:
    """Return the node storage key as hex, creating the key file if missing.

    The file is `accounts/storage.txt` in `data_dir`, in the format `0x` + hex.

    Raises:
        ValueError: If the file exists and does not hold a 32-byte hex key.
    """
    path = data_dir / "accounts" / "storage.txt"
    if path.exists():
        raw = path.read_text().strip().removeprefix("0x")
        try:
            if len(bytes.fromhex(raw)) != 32:
                raise ValueError
        except ValueError:
            raise ValueError(f"{path} does not hold a 32-byte hex key") from None
        return raw

    key = ed25519.Ed25519PrivateKey.generate()
    raw = key.private_bytes_raw().hex()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("0x" + raw)
    return raw


def build_node_config(configs: dict[str, Any], data_dir: Path) -> dict[str, Any]:
    """Return a copy of the node settings for passing to `Node`.

    The lib changes the dict it receives in place and adds key objects.
    A copy keeps `configs` free of those values. The lib send log goes to
    `sent_transactions.csv` in `data_dir` unless `sent_transactions_path` is
    set; an explicit `None` keeps it off.
    """
    node_config = dict(configs["node"])
    if "sent_transactions_path" not in node_config:
        node_config["sent_transactions_path"] = str(data_dir / "sent_transactions.csv")
    if not node_config.get("storage_secret_key"):
        node_config["storage_secret_key"] = load_or_create_storage_key(data_dir)
    latest_hash = load_node_latest_block_hash(data_dir)
    if latest_hash is not None:
        node_config["latest_block_hash"] = f"0x{latest_hash.hex()}"
    return node_config


def persist_node_latest_block_hash(
    data_dir: Path,
    latest_block_hash: bytes,
    logger: Optional[logging.Logger] = None,
) -> None:
    """Persist the latest block hash to the local state file."""
    state_path = data_dir / LATEST_BLOCK_HASH_FILE_NAME
    if state_path.exists():
        try:
            if state_path.read_bytes() == latest_block_hash:
                return
        except OSError:
            pass

    tmp_path = state_path.with_name(f"{LATEST_BLOCK_HASH_FILE_NAME}.tmp")
    tmp_path.write_bytes(latest_block_hash)
    tmp_path.replace(state_path)
    if logger is not None:
        hash_hex = None
        if isinstance(latest_block_hash, (bytes, bytearray)):
            hash_hex = latest_block_hash.hex()
        else:
            try:
                hash_hex = bytes(latest_block_hash).hex()
            except Exception:
                hash_hex = None
        if hash_hex is None:
            logger.info("Saved latest_block_hash to %s", state_path)
        else:
            logger.info("Saved latest_block_hash to %s (0x%s)", state_path, hash_hex)
