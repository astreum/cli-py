"""Semantic monochrome styles with selectable themes.

Pages look up semantic roles (``text``, ``muted``, ``heading``, ``selection``)
instead of raw colours. The default ``mono`` theme uses only standard ANSI
colours, so it inherits the terminal palette. The ``paper`` theme keeps the
warm cream palette and falls back to 256/16-colour codes when needed.
"""

from __future__ import annotations

import os
from typing import Mapping, Optional

RESET = "\x1b[0m"
DEFAULT_THEME = "mono"
THEMES = ("mono", "paper")


def _fg(rgb: tuple[int, int, int]) -> str:
    return f"\x1b[38;2;{rgb[0]};{rgb[1]};{rgb[2]}m"


def _bg(rgb: tuple[int, int, int]) -> str:
    return f"\x1b[48;2;{rgb[0]};{rgb[1]};{rgb[2]}m"


def detect_color_mode(env: Optional[Mapping[str, str]] = None) -> str:
    """Return ``"true"``, ``"256"`` or ``"16"`` from terminal env vars."""
    env = os.environ if env is None else env
    colorterm = env.get("COLORTERM", "").lower()
    if colorterm in ("truecolor", "24bit") or env.get("WT_SESSION"):
        return "true"

    term = env.get("TERM", "").lower()
    program = env.get("TERM_PROGRAM", "").lower()
    if (
        "truecolor" in term
        or "direct" in term
        or any(name in term for name in ("kitty", "alacritty"))
        or program in ("vscode", "wezterm", "iterm.app")
    ):
        return "true"
    if "256color" in term or "xterm" in term:
        return "256"
    return "16"


def _mono_palette() -> dict[str, str]:
    return {
        "text": "\x1b[97m",
        "text_bold": "\x1b[1;97m",
        "heading": "\x1b[1;97m",
        "muted": "\x1b[90m",
        "border": "\x1b[90m",
        "selection": "\x1b[30;107m",
        "selection_bold": "\x1b[1;30;107m",
        "selection_muted": "\x1b[90;107m",
        "success": "\x1b[32m",
        "error": "\x1b[31m",
        "busy": "\x1b[33m",
        "cursor": "\x1b[47m\x1b[30m",
    }


def _paper_palette(mode: str) -> dict[str, str]:
    if mode == "true":
        paper = _fg((232, 224, 192))
        inv = _fg((10, 10, 10)) + _bg((236, 228, 192))
        return {
            "text": paper,
            "text_bold": "\x1b[1m" + paper,
            "heading": "\x1b[1;38;2;251;251;222m",
            "muted": _fg((160, 152, 128)),
            "border": _fg((58, 56, 48)),
            "selection": inv,
            "selection_bold": "\x1b[1m" + inv,
            "selection_muted": _fg((74, 70, 56)) + _bg((236, 228, 192)),
            "success": "\x1b[32m",
            "error": "\x1b[31m",
            "busy": "\x1b[33m",
            "cursor": inv,
        }
    if mode == "256":
        return {
            "text": "\x1b[38;5;187m",
            "text_bold": "\x1b[1;38;5;187m",
            "heading": "\x1b[1;38;5;230m",
            "muted": "\x1b[38;5;144m",
            "border": "\x1b[38;5;238m",
            "selection": "\x1b[30;48;5;230m",
            "selection_bold": "\x1b[1;30;48;5;230m",
            "selection_muted": "\x1b[90;48;5;230m",
            "success": "\x1b[32m",
            "error": "\x1b[31m",
            "busy": "\x1b[33m",
            "cursor": "\x1b[30;48;5;230m",
        }
    return {
        "text": "\x1b[97m",
        "text_bold": "\x1b[1;97m",
        "heading": "\x1b[1;97m",
        "muted": "\x1b[90m",
        "border": "\x1b[90m",
        "selection": "\x1b[30;107m",
        "selection_bold": "\x1b[1;30;107m",
        "selection_muted": "\x1b[90;107m",
        "success": "\x1b[32m",
        "error": "\x1b[31m",
        "busy": "\x1b[33m",
        "cursor": "\x1b[47m\x1b[30m",
    }


class Styles:
    """SGR style strings for one theme (and colour mode for ``paper``)."""

    def __init__(self, theme: str = DEFAULT_THEME, mode: Optional[str] = None) -> None:
        self.reset = RESET
        self.revision = 0
        self.apply_theme(theme, mode)

    def apply_theme(self, theme: str = DEFAULT_THEME, mode: Optional[str] = None) -> None:
        if theme not in THEMES:
            theme = DEFAULT_THEME
        if theme == "paper":
            next_mode = detect_color_mode() if mode is None else mode
            if next_mode not in ("true", "256", "16"):
                raise ValueError(f"Unknown colour mode: {next_mode}")
            palette = _paper_palette(next_mode)
        else:
            next_mode = "mono"
            palette = _mono_palette()
        self.theme = theme
        self.mode = next_mode
        for name, value in palette.items():
            setattr(self, name, value)
        self.revision += 1


STYLES = Styles()
