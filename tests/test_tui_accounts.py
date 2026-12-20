import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.model import App
from modes.tui.pages.accounts.list import AccountListPage, load_accounts
from modes.tui.styles import STYLES

WIDTH = 67


def visible(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def make_app(data_dir):
    app = SimpleNamespace(pane_cols=WIDTH, data_dir=data_dir, flash=None)
    flashes = []
    app.flash = lambda message, level="info": flashes.append((message, level))
    app.flashes = flashes
    return app


class AccountListPageTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        (self.data_dir / "accounts").mkdir()

    def write_account(self, name):
        private_key = ed25519.Ed25519PrivateKey.generate()
        private_bytes = private_key.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
        (self.data_dir / "accounts" / f"{name}.txt").write_text(
            "0x" + private_bytes.hex()
        )

    def test_heading_is_just_accounts(self):
        page = AccountListPage()
        page.load_elements(app=make_app(self.data_dir))
        lines, _ = page.render_with_cursor()
        self.assertEqual(page.title, "Accounts")
        self.assertEqual(visible(lines[0]), "Accounts")

    def test_has_new_account_form_with_name_and_create_action(self):
        page = AccountListPage()
        page.load_elements(app=make_app(self.data_dir))
        self.assertEqual(page.elements[0].label, "Name")
        self.assertIsNotNone(page.elements[0].input)
        self.assertEqual(page.elements[1].label, "Create Account")
        self.assertIsNotNone(page.elements[1].action)
        lines = [visible(line) for line in page.render()]
        text = "\n".join(lines)
        self.assertIn("New", text)
        self.assertIn("[+] Create Account", text)
        self.assertNotIn("NEW ACCOUNT", text)
        self.assertIn("No accounts yet.", text)

    def test_form_is_an_outlined_card_with_new_input_and_button(self):
        page = AccountListPage()
        page.load_elements(app=make_app(self.data_dir))
        rendered = page.render()
        lines = [visible(line) for line in rendered]
        form_lines = lines[2:7]
        self.assertEqual(len(form_lines), 5)
        self.assertTrue(form_lines[0].startswith("\u250c"))
        self.assertTrue(form_lines[0].endswith("\u2510"))
        self.assertIn("New", form_lines[1])
        self.assertIn("[+] Create Account", form_lines[3])
        self.assertTrue(form_lines[4].startswith("\u2514"))
        self.assertTrue(form_lines[4].endswith("\u2518"))
        for line in rendered[2:7]:
            self.assertNotIn(STYLES.selection, line)
            self.assertEqual(len(visible(line)), WIDTH)

    def test_name_input_cursor_is_placed_on_the_value(self):
        page = AccountListPage()
        page.load_elements(app=make_app(self.data_dir))
        page.elements[0].input = ["alice"]
        page.elements[0].input_index = (0, 3)
        page.index = 0
        lines, cursor = page.render_with_cursor(cursor_active=True)
        name_row = next(
            index for index, line in enumerate(lines) if "alice" in visible(line)
        )
        self.assertEqual(cursor, (name_row, 5))

    def test_existing_accounts_render_as_cards(self):
        self.write_account("alice")
        page = AccountListPage()
        page.load_elements(app=make_app(self.data_dir))
        accounts = load_accounts(self.data_dir)
        self.assertEqual([name for name, _ in accounts], ["alice"])
        lines = [visible(line) for line in page.render()]
        text = "\n".join(lines)
        self.assertIn("alice", text)
        self.assertIn("0x" + accounts[0][1][:20], text)
        self.assertIn("\u250c", text)
        self.assertIn("\u2514", text)

    def test_public_key_follows_name_without_a_gap(self):
        self.write_account("alice")
        page = AccountListPage()
        page.load_elements(app=make_app(self.data_dir))
        lines = [visible(line) for line in page.render()]
        name_row = next(i for i, line in enumerate(lines) if "alice" in line)
        self.assertIn("0x", lines[name_row + 1])
        self.assertNotIn("\u2500", lines[name_row + 1])

    def test_focused_account_card_inverts_colors(self):
        self.write_account("alice")
        page = AccountListPage()
        page.load_elements(app=make_app(self.data_dir))
        page.index = 2
        rendered = page.render()
        text = "\n".join(rendered)
        self.assertIn(STYLES.selection_bold + "alice", text)
        self.assertIn(STYLES.selection + " " * WIDTH + "\x1b[0m", text)
        self.assertNotIn(STYLES.heading + "\u250c", text)

    def test_navigation_does_not_wrap_at_the_bottom_or_top(self):
        self.write_account("alice")
        self.write_account("bob")
        page = AccountListPage()
        page.load_elements(app=make_app(self.data_dir))
        last = len(page.elements) - 1
        page.index = last
        page.navigate(forward=True)
        self.assertEqual(page.index, last)
        page.index = 0
        page.navigate(forward=False)
        self.assertEqual(page.index, 0)

    def test_up_at_first_element_scrolls_back_to_heading_and_form(self):
        self.write_account("alice")
        page = AccountListPage()
        page.load_elements(app=make_app(self.data_dir))
        page.render_with_cursor()
        app = App.__new__(App)
        app.pages = {"account_list": page}
        app.active_view = "account_list"
        app.previous_view = None
        app.focus_region = "main"
        app.rail_index = None
        app.input_focus = False
        app.body_offset = 4
        app.pane_height = 10
        app.content_height = 30
        app.should_exit = False
        page.index = 0
        app.handle_special_key("A")
        self.assertEqual((page.index, app.body_offset), (0, 3))
        for _ in range(10):
            app.handle_special_key("A")
        self.assertEqual((page.index, app.body_offset), (0, 0))

    def test_account_cards_expose_open_action(self):
        self.write_account("alice")
        page = AccountListPage()
        page.load_elements(app=make_app(self.data_dir))
        self.assertIsNotNone(page.elements[2].action)


if __name__ == "__main__":
    unittest.main()
