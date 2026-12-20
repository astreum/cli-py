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

from astreum.expression import int_, str_
from modes.tui.envview import display_path, preview_text, short_hex
from modes.tui.frame import visible_width
from modes.tui.pages.environment import EnvironmentPage
from modes.tui.styles import STYLES
from utils.session import SessionError, create_session

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def visible(text):
    return ANSI_RE.sub("", text)


def flash_recorder():
    records = []

    def flash(text, level="info"):
        records.append((text, level))

    return records, flash


class EnvironmentPageTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        self.flashes, flash = flash_recorder()
        self.flash = flash

    def write_env(self, name="base.aex", content=""):
        envs = self.data_dir / "envs"
        envs.mkdir(parents=True, exist_ok=True)
        path = envs / name
        path.write_text(content, encoding="utf-8")
        return path

    def make_session(self, content="", **kwargs):
        if content:
            self.write_env("base.aex", content)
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
            flash=self.flash,
            configs={"cli": {}},
            pages={},
        )

    def open_live(self, session, content="", register_terminal=True):
        if register_terminal:
            session.channel("terminal")
        path = self.write_env("base.aex", content) if content else session.base_path
        app = self.make_app(session)
        page = EnvironmentPage()
        page.open_doc(app, path)
        page.load_elements(app=app)
        return page, app


class EnvViewHelperTests(unittest.TestCase):
    def test_envview_helpers(self):
        value = bytes.fromhex("9f3c2a8e" + "00" * 28)
        self.assertEqual(short_hex(value), "0x9f3c2a8e")
        data_dir = Path(tempfile.gettempdir()) / "astreum-envview-test"
        self.assertEqual(
            display_path(data_dir / "envs" / "base.aex", data_dir),
            "envs/base.aex",
        )
        outside = Path(tempfile.gettempdir()) / "outside.aex"
        self.assertEqual(display_path(outside, data_dir), str(outside.resolve()))
        self.assertEqual(preview_text(str_("a\n b")), '"a b"')


