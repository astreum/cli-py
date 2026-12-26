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

from modes.tui.frame import build_frame, visible_width
from modes.tui.model import App
from modes.tui.pages.environment import EnvironmentPage
from modes.tui.pages.environments import EnvironmentsPage
from modes.tui.pages.studio import StudioPage

ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")


def visible(text):
    return ANSI_RE.sub("", text)


class AppPageIntegrationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        self.node = SimpleNamespace(logger=mock.Mock())
        for target, kwargs in (
            (
                "modes.tui.model.start_latest_block_hash_poller",
                {"return_value": mock.Mock()},
            ),
            (
                "modes.tui.model.start_transaction_tracker",
                {"return_value": (mock.Mock(), mock.Mock())},
            ),
            ("modes.tui.model.App._run_cli_startup_actions", {}),
        ):
            patcher = mock.patch(target, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)

    def make_app(self):
        configs = {
            "cli": {"latest_block_hash_poll_interval": 10.0},
            "node": {},
        }
        return App(data_dir=self.data_dir, configs=configs, node=self.node)

    def test_app_registers_real_pages_and_studio_channel(self):
        app = self.make_app()
        self.assertNotIn("terminal", app.pages)
        self.assertIsInstance(app.pages["environments"], EnvironmentsPage)
        self.assertIsInstance(app.pages["environment"], EnvironmentPage)
        self.assertIsInstance(app.pages["studio"], StudioPage)
        self.assertEqual(app.session.channel_names(), ("studio",))

    def test_rail_opens_studio(self):
        app = self.make_app()
        app.toggle_focus()
        app.rail_index = 4
        app.handle_enter()
        self.assertEqual(
            (app.active_view, app.focus_region, app.input_focus),
            ("studio", "main", True),
        )

    def test_build_frame_renders_pages_within_pane_width(self):
        app = self.make_app()
        envs = self.data_dir / "envs"
        envs.mkdir(parents=True, exist_ok=True)
        other = envs / "other.aex"
        other.write_text("(1 'one def)\n", encoding="utf-8")

        app.go_to("studio", previous="menu")
        frame = build_frame(app, 100, 30)
        self.assertIn("STUDIO", visible("\n".join(frame.lines)))
        self.assertTrue(all(visible_width(line) == 100 for line in frame.lines))

        app.go_to("environments", previous="studio")
        frame = build_frame(app, 100, 30)
        self.assertIn("ENVIRONMENTS", visible("\n".join(frame.lines)))
        self.assertTrue(all(visible_width(line) == 100 for line in frame.lines))

        app.pages["environment"].open_doc(app, other)
        app.go_to("environment", previous="environments")
        frame = build_frame(app, 100, 30)
        self.assertIn("ENVIRONMENT", visible("\n".join(frame.lines)))
        self.assertTrue(all(visible_width(line) == 100 for line in frame.lines))

    def test_app_handle_char_routes_b_to_environments_and_p_to_environment(self):
        app = self.make_app()
        envs = self.data_dir / "envs"
        envs.mkdir(parents=True, exist_ok=True)
        (envs / "other.aex").write_text("(1 'one def)\n", encoding="utf-8")

        app.go_to("environments", previous="menu")
        page = app.pages["environments"]
        app.pages["environments"].load_elements(app=app)
        other_index = next(
            index
            for index, row in enumerate(page._rows)
            if row.name == "other.aex"
        )
        page.index = 2 + other_index
        app.handle_char("B")
        self.assertEqual(app.configs["cli"]["base_env"], "envs/other.aex")
        self.assertIn("Base env set to 'other.aex'", app.flash_message)

        app.session.evaluate("studio", "(2 'two def)")
        env_page = app.pages["environment"]
        env_page.open_doc(app, app.session.base_path)
        app.go_to("environment", previous="environments")
        env_page.load_elements(app=app)
        env_page.index = 0
        app.handle_special_key("C")
        self.assertEqual(env_page._active_tab, 1)
        env_page.index = 1
        app.handle_char("P")
        self.assertIn("two", app.session.base.data)
        self.assertEqual(app.flash_message, "Moved 'two' to main.")
        self.assertEqual(app.flash_level, "success")


if __name__ == "__main__":
    unittest.main()
