import io
import queue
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

from astreum.expression import get_expr_tag
from astreum.machine.environment import Env
from astreum.machine.main import Actor, Machine, stop_machine
from astreum.machine.parser import parse
from astreum.machine.terminal import TerminalBuffer
from astreum.machine.tokenizer import tokenize
from modes.tui.pages.studio import StudioPage
from modes.tui.studio_layout import content_rect
from utils.session import Session, SessionError, create_session


def doc_for(body: str) -> str:
    return "('" + body + " 'main def)\n"


def parse_expr(source: str):
    expr, remaining = parse(tokenize(source))
    assert not remaining
    return expr


def wait_until(predicate, timeout=3.0, interval=0.005):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


def fake_app():
    flashes = []

    def flash(text, level="info"):
        flashes.append((text, level))

    app = SimpleNamespace(
        configs={"cli": {}, "node": {}},
        active_view="studio",
        flash=flash,
        flashes=flashes,
    )
    return app


class RuntimeSessionBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        (self.data_dir / "envs").mkdir(exist_ok=True)

    def write_base(self, content, name="base.aex"):
        path = self.data_dir / "envs" / name
        path.write_text(content, encoding="utf-8")
        return path

    def make_session(self, content="", env_value=None):
        if env_value is None:
            self.write_base(content)
        return create_session(
            self.data_dir,
            {"cli": {}, "node": {}},
            node=None,
            env_value=env_value,
        )