class EnvironmentPageTests(EnvironmentPageTestBase):
    def test_open_doc_on_base_is_live(self):
        session = self.make_session("(1 'one def)\n")
        page, app = self.open_live(session)
        lines, _ = page.render_with_cursor()
        env_hex = session.env_hash().hex()[:8]
        self.assertIn("ENVIRONMENT  base.aex", visible(lines[0]))
        self.assertIn(f"env 0x{env_hex}", visible(lines[0]))
        self.assertIn("envs/base.aex · live base", visible(lines[1]))
        joined = "\n".join(visible(line) for line in lines)
        self.assertIn("Base 1", joined)
        self.assertIn("Terminal 0", joined)

    def test_open_doc_resets_tab_and_selection(self):
        session = self.make_session("(1 'one def)\n")
        page, app = self.open_live(session)
        self.assertTrue(page.handle_horizontal("right"))
        self.assertEqual(page._active_tab, 1)
        page.index = 1
        other = self.write_env("other.aex", "(2 'two def)\n")
        page.open_doc(app, other)
        self.assertEqual(page._active_tab, 0)
        self.assertEqual(page.index, 0)

    def test_preview_other_doc_header_order_and_details(self):
        session = self.make_session("(1 'one def)\n")
        app = self.make_app(session)
        other = self.write_env("other.aex", "(2 'two def)\n(1 'one def)\n")
        page = EnvironmentPage()
        page.open_doc(app, other)
        page.load_elements(app=app)
        self.assertEqual([el.label for el in page.elements], ["two", "one"])
        lines, _ = page.render_with_cursor()
        doc_hash = str_(other.read_text(encoding="utf-8")).hash()
        self.assertIn("doc 0x" + doc_hash.hex()[:8], visible(lines[0]))
        self.assertIn("preview — not the active base", visible(lines[1]))
        joined = "\n".join(visible(line) for line in lines)
        self.assertNotIn("Base 1", joined)
        self.assertLess(joined.index("two"), joined.index("one"))
        page.index = 0
        detail_lines, _ = page.render_with_cursor()
        detail_plain = "\n".join(visible(line) for line in detail_lines)
        self.assertIn("form", detail_plain)
        self.assertIn("(2 (' two) def)", detail_plain)

    def test_preview_parse_error_renders_error_and_no_rows(self):
        session = self.make_session("(1 'one def)\n")
        app = self.make_app(session)
        bad = self.write_env("bad.aex", "(1 'x def)\n(2 'x def)\n")
        page = EnvironmentPage()
        page.open_doc(app, bad)
        self.assertEqual(page.elements, [])
        lines, _ = page.render_with_cursor()
        self.assertEqual(page.element_spans, [])
        error_lines = [
            line for line in lines if "Duplicate definition 'x'" in visible(line)
        ]
        self.assertEqual(len(error_lines), 1)
        self.assertIn(STYLES.error, error_lines[0])

    def test_non_file_backed_base_forces_preview(self):
        session = create_session(
            self.data_dir,
            {"cli": {}, "node": {}},
            node=None,
            env_value="(1 'one def)",
        )
        path = self.write_env("base.aex", "(1 'one def)\n")
        app = self.make_app(session)
        page = EnvironmentPage()
        page.open_doc(app, path)
        self.assertFalse(page._live)
        lines, _ = page.render_with_cursor()
        self.assertIn("preview — not the active base", visible(lines[1]))
        doc_hash = str_(path.read_text(encoding="utf-8")).hash()
        self.assertIn("doc 0x" + doc_hash.hex()[:8], visible(lines[0]))

    def test_tabs_use_registered_channels_in_order_and_live_counts(self):
        session = self.make_session("(1 'one def)\n")
        session.channel("terminal")
        session.evaluate("terminal", "(2 'x def)")
        session.channel("studio")
        app = self.make_app(session)
        page = EnvironmentPage()
        page.open_doc(app, session.base_path)
        page.load_elements(app=app)
        lines, _ = page.render_with_cursor()
        joined = "\n".join(visible(line) for line in lines)
        self.assertLess(joined.index("Base 1"), joined.index("Terminal 1"))
        self.assertLess(joined.index("Terminal 1"), joined.index("Studio 0"))

    def test_horizontal_switches_tabs_only_on_tab_control_and_resets_selection(self):
        session = self.make_session("(1 'one def)\n")
        page, app = self.open_live(session)
        page.index = 1
        self.assertFalse(page.handle_horizontal("right"))
        self.assertEqual(page._active_tab, 0)
        self.assertEqual(page.index, 1)
        page.index = 0
        self.assertTrue(page.handle_horizontal("right"))
        self.assertEqual(page._active_tab, 1)
        self.assertEqual(page.index, 0)
        self.assertTrue(page.handle_horizontal("left"))
        self.assertEqual(page._active_tab, 0)
        self.assertEqual(page.index, 0)
        self.assertTrue(page.handle_horizontal("right"))
        self.assertEqual(page._active_tab, 1)
        page.elements[0].action(app=app)
        self.assertEqual(page._active_tab, 0)
        self.assertEqual(page.index, 0)
        self.assertTrue(page.handle_horizontal("left"))
        self.assertEqual(page._active_tab, 0)
        self.assertEqual(page.index, 0)

    def test_base_tab_sorted_without_shadow_tags_or_source(self):
        session = self.make_session("(2 'b def)\n(1 'a def)\n")
        page, app = self.open_live(session)
        self.assertEqual([el.label for el in page.elements], ["Layer", "a", "b"])
        lines, _ = page.render_with_cursor()
        joined = "\n".join(visible(line) for line in lines)
        self.assertNotIn("shadows base", joined)
        page.index = 1
        lines, _ = page.render_with_cursor()
        plain = "\n".join(visible(line) for line in lines)
        self.assertIn("value", plain)
        self.assertIn("hash", plain)
        self.assertNotIn("source", plain)

    def test_channel_tab_own_sorted_rows_and_shadow_tag(self):
        session = self.make_session("(1 'a def)\n(1 'baseonly def)\n")
        session.channel("terminal")
        session.evaluate("terminal", "(5 'z def)")
        session.evaluate("terminal", "(7 'a def)")
        app = self.make_app(session)
        page = EnvironmentPage()
        page.open_doc(app, session.base_path)
        page.load_elements(app=app)
        page.index = 0
        page.handle_horizontal("right")
        lines, _ = page.render_with_cursor()
        self.assertEqual([el.label for el in page.elements], ["Layer", "a", "z"])
        row_a = [line for line in lines if visible(line).startswith("  a ")][0]
        row_z = [line for line in lines if visible(line).startswith("  z ")][0]
        self.assertIn("shadows base", visible(row_a))
        self.assertIn(STYLES.muted, row_a)
        self.assertNotIn("shadows base", visible(row_z))

    def test_focused_channel_detail_shows_full_value_hash_and_source_or_no_source(self):
        session = self.make_session()
        session.channel("terminal")
        session.evaluate("terminal", "(42 'answer def)")
        session.channel("terminal").data["nosrc"] = int_(1)
        app = self.make_app(session)
        page = EnvironmentPage()
        page.open_doc(app, session.base_path)
        page.elements = []
        page.load_elements(app=app)
        page.index = 0
        page.handle_horizontal("right")
        page.index = 1
        lines, _ = page.render_with_cursor()
        plain = "\n".join(visible(line) for line in lines)
        value = session.channel("terminal").data["answer"]
        self.assertIn("value", plain)
        self.assertIn("42", plain)
        self.assertIn("hash     0x" + value.hash().hex(), plain)
        self.assertIn("source   (42 (' answer) def)", plain)
        page.index = 2
        lines, _ = page.render_with_cursor()
        plain = "\n".join(visible(line) for line in lines)
        no_source = [
            line for line in lines if "(no source recorded)" in visible(line)
        ]
        self.assertEqual(len(no_source), 1)
        self.assertIn(STYLES.muted, no_source[0])
        self.assertIn("(no source recorded)", plain)

    def test_promote_key_moves_binding_and_flashes(self):
        session = self.make_session()
        session.channel("terminal")
        outcome = session.evaluate("terminal", "(2 'two def)")
        self.assertIsNone(outcome.error)
        source = session.source_for("terminal", "two")
        before_hash = session.env_hash()
        app = self.make_app(session)
        page = EnvironmentPage()
        page.open_doc(app, session.base_path)
        page.load_elements(app=app)
        page.index = 0
        page.handle_horizontal("right")
        page.index = 1
        page.handle_key(app, "P")
        self.assertTrue(
            session.base_path.read_text(encoding="utf-8").endswith(source + "\n")
        )
        self.assertIn("two", session.base.data)
        self.assertNotIn("two", session.channel("terminal").data)
        self.assertIsNone(session.source_for("terminal", "two"))
        self.assertEqual(self.flashes, [("Moved 'two' to main.", "success")])
        self.assertEqual(page.index, 0)
        self.assertNotEqual(session.env_hash(), before_hash)
        lines, _ = page.render_with_cursor()
        plain = "\n".join(visible(line) for line in lines)
        self.assertIn("Base 1", plain)
        self.assertIn(f"env {short_hex(session.env_hash())}", visible(lines[0]))

    def test_promote_refusals_flash_error_and_change_nothing(self):
        session = self.make_session("(1 'one def)\n")
        session.channel("terminal")
        session.evaluate("terminal", "(2 'one def)")
        base_text = session.base_path.read_text(encoding="utf-8")
        app = self.make_app(session)
        page = EnvironmentPage()
        page.open_doc(app, session.base_path)
        page.load_elements(app=app)
        page.index = 0
        page.handle_horizontal("right")
        page.index = 1
        page.handle_key(app, "P")
        self.assertEqual(
            self.flashes,
            [("Cannot promote 'one': already defined in base.", "error")],
        )
        self.assertEqual(session.base_path.read_text(encoding="utf-8"), base_text)
        self.assertIn("one", session.channel("terminal").data)

        self.flashes.clear()
        session.channel("terminal").data["nosrc"] = int_(1)
        page2 = EnvironmentPage()
        page2.open_doc(app, session.base_path)
        page2.load_elements(app=app)
        page2.index = 0
        page2.handle_horizontal("right")
        names = sorted(session.channel("terminal").data)
        page2.index = 1 + names.index("nosrc")
        page2.handle_key(app, "P")
        self.assertEqual(
            self.flashes,
            [("Cannot promote 'nosrc': no source recorded.", "error")],
        )
        self.assertEqual(session.base_path.read_text(encoding="utf-8"), base_text)

        self.flashes.clear()
        path = session.base_path
        fake_session = SimpleNamespace(
            base_path=path,
            base=SimpleNamespace(data={}),
            channel_names=lambda: ("terminal",),
            channel=lambda name: SimpleNamespace(data={"x": int_(1)}),
            promote=mock.Mock(
                side_effect=SessionError(
                    "Cannot promote 'x': base env is not file-backed."
                )
            ),
            env_hash=lambda: bytes(32),
            source_for=lambda channel, name: None,
        )
        fake_app = self.make_app(fake_session)
        page3 = EnvironmentPage()
        page3.open_doc(fake_app, path)
        page3.load_elements(app=fake_app)
        page3.index = 0
        page3.handle_horizontal("right")
        page3.index = 1
        page3.handle_key(fake_app, "P")
        self.assertEqual(
            self.flashes,
            [("Cannot promote 'x': base env is not file-backed.", "error")],
        )
        fake_session.promote.assert_called_once_with("terminal", "x")

    def test_handle_key_ignored_in_preview_base_tab_and_nonbinding_focus(self):
        session = self.make_session("(1 'one def)\n")
        session.channel("terminal")
        session.evaluate("terminal", "(2 'two def)")
        app = self.make_app(session)
        other = self.write_env("other.aex", "(3 'three def)\n")
        preview = EnvironmentPage()
        preview.open_doc(app, other)
        preview.load_elements(app=app)
        preview.handle_key(app, "P")
        live = EnvironmentPage()
        live.open_doc(app, session.base_path)
        live.load_elements(app=app)
        live.index = 1
        live.handle_key(app, "P")
        live.index = 0
        live.handle_horizontal("right")
        live.index = 0
        live.handle_key(app, "P")
        self.assertEqual(self.flashes, [])
        self.assertNotIn("two", session.base.data)

    def test_empty_layer_messages(self):
        session = self.make_session()
        page, app = self.open_live(session)
        lines, _ = page.render_with_cursor()
        base_lines = [
            line
            for line in lines
            if "This environment has no definitions yet." in visible(line)
        ]
        self.assertEqual(len(base_lines), 1)
        self.assertIn(STYLES.muted, base_lines[0])
        page.index = 0
        page.handle_horizontal("right")
        lines, _ = page.render_with_cursor()
        channel_lines = [
            line
            for line in lines
            if "No definitions in this layer yet." in visible(line)
        ]
        self.assertEqual(len(channel_lines), 1)
        self.assertIn(STYLES.muted, channel_lines[0])

    def test_hints_live_and_preview(self):
        session = self.make_session()
        page, app = self.open_live(session)
        self.assertEqual(
            page.hint(app),
            "[←/→] Layer  [↑/↓] Select  [ESC] Back",
        )
        page.index = 0
        page.handle_horizontal("right")
        self.assertEqual(
            page.hint(app),
            "[P] Move to main  [←/→] Layer  [↑/↓] Select  [ESC] Back",
        )
        other = self.write_env("other.aex", "(3 'three def)\n")
        page.open_doc(app, other)
        self.assertEqual(page.hint(app), "[↑/↓] Select  [ESC] Back")

    def test_element_spans_match_elements_and_cover_detail(self):
        session = self.make_session("(1 'a def)\n(2 'b def)\n")
        session.channel("terminal")
        session.evaluate("terminal", "(3 'c def)")
        app = self.make_app(session)
        page = EnvironmentPage()
        page.open_doc(app, session.base_path)
        page.load_elements(app=app)
        page.index = 1
        lines, _ = page.render_with_cursor()
        self.assertEqual(len(page.element_spans), len(page.elements))
        tab_start, tab_end = page.element_spans[0]
        self.assertIn("Base 2", visible(lines[tab_start + 1]))
        start, end = page.element_spans[1]
        self.assertGreater(end, start)
        detail = "\n".join(visible(line) for line in lines[start : end + 1])
        self.assertIn("a", detail)
        self.assertIn("value", detail)
        self.assertIn("hash", detail)


if __name__ == "__main__":
    unittest.main()
