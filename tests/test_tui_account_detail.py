import re
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from astreum import parse_astre_amount
from astreum.consensus.constants import TREASURY_ADDRESS
from astreum.consensus.transaction import TransactionCode
from astreum.consensus.transaction.auth import validator_account_address
from astreum.expression import ZERO32

from modes.tui.model import App
from modes.tui.pages.accounts.detail import (
    TAB_FIELDS,
    TX_TABS,
    AccountDetailPage,
    BodySnapshot,
    TreasurySnapshot,
    load_body_snapshot,
    load_treasury_snapshot,
)
from modes.tui.pages.accounts.list import AccountListPage
from modes.tui.styles import STYLES

WIDTH = 67
BLOCK_HASH = b"\x99" * 32
ADDRESS = b"\x33" * 32
TREASURY_ACCOUNT_OBJECT = object()


def visible(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def make_node():
    return SimpleNamespace(latest_block_hash=BLOCK_HASH)


def make_block(accounts=None, contact=None):
    return SimpleNamespace(
        height=42,
        chain_id=7,
        expr_id=BLOCK_HASH,
        accounts_hash=b"\x22" * 32,
        accounts=accounts,
        contact=contact,
    )


def make_account(
    balance=12345,
    counter=9,
    code_hash=b"\x01" * 32,
    data_hash=b"\x02" * 32,
    channels_hash=b"\x03" * 32,
    auth_algo=b"\x04" * 32,
    auth_key=b"\x05" * 32,
):
    return SimpleNamespace(
        balance=balance,
        counter=counter,
        code_hash=code_hash,
        data_hash=data_hash,
        channels_hash=channels_hash,
        auth_algo=auth_algo,
        auth_key=auth_key,
    )


def make_record(
    balance=500,
    bonds_root_hash=b"\x06" * 32,
    total_coupons_paid=100,
    issued=900,
    defaulted=50,
):
    return SimpleNamespace(
        balance=balance,
        bonds_root_hash=bonds_root_hash,
        total_coupons_paid=total_coupons_paid,
        issued=issued,
        defaulted=defaulted,
    )


class FakeAccounts:
    def __init__(self, mapping):
        self.mapping = mapping
        self.calls = []

    def get_account(self, address, node):
        self.calls.append(address)
        return self.mapping.get(address)


class DetailTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        (self.data_dir / "accounts").mkdir()
        self.private_key = ed25519.Ed25519PrivateKey.generate()
        self.private_bytes = self.private_key.private_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PrivateFormat.Raw,
            encryption_algorithm=serialization.NoEncryption(),
        )
        (self.data_dir / "accounts" / "alice.txt").write_text(
            "0x" + self.private_bytes.hex()
        )
        public_bytes = self.private_key.public_key().public_bytes(
            encoding=serialization.Encoding.Raw,
            format=serialization.PublicFormat.Raw,
        )
        self.public_key_hex = public_bytes.hex()
        self.address = validator_account_address(public_bytes)
        self.node = make_node()
        self.flashes = []
        self.app = SimpleNamespace(
            pane_cols=WIDTH,
            data_dir=self.data_dir,
            node=self.node,
            pages={},
            flash=lambda message, level="info": self.flashes.append((message, level)),
        )

    def make_ready_page(self, tab="Transfer", node=None, block=None, record=None):
        node = self.node if node is None else node
        account = make_account()
        treasury = SimpleNamespace(data=object())
        accounts = FakeAccounts(
            {self.address: account, TREASURY_ADDRESS: treasury}
        )
        block = make_block(accounts=accounts) if block is None else block
        if record is None:
            record = make_record()
        page = AccountDetailPage()
        page._start_worker = lambda *args, **kwargs: None
        page.open_account(self.app, "alice", self.public_key_hex)
        page.load_elements(app=self.app)
        with (
            patch(
                "modes.tui.pages.accounts.detail.get_block_from_storage",
                return_value=block,
            ),
            patch(
                "modes.tui.pages.accounts.detail.block_holder",
                return_value=object(),
            ),
            patch(
                "modes.tui.pages.accounts.detail.load_user_record",
                return_value=record,
            ),
        ):
            page._run_load(page._generation, node, page._target.address)
        if tab != "Transfer":
            index = TX_TABS.index(tab)
            for _ in range(index):
                page.handle_horizontal("right")
        return page

    def set_field(self, page, label, value):
        for element in page.elements[1:-1]:
            if element.label == label and element.input is not None:
                element.input = [value]
                return
        raise AssertionError(f"field not found: {label}")


