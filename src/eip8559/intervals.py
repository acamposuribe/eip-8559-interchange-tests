"""Inclusive interval operations without expanding the 2**32-leaf space."""

from bisect import bisect_right
from collections.abc import Iterable
from dataclasses import dataclass

from .encoding import GENERAL_FIRST, UINT32_MAX


@dataclass(frozen=True)
class Intervals:
    """Canonical union of disjoint, non-adjacent inclusive ranges."""

    ranges: tuple[tuple[int, int], ...] = ()

    @classmethod
    def union(cls, ranges: Iterable[tuple[int, int]]) -> "Intervals":
        result: list[tuple[int, int]] = []
        for first, last in sorted(ranges):
            if not 0 <= first <= last <= UINT32_MAX:
                raise ValueError("invalid leaf interval")
            if result and first <= result[-1][1] + 1:
                result[-1] = (result[-1][0], max(last, result[-1][1]))
            else:
                result.append((first, last))
        return cls(tuple(result))

    def __contains__(self, leaf: int) -> bool:
        index = bisect_right(self.ranges, (leaf, UINT32_MAX)) - 1
        return index >= 0 and leaf <= self.ranges[index][1]

    def merged(self, other: "Intervals") -> "Intervals":
        return self.union((*self.ranges, *other.ranges))

    def add(self, leaf: int) -> "Intervals":
        return self.merged(self.union([(leaf, leaf)]))

    def next_free(self, first: int, last: int) -> int | None:
        """Find the smallest unused leaf in a closed search window."""
        if not 0 <= first <= last <= UINT32_MAX:
            raise ValueError("invalid search window")
        candidate = first
        for start, end in self.ranges:
            if end < candidate:
                continue
            if start > candidate:
                break
            candidate = end + 1
            if candidate > last:
                return None
        return candidate if candidate <= last else None

    def wire(self) -> list[dict[str, str]]:
        return [{"first": str(first), "last": str(last)} for first, last in self.ranges]


def occasional_leaf(message: bytes, history: Intervals) -> int:
    """ERC-8570's RECOMMENDED allocator; no signature or key operations."""
    from hashlib import sha256

    start = int.from_bytes(sha256(message).digest(), "big") % GENERAL_FIRST
    leaf = history.next_free(start, GENERAL_FIRST - 1)
    if leaf is None and start:
        leaf = history.next_free(0, start - 1)
    if leaf is None:
        raise ValueError("OCCASIONAL range exhausted")
    return leaf
