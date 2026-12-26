import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from astreum.expression import get_expr_tag, int_, str_
from astreum.machine.evaluator import evaluation as real_evaluation
from astreum.machine.tokenizer import tokenize
from astreum.machine.parser import parse

from utils.session import (
    EvalOutcome,
    SessionError,
    create_session,
    parse_env_document,
)


class ParseEnvDocumentTests(unittest.TestCase):
    def test_empty_and_comment_only_documents_are_valid(self):
        self.assertEqual(parse_env_document(""), [])
        self.assertEqual(parse_env_document(" ; c\n"), [])

    def test_parses_evaluable_defs_in_order(self):
        source = (
            "(42 'answer def)\n"
            "('(n m) '(n m +) closure 'add def)\n"
        )
        defs = parse_env_document(source)
        self.assertEqual([definition.name for definition in defs], ["answer", "add"])
        self.assertEqual(str(defs[0].value), "42")
        self.assertEqual(str(defs[0].form), "(42 (' answer) def)")
        reparsed, remaining = parse(tokenize(str(defs[1].form)))
        self.assertEqual(remaining, [])
        self.assertEqual(reparsed.hash(), defs[1].form.hash())

    def test_rejects_loader_format_and_imports(self):
        for source in (
            "(1 answer def)",
            '("(1 2 +)" calc_sum def)',
            "(prefix path import)",
        ):
            with self.assertRaisesRegex(SessionError, "Invalid definition form"):
                parse_env_document(source)

    def test_rejects_duplicate_names(self):
        with self.assertRaisesRegex(SessionError, "Duplicate definition 'x'"):
            parse_env_document("(1 'x def)\n(2 'x def)")

    def test_rejects_malformed_parse(self):
        with self.assertRaisesRegex(SessionError, "Invalid environment document"):
            parse_env_document("(")


class CreateSessionTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        self.configs = {"cli": {}, "node": {}}

    def test_default_base_is_created_empty_and_file_backed(self):
        session = create_session(self.data_dir, self.configs, node=None)
        base_path = (self.data_dir / "envs" / "base.aex").resolve()
        self.assertTrue(base_path.exists())
        self.assertEqual(base_path.read_text(encoding="utf-8"), "")
        self.assertEqual(session.base_path, base_path)
        self.assertEqual(session.base_name, "base.aex")
        self.assertEqual(session.base.data, {})
        self.assertEqual(session.doc_hash, str_("").hash())
        self.assertEqual(len(session.env_hash()), 32)

    def test_materializes_base_doc_values(self):
        envs = self.data_dir / "envs"
        envs.mkdir()
        (envs / "base.aex").write_text("(42 'answer def)\n", encoding="utf-8")
        session = create_session(self.data_dir, self.configs, node=None)
        self.assertEqual(str(session.base.data["answer"]), "42")

    def test_configured_base_env_path(self):
        custom = self.data_dir / "envs" / "custom.aex"
        custom.parent.mkdir()
        custom.write_text("(5 'five def)\n", encoding="utf-8")
        self.configs["cli"]["base_env"] = "envs/custom.aex"
        session = create_session(self.data_dir, self.configs, node=None)
        self.assertEqual(session.base_path, custom.resolve())
        self.assertEqual(session.base_name, "custom.aex")
        self.assertEqual(str(session.base.data["five"]), "5")

    def test_missing_configured_base_fails(self):
        self.configs["cli"]["base_env"] = "envs/missing.aex"
        with self.assertRaisesRegex(SessionError, "Base environment path not found"):
            create_session(self.data_dir, self.configs, node=None)

    def test_env_literal_is_inline_not_file_backed(self):
        session = create_session(
            self.data_dir,
            self.configs,
            node=None,
            env_value="(7 'seven def)",
        )
        self.assertEqual(session.base_name, "inline")
        self.assertIsNone(session.base_path)
        self.assertEqual(str(session.base.data["seven"]), "7")
        self.assertEqual(session.doc_hash, str_("(7 'seven def)").hash())

    def test_env_path_loads_file_and_precedes_config(self):
        config_path = self.data_dir / "envs" / "config.aex"
        config_path.parent.mkdir()
        config_path.write_text("(1 'fromconfig def)\n", encoding="utf-8")
        other_path = self.data_dir / "envs" / "other.aex"
        other_path.write_text("(2 'fromflag def)\n", encoding="utf-8")
        self.configs["cli"]["base_env"] = "envs/config.aex"
        session = create_session(
            self.data_dir,
            self.configs,
            node=None,
            env_value=str(other_path),
        )
        self.assertIn("fromflag", session.base.data)
        self.assertNotIn("fromconfig", session.base.data)
        self.assertEqual(session.base_path, other_path.resolve())
        self.assertEqual(session.base_name, "other.aex")

    def test_env_hash_fetches_string_document(self):
        digest = bytes.fromhex("a" * 64)
        with mock.patch(
            "utils.session.get_expr", return_value=str_("(9 'nine def)")
        ) as get_expr:
            session = create_session(
                self.data_dir,
                self.configs,
                node=None,
                env_value="a" * 64,
            )
        get_expr.assert_called_once_with(None, digest)
        self.assertIsNone(session.base_path)
        self.assertEqual(session.base_name, "0x" + session.doc_hash.hex()[:8])
        self.assertEqual(str(session.base.data["nine"]), "9")

    def test_env_hash_accepts_0x_prefix(self):
        digest = bytes.fromhex("a" * 64)
        with mock.patch(
            "utils.session.get_expr", return_value=str_("(9 'nine def)")
        ) as get_expr:
            create_session(
                self.data_dir,
                self.configs,
                node=None,
                env_value="0x" + "a" * 64,
            )
        get_expr.assert_called_once_with(None, digest)

    def test_env_hash_miss_and_offline_errors(self):
        with mock.patch("utils.session.get_expr", return_value=None):
            with self.assertRaisesRegex(
                SessionError,
                "Base environment 0xaaaaaaaa.*not found or node offline",
            ):
                create_session(
                    self.data_dir,
                    self.configs,
                    node=None,
                    env_value="a" * 64,
                )
        with mock.patch(
            "utils.session.get_expr", side_effect=RuntimeError("offline")
        ):
            with self.assertRaisesRegex(SessionError, "not found or node offline"):
                create_session(
                    self.data_dir,
                    self.configs,
                    node=None,
                    env_value="a" * 64,
                )

    def test_missing_path_like_env_value_reports_path_not_found(self):
        with self.assertRaisesRegex(SessionError, "Base environment path not found"):
            create_session(
                self.data_dir,
                self.configs,
                node=None,
                env_value="envs/missing.aex",
            )

    def test_bad_base_documents_fail_startup(self):
        envs = self.data_dir / "envs"
        envs.mkdir()
        base = envs / "base.aex"
        for content in (
            "(",
            "(1 'x def)\n(2 'x def)",
            "(1 answer def)",
        ):
            base.write_text(content, encoding="utf-8")
            with self.assertRaises(SessionError):
                create_session(self.data_dir, self.configs, node=None)


class SessionTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        self.configs = {"cli": {}, "node": {}}

    def make_session(self, content="", **kwargs):
        envs = self.data_dir / "envs"
        envs.mkdir(exist_ok=True)
        (envs / "base.aex").write_text(content, encoding="utf-8")
        return create_session(self.data_dir, self.configs, node=None, **kwargs)


class ChannelTests(SessionTestCase):
    def test_channel_layer_own_data_and_order(self):
        session = self.make_session("(1 'one def)\n")
        self.assertEqual(session.channel_names(), ())
        terminal = session.channel("terminal")
        self.assertIs(terminal.parent, session.base)
        self.assertNotIn("one", terminal.data)
        self.assertEqual(session.channel_names(), ("terminal",))
        session.channel("studio")
        self.assertEqual(session.channel_names(), ("terminal", "studio"))
        self.assertIs(session.channel("terminal"), terminal)

    def test_reset_channel_clears_data_and_sources(self):
        session = self.make_session()
        session.evaluate("terminal", "(1 'x def)")
        session.channel("studio")
        env = session.reset_channel("terminal")
        self.assertEqual(env.data, {})
        self.assertIs(env, session.channel("terminal"))
        self.assertIsNone(session.source_for("terminal", "x"))
        self.assertEqual(session.channel_names(), ("terminal", "studio"))