class LoaderTests(DetailTestBase):
    def test_body_loader_copies_seven_account_fields(self):
        account = make_account()
        accounts = FakeAccounts({self.address: account})
        block = make_block(accounts=accounts)
        node = make_node()
        with (
            patch(
                "modes.tui.pages.accounts.detail.get_block_from_storage",
                return_value=block,
            ) as load_block,
            patch(
                "modes.tui.pages.accounts.detail.block_holder",
                return_value="holder",
            ),
        ):
            snapshot, loaded_block = load_body_snapshot(node, self.address)
        self.assertEqual(snapshot.status, "ready")
        self.assertEqual(snapshot.block_hash, BLOCK_HASH)
        self.assertEqual(snapshot.block_height, 42)
        self.assertEqual(snapshot.chain_id, 7)
        self.assertEqual(snapshot.balance, 12345)
        self.assertEqual(snapshot.counter, 9)
        self.assertEqual(snapshot.code_hash, b"\x01" * 32)
        self.assertEqual(snapshot.data_hash, b"\x02" * 32)
        self.assertEqual(snapshot.channels_hash, b"\x03" * 32)
        self.assertEqual(snapshot.auth_algo, b"\x04" * 32)
        self.assertEqual(snapshot.auth_key, b"\x05" * 32)
        self.assertIs(loaded_block, block)
        load_block.assert_called_once_with(node, BLOCK_HASH, contact="holder")

    def test_body_loader_uses_zero_root_without_scan(self):
        account = make_account(
            data_hash=ZERO32, channels_hash=ZERO32, auth_key=None
        )
        accounts = FakeAccounts({self.address: account})
        block = make_block(accounts=accounts)
        with (
            patch(
                "modes.tui.pages.accounts.detail.get_block_from_storage",
                return_value=block,
            ),
            patch(
                "modes.tui.pages.accounts.detail.block_holder",
                return_value=object(),
            ),
            patch(
                "astreum.storage.radix.get_all_from_radix_tree_with_blocks",
                side_effect=AssertionError("scan called"),
            ),
            patch(
                "astreum.consensus.transaction.treasury.bonds.load_user_bonds",
                side_effect=AssertionError("bond scan called"),
            ),
        ):
            snapshot, _ = load_body_snapshot(make_node(), self.address)
        self.assertEqual(snapshot.data_hash, ZERO32)
        self.assertEqual(snapshot.channels_hash, ZERO32)
        self.assertIsNone(snapshot.auth_key)

    def test_body_loader_handles_missing_block(self):
        node = SimpleNamespace(latest_block_hash=None)
        snapshot, block = load_body_snapshot(node, self.address)
        self.assertEqual(snapshot.status, "error")
        self.assertEqual(snapshot.error, "No block loaded.")
        self.assertIsNone(block)

    def test_body_loader_handles_missing_account(self):
        accounts = FakeAccounts({})
        block = make_block(accounts=accounts)
        with (
            patch(
                "modes.tui.pages.accounts.detail.get_block_from_storage",
                return_value=block,
            ),
            patch(
                "modes.tui.pages.accounts.detail.block_holder",
                return_value=object(),
            ),
        ):
            snapshot, _ = load_body_snapshot(make_node(), self.address)
        self.assertEqual(snapshot.status, "error")
        self.assertEqual(snapshot.error, "Account not found.")

    def test_treasury_loader_reads_user_record_only(self):
        block = make_block(accounts=FakeAccounts({TREASURY_ADDRESS: SimpleNamespace(data=object())}))
        record = make_record()
        with (
            patch(
                "modes.tui.pages.accounts.detail.load_user_record",
                return_value=record,
            ) as load_record,
            patch(
                "astreum.consensus.transaction.treasury.bonds.load_user_bonds",
                side_effect=AssertionError("bond scan called"),
            ),
        ):
            snapshot = load_treasury_snapshot(self.node, block, self.address)
        self.assertEqual(snapshot.status, "ready")
        self.assertEqual(snapshot.balance, 500)
        self.assertEqual(snapshot.bonds_root_hash, b"\x06" * 32)
        self.assertEqual(snapshot.total_coupons_paid, 100)
        self.assertEqual(snapshot.issued, 900)
        self.assertEqual(snapshot.defaulted, 50)
        self.assertEqual(load_record.call_count, 1)

    def test_treasury_absent_state(self):
        block = make_block(accounts=FakeAccounts({TREASURY_ADDRESS: SimpleNamespace(data=object())}))
        with patch(
            "modes.tui.pages.accounts.detail.load_user_record",
            return_value=None,
        ):
            snapshot = load_treasury_snapshot(self.node, block, self.address)
        self.assertEqual(snapshot.status, "absent")

    def test_worker_loads_body_before_treasury(self):
        page = AccountDetailPage()
        page._start_worker = lambda *args, **kwargs: None
        page.open_account(self.app, "alice", self.public_key_hex)
        body = BodySnapshot(status="ready", balance=1, counter=2, chain_id=7)
        block = make_block(accounts=FakeAccounts({}))
        treasury = TreasurySnapshot(status="ready", balance=3)
        events = []

        def fake_body(node, address):
            events.append("body")
            return body, block

        def fake_treasury(node, loaded_block, address):
            events.append(("treasury", page._body.status, page._treasury.status))
            return treasury

        with (
            patch(
                "modes.tui.pages.accounts.detail.load_body_snapshot",
                side_effect=fake_body,
            ),
            patch(
                "modes.tui.pages.accounts.detail.load_treasury_snapshot",
                side_effect=fake_treasury,
            ),
        ):
            page._run_load(page._generation, self.node, page._target.address)
        self.assertEqual(events[0], "body")
        self.assertEqual(events[1], ("treasury", "ready", "loading"))
        self.assertEqual(page._body, body)
        self.assertEqual(page._treasury, treasury)

    def test_treasury_error_keeps_body_visible(self):
        page = AccountDetailPage()
        page._start_worker = lambda *args, **kwargs: None
        page.open_account(self.app, "alice", self.public_key_hex)
        body = BodySnapshot(status="ready", balance=1, counter=2, chain_id=7)
        block = make_block(accounts=FakeAccounts({}))
        with (
            patch(
                "modes.tui.pages.accounts.detail.load_body_snapshot",
                return_value=(body, block),
            ),
            patch(
                "modes.tui.pages.accounts.detail.load_treasury_snapshot",
                return_value=TreasurySnapshot(status="error", error="Failed to load treasury."),
            ),
        ):
            page._run_load(page._generation, self.node, page._target.address)
        page.load_elements(app=self.app)
        text = "\n".join(visible(line) for line in page.render())
        self.assertIn("BODY DETAILS", text)
        self.assertIn("Failed to load treasury.", text)

    def test_initial_render_shows_loading_states(self):
        page = AccountDetailPage()
        page._start_worker = lambda *args, **kwargs: None
        page.open_account(self.app, "alice", self.public_key_hex)
        page.load_elements(app=self.app)
        with (
            patch(
                "modes.tui.pages.accounts.detail.load_body_snapshot",
                side_effect=AssertionError("render loaded body"),
            ),
            patch(
                "modes.tui.pages.accounts.detail.load_treasury_snapshot",
                side_effect=AssertionError("render loaded treasury"),
            ),
        ):
            text = "\n".join(visible(line) for line in page.render())
        self.assertIn("Loading body...", text)
        self.assertIn("Waiting for body...", text)

    def test_old_generation_does_not_overwrite_new_account(self):
        page = AccountDetailPage()
        page._start_worker = lambda *args, **kwargs: None
        page.open_account(self.app, "alice", self.public_key_hex)
        old_gen = page._generation
        page.open_account(self.app, "alice", self.public_key_hex)
        new_gen = page._generation
        body = BodySnapshot(status="ready", balance=1, counter=2, chain_id=7)
        block = make_block(accounts=FakeAccounts({}))
        with (
            patch(
                "modes.tui.pages.accounts.detail.load_body_snapshot",
                return_value=(body, block),
            ),
            patch(
                "modes.tui.pages.accounts.detail.load_treasury_snapshot",
                return_value=TreasurySnapshot(status="ready", balance=3),
            ),
        ):
            page._run_load(old_gen, self.node, page._target.address)
        self.assertEqual(page._body.status, "loading")
        self.assertEqual(page._treasury.status, "waiting")
        self.assertGreater(new_gen, old_gen)