class SessionAppPreparationTests(RuntimeSessionBase):
    def test_create_app_machine_materializes_base_then_doc(self):
        base_source = "('(n m) '(n m +) closure 'add def)\n"
        doc_source = doc_for("(2 3 add apply println)")
        session = self.make_session(base_source)
        session.run_document("studio", doc_source)
        channel_before = dict(session.channel("studio").data)
        sources_before = session.source_for("studio", "main")
        capture = io.StringIO()
        created = session.create_app_machine(
            doc_source, console_stream=capture
        )
        self.assertIsNotNone(created)
        self.assertIsInstance(created, tuple)
        self.assertEqual(len(created), 2)
        machine, env = created
        self.assertIs(machine.node, session.machine.node)
        self.assertEqual(machine.mode, "dynamic")
        self.assertIsNone(machine.meter.limit)
        self.assertIs(machine.console_stream, capture)
        self.assertIn("main", env.data)
        self.assertIn("add", env.parent.data)
        self.assertEqual(dict(session.channel("studio").data), channel_before)
        self.assertEqual(session.source_for("studio", "main"), sources_before)
        self.assertIn("add", session.base.data)
        self.assertIsNot(env.parent, session.base)
        page = StudioPage()
        page.active_tab.visible_panes = ("editor", "terminal")
        self.assertTrue(
            page._start_app(
                machine,
                env,
                parse_expr("(2 3 add apply println)"),
                3,
                8,
            )
        )
        try:
            self.assertTrue(wait_until(lambda: capture.getvalue() == "5\n"))
            self.assertNotIn("@pipe", machine.actors)
            self.assertNotIn("@app", machine.actors)
        finally:
            self.assertTrue(page._stop_app())

    def test_direct_session_without_base_source_fails_clearly(self):
        session = self.make_session("")
        direct = Session(
            machine=session.machine,
            base=session.base,
            base_path=session.base_path,
            base_name=session.base_name,
            doc_hash=session.doc_hash,
        )
        with self.assertRaisesRegex(SessionError, "Base environment source"):
            direct.create_app_machine(
                doc_for("(terminal.clear)"),
                console_stream=io.StringIO()
            )

    def test_inline_and_file_base_sources_round_trip(self):
        inline = self.make_session("", env_value="(4 'four def)")
        self.assertEqual(inline.base_source, "(4 'four def)")
        doc_source = "(4 four + 'sum def)\n"
        created = inline.create_app_machine(
            doc_source, console_stream=io.StringIO()
        )
        self.assertIsInstance(created, tuple)
        self.assertEqual(len(created), 2)
        machine, env = created
        self.assertIn("sum", env.data)
        self.assertNotIn("main", env.data)
        stop_machine(machine, timeout=2.0)
        file_session = self.make_session("(7 'seven def)\n")
        created = file_session.create_app_machine(
            "(seven 'seven_copy def)\n",
            console_stream=io.StringIO(),
        )
        self.assertIsInstance(created, tuple)
        machine, env = created
        self.assertIn("seven_copy", env.data)
        stop_machine(machine, timeout=2.0)

    def test_create_app_machine_materializes_without_main_validation(self):
        session = self.make_session("")
        cases = (
            ("(1 'x def)\n", "x"),
            (doc_for("(terminal.clear '@app receive drop)"), "main"),
            ("(5 'main def)\n", "main"),
            ("(NIL 'main def)\n", "main"),
            ("(() 'main def)\n", "main"),
        )
        for content, name in cases:
            with self.subTest(content=content):
                created = session.create_app_machine(
                    content, console_stream=io.StringIO()
                )
                self.assertIsInstance(created, tuple)
                self.assertEqual(len(created), 2)
                machine, env = created
                self.assertIn(name, env.data)
                stop_machine(machine, timeout=2.0)

    def test_create_app_machine_ignores_arbitrary_extra_globals(self):
        session = self.make_session("")
        special_name = "ti" + "ck_hz"
        source = (
            "(0 '" + special_name + " def)\n"
            + "(9 'ordinary def)\n"
        )
        created = session.create_app_machine(
            source,
            console_stream=io.StringIO(),
        )
        self.assertIsInstance(created, tuple)
        machine, env = created
        page = StudioPage()
        try:
            self.assertIn(special_name, env.data)
            self.assertIn("ordinary", env.data)
            self.assertEqual(env.data[special_name].value, 0)
            self.assertTrue(
                page._start_app(
                    machine,
                    env,
                    parse_expr("(1 'done def)"),
                    3,
                    6,
                )
            )
            self.assertTrue(wait_until(lambda: not page.active_tab.worker.is_alive()))
        finally:
            page._stop_app()

    def test_app_machine_dynamic_unlimited_meter_and_continues(self):
        session = self.make_session("")
        created = session.create_app_machine(
            "(1 'one def)\n", console_stream=io.StringIO()
        )
        machine, env = created
        self.assertEqual(machine.mode, "dynamic")
        self.assertIsNone(machine.meter.limit)
        page = StudioPage()
        page.active_tab.visible_panes = ("editor", "terminal")
        heavy = parse_expr(
            "(1000 '(dup 0 is_eq) '(drop) '(1 -) '(0 0 + drop) rec "
            "terminal.clear 0 0 \"X\" terminal.write)"
        )
        self.assertTrue(page._start_app(machine, env, heavy, 3, 6))
        try:
            self.assertTrue(
                wait_until(
                    lambda: machine.terminal.grid[0][0].char == "X"
                )
            )
            self.assertTrue(wait_until(lambda: not page.active_tab.worker.is_alive()))
            app = fake_app()
            self.assertTrue(page._poll_app(app, paused=False))
            self.assertFalse(page.active_tab.running)
            self.assertEqual(page.active_tab.reason, "App stopped.")
            self.assertIn(("App stopped.", "error"), app.flashes)
        finally:
            stop_machine(machine, timeout=2.0)


class ConsoleStreamTests(unittest.TestCase):
    def test_stringio_captures_print_and_println_exact_and_partial(self):
        stream = io.StringIO()
        stdout_capture = io.StringIO()
        with mock.patch.object(sys, "stdout", stdout_capture):
            machine = Machine(node=None, console_stream=stream)
            machine.run(parse_expr("(42 print)"), Env())
            self.assertEqual(stream.getvalue(), "42")
            self.assertEqual(stdout_capture.getvalue(), "")
            machine.run(parse_expr("(7 println)"), Env())
            self.assertEqual(stream.getvalue(), "427\n")
            machine.run(parse_expr("(println)"), Env())
            self.assertEqual(stream.getvalue(), "427\n\n")
            machine.run(parse_expr("(8 print)"), Env())
            self.assertEqual(stream.getvalue(), "427\n\n8")
            stream.flush()
            self.assertEqual(stream.getvalue(), "427\n\n8")
            self.assertEqual(stdout_capture.getvalue(), "")

    def test_definition_evaluation_prints_go_to_stream(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "envs").mkdir()
            (root / "envs" / "base.aex").write_text("", encoding="utf-8")
            session = create_session(root, {"cli": {}, "node": {}}, node=None)
            stream = io.StringIO()
            source = (
                "((2 println 3) 'printed def)\n"
                + doc_for("(terminal.clear)")
            )
            session.create_app_machine(
                source,
                console_stream=stream
            )
            self.assertEqual(stream.getvalue(), "2\n")


