from __future__ import annotations

import contextlib
import io
import os
import string
from dataclasses import dataclass
from pathlib import Path
from typing import Any, List, Optional, Tuple

from astreum.expression import Expr, NIL, get_expr_tag, str_
from astreum.machine.environment import Env
from astreum.machine.evaluator import evaluation
from astreum.machine.main import Machine
from astreum.machine.parser import parse
from astreum.machine.tokenizer import tokenize
from astreum.storage.exprs import get_expr


class SessionError(Exception):
    """A user-facing error while creating or changing the session."""


@dataclass(frozen=True)
class EnvDefinition:
    name: str
    value: Expr
    form: Expr


@dataclass(frozen=True)
class EvalOutcome:
    items: Tuple[Expr, ...] = ()
    error: Optional[str] = None
    prints: Tuple[str, ...] = ()


def _is_nil(expr: Optional[Expr]) -> bool:
    return expr is NIL or (
        expr is not None
        and getattr(expr, "base", None) == "link"
        and getattr(expr, "value", None) is None
        and getattr(expr, "head", None) is None
        and getattr(expr, "tail", None) is None
    )


def _form_items(form: Expr) -> Optional[List[Expr]]:
    items: List[Expr] = []
    current: Optional[Expr] = form
    while not _is_nil(current):
        if current is None or get_expr_tag(current) != "link":
            return None
        if current.head is None:
            return None
        items.append(current.head)
        current = current.tail
    return items


def _definition_parts(form: Expr) -> Optional[Tuple[str, Expr, Expr]]:
    items = _form_items(form)
    if items is None or len(items) < 3:
        return None
    value = items[0]
    name_expr = items[-2]
    operator = items[-1]
    if get_expr_tag(operator) != "symbol" or getattr(operator, "value", None) != "def":
        return None
    if get_expr_tag(name_expr) != "link":
        return None
    quote = name_expr.head
    rest = name_expr.tail
    if get_expr_tag(quote) != "symbol" or getattr(quote, "value", None) != "'":
        return None
    if _is_nil(rest) or rest is None or get_expr_tag(rest) != "link":
        return None
    name = rest.head
    if get_expr_tag(name) != "symbol":
        return None
    if not _is_nil(rest.tail):
        return None
    return name.value, value, form


def parse_env_document(source: str) -> List[EnvDefinition]:
    """Parse an environment document into its ordered definitions."""
    try:
        tokens = tokenize(source)
    except Exception as exc:
        raise SessionError(f"Invalid environment document: {exc}") from exc

    definitions: List[EnvDefinition] = []
    seen: set[str] = set()
    remaining = tokens
    while remaining:
        try:
            form, next_remaining = parse(remaining)
        except Exception as exc:
            raise SessionError(f"Invalid environment document: {exc}") from exc
        if next_remaining is None or len(next_remaining) >= len(remaining):
            raise SessionError(f"Invalid environment document: {str(form)}")
        remaining = next_remaining
        parts = _definition_parts(form)
        if parts is None:
            raise SessionError(f"Invalid definition form: {str(form)}")
        name, value, _ = parts
        if name in seen:
            raise SessionError(f"Duplicate definition '{name}'")
        seen.add(name)
        definitions.append(EnvDefinition(name=name, value=value, form=form))
    return definitions


def _is_hash_value(value: str) -> bool:
    raw = value[2:] if value.startswith(("0x", "0X")) else value
    return len(raw) == 64 and all(char in string.hexdigits for char in raw)


def _looks_like_path(value: str) -> bool:
    return (
        "/" in value
        or "\\" in value
        or value.endswith(".aex")
        or value.startswith((".", "~"))
    )


def _read_text_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SessionError(f"Failed to read base environment: {exc}") from exc


def _hash_source(node: Any, raw_value: str) -> Tuple[str, str]:
    raw_hex = raw_value[2:] if raw_value.startswith(("0x", "0X")) else raw_value
    prefix = raw_hex[:8]
    try:
        expr = get_expr(node, bytes.fromhex(raw_hex))
    except Exception as exc:
        raise SessionError(
            f"Base environment 0x{prefix} not found or node offline."
        ) from exc
    if expr is None:
        raise SessionError(f"Base environment 0x{prefix} not found or node offline.")
    if get_expr_tag(expr) != "str":
        raise SessionError(f"Base environment 0x{prefix} is not a string document.")
    source_text = expr.value
    base_name = "0x" + str_(source_text).hash().hex()[:8]
    return source_text, base_name