class RenderTests(DetailTestBase):
    def test_body_card_renders_all_fields_and_wraps_hashes(self):
        page = self.make_ready_page()
        lines = [visible(line) for line in page.render()]
        text = "\n".join(lines)
        for label in (
            "BODY DETAILS",
            "Balance",
            "Counter",
            "Code Hash",
            "Data Hash",
            "Channels Hash",
            "Auth Algo",
            "Auth Key",
        ):
            self.assertIn(label, text)
        joined = "".join(
            re.sub(r"[\s\u2502]", "", line.replace("\u2502", ""))
            for line in lines
        )
        self.assertIn("0x" + ("01" * 32), joined)
        self.assertIn("0x" + ("02" * 32), joined)
        self.assertIn("0x" + ("03" * 32), joined)
        for line in lines:
            self.assertLessEqual(len(line), WIDTH)

    def test_treasury_card_renders_record_fields(self):
        page = self.make_ready_page()
        text = "\n".join(visible(line) for line in page.render())
        for label in (
            "TREASURY DETAILS",
            "Stake Balance",
            "Total Coupons Paid",
            "Issued",
            "Defaulted",
            "Bonds Root Hash",
        ):
            self.assertIn(label, text)

    def test_treasury_absent_renders_message(self):
        page = self.make_ready_page()
        page._treasury = TreasurySnapshot(status="absent")
        text = "\n".join(visible(line) for line in page.render())
        self.assertIn("No treasury record.", text)

    def test_tab_strip_contains_seven_types(self):
        page = self.make_ready_page()
        lines = [visible(line) for line in page.render()]
        text = "\n".join(
            line for line in lines if "Transfer" in line and "Claim" in line
        )
        positions = [text.index(label) for label in TX_TABS]
        self.assertEqual(positions, sorted(positions))
        self.assertEqual(
            TX_TABS,
            ("Transfer", "Deposit", "Issue", "Coupon", "Redeem", "Buy", "Claim"),
        )

    def test_send_section_is_subheading_tabs_then_form_card(self):
        page = self.make_ready_page()
        lines = [visible(line) for line in page.render()]
        sub_idx = next(
            i for i, line in enumerate(lines) if line.strip() == "Send a Transaction"
        )
        tab_idx = next(
            i for i, line in enumerate(lines) if "Transfer" in line and "Claim" in line
        )
        top_idx = next(
            i for i, line in enumerate(lines) if i > tab_idx and line.startswith("\u250c")
        )
        self.assertLess(sub_idx, tab_idx)
        self.assertEqual(top_idx, tab_idx + 3)
        self.assertEqual(len(lines[tab_idx - 1]), len(lines[tab_idx]))
        self.assertEqual(len(lines[tab_idx + 1]), len(lines[tab_idx]))
        text = "\n".join(lines)
        self.assertNotIn("SEND TRANSACTION", text)
        self.assertIn("[>] Send", text)
        self.assertNotIn("[+] Send", text)

    def test_selected_tab_uses_inverted_style(self):
        page = self.make_ready_page()
        rendered = page.render()
        text = "\n".join(rendered)
        self.assertIn(STYLES.selection_bold + " Transfer ", text)

    def test_claim_form_has_only_bond_id(self):
        page = self.make_ready_page(tab="Claim")
        labels = [element.label for element in page.elements]
        self.assertEqual(labels, ["Tx Type", "Bond Tx ID", "Send"])
        text = "\n".join(visible(line) for line in page.render())
        self.assertNotIn("Amount", text)


