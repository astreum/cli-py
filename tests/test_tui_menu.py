import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.banner import build_banner_lines
from modes.tui.model import App
from modes.tui.pages.menu import MenuPage


def visible(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def make_app():
    app = App.__new__(App)
    app.pane_cols = 80
    app.window_rows = 24
    app.node = SimpleNamespace(latest_block=None, latest_block_hash=None)
    return app


class BannerTests(unittest.TestCase):
    def test_full_banner_when_wide_and_tall(self):
        lines = build_banner_lines(80, 24)
        self.assertEqual(len(lines), 13)
        self.assertEqual(len(lines[0]), 67)

    def test_wordmark_when_narrow(self):
        self.assertEqual(visible(build_banner_lines(60, 24)[0]), "ASTREUM")

    def test_wordmark_when_short(self):
        self.assertEqual(visible(build_banner_lines(80, 18)[0]), "ASTREUM")

    def test_banner_threshold_boundaries(self):
        self.assertEqual(len(build_banner_lines(72, 20)), 13)
        self.assertEqual(len(build_banner_lines(71, 20)), 1)
        self.assertEqual(len(build_banner_lines(72, 19)), 1)

    def test_banner_refreshes_through_the_page(self):
        page = MenuPage()
        app = make_app()
        app.pane_cols = 60
        page.load_elements(app=app)
        self.assertEqual(page.banner.lines, ["\x1b[1mASTREUM\x1b[0m"])
        app.pane_cols = 80
        page.load_elements(app=app)
        self.assertEqual(len(page.banner.lines), 13)


class MenuPageTests(unittest.TestCase):
    def test_fresh_banner_starts_with_the_wordmark(self):
        self.assertEqual(MenuPage().banner.lines, ["\x1b[1mASTREUM\x1b[0m"])

    def test_positional_app_refreshes_the_banner(self):
        page = MenuPage()
        app = make_app()
        app.pane_cols = 60
        page.load_elements(app)
        self.assertEqual(page.banner.lines, ["\x1b[1mASTREUM\x1b[0m"])
        app.pane_cols = 80
        page.load_elements(app)
        self.assertEqual(len(page.banner.lines), 13)

    def test_layout(self):
        page = MenuPage()
        page.load_elements(app=make_app())
        self.assertEqual(page.title, "")
        self.assertEqual(len(page.elements), 9)
        self.assertFalse(page.elements[0].selectable)
        self.assertEqual(page.elements[1].label, "Search")
        self.assertEqual(page.elements[8].label, "Quit")

    def test_index_survives_refresh(self):
        page = MenuPage()
        app = make_app()
        page.load_elements(app=app)
        page.index = 6
        page.load_elements(app=app)
        self.assertEqual(page.index, 6)

    def test_all_menu_labels_in_order(self):
        page = MenuPage()
        page.load_elements(app=make_app())
        self.assertEqual(
            [e.label for e in page.elements[1:]],
            ["Search", "List Accounts", "Create Account", "Create Transaction",
             "Terminal", "Storage", "Settings", "Quit"],
        )


if __name__ == "__main__":
    unittest.main()
