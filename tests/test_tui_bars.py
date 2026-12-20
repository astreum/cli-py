import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.bars import build_hint_line, build_network_badge
from modes.tui.styles import RESET, STYLES


def visible(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def node(**overrides):
    values = dict(
        config=SimpleNamespace(chain="main"),
        is_connected=True,
        peers={"a": 1, "b": 2},
    )
    values.update(overrides)
    return SimpleNamespace(**values)


class NetworkBadgeTests(unittest.TestCase):
    def test_connected_peer_is_green_dot_and_chain(self):
        self.assertEqual(
            build_network_badge(node()),
            f"{STYLES.success}\u25cf{RESET} {STYLES.text}mainnet{RESET}",
        )

    def test_no_peer_is_red_dot(self):
        self.assertEqual(
            build_network_badge(node(peers={})),
            f"{STYLES.error}\u25cf{RESET} {STYLES.text}mainnet{RESET}",
        )

    def test_disconnected_is_red_dot(self):
        self.assertEqual(
            build_network_badge(node(is_connected=False)),
            f"{STYLES.error}\u25cf{RESET} {STYLES.text}mainnet{RESET}",
        )

    def test_missing_chain_is_empty(self):
        self.assertEqual(build_network_badge(node(config=None)), "")
        self.assertEqual(build_network_badge(node(config=SimpleNamespace())), "")

    def test_missing_attributes_do_not_raise(self):
        self.assertEqual(build_network_badge(SimpleNamespace()), "")
        self.assertEqual(build_network_badge(None), "")


class BadgeLineTests(unittest.TestCase):
    def make_app(self, **node_overrides):
        return SimpleNamespace(
            node=node(**node_overrides),
            focus_region="main",
            input_focus=False,
        )

    def test_badge_follows_hints_on_the_right(self):
        line = build_hint_line(self.make_app(), 100)
        text = visible(line)
        self.assertEqual(len(text), 100)
        self.assertTrue(text.startswith("[TAB] Focus  [ESC] Back"))
        self.assertTrue(text.endswith("  \u25cf mainnet"))

    def test_test_chain_gets_net_suffix(self):
        line = build_hint_line(self.make_app(config=SimpleNamespace(chain="test")), 100)
        self.assertTrue(visible(line).endswith("  \u25cf testnet"))

    def test_existing_net_suffix_is_not_doubled(self):
        line = build_hint_line(self.make_app(config=SimpleNamespace(chain="mainnet")), 100)
        self.assertTrue(visible(line).endswith("  \u25cf mainnet"))

    def test_badge_is_omitted_without_chain(self):
        line = build_hint_line(self.make_app(config=None), 100)
        self.assertEqual(visible(line), "[TAB] Focus  [ESC] Back")
        self.assertTrue(line.startswith(STYLES.muted))
