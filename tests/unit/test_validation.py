"""Normative shape versus local semantic checks, not real-client conformance."""

from copy import deepcopy

import pytest

from eip8559.encoding import UINT32_MAX, UINT64_MAX
from eip8559.validation import (
    InvalidInterchange,
    require_valid_interchange,
    schema_validator,
    validate_interchange,
)

CHAIN = "0x" + "ab" * 32
ROOT = "0x" + "cd" * 32
LEAF_FIRST = ("data", 0, "used_leaf_ranges", 0, "first")
LEAF_LAST = ("data", 0, "used_leaf_ranges", 0, "last")
INTEGER_PATHS = [
    ("data", 0, "signed_blocks", 0, "slot"),
    ("data", 0, "signed_attestations", 0, "source_epoch"),
    ("data", 0, "signed_attestations", 0, "target_epoch"),
]


@pytest.fixture
def document():
    return {
        "metadata": {"interchange_format_version": "6", "genesis_validators_root": CHAIN},
        "data": [
            {
                "pubkey": "0xaabb",
                "used_leaf_ranges": [{"first": "0", "last": str(UINT32_MAX)}],
                "signed_blocks": [{"slot": "10", "signing_root": ROOT}],
                "signed_attestations": [
                    {
                        "source_epoch": "1",
                        "target_epoch": "2",
                        "signing_root": ROOT,
                    }
                ],
            }
        ],
    }


def parent_at(document, path):
    value = document
    for part in path[:-1]:
        value = value[part]
    return value


def pointer(path):
    return "/" + "/".join(map(str, path))


def test_valid_document_is_not_mutated(document):
    before = deepcopy(document)
    assert validate_interchange(document, CHAIN) == []
    assert require_valid_interchange(document, CHAIN) is None
    assert document == before


@pytest.mark.parametrize(
    "path,value,code",
    [
        (("metadata", "interchange_format_version"), "5", "version"),
        (("metadata", "interchange_format_version"), "7", "version"),
        (("metadata", "genesis_validators_root"), "0x11", "root_encoding"),
        (("data", 0, "pubkey"), "not hex", "pubkey_encoding"),
        (LEAF_FIRST, "-1", "leaf_encoding"),
        (LEAF_LAST, str(UINT32_MAX + 1), "leaf_encoding"),
        (INTEGER_PATHS[0], str(UINT64_MAX + 1), "integer_encoding"),
    ],
)
def test_verbatim_schema_deliberately_does_not_enforce_semantics(document, path, value, code):
    parent_at(document, path)[path[-1]] = value
    assert list(schema_validator().iter_errors(document)) == []
    assert [(issue.code, issue.path) for issue in validate_interchange(document)] == [
        (code, pointer(path)),
    ]


def test_chain_binding_is_not_a_schema_constraint(document):
    other_chain = "0x" + "ee" * 32
    assert schema_validator().is_valid(document)
    assert validate_interchange(document) == []
    assert [(issue.code, issue.path) for issue in validate_interchange(document, other_chain)] == [
        ("wrong_chain", "/metadata/genesis_validators_root"),
    ]


@pytest.mark.parametrize(
    "path",
    [
        ("metadata",),
        ("data",),
        ("metadata", "interchange_format_version"),
        ("metadata", "genesis_validators_root"),
        ("data", 0, "pubkey"),
        ("data", 0, "used_leaf_ranges"),
        ("data", 0, "signed_blocks"),
        ("data", 0, "signed_attestations"),
        LEAF_FIRST,
        LEAF_LAST,
        *INTEGER_PATHS,
    ],
)
def test_missing_required_fields_are_structural_errors(document, path):
    del parent_at(document, path)[path[-1]]
    issues = validate_interchange(document)
    assert issues
    assert all(issue.code == "schema" for issue in issues)
    assert any(issue.path == pointer(path[:-1]) for issue in issues)


