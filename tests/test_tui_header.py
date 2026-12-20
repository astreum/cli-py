import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.cards import HORIZONTAL
from modes.tui.frame import visible_width
from modes.tui.header import build_page_header
from modes.tui.styles import RESET, STYLES

ANSI_RE = __import__("re").compile(r"\x1b\[[0-9;]*m")


def visible(text):
    return ANSI_RE.sub("", text)


class HeaderTests(unittest.TestCase):
    def test_title_meta_and_rule(self):
        meta = "base base.aex · env 0x12345678"
        lines = build_page_header(40, "TERMINAL", meta)
        self.assertEqual(len(lines), 2)
        self.assertEqual(visible_width(lines[0]), 40)
        plain = visible(lines[0])
        self.assertTrue(plain.startswith("TERMINAL"))
        self.assertTrue(plain.endswith(meta))
        self.assertIn(STYLES.heading, lines[0])
        self.assertIn(STYLES.muted, lines[0])
        self.assertEqual(
            lines[1], f"{STYLES.border}{HORIZONTAL * 40}{RESET}"
        )

    def test_meta_truncates_before_title(self):
        meta = "base base.aex · env 0x12345678"
        lines = build_page_header(20, "TERMINAL", meta)
        plain = visible(lines[0])
        self.assertEqual(visible_width(lines[0]), 20)
        self.assertTrue(plain.startswith("TERMINAL"))
        self.assertNotIn(meta, plain)
        self.assertTrue(plain[8:].strip())

    def test_subtitle_adds_middle_line_before_rule(self):
        subtitle = "envs/a.aex · live base"
        lines = build_page_header(
            30, "ENVIRONMENT  a.aex", "env 0x12345678", subtitle=subtitle
        )
        self.assertEqual(len(lines), 3)
        self.assertIn(STYLES.muted, lines[1])
        self.assertIn(subtitle, visible(lines[1]))
        self.assertEqual(lines[2], f"{STYLES.border}{HORIZONTAL * 30}{RESET}")

    def test_long_title_truncates_to_width(self):
        lines = build_page_header(4, "TERMINAL", "env 0x12345678")
        self.assertEqual(visible_width(lines[0]), 4)


if __name__ == "__main__":
    unittest.main()
