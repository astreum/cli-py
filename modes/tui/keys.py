from typing import Optional, Tuple

MAX_SEQUENCE = 16

_ESC = "\x1b"


def parse_key(data: str) -> Optional[Tuple[Tuple[str, str], int]]:
    """Parse the first key event. Return ((kind, key), consumed) or None."""
    if not data:
        return None

    if data[0] != _ESC:
        return (("char", data[0]), 1)

    if len(data) == 1:
        return None

    if data[1] != "[":
        return (("char", _ESC), 1)

    # CSI: ESC [, parameter bytes 0x30-0x3F, intermediate bytes 0x20-0x2F,
    # then one final byte 0x40-0x7E.
    i = 2
    while i < len(data) and 0x30 <= ord(data[i]) <= 0x3F:
        i += 1
    params_end = i
    while i < len(data) and 0x20 <= ord(data[i]) <= 0x2F:
        i += 1
    if i >= len(data):
        return None
    final = data[i]
    if not (0x40 <= ord(final) <= 0x7E):
        return (("char", _ESC), 1)
    params = data[2:params_end]
    return (("special", params + final), i + 1)
