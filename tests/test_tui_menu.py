import re
import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.banner import build_banner_lines
from modes.tui.model import App
from modes.tui.pages.menu import (
    MenuPage,
    block_discount_rate,
    format_fees,
    format_rate_percent,
    short_hash,
)
from modes.tui.styles import STYLES

HASH = bytes.fromhex("9f3ac0" + "00" * 27 + "c21e")


def visible(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


class BannerTests(unittest.TestCase):
    def test_full_banner_when_wide_and_tall(self):
        lines = build_banner_lines(80, 24)
        self.assertEqual(len(lines), 13)
        self.assertEqual(len(lines[0]), 67)

    def test_wordmark_when_narrow(self):
        self.assertEqual(visible(build_banner_lines(60, 24)[0]), "ASTREUM")

    def test_wordmark_when_short(self):
        self.assertEqual(visible(build_banner_lines(80, 18)[0]), "ASTREUM")

    def test_banner_threshold_boundaries(self):
        self.assertEqual(len(build_banner_lines(72, 20)), 13)
        self.assertEqual(len(build_banner_lines(71, 20)), 1)
        self.assertEqual(len(build_banner_lines(72, 19)), 1)


def make_block():
    return SimpleNamespace(
        height=1_284_993,
        transaction_count=3,
        total_base_fee=100_000,
        total_transaction_fee=200_000,
        total_storage_fee=900_000,
        previous_block=SimpleNamespace(
            statistics=SimpleNamespace(weighted_balance=1000, weighted_fees=1)
        ),
        statistics=SimpleNamespace(total_fees=0),
    )


def make_app(pane_cols=67):
    app = App.__new__(App)
    app.pane_cols = pane_cols
    app.window_rows = 24
    app.data_dir = None
    app.node = SimpleNamespace(
        config=SimpleNamespace(
            chain="test",
            hot_storage_limit=50_000_000,
            cold_storage_limit=None,
        ),
        hot_storage_size=4_200_000,
        cold_storage_size=1_100_000_000,
        is_connected=True,
        peers={"a": 1, "b": 2, "c": 3},
        latest_block_hash=HASH,
        latest_block=None,
    )
    return app


class HelperTests(unittest.TestCase):
    def test_short_hash_formats_bytes_and_strings(self):
        self.assertEqual(short_hash(HASH), "0x9f3ac0\u2026c21e")
        self.assertEqual(short_hash("0x" + HASH.hex()), "0x9f3ac0\u2026c21e")
        self.assertEqual(short_hash("abcd"), "0xabcd")
        self.assertEqual(short_hash(None), "")

    def test_format_rate_percent(self):
        self.assertEqual(format_rate_percent(0.0001), "0.010000 %/block")
        self.assertEqual(format_rate_percent(1e-9), "1.000e-07 %/block")
        self.assertEqual(format_rate_percent(None), "Not measured")

    def test_format_fees_sums_block_fees(self):
        self.assertEqual(format_fees(make_block()), "1.2 MA")

    def test_block_discount_rate_returns_rate(self):
        block = make_block()
        with mock.patch(
            "modes.tui.pages.menu.calculate_discount_rate", return_value=0.0001
        ):
            self.assertEqual(block_discount_rate(block, None), 0.0001)

    def test_block_discount_rate_error_is_none(self):
        with mock.patch(
            "modes.tui.pages.menu.calculate_discount_rate",
            side_effect=ZeroDivisionError,
        ):
            self.assertIsNone(block_discount_rate(make_block(), None))

    def test_block_discount_rate_zero_without_previous_stats_is_none(self):
        block = make_block()
        block.previous_block = None
        with mock.patch(
            "modes.tui.pages.menu.calculate_discount_rate", return_value=0.0
        ):
            self.assertIsNone(block_discount_rate(block, None))
        block.previous_block = SimpleNamespace(
            statistics=SimpleNamespace(weighted_balance=0)
        )
        with mock.patch(
            "modes.tui.pages.menu.calculate_discount_rate", return_value=0.0
        ):
            self.assertIsNone(block_discount_rate(block, None))


class MenuPageTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app()
        self.block = make_block()
        self.fetch = mock.patch(
            "modes.tui.pages.menu.get_block_from_storage", return_value=self.block
        )
        self.fetch_mock = self.fetch.start()
        self.addCleanup(self.fetch.stop)
        for target, kwargs in (
            ("modes.tui.pages.menu.block_holder", {"return_value": "contact"}),
            (
                "modes.tui.pages.menu.calculate_discount_rate",
                {"return_value": 0.0001},
            ),
            (
                "modes.tui.pages.menu.load_accounts",
                {"return_value": [("a", "1"), ("b", "2"), ("c", "3"), ("d", "4")]},
            ),
        ):
            patcher = mock.patch(target, **kwargs)
            patcher.start()
            self.addCleanup(patcher.stop)

    def render(self, app=None):
        page = MenuPage()
        page.load_elements(app=app or self.app)
        return page, page.render()

    def text(self, app=None):
        _, lines = self.render(app)
        return "\n".join(visible(line) for line in lines)

    def test_dashboard_shows_latest_block_stats(self):
        text = self.text()
        self.assertIn("ASTREUM", text)
        self.assertIn("LATEST BLOCK", text)
        self.assertIn("#1,284,993", text)
        self.assertIn("0x9f3ac0\u2026c21e", text)
        self.assertIn("Discount Rate", text)
        self.assertIn("0.010000 %/block", text)
        self.assertIn("Transactions", text)
        self.assertIn("Total Fees", text)
        self.assertIn("1.2 MA", text)

    def test_accounts_card_is_inverted_cream(self):
        _, lines = self.render()
        account_line = next(line for line in lines if "4 Accounts" in visible(line))
        self.assertIn(STYLES.selection, account_line)
        self.assertIn(STYLES.selection_bold + "4 Accounts", account_line)
        footnote = next(line for line in lines if "on this node" in visible(line))
        self.assertIn(STYLES.selection_muted + "on this node", footnote)

    def test_storage_card_shows_usage(self):
        text = self.text()
        self.assertIn("STORAGE", text)
        self.assertIn("Hot Storage", text)
        self.assertIn("4.2 MB / 50.0 MB", text)
        self.assertIn("Cold Storage", text)
        self.assertIn("1.1 GB / Not set", text)

    def test_network_card_shows_chain_peers_status(self):
        text = self.text()
        self.assertIn("NETWORK", text)
        self.assertIn("\u25cf testnet", text)
        self.assertIn("Peers", text)
        self.assertIn("Connected", text)
        self.app.node.is_connected = False
        self.assertIn("Offline", self.text())

    def test_page_has_no_old_menu_or_banner(self):
        page, lines = self.render()
        text = "\n".join(visible(line) for line in lines)
        self.assertFalse(page.has_selectable())
        self.assertEqual(len(page.elements), 1)
        self.assertFalse(hasattr(page, "banner"))
        for removed in ("List Accounts", "Create Transaction", "Quit", "Search"):
            self.assertNotIn(removed, text)

    def test_block_is_cached_per_hash(self):
        page = MenuPage()
        page.load_elements(app=self.app)
        page.load_elements(app=self.app)
        self.assertEqual(self.fetch_mock.call_count, 1)
        self.app.node.latest_block_hash = b"\x02" * 32
        page.load_elements(app=self.app)
        self.assertEqual(self.fetch_mock.call_count, 2)

    def test_block_fetch_failure_shows_placeholders(self):
        self.fetch_mock.side_effect = RuntimeError("boom")
        text = self.text()
        self.assertIn("No block", text)
        self.assertIn("Not measured", text)

    def test_missing_hash_shows_placeholders_without_fetch(self):
        self.app.node.latest_block_hash = None
        text = self.text()
        self.assertIn("No block", text)
        self.assertIn("Not measured", text)
        self.fetch_mock.assert_not_called()

    def test_missing_discount_rate_shows_not_measured(self):
        with mock.patch(
            "modes.tui.pages.menu.calculate_discount_rate", return_value=None
        ):
            text = self.text()
        self.assertIn("Not measured", text)

    def test_single_account_is_singular(self):
        with mock.patch(
            "modes.tui.pages.menu.load_accounts",
            return_value=[("only", "0")],
        ):
            text = self.text()
        self.assertIn("1 Account", text)
        self.assertNotIn("1 Accounts", text)

    def test_wide_pane_puts_latest_block_beside_accounts(self):
        _, lines = self.render()
        row = next(line for line in lines if "LATEST BLOCK" in visible(line))
        self.assertIn("ACCOUNTS", visible(row))

    def test_narrow_pane_stacks_cards_within_width(self):
        app = make_app(pane_cols=40)
        _, lines = self.render(app)
        for line in lines:
            self.assertLessEqual(len(visible(line)), 40)
        text = "\n".join(visible(line) for line in lines)
        order = [
            text.index("LATEST BLOCK"),
            text.index("ACCOUNTS"),
            text.index("STORAGE"),
            text.index("NETWORK"),
        ]
        self.assertEqual(order, sorted(order))


class HomeRefresherThreadTests(unittest.TestCase):
    def setUp(self):
        self.app = make_app()
        self.block = make_block()
        self.fetch = mock.patch(
            "modes.tui.pages.menu.get_block_from_storage",
            return_value=self.block,
        ).start()
        self.addCleanup(mock.patch.stopall)
        mock.patch(
            "modes.tui.pages.menu.block_holder", return_value="contact"
        ).start()
        mock.patch(
            "modes.tui.pages.menu.calculate_discount_rate", return_value=0.0001
        ).start()
        self.accounts = mock.patch(
            "modes.tui.pages.menu.load_accounts",
            return_value=[("a", "1"), ("b", "2"), ("c", "3"), ("d", "4")],
        ).start()

    def snapshot_text(self, page):
        page.load_elements(app=self.app)
        return "\n".join(visible(line) for line in page.render())

    def wait_for(self, predicate, timeout=2.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return True
            time.sleep(0.005)
        return False

    def test_background_refresher_populates_the_homepage(self):
        page = MenuPage(refresh_interval=0.01)
        page.start_refresher(self.app)
        try:
            self.assertTrue(
                self.wait_for(lambda: "4 Accounts" in self.snapshot_text(page))
            )
            text = self.snapshot_text(page)
            self.assertIn("LATEST BLOCK", text)
            self.assertIn("0.010000 %/block", text)
        finally:
            page.stop_refresher()

    def test_background_refresher_picks_up_changes(self):
        page = MenuPage(refresh_interval=0.01)
        page.start_refresher(self.app)
        try:
            self.assertTrue(
                self.wait_for(lambda: "Connected" in self.snapshot_text(page))
            )
            self.app.node.is_connected = False
            self.assertTrue(
                self.wait_for(lambda: "Offline" in self.snapshot_text(page))
            )
        finally:
            page.stop_refresher()

    def test_rendering_uses_cached_lines_without_main_thread_refresh(self):
        page = MenuPage(refresh_interval=60.0)
        page.start_refresher(self.app)
        try:
            self.assertTrue(
                self.wait_for(lambda: "4 Accounts" in self.snapshot_text(page))
            )
            before = self.accounts.call_count
            for _ in range(20):
                page.load_elements(app=self.app)
                page.render()
            self.assertEqual(self.accounts.call_count, before)
        finally:
            page.stop_refresher()

    def test_stop_refresher_ends_the_background_thread(self):
        page = MenuPage(refresh_interval=60.0)
        page.start_refresher(self.app)
        thread = page._thread
        self.assertTrue(thread.is_alive())
        page.stop_refresher()
        self.assertFalse(thread.is_alive())

    def test_start_refresher_is_idempotent(self):
        page = MenuPage(refresh_interval=60.0)
        page.start_refresher(self.app)
        try:
            thread = page._thread
            page.start_refresher(self.app)
            self.assertIs(page._thread, thread)
        finally:
            page.stop_refresher()


if __name__ == "__main__":
    unittest.main()
