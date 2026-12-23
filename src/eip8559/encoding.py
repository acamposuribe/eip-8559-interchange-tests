"""Wire encodings. Never infer that a missing history means a fresh key."""

import re
from typing import Any

UINT32_MAX = 2**32 - 1
UINT64_MAX = 2**64 - 1
GENERAL_FIRST = 2**20

_DECIMAL = re.compile(r"[0-9]+")
_HEX = re.compile(r"0x(?:[0-9a-fA-F]{2})+")


def decimal(value: Any, maximum: int = UINT64_MAX) -> int:
    """Parse decimal strings, including leading zeroes; reject signs and whitespace."""
    if not isinstance(value, str) or _DECIMAL.fullmatch(value) is None:
        raise ValueError("expected an unsigned ASCII decimal string")
    significant = value.lstrip("0") or "0"
    limit = str(maximum)
    if len(significant) > len(limit) or (len(significant) == len(limit) and significant > limit):
        raise ValueError(f"value exceeds {maximum}")
    return int(significant)


def hex_bytes(value: Any, length: int | None = None) -> str:
    """Return a lower-case identity; public-key length is deliberately not fixed."""
    if not isinstance(value, str) or _HEX.fullmatch(value) is None:
        raise ValueError("expected non-empty, byte-aligned 0x-prefixed hex")
    if length is not None and len(value) != 2 + 2 * length:
        raise ValueError(f"expected exactly {length} bytes")
    return value.lower()
