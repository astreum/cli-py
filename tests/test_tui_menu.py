import re
import sys
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.banner import build_banner_lines
from modes.tui.model import App
from modes.tui.pages.menu import (
    HomeSnapshot,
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
        relay_ip_address="203.0.113.4",
        peers={
            "a": SimpleNamespace(
                total_network_upload=600_000,
                total_network_download=1_200_000,
            ),
            "b": SimpleNamespace(
                total_network_upload=400_000,
                total_network_download=300_000,
            ),
            "c": SimpleNamespace(
                total_network_upload=500_000,
                total_network_download=500_000,
            ),
        },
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
        self.now = datetime(2026, 12, 19, 9, 0, 0)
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
        page = MenuPage(clock=lambda: self.now)
        page.load_elements(app=app or self.app)
        return page, page.render()

    def text(self, app=None):
        _, lines = self.render(app)
        return "\n".join(visible(line) for line in lines)

    def test_dashboard_shows_latest_block_stats(self):
        text = self.text()
        self.assertNotIn("ASTREUM", text)
        self.assertIn("Hello", text)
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

    def test_network_card_shows_peers_traffic_and_relay(self):
        text = self.text()
        self.assertIn("NETWORK", text)
        self.assertIn("Peers", text)
        self.assertIn("Upload", text)
        self.assertIn("1.5 MB", text)
        self.assertIn("Download", text)
        self.assertIn("2.0 MB", text)
        self.assertIn("Relay", text)
        self.assertIn("203.0.113.4", text)
        self.assertNotIn("testnet", text)
        self.assertNotIn("Connected", text)
        self.assertNotIn("Offline", text)

    def test_network_card_relay_placeholder_when_unset(self):
        self.app.node.relay_ip_address = None
        text = self.text()
        self.assertIn("Relay", text)
        self.assertIn("Not set", text)

    def test_network_card_tolerates_peers_without_metrics(self):
        self.app.node.peers = {"a": 1, "b": 2}
        text = self.text()
        self.assertIn("Peers", text)
        self.assertIn("0 B", text)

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

    def test_latest_block_card_has_dot_globe_on_the_right(self):
        _, lines = self.render()
        plain = [visible(line) for line in lines]
        title_row = next(
            i for i, line in enumerate(plain) if "LATEST BLOCK" in line
        )
        bottom_row = next(
            i for i in range(title_row, len(plain)) if "\u2514" in plain[i]
        )
        card_rows = plain[title_row - 1 : bottom_row + 1]
        self.assertTrue(
            any(
                "\u2800" <= ch <= "\u28ff"
                for line in card_rows
                for ch in line
            )
        )
        height_row = next(
            line for line in card_rows if "#1,284,993" in line
        )
        globe_col = next(
            i for i, ch in enumerate(height_row) if "\u2800" <= ch <= "\u28ff"
        )
        self.assertGreater(
            globe_col, height_row.index("#1,284,993") + 10
        )

    def test_accounts_is_a_single_line_wide_strip_below_latest_block(self):
        _, lines = self.render()
        plain = [visible(line) for line in lines]
        latest_title = next(i for i, line in enumerate(plain) if "LATEST BLOCK" in line)
        accounts_row = next(i for i, line in enumerate(plain) if "4 Accounts" in line)
        self.assertGreater(accounts_row, latest_title)
        self.assertIn("on this node", plain[accounts_row])
        self.assertEqual(len(plain[accounts_row]), 67)
        self.assertNotIn("\u2502", plain[accounts_row])
        self.assertIn("STORAGE", "\n".join(plain[accounts_row + 1 :]))

    def test_side_cards_share_top_and_bottom_edges(self):
        _, lines = self.render()
        plain = [visible(line) for line in lines]
        title_row = next(
            i
            for i, line in enumerate(plain)
            if "STORAGE" in line and "NETWORK" in line
        )
        top_row = title_row - 1
        self.assertGreaterEqual(plain[top_row].count("\u250c"), 2)
        bottom_row = next(
            i
            for i in range(title_row, len(plain))
            if "\u2514" in plain[i] and "\u2518" in plain[i]
        )
        self.assertEqual(bottom_row - top_row, 7)
        for line in plain[top_row : bottom_row + 1]:
            self.assertEqual(len(line), 67)

    def test_narrow_pane_stacks_cards_within_width(self):
        app = make_app(pane_cols=40)
        _, lines = self.render(app)
        for line in lines:
            self.assertLessEqual(len(visible(line)), 40)
        text = "\n".join(visible(line) for line in lines)
        order = [
            text.index("LATEST BLOCK"),
            text.index("4 Accounts"),
            text.index("STORAGE"),
            text.index("NETWORK"),
        ]
        self.assertEqual(order, sorted(order))

    def test_heading_only_changes_when_returning_to_home(self):
        page, lines = self.render()
        self.assertEqual(page.title, "")
        self.assertIn(STYLES.heading + "Hello" + "\x1b[0m", lines[0])
        self.now = self.now + timedelta(seconds=30)
        page.load_elements(app=self.app)
        self.assertIn(STYLES.heading + "Hello" + "\x1b[0m", page.render()[0])
        page.on_enter()
        page.load_elements(app=self.app)
        self.assertIn(STYLES.heading + "Good Morning" + "\x1b[0m", page.render()[0])
        page.on_enter()
        page.load_elements(app=self.app)
        self.assertIn(STYLES.heading + "Hello" + "\x1b[0m", page.render()[0])

    def test_heading_follows_period_boundaries_on_return(self):
        self.now = datetime(2026, 12, 19, 1, 0, 0)
        page, lines = self.render()
        self.assertIn(STYLES.heading + "Hi" + "\x1b[0m", lines[0])
        page.on_enter()
        page.load_elements(app=self.app)
        self.assertIn(STYLES.heading + "Hi, Night Owl" + "\x1b[0m", page.render()[0])
        self.now = datetime(2026, 12, 19, 4, 0, 0)
        page.load_elements(app=self.app)
        self.assertIn(STYLES.heading + "Hi, Night Owl" + "\x1b[0m", page.render()[0])
        page.on_enter()
        page.load_elements(app=self.app)
        self.assertIn(STYLES.heading + "Hello" + "\x1b[0m", page.render()[0])

    def test_returning_to_home_from_another_page_advances_heading(self):
        app = make_app()
        page = MenuPage(clock=lambda: self.now)
        app.pages = {"menu": page, "settings": SimpleNamespace()}
        app.active_view = "menu"
        app.previous_view = None
        app.body_offset = 0
        app.flash_message = None
        app.flash_level = "info"
        page.load_elements(app=app)
        self.assertIn(STYLES.heading + "Hello" + "\x1b[0m", page.render()[0])
        app.go_to("settings", previous="menu")
        app.go_to("menu", previous="settings")
        page.load_elements(app=app)
        self.assertIn(STYLES.heading + "Good Morning" + "\x1b[0m", page.render()[0])
        app.go_to("menu", previous="menu")
        page.load_elements(app=app)
        self.assertIn(STYLES.heading + "Good Morning" + "\x1b[0m", page.render()[0])

    def test_first_boot_shows_welcome_home(self):
        self.app.first_boot = True
        page, lines = self.render()
        self.assertIn(STYLES.heading + "Welcome Home" + "\x1b[0m", lines[0])
        self.now = self.now + timedelta(seconds=30)
        page.load_elements(app=self.app)
        self.assertIn(STYLES.heading + "Welcome Home" + "\x1b[0m", page.render()[0])
        page.on_enter()
        page.load_elements(app=self.app)
        self.assertIn(STYLES.heading + "Hello" + "\x1b[0m", page.render()[0])

    def test_heading_shift_keeps_element_spans_aligned(self):
        page, lines = self.render()
        self.assertEqual(page.element_spans[0], (2, len(lines) - 1))

    def test_theme_change_invalidates_cached_home_lines(self):
        class AliveThread:
            def is_alive(self):
                return True

        page = MenuPage(clock=lambda: self.now)
        page.load_elements(app=self.app)
        page._thread = AliveThread()
        page.load_elements(app=self.app)
        first_key = page._lines_key
        self.assertIsNotNone(first_key)
        self.addCleanup(STYLES.apply_theme, "mono")
        STYLES.apply_theme("paper", "true")
        page.load_elements(app=self.app)
        self.assertNotEqual(page._lines_key, first_key)
        self.assertIn(
            f"{STYLES.heading}No block", "\n".join(page._card.lines)
        )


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
                self.wait_for(lambda: "1.5 MB" in self.snapshot_text(page))
            )
            self.app.node.peers["a"].total_network_upload = 1_600_000
            self.assertTrue(
                self.wait_for(lambda: "2.5 MB" in self.snapshot_text(page))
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

    def test_poll_reports_snapshot_version_once_until_render(self):
        page = MenuPage(refresh_interval=60.0)
        page._thread = mock.Mock()
        page._thread.is_alive.return_value = True
        with page._lock:
            page._snapshot = HomeSnapshot(accounts=4)
            page._snapshot_version = 1
        page.load_elements(app=self.app)
        self.assertEqual(page._drawn_snapshot_version, 1)
        self.assertFalse(page.poll(self.app, 100.0))

        with page._lock:
            page._snapshot = HomeSnapshot(accounts=7)
            page._snapshot_version = 2
        self.assertTrue(page.poll(self.app, 100.0))
        self.assertTrue(page.poll(self.app, 100.0))

        page.load_elements(app=self.app)
        text = "\n".join(visible(line) for line in page.render())
        self.assertIn("7 Accounts", text)
        self.assertEqual(page._drawn_snapshot_version, 2)
        self.assertFalse(page.poll(self.app, 100.0))

        page._thread.is_alive.return_value = False
        with page._lock:
            page._snapshot_version = 3
        self.assertFalse(page.poll(self.app, 100.0))

    def test_background_refresher_poll_dirty_flag_then_clear(self):
        page = MenuPage(refresh_interval=60.0)
        page.load_elements(app=self.app)
        page.start_refresher(self.app)
        try:
            self.assertTrue(
                self.wait_for(lambda: page.poll(self.app, time.monotonic()))
            )
            page.load_elements(app=self.app)
            self.assertFalse(page.poll(self.app, time.monotonic()))
        finally:
            page.stop_refresher()
        self.assertFalse(page.poll(self.app, time.monotonic()))


if __name__ == "__main__":
    unittest.main()
