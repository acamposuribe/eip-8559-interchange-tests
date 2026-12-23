"""Check inclusive interval algebra against an independently expanded small set."""

from hashlib import sha256

import pytest
from hypothesis import given
from hypothesis import strategies as st

from eip8559.encoding import GENERAL_FIRST, UINT32_MAX
from eip8559.intervals import Intervals, occasional_leaf

SMALL_RANGES = st.lists(
    st.tuples(st.integers(0, 40), st.integers(0, 40)).map(lambda pair: tuple(sorted(pair))),
    max_size=30,
)


def expanded(ranges):
    return {leaf for first, last in ranges for leaf in range(first, last + 1)}


def test_union_canonicalizes_unsorted_duplicate_overlapping_and_adjacent_ranges():
    raw = [(9, 12), (2, 4), (3, 5), (2, 4), (6, 8), (20, 20)]
    intervals = Intervals.union(iter(raw))
    assert intervals.ranges == ((2, 12), (20, 20))
    assert intervals.wire() == [{"first": "2", "last": "12"}, {"first": "20", "last": "20"}]
    assert 1 not in intervals
    assert 2 in intervals
    assert 12 in intervals
    assert 13 not in intervals
    assert 20 in intervals
    assert 21 not in intervals


@given(SMALL_RANGES)
def test_union_membership_and_canonical_form_match_small_set(ranges):
    intervals = Intervals.union(ranges)
    expected = expanded(ranges)
    assert {leaf for leaf in range(-1, 42) if leaf in intervals} == expected
    assert expanded(intervals.ranges) == expected
    assert all(first <= last for first, last in intervals.ranges)
    assert all(
        a[1] + 1 < b[0] for a, b in zip(intervals.ranges, intervals.ranges[1:], strict=False)
    )
    assert Intervals.union(reversed(ranges)) == intervals


@given(SMALL_RANGES, SMALL_RANGES, SMALL_RANGES)
def test_merged_is_commutative_associative_and_idempotent(a, b, c):
    left, middle, right = map(Intervals.union, (a, b, c))
    assert left.merged(middle) == middle.merged(left)
    assert left.merged(middle).merged(right) == left.merged(middle.merged(right))
    assert left.merged(left) == left
    assert left.merged(Intervals()) == left
    assert expanded(left.merged(middle).ranges) == expanded(a) | expanded(b)


@given(SMALL_RANGES, st.integers(0, 40))
def test_add_is_immutable_and_idempotent(ranges, leaf):
    intervals = Intervals.union(ranges)
    original = intervals.ranges
    updated = intervals.add(leaf)
    assert intervals.ranges == original
    assert expanded(updated.ranges) == expanded(ranges) | {leaf}
    assert updated.add(leaf) == updated


@given(SMALL_RANGES, st.integers(0, 40), st.integers(0, 40))
def test_next_free_matches_small_set_search(ranges, a, b):
    first, last = sorted((a, b))
    occupied = expanded(ranges)
    expected = next((leaf for leaf in range(first, last + 1) if leaf not in occupied), None)
    assert Intervals.union(ranges).next_free(first, last) == expected


@pytest.mark.parametrize("first,last", [(-1, 0), (1, 0), (0, UINT32_MAX + 1)])
def test_invalid_interval_and_search_bounds_are_rejected(first, last):
    with pytest.raises(ValueError):
        Intervals.union([(first, last)])
    with pytest.raises(ValueError):
        Intervals().next_free(first, last)


def test_uint32_full_span_stays_one_interval_and_has_no_free_leaf():
    full = Intervals.union([(0, UINT32_MAX)])
    assert full.ranges == ((0, UINT32_MAX),)
    assert full.wire() == [{"first": "0", "last": str(UINT32_MAX)}]
    for leaf in (0, 1, GENERAL_FIRST, UINT32_MAX):
        assert leaf in full
    assert -1 not in full
    assert UINT32_MAX + 1 not in full
    assert full.next_free(0, UINT32_MAX) is None
    assert full.next_free(UINT32_MAX, UINT32_MAX) is None
    assert full.add(UINT32_MAX) == full


def test_next_free_uint32_boundaries_and_disjoint_search_window():
    history = Intervals.union([(0, 4), (7, 9), (UINT32_MAX - 1, UINT32_MAX - 1)])
    assert history.next_free(0, UINT32_MAX) == 5
    assert history.next_free(6, 6) == 6
    assert history.next_free(7, 8) is None
    assert history.next_free(UINT32_MAX - 1, UINT32_MAX) == UINT32_MAX
    assert Intervals().next_free(UINT32_MAX, UINT32_MAX) == UINT32_MAX


@given(st.binary(max_size=200))
def test_occasional_leaf_empty_history_matches_stdlib_sha256_modulo(message):
    expected = int.from_bytes(sha256(message).digest(), "big") % GENERAL_FIRST
    assert occasional_leaf(message, Intervals()) == expected


def test_occasional_leaf_skips_occupied_run_without_expanding_it():
    message = b"allocator collision"
    start = int.from_bytes(sha256(message).digest(), "big") % GENERAL_FIRST
    assert start + 10 < GENERAL_FIRST
    history = Intervals.union([(start, start + 9), (GENERAL_FIRST, UINT32_MAX)])
    assert occasional_leaf(message, history) == start + 10
    assert history.ranges == ((start, start + 9), (GENERAL_FIRST, UINT32_MAX))


def test_occasional_leaf_wraps_and_can_use_last_free_leaf():
    message = b"allocator wrap"
    start = int.from_bytes(sha256(message).digest(), "big") % GENERAL_FIRST
    assert start > 10
    history = Intervals.union([(0, 9), (11, GENERAL_FIRST - 1)])
    assert occasional_leaf(message, history) == 10
    assert occasional_leaf(message, Intervals.union([(start, GENERAL_FIRST - 1)])) == 0


@pytest.mark.parametrize("message", [b"", b"exhausted", bytes(range(256))])
def test_occasional_leaf_rejects_exhaustion_even_if_general_range_is_free(message):
    with pytest.raises(ValueError, match="exhausted"):
        occasional_leaf(message, Intervals.union([(0, GENERAL_FIRST - 1)]))
