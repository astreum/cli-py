import contextlib
import io
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from astreum.machine.terminal import TerminalBuffer
from modes.entry import load_base_env, parse_entry_expression
from modes.terminal import (
    ENTER_SCREEN,
    LEAVE_SCREEN,
    _enqueue_key,
    _event_to_key_symbol,
    run_terminal,
)


class _NoInput:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read_event(self):
        return None


class _QueuedInput(_NoInput):
    def __init__(self, events):
        self._events = list(events)

    def read_event(self):
        if self._events:
            return self._events.pop(0)
        return None


def _wait_until(predicate, timeout=3.0, interval=0.005):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


class TerminalEnvAndEntryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        self.configs = {"cli": {}, "node": {}}

    def test_load_base_env_and_prepare_closure_call(self):
        from astreum.machine.main import Machine

        machine = Machine(node=None, meter_limit=None, mode="dynamic")
        env_value = "('(n m) '(n m +) closure 'add def)"
        base = load_base_env(
            machine,
            data_dir=self.data_dir,
            configs=self.configs,
            node=None,
            env_value=env_value,
        )
        self.assertIn("add", base.data)
        entry = parse_entry_expression("(2 3 add)", base)
        result = machine.run(entry, base)
        self.assertEqual(str(result), "5")

    def test_prepare_entry_preserves_explicit_apply(self):
        from astreum.machine.main import Machine
        from astreum.machine.parser import parse
        from astreum.machine.tokenizer import tokenize
        from modes.entry import prepare_entry

        machine = Machine(node=None, meter_limit=None, mode="dynamic")
        base = load_base_env(
            machine,
            data_dir=self.data_dir,
            configs=self.configs,
            node=None,
            env_value="('(n) '(n 1 +) closure 'inc def)",
        )
        expr, _ = parse(tokenize("(2 inc apply)"))
        prepared = prepare_entry(expr, base)
        self.assertEqual(str(prepared), str(expr))

    def test_prepare_entry_applies_zero_arg_closure_by_name(self):
        from astreum.machine.main import Machine

        machine = Machine(node=None, meter_limit=None, mode="dynamic")
        base = load_base_env(
            machine,
            data_dir=self.data_dir,
            configs=self.configs,
            node=None,
            env_value="(() '(7) closure 'seven def)",
        )
        for source in ("seven", "(seven)"):
            entry = parse_entry_expression(source, base)
            result = machine.run(entry, base)
            self.assertEqual(str(result), "7")

    def test_prepare_entry_leaves_non_closure_symbol_alone(self):
        from astreum.machine.main import Machine

        machine = Machine(node=None, meter_limit=None, mode="dynamic")
        base = load_base_env(
            machine,
            data_dir=self.data_dir,
            configs=self.configs,
            node=None,
            env_value="(5 'value def)",
        )
        entry = parse_entry_expression("value", base)
        result = machine.run(entry, base)
        self.assertEqual(str(result), "5")


class TerminalRuntimeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        self.configs = {"cli": {}, "node": {}}

    def _run(self, *, env_value=None, entry_expr_str=None, input_cls=_NoInput,
             size=(80, 24)):
        out = io.StringIO()
        err = io.StringIO()
        created = []
        real_buffer = TerminalBuffer

        def make_buffer(rows, cols):
            buffer = real_buffer(rows, cols)
            created.append(buffer)
            return buffer

        with mock.patch(
            "modes.terminal.KeyboardInput", input_cls
        ), mock.patch(
            "modes.terminal._terminal_size", return_value=size
        ), mock.patch(
            "modes.terminal.TerminalBuffer", side_effect=make_buffer
        ):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = run_terminal(
                    data_dir=self.data_dir,
                    configs=self.configs,
                    node=None,
                    env_value=env_value,
                    entry_expr_str=entry_expr_str,
                )
        return code, out.getvalue(), err.getvalue(), created

    def test_missing_expr_returns_error_without_terminal_sequences(self):
        code, out, err, created = self._run(entry_expr_str=None)
        self.assertEqual(code, 1)
        self.assertIn("--expr", err)
        self.assertEqual(out, "")
        self.assertEqual(created, [])

    def test_terminal_write_and_style_draw_into_attached_buffer(self):
        expr = (
            '(terminal.clear 0 0 "X" terminal.write '
            '0 0 0xff0000 () 1 terminal.style)'
        )
        code, out, err, created = self._run(entry_expr_str=expr)
        self.assertEqual(code, 0, err)
        self.assertTrue(created)
        buffer = created[0]
        self.assertEqual(buffer.grid[0][0].char, "X")
        self.assertEqual(buffer.grid[0][0].fg, (255, 0, 0))
        self.assertTrue(buffer.grid[0][0].bold)
        self.assertIn(ENTER_SCREEN, out)
        self.assertIn(LEAVE_SCREEN, out)
        self.assertIn("X", out)

    def test_worker_exception_prints_after_terminal_restore(self):
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch(
            "modes.terminal.KeyboardInput", _NoInput
        ), mock.patch(
            "modes.terminal._terminal_size", return_value=(80, 24)
        ), mock.patch(
            "modes.terminal.evaluation", side_effect=RuntimeError("boom")
        ):
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = run_terminal(
                    data_dir=self.data_dir,
                    configs=self.configs,
                    node=None,
                    entry_expr_str="(terminal.clear)",
                )
        self.assertEqual(code, 1)
        self.assertIn("Error: boom", err.getvalue())
        output = out.getvalue()
        self.assertIn(ENTER_SCREEN, output)
        self.assertIn(LEAVE_SCREEN, output)
        self.assertGreater(output.rfind(LEAVE_SCREEN), output.find(ENTER_SCREEN))

    def test_missing_env_path_reports_error_before_screen(self):
        code, out, err, created = self._run(
            env_value="envs/missing.aex",
            entry_expr_str="(terminal.clear)",
        )
        self.assertEqual(code, 1)
        self.assertIn("Base environment path not found", err)
        self.assertEqual(out, "")
        self.assertEqual(created, [])

    def test_invalid_entry_expr_reports_error_before_screen(self):
        code, out, err, created = self._run(entry_expr_str="(")
        self.assertEqual(code, 1)
        self.assertIn("Error:", err)
        self.assertEqual(out, "")
        self.assertEqual(created, [])