class EvaluateTests(SessionTestCase):
    def test_expression_returns_whole_stack_items(self):
        session = self.make_session()
        outcome = session.evaluate("terminal", "(1 2)")
        self.assertIsNone(outcome.error)
        self.assertEqual([str(item) for item in outcome.items], ["1", "2"])

    def test_def_binds_in_channel_only_and_records_normalized_source(self):
        session = self.make_session()
        outcome = session.evaluate("terminal", "(42 'answer def)")
        self.assertEqual(outcome, EvalOutcome())
        self.assertIn("answer", session.channel("terminal").data)
        self.assertNotIn("answer", session.base.data)
        self.assertEqual(
            session.source_for("terminal", "answer"),
            "(42 (' answer) def)",
        )
        self.assertIsNone(session.source_for("studio", "answer"))

    def test_redefinition_replaces_binding_and_source(self):
        session = self.make_session()
        session.evaluate("terminal", "(1 'x def)")
        session.evaluate("terminal", "(2 'x def)")
        self.assertEqual(str(session.channel("terminal").data["x"]), "2")
        self.assertEqual(
            session.source_for("terminal", "x"),
            "(2 (' x) def)",
        )
        self.assertNotIn("x", session.base.data)

    def test_parse_error_and_trailing_input_change_nothing(self):
        session = self.make_session()
        session.evaluate("terminal", "(1 'x def)")
        before_source = session.source_for("terminal", "x")
        bad = session.evaluate("terminal", "(1 2")
        self.assertIsNotNone(bad.error)
        trailing = session.evaluate("terminal", "(1) (2)")
        self.assertEqual(trailing.error, "unexpected trailing input")
        self.assertEqual(str(session.channel("terminal").data["x"]), "1")
        self.assertEqual(session.source_for("terminal", "x"), before_source)

    def test_escaping_exception_becomes_error(self):
        session = self.make_session()
        with mock.patch(
            "utils.session.evaluation", side_effect=RuntimeError("boom")
        ):
            outcome = session.evaluate("terminal", "(1 2)")
        self.assertEqual(outcome.error, "boom")
        self.assertEqual(outcome.items, ())

    def test_unbound_symbol_is_a_value_not_error(self):
        session = self.make_session()
        outcome = session.evaluate("terminal", "(nope)")
        self.assertIsNone(outcome.error)
        self.assertEqual(len(outcome.items), 1)
        self.assertEqual(str(outcome.items[0]), "(nil)")
        self.assertEqual(session.channel("terminal").data, {})
        self.assertIsNone(session.source_for("terminal", "nope"))

    def test_failed_redefinition_restores_previous_binding_and_source(self):
        session = self.make_session()
        session.evaluate("terminal", "(1 'x def)")
        with mock.patch(
            "utils.session.evaluation", side_effect=RuntimeError("boom")
        ):
            outcome = session.evaluate("terminal", "(2 'x def)")
        self.assertEqual(outcome.error, "boom")
        self.assertEqual(str(session.channel("terminal").data["x"]), "1")
        self.assertEqual(
            session.source_for("terminal", "x"),
            "(1 (' x) def)",
        )

    def test_bare_operator_error_is_swallowed_to_nil(self):
        session = self.make_session()
        outcome = session.evaluate("terminal", "(1 0 /)")
        self.assertIsNone(outcome.error)
        self.assertEqual(len(outcome.items), 1)
        self.assertEqual(str(outcome.items[0]), "nil")

    def test_evaluate_captures_prints_and_stdout_is_clean(self):
        session = self.make_session()
        outer = io.StringIO()
        with contextlib.redirect_stdout(outer):
            outcome = session.evaluate("terminal", '("hi" println)')
        self.assertIsNone(outcome.error)
        self.assertEqual(len(outcome.prints), 1)
        self.assertIn("hi", outcome.prints[0])
        self.assertEqual(outer.getvalue(), "")


class RunDocumentTests(SessionTestCase):
    def test_run_document_binds_defs_into_reset_channel(self):
        session = self.make_session()
        session.evaluate("studio", "(1 'stale def)")
        outcome = session.run_document("studio", "(1 'a def)\n(2 'b def)")
        self.assertIsNone(outcome.error)
        data = session.channel("studio").data
        self.assertNotIn("stale", data)
        self.assertEqual(str(data["a"]), "1")
        self.assertEqual(str(data["b"]), "2")
        self.assertEqual(session.source_for("studio", "a"), "(1 (' a) def)")
        self.assertEqual(session.source_for("studio", "b"), "(2 (' b) def)")
        self.assertEqual(outcome.items, ())

    def test_run_document_rejects_loader_form(self):
        session = self.make_session()
        outcome = session.run_document("studio", "((1 2 +) calc_sum def)")
        self.assertIsNotNone(outcome.error)
        self.assertIn("Invalid definition form", outcome.error)

    def test_run_document_stops_at_first_failure_and_names_def(self):
        session = self.make_session()
        calls = []

        def evaluate_until_second(machine, expr, stack, env):
            calls.append(str(expr))
            if len(calls) == 2:
                raise RuntimeError("boom")
            return real_evaluation(machine, expr, stack, env)

        with mock.patch(
            "utils.session.evaluation", side_effect=evaluate_until_second
        ):
            outcome = session.run_document("studio", "(1 'a def)\n(2 'b def)")
        self.assertEqual(outcome.error, "Failed to evaluate definition 'b': boom")
        self.assertIn("a", session.channel("studio").data)
        self.assertNotIn("b", session.channel("studio").data)

    def test_run_document_empty_source_is_valid(self):
        session = self.make_session()
        session.evaluate("studio", "(1 'stale def)")
        outcome = session.run_document("studio", "")
        self.assertIsNone(outcome.error)
        self.assertEqual(session.channel("studio").data, {})
        self.assertEqual(outcome, EvalOutcome())

    def test_run_document_captures_prints(self):
        session = self.make_session()
        outcome = session.run_document(
            "studio", "((\"hi\" println 1) 'a def)"
        )
        self.assertIsNone(outcome.error)
        self.assertEqual(len(outcome.prints), 1)
        self.assertIn("hi", outcome.prints[0])