class StudioRunStateTests(RuntimeSessionBase):
    def make_page_with_run(self):
        page = StudioPage()
        page._width = 60
        page._window_rows = 20
        page.active_tab.visible_panes = ("editor", "terminal")
        page.active_tab.layout_preference = "rows"
        dims = content_rect(page._partition()["terminal"])
        machine = Machine(node=None)
        with machine.lock:
            machine.actors["@app"] = Actor("@app", mailbox=queue.Queue())
        self.assertTrue(
            page._start_app(
                machine, Env(), parse_expr("(0 0 + drop)"), *dims
            )
        )
        self.addCleanup(stop_machine, machine, 2.0)
        return machine, page, dims

    def drain(self, machine):
        with machine.lock:
            actor = machine.actors["@app"]
            messages = []
            while True:
                try:
                    messages.append(actor.mailbox.get_nowait())
                except queue.Empty:
                    return messages

    def test_initial_terminal_attached_before_eval(self):
        machine = Machine(node=None)
        form = parse_expr(
            "(terminal.size head 1 - terminal.size tail 1 - \"x\" "
            "terminal.write)"
        )
        page = StudioPage()
        self.assertTrue(page._start_app(machine, Env(), form, 3, 8))
        try:
            self.assertIsInstance(machine.terminal, TerminalBuffer)
            self.assertEqual(
                (machine.terminal.rows, machine.terminal.cols), (3, 8)
            )
            self.assertTrue(
                wait_until(
                    lambda: machine.terminal.grid[2][7].char == "x"
                )
            )
            self.assertTrue(page.active_tab.running)
            self.assertNotIn("@app", machine.actors)
        finally:
            self.assertTrue(page._stop_app())

    def test_enqueue_uses_machine_lock_and_actors_mailbox(self):
        machine, page, _ = self.make_page_with_run()
        self.assertTrue(page._enqueue_resize(4, 7))
        self.assertTrue(page._enqueue_key(" "))
        messages = self.drain(machine)
        self.assertEqual(len(messages), 2)
        resize, key = messages
        self.assertEqual(get_expr_tag(resize.head), "link")
        self.assertEqual(resize.head.head.value, 4)
        self.assertEqual(resize.head.tail.value, 7)
        self.assertEqual(resize.tail.value, "resize")
        self.assertEqual(key.head.value, "space")
        self.assertEqual(key.tail.value, "key")

        missing = StudioPage()
        self.assertFalse(missing._enqueue_key("a"))
        self.assertTrue(page._stop_app())
        self.assertFalse(page._enqueue_key("a"))

    def test_resize_coalesces_and_uses_delivered_rect(self):
        machine, page, dims = self.make_page_with_run()
        app = fake_app()
        old = machine.terminal
        page.active_tab.layout_preference = "cols"
        new_dims = content_rect(page._partition()["terminal"])
        self.assertTrue(page._poll_app(app, paused=False))
        new = machine.terminal
        self.assertIsNot(new, old)
        self.assertEqual((new.rows, new.cols), new_dims)
        self.assertEqual(new.mutation_count, 0)
        messages = self.drain(machine)
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].tail.value, "resize")
        self.assertEqual(messages[0].head.head.value, new_dims[0])
        self.assertEqual(messages[0].head.tail.value, new_dims[1])
        self.assertEqual(page.active_tab.last_delivered_rect, new_dims)
        self.assertFalse(page._poll_app(app, paused=False))
        self.assertEqual(self.drain(machine), [])
        old.write("old", 0, 0)
        self.assertEqual(new.grid[0][0].char, " ")
        self.assertEqual(old.grid[0][0].char, "o")

    def test_pause_clears_pending_keys_and_resume_coalesces_resize(self):
        machine, page, dims = self.make_page_with_run()
        app = fake_app()
        page.active_tab.focus_pane = "terminal"
        self.assertTrue(page._forward_key(app, "a"))
        self.assertEqual(page.active_tab.pending_keys, ["a"])
        page.active_tab.layout_preference = "cols"
        new_dims = content_rect(page._partition()["terminal"])
        self.assertFalse(page._poll_app(app, paused=True))
        self.assertEqual(page.active_tab.pending_keys, [])
        self.assertEqual(self.drain(machine), [])
        self.assertEqual(
            (machine.terminal.rows, machine.terminal.cols), dims
        )
        self.assertTrue(page._poll_app(app, paused=False))
        messages = self.drain(machine)
        self.assertEqual([m.tail.value for m in messages], ["resize"])
        self.assertEqual(
            (machine.terminal.rows, machine.terminal.cols), new_dims
        )
        self.assertFalse(page._poll_app(app, paused=False))
        self.assertEqual(self.drain(machine), [])
        page.active_tab.pending_keys.append("b")
        self.assertTrue(page._poll_app(app, paused=False))
        messages = self.drain(machine)
        self.assertEqual([m.tail.value for m in messages], ["key"])
        self.assertEqual(messages[0].head.value, "b")

    def test_message_order_resize_before_key(self):
        machine, page, _ = self.make_page_with_run()
        app = fake_app()
        page.active_tab.pending_keys.append("a")
        page.active_tab.layout_preference = "cols"
        self.assertTrue(page._poll_app(app, paused=False))
        messages = self.drain(machine)
        self.assertEqual(
            [message.tail.value for message in messages],
            ["resize", "key"],
        )
        self.assertEqual(messages[1].head.value, "a")

    def test_without_app_actor_keys_drop_and_resize_updates_terminal(self):
        page = StudioPage()
        page._width = 60
        page._window_rows = 20
        page.active_tab.visible_panes = ("editor", "terminal")
        page.active_tab.layout_preference = "rows"
        dims = content_rect(page._partition()["terminal"])
        machine = Machine(node=None)
        other = Actor("@other", mailbox=queue.Queue())
        with machine.lock:
            machine.actors["@other"] = other
        self.assertTrue(
            page._start_app(
                machine, Env(), parse_expr("(0 0 + drop)"), *dims
            )
        )
        page.active_tab.focus_pane = "terminal"
        app = fake_app()
        try:
            self.assertFalse(page._forward_key(app, "a"))
            self.assertEqual(page.active_tab.pending_keys, [])
            old = machine.terminal
            page.active_tab.layout_preference = "cols"
            new_dims = content_rect(page._partition()["terminal"])
            self.assertFalse(page._poll_app(app, paused=False))
            self.assertIsNot(machine.terminal, old)
            self.assertEqual(
                (machine.terminal.rows, machine.terminal.cols), new_dims
            )
            self.assertTrue(other.mailbox.empty())
        finally:
            page._stop_app()

    def test_forward_key_symbols_and_malformed_keys(self):
        _, page, _ = self.make_page_with_run()
        app = fake_app()
        page.active_tab.focus_pane = "terminal"
        self.assertFalse(page._forward_key(app, "\x01"))
        self.assertFalse(page._forward_key(app, "escape"))
        self.assertTrue(page._forward_key(app, " "))
        self.assertTrue(page._forward_key(app, "a"))
        self.assertTrue(page._forward_key(app, "enter"))
        self.assertEqual(page.active_tab.pending_keys, ["space", "a", "enter"])

    def test_stop_machine_true_idempotent_and_record_cleanup(self):
        machine = Machine(node=None)
        env = Env()
        body = parse_expr("('@app receive drop)")
        self.assertTrue(machine.spawn_actor(body, "@app", env))
        page = StudioPage()
        self.assertTrue(
            page._start_app(machine, env, parse_expr("(0 0 + drop)"), 3, 6)
        )
        actor = machine.actors["@app"]
        self.assertTrue(page._stop_app())
        self.assertTrue(page._stop_app())
        self.assertNotIn("@app", machine.actors)
        self.assertFalse(actor.thread.is_alive())
        self.assertTrue(actor.closed)
        self.assertFalse(page._enqueue_key("a"))

    def test_stop_machine_false_busy_thread_handled(self):
        machine = Machine(node=None)
        stop_event = threading.Event()

        def busy():
            while not stop_event.is_set():
                time.sleep(0.005)

        thread = threading.Thread(target=busy, daemon=True)
        thread.start()
        actor = Actor("@app", mailbox=queue.Queue(), thread=thread)
        with machine.lock:
            machine.actors["@app"] = actor
        page = StudioPage()
        page.active_tab.machine = machine
        page.active_tab.running = True
        page.active_tab.status = "running"
        page.active_tab.capture = io.StringIO()
        page.active_tab.stop_timeout = 0.05
        app = fake_app()
        try:
            started = time.monotonic()
            clean = page._stop_app(app)
            self.assertFalse(clean)
            self.assertLess(time.monotonic() - started, 1.0)
            self.assertTrue(thread.is_alive())
            self.assertEqual(page.active_tab.status, "stop_failed")
            self.assertEqual(page.active_tab.reason, "App did not stop cleanly.")
            self.assertFalse(page.active_tab.running)
            self.assertIn(
                ("App did not stop cleanly.", "error"), app.flashes
            )
        finally:
            stop_event.set()
            thread.join(timeout=1.0)
            with machine.lock:
                if machine.actors.get("@app") is actor:
                    del machine.actors["@app"]

    def test_actor_death_reports_stopped(self):
        machine = Machine(node=None)
        env = Env()
        self.assertTrue(
            machine.spawn_actor(parse_expr("(terminal.clear)"), "@app", env)
        )
        page = StudioPage()
        app = fake_app()
        self.assertTrue(
            page._start_app(machine, env, parse_expr("(0 0 + drop)"), 3, 6)
        )
        self.assertTrue(
            wait_until(
                lambda: "@app" not in machine.actors
                and not page.active_tab.worker.is_alive()
            )
        )
        self.assertTrue(page._poll_app(app, paused=False))
        self.assertFalse(page.active_tab.running)
        self.assertEqual(page.active_tab.reason, "App stopped.")
        self.assertIn(("App stopped.", "error"), app.flashes)
        stop_machine(machine, timeout=2.0)


