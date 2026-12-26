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
        app = make_app(focus_region="rail", rail_index=6)
        line = build_hint_line(app, 100)
        self.assertEqual(
            visible(line),
            "Settings  [ENTER] Open  [TAB] Back",
        )
        self.assertTrue(line.startswith(STYLES.muted))

    def test_studio_rail_hint_names_studio(self):
        app = make_app(focus_region="rail", rail_index=4)
        self.assertEqual(
            visible(build_hint_line(app, 100)),
            "Studio  [ENTER] Open  [TAB] Back",
        )

    def test_envs_rail_hint_names_envs(self):
        app = make_app(focus_region="rail", rail_index=3)
        self.assertEqual(
            visible(build_hint_line(app, 100)),
            "Envs  [ENTER] Open  [TAB] Back",
        )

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
        app = make_app(focus_region="rail", rail_index=7)
        self.assertEqual(
            visible(build_hint_line(app, 100)),
            "Quit  [ENTER] Quit  [TAB] Back",
        )

    def test_page_hint_overrides_generic_and_keeps_badge(self):
        from types import SimpleNamespace

        app = make_app(element=PageElement("Go", next="search"))
        app.node = SimpleNamespace(
            config=SimpleNamespace(chain="test"),
            is_connected=True,
            peers={"a": object()},
        )
        app.pages["p"].hint = lambda app: "custom hint"
        line = build_hint_line(app, 100)
        plain = visible(line)
        self.assertTrue(plain.startswith("custom hint"))
        self.assertTrue(plain.endswith("\u25cf testnet"))
        self.assertEqual(len(plain), 100)

    def test_page_hint_none_falls_back(self):
        app = make_app(element=PageElement("Run", action=lambda app: None))
        app.pages["p"].hint = lambda app: None
        self.assertEqual(
            visible(build_hint_line(app, 100)),
            "[TAB] Focus  [ENTER] Run  [ESC] Back",
        )

    def test_page_hint_applies_while_input_focus(self):
        app = make_app(input_focus=True, element=PageElement("Name", input=[""]))
        app.pages["p"].hint = lambda app: "custom hint"
        self.assertTrue(visible(build_hint_line(app, 100)).startswith("custom hint"))

    def test_rail_focus_ignores_page_hint(self):
        app = make_app(focus_region="rail", rail_index=6)
        app.pages["p"].hint = lambda app: "custom hint"
        self.assertTrue(
            visible(build_hint_line(app, 100)).startswith("Settings  [ENTER] Open")
        )
