import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.base import BasePage
from modes.tui.bars import build_hint_line
from modes.tui.element import PageElement
from modes.tui.model import App
from modes.tui.styles import STYLES


def visible(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def make_app(focus_region="main", rail_index=None, input_focus=False,
             element=PageElement("A")):
    page = BasePage(title="T")
    page.elements = [] if element is None else [element]
    app = App.__new__(App)
    app.pages = {"p": page}
    app.active_view = "p"
    app.focus_region = focus_region
    app.rail_index = rail_index
    app.input_focus = input_focus
    return app


class HintLineTests(unittest.TestCase):
    # app is built with App.__new__(App) and a one-element page.
    def test_rail_hint_names_the_item(self):
        app = make_app(focus_region="rail", rail_index=5)
        line = build_hint_line(app, 100)
        self.assertEqual(
            visible(line),
            "Settings  [ENTER] Open  [TAB] Back",
        )
        self.assertTrue(line.startswith(STYLES.muted))


    def test_input_hint(self):
        app = make_app(input_focus=True, element=PageElement("Name", input=[""]))
        hint = visible(build_hint_line(app, 100))
        self.assertTrue(hint.startswith("[TAB] Focus"))
        self.assertIn("[ENTER] Newline", hint)

    def test_option_hint(self):
        app = make_app(element=PageElement("Flag", options=["Off", "On"]))
        self.assertEqual(
            visible(build_hint_line(app, 100)),
            "[TAB] Focus  [ENTER] Toggle  [ESC] Back",
        )

    def test_link_hint(self):
        app = make_app(element=PageElement("Go", next="search"))
        self.assertIn("[ENTER] Open", visible(build_hint_line(app, 100)))

    def test_action_hint(self):
        app = make_app(element=PageElement("Run", action=lambda app: None))
        self.assertIn("[ENTER] Run", visible(build_hint_line(app, 100)))

    def test_empty_page_hint(self):
        app = make_app(element=None)
        self.assertEqual(
            visible(build_hint_line(app, 100)), "[TAB] Focus  [ESC] Back"
        )

    def test_narrow_hint_is_compact(self):
        app = make_app(element=PageElement("Go", next="search"))
        self.assertEqual(
            visible(build_hint_line(app, 30)), "[TAB] Focus  [ESC] Back"
        )

    def test_quit_rail_hint(self):
        app = make_app(focus_region="rail", rail_index=6)
        self.assertEqual(
            visible(build_hint_line(app, 100)),
            "Quit  [ENTER] Quit  [TAB] Back",
        )




