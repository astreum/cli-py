from __future__ import annotations

from typing import List, Optional, Tuple


def _forms_in(text: str) -> List[Tuple[int, int]]:
    """Return ``(start, end)`` offsets of the complete top-level forms."""
    forms: List[Tuple[int, int]] = []
    depth = 0
    start: Optional[int] = None
    in_string = False
    in_comment = False
    for index, char in enumerate(text):
        if in_comment:
            if char == "\n":
                in_comment = False
            continue
        if in_string:
            if char == '"':
                in_string = False
            continue
        if char == ";":
            in_comment = True
            continue
        if char == '"':
            in_string = True
            continue
        if char == "(":
            if depth == 0:
                start = index
            depth += 1
        elif char == ")" and depth > 0:
            depth -= 1
            if depth == 0 and start is not None:
                forms.append((start, index + 1))
                start = None
    return forms


def find_form_at_cursor(
    lines: List[str], row: int, col: int
) -> Optional[str]:
    """Return the top-level form containing the cursor, or ``None``.

    Quotes and ``;`` comments do not contribute parentheses. The cursor
    lies inside a form when its offset is between the form's start and
    the offset just past its closing parenthesis, both inclusive.
    """
    if not lines or row < 0 or row >= len(lines):
        return None
    text = "\n".join(lines)
    clamped_col = max(0, min(col, len(lines[row])))
    offset = sum(len(part) + 1 for part in lines[:row]) + clamped_col
    matches = [
        (start, end)
        for start, end in _forms_in(text)
        if start <= offset <= end
    ]
    if not matches:
        return None
    for start, end in matches:
        if offset == start:
            return text[start:end]
    start, end = matches[0]
    return text[start:end]
