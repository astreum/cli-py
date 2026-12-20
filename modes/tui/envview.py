from __future__ import annotations

import re
from pathlib import Path

from astreum.expression import Expr

_WHITESPACE_RE = re.compile(r"\s+")


def short_hex(value: bytes, chars: int = 8) -> str:
    """Return ``0x`` followed by the first ``chars`` hex digits."""
    return "0x" + bytes(value).hex()[:chars]


def display_path(path: Path, data_dir: Path) -> str:
    """Return a POSIX path relative to ``data_dir``, or the resolved path."""
    resolved = Path(path).resolve()
    base = Path(data_dir).resolve()
    try:
        relative = resolved.relative_to(base)
    except ValueError:
        return str(resolved)
    return relative.as_posix()


def preview_text(value: Expr) -> str:
    """Return a value's string form with whitespace collapsed to one line."""
    return _WHITESPACE_RE.sub(" ", str(value)).strip()
