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

from astreum.machine.environment import Env
from modes.console import run_console


class RunConsoleEnvTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        self.configs = {"cli": {}, "node": {}}

    def run_console(
        self,
        *,
        stdin_text="",
        env_value=None,
        entry_expr_str=None,
        configs=None,
    ):
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(stdin_text)):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = run_console(
                    data_dir=self.data_dir,
                    configs=self.configs if configs is None else configs,
                    node=None,
                    env_value=env_value,
                    entry_expr_str=entry_expr_str,
                )
        return code, out.getvalue(), err.getvalue()

    def test_loads_definitions_from_inline_env(self):
        code, out, err = self.run_console(
            stdin_text="answer\n",
            env_value="(42 'answer def)",
        )
        self.assertEqual(code, 0)
        self.assertIn("42", out)
        self.assertIn("Console mode", err)

    def test_loads_definitions_from_aex_file(self):
        env_path = self.data_dir / "env.aex"
        env_path.write_text("(7 'seven def)\n", encoding="utf-8")
        code, out, _ = self.run_console(
            stdin_text="seven\n",
            env_value=str(env_path),
        )
        self.assertEqual(code, 0)
        self.assertIn("7", out)

    def test_missing_env_path_reports_error_cleanly(self):
        code, out, err = self.run_console(
            env_value="envs/missing.aex",
        )
        self.assertEqual(code, 1)
        self.assertIn("Base environment path not found", err)
        self.assertNotIn("Console mode", err)
        self.assertEqual(out, "")

    def test_invalid_env_document_reports_error_cleanly(self):
        code, _, err = self.run_console(env_value="(1 answer def)")
        self.assertEqual(code, 1)
        self.assertIn("Invalid definition form", err)
        self.assertNotIn("Console mode", err)

    def test_console_def_stays_in_child_env_and_base_is_unaffected(self):
        created = []
        real_env = Env

        def tracking_env(*args, **kwargs):
            env = real_env(*args, **kwargs)
            created.append((env, kwargs))
            return env

        with mock.patch("modes.console.Env", side_effect=tracking_env):
            code, out, _ = self.run_console(
                stdin_text="(5 'console_def def)\nconsole_def\n",
                env_value="(1 'base_def def)",
            )
        self.assertEqual(code, 0)
        self.assertIn("5", out)
        self.assertEqual(len(created), 2)
        base, base_kwargs = created[0]
        child, child_kwargs = created[1]
        self.assertEqual(base_kwargs, {})
        self.assertIs(child_kwargs.get("parent"), base)
        self.assertIn("base_def", base.data)
        self.assertNotIn("console_def", base.data)
        self.assertIn("console_def", child.data)

    def test_without_env_keeps_empty_env_and_ignores_configured_base(self):
        configs = {"cli": {"base_env": "envs/missing.aex"}, "node": {}}
        code, out, err = self.run_console(
            stdin_text="(1 'x def)\nx\n",
            configs=configs,
        )
        self.assertEqual(code, 0)
        self.assertIn("1", out)
        self.assertIn("Console mode", err)

    def test_expr_calls_bound_closure_with_args(self):
        code, out, err = self.run_console(
            env_value="('(n m) '(n m +) closure 'add def)",
            entry_expr_str="(2 3 add)",
        )
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "5")
        self.assertIn("Console mode", err)

    def test_expr_runs_before_repl_and_bindings_persist(self):
        code, out, _ = self.run_console(
            env_value="(1 'base def)",
            entry_expr_str="(base 2 + 'x def)",
            stdin_text="x\n",
        )
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "3")

    def test_expr_without_implicit_call_evaluates_normally(self):
        code, out, _ = self.run_console(entry_expr_str="(2 3 +)")
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "5")

    def test_invalid_expr_reports_error_and_returns_one(self):
        code, out, err = self.run_console(entry_expr_str="(")
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertIn("Error:", err)


class MainConsoleEnvFlagTests(unittest.TestCase):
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
            ("main.run_console", {"return_value": 0}),
        ):
            patcher = mock.patch(target, **kwargs)
            self.mocks = getattr(self, "mocks", {})
            self.mocks[target] = patcher.start()
            self.addCleanup(patcher.stop)

    def test_main_parses_and_passes_env_flag_to_console(self):
        import main as main_module

        code = main_module.main(["--console", "--env", "a" * 64])
        self.assertEqual(code, 0)
        run_console = self.mocks["main.run_console"]
        run_console.assert_called_once()
        self.assertEqual(run_console.call_args.kwargs.get("env_value"), "a" * 64)

    def test_main_parses_and_passes_expr_flag_to_console(self):
        import main as main_module

        code = main_module.main(["--console", "--expr", "(2 3 add)"])
        self.assertEqual(code, 0)
        run_console = self.mocks["main.run_console"]
        run_console.assert_called_once()
        self.assertEqual(
            run_console.call_args.kwargs.get("entry_expr_str"), "(2 3 add)"
        )


if __name__ == "__main__":
    unittest.main()
