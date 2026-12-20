import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from astreum.expression import str_
from modes.tui.frame import visible_width
from modes.tui.pages.environments import (
    EnvRow,
    EnvironmentsPage,
    scan_env_rows,
)
from modes.tui.styles import STYLES
from utils.session import create_session

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def visible(text):
    return ANSI_RE.sub("", text)


def flash_recorder():
    records = []

    def flash(text, level="info"):
        records.append((text, level))

    return records, flash


class EnvironmentsPageTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        self.flashes, self.flash = flash_recorder()
        self.write_settings({"theme": "paper"})

    def write_settings(self, data):
        (self.data_dir / "settings.json").write_text(
            json.dumps(data), encoding="utf-8"
        )

    def write_env(self, name, content=""):
        envs = self.data_dir / "envs"
        envs.mkdir(parents=True, exist_ok=True)
        path = envs / name
        path.write_text(content, encoding="utf-8")
        return path

    def make_session(self, **kwargs):
        return create_session(
            self.data_dir,
            {"cli": {}, "node": {}},
            node=None,
            **kwargs,
        )

    def make_app(self, session, pane_cols=87):
        return SimpleNamespace(
            data_dir=self.data_dir,
            pane_cols=pane_cols,
            session=session,
            configs={"cli": {}},
            pages={},
            flash=self.flash,
            input_focus=False,
        )

    def make_page(self, app):
        page = EnvironmentsPage()
        page.load_elements(app=app)
        return page


class ScanEnvRowsTests(EnvironmentsPageTestBase):
    def test_scan_env_rows_sorted_with_hashes_and_base_flag(self):
        session = self.make_session()
        self.write_env("a.aex", "")
        self.write_env("b.aex", "(1 'one def)\n(2 'two def)\n")
        rows = scan_env_rows(self.data_dir, session)
        self.assertEqual([row.name for row in rows], ["a.aex", "b.aex", "base.aex"])
        self.assertEqual(rows[0].def_count, 0)
        self.assertEqual(rows[1].def_count, 2)
        b_text = (self.data_dir / "envs" / "b.aex").read_text(encoding="utf-8")
        self.assertEqual(rows[1].doc_hash, str_(b_text).hash())
        self.assertFalse(rows[0].is_base)
        self.assertFalse(rows[1].is_base)
        self.assertTrue(rows[2].is_base)

    def test_scan_appends_external_base_after_env_files(self):
        other_tmp = tempfile.TemporaryDirectory()
        self.addCleanup(other_tmp.cleanup)
        external = Path(other_tmp.name) / "aaa.aex"
        external.write_text("(5 'five def)\n", encoding="utf-8")
        session = self.make_session(env_value=str(external))
        self.write_env("a.aex", "")
        self.write_env("b.aex", "(1 'one def)\n")
        rows = scan_env_rows(self.data_dir, session)
        self.assertEqual(
            [row.name for row in rows], ["a.aex", "b.aex", "aaa.aex"]
        )
        self.assertEqual([row.is_base for row in rows], [False, False, True])
        self.assertEqual(rows[-1].path, external.resolve())

    def test_scan_unreadable_parse_error_keeps_doc_hash(self):
        session = self.make_session()
        bad = self.write_env("bad.aex", "(1 'x def)\n(2 'x def)\n")
        rows = scan_env_rows(self.data_dir, session)
        bad_row = next(row for row in rows if row.name == "bad.aex")
        self.assertIsNone(bad_row.def_count)
        self.assertIsNotNone(bad_row.error)
        self.assertEqual(
            bad_row.doc_hash,
            str_(bad.read_text(encoding="utf-8")).hash(),
        )


