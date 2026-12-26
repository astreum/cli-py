import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.model import App, run_tui
from utils.session import SessionError


class RunTuiSessionErrorTests(unittest.TestCase):
    def test_run_tui_session_error_exits_before_alternate_screen(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch(
            "modes.tui.model.App", side_effect=SessionError("bad base")
        ):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = run_tui(
                    data_dir=Path(self._tmp.name), configs={}, node=None
                )
        self.assertEqual(code, 1)
        self.assertIn("error: bad base", err.getvalue())
        self.assertNotIn("\x1b[?1049h", out.getvalue())
        self.assertNotIn("\x1b[?25l", out.getvalue())


class AppSessionTests(unittest.TestCase):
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

    def make_app(self, **kwargs):
        configs = {
            "cli": {"latest_block_hash_poll_interval": 10.0},
            "node": {},
        }
        return App(
            data_dir=self.data_dir,
            configs=configs,
            node=self.node,
            **kwargs,
        )

    def test_app_creates_session_and_registers_studio_channel(self):
        app = self.make_app()
        self.assertEqual(app.session.channel_names(), ("studio",))
        base = self.data_dir / "envs" / "base.aex"
        self.assertTrue(base.exists())
        self.assertEqual(base.read_text(encoding="utf-8"), "")

    def test_app_passes_env_value_to_session(self):
        fake_session = mock.Mock()
        with mock.patch(
            "modes.tui.model.create_session", return_value=fake_session
        ) as create:
            self.make_app(env_value="(1 'one def)")
        create.assert_called_once()
        self.assertEqual(create.call_args.kwargs.get("env_value"), "(1 'one def)")
        self.assertEqual(
            [call.args for call in fake_session.channel.call_args_list],
            [("studio",)],
        )


class MainEnvFlagTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        self.patchers = []
        for target, kwargs in (
            ("main.ensure_data_dir", {"return_value": self.data_dir}),
            (
                "main.load_config",
                {"return_value": {"cli": {}, "node": {}}},
            ),
            ("main.build_node_config", {}),
            ("main.Node", {"return_value": SimpleNamespace()}),
            ("modes.tui.run_tui", {"return_value": 0}),
        ):
            patcher = mock.patch(target, **kwargs)
            self.mocks = getattr(self, "mocks", {})
            self.mocks[target] = patcher.start()
            self.addCleanup(patcher.stop)

    def test_main_parses_and_passes_env_flag(self):
        import main as main_module

        code = main_module.main(["--tui", "--env", "a" * 64])
        self.assertEqual(code, 0)
        run_tui = self.mocks["modes.tui.run_tui"]
        run_tui.assert_called_once()
        self.assertEqual(run_tui.call_args.kwargs.get("env_value"), "a" * 64)

    def test_main_cli_base_env_override_reaches_configs(self):
        import main as main_module

        main_module.main(["--tui", "--cli-base-env", "envs/custom.aex"])
        run_tui = self.mocks["modes.tui.run_tui"]
        configs = run_tui.call_args.kwargs["configs"]
        self.assertEqual(configs["cli"]["base_env"], "envs/custom.aex")


if __name__ == "__main__":
    unittest.main()