class PromotionTests(SessionTestCase):
    def test_promote_is_true_move(self):
        session = self.make_session("(1 'one def)\n")
        session.evaluate("terminal", "(2 'two def)")
        source = session.source_for("terminal", "two")
        before_hash = session.env_hash()
        session.promote("terminal", "two")
        base_file = session.base_path
        self.assertTrue(base_file.read_text(encoding="utf-8").endswith(source + "\n"))
        self.assertEqual(str(session.base.data["two"]), "2")
        self.assertNotIn("two", session.channel("terminal").data)
        self.assertIsNone(session.source_for("terminal", "two"))
        self.assertNotEqual(session.env_hash(), before_hash)

    def test_promote_ensures_newline_and_preserves_external_additions(self):
        session = self.make_session("(1 'one def)")
        session.evaluate("terminal", "(2 'two def)")
        external = "\n(3 'three def)\n"
        session.base_path.write_text(
            session.base_path.read_text(encoding="utf-8") + external,
            encoding="utf-8",
        )
        session.promote("terminal", "two")
        text = session.base_path.read_text(encoding="utf-8")
        self.assertIn("(1 'one def)", text)
        self.assertIn("(3 'three def)", text)
        self.assertIn(session.source_for("terminal", "two") or "(2 (' two) def)", text)
        self.assertIn("\n(2 (' two) def)\n", text)
        self.assertIn("one", session.base.data)
        self.assertIn("two", session.base.data)
        self.assertNotIn("three", session.base.data)

    def test_promote_uses_atomic_replace(self):
        session = self.make_session("(1 'one def)\n")
        session.evaluate("terminal", "(2 'two def)")
        real_replace = os.replace
        calls = []

        def recording_replace(src, dst):
            calls.append((Path(src), Path(dst)))
            return real_replace(src, dst)

        with mock.patch("os.replace", side_effect=recording_replace):
            session.promote("terminal", "two")
        self.assertEqual(calls[0][1], session.base_path)
        self.assertEqual(calls[0][0].suffix, ".tmp")
        self.assertFalse(calls[0][0].exists())

    def test_promote_refusals_exact_messages(self):
        session = self.make_session("(1 'one def)\n")
        session.evaluate("terminal", "(2 'one def)")
        base_text = session.base_path.read_text(encoding="utf-8")
        with self.assertRaises(SessionError) as ctx:
            session.promote("terminal", "one")
        self.assertEqual(str(ctx.exception), "Cannot promote 'one': already defined in base.")
        self.assertEqual(session.base_path.read_text(encoding="utf-8"), base_text)

        session.channel("terminal").data["nosrc"] = int_(1)
        with self.assertRaises(SessionError) as ctx:
            session.promote("terminal", "nosrc")
        self.assertEqual(str(ctx.exception), "Cannot promote 'nosrc': no source recorded.")
        self.assertEqual(session.base_path.read_text(encoding="utf-8"), base_text)

        inline = create_session(
            self.data_dir,
            self.configs,
            node=None,
            env_value="(1 'baseone def)",
        )
        inline.evaluate("terminal", "(2 'two def)")
        with self.assertRaises(SessionError) as ctx:
            inline.promote("terminal", "two")
        self.assertEqual(
            str(ctx.exception),
            "Cannot promote 'two': base env is not file-backed.",
        )
        self.assertIn("two", inline.channel("terminal").data)
        self.assertEqual(inline.source_for("terminal", "two"), "(2 (' two) def)")

    def test_promote_write_failure_leaves_memory_and_file_unchanged(self):
        session = self.make_session("(1 'one def)\n")
        session.evaluate("terminal", "(2 'two def)")
        base_text = session.base_path.read_text(encoding="utf-8")
        with mock.patch("os.replace", side_effect=OSError("disk")):
            with self.assertRaisesRegex(SessionError, "failed to write"):
                session.promote("terminal", "two")
        self.assertIn("two", session.channel("terminal").data)
        self.assertEqual(session.source_for("terminal", "two"), "(2 (' two) def)")
        self.assertNotIn("two", session.base.data)
        self.assertEqual(session.base_path.read_text(encoding="utf-8"), base_text)
        tmp_path = session.base_path.with_name(session.base_path.name + ".tmp")
        self.assertFalse(tmp_path.exists())


if __name__ == "__main__":
    unittest.main()