@pytest.mark.parametrize(
    "path,value",
    [
        (("metadata",), None),
        (("data",), {}),
        (("metadata", "interchange_format_version"), 6),
        (("metadata", "genesis_validators_root"), None),
        (("data", 0), []),
        (("data", 0, "pubkey"), False),
        (("data", 0, "used_leaf_ranges"), None),
        (("data", 0, "used_leaf_ranges", 0), "0:1"),
        (LEAF_FIRST, 0),
        (LEAF_LAST, None),
        (("data", 0, "signed_blocks"), {}),
        (("data", 0, "signed_attestations"), None),
        (("data", 0, "signed_blocks", 0), None),
        (("data", 0, "signed_attestations", 0), False),
        *[(path, 1) for path in INTEGER_PATHS],
    ],
)
def test_wrong_types_are_structural_errors(document, path, value):
    parent_at(document, path)[path[-1]] = value
    issues = validate_interchange(document)
    assert any(issue.code == "schema" and issue.path == pointer(path) for issue in issues)


@pytest.mark.parametrize("value", [None, [], "document", 1, True])
def test_interchange_must_be_an_object(value):
    assert {issue.code for issue in validate_interchange(value)} == {"schema"}


def test_schema_checks_second_data_item_not_only_the_first(document):
    document["data"].append(deepcopy(document["data"][0]))
    del document["data"][1]["signed_attestations"]
    assert [(issue.code, issue.path) for issue in validate_interchange(document)] == [
        ("schema", "/data/1"),
    ]


def test_schema_checks_second_range_item_not_only_the_first(document):
    document["data"][0]["used_leaf_ranges"].append({"first": "1"})
    assert [(issue.code, issue.path) for issue in validate_interchange(document)] == [
        ("schema", "/data/0/used_leaf_ranges/1"),
    ]


def test_semantics_checks_second_data_and_range_item(document):
    document["data"].append(deepcopy(document["data"][0]))
    document["data"][1]["used_leaf_ranges"].append({"first": "2", "last": "1"})
    assert schema_validator().is_valid(document)
    assert [(issue.code, issue.path) for issue in validate_interchange(document)] == [
        ("inverted_range", "/data/1/used_leaf_ranges/1"),
    ]


def test_unknown_fields_are_allowed_at_every_interchange_level(document):
    objects = [document, document["metadata"], document["data"][0]]
    objects += [
        document["data"][0][field][0]
        for field in (
            "used_leaf_ranges",
            "signed_blocks",
            "signed_attestations",
        )
    ]
    for value in objects:
        value["future_extension"] = {"arbitrary": [None, 42]}
    assert validate_interchange(document) == []


def test_empty_data_is_not_inferred_to_be_missing_history(document):
    document["data"] = []
    assert validate_interchange(document) == []


@pytest.mark.parametrize("byte_count", [1, 32, 40, 48, 96])
def test_pubkey_length_remains_an_explicit_unresolved_spec_ambiguity(document, byte_count):
    document["data"][0]["pubkey"] = "0x" + "ab" * byte_count
    assert validate_interchange(document) == []


@pytest.mark.parametrize("key", ["", "0x", "abcd", "0Xabcd", "0xabc", "0xgg", "0xab\n"])
def test_pubkey_must_still_be_nonempty_byte_aligned_hex(document, key):
    document["data"][0]["pubkey"] = key
    assert [(issue.code, issue.path) for issue in validate_interchange(document)] == [
        ("pubkey_encoding", "/data/0/pubkey"),
    ]


@pytest.mark.parametrize("field", ["signed_blocks", "signed_attestations"])
def test_omitted_and_known_zero_roots_are_both_valid_but_null_is_not(document, field):
    record = document["data"][0][field][0]
    del record["signing_root"]
    assert validate_interchange(document) == []
    record["signing_root"] = "0x" + "00" * 32
    assert validate_interchange(document) == []
    record["signing_root"] = None
    assert [(issue.code, issue.path) for issue in validate_interchange(document)] == [
        ("schema", f"/data/0/{field}/0/signing_root"),
    ]


@pytest.mark.parametrize("field", ["signed_blocks", "signed_attestations"])
@pytest.mark.parametrize("value", [False, 0, [], {}])
def test_supplied_signing_root_must_be_a_string(document, field, value):
    document["data"][0][field][0]["signing_root"] = value
    assert [(issue.code, issue.path) for issue in validate_interchange(document)] == [
        ("schema", f"/data/0/{field}/0/signing_root"),
    ]


