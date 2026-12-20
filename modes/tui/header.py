from typing import List

from .cards import HORIZONTAL
from .styles import RESET, STYLES


def build_page_header(
    width: int,
    title: str,
    meta: str = "",
    subtitle: str = "",
) -> List[str]:
    """Build a title/meta row, an optional subtitle row, and a full-width rule."""
    width = max(0, int(width))
    if width == 0:
        return ["", *([""] if subtitle else []), ""]

    if len(title) >= width:
        title_text = title[:width]
        title_line = f"{STYLES.heading}{title_text}{RESET}"
    else:
        title_text = title
        if meta:
            max_meta = max(0, width - len(title_text) - 1)
            meta_text = meta[:max_meta]
            gap = " " * max(0, width - len(title_text) - len(meta_text))
            if meta_text:
                title_line = (
                    f"{STYLES.heading}{title_text}{RESET}"
                    f"{gap}{STYLES.muted}{meta_text}{RESET}"
                )
            else:
                title_line = (
                    f"{STYLES.heading}{title_text}{RESET}"
                    f"{' ' * (width - len(title_text))}"
                )
        else:
            title_line = (
                f"{STYLES.heading}{title_text}{RESET}"
                f"{' ' * (width - len(title_text))}"
            )

    lines = [title_line]
    if subtitle:
        subtitle_text = subtitle[:width]
        padding = " " * max(0, width - len(subtitle_text))
        lines.append(f"{STYLES.muted}{subtitle_text}{RESET}{padding}")
    lines.append(f"{STYLES.border}{HORIZONTAL * width}{RESET}")
    return lines
