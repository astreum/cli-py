from .rail import RAIL_ITEMS
from .styles import RESET, STYLES

SEP = "  "
DOT = "\u25cf"


def _network_name(chain) -> str:
    name = str(chain)
    return name if name.endswith("net") else f"{name}net"


def build_network_badge(node) -> str:
    """Return the bottom-right network badge, or an empty string."""
    if node is None:
        return ""
    config = getattr(node, "config", None)
    chain = getattr(config, "chain", None) if config is not None else None
    if not chain:
        return ""

    is_connected = bool(getattr(node, "is_connected", False))
    peers = getattr(node, "peers", None)
    color = STYLES.success if is_connected and bool(peers) else STYLES.error
    name = _network_name(chain)
    return f"{color}{DOT}{RESET} {STYLES.text}{name}{RESET}"


def _build_hint_text(app, pane_cols: int) -> str:
    compact = "[TAB] Focus  [ESC] Back"
    if pane_cols < 40:
        return compact[:pane_cols]

    if getattr(app, "focus_region", None) == "rail":
        rail_index = getattr(app, "rail_index", None)
        if rail_index is not None and 0 <= rail_index < len(RAIL_ITEMS):
            item = RAIL_ITEMS[rail_index]
            verb = "Quit" if item.view is None else "Open"
            return f"{item.label}  [ENTER] {verb}  [TAB] Back"[:pane_cols]

    pages = getattr(app, "pages", None)
    page = (
        pages.get(getattr(app, "active_view", None))
        if isinstance(pages, dict)
        else None
    )
    hint_hook = getattr(page, "hint", None)
    if callable(hint_hook):
        page_hint = hint_hook(app)
        if page_hint is not None:
            return page_hint[:pane_cols]

    if getattr(app, "input_focus", None):
        return f"[TAB] Focus  [ENTER] Newline  [ESC] Done"[:pane_cols]

    element = app.element_in_focus() if hasattr(app, "element_in_focus") else None
    verb = ""
    if element is not None:
        if getattr(element, "options", None):
            verb = "Toggle"
        elif getattr(element, "input", None):
            verb = "Edit"
        elif getattr(element, "next", None):
            verb = "Open"
        elif getattr(element, "action", None):
            verb = "Run"

    if verb:
        hint = f"[TAB] Focus  [ENTER] {verb}  [ESC] Back"
    else:
        hint = f"[TAB] Focus  [ESC] Back"
    return hint[:pane_cols]


def build_hint_line(app, pane_cols: int) -> str:
    """Build the bottom line: key hints left, network badge right."""
    badge = build_network_badge(getattr(app, "node", None))
    if not badge:
        hint = _build_hint_text(app, pane_cols)
        return f"{STYLES.muted}{hint}{RESET}" if hint else ""

    chain = getattr(getattr(app.node, "config", None), "chain", "")
    badge_width = len(_network_name(chain)) + 2
    if badge_width >= pane_cols:
        return badge
    hint_cols = max(0, pane_cols - badge_width - len(SEP))
    hint = _build_hint_text(app, hint_cols)
    gap = max(0, pane_cols - len(hint) - badge_width)
    styled_hint = f"{STYLES.muted}{hint}{RESET}" if hint else ""
    return f"{styled_hint}{' ' * gap}{badge}"