@pytest.mark.parametrize(
    "path,code",
    [
        (("metadata", "genesis_validators_root"), "root_encoding"),
        (("data", 0, "signed_blocks", 0, "signing_root"), "signing_root_encoding"),
        (("data", 0, "signed_attestations", 0, "signing_root"), "signing_root_encoding"),
    ],
)
@pytest.mark.parametrize(
    "value",
    [
        "",
        "0x",
        "0x11",
        "0x" + "aa" * 31,
        "0x" + "aa" * 33,
        "0x" + "gg" * 32,
        "aa" * 32,
        ROOT + "\n",
    ],
)
def test_malformed_roots_are_semantic_errors(document, path, code, value):
    parent_at(document, path)[path[-1]] = value
    assert [(issue.code, issue.path) for issue in validate_interchange(document)] == [
        (code, pointer(path)),
    ]


def test_hex_identity_comparison_is_case_insensitive(document):
    document["metadata"]["genesis_validators_root"] = "0x" + "aB" * 32
    document["data"][0]["pubkey"] = "0xAaBb"
    document["data"][0]["signed_blocks"][0]["signing_root"] = "0x" + "cD" * 32
    assert validate_interchange(document, "0x" + "AB" * 32) == []


@pytest.mark.parametrize("path", INTEGER_PATHS)
@pytest.mark.parametrize("value", ["0", str(2**53 + 1), str(UINT64_MAX)])
def test_slot_and_epoch_uint64_boundaries(document, path, value):
    parent_at(document, path)[path[-1]] = value
    assert validate_interchange(document) == []


@pytest.mark.parametrize("path", INTEGER_PATHS)
@pytest.mark.parametrize(
    "value",
    [
        str(UINT64_MAX + 1),
        "-1",
        "+1",
        "1.0",
        "1e2",
        " 1",
        "1\n",
        "\u0661",
        "",
    ],
)
def test_slot_and_epoch_invalid_decimal_strings(document, path, value):
    parent_at(document, path)[path[-1]] = value
    assert [(issue.code, issue.path) for issue in validate_interchange(document)] == [
        ("integer_encoding", pointer(path)),
    ]


@pytest.mark.parametrize("path", [LEAF_FIRST, LEAF_LAST])
@pytest.mark.parametrize(
    "value",
    [
        str(UINT32_MAX + 1),
        "-1",
        "+1",
        "1.0",
        "1e2",
        " 1",
        "1\n",
        "\u0661",
        "",
    ],
)
def test_leaf_endpoints_require_bounded_ascii_decimal_strings(document, path, value):
    parent_at(document, path)[path[-1]] = value
    assert [(issue.code, issue.path) for issue in validate_interchange(document)] == [
        ("leaf_encoding", pointer(path)),
    ]


@pytest.mark.parametrize("path", [LEAF_FIRST, LEAF_LAST, *INTEGER_PATHS])
def test_very_long_out_of_bounds_input_is_an_issue_not_an_integer_conversion_crash(document, path):
    parent_at(document, path)[path[-1]] = "9" * 10000
    issues = validate_interchange(document)
    assert len(issues) == 1
    assert issues[0].code == (
        "leaf_encoding" if path in (LEAF_FIRST, LEAF_LAST) else "integer_encoding"
    )
    assert issues[0].path == pointer(path)


def test_leading_zero_acceptance_is_local_policy_not_a_public_conformance_requirement(document):
    for path in (LEAF_FIRST, LEAF_LAST, *INTEGER_PATHS):
        parent_at(document, path)[path[-1]] = "0" * 10000 + "1"
    assert validate_interchange(document) == []


def test_require_valid_exposes_structured_issues(document):
    document["metadata"]["interchange_format_version"] = "5"
    with pytest.raises(InvalidInterchange) as caught:
        require_valid_interchange(document)
    assert caught.value.issues == validate_interchange(document)
    assert "/metadata/interchange_format_version" in str(caught.value)
