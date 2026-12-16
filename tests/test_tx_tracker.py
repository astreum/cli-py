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

from astreum.consensus.models.receipt import STATUS_FAILED, STATUS_SUCCESS, Receipt
from astreum.consensus.transaction import TransactionCode
from astreum.consensus.transaction.auth import validator_account_address

from utils.tx_tracker import (
    MAX_CHECKS_PER_PASS,
    SENT_FILE_NAME,
    TRACKED_FILE_NAME,
    TX_CHECK_STRIDE,
    TX_CHECK_WINDOW,
    ClaimStats,
    TransactionTracker,
    start_transaction_tracker,
)

KEY = bytes(range(32))
OTHER = bytes(range(1, 33))
# A storage claim is sent from the account that the key controls, not from
# the raw public key.
CLAIM_SENDER = validator_account_address(KEY)
OTHER_SENDER = validator_account_address(OTHER)
CLAIM = int(TransactionCode.STORAGE_PAYMENT)
TRANSFER = int(TransactionCode.TRANSFER)
SENT_HEADER = "tx_hash,sender,recipient,code,sent_height,sent_time"
TRACKED_HEADER = (
    "tx_hash,sender,recipient,code,sent_height,result,block_hash,"
    "transaction_fee,data_fee,storage_fee,mint"
)
BLOCK_HASH = bytes([0xBB]) * 32


def tx_hash(n):
    return n.to_bytes(32, "big")


def sent_line(n, *, sender=CLAIM_SENDER, code=CLAIM, sent_height=5):
    recipient = bytes(32)
    return f"{tx_hash(n).hex()},{sender.hex()},{recipient.hex()},{code},{sent_height},1700000000\n"


def tracked_stale_line(n, *, sent_height=5, sender=CLAIM_SENDER, code=CLAIM):
    recipient = bytes(32)
    return (
        f"{tx_hash(n).hex()},{sender.hex()},{recipient.hex()},{code},"
        f"{sent_height},stale,,0,0,0,0\n"
    )


def receipt(n, *, status=STATUS_SUCCESS, mint=100):
    return Receipt(
        tx_hash(n),
        base_fee=1,
        storage_fee=3,
        data_fee=2,
        execution_fee=0,
        status=status,
        mint=mint,
    )


class TrackerTestCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.data_dir = Path(self._tmp.name)
        self.sent_path = self.data_dir / SENT_FILE_NAME
        self.tracked_path = self.data_dir / TRACKED_FILE_NAME
        self.node = SimpleNamespace(
            latest_block=SimpleNamespace(height=15),
            config=SimpleNamespace(storage_claim_fee_window=10),
            storage_public_key_bytes=KEY,
            logger=mock.Mock(),
        )
        find = mock.patch("utils.tx_tracker.find_transactions")
        self.find = find.start()
        self.addCleanup(find.stop)
        self.find.return_value = [(SimpleNamespace(block_hash=BLOCK_HASH), [])]
        get = mock.patch("utils.tx_tracker.get_receipt")
        self.get_receipt = get.start()
        self.addCleanup(get.stop)
        self.get_receipt.side_effect = lambda node, block_hash, h: receipt(
            int.from_bytes(h, "big")
        )
        reach = mock.patch(
            "utils.tx_tracker.find_block_by_height", return_value=SimpleNamespace(height=5)
        )
        self.find_block = reach.start()
        self.addCleanup(reach.stop)

    def write_sent(self, *lines, header=True):
        text = (SENT_HEADER + "\n" if header else "") + "".join(lines)
        self.sent_path.write_text(text, encoding="utf-8", newline="")

    def append_sent(self, text):
        with open(self.sent_path, "a", encoding="utf-8", newline="") as f:
            f.write(text)

    def tracked_lines(self):
        return self.tracked_path.read_text(encoding="utf-8").splitlines()

    def tracker(self, **kwargs):
        kwargs.setdefault("check_window", 10)
        return TransactionTracker(self.node, self.data_dir, **kwargs)