class EnvironmentsPageTests(EnvironmentsPageTestBase):
    def test_header_form_and_cursor(self):
        session = self.make_session()
        app = self.make_app(session)
        page = self.make_page(app)
        self.assertEqual(page.elements[0].label, "New environment")
        self.assertEqual(page.elements[1].label, "Create")
        lines, _ = page.render_with_cursor()
        env_hex = session.env_hash().hex()[:8]
        self.assertIn("ENVIRONMENTS", visible(lines[0]))
        self.assertIn("base base.aex", visible(lines[0]))
        self.assertIn(f"env 0x{env_hex}", visible(lines[0]))
        form_plain = visible(lines[2])
        self.assertIn("NEW ENV  name…", form_plain)
        self.assertIn("[ Create ]", form_plain)
        page.elements[0].input = ["myenv"]
        page.elements[0].input_index = (0, 2)
        lines, cursor = page.render_with_cursor(cursor_active=True)
        self.assertEqual(cursor, (2, 11 + 2))

    def test_rows_render_fields_base_badge_and_selection_strip(self):
        session = self.make_session()
        other = self.write_env("other.aex", "(1 'one def)\n(2 'two def)\n")
        app = self.make_app(session)
        page = self.make_page(app)
        lines, _ = page.render_with_cursor()
        other_text = other.read_text(encoding="utf-8")
        other_line = next(
            line for line in lines if "other.aex" in visible(line)
        )
        other_plain = visible(other_line)
        self.assertIn("other.aex", other_plain)
        self.assertIn("2 defs", other_plain)
        self.assertIn("doc 0x" + str_(other_text).hash().hex()[:8], other_plain)
        self.assertIn("envs/other.aex", other_plain)
        self.assertNotIn(STYLES.selection, other_line)
        base_line = next(line for line in lines if "BASE" in visible(line))
        self.assertIn("BASE", visible(base_line))
        self.assertIn(STYLES.selection_bold, base_line)
        page.index = 2
        lines, _ = page.render_with_cursor()
        focused_base = next(
            line for line in lines if "BASE" in visible(line)
        )
        self.assertIn(STYLES.selection, focused_base)
        self.assertEqual(len(page.element_spans), len(page.elements))
        self.assertEqual(page.element_spans[0], (2, 2))
        self.assertEqual(page.element_spans[1], (2, 2))

    def test_narrow_pane_drops_optional_columns(self):
        session = self.make_session()
        self.write_env("other.aex", "(1 'one def)\n(2 'two def)\n")
        app = self.make_app(session, pane_cols=24)
        page = self.make_page(app)
        lines, _ = page.render_with_cursor()
        for line in lines:
            self.assertLessEqual(visible_width(line), 24)
        other_line = next(line for line in lines if "other.aex" in visible(line))
        plain = visible(other_line)
        self.assertIn("other.aex", plain)
        self.assertIn("2 defs", plain)
        self.assertNotIn("doc 0x", plain)
        self.assertNotIn("envs/other.aex", plain)

    def test_empty_list_shows_message(self):
        session = SimpleNamespace(
            base_path=None,
            base_name="inline",
            env_hash=lambda: bytes(32),
            channel_names=lambda: (),
        )
        app = self.make_app(session)
        page = self.make_page(app)
        lines, _ = page.render_with_cursor()
        message_lines = [
            line for line in lines if "No environments yet." in visible(line)
        ]
        self.assertEqual(len(message_lines), 1)
        self.assertIn(STYLES.muted, message_lines[0])

    def test_enter_on_row_opens_environment_page(self):
        session = self.make_session()
        other = self.write_env("other.aex", "")
        app = self.make_app(session)
        opened = []
        navigated = []

        class FakeEnvironment:
            def open_doc(self, app, path):
                opened.append((app, path))

        def go_to(view, previous=None):
            navigated.append((view, previous))

        app.pages = {"environment": FakeEnvironment()}
        app.go_to = go_to
        page = self.make_page(app)
        row_element = next(
            element
            for element in page.elements[2:]
            if element.label == "other.aex"
        )
        row_element.action(app=app)
        self.assertEqual(len(opened), 1)
        self.assertIs(opened[0][0], app)
        self.assertEqual(opened[0][1], other.resolve())
        self.assertEqual(navigated, [("environment", "environments")])

    def test_b_writes_relative_base_env_setting_and_flashes(self):
        session = self.make_session()
        self.write_env("other.aex", "(1 'one def)\n")
        app = self.make_app(session)
        page = self.make_page(app)
        row_index = next(
            index
            for index, row in enumerate(page._rows)
            if row.name == "other.aex"
        )
        page.index = 2 + row_index
        page.handle_key(app, "B")
        data = json.loads(
            (self.data_dir / "settings.json").read_text(encoding="utf-8")
        )
        self.assertEqual(data["cli"]["base_env"], "envs/other.aex")
        self.assertEqual(data["theme"], "paper")
        self.assertEqual(app.configs["cli"]["base_env"], "envs/other.aex")
        self.assertEqual(
            self.flashes,
            [("Base env set to 'other.aex'. Restart to apply.", "success")],
        )
        self.assertEqual(session.base_path, (self.data_dir / "envs" / "base.aex").resolve())
        self.assertEqual(
            [row.is_base for row in page._rows],
            [True, False],
        )

    def test_b_on_active_base_flashes_info_and_writes_nothing(self):
        session = self.make_session()
        app = self.make_app(session)
        page = self.make_page(app)
        settings_path = self.data_dir / "settings.json"
        before = settings_path.read_text(encoding="utf-8")
        page.index = 2
        page.handle_key(app, "B")
        self.assertEqual(
            self.flashes, [("Already the base environment.", "info")]
        )
        self.assertEqual(settings_path.read_text(encoding="utf-8"), before)

    def test_b_write_failure_flashes_error(self):
        session = self.make_session()
        self.write_env("b.aex", "")
        app = self.make_app(session)
        page = self.make_page(app)
        page.index = 2
        with mock.patch(
            "modes.tui.pages.environments.update_cli_settings",
            side_effect=OSError("denied"),
        ):
            page.handle_key(app, "B")
        self.assertEqual(len(self.flashes), 1)
        self.assertTrue(self.flashes[0][0].startswith("Failed to update settings: "))
        self.assertEqual(self.flashes[0][1], "error")
        self.assertNotIn("base_env", app.configs["cli"])

    def test_create_writes_empty_slug_file_clears_input_selects_row_and_flashes(self):
        session = self.make_session()
        app = self.make_app(session)
        page = self.make_page(app)
        page.elements[0].input = ["My Env!"]
        page.elements[1].action(app=app)
        target = self.data_dir / "envs" / "My_Env.aex"
        self.assertTrue(target.exists())
        self.assertEqual(target.read_text(encoding="utf-8"), "")
        self.assertEqual(page.elements[0].input, [""])
        self.assertEqual(page.elements[0].input_index, (0, 0))
        target_row = next(
            index
            for index, row in enumerate(page._rows)
            if row.name == "My_Env.aex"
        )
        self.assertEqual(page.index, 2 + target_row)
        self.assertEqual(
            self.flashes,
            [("Environment 'My_Env.aex' created.", "success")],
        )

    def test_create_validation_duplicate_and_write_failure(self):
        session = self.make_session()
        app = self.make_app(session)
        page = self.make_page(app)
        page.elements[0].input = ["   "]
        page.elements[1].action(app=app)
        self.assertEqual(
            self.flashes, [("Enter an environment name.", "error")]
        )
        self.flashes.clear()

        self.write_env("foo.aex", "(1 'one def)\n")
        page.elements[0].input = ["foo"]
        page.elements[1].action(app=app)
        self.assertEqual(
            self.flashes,
            [("Environment 'foo.aex' already exists.", "error")],
        )
        self.flashes.clear()

        before_rows = list(page._rows)
        before_elements = list(page.elements)
        page.elements[0].input = ["newenv"]
        with mock.patch.object(Path, "write_text", side_effect=OSError("disk")):
            page.elements[1].action(app=app)
        self.assertEqual(len(self.flashes), 1)
        self.assertTrue(
            self.flashes[0][0].startswith("Failed to create environment: ")
        )
        self.assertEqual(self.flashes[0][1], "error")
        self.assertEqual(page.elements[0].input, ["newenv"])
        self.assertEqual(page._rows, before_rows)
        self.assertEqual(page.elements, before_elements)

    def test_on_enter_refreshes_rows(self):
        session = self.make_session()
        app = self.make_app(session)
        page = self.make_page(app)
        self.assertNotIn("late.aex", [el.label for el in page.elements])
        self.write_env("late.aex", "(3 'three def)\n")
        page.on_enter(app)
        self.assertIn("late.aex", [el.label for el in page.elements])
        self.assertIn("late.aex", [row.name for row in page._rows])

    def test_hints_and_navigation_clamp(self):
        session = self.make_session()
        self.write_env("other.aex", "")
        app = self.make_app(session)
        page = self.make_page(app)
        app.input_focus = True
        self.assertEqual(
            page.hint(app), "[TAB] Focus  [ESC] Done"
        )
        app.input_focus = False
        page.index = 1
        self.assertEqual(
            page.hint(app), "[ENTER] Create  [TAB] Focus"
        )
        page.index = 2
        self.assertEqual(
            page.hint(app),
            "[ENTER] Open  [B] Use as base  [TAB] Focus",
        )
        page.index = 0
        page._step(-1)
        self.assertEqual(page.index, 0)
        page.index = len(page.elements) - 1
        page._step(1)
        self.assertEqual(page.index, len(page.elements) - 1)
        settings_path = self.data_dir / "settings.json"
        before = settings_path.read_text(encoding="utf-8")
        page.index = 0
        page.handle_key(app, "B")
        page.index = 1
        page.handle_key(app, "B")
        self.assertEqual(self.flashes, [])
        self.assertEqual(settings_path.read_text(encoding="utf-8"), before)


if __name__ == "__main__":
    unittest.main()