def _select_base(
    data_dir: Path,
    configs: dict[str, Any],
    node: Any,
    env_value: Optional[str],
) -> Tuple[str, Optional[Path], str]:
    if env_value is not None:
        raw = env_value.strip()
        if _is_hash_value(raw):
            source_text, base_name = _hash_source(node, raw)
            return source_text, None, base_name

        candidate = Path(raw).expanduser()
        if candidate.is_file():
            resolved = candidate.resolve()
            return _read_text_file(resolved), resolved, resolved.name
        if _looks_like_path(raw):
            raise SessionError(f"Base environment path not found: {env_value}")
        return env_value, None, "inline"

    cli_config = configs.get("cli", {})
    configured = cli_config.get("base_env")
    if configured:
        path = Path(configured).expanduser()
        if not path.is_absolute():
            path = data_dir / path
        resolved = path.resolve()
        if not resolved.is_file():
            raise SessionError(f"Base environment path not found: {path}")
        return _read_text_file(resolved), resolved, resolved.name

    resolved = (data_dir / "envs" / "base.aex").resolve()
    if not resolved.exists():
        try:
            resolved.parent.mkdir(parents=True, exist_ok=True)
            resolved.write_text("", encoding="utf-8")
        except OSError as exc:
            raise SessionError(
                f"Failed to create base environment: {exc}"
            ) from exc
    return _read_text_file(resolved), resolved, resolved.name


def load_env_definitions(
    machine: Machine,
    source: str,
    env: Optional[Env] = None,
) -> Env:
    """Parse an environment document and evaluate its definitions into env."""
    definitions = parse_env_document(source)
    target = env if env is not None else Env()
    for definition in definitions:
        try:
            evaluation(machine, definition.form, [], target)
        except Exception as exc:
            raise SessionError(
                f"Failed to evaluate definition '{definition.name}': {exc}"
            ) from exc
        if definition.name not in target.data:
            raise SessionError(
                f"Failed to evaluate definition '{definition.name}': "
                "definition did not bind"
            )
    return target


