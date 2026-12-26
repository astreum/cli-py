import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.base import BasePage
from modes.tui.element import PageElement
from modes.tui.model import App


def make_app(view="menu"):
    pages = {
        "menu": BasePage(title=""),
        "settings": BasePage(title="Settings"),
        "environments": BasePage(title="Environments"),
    }
    for page in pages.values():
        page.elements = [PageElement("A")]
    app = App.__new__(App)
    app.pages = pages
    app.active_view = view
    app.previous_view = None
    app.focus_region = "main"
    app.rail_index = None
    app.input_focus = False
    app.should_exit = False
    return app


class FocusTests(unittest.TestCase):
    def test_tab_enters_the_rail(self):
        app = make_app()
        app.toggle_focus()
        self.assertEqual((app.focus_region, app.rail_index), ("rail", 0))

    def test_tab_returns_to_main(self):
        app = make_app()
        app.toggle_focus()
        app.toggle_focus()
        self.assertEqual(app.focus_region, "main")

    def test_entering_rail_lands_on_the_active_page(self):
        app = make_app(view="settings")
        app.toggle_focus()
        self.assertEqual(app.rail_index, 6)

    def test_entering_rail_clears_input_focus(self):
        app = make_app()
        app.input_focus = True
        app.toggle_focus()
        self.assertFalse(app.input_focus)

    def test_rail_moves_and_wraps(self):
        app = make_app()
        app.toggle_focus()
        app.move_rail(-1)
        self.assertEqual(app.rail_index, 7)
        app.move_rail(1)
        self.assertEqual(app.rail_index, 0)

    def test_rail_arrows_do_not_move_the_page(self):
        app = make_app(view="settings")
        page = app.pages["settings"]
        page.elements = [PageElement("A"), PageElement("B"), PageElement("C")]
        page.index = 1
        app.toggle_focus()
        app.rail_index = 2
        app.handle_special_key("B")
        self.assertEqual((page.index, app.rail_index), (1, 3))
        app.handle_special_key("A")
        self.assertEqual((page.index, app.rail_index), (1, 2))

    def test_rail_left_right_do_nothing(self):
        app = make_app(view="settings")
        page = app.pages["settings"]
        page.elements = [PageElement("A"), PageElement("B"), PageElement("C")]
        page.index = 1
        app.toggle_focus()
        app.rail_index = 2
        app.handle_special_key("D")
        self.assertEqual((app.rail_index, page.index), (2, 1))
        app.handle_special_key("C")
        self.assertEqual((app.rail_index, page.index), (2, 1))

    def test_rail_enter_opens_and_returns_focus(self):
        app = make_app(view="settings")
        app.toggle_focus()
        app.rail_index = 3
        app.handle_enter()
        self.assertEqual(
            (app.active_view, app.previous_view, app.focus_region),
            ("environments", "settings", "main"),
        )

    def test_rail_quit_sets_exit(self):
        app = make_app()
        app.toggle_focus()
        app.rail_index = 7
        app.handle_enter()
        self.assertTrue(app.should_exit)

    def test_escape_leaves_the_rail_without_navigating(self):
        app = make_app(view="settings")
        app.toggle_focus()
        app.rail_index = 4
        app.handle_return()
        self.assertEqual((app.focus_region, app.active_view), ("main", "settings"))

    def test_go_to_honors_auto_focus_input(self):
        app = make_app()
        app.pages["auto"] = BasePage(title="Auto")
        app.pages["auto"].auto_focus_input = True
        app.go_to("auto")
        self.assertTrue(app.input_focus)
        app.go_to("settings")
        self.assertFalse(app.input_focus)

    def test_go_to_passes_app_to_on_enter(self):
        seen = []

        class HookPage(BasePage):
            def on_enter(self, app=None):
                seen.append(app)

        app = make_app()
        page = HookPage(title="Hook")
        app.pages["hook"] = page
        app.go_to("hook")
        self.assertEqual(seen, [app])


if __name__ == "__main__":
    unittest.main()