class NavigationTests(DetailTestBase):
    def test_left_right_switches_tabs_only_on_tab_strip(self):
        page = self.make_ready_page()
        page.index = 0
        self.assertTrue(page.handle_horizontal("right"))
        self.assertEqual(TX_TABS[page._active_tab], "Deposit")
        page.index = 1
        self.assertFalse(page.handle_horizontal("right"))
        self.assertEqual(TX_TABS[page._active_tab], "Deposit")
        page.index = 0
        self.assertTrue(page.handle_horizontal("left"))
        self.assertEqual(TX_TABS[page._active_tab], "Transfer")
        for _ in range(10):
            page.handle_horizontal("left")
        self.assertEqual(TX_TABS[page._active_tab], "Transfer")
        for _ in range(10):
            page.handle_horizontal("right")
        self.assertEqual(TX_TABS[page._active_tab], "Claim")

    def test_tab_switch_preserves_input_values(self):
        page = self.make_ready_page()
        self.set_field(page, "Recipient", "0x" + "11" * 32)
        self.set_field(page, "Amount", "5")
        page.index = 0
        page.handle_horizontal("right")
        page.index = 0
        page.handle_horizontal("left")
        labels = {element.label: element for element in page.elements[1:-1]}
        self.assertEqual(labels["Recipient"].input, ["0x" + "11" * 32])
        self.assertEqual(labels["Amount"].input, ["5"])

    def test_input_left_right_still_moves_text_cursor(self):
        page = self.make_ready_page()
        labels = {element.label: element for element in page.elements[1:-1]}
        recipient = labels["Recipient"]
        recipient.input = ["ab"]
        recipient.input_index = (0, 0)
        page.index = 1
        app = App.__new__(App)
        app.pages = {"account_detail": page}
        app.active_view = "account_detail"
        app.previous_view = None
        app.focus_region = "main"
        app.rail_index = None
        app.input_focus = True
        app.body_offset = 0
        app.pane_height = 10
        app.content_height = 30
        app.should_exit = False
        app.handle_special_key("M")
        self.assertEqual(recipient.input_index, (0, 1))
        self.assertEqual(TX_TABS[page._active_tab], "Transfer")

    def test_pages_navigation_clamps_at_ends(self):
        page = self.make_ready_page()
        last = len(page.elements) - 1
        page.index = last
        page.navigate(forward=True)
        self.assertEqual(page.index, last)
        page.index = 0
        page.navigate(forward=False)
        self.assertEqual(page.index, 0)

    def test_escape_returns_to_accounts(self):
        page = self.make_ready_page()
        app = App.__new__(App)
        app.pages = {"account_detail": page, "account_list": object()}
        app.active_view = "account_detail"
        app.previous_view = "account_list"
        app.focus_region = "main"
        app.input_focus = False
        app.body_offset = 0
        app.flash_message = None
        app.flash_level = "info"
        app.clear_flash()
        app.handle_return()
        self.assertEqual(app.active_view, "account_list")

    def test_account_cards_open_detail_page(self):
        page = AccountListPage()
        page.load_elements(app=self.app)
        self.assertIsNotNone(page.elements[2].action)

    def test_account_action_navigates_to_detail_view(self):
        detail = AccountDetailPage()
        detail._start_worker = lambda *args, **kwargs: None
        opened = []
        detail.open_account = lambda app, name, pub: opened.append((name, pub))
        self.app.pages = {"account_detail": detail}
        navigated = []

        def go_to(view, previous=None):
            navigated.append((view, previous))

        self.app.go_to = go_to
        list_page = AccountListPage()
        list_page.load_elements(app=self.app)
        list_page.elements[2].action(app=self.app)
        self.assertEqual(opened, [("alice", self.public_key_hex)])
        self.assertEqual(navigated, [("account_detail", "account_list")])


