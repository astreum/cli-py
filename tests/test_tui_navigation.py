import contextlib
import io
import math
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.base import BasePage
from modes.tui.element import PageElement
from modes.tui.model import App
from modes.tui.render import scroll_to_span


def make_page(elements, index=0):
    page = BasePage(title="t")
    page.elements = elements
    page.index = index
    return page


class NavigationTests(unittest.TestCase):
    def test_navigate_skips_header(self):
        page = make_page([PageElement("H", header=True), PageElement("A"), PageElement("B")])
        page.ensure_focus()
        self.assertEqual(page.index, 1)
        page.navigate(forward=True)
        self.assertEqual(page.index, 2)
        page.navigate(forward=True)
        self.assertEqual(page.index, 1)

    def test_navigate_skips_disabled_button(self):
        page = make_page(
            [PageElement("A"), PageElement("B", enabled=False), PageElement("C")]
        )
        page.navigate(forward=True)
        self.assertEqual(page.index, 2)
        page.navigate(forward=False)
        self.assertEqual(page.index, 0)

    def test_navigate_backward_wraps_past_header(self):
        page = make_page(
            [PageElement("H", header=True), PageElement("A"), PageElement("B")], index=1
        )
        page.navigate(forward=False)
        self.assertEqual(page.index, 2)

    def test_navigate_with_nothing_selectable_does_nothing(self):
        page = make_page([PageElement("H", header=True), PageElement("B", enabled=False)])
        page.navigate(forward=True)
        self.assertEqual(page.index, 0)
        page.navigate(forward=False)
        self.assertEqual(page.index, 0)

    def test_ensure_focus_moves_off_disabled(self):
        page = make_page([PageElement("A", enabled=False), PageElement("B")])
        page.ensure_focus()
        self.assertEqual(page.index, 1)

    def test_ensure_focus_clamps_index_after_shrink(self):
        page = make_page([PageElement("A"), PageElement("B"), PageElement("C")], index=2)
        page.elements = [PageElement("A")]
        page.ensure_focus()
        self.assertEqual(page.index, 0)

    def test_element_spans_cover_each_element(self):
        page = make_page([PageElement("A"), PageElement("B", input=[""])])
        page.render_with_cursor()
        self.assertEqual(page.element_spans, [(2, 2), (4, 5)])


class ScrollTests(unittest.TestCase):
    def test_scroll_to_span_no_change_when_visible(self):
        self.assertEqual(scroll_to_span(5, 10, 6, 8), 5)

    def test_scroll_to_span_scrolls_up(self):
        self.assertEqual(scroll_to_span(5, 10, 2, 3), 2)

    def test_scroll_to_span_scrolls_down(self):
        self.assertEqual(scroll_to_span(0, 10, 12, 13), 4)

    def test_scroll_to_span_taller_than_window_shows_start(self):
        self.assertEqual(scroll_to_span(0, 3, 10, 20), 10)

    def test_scroll_to_span_taller_than_window_keeps_offset_inside_span(self):
        self.assertEqual(scroll_to_span(12, 3, 10, 20), 12)

    def test_scroll_to_span_taller_than_window_clamps_past_the_end(self):
        self.assertEqual(scroll_to_span(30, 3, 10, 20), 18)


def make_app(page):
    app = App.__new__(App)
    app.pages = {"p": page}
    app.active_view = "p"
    app.input_focus = False
    app.previous_view = None
    app.focus_region = "main"
    app.rail_index = None
    app.flash_message = None
    app.flash_level = "info"
    app.body_offset = 5
    app.pane_height = 10
    app.content_height = 50
    app.should_exit = False
    return app