class CheckDueTests(TrackerTestCase):
    def test_not_due_before_first_stride_is_not_checked(self):
        self.node.latest_block.height = 12
        self.write_sent(sent_line(1, sent_height=5))
        self.assertEqual(self.tracker().check_due(), 0)
        self.find.assert_not_called()

    def test_due_row_searches_from_head_to_sent_height(self):
        self.write_sent(sent_line(1, sent_height=5))
        self.tracker().check_due()
        self.find.assert_called_once_with(
            self.node, [tx_hash(1) + b"\x00" * 128], start_height=15, end_height=5, limit=1
        )

    def test_first_check_at_sent_plus_stride_and_not_before(self):
        self.find.return_value = []
        self.write_sent(sent_line(1, sent_height=5))
        tracker = self.tracker(check_window=32)
        self.node.latest_block.height = 12
        self.assertEqual(tracker.check_due(), 0)
        self.find.assert_not_called()
        self.node.latest_block.height = 13
        self.assertEqual(tracker.check_due(), 0)
        self.find.assert_called_once_with(
            self.node, [tx_hash(1) + b"\x00" * 128], start_height=13, end_height=5, limit=1
        )

    def test_stride_checks_and_final_deadline_check(self):
        self.find.return_value = []
        self.write_sent(sent_line(1, sent_height=5))
        tracker = self.tracker(check_window=32)
        for height in range(13, 37):
            self.node.latest_block.height = height
            self.assertEqual(tracker.check_due(), 0)
            expected = len({13, 21, 29} & set(range(13, height + 1)))
            self.assertEqual(self.find.call_count, expected)
        self.node.latest_block.height = 37
        self.assertEqual(tracker.check_due(), 1)
        self.assertEqual(self.find.call_count, 4)
        self.assertEqual(
            [call.kwargs["start_height"] for call in self.find.call_args_list],
            [13, 21, 29, 37],
        )
        self.assertTrue(self.tracked_lines()[-1].endswith(",5,not_included,,0,0,0,0"))

    def test_next_check_height_tracks_stride_and_deadline(self):
        self.write_sent(sent_line(1, sent_height=5), sent_line(2, sent_height=8))
        tracker = self.tracker()
        self.node.latest_block.height = 12
        self.assertEqual(tracker.stats().next_check_height, 13)
        self.find.return_value = []
        self.node.latest_block.height = 13
        self.assertEqual(tracker.check_due(), 0)
        self.assertEqual(tracker.stats().next_check_height, 15)
        self.node.latest_block.height = 15
        self.assertEqual(tracker.check_due(), 1)
        self.assertEqual(tracker.stats().next_check_height, 16)

    def test_defaults_are_64_and_8(self):
        self.assertEqual(TX_CHECK_WINDOW, 64)
        self.assertEqual(TX_CHECK_STRIDE, 8)
        self.write_sent(sent_line(1, sent_height=5))
        tracker = TransactionTracker(self.node, self.data_dir)
        self.assertEqual(tracker.stats().check_window, 64)
        self.assertEqual(tracker.stats().next_check_height, 13)

    def test_check_window_and_stride_validation(self):
        self.write_sent(sent_line(1, sent_height=5))
        self.node.latest_block.height = 5
        clamped = TransactionTracker(
            self.node, self.data_dir, check_window=0, check_stride=-3
        )
        self.assertEqual(clamped.stats().check_window, 1)
        self.assertEqual(clamped.stats().next_check_height, 6)
        fallback = TransactionTracker(
            self.node, self.data_dir, check_window="bad", check_stride=None
        )
        self.assertEqual(fallback.stats().check_window, 64)
        self.assertEqual(fallback.stats().next_check_height, 13)

    def test_next_check_height_ignores_non_claims(self):
        self.write_sent(sent_line(1, code=TRANSFER, sent_height=5))
        self.assertIsNone(self.tracker().stats().next_check_height)

    def test_next_check_height_skips_past_deadline_and_stale_rows(self):
        self.write_sent(
            sent_line(1, sent_height=5),
            sent_line(2, sent_height=15),
            sent_line(3, sent_height=10),
        )
        self.tracked_path.write_text(
            TRACKED_HEADER + "\n" + tracked_stale_line(3, sent_height=10),
            encoding="utf-8",
            newline="",
        )
        self.node.latest_block.height = 20
        tracker = self.tracker()
        self.assertEqual(tracker.stats().sent, 3)
        self.assertEqual(tracker.stats().stale, 1)
        self.assertEqual(tracker.stats().next_check_height, 23)
        self.assertEqual(tracker.check_due(), 1)
        self.find.assert_not_called()
        self.find_block.assert_not_called()
        self.get_receipt.assert_not_called()
        self.assertEqual(tracker.stats().stale, 2)
        self.assertEqual(tracker.stats().next_check_height, 23)

    def test_success_writes_row_and_counts(self):
        self.write_sent(sent_line(1))
        tracker = self.tracker()
        self.assertEqual(tracker.check_due(), 1)
        lines = self.tracked_lines()
        self.assertEqual(lines[0], TRACKED_HEADER)
        self.assertEqual(
            lines[-1],
            f"{tx_hash(1).hex()},{CLAIM_SENDER.hex()},{bytes(32).hex()},{CLAIM},5,"
            f"success,{BLOCK_HASH.hex()},1,2,3,100",
        )
        self.get_receipt.assert_called_once_with(self.node, BLOCK_HASH, tx_hash(1))
        stats = tracker.stats()
        self.assertEqual(
            (stats.sent, stats.succeeded, stats.earned, stats.fees, stats.net, stats.waiting),
            (1, 1, 100, 6, 94, 0),
        )

    def test_failed_receipt_counts_failed(self):
        self.get_receipt.side_effect = None
        self.get_receipt.return_value = receipt(1, status=STATUS_FAILED, mint=0)
        self.write_sent(sent_line(1))
        tracker = self.tracker()
        self.assertEqual(tracker.check_due(), 1)
        self.assertIn(",failed,", self.tracked_lines()[-1])
        stats = tracker.stats()
        self.assertEqual((stats.failed, stats.succeeded, stats.earned, stats.fees), (1, 0, 0, 6))
        self.assertEqual(stats.net, -6)

    def test_not_found_counts_not_included(self):
        self.find.return_value = []
        self.write_sent(sent_line(1))
        tracker = self.tracker()
        self.assertEqual(tracker.check_due(), 1)
        self.assertTrue(self.tracked_lines()[-1].endswith(",5,not_included,,0,0,0,0"))
        self.get_receipt.assert_not_called()
        self.find_block.assert_called_once_with(
            self.node, starting_block=self.node.latest_block, target_height=5
        )
        stats = tracker.stats()
        self.assertEqual((stats.not_included, stats.fees, stats.waiting), (1, 0, 0))

    def test_receipt_none_retries_next_stride(self):
        self.get_receipt.side_effect = None
        self.get_receipt.return_value = None
        self.write_sent(sent_line(1))
        tracker = self.tracker(check_window=32)
        self.node.latest_block.height = 13
        self.assertEqual(tracker.check_due(), 0)
        self.assertFalse(self.tracked_path.exists())
        self.assertEqual(tracker.stats().waiting, 1)
        self.get_receipt.return_value = receipt(1)
        self.node.latest_block.height = 21
        self.assertEqual(tracker.check_due(), 1)
        self.assertEqual(tracker.stats().succeeded, 1)

    def test_receipt_none_at_deadline_becomes_stale(self):
        self.get_receipt.side_effect = None
        self.get_receipt.return_value = None
        self.write_sent(sent_line(1))
        tracker = self.tracker()
        self.assertEqual(tracker.check_due(), 1)
        self.assertTrue(self.tracked_lines()[-1].endswith(",5,stale,,0,0,0,0"))
        self.get_receipt.assert_called_once()
        stats = tracker.stats()
        self.assertEqual((stats.stale, stats.failed, stats.waiting), (1, 0, 0))

    def test_lookup_error_retries(self):
        self.find.side_effect = ValueError("block not found")
        self.write_sent(sent_line(1))
        tracker = self.tracker(check_window=32)
        self.node.latest_block.height = 13
        self.assertEqual(tracker.check_due(), 0)
        self.node.logger.warning.assert_called()
        self.find.side_effect = None
        self.node.latest_block.height = 21
        self.assertEqual(tracker.check_due(), 1)
        self.assertEqual(len(self.tracked_lines()), 2)

    def test_past_deadline_row_is_stale_without_lookups(self):
        self.write_sent(sent_line(1, sent_height=5))
        self.node.latest_block.height = 16
        tracker = self.tracker()
        self.assertEqual(tracker.check_due(), 1)
        self.find.assert_not_called()
        self.find_block.assert_not_called()
        self.get_receipt.assert_not_called()
        self.assertTrue(self.tracked_lines()[-1].endswith(",5,stale,,0,0,0,0"))
        stats = tracker.stats()
        self.assertEqual((stats.sent, stats.stale, stats.not_included), (1, 1, 0))
        self.assertEqual((stats.waiting, stats.next_check_height), (0, None))

    def test_stale_tracked_row_is_loaded_and_not_rechecked(self):
        self.write_sent(sent_line(1, sent_height=5))
        self.tracked_path.write_text(
            TRACKED_HEADER + "\n" + tracked_stale_line(1, sent_height=5),
            encoding="utf-8",
            newline="",
        )
        self.node.latest_block.height = 16
        tracker = self.tracker()
        stats = tracker.stats()
        self.assertEqual((stats.sent, stats.stale, stats.not_included), (1, 1, 0))
        self.assertEqual((stats.waiting, stats.next_check_height), (0, None))
        self.assertEqual(tracker.check_due(), 0)
        self.find.assert_not_called()
        self.find_block.assert_not_called()
        self.get_receipt.assert_not_called()
        lines = self.tracked_lines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(len(TRACKED_HEADER.split(",")), 11)
        self.assertEqual(len(lines[-1].split(",")), 11)

    def test_stale_row_persists_across_restart(self):
        self.write_sent(sent_line(1, sent_height=5))
        self.node.latest_block.height = 16
        first = self.tracker()
        self.assertEqual(first.check_due(), 1)
        before = first.stats()
        self.find.reset_mock()
        self.find_block.reset_mock()
        self.get_receipt.reset_mock()
        second = self.tracker()
        self.assertEqual(second.stats(), before)
        self.assertEqual(second.check_due(), 0)
        self.find.assert_not_called()
        self.find_block.assert_not_called()
        self.get_receipt.assert_not_called()
        self.assertEqual(len(self.tracked_lines()), 2)

    def test_restart_does_not_count_twice(self):
        self.write_sent(sent_line(1))
        first = self.tracker()
        first.check_due()
        before = first.stats()
        self.find.reset_mock()
        second = self.tracker()
        self.assertEqual(second.stats(), before)
        self.assertEqual(second.check_due(), 0)
        self.find.assert_not_called()
        self.assertEqual(len(self.tracked_lines()), 2)

    def test_partial_last_line_waits(self):
        line = sent_line(1)
        self.write_sent(line[:40])
        tracker = self.tracker()
        self.assertEqual(tracker.check_due(), 0)
        self.assertEqual(tracker.stats().sent, 0)
        self.node.logger.warning.assert_not_called()
        self.append_sent(line[40:])
        self.assertEqual(tracker.check_due(), 1)
        self.assertEqual(tracker.stats().sent, 1)

    def test_later_duplicate_send_moves_the_check_height(self):
        self.write_sent(sent_line(1, sent_height=5))
        tracker = self.tracker()
        self.append_sent(sent_line(1, sent_height=9))
        self.assertEqual(tracker.check_due(), 0)
        self.assertEqual(tracker.stats().sent, 1)
        self.assertEqual(tracker.stats().next_check_height, 17)

    def test_later_duplicate_send_resets_last_checked(self):
        self.find.return_value = []
        self.write_sent(sent_line(1, sent_height=5))
        tracker = self.tracker(check_window=32)
        self.node.latest_block.height = 13
        self.assertEqual(tracker.check_due(), 0)
        self.append_sent(sent_line(1, sent_height=9))
        self.assertEqual(tracker.check_due(), 0)
        self.assertEqual(tracker.stats().next_check_height, 17)

    def test_duplicate_sent_row_counts_once(self):
        self.write_sent(sent_line(1), sent_line(1))
        tracker = self.tracker()
        self.assertEqual(tracker.stats().sent, 1)
        self.assertEqual(tracker.check_due(), 1)
        self.assertEqual(self.find.call_count, 1)

    def test_non_claim_row_is_tracked_not_counted(self):
        self.write_sent(sent_line(1, code=TRANSFER))
        tracker = self.tracker()
        self.assertEqual(tracker.check_due(), 1)
        self.assertEqual(len(self.tracked_lines()), 2)
        self.assertEqual(tracker.stats(), ClaimStats(check_window=10))

    def test_non_claim_follows_same_schedule_but_is_not_counted(self):
        self.write_sent(sent_line(1, code=TRANSFER, sent_height=5))
        tracker = self.tracker(check_window=32)
        self.node.latest_block.height = 12
        self.assertEqual(tracker.check_due(), 0)
        self.find.assert_not_called()
        self.node.latest_block.height = 13
        self.assertEqual(tracker.check_due(), 1)
        self.find.assert_called_once_with(
            self.node, [tx_hash(1) + b"\x00" * 128], start_height=13, end_height=5, limit=1
        )
        stats = tracker.stats()
        self.assertEqual(stats, ClaimStats(check_window=32))
        self.assertIsNone(stats.next_check_height)

    def test_other_sender_is_not_counted(self):
        self.write_sent(sent_line(1, sender=OTHER_SENDER))
        tracker = self.tracker()
        self.assertEqual(tracker.check_due(), 1)
        self.assertEqual(tracker.stats(), ClaimStats(check_window=10))

    def test_max_checks_per_pass(self):
        self.assertEqual(MAX_CHECKS_PER_PASS, 50)
        self.write_sent(*(sent_line(n) for n in range(1, 61)))
        tracker = self.tracker()
        self.assertEqual(tracker.check_due(), 50)
        self.assertEqual(tracker.check_due(), 10)
        self.assertEqual(tracker.stats().succeeded, 60)

    def test_stop_event_ends_pass_early(self):
        self.write_sent(sent_line(1))
        stop = threading.Event()
        stop.set()
        self.assertEqual(self.tracker().check_due(stop), 0)
        self.find.assert_not_called()

    def test_tracked_write_error_retries(self):
        self.write_sent(sent_line(1))
        tracker = self.tracker()
        self.tracked_path.mkdir()
        self.assertEqual(tracker.check_due(), 0)
        self.node.logger.warning.assert_called()
        self.assertEqual(tracker.stats().waiting, 1)
        self.tracked_path.rmdir()
        self.assertEqual(tracker.check_due(), 1)
        self.assertEqual(tracker.stats().succeeded, 1)

    def test_no_latest_block_returns_zero(self):
        self.node.latest_block = None
        self.write_sent(sent_line(1))
        self.assertEqual(self.tracker().check_due(), 0)
        self.find.assert_not_called()

    def test_next_check_height_without_head_is_safe(self):
        self.node.latest_block = None
        self.write_sent(sent_line(1, sent_height=5))
        tracker = self.tracker()
        self.assertEqual(tracker.stats().next_check_height, 13)

    def test_malformed_row_is_skipped(self):
        self.write_sent("a,b,c\n", sent_line(1))
        tracker = self.tracker()
        self.node.logger.warning.assert_called()
        self.assertEqual(tracker.stats().sent, 1)
        self.assertEqual(tracker.check_due(), 1)

    def test_missing_sent_file_is_empty(self):
        tracker = self.tracker()
        self.assertEqual(tracker.check_due(), 0)
        self.assertEqual(tracker.stats().sent, 0)

    def test_new_sent_lines_are_read_on_the_next_pass(self):
        self.write_sent(sent_line(1))
        tracker = self.tracker()
        self.assertEqual(tracker.check_due(), 1)
        self.append_sent(sent_line(2))
        self.assertEqual(tracker.check_due(), 1)
        self.assertEqual(tracker.stats().sent, 2)

    def test_partial_tracked_line_after_crash_is_not_glued(self):
        self.write_sent(sent_line(1), sent_line(2))
        self.tracked_path.write_text(
            TRACKED_HEADER + "\n" + tx_hash(1).hex()[:20], encoding="utf-8", newline=""
        )
        tracker = self.tracker()
        self.assertEqual(tracker.check_due(), 2)
        restarted = self.tracker()
        self.assertEqual(restarted.stats().succeeded, 2)
        self.assertEqual(restarted.check_due(), 0)

    def test_claim_key_from_node_config(self):
        del self.node.storage_public_key_bytes
        self.node.config.storage_public_key_bytes = KEY
        self.write_sent(sent_line(1))
        tracker = self.tracker()
        self.assertEqual(tracker.stats().sent, 1)
        tracker.check_due()
        self.assertEqual(tracker.stats().succeeded, 1)

    def test_failing_rows_do_not_block_later_rows(self):
        def get(node, block_hash, h):
            n = int.from_bytes(h, "big")
            return None if n <= MAX_CHECKS_PER_PASS else receipt(n)

        self.get_receipt.side_effect = get
        self.node.latest_block.height = 13
        self.write_sent(*(sent_line(n) for n in range(1, 61)))
        tracker = self.tracker()
        self.assertEqual(tracker.check_due(), 0)
        self.assertEqual(tracker.check_due(), 10)

    def test_not_found_before_deadline_returns_none_and_retries(self):
        self.find.return_value = []
        self.write_sent(sent_line(1, sent_height=5))
        tracker = self.tracker(check_window=32)
        self.node.latest_block.height = 13
        self.assertEqual(tracker.check_due(), 0)
        self.assertFalse(self.tracked_path.exists())
        self.find_block.assert_not_called()
        self.assertEqual(tracker.stats().not_included, 0)
        self.assertEqual(tracker.stats().waiting, 1)
        self.find.return_value = [(SimpleNamespace(block_hash=BLOCK_HASH), [])]
        self.node.latest_block.height = 21
        self.assertEqual(tracker.check_due(), 1)
        self.assertEqual(tracker.stats().succeeded, 1)

    def test_not_found_with_unreachable_range_at_deadline_becomes_stale(self):
        self.find.return_value = []
        self.find_block.return_value = None
        self.write_sent(sent_line(1, sent_height=5))
        tracker = self.tracker()
        self.assertEqual(tracker.check_due(), 1)
        self.assertTrue(self.tracked_lines()[-1].endswith(",5,stale,,0,0,0,0"))
        self.node.logger.warning.assert_called()
        self.find_block.assert_called_once_with(
            self.node, starting_block=self.node.latest_block, target_height=5
        )
        self.get_receipt.assert_not_called()
        stats = tracker.stats()
        self.assertEqual((stats.stale, stats.not_included, stats.waiting), (1, 0, 0))

    def test_found_does_not_check_range(self):
        self.write_sent(sent_line(1))
        self.tracker().check_due()
        self.find_block.assert_not_called()


