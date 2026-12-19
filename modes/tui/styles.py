"""Warm paper-cream palette inspired by the Cyberspace screenshots.

Truecolor SGR codes are the primary output; 256-colour and 16-colour modes
keep the interface usable on older or limited terminals.
"""

from __future__ import annotations

import os
from typing import Mapping, Optional

RESET = "\x1b[0m"

PAPER_RGB = (232, 224, 192)
HI_RGB = (251, 251, 222)
MUTED_RGB = (160, 152, 128)
DIM_RGB = (110, 105, 92)
BORDER_RGB = (58, 56, 48)
INV_FG_RGB = (10, 10, 10)
INV_BG_RGB = (236, 228, 192)
INV_MUTED_RGB = (74, 70, 56)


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


class Styles:
    """SGR style strings for one colour mode."""

    def __init__(self, mode: str = "true") -> None:
        if mode not in ("true", "256", "16"):
            raise ValueError(f"Unknown colour mode: {mode}")
        self.mode = mode
        self.reset = RESET

        if mode == "true":
            self.paper = _fg(PAPER_RGB)
            self.paper_bold = "\x1b[1m" + self.paper
            self.hi = f"\x1b[1;38;2;{HI_RGB[0]};{HI_RGB[1]};{HI_RGB[2]}m"
            self.hi_bold = self.hi
            self.muted = _fg(MUTED_RGB)
            self.dim = _fg(DIM_RGB)
            self.border = _fg(BORDER_RGB)
            self.fill = _fg(INV_BG_RGB)
            self.inv = _fg(INV_FG_RGB) + _bg(INV_BG_RGB)
            self.inv_bold = "\x1b[1m" + self.inv
            self.inv_muted = _fg(INV_MUTED_RGB) + _bg(INV_BG_RGB)
        elif mode == "256":
            self.paper = "\x1b[38;5;187m"
            self.paper_bold = "\x1b[1m" + self.paper
            self.hi = "\x1b[1;38;5;230m"
            self.hi_bold = self.hi
            self.muted = "\x1b[38;5;144m"
            self.dim = "\x1b[38;5;242m"
            self.border = "\x1b[38;5;238m"
            self.fill = "\x1b[38;5;230m"
            self.inv = "\x1b[30;48;5;230m"
            self.inv_bold = "\x1b[1;30;48;5;230m"
            self.inv_muted = "\x1b[90;48;5;230m"
        else:
            self.paper = "\x1b[97m"
            self.paper_bold = "\x1b[1;97m"
            self.hi = "\x1b[1;97m"
            self.hi_bold = self.hi
            self.muted = "\x1b[37m"
            self.dim = "\x1b[90m"
            self.border = "\x1b[90m"
            self.fill = "\x1b[97m"
            self.inv = "\x1b[30;107m"
            self.inv_bold = "\x1b[1;30;107m"
            self.inv_muted = "\x1b[90;107m"


STYLES = Styles(detect_color_mode())
