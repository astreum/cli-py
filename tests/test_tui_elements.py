import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.element import PageElement, RawElement
from modes.tui.base import BasePage
from modes.tui.styles import STYLES


def visible(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


class EmptyTitleTests(unittest.TestCase):
    def test_empty_title_renders_no_heading(self):
        page = BasePage(title="")
        page.elements = [PageElement("A")]
        lines, cursor = page.render_with_cursor()
        self.assertEqual(visible(lines[0]), "> A")
        self.assertIn(STYLES.heading, lines[0])
        self.assertIsNone(cursor)
        self.assertEqual(page.element_spans, [(0, 0)])

    def test_named_title_keeps_heading(self):
        page = BasePage(title="T")
        page.elements = [PageElement("A")]
        lines, _ = page.render_with_cursor()
        self.assertEqual(lines[:2], [f"{STYLES.heading}T\x1b[0m", ""])


class ElementTests(unittest.TestCase):
    def test_header_is_not_selectable(self):
        element = PageElement(label="STORAGE", header=True)
        self.assertFalse(element.selectable)
        first = element.render(focus=True)[0]
        self.assertIn("STORAGE", first)
        self.assertNotIn(">", first)

    def test_plain_element_is_selectable(self):
        self.assertTrue(PageElement(label="x").selectable)

    def test_enabled_callable_is_read_each_time(self):
        flag = [False]
        element = PageElement(label="x", enabled=lambda: flag[0])
        self.assertFalse(element.selectable)
        flag[0] = True
        self.assertTrue(element.selectable)

    def test_disabled_element_has_no_focus_prefix(self):
        element = PageElement(label="x", enabled=False)
        self.assertFalse(element.render(focus=True)[0].startswith(">"))

    def test_option_renders_all_choices(self):
        element = PageElement(label="Long Term Provider", options=["Off", "On"])
        self.assertEqual(
            [visible(line) for line in element.render(focus=True)],
            ["> Long Term Provider", "  [x] Off  [ ] On"],
        )
        element = PageElement(
            label="Long Term Provider", options=["Off", "On"], selected=1
        )
        self.assertEqual(
            [visible(line) for line in element.render(focus=False)],
            ["  Long Term Provider", "  [ ] Off  [x] On"],
        )

    def test_element_styles_follow_theme(self):
        self.addCleanup(STYLES.apply_theme, "mono")
        STYLES.apply_theme("paper", "true")
        element = PageElement(
            label="Name", input=["alice"], body="details"
        )
        focused = element.render(focus=True)
        self.assertTrue(focused[0].startswith(STYLES.heading))
        self.assertEqual(focused[1], f"  {STYLES.heading}alice\x1b[0m")
        self.assertEqual(focused[2], f"  {STYLES.text}details\x1b[0m")
        disabled = PageElement(label="Off", enabled=False).render()
        self.assertEqual(disabled[0], f"  {STYLES.muted}Off\x1b[0m")
        options = PageElement(
            label="Flag", options=["Off", "On"]
        ).render()
        self.assertEqual(options[1], f"  {STYLES.text}[x] Off  [ ] On\x1b[0m")

    def test_cycle_option_wraps(self):
        element = PageElement(label="x", options=["Off", "On"])
        self.assertEqual(element.selected_option, "Off")
        element.cycle_option()
        self.assertEqual(element.selected_option, "On")
        element.cycle_option()
        self.assertEqual(element.selected_option, "Off")

    def test_selected_option_is_none_without_options(self):
        self.assertIsNone(PageElement(label="x").selected_option)


class RawElementTests(unittest.TestCase):
    def test_raw_element_is_not_selectable(self):
        element = RawElement(["a", "b"])
        self.assertFalse(element.selectable)
        self.assertEqual(element.render(focus=True), ["a", "b"])


if __name__ == "__main__":
    unittest.main()
