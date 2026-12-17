from __future__ import annotations

from ..banner import build_banner_lines
from ..base import BasePage
from ..element import PageElement, RawElement


class MenuPage(BasePage):
    def __init__(self) -> None:
        super().__init__(title="")
        self.banner = RawElement(lines=["\x1b[1mASTREUM\x1b[0m"])
        self.elements = [
            self.banner,
            PageElement(label="Search", next="search"),
            PageElement(label="List Accounts", next="account_list"),
            PageElement(label="Create Account", next="account_create"),
            PageElement(label="Create Transaction", next="transaction_create"),
            PageElement(label="Terminal", next="terminal"),
            PageElement(label="Storage", next="storage"),
            PageElement(label="Settings", next="settings"),
            PageElement(label="Quit", action=self._exit_app),
        ]

    def load_elements(self, *args, **kwargs):
        app = kwargs.get("app") or (args[0] if args else None)
        if app is None:
            return
        self.banner.lines = build_banner_lines(app.pane_cols, app.window_rows)

    def _exit_app(self, app: "App") -> None:
        app.should_exit = True