class AppKeyTests(unittest.TestCase):
    def test_enter_cycles_option(self):
        element = PageElement("Opt", options=["Off", "On"])
        app = make_app(make_page([element]))
        app.handle_enter()
        self.assertEqual(element.selected_option, "On")

    def test_enter_on_disabled_element_does_nothing(self):
        calls = []
        element = PageElement("Btn", action=lambda app: calls.append(app), enabled=False)
        app = make_app(make_page([element]))
        app.handle_enter()
        self.assertEqual(calls, [])

    def test_arrow_on_page_with_selectable_elements_keeps_body_offset(self):
        page = make_page([PageElement("A"), PageElement("B")])
        app = make_app(page)
        app.handle_special_key("B")
        self.assertEqual(page.index, 1)
        self.assertEqual(app.body_offset, 5)

    def test_arrow_on_page_without_selectable_elements_scrolls_content(self):
        page = make_page([PageElement("H", header=True)])
        app = make_app(page)
        app.handle_special_key("B")
        self.assertEqual(app.body_offset, 6)
        app.handle_special_key("A")
        self.assertEqual(app.body_offset, 5)

    def make_tall_app(self, offset):
        page = make_page(
            [PageElement("Tall", body="\n".join(["l"] * 20)), PageElement("B")]
        )
        page.render_with_cursor()
        self.assertEqual(page.element_spans[0], (2, 22))
        app = make_app(page)
        app.pane_height = 10
        app.content_height = 40
        app.body_offset = offset
        return app, page

    def test_down_scrolls_inside_a_tall_focused_element(self):
        app, page = self.make_tall_app(offset=2)
        for _ in range(11):
            app.handle_special_key("B")
        self.assertEqual((app.body_offset, page.index), (13, 0))
        app.handle_special_key("B")
        self.assertEqual(page.index, 1)

    def test_up_scrolls_inside_a_tall_focused_element(self):
        app, page = self.make_tall_app(offset=4)
        app.handle_special_key("A")
        app.handle_special_key("A")
        self.assertEqual((app.body_offset, page.index), (2, 0))
        app.handle_special_key("A")
        self.assertEqual(page.index, 1)

    def test_left_right_dispatches_to_page_hook(self):
        calls = []

        class HookPage(BasePage):
            def __init__(self):
                super().__init__(title="hook")
                self.elements = [PageElement("A")]
                self.index = 0

            def handle_horizontal(self, direction):
                calls.append(direction)
                return True

        page = HookPage()
        app = make_app(page)
        app.handle_special_key("M")
        app.handle_special_key("K")
        self.assertEqual(calls, ["right", "left"])
        self.assertEqual(page.index, 0)

    def test_left_right_ignored_for_input_focus(self):
        calls = []
        element = PageElement("Name", input=["ab"])
        page = make_page([element])
        page.handle_horizontal = lambda direction: calls.append(direction) or True
        app = make_app(page)
        app.input_focus = True
        app.handle_special_key("M")
        self.assertEqual(calls, [])
        self.assertEqual(element.input_index, (0, 1))

    def test_left_right_hook_false_does_not_crash_or_move_page(self):
        calls = []

        class HookPage(BasePage):
            def __init__(self):
                super().__init__(title="hook")
                self.elements = [PageElement("A"), PageElement("B")]
                self.index = 0

            def handle_horizontal(self, direction):
                calls.append(direction)
                return False

        page = HookPage()
        app = make_app(page)
        app.handle_special_key("M")
        app.handle_special_key("K")
        self.assertEqual(calls, ["right", "left"])
        self.assertEqual(page.index, 0)

    def test_handle_char_calls_page_handle_key_when_not_editing(self):
        calls = []
        element = PageElement("A", input=[""])
        page = make_page([element])
        page.handle_key = lambda app, key: calls.append((key, app))
        app = make_app(page)
        app.handle_char("B")
        self.assertEqual(calls, [("B", app)])
        self.assertEqual(element.input, [""])

    def test_handle_char_editing_routes_to_element_not_handle_key(self):
        calls = []
        element = PageElement("Name", input=[""])
        page = make_page([element])
        page.handle_key = lambda app, key: calls.append((key, app))
        app = make_app(page)
        app.input_focus = True
        app.handle_char("B")
        self.assertEqual(element.input, ["B"])
        self.assertEqual(calls, [])

    def test_handle_char_in_rail_ignores_handle_key(self):
        calls = []
        page = make_page([PageElement("A")])
        page.handle_key = lambda app, key: calls.append((key, app))
        app = make_app(page)
        app.focus_region = "rail"
        app.input_focus = False
        app.handle_char("B")
        self.assertEqual(calls, [])

    def test_up_down_calls_page_handle_vertical_hook(self):
        calls = []

        class VerticalPage(BasePage):
            def __init__(self):
                super().__init__(title="vertical")
                self.elements = [PageElement("A"), PageElement("B")]
                self.index = 0

            def handle_vertical(self, direction):
                calls.append(direction)
                return True

        page = VerticalPage()
        app = make_app(page)
        app.handle_special_key("A")
        app.handle_special_key("B")
        self.assertEqual(calls, ["up", "down"])
        self.assertEqual(page.index, 0)
        self.assertEqual(app.body_offset, 5)

    def test_vertical_hook_false_falls_through(self):
        class VerticalPage(BasePage):
            def __init__(self):
                super().__init__(title="vertical")
                self.elements = [PageElement("A"), PageElement("B")]
                self.index = 0

            def handle_vertical(self, direction):
                return False

        page = VerticalPage()
        app = make_app(page)
        app.handle_special_key("B")
        self.assertEqual(page.index, 1)

    def test_special_key_page_hook_consumes(self):
        calls = []

        class HookPage(BasePage):
            def __init__(self):
                super().__init__(title="hook")
                self.elements = [PageElement("A"), PageElement("B")]
                self.index = 0

            def handle_special_key(self, app, name):
                calls.append((app, name))
                return True

        page = HookPage()
        app = make_app(page)
        app.handle_special_key("3~")
        app.handle_special_key("Z")
        self.assertEqual(calls, [(app, "delete")])
        self.assertEqual(page.index, 0)
        self.assertEqual(app.body_offset, 5)

    def test_special_key_hook_false_falls_through_to_element(self):
        calls = []

        class HookPage(BasePage):
            def __init__(self):
                super().__init__(title="hook")
                self.elements = [PageElement("Name", input=["ab"])]
                self.index = 0

            def handle_special_key(self, app, name):
                calls.append(("hook", name))
                return False

        page = HookPage()
        element = page.elements[0]
        element.navigate_input = lambda direction: calls.append(("nav", direction))
        app = make_app(page)
        app.input_focus = True
        app.handle_special_key("5~")
        app.handle_special_key("A")
        self.assertEqual(calls, [("hook", "page_up"), ("nav", "up")])

    def test_special_key_in_rail_ignores_page_hook(self):
        calls = []

        class HookPage(BasePage):
            def __init__(self):
                super().__init__(title="hook")
                self.elements = [PageElement("A"), PageElement("B")]
                self.index = 0

            def handle_special_key(self, app, name):
                calls.append((app, name))
                return True

        page = HookPage()
        app = make_app(page)
        app.focus_region = "rail"
        app.handle_special_key("3~")
        self.assertEqual(calls, [])
        self.assertEqual(page.index, 0)

    def test_home_name_reaches_page_hook_posix_and_windows_codes(self):
        calls = []

        class HookPage(BasePage):
            def __init__(self):
                super().__init__(title="hook")
                self.elements = [PageElement("A")]
                self.index = 0

            def handle_special_key(self, app, name):
                calls.append(name)
                return True

        app = make_app(HookPage())
        cases = (
            ("home", ("G", "1~", "7~")),
            ("delete", ("3~", "S")),
            ("page_up", ("5~", "I")),
            ("page_down", ("6~", "Q")),
            ("end", ("O", "4~")),
        )
        for expected, keys in cases:
            calls.clear()
            for key in keys:
                app.handle_special_key(key)
            self.assertEqual(calls, [expected] * len(keys))

    def test_handle_enter_page_hook_consumes_and_falls_through(self):
        calls = []

        class HookPage(BasePage):
            def __init__(self):
                super().__init__(title="hook")
                self.elements = [PageElement("Name", input=[""])]
                self.index = 0

            def handle_enter(self, app):
                calls.append(app)
                return True

        page = HookPage()
        app = make_app(page)
        app.handle_enter()
        self.assertEqual(calls, [app])
        self.assertFalse(app.input_focus)

        page.handle_enter = lambda app: False
        app.handle_enter()
        self.assertTrue(app.input_focus)

        element = PageElement("Other", input=[""])
        plain_app = make_app(make_page([element]))
        plain_app.handle_enter()
        self.assertTrue(plain_app.input_focus)

    def test_handle_enter_rail_ignores_page_hook(self):
        calls = []

        class HookPage(BasePage):
            def __init__(self):
                super().__init__(title="hook")
                self.elements = [PageElement("A")]
                self.index = 0

            def handle_enter(self, app):
                calls.append(app)
                return True

        page = HookPage()
        app = make_app(page)
        app.focus_region = "rail"
        app.rail_index = 2
        app.handle_enter()
        self.assertEqual(calls, [])
        self.assertEqual(app.focus_region, "main")

    def test_handle_escape_page_hook_consumes_and_falls_through(self):
        calls = []

        class HookPage(BasePage):
            def __init__(self):
                super().__init__(title="hook")
                self.elements = [PageElement("A")]
                self.index = 0

            def handle_escape(self, app):
                calls.append(app)
                return True

        page = HookPage()
        app = make_app(page)
        app.input_focus = True
        app.handle_return()
        self.assertEqual(calls, [app])
        self.assertTrue(app.input_focus)
        self.assertEqual(app.active_view, "p")

        page.handle_escape = lambda app: False
        app.handle_return()
        self.assertFalse(app.input_focus)

        page.handle_escape = lambda app: calls.append(app) or True
        calls.clear()
        app.focus_region = "rail"
        app.rail_index = 2
        app.handle_return()
        self.assertEqual((app.focus_region, calls), ("main", []))

        plain = make_page([PageElement("Name", input=[""])])
        rail_app = make_app(plain)
        rail_app.focus_region = "rail"
        rail_app.rail_index = 2
        rail_app.input_focus = True
        rail_app.handle_return()
        self.assertEqual(
            (rail_app.focus_region, rail_app.input_focus, rail_app.active_view),
            ("main", True, "p"),
        )

        edit_app = make_app(plain)
        edit_app.input_focus = True
        edit_app.handle_return()
        self.assertEqual((edit_app.input_focus, edit_app.active_view), (False, "p"))

        nav_app = make_app(make_page([PageElement("A")]))
        nav_app.pages["menu"] = make_page([PageElement("M")])
        nav_app.handle_return()
        self.assertEqual(nav_app.active_view, "menu")

    def test_handle_delete_page_hook_consumes_and_skips_element(self):
        calls = []
        element = PageElement("Name", input=["ab"], input_index=(0, 2))

        class HookPage(BasePage):
            def __init__(self):
                super().__init__(title="hook")
                self.elements = [element]
                self.index = 0

            def handle_delete(self, app):
                calls.append(("hook", app))
                return True

        page = HookPage()
        element.handle_input_delete = lambda: calls.append(("element", None))
        app = make_app(page)
        app.input_focus = False
        app.handle_delete()
        self.assertEqual(calls, [("hook", app)])
        self.assertEqual(element.input, ["ab"])

    def test_handle_delete_hook_false_keeps_existing_behavior(self):
        calls = []
        element = PageElement("Name", input=["ab"], input_index=(0, 2))

        class HookPage(BasePage):
            def __init__(self):
                super().__init__(title="hook")
                self.elements = [element]
                self.index = 0

            def handle_delete(self, app):
                calls.append(("hook", app))
                return False

        page = HookPage()
        app = make_app(page)
        app.input_focus = False
        app.handle_delete()
        self.assertEqual(calls, [("hook", app)])
        self.assertEqual(element.input, ["ab"])
        self.assertEqual(element.input_index, (0, 2))

        calls.clear()
        app = make_app(page)
        app.input_focus = True
        app.handle_delete()
        self.assertEqual(calls, [])
        self.assertEqual(element.input, ["a"])
        self.assertEqual(element.input_index, (0, 1))

    def test_handle_delete_absent_hook_keeps_existing_behavior(self):
        element = PageElement("Name", input=["ab"], input_index=(0, 2))
        page = make_page([element])
        app = make_app(page)
        app.input_focus = False
        app.handle_delete()
        self.assertEqual(element.input, ["ab"])
        self.assertEqual(element.input_index, (0, 2))

        app.input_focus = True
        app.handle_delete()
        self.assertEqual(element.input, ["a"])
        self.assertEqual(element.input_index, (0, 1))

    def test_handle_delete_in_rail_ignores_page_hook(self):
        calls = []

        class HookPage(BasePage):
            def __init__(self):
                super().__init__(title="hook")
                self.elements = [PageElement("A")]
                self.index = 0

            def handle_delete(self, app):
                calls.append(app)
                return True

        page = HookPage()
        app = make_app(page)
        app.focus_region = "rail"
        app.input_focus = False
        app.handle_delete()
        self.assertEqual(calls, [])