class AccountPollTests(DetailTestBase):
    def test_poll_reports_open_refresh_and_publications_then_clears_after_render(self):
        page = AccountDetailPage()
        page._start_worker = lambda *args, **kwargs: None
        page.load_elements(app=self.app)
        self.assertFalse(page.poll(self.app, 0))

        page.open_account(self.app, "alice", self.public_key_hex)
        self.assertTrue(page.poll(self.app, 0))
        page.render()
        self.assertFalse(page.poll(self.app, 0))

        generation = page._generation
        body = BodySnapshot(status="ready", balance=1, counter=2, chain_id=7)
        self.assertTrue(page._publish_body(generation, body))
        self.assertTrue(page.poll(self.app, 0))
        page.render()
        self.assertFalse(page.poll(self.app, 0))

        stale = generation - 1
        self.assertFalse(page._publish_body(stale, body))
        self.assertFalse(
            page._publish_treasury(
                stale, TreasurySnapshot(status="ready", balance=3)
            )
        )
        self.assertFalse(page.poll(self.app, 0))

        treasury = TreasurySnapshot(status="ready", balance=3)
        self.assertTrue(page._publish_treasury(generation, treasury))
        self.assertTrue(page.poll(self.app, 0))
        page.render()
        self.assertFalse(page.poll(self.app, 0))

        page._refresh(self.app)
        self.assertTrue(page.poll(self.app, 0))
        page.render()
        self.assertFalse(page.poll(self.app, 0))

    def test_snapshots_keeps_three_tuple_and_render_records_versions(self):
        page = self.make_ready_page()
        snapshots = page._snapshots()
        self.assertEqual(len(snapshots), 3)
        target, body, treasury = snapshots
        self.assertIsNotNone(target)
        with_version = page._snapshots_with_version()
        self.assertEqual(len(with_version), 4)
        self.assertIsInstance(with_version[3], int)
        self.assertIsNotNone(body)
        self.assertIsNotNone(treasury)
        page.render()
        self.assertEqual(page._rendered_version, page._content_version)
        self.assertFalse(page.poll(self.app, 0))