class ClaimStatsTests(unittest.TestCase):
    def test_waiting_and_net(self):
        stats = ClaimStats(sent=10, succeeded=6, failed=1, not_included=2, earned=1000, fees=100)
        self.assertEqual(stats.waiting, 1)
        self.assertEqual(stats.net, 900)

    def test_waiting_excludes_stale(self):
        stats = ClaimStats(sent=10, succeeded=6, failed=1, not_included=2, stale=1)
        self.assertEqual(stats.waiting, 0)


class TrackerThreadTests(TrackerTestCase):
    def wait_for(self, condition, timeout=2.0):
        done = threading.Event()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not condition():
            done.wait(0.01)
        return condition()

    def test_thread_runs_and_stops(self):
        with mock.patch.object(TransactionTracker, "check_due", return_value=0) as check:
            tracker, stop = start_transaction_tracker(
                node=self.node, data_dir=self.data_dir, poll_interval=0.01
            )
            self.assertIsInstance(tracker, TransactionTracker)
            self.assertTrue(self.wait_for(lambda: check.call_count >= 1))
            stop()
        self.assertFalse(any(t.name == "tx-tracker" for t in threading.enumerate()))

    def test_start_forwards_check_window_and_stride(self):
        self.write_sent(sent_line(1, sent_height=5))
        with mock.patch.object(TransactionTracker, "check_due", return_value=0):
            tracker, stop = start_transaction_tracker(
                node=self.node,
                data_dir=self.data_dir,
                poll_interval=0.01,
                check_window=32,
                check_stride=4,
            )
            try:
                stats = tracker.stats()
                self.assertEqual(stats.check_window, 32)
                self.assertEqual(stats.next_check_height, 9)
            finally:
                stop()

    def test_pass_error_does_not_stop_thread(self):
        with mock.patch.object(
            TransactionTracker, "check_due", side_effect=[RuntimeError("boom")] + [0] * 1000
        ) as check:
            _, stop = start_transaction_tracker(
                node=self.node, data_dir=self.data_dir, poll_interval=0.01
            )
            try:
                self.assertTrue(self.wait_for(lambda: check.call_count >= 2))
            finally:
                stop()
        self.node.logger.warning.assert_called()

    def test_start_error_raises(self):
        self.tracked_path.mkdir()
        with self.assertRaises(OSError):
            start_transaction_tracker(node=self.node, data_dir=self.data_dir, poll_interval=0.01)
        self.assertFalse(any(t.name == "tx-tracker" for t in threading.enumerate()))

    def test_stop_does_not_wait_for_a_long_check(self):
        release = threading.Event()
        started = threading.Event()

        def long_check(stop_event=None):
            started.set()
            release.wait(5)
            return 0

        with mock.patch.object(TransactionTracker, "check_due", side_effect=long_check), \
                mock.patch("utils.tx_tracker.STOP_TIMEOUT", 0.1):
            _, stop = start_transaction_tracker(
                node=self.node, data_dir=self.data_dir, poll_interval=10.0
            )
            self.assertTrue(started.wait(2))
            began = time.monotonic()
            stop()
            elapsed = time.monotonic() - began
            release.set()
        self.assertLess(elapsed, 1.0)


if __name__ == "__main__":
    unittest.main()
