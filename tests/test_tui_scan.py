import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from modes.tui.scan import find_form_at_cursor


class ScanTests(unittest.TestCase):
    def test_cursor_inside_nested_form_returns_whole_top_level_form(self):
        lines = [
            "(1",
            "  (2",
            "    (3 4 +)",
            "    +)",
            "  'sum def)",
            "(6 'other def)",
        ]
        expected = "\n".join(lines[:5])
        self.assertEqual(find_form_at_cursor(lines, 2, 5), expected)
        self.assertEqual(find_form_at_cursor(lines, 4, 2), expected)
        self.assertEqual(find_form_at_cursor(lines, 0, 0), expected)

    def test_quotes_and_comments_do_not_count_parens(self):
        lines = [
            '(1 "(" ")" ; )',
            "  'sneaky def)",
            "(2 'next def)",
        ]
        expected = '(1 "(" ")" ; )\n  \'sneaky def)'
        self.assertEqual(find_form_at_cursor(lines, 0, 3), expected)
        self.assertEqual(find_form_at_cursor(lines, 1, 2), expected)
        self.assertEqual(find_form_at_cursor(lines, 2, 0), "(2 'next def)")

    def test_cursor_between_forms_returns_none(self):
        lines = ["(1 'one def)  (2 'two def)"]
        self.assertIsNone(find_form_at_cursor(lines, 0, 13))
        self.assertIsNone(
            find_form_at_cursor(["(1 'a def)", "", "(2 'b def)"], 1, 0)
        )
        self.assertIsNone(find_form_at_cursor(["  (1 'one def)"], 0, 0))

    def test_cursor_at_form_start_or_end_inclusive(self):
        lines = ["  (1 'one def)  "]
        form = "(1 'one def)"
        start = 2
        end = start + len(form)
        self.assertEqual(find_form_at_cursor(lines, 0, start), form)
        self.assertEqual(find_form_at_cursor(lines, 0, end), form)
        self.assertIsNone(find_form_at_cursor(lines, 0, start - 1))
        self.assertIsNone(find_form_at_cursor(lines, 0, end + 1))

    def test_multiline_form_spans_rows(self):
        lines = ["(1", "  2", "  +)"]
        form = "\n".join(lines)
        for row, col in ((0, 0), (1, 0), (1, 3), (2, 4)):
            self.assertEqual(find_form_at_cursor(lines, row, col), form)


if __name__ == "__main__":
    unittest.main()