class SubmitTests(DetailTestBase):
    def submit(self, page, tab, values, send_side_effect=None):
        if page._active_tab != TX_TABS.index(tab):
            for _ in range(TX_TABS.index(tab) - page._active_tab):
                page.handle_horizontal("right")
        for label, value in values.items():
            if label == "Bond Type":
                for element in page.elements[1:-1]:
                    if element.label == label and element.options:
                        element.selected = element.options.index(value)
            else:
                self.set_field(page, label, value)
        sent = []
        if send_side_effect is None:
            def fake_send(node, tx):
                sent.append(tx)
                return b"\xab" * 32
            side_effect = fake_send
        else:
            side_effect = send_side_effect
        with patch(
            "modes.tui.pages.accounts.detail.send_transaction",
            side_effect=side_effect,
        ):
            page._submit(app=self.app)
        return sent

    def test_each_tab_builds_expected_transaction(self):
        bond_id = b"\x44" * 32
        recipient = b"\x11" * 32
        amount = parse_astre_amount("5")
        cases = [
            (
                "Transfer",
                {"Recipient": "0x" + recipient.hex(), "Amount": "5"},
                TransactionCode.TRANSFER,
                recipient,
                amount,
            ),
            ("Deposit", {"Amount": "5"}, TransactionCode.TREASURY_DEPOSIT, TREASURY_ADDRESS, amount),
            (
                "Issue",
                {"Amount": "5", "Bond Type": "Unsecured"},
                TransactionCode.TREASURY_ISSUE,
                TREASURY_ADDRESS,
                amount,
            ),
            (
                "Coupon",
                {"Bond Tx ID": "0x" + bond_id.hex(), "Amount": "5"},
                TransactionCode.TREASURY_COUPON,
                TREASURY_ADDRESS,
                amount,
            ),
            (
                "Redeem",
                {"Bond Tx ID": "0x" + bond_id.hex(), "Amount": "5"},
                TransactionCode.TREASURY_REDEEM,
                TREASURY_ADDRESS,
                amount,
            ),
            (
                "Buy",
                {"Bond Tx ID": "0x" + bond_id.hex(), "Amount": "5"},
                TransactionCode.TREASURY_BUY,
                TREASURY_ADDRESS,
                amount,
            ),
            (
                "Claim",
                {"Bond Tx ID": "0x" + bond_id.hex()},
                TransactionCode.TREASURY_CLAIM,
                TREASURY_ADDRESS,
                0,
            ),
        ]
        for tab, values, code, expected_recipient, expected_amount in cases:
            with self.subTest(tab=tab):
                page = self.make_ready_page(tab=tab)
                sent = self.submit(page, tab, values)
                self.assertEqual(len(sent), 1)
                tx = sent[0]
                self.assertEqual(tx.code, code)
                self.assertEqual(tx.recipient, expected_recipient)
                self.assertEqual(tx.amount, expected_amount)
                self.assertEqual(tx.sender, self.address)
                self.assertEqual(tx.counter, 9)
                self.assertEqual(tx.chain_id, 7)
                self.assertEqual(tx.base_fee, 1)
                self.assertEqual(tx.cost_limit, 0)
                self.assertIsNotNone(tx.signature)
                if tab == "Issue":
                    self.assertEqual(tx.data.head.value, 1)
                elif tab in ("Coupon", "Redeem", "Buy", "Claim"):
                    self.assertEqual(tx.data.head.value, bond_id)
                else:
                    self.assertIsNone(tx.data.head)

    def test_validation_rejects_bad_hex_and_amount(self):
        cases = [
            ("Transfer", {"Recipient": "zz", "Amount": "5"}, "Recipient"),
            ("Transfer", {"Recipient": "0x" + "11" * 32, "Amount": "abc"}, "amount"),
            ("Transfer", {"Recipient": "", "Amount": "5"}, "Recipient"),
            ("Deposit", {"Amount": "0"}, "Amount"),
            ("Coupon", {"Bond Tx ID": "0x12", "Amount": "5"}, "Bond Tx ID"),
        ]
        for tab, values, expected in cases:
            with self.subTest(tab=tab, values=values):
                page = self.make_ready_page(tab=tab)
                sent = self.submit(
                    page,
                    tab,
                    values,
                    send_side_effect=AssertionError("send called"),
                )
                self.assertEqual(sent, [])
                self.assertTrue(self.flashes)
                self.assertEqual(self.flashes[-1][1], "error")
                self.assertIn(expected.lower(), self.flashes[-1][0].lower())

    def test_send_success_flashes_hash_clears_active_inputs_and_refreshes(self):
        page = self.make_ready_page()
        self.set_field(page, "Recipient", "0x" + "11" * 32)
        self.set_field(page, "Amount", "5")
        generation = page._generation
        started = []
        page._start_worker = lambda *args, **kwargs: started.append(args)
        sent = self.submit(page, "Transfer", {})
        self.assertEqual(len(sent), 1)
        self.assertEqual(self.flashes[-1][1], "success")
        self.assertTrue(self.flashes[-1][0].startswith("Transaction sent: 0x"))
        labels = {element.label: element for element in page.elements[1:-1]}
        self.assertEqual(labels["Recipient"].input, [""])
        self.assertEqual(labels["Amount"].input, [""])
        self.assertGreater(page._generation, generation)
        self.assertTrue(started)

    def test_send_failure_flashes_error_and_keeps_inputs(self):
        page = self.make_ready_page()
        self.set_field(page, "Recipient", "0x" + "11" * 32)
        self.set_field(page, "Amount", "5")
        generation = page._generation

        def boom(node, tx):
            raise RuntimeError("node offline")

        sent = self.submit(page, "Transfer", {}, send_side_effect=boom)
        self.assertEqual(sent, [])
        self.assertEqual(self.flashes[-1][1], "error")
        self.assertIn("node offline", self.flashes[-1][0])
        labels = {element.label: element for element in page.elements[1:-1]}
        self.assertEqual(labels["Recipient"].input, ["0x" + "11" * 32])
        self.assertEqual(page._generation, generation)

    def test_send_blocked_until_body_ready(self):
        page = AccountDetailPage()
        page._start_worker = lambda *args, **kwargs: None
        page.open_account(self.app, "alice", self.public_key_hex)
        page.load_elements(app=self.app)
        self.set_field(page, "Recipient", "0x" + "11" * 32)
        self.set_field(page, "Amount", "5")
        with patch(
            "modes.tui.pages.accounts.detail.send_transaction",
            side_effect=AssertionError("send called"),
        ):
            page._submit(app=self.app)
        self.assertEqual(self.flashes[-1], ("Body details are not loaded yet.", "error"))


if __name__ == "__main__":
    unittest.main()