class Session:
    def __init__(
        self,
        *,
        machine: Machine,
        base: Env,
        base_path: Optional[Path],
        base_name: str,
        doc_hash: bytes,
        base_source: Optional[str] = None,
    ) -> None:
        self.machine = machine
        self.base = base
        self.base_path = base_path
        self.base_name = base_name
        self.doc_hash = doc_hash
        self.base_source = base_source
        self._channels: dict[str, Env] = {}
        self._sources: dict[str, dict[str, str]] = {}
        self._env_hash = self.machine.snapshot_env(self.base)

    def env_hash(self) -> bytes:
        """Return the cached snapshot hash of the live base environment."""
        return self._env_hash

    def channel_names(self) -> Tuple[str, ...]:
        return tuple(self._channels)

    def channel(self, name: str) -> Env:
        env = self._channels.get(name)
        if env is None:
            env = Env(parent=self.base)
            self._channels[name] = env
        return env

    def reset_channel(self, name: str) -> Env:
        self._sources.pop(name, None)
        if name in self._channels:
            self._channels[name] = Env(parent=self.base)
            return self._channels[name]
        return self.channel(name)

    def source_for(self, channel: str, name: str) -> Optional[str]:
        return self._sources.get(channel, {}).get(name)

    def evaluate(self, channel: str, source: str) -> EvalOutcome:
        try:
            tokens = tokenize(source)
        except Exception as exc:
            return EvalOutcome(error=str(exc))
        if not tokens:
            return EvalOutcome(error="empty input")
        try:
            expr, remaining = parse(tokens)
        except Exception as exc:
            return EvalOutcome(error=str(exc))
        if remaining:
            return EvalOutcome(error="unexpected trailing input")

        channel_env = self.channel(channel)
        sources = self._sources.setdefault(channel, {})
        definition = _definition_parts(expr)
        def_name = definition[0] if definition is not None else None
        had_old = False
        old_value: Optional[Expr] = None
        old_source: Optional[str] = None
        if def_name is not None:
            had_old = def_name in channel_env.data
            if had_old:
                old_value = channel_env.data.pop(def_name)
            old_source = sources.pop(def_name, None)

        stack: List[Expr] = []
        captured = io.StringIO()
        try:
            with contextlib.redirect_stdout(captured):
                result = evaluation(self.machine, expr, stack, channel_env)
        except Exception as exc:
            if def_name is not None:
                channel_env.data.pop(def_name, None)
                if had_old:
                    channel_env.data[def_name] = old_value
                    if old_source is not None:
                        sources[def_name] = old_source
            if not sources:
                self._sources.pop(channel, None)
            prints = tuple(captured.getvalue().splitlines())
            return EvalOutcome(error=str(exc), prints=prints)

        if def_name is not None:
            if def_name in channel_env.data:
                sources[def_name] = str(expr)
            elif had_old:
                channel_env.data[def_name] = old_value
                if old_source is not None:
                    sources[def_name] = old_source
        if not sources:
            self._sources.pop(channel, None)
        items = tuple(stack if result is None else result)
        prints = tuple(captured.getvalue().splitlines())
        return EvalOutcome(items=items, prints=prints)

    def run_document(self, channel: str, source: str) -> EvalOutcome:
        try:
            definitions = parse_env_document(source)
        except SessionError as exc:
            return EvalOutcome(error=str(exc))
        env = self.reset_channel(channel)
        sources: dict[str, str] = {}
        self._sources[channel] = sources
        prints: List[str] = []
        last_stack: List[Expr] = []
        try:
            for definition in definitions:
                stack: List[Expr] = []
                captured = io.StringIO()
                try:
                    with contextlib.redirect_stdout(captured):
                        result = evaluation(
                            self.machine, definition.form, stack, env
                        )
                except Exception as exc:
                    prints.extend(captured.getvalue().splitlines())
                    return EvalOutcome(
                        error=(
                            f"Failed to evaluate definition "
                            f"'{definition.name}': {exc}"
                        ),
                        prints=tuple(prints),
                    )
                prints.extend(captured.getvalue().splitlines())
                if definition.name not in env.data:
                    return EvalOutcome(
                        error=(
                            f"Failed to evaluate definition "
                            f"'{definition.name}': definition did not bind"
                        ),
                        prints=tuple(prints),
                    )
                sources[definition.name] = str(definition.form)
                last_stack = stack if result is None else result
            return EvalOutcome(items=tuple(last_stack), prints=tuple(prints))
        finally:
            if not sources:
                self._sources.pop(channel, None)

    def create_app_machine(
        self,
        source: str,
        *,
        console_stream: Any,
    ) -> Optional[Tuple[Machine, Env]]:
        """Return a fresh (machine, env) app pair for the document."""
        if self.base_source is None:
            raise SessionError("Base environment source is unavailable.")
        document_definitions = parse_env_document(source)
        base_definitions = parse_env_document(self.base_source)
        machine = Machine(
            node=self.machine.node,
            mode="dynamic",
            meter_limit=None,
            console_stream=console_stream,
        )
        base_env = Env()
        for definition in base_definitions:
            try:
                evaluation(machine, definition.form, [], base_env)
            except Exception as exc:
                raise SessionError(
                    f"Failed to evaluate definition '{definition.name}': {exc}"
                ) from exc
            if definition.name not in base_env.data:
                raise SessionError(
                    f"Failed to evaluate definition '{definition.name}': "
                    "definition did not bind"
                )
        document_env = Env(parent=base_env)
        for definition in document_definitions:
            try:
                evaluation(machine, definition.form, [], document_env)
            except Exception as exc:
                raise SessionError(
                    f"Failed to evaluate definition '{definition.name}': {exc}"
                ) from exc
            if definition.name not in document_env.data:
                raise SessionError(
                    f"Failed to evaluate definition '{definition.name}': "
                    "definition did not bind"
                )
        return (machine, document_env)

    def promote(self, channel: str, name: str) -> None:
        if name in self.base.data:
            raise SessionError(f"Cannot promote '{name}': already defined in base.")
        source = self.source_for(channel, name)
        if source is None:
            raise SessionError(f"Cannot promote '{name}': no source recorded.")
        if self.base_path is None:
            raise SessionError(f"Cannot promote '{name}': base env is not file-backed.")
        channel_env = self._channels.get(channel)
        if channel_env is None or name not in channel_env.data:
            raise SessionError(f"Cannot promote '{name}': not defined in channel.")

        value = channel_env.data[name]
        base_path = Path(self.base_path)
        try:
            current = base_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise SessionError(
                f"Cannot promote '{name}': failed to write base env: {exc}"
            ) from exc
        separator = "" if not current or current.endswith("\n") else "\n"
        new_text = current + separator + source + "\n"
        tmp_path = base_path.with_name(base_path.name + ".tmp")
        try:
            tmp_path.write_text(new_text, encoding="utf-8")
            os.replace(tmp_path, base_path)
        except OSError as exc:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise SessionError(
                f"Cannot promote '{name}': failed to write base env: {exc}"
            ) from exc

        channel_env.data.pop(name, None)
        sources = self._sources.get(channel)
        if sources is not None:
            sources.pop(name, None)
            if not sources:
                self._sources.pop(channel, None)
        self.base.data[name] = value
        self._env_hash = self.machine.snapshot_env(self.base)


def create_session(
    data_dir: Path,
    configs: dict[str, Any],
    node: Any,
    *,
    env_value: Optional[str] = None,
) -> Session:
    source_text, base_path, base_name = _select_base(
        Path(data_dir), configs, node, env_value
    )
    doc_hash = str_(source_text).hash()
    machine = Machine(node=node, meter_limit=None, mode="dynamic")
    base = load_env_definitions(machine, source_text)
    return Session(
        machine=machine,
        base=base,
        base_path=base_path,
        base_name=base_name,
        doc_hash=doc_hash,
        base_source=source_text,
    )