class TerminalKeyAndResizeTests(unittest.TestCase):
    def test_event_to_key_symbol_maps_chars_and_special_keys(self):
        self.assertEqual(_event_to_key_symbol(("char", " ")), "space")
        self.assertEqual(_event_to_key_symbol(("char", "a")), "a")
        self.assertEqual(_event_to_key_symbol(("char", "\r")), "enter")
        self.assertEqual(_event_to_key_symbol(("char", "\x7f")), "backspace")
        self.assertEqual(_event_to_key_symbol(("special", "A")), "up")
        self.assertEqual(_event_to_key_symbol(("special", "3~")), "delete")
        self.assertIsNone(_event_to_key_symbol(("special", "?")))

    def test_enqueue_key_uses_studio_message_shape(self):
        from astreum.expression import get_expr_tag
        from astreum.machine.main import Machine

        received = []
        machine = Machine(node=None, meter_limit=None, mode="dynamic")

        class FakeActor:
            closed = False

            def __init__(self):
                self.mailbox = mock.Mock()
                self.mailbox.put.side_effect = received.append

        machine.actors["@app"] = FakeActor()
        self.assertTrue(_enqueue_key(machine, "x"))
        self.assertFalse(_enqueue_key(machine, "\x1b"))
        self.assertEqual(len(received), 1)
        key_msg = received[0]
        self.assertEqual(get_expr_tag(key_msg), "key")
        self.assertEqual(get_expr_tag(key_msg.tail), "symbol")
        self.assertEqual(key_msg.tail.value, "key")
        self.assertEqual(str(key_msg.head), "x")


class MainTerminalFlagTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        for target, kwargs in (
            ("main.ensure_data_dir", {"return_value": self.data_dir}),
            ("main.load_config", {"return_value": {"cli": {}, "node": {}}}),
            ("main.build_node_config", {}),
            ("main.Node", {"return_value": SimpleNamespace()}),
            ("main.run_terminal", {"return_value": 0}),
        ):
            patcher = mock.patch(target, **kwargs)
            self.mocks = getattr(self, "mocks", {})
            self.mocks[target] = patcher.start()
            self.addCleanup(patcher.stop)

    def test_main_parses_and_forwards_terminal_flags(self):
        import main as main_module

        code = main_module.main([
            "--terminal",
            "--env",
            "a" * 64,
            "--expr",
            "(arg main)",
        ])
        self.assertEqual(code, 0)
        run_terminal = self.mocks["main.run_terminal"]
        run_terminal.assert_called_once()
        self.assertEqual(run_terminal.call_args.kwargs.get("env_value"), "a" * 64)
        self.assertEqual(run_terminal.call_args.kwargs.get("entry_expr_str"), "(arg main)")

    def test_terminal_conflicts_with_other_modes(self):
        import main as main_module

        with contextlib.redirect_stderr(io.StringIO()) as err:
            with self.assertRaises(SystemExit):
                main_module.main(["--terminal", "--console", "--expr", "(x)"])
        self.assertIn("Select only one mode", err.getvalue())

    def test_terminal_requires_expr_in_main(self):
        import main as main_module

        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = main_module.main(["--terminal"])
        self.assertEqual(code, 1)
        self.assertIn("--expr", err.getvalue())
        self.mocks["main.run_terminal"].assert_not_called()


if __name__ == "__main__":
    unittest.main()
