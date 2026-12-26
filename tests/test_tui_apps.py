import contextlib
import io
import json
import re
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from astreum.machine.main import stop_machine
from astreum.machine.terminal import TerminalBuffer, TerminalCell
from modes.tui.bars import build_hint_line
from modes.tui.frame import build_frame, visible_width
from modes.tui.pages.settings import SettingsPage
from modes.tui.studio_layout import content_rect, partition_body
from modes.tui.pages.studio import (
    CONSOLE_HINT,
    EDITOR_HINT,
    TERMINAL_HINT,
    StudioPage,
)
from modes.tui.styles import RESET, STYLES
from utils.config import resolve_tui_fps, resolve_tui_view
from utils.session import EvalOutcome, create_session

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def visible(text):
    return ANSI_RE.sub("", text)


def visible_lines(lines):
    return [visible(line) for line in lines]


def wait_until(predicate, timeout=3.0, interval=0.005):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


def doc_for(body):
    return "('" + body + " 'main def)\n"


LOOP_BODY = """(
  terminal.clear
  0 0 "title" terminal.write
  0 0 0xff0000 () 1 terminal.style
  0
  '(0)
  '(
    '@app receive
    'key
    '(
      drop
      2 0 "K" terminal.write
      2 0 0xffaa00 () 1 terminal.style
    )
    '(
      'resize
      '(
        drop
        terminal.clear
        terminal.size head 1 - terminal.size tail 1 - "G" terminal.write
        terminal.size head 1 - terminal.size tail 1 - 0x00ff00 () 1 terminal.style
        0 0 "R" terminal.write
      )
      '(drop)
      match
    )
    match
  )
  '(0)
  rec
)"""


GLIDER_BODY = """(
  terminal.clear
  terminal.size head 1 - terminal.size tail 1 - "G" terminal.write
  terminal.size head 1 - terminal.size tail 1 - 0xff0000 () 1 terminal.style
  0 0 "0" terminal.write
  0
  '(0)
  '(
    '@app receive
    'key
    '(
      drop
      2 0 "K" terminal.write
    )
    '(
      'resize
      '(
        drop
        terminal.clear
        terminal.size head 1 - terminal.size tail 1 - "G" terminal.write
        terminal.size head 1 - terminal.size tail 1 - 0x00ff00 () 1 terminal.style
        0 0 "R" terminal.write
      )
      '(drop)
      match
    )
    match
  )
  '(0)
  rec
)"""


class StudioAppsBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        (self.data_dir / "envs").mkdir()
        self.flashes = []
        self.go_tos = []

    def write_doc(self, content, name="base.aex"):
        path = self.data_dir / "envs" / name
        path.write_text(content, encoding="utf-8")
        return path

    def make_app(self, cli=None, pane_cols=87, window_rows=30):
        session = create_session(
            self.data_dir,
            {"cli": dict(cli or {}), "node": {}},
            node=None,
        )
        configs = {"cli": dict(cli or {}), "node": {}}

        def flash(text, level="info"):
            self.flashes.append((text, level))

        def go_to(view, *args, **kwargs):
            self.go_tos.append(view)

        return SimpleNamespace(
            data_dir=self.data_dir,
            configs=configs,
            pane_cols=pane_cols,
            window_rows=window_rows,
            session=session,
            flash=flash,
            go_to=go_to,
            previous_view="menu",
            active_view="studio",
            focus_region="main",
            input_focus=False,
        )

    def open_page(self, content="(1 'one def)\n", cli=None, **kwargs):
        self.write_doc(content)
        app = self.make_app(cli=cli, **kwargs)
        page = StudioPage()
        page.load_elements(app=app)
        self.addCleanup(lambda: page.on_leave(app))
        return page, app, app.session

    def poll_until(self, page, app, predicate, timeout=3.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            page.poll(app, time.monotonic())
            if predicate():
                return True
            time.sleep(0.005)
        page.poll(app, time.monotonic())
        return predicate()

    def open_run_form(self, page, app):
        page.editor.handle_input("\x17")
        self.assertEqual(page.overlay, "run")
        self.assertFalse(app.input_focus)

    def type_run_form(self, page, app, text):
        for char in text:
            page.handle_key(app, char)

    def submit_run_form(self, page, app, text):
        self.open_run_form(page, app)
        self.type_run_form(page, app, text)
        self.assertTrue(page.handle_enter(app))
        self.assertIsNone(page.overlay)

    def run_main_form(self, page, app):
        self.submit_run_form(page, app, "(main '@app spawn drop)")


class FourControlTests(StudioAppsBase):
    def test_four_keys_work_from_each_focus_and_ctrl_v_is_unbound(self):
        page, app, session = self.open_page()
        self.assertEqual(page.active_tab.visible_panes, ("editor",))
        self.assertEqual(page.active_tab.focus_pane, "editor")
        page.editor.handle_input("\x14")
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        self.assertEqual(page.active_tab.focus_pane, "editor")
        page.editor.handle_input("\x12")
        self.assertEqual(
            page.active_tab.visible_panes, ("editor", "terminal", "console")
        )
        self.assertEqual(page.overlay, None)
        page.editor.handle_input("\x0c")
        self.assertEqual(page.active_tab.layout_preference, "cols")
        page.editor.handle_input("\x16")
        self.assertEqual(page.active_tab.layout_preference, "cols")
        self.assertEqual(
            page.active_tab.visible_panes, ("editor", "terminal", "console")
        )
        for key in ("\x04", "\x0e"):
            page.editor.handle_input(key)
        self.assertEqual(
            page.active_tab.visible_panes, ("editor", "terminal", "console")
        )
        self.assertEqual(page.active_tab.focus_pane, "editor")
        self.assertTrue(app.input_focus)
        page.editor.handle_input("\x05")
        self.assertEqual(page.active_tab.visible_panes, ("terminal", "console"))
        self.assertEqual(page.active_tab.focus_pane, "terminal")
        self.assertFalse(app.input_focus)

        page.handle_key(app, "\x05")
        self.assertEqual(
            page.active_tab.visible_panes, ("editor", "terminal", "console")
        )
        self.assertEqual(page.active_tab.focus_pane, "terminal")
        for key in ("\x04", "\x0e"):
            page.handle_key(app, key)
        self.assertEqual(
            page.active_tab.visible_panes, ("editor", "terminal", "console")
        )
        self.assertEqual(page.active_tab.focus_pane, "terminal")
        page.handle_key(app, "\x16")
        self.assertEqual(
            page.active_tab.visible_panes, ("editor", "terminal", "console")
        )
        page.handle_key(app, "\x12")
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        page.handle_key(app, "\x12")
        self.assertEqual(
            page.active_tab.visible_panes, ("editor", "terminal", "console")
        )
        self.assertEqual(page.active_tab.focus_pane, "terminal")

        page.active_tab.focus_pane = "console"
        page._sync_input_focus(app)
        page.handle_key(app, "\x0c")
        self.assertEqual(page.active_tab.layout_preference, "main_left")
        for key in ("\x04", "\x0e"):
            page.handle_key(app, key)
        self.assertEqual(
            page.active_tab.visible_panes, ("editor", "terminal", "console")
        )
        page.handle_key(app, "\x14")
        self.assertEqual(page.active_tab.visible_panes, ("editor", "console"))
        self.assertEqual(page.active_tab.focus_pane, "console")
        page.handle_key(app, "\x14")
        self.assertEqual(
            page.active_tab.visible_panes, ("editor", "terminal", "console")
        )
        page.handle_key(app, "\x12")
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        self.assertEqual(page.active_tab.focus_pane, "editor")

    def test_ctrl_w_opens_run_from_every_focus_and_never_closes(self):
        page, app, session = self.open_page()
        page.active_tab.visible_panes = ("editor", "terminal", "console")
        for pane in ("editor", "terminal", "console"):
            page.active_tab.focus_pane = pane
            page._sync_input_focus(app)
            if pane == "editor":
                page.editor.handle_input("\x17")
            else:
                page.handle_key(app, "\x17")
            self.assertEqual(page.overlay, "run")
            self.assertEqual(page._run_form, "")
            self.assertFalse(app.input_focus)
            self.assertEqual(len(page.tabs), 1)
            self.assertTrue(page.handle_escape(app))
            self.assertIsNone(page.overlay)

    def test_ctrl_o_opens_palette_from_every_focus(self):
        page, app, session = self.open_page()
        page.active_tab.visible_panes = ("editor", "terminal", "console")
        for pane in ("editor", "terminal", "console"):
            page.active_tab.focus_pane = pane
            page._sync_input_focus(app)
            if pane == "editor":
                page.editor.handle_input("\x0f")
            else:
                page.handle_key(app, "\x0f")
            self.assertEqual(page.overlay, "palette")
            self.assertEqual(page._palette_filter, "")
            self.assertFalse(app.input_focus)
            self.assertTrue(page.handle_escape(app))
            self.assertIsNone(page.overlay)

    def test_ctrl_k_closes_buffer_from_every_focus_with_dirty_confirm(self):
        for pane in ("editor", "terminal", "console"):
            page, app, session = self.open_page()
            self.write_doc("(2 'two def)\n", "other.aex")
            self.assertTrue(page.open_document(app, "other"))
            page.active_tab.focus_pane = pane
            page._sync_input_focus(app)

            def close():
                if pane == "editor":
                    page.editor.handle_input("\x0b")
                else:
                    page.handle_key(app, "\x0b")

            close()
            self.assertEqual(len(page.tabs), 1)
            self.assertEqual(page.active_tab.name, "base.aex")
            page.editor.handle_input("x")
            self.assertTrue(page.dirty)
            close()
            self.assertEqual(
                page.notice, "Unsaved changes. Close again to discard."
            )
            self.assertEqual(len(page.tabs), 1)
            self.assertTrue(page.dirty)
            close()
            self.assertEqual(len(page.tabs), 1)
            self.assertEqual(page.active_tab.name, "untitled")
            self.assertFalse(page.dirty)

    def test_last_pane_toggle_noop_echo_and_no_persist(self):
        settings_path = self.data_dir / "settings.json"
        settings_path.write_text(
            json.dumps({"cli": {"api_port": 1}}), encoding="utf-8"
        )
        page, app, session = self.open_page()
        before_file = settings_path.read_text(encoding="utf-8")
        before_configs = json.loads(json.dumps(app.configs))
        page.editor.handle_input("\x05")
        self.assertEqual(page.active_tab.visible_panes, ("editor",))
        self.assertEqual(page.active_tab.focus_pane, "editor")
        self.assertEqual(page.notice, "At least one pane must stay visible.")
        self.assertEqual(settings_path.read_text(encoding="utf-8"), before_file)
        self.assertEqual(app.configs, before_configs)
        lines = visible_lines(page.render_with_cursor()[0])
        self.assertIn("At least one pane must stay visible.", lines[-1])
        page._cycle_layout(app)
        self.assertEqual(page.active_tab.layout_preference, "rows")
        self.assertEqual(settings_path.read_text(encoding="utf-8"), before_file)
        self.assertEqual(app.configs, before_configs)

    def test_hide_show_focus_order_and_no_steal(self):
        cli = {
            "tui_show_editor": True,
            "tui_show_terminal": True,
            "tui_show_console": True,
            "tui_layout": "rows",
        }
        page, app, session = self.open_page(cli=cli)
        self.assertEqual(
            page.active_tab.visible_panes, ("editor", "terminal", "console")
        )
        self.assertEqual(page.active_tab.focus_pane, "editor")
        page._toggle_editor(app)
        self.assertEqual(page.active_tab.visible_panes, ("terminal", "console"))
        self.assertEqual(page.active_tab.focus_pane, "terminal")
        page._toggle_terminal(app)
        self.assertEqual(page.active_tab.visible_panes, ("console",))
        self.assertEqual(page.active_tab.focus_pane, "console")
        page._toggle_console(app)
        self.assertEqual(page.active_tab.visible_panes, ("console",))
        self.assertEqual(page.active_tab.focus_pane, "console")
        page._toggle_terminal(app)
        self.assertEqual(page.active_tab.visible_panes, ("terminal", "console"))
        self.assertEqual(page.active_tab.focus_pane, "console")
        page._toggle_editor(app)
        self.assertEqual(
            page.active_tab.visible_panes, ("editor", "terminal", "console")
        )
        self.assertEqual(page.active_tab.focus_pane, "console")
        page._toggle_console(app)
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        self.assertEqual(page.active_tab.focus_pane, "editor")

    def test_run_auto_shows_terminal_without_persisting(self):
        page, app, session = self.open_page()
        self.submit_run_form(page, app, "(1 println)")
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        self.assertEqual(page.active_tab.focus_pane, "terminal")
        self.assertEqual(resolve_tui_view(app.configs)[0], ("editor",))
        self.assertTrue(
            wait_until(
                lambda: "1\n" in page.active_tab.capture.getvalue()
            )
        )
        page.on_enter(app)
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        self.assertEqual(page.active_tab.focus_pane, "terminal")
        page._toggle_terminal(app)
        self.assertEqual(page.active_tab.visible_panes, ("editor",))
        self.assertEqual(page.active_tab.focus_pane, "editor")
        self.assertEqual(resolve_tui_view(app.configs)[0], ("editor",))

    def test_palette_toggle_and_layout_commands(self):
        page, app, session = self.open_page()
        page.open_palette(app)
        for char in "terminal":
            page.handle_key(app, char)
        self.assertTrue(page.handle_enter(app))
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        self.assertEqual(page.active_tab.focus_pane, "editor")
        page.open_palette(app)
        for char in "layout":
            page.handle_key(app, char)
        self.assertTrue(page.handle_enter(app))
        self.assertEqual(page.active_tab.layout_preference, "cols")
        page.open_palette(app)
        for char in "editor":
            page.handle_key(app, char)
        self.assertTrue(page.handle_enter(app))
        self.assertEqual(page.active_tab.visible_panes, ("terminal",))
        self.assertEqual(page.active_tab.focus_pane, "terminal")


class PersistenceTests(StudioAppsBase):
    def test_live_shortcuts_change_only_active_tab_and_not_default(self):
        page, app, session = self.open_page()
        settings_path = self.data_dir / "settings.json"
        before_configs = json.loads(json.dumps(app.configs))
        page.editor.handle_input("\x14")
        page.editor.handle_input("\x0c")
        page.editor.handle_input("\x12")
        self.assertEqual(
            page.active_tab.visible_panes,
            ("editor", "terminal", "console"),
        )
        self.assertEqual(page.active_tab.layout_preference, "cols")
        self.assertFalse(settings_path.exists())
        self.assertEqual(app.configs, before_configs)
        self.assertEqual(
            resolve_tui_view(app.configs), (("editor",), "rows")
        )

        self.write_doc("(2 'two def)\n", "other.aex")
        self.assertTrue(page.open_document(app, "other"))
        self.assertEqual(len(page.tabs), 2)
        self.assertEqual(page.active_tab.name, "other.aex")
        self.assertEqual(page.active_tab.visible_panes, ("editor",))
        self.assertEqual(page.active_tab.layout_preference, "rows")
        self.assertEqual(page.active_tab.focus_pane, "editor")
        self.assertEqual(
            page.tabs[0].visible_panes,
            ("editor", "terminal", "console"),
        )
        self.assertEqual(page.tabs[0].layout_preference, "cols")

    def test_settings_save_updates_default_only_for_subsequent_tabs(self):
        page, app, session = self.open_page()
        page.editor.handle_input("\x14")
        page.editor.handle_input("\x0c")
        settings = SettingsPage()
        settings.load_elements(app=app)
        settings.elements[SettingsPage.SHOW_EDITOR_INDEX].selected = 1
        settings.elements[SettingsPage.SHOW_TERMINAL_INDEX].selected = 0
        settings.elements[SettingsPage.SHOW_CONSOLE_INDEX].selected = 1
        settings.elements[SettingsPage.LAYOUT_INDEX].selected = 2
        settings._handle_appearance_save(app)
        self.assertEqual(
            self.flashes[-1], ("Appearance settings saved.", "success")
        )
        self.assertEqual(
            resolve_tui_view(app.configs), (("editor", "console"), "main_left")
        )
        self.assertEqual(
            page.active_tab.visible_panes, ("editor", "terminal")
        )
        self.assertEqual(page.active_tab.layout_preference, "cols")

        self.write_doc("(2 'two def)\n", "other.aex")
        self.assertTrue(page.open_document(app, "other"))
        self.assertEqual(
            page.active_tab.visible_panes, ("editor", "console")
        )
        self.assertEqual(page.active_tab.layout_preference, "main_left")
        self.assertEqual(page.tabs[0].visible_panes, ("editor", "terminal"))
        self.assertEqual(page.tabs[0].layout_preference, "cols")

    def test_live_shortcuts_do_not_attempt_settings_write(self):
        page, app, session = self.open_page()
        settings_path = self.data_dir / "settings.json"
        settings_path.write_text("{not json", encoding="utf-8")
        before_configs = json.loads(json.dumps(app.configs))
        page.editor.handle_input("\x14")
        self.assertEqual(
            page.active_tab.visible_panes, ("editor", "terminal")
        )
        self.assertEqual(settings_path.read_text(encoding="utf-8"), "{not json")
        self.assertEqual(app.configs, before_configs)
        self.assertEqual(self.flashes, [])


class RenderPaneTests(StudioAppsBase):
    def test_three_pane_render_header_borders_focus_hints(self):
        for layout in ("rows", "cols", "main_left"):
            cli = {
                "tui_show_editor": True,
                "tui_show_terminal": True,
                "tui_show_console": True,
                "tui_layout": layout,
            }
            page, app, session = self.open_page(cli=cli)
            page._sync_input_focus(app)
            lines, cursor = page.render_with_cursor(cursor_active=True)
            plain = visible_lines(lines)
            self.assertEqual(len(lines), app.window_rows - 3)
            for line in lines:
                self.assertLessEqual(visible_width(line), 87)
            header = plain[0]
            self.assertIn("panes editor,terminal,console", header)
            self.assertIn(f"layout {layout}", header)
            self.assertIn("EDITOR", "\n".join(plain))
            self.assertIn("TERMINAL", "\n".join(plain))
            self.assertIn("CONSOLE", "\n".join(plain))
            self.assertIn("▸ EDITOR", "\n".join(plain))
            self.assertIsNotNone(cursor)
            if layout == "main_left":
                body = "\n".join(plain[5:])
                self.assertIn("│", body)
                self.assertIn("─", body)
            self.assertEqual(page.hint(app), EDITOR_HINT)
            page.active_tab.focus_pane = "terminal"
            self.assertEqual(page.hint(app), TERMINAL_HINT)
            page.active_tab.focus_pane = "console"
            self.assertEqual(page.hint(app), CONSOLE_HINT)

    def test_overlay_replaces_pane_body_and_keeps_state(self):
        cli = {
            "tui_show_editor": True,
            "tui_show_terminal": True,
            "tui_show_console": True,
            "tui_layout": "cols",
        }
        page, app, session = self.open_page(cli=cli)
        page.open_palette(app)
        lines = visible_lines(page.render_with_cursor()[0])
        joined = "\n".join(lines)
        self.assertNotIn("TERMINAL", joined)
        self.assertNotIn("EDITOR", joined)
        self.assertIn("Toggle editor", joined)
        self.assertIn("Cycle layout", joined)
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal", "console"))
        self.assertEqual(page.active_tab.layout_preference, "cols")

    def test_below_minimum_notice_pause_and_resume(self):
        cli = {
            "tui_show_editor": True,
            "tui_show_terminal": True,
            "tui_show_console": True,
            "tui_layout": "rows",
        }
        page, app, session = self.open_page(
            cli=cli, pane_cols=30, window_rows=12
        )
        self.assertIsNone(page._partition())
        self.assertTrue(page._is_paused(app))
        plain = visible_lines(page.render_with_cursor()[0])
        self.assertTrue(any("Panes need a larger terminal." in line for line in plain))

        app.pane_cols = 87
        app.window_rows = 30
        page.active_tab.visible_panes = ("editor", "terminal")
        page.poll(app, time.monotonic())
        self.assertFalse(page._is_paused(app))
        self.assertEqual(page._terminal_content_dims(), (9, 87))

    def test_run_below_minimum_flashes_and_spawns_nothing(self):
        source = doc_for("(terminal.clear)")
        page, app, session = self.open_page(
            source, pane_cols=30, window_rows=13
        )
        self.run_main_form(page, app)
        self.assertFalse(page.active_tab.running)
        self.assertIsNone(page.active_tab.machine)
        self.assertIn(("Terminal pane is too small.", "error"), self.flashes)
        self.assertNotIn("@app", session.machine.actors)

    def test_rects_stored_and_refreshed_for_view_layout_and_resize(self):
        fresh = StudioPage()
        self.assertIsNone(fresh.rects)
        fresh_rects = fresh._partition()
        self.assertIs(fresh.rects, fresh_rects)
        self.assertEqual(set(fresh.rects), {"editor"})
        page, app, session = self.open_page(
            cli={
                "tui_show_editor": True,
                "tui_show_terminal": True,
                "tui_layout": "rows",
            }
        )
        initial = page._partition()
        self.assertEqual(set(initial), {"editor", "terminal"})
        self.assertIs(page.rects, initial)

        page._toggle_console(app)
        toggled = page._partition()
        self.assertEqual(set(toggled), {"editor", "terminal", "console"})
        self.assertIs(page.rects, toggled)
        before_layout = page.rects
        page._cycle_layout(app)
        self.assertEqual(page.active_tab.layout_preference, "cols")
        page._partition()
        self.assertNotEqual(page.rects, before_layout)
        self.assertEqual(
            page.rects,
            partition_body(
                page._body_rows(),
                page._width,
                page.active_tab.visible_panes,
                page.active_tab.layout_preference,
            ),
        )

        app.pane_cols = 100
        app.window_rows = 40
        page._update_layout(app)
        self.assertEqual(page._width, 100)
        page._partition()
        self.assertEqual(
            page.rects,
            partition_body(
                page._body_rows(),
                page._width,
                page.active_tab.visible_panes,
                page.active_tab.layout_preference,
            ),
        )

        # Direct assignments are reflected by the next partition/render/poll.
        page.active_tab.visible_panes = ("editor", "terminal")
        page.active_tab.layout_preference = "main_left"
        direct = page._partition()
        self.assertIs(direct, page.rects)
        self.assertEqual(set(direct), {"editor", "terminal"})
        self.assertEqual(
            direct,
            partition_body(
                page._body_rows(),
                page._width,
                ("editor", "terminal"),
                "main_left",
            ),
        )
        page.active_tab.visible_panes = ("editor", "terminal", "console")
        page.active_tab.layout_preference = "main_left"
        main_left = page._partition()
        self.assertEqual(
            set(main_left), {"editor", "terminal", "console"}
        )
        self.assertEqual(main_left["editor"][2], page._body_rows())

        page.active_tab.visible_panes = ("editor",)
        page._ensure_terminal_focus(app)
        self.assertEqual(
            set(page._partition()), {"editor", "terminal"}
        )
        page.active_tab.visible_panes = ("editor", "terminal")
        page.active_tab.layout_preference = "cols"
        page.render_with_cursor()
        self.assertEqual(
            page.rects,
            partition_body(
                page._body_rows(),
                page._width,
                ("editor", "terminal"),
                "cols",
            ),
        )
        page.active_tab.visible_panes = ("editor",)
        page.active_tab.layout_preference = "rows"
        page.poll(app, time.monotonic())
        self.assertEqual(set(page.rects), {"editor"})

    def test_render_cache_invalidation(self):
        page, app, session = self.open_page()
        page.render_with_cursor()
        self.assertIn("editor", page._render_cache)
        page._toggle_terminal(app)
        self.assertEqual(page._render_cache, {})
        page.render_with_cursor()
        self.assertIn("editor", page._render_cache)
        page._set_focus(app, "terminal")
        self.assertEqual(page._render_cache, {})
        page.active_tab.focus_pane = "editor"
        page.render_with_cursor()
        page.open_palette(app)
        self.assertEqual(page._render_cache, {})
        page.close_palette(app)
        page.render_with_cursor()
        page.on_enter(app)
        self.assertEqual(page._render_cache, {})


class KeyboardRouteTests(StudioAppsBase):
    def test_pause_predicate_and_focus_does_not_pause(self):
        cli = {
            "tui_show_editor": True,
            "tui_show_terminal": True,
        }
        page, app, session = self.open_page(cli=cli)
        self.assertFalse(page._is_paused(app))
        page.active_tab.focus_pane = "console"
        self.assertFalse(page._is_paused(app))
        page.active_tab.focus_pane = "editor"
        self.assertFalse(page._is_paused(app))
        app.focus_region = "rail"
        self.assertFalse(page._is_paused(app))
        app.focus_region = "main"

        page.open_palette(app)
        self.assertTrue(page._is_paused(app))
        page.close_palette(app)
        page.open_overlay(app)
        self.assertTrue(page._is_paused(app))
        page.close_overlay(app)

        app.active_view = "menu"
        self.assertTrue(page._is_paused(app))
        app.active_view = "studio"

        page.active_tab.visible_panes = ("editor",)
        page.active_tab.focus_pane = "terminal"
        self.assertTrue(page._is_paused(app))
        page.active_tab.visible_panes = ("editor", "terminal")
        page.active_tab.focus_pane = "terminal"
        self.assertFalse(page._is_paused(app))

        app.pane_cols = 10
        page._update_layout(app)
        self.assertTrue(page._is_paused(app))

    def test_reserved_keys_and_key_forwarding_all_hooks_all_panes(self):
        cli = {
            "tui_show_editor": True,
            "tui_show_terminal": True,
            "tui_show_console": True,
        }
        page, app, session = self.open_page(cli=cli)
        page.active_tab.running = True
        page.active_tab.machine = SimpleNamespace(
            lock=threading.Lock(),
            actors={"@app": SimpleNamespace(closed=False)},
        )
        page.active_tab.focus_pane = "terminal"
        page._sync_input_focus(app)

        with (
            mock.patch.object(page, "_toggle_editor") as toggle_editor,
            mock.patch.object(page, "_toggle_terminal") as toggle_terminal,
            mock.patch.object(page, "_toggle_console") as toggle_console,
            mock.patch.object(page, "_cycle_layout") as cycle_layout,
            mock.patch.object(page, "open_run_overlay") as run_overlay,
            mock.patch.object(page, "open_palette") as open_palette,
            mock.patch.object(page, "close_buffer") as close_buffer,
        ):
            page.handle_key(app, "\x05")
            page.handle_key(app, "\x14")
            page.handle_key(app, "\x12")
            page.handle_key(app, "\x0c")
            page.handle_key(app, "\x17")
            page.handle_key(app, "\x0f")
            page.handle_key(app, "\x0b")
            toggle_editor.assert_called_once_with(app)
            toggle_terminal.assert_called_once_with(app)
            toggle_console.assert_called_once_with(app)
            cycle_layout.assert_called_once_with(app)
            run_overlay.assert_called_once_with(app)
            open_palette.assert_called_once_with(app)
            close_buffer.assert_called_once_with(app)
            page.handle_key(app, "\x04")
            page.handle_key(app, "\x0e")
            toggle_editor.assert_called_once_with(app)
            toggle_console.assert_called_once_with(app)
            self.assertEqual(page.active_tab.pending_keys, [])
        page.handle_key(app, "\t")
        self.assertEqual(page.active_tab.pending_keys, [])
        self.assertFalse(page._forward_key(app, "\x01"))

        page.handle_key(app, "a")
        page.handle_key(app, " ")
        page.handle_key(app, "\x16")
        self.assertIs(page.handle_enter(app), True)
        self.assertIs(page.handle_delete(app), True)
        self.assertTrue(page.handle_vertical(app, "up"))
        self.assertTrue(page.handle_vertical("down"))
        self.assertTrue(page.handle_horizontal(app, "left"))
        self.assertTrue(page.handle_horizontal("right"))
        for name in ("home", "end", "delete", "page_up", "page_down"):
            self.assertTrue(page.handle_special_key(app, name))
        self.assertEqual(
            page.active_tab.pending_keys,
            [
                "a",
                "space",
                "enter",
                "backspace",
                "up",
                "down",
                "left",
                "right",
                "home",
                "end",
                "delete",
                "page_up",
                "page_down",
            ],
        )

        page.handle_key(app, "\x0f")
        self.assertEqual(page.overlay, "palette")
        page.close_palette(app)

        page.active_tab.pending_keys.clear()
        page.active_tab.focus_pane = "console"
        page._sync_input_focus(app)
        page.handle_key(app, "x")
        self.assertIs(page.handle_enter(app), True)
        self.assertIs(page.handle_delete(app), True)
        page.handle_vertical(app, "up")
        page.handle_horizontal(app, "left")
        page.handle_special_key(app, "page_down")
        self.assertEqual(page.active_tab.pending_keys, [])

        page.active_tab.focus_pane = "terminal"
        app.active_view = "menu"
        page.handle_key(app, "a")
        self.assertEqual(page.active_tab.pending_keys, [])
        app.active_view = "studio"
        page.open_palette(app)
        page.handle_key(app, "a")
        self.assertEqual(page.active_tab.pending_keys, [])
        page.close_palette(app)
        page.handle_key(app, "a")
        self.assertEqual(page.active_tab.pending_keys, ["a"])


class StudioAppIntegrationTests(StudioAppsBase):
    def test_app_lifecycle_start_stop_paths_and_console_isolation(self):
        source = doc_for("(99 println\n" + LOOP_BODY[1:])
        page, app, session = self.open_page(source)
        stdout_capture = io.StringIO()
        with contextlib.redirect_stdout(stdout_capture):
            self.run_main_form(page, app)
        self.assertTrue(page.active_tab.running)
        self.assertIsNotNone(page.active_tab.capture)
        self.assertIsInstance(page.active_tab.capture, io.StringIO)
        machine = page.active_tab.machine
        self.assertIsNotNone(machine)
        self.assertIsNotNone(page.active_tab.env)
        self.assertIsNot(machine, session.machine)
        self.assertEqual(machine.mode, "dynamic")
        self.assertIsNone(machine.meter.limit)
        self.assertIs(machine.console_stream, page.active_tab.capture)
        self.assertTrue(
            wait_until(lambda: "@app" in page.active_tab.machine.actors)
        )
        self.assertIn("@app", machine.actors)
        self.assertNotIn("@pipe", machine.actors)
        self.assertEqual(machine.terminal.rows, page._terminal_content_dims()[0])
        self.assertEqual(machine.terminal.cols, page._terminal_content_dims()[1])
        self.assertEqual(stdout_capture.getvalue(), "")
        self.assertTrue(
            wait_until(lambda: "99\n" in page.active_tab.capture.getvalue())
        )
        self.assertTrue(wait_until(lambda: machine.terminal.grid[0][0].char == "t"))

        old_machine = machine
        self.run_main_form(page, app)
        self.assertTrue(page.active_tab.running)
        new_machine = page.active_tab.machine
        self.assertIsNot(new_machine, old_machine)
        self.assertNotIn("@app", old_machine.actors)

        # A form that evaluates/prints and returns finishes cleanly while
        # preserving console output.
        self.submit_run_form(page, app, "(1 println)")
        capture = page.active_tab.capture
        self.assertTrue(
            wait_until(lambda: "1\n" in capture.getvalue())
        )
        self.assertTrue(
            self.poll_until(page, app, lambda: not page.active_tab.running)
        )
        self.assertEqual(page.active_tab.status, "stopped")
        self.assertIn(("App stopped.", "error"), self.flashes)
        self.assertIn("1", page._console_lines())
        self.assertIsNone(page.active_tab.machine)
        self.assertNotIn("@app", new_machine.actors)

        # Stop failure flashes and drops the view reference without hanging.
        page.active_tab.machine = SimpleNamespace()
        page.active_tab.running = True
        page.active_tab.status = "running"
        page.active_tab.capture = io.StringIO()
        self.flashes.clear()
        with mock.patch(
            "modes.tui.pages.studio.stop_machine", return_value=False
        ):
            self.assertFalse(page._stop_app(app))
        self.assertIsNone(page.active_tab.machine)
        self.assertFalse(page.active_tab.running)
        self.assertIsNone(page.active_tab.capture)
        self.assertEqual(self.flashes[-1], ("App did not stop cleanly.", "error"))

    def test_invalid_forms_and_actor_exit_console_isolation(self):
        page, app, session = self.open_page("(5 'one def)\n")
        # Invalid syntax does not run and writes an error to console.
        self.submit_run_form(page, app, "(")
        self.assertFalse(page.active_tab.running)
        self.assertIsNone(page.active_tab.machine)
        self.assertEqual(self.flashes[-1][1], "error")
        self.assertTrue(
            "expected ')'" in page.active_tab.capture.getvalue()
        )

        # Non-link form does not run.
        self.flashes.clear()
        self.submit_run_form(page, app, "5")
        self.assertFalse(page.active_tab.running)
        self.assertIn(
            ("Run takes a link expression.", "error"), self.flashes
        )
        self.assertIn(
            "Run takes a link expression.",
            page.active_tab.capture.getvalue(),
        )

        # Document definition error flashes/appends and does not spawn.
        page, app, session = self.open_page("(1 'one def)\n")
        page.editor.input = ["((1 2 +) calc_sum def)"]
        self.flashes.clear()
        self.submit_run_form(page, app, "(1 println)")
        self.assertFalse(page.active_tab.running)
        self.assertIsNone(page.active_tab.machine)
        self.assertEqual(self.flashes[-1][1], "error")
        self.assertIn("Invalid definition form", page.active_tab.capture.getvalue())

        # Normal eval completion with no actors stops and reports App stopped.
        page, app, session = self.open_page("(1 'one def)\n")
        self.submit_run_form(page, app, "(1 println)")
        self.assertTrue(
            self.poll_until(
                page, app, lambda: not page.active_tab.running
            )
        )
        self.assertEqual(page.active_tab.status, "stopped")
        self.assertIn(("App stopped.", "error"), self.flashes)
        self.assertIn("1", page._console_lines())
        self.assertNotIn("@app", session.machine.actors)
        self.assertFalse(hasattr(page.active_tab, "result"))

    def test_arbitrary_extra_global_does_not_block_app_startup(self):
        special_name = "ti" + "ck_hz"
        source = (
            "(0 '" + special_name + " def)\n"
            + doc_for(LOOP_BODY)
        )
        page, app, session = self.open_page(source)
        self.run_main_form(page, app)
        self.assertTrue(page.active_tab.running)
        self.assertEqual(self.flashes, [])
        self.assertEqual(page.active_tab.env.data[special_name].value, 0)
        page._stop_app(app)

    def test_studio_poll_pumps_without_page_frame_timer(self):
        page, app, session = self.open_page(doc_for(LOOP_BODY))
        self.run_main_form(page, app)
        self.assertTrue(page.active_tab.running)
        self.assertFalse(page.poll(app, 100.0))
        page._stop_app(app)

    def test_pause_resume_terminal_resize_with_real_run(self):
        cli = {
            "tui_show_editor": True,
            "tui_show_terminal": True,
        }
        page, app, session = self.open_page(
            doc_for(LOOP_BODY), cli=cli, pane_cols=87, window_rows=30
        )
        self.run_main_form(page, app)
        self.assertTrue(page.active_tab.running)
        machine = page.active_tab.machine
        self.assertIsNotNone(machine)
        self.assertTrue(
            wait_until(lambda: machine.terminal.grid[0][0].char == "t")
        )
        initial = machine.terminal
        old_dims = (initial.rows, initial.cols)

        # Hidden terminal (toggling terminal off) pauses and keeps buffer.
        page.active_tab.focus_pane = "terminal"
        page.handle_key(app, "\x14")
        self.assertEqual(page.active_tab.visible_panes, ("editor",))
        page.poll(app, time.monotonic())
        self.assertIs(page.active_tab.machine.terminal, initial)
        self.assertEqual((initial.rows, initial.cols), old_dims)

        # Reveal with the same rect resumes without a resize.
        page.handle_key(app, "\x14")
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        page.poll(app, time.monotonic())
        self.assertIs(page.active_tab.machine.terminal, initial)
        self.assertEqual((initial.rows, initial.cols), old_dims)

        # A layout change resizes once to the new content rect.
        page.handle_key(app, "\x0c")
        self.assertEqual(page.active_tab.layout_preference, "cols")
        page.poll(app, time.monotonic())
        resized = page.active_tab.machine.terminal
        self.assertIsNot(resized, initial)
        self.assertEqual(
            (resized.rows, resized.cols),
            page._terminal_content_dims(),
        )
        msg = "R"
        self.assertTrue(
            wait_until(lambda: resized.grid[0][0].char == msg)
        )
        self.assertEqual(
            resized.grid[resized.rows - 1][resized.cols - 1].char, "G"
        )
        self.assertEqual(
            resized.grid[resized.rows - 1][resized.cols - 1].fg,
            (0, 255, 0),
        )
        # Old writes vanished from the new buffer.
        self.assertEqual(initial.grid[0][0].char, "t")
        initial.write("X", 10, 0)
        self.assertNotEqual(resized.grid[0][0].char, "t")
        page._stop_app(app)

    def test_terminal_render_styled_cells_and_sanitization(self):
        cli = {
            "tui_show_editor": True,
            "tui_show_terminal": True,
        }
        page, app, session = self.open_page(
            cli=cli, pane_cols=40, window_rows=20
        )
        buffer = TerminalBuffer(4, 40)
        buffer.write("AB", 0, 0)
        buffer.style(0, 0, (255, 0, 0), (0, 17, 34), True)
        buffer.write("\x1b\n\t\x7fX", 1, 0)
        buffer.write("YZ", 2, 0)
        page.active_tab.running = True
        page.active_tab.machine = SimpleNamespace(terminal=buffer)
        lines, _ = page.render_with_cursor()
        plain = visible_lines(lines)
        for line in lines:
            self.assertLessEqual(visible_width(line), 40)
        title_index = next(
            index for index, line in enumerate(plain) if "TERMINAL" in line
        )
        content = lines[title_index + 1 : title_index + 5]
        visible_content = [visible(line) for line in content]
        self.assertTrue(visible_content[0].startswith("AB"))
        self.assertIn("\x1b[38;2;255;0;0m", content[0])
        self.assertIn("\x1b[48;2;0;17;34m", content[0])
        self.assertIn("\x1b[1m", content[0])
        self.assertTrue(visible_content[1].startswith("    X"))
        self.assertIn("YZ", visible_content[2])
        self.assertNotIn("YZ", "\n".join(plain[:title_index]))

        page.active_tab.running = False
        page.active_tab.machine = None
        page.active_tab.capture = io.StringIO()
        page.active_tab.capture.write("console-line\n")
        lines, _ = page.render_with_cursor()
        plain = visible_lines(lines)
        self.assertFalse(any("AB" in line for line in plain))
        self.assertFalse(any("YZ" in line for line in plain))
        self.assertFalse(any("console-line" in line for line in plain))
        terminal = page._terminal_view(20, 4)
        self.assertTrue(
            all(not visible(line).strip() for line in terminal)
        )
        self.assertEqual(page._console_lines(), ["console-line"])
        self.assertFalse(hasattr(page.active_tab, "result"))

    def test_console_pane_captures_hidden_and_renders(self):
        source = doc_for(
            "(1 print 2 println println 3 print '@app receive drop)"
        )
        page, app, session = self.open_page(source)
        stdout_capture = io.StringIO()
        with contextlib.redirect_stdout(stdout_capture):
            self.run_main_form(page, app)
        self.assertTrue(page.active_tab.running)
        capture = page.active_tab.capture
        self.assertIsInstance(capture, io.StringIO)
        self.assertTrue(
            wait_until(lambda: capture.getvalue() == "12\n\n3")
        )
        self.assertEqual(stdout_capture.getvalue(), "")
        page.handle_key(app, "\x12")
        self.assertEqual(
            page.active_tab.visible_panes, ("editor", "terminal", "console")
        )
        self.assertIs(page.active_tab.capture, capture)
        lines = visible_lines(page.render_with_cursor()[0])
        joined = "\n".join(lines)
        self.assertIn("CONSOLE", joined)
        self.assertIn("12", joined)
        self.assertIn("3", joined)
        self.assertEqual(page._console_lines(), ["12", "", "3"])
        page._toggle_console(app)
        self.assertEqual(page.active_tab.visible_panes, ("editor", "terminal"))
        capture.write(" late\n")
        self.assertIn("3 late", capture.getvalue())
        page._toggle_console(app)
        joined = "\n".join(visible_lines(page.render_with_cursor()[0]))
        self.assertIn("3 late", joined)
        self.assertEqual(page._console_lines(), ["12", "", "3 late"])
        page.active_tab.focus_pane = "console"
        page.handle_vertical(app, "up")
        self.assertIs(page.handle_enter(app), True)
        # Long lines clip to the console pane width and tail stays visible.
        capture.write("Z" * 100 + "\n")
        page.active_tab.console_scroll = 0
        console_lines = page._console_view(20, 4)
        self.assertEqual(len(console_lines), 4)
        self.assertTrue(all(visible_width(line) <= 20 for line in console_lines))
        self.assertEqual(visible(console_lines[-1]).strip(), "Z" * 20)
        page._stop_app(app)
        self.assertIsNone(page.active_tab.capture)
        self.assertEqual(page._console_lines(), [])
        joined = "\n".join(visible_lines(page.render_with_cursor()[0]))
        self.assertNotIn("late", joined)

    def test_console_pane_renders_partial_line_and_tail(self):
        cli = {
            "tui_show_editor": True,
            "tui_show_terminal": True,
            "tui_show_console": True,
        }
        page, app, session = self.open_page(cli=cli)
        stream = io.StringIO()
        page.active_tab.capture = stream
        stream.write("old1\nold2\npartial")
        self.assertEqual(page._console_lines(), ["old1", "old2", "partial"])
        rendered = [visible(line) for line in page._console_view(40, 2)]
        self.assertEqual(len(rendered), 2)
        self.assertEqual(rendered[0].rstrip(), "old2")
        self.assertEqual(rendered[1].rstrip(), "partial")
        stream.write("\ncomplete\n")
        self.assertEqual(
            page._console_lines(), ["old1", "old2", "partial", "complete"]
        )
        page.active_tab.focus_pane = "console"
        page._sync_input_focus(app)
        lines, _ = page.render_with_cursor()
        self.assertIn("partial", "\n".join(visible_lines(lines)))

    def test_live_app_adapts_to_resize_and_keys(self):
        cli = {
            "tui_show_editor": True,
            "tui_show_terminal": True,
            "tui_show_console": True,
            "tui_layout": "rows",
        }
        page, app, session = self.open_page(
            doc_for(GLIDER_BODY), cli=cli
        )
        self.run_main_form(page, app)
        self.assertTrue(page.active_tab.running)
        self.assertIsNotNone(page.active_tab.machine)
        first = page.active_tab.machine.terminal
        self.assertTrue(
            wait_until(
                lambda: first.grid[first.rows - 1][first.cols - 1].char
                == "G"
            )
        )
        self.assertTrue(
            wait_until(
                lambda: first.grid[first.rows - 1][first.cols - 1].fg
                == (255, 0, 0)
            )
        )

        # Hide editor: terminal rect changes and one coalesced resize
        # arrives before the next key.
        page.active_tab.focus_pane = "terminal"
        page.handle_key(app, "\x05")
        self.assertEqual(page.active_tab.visible_panes, ("terminal", "console"))
        page.poll(app, time.monotonic())
        second = page.active_tab.machine.terminal
        self.assertIsNot(second, first)
        expected = page._terminal_content_dims()
        self.assertEqual((second.rows, second.cols), expected)
        self.assertTrue(
            wait_until(
                lambda: second.grid[0][0].char == "R"
                and second.grid[second.rows - 1][second.cols - 1].char
                == "G"
            )
        )
        self.assertEqual(
            second.grid[second.rows - 1][second.cols - 1].fg,
            (0, 255, 0),
        )
        self.assertEqual(first.grid[0][0].char, "0")

        # Layout cycle rows -> cols changes terminal dimensions again.
        page.handle_key(app, "\x0c")
        self.assertEqual(page.active_tab.layout_preference, "cols")
        page.poll(app, time.monotonic())
        third = page.active_tab.machine.terminal
        self.assertIsNot(third, second)
        self.assertEqual(
            (third.rows, third.cols), page._terminal_content_dims()
        )
        self.assertTrue(
            wait_until(
                lambda: third.grid[third.rows - 1][third.cols - 1].char
                == "G"
            )
        )

        # Keys forward to the app in order after resize.
        page.handle_key(app, "k")
        page.poll(app, time.monotonic())
        self.assertTrue(wait_until(lambda: third.grid[2][0].char == "K"))
        page._stop_app(app)


class RunFormTests(StudioAppsBase):
    def test_open_run_form_is_empty_cancels_and_empty_does_not_run(self):
        page, app, session = self.open_page("(1 'one def)\n")
        self.open_run_form(page, app)
        plain = visible_lines(page.render_with_cursor()[0])
        self.assertIn("Enter eval expression ...", "\n".join(plain))
        self.assertIn("Run", page.hint(app))
        self.assertEqual(page._run_form, "")
        self.type_run_form(page, app, "(1")
        self.assertEqual(page._run_form, "(1")
        self.assertTrue(page.handle_escape(app))
        self.assertIsNone(page.overlay)
        self.assertEqual(page._run_form, "")
        self.open_run_form(page, app)
        self.assertEqual(page._run_form, "")
        self.assertIn(
            "Enter eval expression ...",
            "\n".join(visible_lines(page.render_with_cursor()[0])),
        )
        self.assertTrue(page.handle_enter(app))
        self.assertIsNone(page.overlay)
        self.assertFalse(page.active_tab.running)
        self.assertIsNone(page.active_tab.machine)
        self.assertIn(("Enter a form to run.", "error"), self.flashes)
        self.assertIn("Enter a form to run.", page._console_lines())
        self.assertNotIn("@app", session.machine.actors)

    def test_main_presence_does_not_auto_run_and_form_without_main_prints(self):
        page, app, session = self.open_page(doc_for("(999 println)"))
        self.assertFalse(page.active_tab.running)
        self.assertIsNone(page.active_tab.capture)
        self.assertNotIn("@app", session.machine.actors)
        self.submit_run_form(page, app, "(7 println)")
        capture = page.active_tab.capture
        self.assertTrue(wait_until(lambda: "7\n" in capture.getvalue()))
        self.assertTrue(
            self.poll_until(page, app, lambda: not page.active_tab.running)
        )
        self.assertEqual(page.active_tab.status, "stopped")
        self.assertIn(("App stopped.", "error"), self.flashes)
        self.assertEqual(page._console_lines(), ["7"])
        self.assertNotIn("999", capture.getvalue())
        self.assertNotIn("@app", session.machine.actors)

        inline, inline_app, inline_session = self.open_page(
            "('(n) '(n 1 +) closure 'inc def)\n"
        )
        self.submit_run_form(inline, inline_app, "(41 inc apply println)")
        self.assertTrue(
            self.poll_until(
                inline,
                inline_app,
                lambda: "42\n" in inline.active_tab.capture.getvalue(),
            )
        )
        self.assertEqual(inline._console_lines(), ["42"])
        self.assertNotIn("main", inline_session.channel("studio").data)

    def test_plain_form_returns_and_form_spawns_actor_and_keeps_running(self):
        page, app, session = self.open_page(doc_for(LOOP_BODY))
        self.run_main_form(page, app)
        self.assertTrue(
            wait_until(lambda: not page.active_tab.worker.is_alive())
        )
        self.assertTrue(page.active_tab.running)
        self.assertIn("@app", page.active_tab.machine.actors)
        machine = page.active_tab.machine
        self.assertTrue(
            wait_until(lambda: machine.terminal.grid[0][0].char == "t")
        )
        self.assertFalse(page.poll(app, time.monotonic()))
        self.assertTrue(page.active_tab.running)
        page.active_tab.focus_pane = "terminal"
        page.handle_key(app, "k")
        page.poll(app, time.monotonic())
        self.assertTrue(
            wait_until(lambda: machine.terminal.grid[2][0].char == "K")
        )
        page._stop_app(app)

    def test_form_can_apply_closure_that_spawns_its_own_actor(self):
        source = (
            "('(n) '(\n"
            "  '(\n"
            "    0 0 \"X\" terminal.write\n"
            "    '@app receive drop\n"
            "  )\n"
            "  '@app spawn drop\n"
            ") closure 'start def)\n"
        )
        page, app, session = self.open_page(
            source,
            cli={"tui_show_editor": True, "tui_show_terminal": True},
        )
        self.submit_run_form(page, app, "(1 start)")
        machine = page.active_tab.machine
        self.assertTrue(
            wait_until(
                lambda: machine.terminal.grid[0][0].char == "X"
            )
        )
        self.assertTrue(
            wait_until(lambda: "@app" in machine.actors)
        )
        self.assertTrue(page.active_tab.running)
        page._stop_app(app)


class StudioTabWorkspaceTests(StudioAppsBase):
    def app_source(self, marker, printed):
        body = LOOP_BODY.replace('"title"', f'"{marker}"')
        return doc_for(f"({printed} println\n" + body[1:])

    def start_two_runs(self, cli=None):
        if cli is None:
            cli = {
                "tui_show_editor": True,
                "tui_show_terminal": True,
                "tui_show_console": True,
                "tui_layout": "rows",
            }
        source_one = self.app_source("ONE", 111)
        source_two = self.app_source("TWO", 222)
        page, app, session = self.open_page(source_one, cli=cli)
        self.write_doc(source_two, "two.aex")
        tab0 = page.active_tab
        self.run_main_form(page, app)
        self.assertTrue(tab0.running)
        m0 = tab0.machine
        c0 = tab0.capture
        self.assertTrue(
            wait_until(lambda: m0.terminal.grid[0][0].char == "O")
        )
        self.assertTrue(wait_until(lambda: "111\n" in c0.getvalue()))
        self.assertTrue(page.open_document(app, "two.aex"))
        tab1 = page.active_tab
        self.assertEqual(len(page.tabs), 2)
        self.assertTrue(tab0.running)
        self.run_main_form(page, app)
        self.assertTrue(tab1.running)
        m1 = tab1.machine
        c1 = tab1.capture
        self.assertTrue(
            wait_until(lambda: m1.terminal.grid[0][0].char == "T")
        )
        self.assertTrue(wait_until(lambda: "222\n" in c1.getvalue()))
        return page, app, session, tab0, tab1, m0, m1, c0, c1

    def test_two_tabs_keep_independent_docs_layouts_focus_and_rects(self):
        page, app, session = self.open_page("(1 'one def)\n")
        tab0 = page.active_tab
        self.write_doc("(2 'two def)\n", "other.aex")
        self.assertTrue(page.open_document(app, "other"))
        tab1 = page.active_tab
        self.assertIsNot(tab0, tab1)
        self.assertEqual(len(page.tabs), 2)
        self.assertEqual(tab0.editor.text(), "(1 'one def)\n")
        self.assertEqual(tab1.editor.text(), "(2 'two def)\n")

        page.editor.handle_input("x")
        self.assertTrue(tab1.dirty)
        self.assertFalse(tab0.dirty)
        self.assertEqual(page.tab_labels(), ["base.aex", "other.aex*", "+"])

        page._toggle_terminal(app)
        page._toggle_console(app)
        page._cycle_layout(app)
        self.assertEqual(
            tab1.visible_panes, ("editor", "terminal", "console")
        )
        self.assertEqual(tab1.layout_preference, "cols")
        page._set_focus(app, "console")
        self.assertEqual(tab1.focus_pane, "console")
        self.assertEqual(tab0.visible_panes, ("editor",))
        self.assertEqual(tab0.layout_preference, "rows")
        self.assertEqual(tab0.focus_pane, "editor")

        page.cycle_buffer(app)
        self.assertIs(page.active_tab, tab0)
        self.assertEqual(page.editor.text(), "(1 'one def)\n")
        self.assertEqual(page.active_tab.visible_panes, ("editor",))
        self.assertEqual(set(page.rects), {"editor"})
        self.assertEqual(page.hint(app), EDITOR_HINT)

        page._toggle_terminal(app)
        self.assertEqual(tab0.visible_panes, ("editor", "terminal"))
        self.assertEqual(
            tab1.visible_panes, ("editor", "terminal", "console")
        )
        self.assertEqual(set(page.rects), {"editor", "terminal"})

        page.cycle_buffer(app)
        self.assertIs(page.active_tab, tab1)
        self.assertEqual(tab1.focus_pane, "console")
        self.assertEqual(tab1.layout_preference, "cols")
        self.assertEqual(page.editor.text(), "x(2 'two def)\n")
        self.assertEqual(
            set(page.rects), {"editor", "terminal", "console"}
        )
        self.assertEqual(page.hint(app), CONSOLE_HINT)

    def test_two_tabs_keep_independent_runs_console_terminal_and_resize(self):
        (
            page,
            app,
            session,
            tab0,
            tab1,
            m0,
            m1,
            c0,
            c1,
        ) = self.start_two_runs()
        initial0 = (m0.terminal.rows, m0.terminal.cols)
        initial1 = (m1.terminal.rows, m1.terminal.cols)
        self.assertEqual(tab0.last_delivered_rect, initial0)
        self.assertEqual(tab1.last_delivered_rect, initial1)

        # Queue a key on tab0 but do not poll it before switching away.
        page.cycle_buffer(app)
        self.assertIs(page.active_tab, tab0)
        page.handle_key(app, "k")
        self.assertEqual(tab0.pending_keys, ["k"])
        self.assertEqual(tab1.pending_keys, [])

        # Change tab1's layout, but leave it unpolled before switching.
        page.cycle_buffer(app)
        self.assertIs(page.active_tab, tab1)
        page._toggle_editor(app)
        page._cycle_layout(app)
        self.assertEqual(tab1.visible_panes, ("terminal", "console"))
        self.assertEqual(tab1.layout_preference, "cols")
        self.assertEqual(tab0.visible_panes, ("editor", "terminal", "console"))
        self.assertEqual(tab0.layout_preference, "rows")

        # Switching back to tab0 pumps only tab0. Tab1's pending resize and
        # tab0's queued key have not leaked across tabs.
        page.cycle_buffer(app)
        self.assertIs(page.active_tab, tab0)
        self.assertIs(tab0.machine, m0)
        self.assertIs(tab0.capture, c0)
        self.assertIs(page.active_tab.machine, m0)
        self.assertIs(page.active_tab.capture, c0)
        joined0 = "\n".join(visible_lines(page.render_with_cursor()[0]))
        self.assertIn("ONE", joined0)
        self.assertIn("111", joined0)
        self.assertNotIn("TWO", joined0)
        self.assertNotIn("222", joined0)
        self.assertEqual((m1.terminal.rows, m1.terminal.cols), initial1)
        self.assertEqual(tab1.last_delivered_rect, initial1)
        page.poll(app, time.monotonic())
        self.assertTrue(tab0.running)
        self.assertTrue(tab1.running)
        self.assertEqual(tab0.pending_keys, [])
        self.assertTrue(wait_until(lambda: m0.terminal.grid[2][0].char == "K"))
        self.assertEqual((m1.terminal.rows, m1.terminal.cols), initial1)
        self.assertEqual(tab1.last_delivered_rect, initial1)

        # Change tab0's layout and leave it unpolled while tab1 runs.
        page._toggle_editor(app)
        page._cycle_layout(app)
        self.assertEqual(tab0.visible_panes, ("terminal", "console"))
        self.assertEqual(tab0.layout_preference, "cols")
        tab0_delivered = tab0.last_delivered_rect
        tab0_terminal = m0.terminal
        page.cycle_buffer(app)
        self.assertIs(page.active_tab, tab1)
        self.assertIs(tab1.machine, m1)
        self.assertIs(tab1.capture, c1)
        self.assertEqual((m0.terminal.rows, m0.terminal.cols), initial0)
        self.assertIs(m0.terminal, tab0_terminal)
        self.assertEqual(tab0.last_delivered_rect, tab0_delivered)
        page.poll(app, time.monotonic())
        new_dims1 = content_rect(page._partition()["terminal"])
        self.assertEqual(
            (m1.terminal.rows, m1.terminal.cols), new_dims1
        )
        self.assertEqual(tab1.last_delivered_rect, new_dims1)
        self.assertTrue(wait_until(lambda: m1.terminal.grid[0][0].char == "R"))
        self.assertIs(m0.terminal, tab0_terminal)
        self.assertEqual(tab0.last_delivered_rect, tab0_delivered)
        joined1 = "\n".join(visible_lines(page.render_with_cursor()[0]))
        self.assertIn("R", joined1)
        self.assertIn("222", joined1)
        self.assertNotIn("ONE", joined1)
        self.assertNotIn("111", joined1)

        # Switching back to tab0 coalesces its resize against its own last
        # delivered rect and keeps its console output.
        page.cycle_buffer(app)
        self.assertIs(page.active_tab, tab0)
        page.poll(app, time.monotonic())
        new_dims0 = content_rect(page._partition()["terminal"])
        self.assertEqual(
            (m0.terminal.rows, m0.terminal.cols), new_dims0
        )
        self.assertEqual(tab0.last_delivered_rect, new_dims0)
        self.assertTrue(wait_until(lambda: m0.terminal.grid[0][0].char == "R"))
        joined0 = "\n".join(visible_lines(page.render_with_cursor()[0]))
        self.assertIn("R", joined0)
        self.assertIn("111", joined0)
        self.assertNotIn("TWO", joined0)
        self.assertNotIn("222", joined0)
        self.assertIn("@app", m0.actors)
        self.assertIn("@app", m1.actors)

        # Leaving Studio stops every tab run, clears its transient capture,
        # and keeps tab state for re-entry.
        page.on_leave(app)
        for tab, machine in ((tab0, m0), (tab1, m1)):
            self.assertFalse(tab.running)
            self.assertIsNone(tab.machine)
            self.assertIsNone(tab.capture)
            self.assertFalse(hasattr(tab, "result"))
            self.assertNotIn("@app", machine.actors)
        self.assertEqual(page.tabs, [tab0, tab1])
        self.assertEqual(tab0.visible_panes, ("terminal", "console"))
        self.assertEqual(tab0.layout_preference, "cols")
        self.assertEqual(tab1.visible_panes, ("terminal", "console"))
        self.assertEqual(tab1.layout_preference, "cols")
        page.on_enter(app)
        self.assertEqual(page.tabs, [tab0, tab1])
        self.assertIs(page.active_tab, tab0)
        self.assertEqual(tab0.visible_panes, ("terminal", "console"))
        self.assertEqual(tab0.layout_preference, "cols")
        self.assertEqual(tab1.visible_panes, ("terminal", "console"))
        self.assertEqual(tab1.layout_preference, "cols")

    def test_rerun_stops_only_the_active_tab_run(self):
        (
            page,
            app,
            session,
            tab0,
            tab1,
            m0,
            m1,
            c0,
            c1,
        ) = self.start_two_runs()
        page.cycle_buffer(app)
        self.assertIs(page.active_tab, tab0)
        page.editor.input = [self.app_source("NEW", 333)]
        self.run_main_form(page, app)
        self.assertTrue(tab0.running)
        self.assertIsNot(tab0.machine, m0)
        self.assertNotIn("@app", m0.actors)
        self.assertTrue(tab1.running)
        self.assertIs(tab1.machine, m1)
        self.assertIn("@app", m1.actors)
        self.assertIs(tab1.capture, c1)
        self.assertTrue(wait_until(lambda: "222\n" in c1.getvalue()))
        page.on_leave(app)

    def test_close_tab_stops_only_its_run_and_preserves_other_output(self):
        (
            page,
            app,
            session,
            tab0,
            tab1,
            m0,
            m1,
            c0,
            c1,
        ) = self.start_two_runs()
        self.assertIs(page.active_tab, tab1)
        page.close_buffer(app)
        self.assertEqual(page.tabs, [tab0])
        self.assertIs(page.active_tab, tab0)
        self.assertFalse(tab1.running)
        self.assertIsNone(tab1.machine)
        self.assertIsNone(tab1.capture)
        self.assertNotIn("@app", m1.actors)
        self.assertTrue(tab0.running)
        self.assertIs(tab0.machine, m0)
        self.assertIs(tab0.capture, c0)
        self.assertIn("@app", m0.actors)
        joined = "\n".join(visible_lines(page.render_with_cursor()[0]))
        self.assertIn("ONE", joined)
        self.assertIn("111", joined)
        self.assertNotIn("TWO", joined)
        self.assertNotIn("222", joined)
        page.on_leave(app)
        self.assertNotIn("@app", m0.actors)


if __name__ == "__main__":
    unittest.main()
