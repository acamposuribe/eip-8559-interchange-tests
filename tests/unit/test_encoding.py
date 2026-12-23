"""Wire encoding tests independent of interchange/schema validation."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from eip8559.encoding import UINT32_MAX, UINT64_MAX, decimal, hex_bytes


@pytest.mark.parametrize("maximum", [0, UINT32_MAX, UINT64_MAX])
def test_decimal_inclusive_bounds(maximum):
    assert decimal("0", maximum) == 0
    assert decimal(str(maximum), maximum) == maximum
    with pytest.raises(ValueError):
        decimal(str(maximum + 1), maximum)


@given(st.integers(min_value=0, max_value=UINT64_MAX), st.integers(0, 100))
def test_decimal_ascii_round_trip_with_leading_zeroes(value, zeroes):
    assert decimal("0" * zeroes + str(value)) == value


@pytest.mark.parametrize(
    "value",
    [
        None,
        0,
        True,
        b"1",
        "",
        "+1",
        "-0",
        " 1",
        "1 ",
        "1\n",
        "\t1",
        "1_0",
        "1.0",
        "1e2",
        "0x10",
        "١",
        "１",
        "𝟙",
        "1٢",
        "\x001",
    ],
)
def test_decimal_rejects_non_ascii_unsigned_decimal_strings(value):
    with pytest.raises(ValueError):
        decimal(value)


@pytest.mark.parametrize("maximum", [UINT32_MAX, UINT64_MAX])
def test_decimal_checks_huge_significant_digits_before_integer_conversion(maximum):
    with pytest.raises(ValueError, match="exceeds"):
        decimal("9" * 10_000, maximum)
    with pytest.raises(ValueError, match="exceeds"):
        decimal("0" * 10_000 + str(maximum + 1), maximum)
    assert decimal("0" * 10_000 + str(maximum), maximum) == maximum
    assert decimal("0" * 10_000, maximum) == 0


@given(st.binary(min_size=1, max_size=128))
def test_hex_bytes_normalizes_identity_and_checks_byte_length(value):
    encoded = "0x" + value.hex().upper()
    assert hex_bytes(encoded) == "0x" + value.hex()
    assert hex_bytes(encoded, len(value)) == "0x" + value.hex()
    with pytest.raises(ValueError):
        hex_bytes(encoded, len(value) + 1)


@pytest.mark.parametrize(
    "value",
    [
        None,
        1,
        b"0xaa",
        "",
        "0x",
        "0xa",
        "0xabc",
        "0Xaa",
        "aa",
        "0xgg",
        " 0xaa",
        "0xaa ",
        "0xaa\n",
        "0xＡＡ",
        "0x00_00",
    ],
)
def test_hex_bytes_rejects_non_byte_aligned_or_non_hex_values(value):
    with pytest.raises(ValueError):
        hex_bytes(value)


def test_hex_bytes_zero_is_real_data_not_an_absent_root():
    zero = "0x" + "00" * 32
    assert hex_bytes(zero, 32) == zero
    with pytest.raises(ValueError):
        hex_bytes(None, 32)