class PollHookTests(unittest.TestCase):
    def make_app(self, page, fps=5):
        return SimpleNamespace(
            should_exit=False,
            pages={"p": page},
            active_view="p",
            previous_view=None,
            focus_region="main",
            rail_index=None,
            input_focus=False,
            data_dir=Path("."),
            configs={"cli": {"tui_fps": fps}},
            node=SimpleNamespace(latest_block_hash=None, logger=mock.Mock()),
            flash_message=None,
            flash_level="info",
        )

    def test_page_poll_called_before_key_dispatch_and_renders_when_true(self):
        order = []
        page = BasePage(title="p")
        page.poll = lambda app, now: order.append("poll") or True
        app = self.make_app(page)
        keyboard = mock.Mock()
        keyboard.read_event.side_effect = lambda: order.append("read")
        render_calls = []

        def render(app_arg):
            order.append("render")
            render_calls.append(app_arg)
            if len(render_calls) >= 2:
                app.should_exit = True

        with (
            mock.patch("modes.tui.model.App", return_value=app),
            mock.patch("modes.tui.model.KeyboardInput") as key_cls,
            mock.patch("modes.tui.model.render_app", side_effect=render),
            mock.patch("modes.tui.model.show_start_screen"),
            mock.patch("modes.tui.model.show_stop_screen"),
            mock.patch("modes.tui.model.shutdown_node", return_value=[]),
            mock.patch("modes.tui.model.persist_node_latest_block_hash"),
            mock.patch("modes.tui.model.time.monotonic", return_value=100.0),
            mock.patch("modes.tui.model.time.sleep"),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            key_cls.return_value.__enter__.return_value = keyboard
            from modes.tui.model import run_tui

            run_tui(data_dir=Path("."), configs={}, node=app.node)
        self.assertEqual(order, ["render", "poll", "read", "render"])
        self.assertEqual(len(render_calls), 2)

    def run_loop(
        self,
        app,
        keyboard,
        clock,
        render_app_side_effect=None,
        render_content_side_effect=None,
        sleeps=None,
    ):
        calls = {"render_app": [], "render_content": []}

        def default_render_app(app_arg):
            calls["render_app"].append(clock[0])
            if render_app_side_effect is not None:
                render_app_side_effect(app_arg)

        def default_render_content(app_arg):
            calls["render_content"].append(clock[0])
            if render_content_side_effect is not None:
                render_content_side_effect(app_arg)

        sleep_calls = sleeps if sleeps is not None else []

        def sleep(seconds):
            sleep_calls.append(seconds)
            before = clock[0]
            clock[0] += seconds
            if clock[0] == before:
                clock[0] = math.nextafter(before, math.inf)

        with (
            mock.patch("modes.tui.model.App", return_value=app),
            mock.patch("modes.tui.model.KeyboardInput") as key_cls,
            mock.patch(
                "modes.tui.model.render_app",
                side_effect=default_render_app,
            ),
            mock.patch(
                "modes.tui.model.render_content",
                side_effect=default_render_content,
            ),
            mock.patch("modes.tui.model.show_start_screen"),
            mock.patch("modes.tui.model.show_stop_screen"),
            mock.patch("modes.tui.model.shutdown_node", return_value=[]),
            mock.patch("modes.tui.model.persist_node_latest_block_hash"),
            mock.patch(
                "modes.tui.model.time.monotonic",
                side_effect=lambda: clock[0],
            ),
            mock.patch("modes.tui.model.time.sleep", side_effect=sleep),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            key_cls.return_value.__enter__.return_value = keyboard
            from modes.tui.model import run_tui

            run_tui(data_dir=Path("."), configs={}, node=app.node)
        return calls

    def test_global_loop_renders_at_configured_tui_fps_and_caps_sleep(self):
        page = BasePage(title="p")
        app = self.make_app(page, fps=5)
        keyboard = mock.Mock()
        keyboard.read_event.return_value = None
        clock = [100.0]
        sleeps = []

        count = [0]

        def content_side_effect(app_arg):
            count[0] += 1
            if count[0] >= 2:
                app.should_exit = True

        result = self.run_loop(
            app,
            keyboard,
            clock,
            render_content_side_effect=content_side_effect,
            sleeps=sleeps,
        )
        content_times = result["render_content"]
        self.assertEqual(len(content_times), 2)
        self.assertAlmostEqual(content_times[0], 100.2, places=6)
        self.assertAlmostEqual(content_times[1], 100.4, places=6)
        self.assertEqual(len(result["render_app"]), 1)
        self.assertTrue(all(seconds <= 0.01 + 1e-9 for seconds in sleeps))
        self.assertGreaterEqual(sum(sleeps), 0.19)

    def test_idle_loop_calls_render_content_only_at_global_fps(self):
        page = BasePage(title="p")
        app = self.make_app(page, fps=10)
        keyboard = mock.Mock()
        keyboard.read_event.return_value = None
        clock = [50.0]
        count = [0]

        def content_side_effect(app_arg):
            count[0] += 1
            if count[0] >= 3:
                app.should_exit = True

        result = self.run_loop(
            app,
            keyboard,
            clock,
            render_content_side_effect=content_side_effect,
        )
        content_times = result["render_content"]
        self.assertEqual(len(content_times), 3)
        for index, expected in enumerate((50.1, 50.2, 50.3)):
            self.assertAlmostEqual(content_times[index], expected, places=6)
        self.assertEqual(len(result["render_app"]), 1)

    def test_input_at_content_deadline_renders_shell_once_and_pushes_next_deadline(self):
        page = BasePage(title="p")
        app = self.make_app(page, fps=5)
        app.handle_char = mock.Mock()
        keyboard = mock.Mock()
        delivered = [False]

        def read_event():
            if not delivered[0] and clock[0] >= 100.2 - 1e-9:
                delivered[0] = True
                return ("char", "a")
            return None

        keyboard.read_event.side_effect = read_event
        clock = [100.0]

        def content_side_effect(app_arg):
            app.should_exit = True

        result = self.run_loop(
            app,
            keyboard,
            clock,
            render_content_side_effect=content_side_effect,
        )
        self.assertEqual(len(result["render_app"]), 2)
        self.assertAlmostEqual(result["render_app"][0], 100.0, places=6)
        self.assertAlmostEqual(result["render_app"][1], 100.2, places=6)
        self.assertEqual(len(result["render_content"]), 1)
        self.assertAlmostEqual(result["render_content"][0], 100.4, places=6)
        app.handle_char.assert_called_once_with("a")

    def test_input_before_deadline_dispatches_without_waiting_for_content_tick(self):
        page = BasePage(title="p")
        app = self.make_app(page, fps=5)
        app.handle_char = mock.Mock()
        keyboard = mock.Mock()
        delivered = [False]

        def read_event():
            if not delivered[0] and clock[0] >= 100.03 - 1e-9:
                delivered[0] = True
                return ("char", "b")
            return None

        keyboard.read_event.side_effect = read_event
        clock = [100.0]
        sleeps = []

        def content_side_effect(app_arg):
            app.should_exit = True

        result = self.run_loop(
            app,
            keyboard,
            clock,
            render_content_side_effect=content_side_effect,
            sleeps=sleeps,
        )
        self.assertEqual(len(result["render_app"]), 2)
        self.assertAlmostEqual(result["render_app"][0], 100.0, places=6)
        self.assertAlmostEqual(result["render_app"][1], 100.03, places=6)
        self.assertEqual(len(result["render_content"]), 1)
        self.assertAlmostEqual(result["render_content"][0], 100.23, places=6)
        app.handle_char.assert_called_once_with("b")
        self.assertTrue(all(seconds <= 0.01 + 1e-9 for seconds in sleeps))

    def test_live_fps_change_taken_on_next_iteration(self):
        page = BasePage(title="p")
        app = self.make_app(page, fps=10)
        keyboard = mock.Mock()
        keyboard.read_event.return_value = None
        clock = [100.0]
        calls = {"render_content": []}

        def content_side_effect(app_arg):
            calls["render_content"].append(clock[0])
            if len(calls["render_content"]) == 1:
                app.configs["cli"]["tui_fps"] = 5
            elif len(calls["render_content"]) >= 2:
                app.should_exit = True

        result = self.run_loop(
            app,
            keyboard,
            clock,
            render_content_side_effect=content_side_effect,
        )
        content_times = result["render_content"]
        self.assertEqual(len(content_times), 2)
        self.assertAlmostEqual(content_times[0], 100.1, places=6)
        self.assertAlmostEqual(content_times[1], 100.3, places=6)

    def test_poll_true_resets_content_deadline_and_avoids_content_tick(self):
        page = BasePage(title="p")
        fired = [False]

        def poll(app_arg, now):
            if not fired[0] and clock[0] >= 100.2 - 1e-9:
                fired[0] = True
                return True
            return False

        page.poll = poll
        app = self.make_app(page, fps=5)
        keyboard = mock.Mock()
        keyboard.read_event.return_value = None
        clock = [100.0]

        def content_side_effect(app_arg):
            app.should_exit = True

        result = self.run_loop(
            app,
            keyboard,
            clock,
            render_content_side_effect=content_side_effect,
        )
        self.assertEqual(len(result["render_app"]), 2)
        self.assertAlmostEqual(result["render_app"][0], 100.0, places=6)
        self.assertAlmostEqual(result["render_app"][1], 100.2, places=6)
        self.assertEqual(len(result["render_content"]), 1)
        self.assertAlmostEqual(result["render_content"][0], 100.4, places=6)

    def test_go_to_calls_on_leave_and_same_view_does_not(self):
        events = []

        class Page(BasePage):
            def __init__(self, name):
                super().__init__(title=name)
                self.elements = [PageElement("A")]

            def on_leave(self, app):
                events.append(("leave", self.title))

            def on_enter(self, app=None):
                events.append(("enter", self.title))

        app = make_app(Page("one"))
        app.pages = {"one": Page("one"), "two": Page("two")}
        app.active_view = "one"
        app.previous_view = None
        app.go_to("two")
        self.assertEqual(events, [("leave", "one"), ("enter", "two")])
        events.clear()
        app.go_to("two")
        self.assertEqual(events, [])
        self.assertEqual(app.active_view, "two")

    def test_go_to_preserves_pages_without_leave_hook(self):
        left = BasePage(title="left")
        left.elements = []
        right = BasePage(title="right")
        right.elements = []
        app = make_app(left)
        app.pages = {"left": left, "right": right}
        app.active_view = "left"
        app.previous_view = None
        app.go_to("right")
        self.assertEqual(app.active_view, "right")


if __name__ == "__main__":
    unittest.main()