class TerminalOperatorTests(unittest.TestCase):
    def test_terminal_ops_nil_and_invalid_input_nonfatal(self):
        machine = Machine(node=None)
        buffer = TerminalBuffer(3, 5)
        machine.attach_terminal(buffer)
        machine.run(parse_expr("(0 0 \"abc\" terminal.write)"), Env())
        self.assertTrue(buffer.grid[0][0].char == "a")
        machine.run(parse_expr("(0 0 0xff0000 () 1 terminal.style)"), Env())
        self.assertEqual(buffer.grid[0][0].fg, (255, 0, 0))
        self.assertTrue(buffer.grid[0][0].bold)
        machine.run(parse_expr("(0 1 \"Z\" terminal.write)"), Env())
        self.assertEqual(buffer.grid[0][1].char, "Z")
        self.assertIsNone(buffer.grid[0][1].fg)
        before = buffer.mutation_count
        machine.run(
            parse_expr('(0 0 "bad" () 1 terminal.style)'), Env()
        )
        self.assertEqual(buffer.mutation_count, before)
        self.assertEqual(buffer.grid[0][0].fg, (255, 0, 0))
        machine.run(parse_expr("(0 0 () terminal.write)"), Env())
        self.assertEqual(buffer.mutation_count, before)
        machine.run(parse_expr("(0 0 0xff terminal.style)"), Env())
        self.assertEqual(buffer.mutation_count, before)
        machine.run(parse_expr("(0 1 NIL NIL NIL terminal.style)"), Env())
        self.assertEqual(buffer.grid[0][1].char, "Z")
        self.assertEqual(buffer.grid[0][1].fg, None)
        self.assertFalse(buffer.grid[0][1].bold)
        before = buffer.mutation_count
        machine.run(parse_expr("(99 0 NIL NIL NIL terminal.style)"), Env())
        self.assertEqual(buffer.mutation_count, before + 1)
        machine.run(parse_expr("(terminal.clear)"), Env())
        self.assertEqual(buffer.grid[0][0].char, " ")
        machine.resize_terminal(2, 4)
        result = machine.run(parse_expr("(terminal.size)"), Env())
        self.assertEqual(result.head.value, 2)
        self.assertEqual(result.tail.value, 4)
        machine.attach_terminal(None)
        self.assertEqual(
            str(machine.run(parse_expr("(terminal.size)"), Env())), "nil"
        )


if __name__ == "__main__":
    unittest.main()
