import re
import sys
import unittest
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from astreum import format_astre_amount

from modes.tui.pages.storage import (
    StoragePage,
    format_bytes,
    format_discount_rate,
)
from modes.tui.styles import STYLES
from utils.tx_tracker import ClaimStats


def visible(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


class FakeTracker:
    def __init__(self, stats):
        self.value = stats

    def stats(self):
        return self.value


def provider_node():
    return SimpleNamespace(
        is_storage_provider=True,
        hot_storage_size=1_500,
        cold_storage_size=2_000_000,
        storage_claim_band=3,
        storage_claim_hash_rate=125.5,
        storage_claim_inclusion_delay=2,
        config=SimpleNamespace(
            cold_storage_path="/data/storage",
            hot_storage_limit=64_000_000,
            cold_storage_limit=3_300_000_000,
            storage_claim_fee_window=64,
        ),
    )


def page_text(app):
    page = StoragePage()
    page.load_elements(app=app)
    raw = "\n".join(line for element in page.elements for line in element.render())
    return page, visible(raw)


class FormatBytesTests(unittest.TestCase):
    def test_format_bytes(self):
        self.assertEqual(format_bytes(0), "0 B")
        self.assertEqual(format_bytes(999), "999 B")
        self.assertEqual(format_bytes(1_500), "1.5 KB")
        self.assertEqual(format_bytes(2_000_000), "2.0 MB")
        self.assertEqual(format_bytes(3_300_000_000), "3.3 GB")

    def test_discount_rate_formats_fraction_and_percent(self):
        self.assertEqual(
            format_discount_rate(0.0001),
            "0.00010000 /block (0.010000 %/block)",
        )

    def test_tiny_discount_rate_uses_scientific_notation(self):
        self.assertEqual(
            format_discount_rate(1e-9),
            "1.000e-09 /block (1.000e-07 %/block)",
        )


class StoragePageTests(unittest.TestCase):
    def setUp(self):
        self.stats = ClaimStats(
            sent=10,
            succeeded=6,
            failed=1,
            not_included=2,
            earned=1000,
            fees=100,
            check_window=64,
        )
        self.app = SimpleNamespace(node=provider_node(), tx_tracker=FakeTracker(self.stats))

    def row(self, text, label):
        return next(line for line in text.splitlines() if label in line)

    def test_page_shows_node_values(self):
        _, text = page_text(self.app)
        self.assertIn("On", self.row(text, "Long Term Provider"))
        self.assertIn("/data/storage", self.row(text, "Cold Storage Folder"))
        self.assertIn("1.5 KB / 64.0 MB", self.row(text, "Hot Storage"))
        self.assertIn("2.0 MB / 3.3 GB", self.row(text, "Cold Storage  "))
        self.assertIn("3", self.row(text, "Band"))
        self.assertIn("125.5 /s", self.row(text, "Hash Rate"))
        self.assertIn("2 blocks", self.row(text, "Inclusion Delay"))

    def test_page_shows_claim_worker_status(self):
        self.app.node.storage_claim_status = {
            "fair_interval": 1712,
            "queue_min_due": 26000,
            "next_due_eta_blocks": 120,
            "queue_len": 42,
            "in_flight": {
                "status": "pending",
                "sent_height": 25800,
                "age_blocks": 3,
                "attempts": 0,
            },
            "build_total": 2,
            "build_done": 1,
            "build_elapsed_s": 4.5,
            "last_drop_reason": "plan stale",
        }
        self.app.node.storage_claim_record_ema = 2.25
        self.app.node.storage_claim_proof_ema = 0.02
        self.app.node.storage_claim_pow_ema = 1.5
        _, text = page_text(self.app)
        self.assertIn("1712", self.row(text, "Fair Interval"))
        self.assertIn("#26000", self.row(text, "Next Due"))
        self.assertIn("~120 blocks", self.row(text, "Next Due"))
        self.assertTrue(self.row(text, "Queue Depth").rstrip().endswith("42"))
        self.assertIn("pending at #25800", self.row(text, "In-Flight"))
        self.assertIn("1/2", self.row(text, "Build"))
        self.assertIn("2.25 s", self.row(text, "Record Read"))
        self.assertIn("0.02 s / 1.50 s", self.row(text, "Proof / PoW"))
        self.assertIn("plan stale", self.row(text, "Last Drop"))

    def test_page_shows_claim_totals(self):
        _, text = page_text(self.app)
        self.assertTrue(self.row(text, "Sent").rstrip().endswith("10"))
        self.assertTrue(self.row(text, "Succeeded").rstrip().endswith("6"))
        self.assertTrue(self.row(text, "Failed").rstrip().endswith("1"))
        self.assertTrue(self.row(text, "Not Included").rstrip().endswith("2"))
        self.assertTrue(self.row(text, "Stale").rstrip().endswith("0"))
        self.assertTrue(self.row(text, "Waiting for Check").rstrip().endswith("1"))
        self.assertIn(format_astre_amount(1000), self.row(text, "Earned"))
        self.assertIn(format_astre_amount(100), self.row(text, "Fees Paid"))
        self.assertTrue(self.row(text, "Net").rstrip().endswith(format_astre_amount(900)))
        self.assertIn("Checks run 64 blocks after a claim is sent.", text)

    def test_page_shows_next_check_height(self):
        self.app.tx_tracker = FakeTracker(
            ClaimStats(sent=1, next_check_height=69065)
        )
        _, text = page_text(self.app)
        self.assertTrue(self.row(text, "Next Check").rstrip().endswith("#69065"))

    def test_page_shows_stale_and_waiting_excludes_stale(self):
        self.app.tx_tracker = FakeTracker(
            ClaimStats(sent=10, succeeded=6, failed=1, not_included=2, stale=1)
        )
        _, text = page_text(self.app)
        self.assertTrue(self.row(text, "Stale").rstrip().endswith("1"))
        self.assertTrue(self.row(text, "Waiting for Check").rstrip().endswith("0"))
        self.assertLess(text.index("Not Included"), text.index("Stale"))
        self.assertLess(text.index("Stale"), text.index("Waiting for Check"))

    def test_negative_net_has_minus(self):
        self.app.tx_tracker = FakeTracker(ClaimStats(sent=1, failed=1, fees=1500))
        _, text = page_text(self.app)
        self.assertTrue(self.row(text, "Net").rstrip().endswith("-" + format_astre_amount(1500)))

    def test_tracking_off_message(self):
        self.app.tx_tracker = None
        _, text = page_text(self.app)
        self.assertEqual(text.count("Tracking is off."), 2)
        self.assertNotIn("Waiting for Check", text)

    def test_page_draws_with_bare_node(self):
        app = SimpleNamespace(node=SimpleNamespace(config=SimpleNamespace()), tx_tracker=None)
        page, text = page_text(app)
        self.assertIn("Off", self.row(text, "Long Term Provider"))
        self.assertIn("Disabled", self.row(text, "Cold Storage Folder"))
        self.assertIn("Not measured", self.row(text, "Hash Rate"))
        page.render()

    def test_values_update_on_next_load(self):
        page, _ = page_text(self.app)
        self.app.tx_tracker.value = ClaimStats(sent=42)
        page.load_elements(app=self.app)
        text = visible(
            "\n".join(line for element in page.elements for line in element.render())
        )
        self.assertTrue(self.row(text, "Sent").rstrip().endswith("42"))

    def test_body_rows_use_theme_text_token(self):
        page, _ = page_text(self.app)
        rendered = "\n".join(
            line
            for element in page.elements
            if element.body is not None
            for line in element.render()
        )
        self.assertIn(STYLES.text, rendered)

    def test_page_has_no_selectable_element(self):
        page, _ = page_text(self.app)
        self.assertFalse(page.has_selectable())
        self.assertEqual(page.title, "Storage")


class StoragePageIndexTests(unittest.TestCase):
    def setUp(self):
        node = provider_node()
        node.latest_block = SimpleNamespace(height=12157)
        node.peers = {"a": 1, "b": 2}
        node.storage_index = {bytes(32): (0,), bytes([1]) * 32: (0, 1), bytes([2]) * 32: (1,)}
        node.storage_providers = [b"p0", b"p1"]
        node.index_requested = True
        node.startup_announce = "done"
        node.new_record_ids = [bytes(32)]
        self.app = SimpleNamespace(node=node, tx_tracker=None)

    def row(self, text, label):
        return next(line for line in text.splitlines() if line.strip().startswith(label))

    def test_index_section_shows_node_values(self):
        _, text = page_text(self.app)
        self.assertIn("INDEX", text)
        self.assertTrue(self.row(text, "Latest Block").rstrip().endswith("#12157"))
        self.assertTrue(self.row(text, "Peers").rstrip().endswith("2"))
        self.assertTrue(self.row(text, "Index Entries").rstrip().endswith("3"))
        self.assertTrue(self.row(text, "Known Providers").rstrip().endswith("2"))
        self.assertTrue(self.row(text, "Index Requested").rstrip().endswith("Yes"))
        self.assertTrue(self.row(text, "Startup Announce").rstrip().endswith("Done"))
        self.assertTrue(self.row(text, "New Records Queued").rstrip().endswith("1"))

    def test_latest_block_height_survives_a_block_reload(self):
        page = StoragePage()
        page.load_elements(app=self.app)
        self.app.node.latest_block = None
        page.load_elements(app=self.app)
        text = visible(
            "\n".join(line for element in page.elements for line in element.render())
        )
        self.assertTrue(self.row(text, "Latest Block").rstrip().endswith("#12157"))

    def test_index_section_comes_after_claim_worker(self):
        page, _ = page_text(self.app)
        headers = [element.label for element in page.elements if element.header]
        self.assertEqual(headers.index("INDEX"), headers.index("CLAIM WORKER") + 1)

    def test_startup_announce_states(self):
        node = self.app.node
        node.startup_announce = None
        _, text = page_text(self.app)
        self.assertTrue(self.row(text, "Startup Announce").rstrip().endswith("Waiting"))
        node.startup_announce = iter(())
        _, text = page_text(self.app)
        self.assertTrue(self.row(text, "Startup Announce").rstrip().endswith("Running"))

    def test_index_section_with_bare_node(self):
        app = SimpleNamespace(node=SimpleNamespace(config=SimpleNamespace()), tx_tracker=None)
        _, text = page_text(app)
        self.assertTrue(self.row(text, "Latest Block").rstrip().endswith("Not loaded"))
        self.assertTrue(self.row(text, "Peers").rstrip().endswith("0"))
        self.assertTrue(self.row(text, "Index Entries").rstrip().endswith("0"))
        self.assertTrue(self.row(text, "Known Providers").rstrip().endswith("0"))
        self.assertTrue(self.row(text, "Index Requested").rstrip().endswith("No"))
        self.assertTrue(self.row(text, "Startup Announce").rstrip().endswith("Off"))
        self.assertTrue(self.row(text, "New Records Queued").rstrip().endswith("Off"))


class StoragePageProfitabilityTests(unittest.TestCase):
    def make_node(self, balance=1_000_000_000):
        node = provider_node()
        node.storage_profitability = {
            "held_records": 84,
            "held_bytes": 1_092_000,
            "income_block": 1_092_000,
            "service_block": 1,
            "income_day": 1_714_440_000,
            "service_day": 1570,
            "stable_income_day": 1_000_000_000,
            "at_risk_income_day": 714_440_000,
            "lanes_at_risk": 3,
            "lane_losses": 2,
            "avg_lane_lifetime": 500,
            "avg_lane_lifetime_seconds": 27_500,
            "balance": balance,
            "growth": 0.1714,
            "discount_rate": 0.0001,
            "target_return": 0.0261,
            "verdict": "hitting" if balance else "no balance yet",
            "target_gap": 261,
            "face_value": 1460,
            "arrears": 10,
            "bond_price": 1_460_000,
            "target_runway": 5,
            "worst_runway": 3,
            "bond_rows": [
                {
                    "bond_id": b"\x11" * 32,
                    "face_value": 1460,
                    "coupon_per_block": 1,
                    "coupon_paid_until": 29_040,
                    "premium": 0,
                    "runway": 5,
                    "redemption_price": 1000,
                    "redemption_break_even": Fraction(1000, 1),
                    "expected_life": 500,
                    "redeem_cost": 50_000_000,
                    "net_gain": 499_000,
                    "redeem": True,
                }
            ],
            "proofs_budget": 1000,
        }
        node.storage_claim_bytes_per_claim = 300
        node.storage_blocks_per_day = 1570.0
        node.storage_claim_bid = 7
        node.latest_block = SimpleNamespace(height=29_035)
        node.config.storage_target_return = 0.0261
        node.config.storage_claim_poll_seconds = 2
        node.config.storage_bond_autopay = False
        return node

    def text(self, node):
        _, text = page_text(SimpleNamespace(node=node, tx_tracker=None))
        return text

    def row(self, text, label):
        return next(line for line in text.splitlines() if line.strip().startswith(label))

    def test_sections_render_every_row(self):
        node = self.make_node()
        text = self.text(node)
        for header in (
            "PROFITABILITY (CONFIG)",
            "PROFITABILITY (CURRENT)",
            "BOND AUTOMATION",
            "BOND BOOK",
        ):
            self.assertIn(header, text)
        for label in (
            "Target Return",
            "Profit Floor",
            "Cost / Claim",
            "Proofs / Claim",
            "Blocks / Day",
            "Discount Rate",
            "Held Records",
            "Held Bytes",
            "Income / Block",
            "Service / Block",
            "Income / Day",
            "Service / Day",
            "Stable Income / Day",
            "At-Risk Income / Day",
            "Lanes At Risk",
            "Lane Losses",
            "Avg Lane Lifetime",
            "Avg Lane Lifetime (s)",
            "Account Balance",
            "Balance Growth",
            "Verdict",
            "Target Gap",
            "Face Value",
            "Arrears",
            "Bond Price",
            "Autopay",
            "Runway Target",
            "Worst Runway",
        ):
            self.assertIn(label, text)

    def test_bond_book_renders_redeem_data(self):
        node = self.make_node()
        text = self.text(node)
        line = self.row(text, "11111111:")
        self.assertIn("face value", line)
        self.assertIn("coupon", line)
        self.assertIn("break-even 1000.0 blocks", line)
        self.assertIn("life 500 blocks", line)
        self.assertIn("redeem yes (cost 50 MA)", line)

    def test_no_open_bonds(self):
        node = self.make_node()
        node.storage_profitability["bond_rows"] = []
        text = self.text(node)
        self.assertIn("No open bonds.", text)

    def test_target_shows_per_day_and_per_year(self):
        node = self.make_node()
        text = self.text(node)
        line = self.row(text, "Target Return")
        per_year = ((1 + 0.0261 / 100) ** 365 - 1) * 100
        self.assertIn("0.0261 %/day", line)
        self.assertIn(f"{per_year:.2f} %/yr", line)

    def test_astre_rows_use_the_formatter(self):
        node = self.make_node()
        node.storage_profitability["income_day"] = 123_456_789
        node.storage_profitability["bond_price"] = 65_432_100
        text = self.text(node)
        self.assertIn(
            format_astre_amount(123_456_789), self.row(text, "Income / Day")
        )
        self.assertIn(
            format_astre_amount(65_432_100), self.row(text, "Bond Price")
        )

    def test_float_day_totals_from_release_0_66_6_still_render(self):
        node = self.make_node()
        node.storage_profitability["income_day"] = 123_456_789.5
        text = self.text(node)
        self.assertIn(
            format_astre_amount(123_456_789), self.row(text, "Income / Day")
        )

    def test_zero_balance_degrades(self):
        node = self.make_node(balance=0)
        text = self.text(node)
        self.assertIn("no balance yet", self.row(text, "Balance Growth"))
        self.assertIn("no balance yet", self.row(text, "Verdict"))

    def test_discount_rate_shows_both_views(self):
        node = self.make_node()
        text = self.text(node)
        self.assertIn(
            "0.00010000 /block (0.010000 %/block)",
            self.row(text, "Discount Rate"),
        )

    def test_missing_discount_rate_renders_placeholder(self):
        node = self.make_node()
        del node.storage_profitability["discount_rate"]
        text = self.text(node)
        self.assertIn("Not measured", self.row(text, "Discount Rate"))

    def test_missing_snapshot_renders_placeholders(self):
        node = self.make_node()
        node.storage_profitability = None
        text = self.text(node)
        self.assertIn("PROFITABILITY (CURRENT)", text)
        self.assertIn("Not measured", self.row(text, "Income / Block"))
        self.assertIn("Not measured", self.row(text, "Verdict"))


if __name__ == "__main__":
    unittest.main()
