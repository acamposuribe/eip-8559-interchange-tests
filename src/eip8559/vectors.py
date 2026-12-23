"""Deterministic, hand-specified expectations, independent of the reference oracle.

Never derive expected outcomes by asking the implementation under test.
"""

from copy import deepcopy
from typing import Any

from .encoding import GENERAL_FIRST, UINT32_MAX, UINT64_MAX

CHAIN = "0x" + "11" * 32
OTHER_CHAIN = "0x" + "22" * 32
KEY_A = "0x" + "a1" * 40
KEY_B = "0x" + "b2" * 40
ROOT_A = "0x" + "01" * 32
ROOT_B = "0x" + "02" * 32
ROOT_C = "0x" + "03" * 32
ZERO_ROOT = "0x" + "00" * 32


def item(
    ranges: tuple[tuple[int, int], ...] = (),
    *,
    pubkey: str = KEY_A,
    blocks: list[dict[str, Any]] | None = None,
    attestations: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "pubkey": pubkey,
        "used_leaf_ranges": [{"first": str(a), "last": str(b)} for a, b in ranges],
        "signed_blocks": blocks or [],
        "signed_attestations": attestations or [],
    }


def interchange(*items: dict[str, Any]) -> dict[str, Any]:
    return {
        "metadata": {"interchange_format_version": "6", "genesis_validators_root": CHAIN},
        "data": list(items),
    }


def block(slot: int, root: str | None = ROOT_A) -> dict[str, Any]:
    result = {"slot": str(slot)}
    if root is not None:
        result["signing_root"] = root
    return result


def att(source: int, target: int, root: str | None = ROOT_A) -> dict[str, Any]:
    result = {"source_epoch": str(source), "target_epoch": str(target)}
    if root is not None:
        result["signing_root"] = root
    return result


def message(
    leaf: int, ok: bool, *, pubkey: str = KEY_A, complete: bool | None = None
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "pubkey": pubkey,
        "leaf_index": str(leaf),
        "should_succeed": ok,
    }
    if complete is not None:
        result["should_succeed_complete"] = complete
    return result


def proposal(
    slot: int, leaf: int, ok: bool, root: str = ROOT_A, *, complete: bool | None = None
) -> dict[str, Any]:
    return {**message(leaf, ok, complete=complete), **block(slot, root)}


def vote(
    source: int,
    target: int,
    leaf: int,
    ok: bool,
    root: str = ROOT_A,
    *,
    complete: bool | None = None,
) -> dict[str, Any]:
    return {**message(leaf, ok, complete=complete), **att(source, target, root)}


def step(
    document: Any,
    *,
    ok: bool = True,
    slashable: bool = False,
    blocks: list[dict[str, Any]] | None = None,
    attestations: list[dict[str, Any]] | None = None,
    messages: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "should_succeed": ok,
        "contains_slashable_data": slashable,
        "interchange": document,
        "blocks": blocks or [],
        "attestations": attestations or [],
        "messages": messages or [],
    }


def build_cases() -> dict[str, dict[str, Any]]:
    cases: dict[str, dict[str, Any]] = {}

    def add(
        name: str,
        description: str,
        steps: list[dict[str, Any]],
        *,
        profile: str = "eip8559",
        refs: tuple[str, ...] = ("EIP-8559:conditions",),
    ) -> None:
        category = "should_succeed" if all(s["should_succeed"] for s in steps) else "should_fail"
        path = f"{profile}/{category}/{name}.json"
        if path in cases:
            raise ValueError(f"duplicate test: {path}")
        cases[path] = {
            "format_version": "1",
            "name": name,
            "description": description,
            "spec_refs": list(refs),
            "profile": profile,
            "genesis_validators_root": CHAIN,
            "steps": steps,
        }

    def bad(name: str, document: Any, description: str) -> None:
        add(name, description, [step(document, ok=False)], refs=("EIP-8559:specification",))

    document = interchange(item())
    document["metadata"]["genesis_validators_root"] = OTHER_CHAIN
    bad("wrong_genesis_validators_root", document, "A different chain must be rejected.")
    for value, name in (
        ("5", "version_5_rejected_by_v6_only"),
        ("7", "unknown_version"),
        (6, "numeric_version"),
    ):
        document = interchange(item())
        document["metadata"]["interchange_format_version"] = value
        bad(name, document, "The v6-only importer accepts exactly the string version 6.")
    for field in ("pubkey", "used_leaf_ranges", "signed_blocks", "signed_attestations"):
        document = interchange(item())
        del document["data"][0][field]
        bad("missing_" + field, document, f"The required {field} field cannot be omitted.")
    for field in ("metadata", "data"):
        document = interchange(item())
        del document[field]
        bad("missing_" + field, document, f"The required top-level {field} cannot be omitted.")
    for first, last, name in (
        ("100", "99", "inverted_leaf_range"),
        ("0", "4294967296", "leaf_out_of_bounds_high"),
        ("4294967296", "4294967296", "first_out_of_bounds_high"),
        ("-1", "10", "leaf_negative"),
        ("0x10", "20", "leaf_hex_not_decimal"),
        ("1.0", "20", "leaf_fraction"),
        ("1e1", "20", "leaf_exponent"),
        ("+1", "20", "leaf_plus_sign"),
        (" 1", "20", "leaf_whitespace"),
        ("1\n", "20", "leaf_trailing_newline"),
        ("\u0661", "20", "leaf_non_ascii_decimal"),
        ("", "20", "leaf_empty_string"),
        (0, "20", "leaf_json_number"),
        ("0", None, "leaf_null_endpoint"),
    ):
        document = interchange(item())
        document["data"][0]["used_leaf_ranges"] = [{"first": first, "last": last}]
        bad(name, document, "Range endpoints must encode ordered decimal uint32 values.")
    for field in ("first", "last"):
        document = interchange(item(((1, 2),)))
        del document["data"][0]["used_leaf_ranges"][0][field]
        bad("missing_range_" + field, document, "Both range endpoints are required.")
    document = interchange(item())
    document["data"][0]["used_leaf_ranges"] = None
    bad("ranges_null_not_array", document, "Unknown history cannot be represented by null.")
    bad("interchange_null", None, "An interchange must be an object.")
    bad("interchange_array", [], "An interchange must be an object, not an array.")
    for value, name in (("0xgg", "pubkey_non_hex"), ("0x123", "pubkey_partial_byte")):
        bad(name, interchange(item(pubkey=value)), "Public keys use byte-aligned prefixed hex.")
    document = interchange(item())
    document["metadata"]["genesis_validators_root"] = "0x11"
    bad("genesis_root_wrong_length", document, "A genesis validators root has 32 bytes.")
    bad(
        "block_slot_non_decimal",
        interchange(item(blocks=[{"slot": "-1"}])),
        "Slots are unsigned decimal strings.",
    )
    bad(
        "block_slot_above_uint64",
        interchange(item(blocks=[block(UINT64_MAX + 1)])),
        "Consensus slot values fit uint64.",
    )
    bad(
        "attestation_epoch_non_decimal",
        interchange(item(attestations=[att(-1, 20)])),
        "Epoch values are unsigned decimal strings.",
    )
    bad(
        "signing_root_wrong_length",
        interchange(item(blocks=[block(1, "0x11")])),
        "A signing root has 32 bytes when supplied.",
    )

    add(
        "single_leaf_pop_handoff",
        "The PoP example consumes leaf 0; this is not a universal PoP index.",
        [step(interchange(item(((0, 0),))), messages=[message(0, False), message(1, True)])],
    )
    add(
        "unused_key_empty_ranges",
        "Explicitly fresh history permits unused leaves in the base profile.",
        [step(interchange(item()), messages=[message(0, True), message(GENERAL_FIRST, True)])],
    )
    add(
        "inclusive_bounds_zero_and_max",
        "Both uint32 endpoints are included, without expanding ranges.",
        [
            step(
                interchange(item(((0, 0), (UINT32_MAX, UINT32_MAX)))),
                messages=[
                    message(0, False),
                    message(UINT32_MAX, False),
                    message(1, True),
                    message(UINT32_MAX - 1, True),
                ],
            )
        ],
    )
    add(
        "full_leaf_space_exhausted",
        "A single interval can exhaust all 2**32 leaves.",
        [
            step(
                interchange(item(((0, UINT32_MAX),))),
                messages=[
                    message(0, False),
                    message(GENERAL_FIRST, False),
                    message(UINT32_MAX, False),
                ],
            )
        ],
    )
    add(
        "overlapping_and_unsorted_ranges",
        "Ordering, duplication and overlap do not invalidate ranges.",
        [
            step(
                interchange(item(((500, 600), (100, 550), (500, 600)))),
                messages=[
                    message(100, False),
                    message(525, False),
                    message(600, False),
                    message(99, True),
                    message(601, True),
                ],
            )
        ],
    )
    add(
        "adjacent_ranges",
        "Adjacent intervals cover both sides of their shared boundary.",
        [
            step(
                interchange(item(((10, 20), (21, 30)))),
                messages=[
                    message(20, False),
                    message(21, False),
                    message(31, True),
                ],
            )
        ],
    )
    add(
        "disjoint_ranges_preserve_unused_gap",
        "Do not accidentally mark gaps between separate ranges as used.",
        [
            step(
                interchange(item(((100, 200), (300, 400)))),
                messages=[
                    message(200, False),
                    message(300, False),
                    message(201, True),
                    message(250, True),
                    message(299, True),
                ],
            )
        ],
    )
    add(
        "gap_treated_as_used",
        "Leaf 35775 lies inside the single exported range, even if never signed.",
        [
            step(
                interchange(item(((32768, 35776),))),
                messages=[
                    message(32768, False),
                    message(35775, False),
                    message(35776, False),
                    message(32767, True),
                    message(35777, True),
                ],
            )
        ],
    )
    add(
        "example_leaf_not_globally_reserved",
        "Leaf 35775 is only blocked when covered by actual history.",
        [step(interchange(item()), messages=[message(35775, True)])],
    )
    add(
        "duplicate_pubkey_entries",
        "Union every entry for a key, including empty duplicate entries.",
        [
            step(
                interchange(item(((1, 3),)), item(((8, 10),)), item()),
                messages=[
                    message(1, False),
                    message(10, False),
                    message(4, True),
                ],
            )
        ],
    )
    add(
        "safe_slot_reused_leaf",
        "A safe higher block slot does not authorize an imported used leaf.",
        [
            step(
                interchange(item(((50, 50),), blocks=[block(100)])),
                blocks=[
                    proposal(101, 50, False, ROOT_B),
                    proposal(102, 51, True, ROOT_C),
                ],
            )
        ],
    )
    add(
        "fresh_leaf_slashable_block",
        "A fresh leaf does not authorize a double proposal.",
        [
            step(
                interchange(item(blocks=[block(100)])),
                blocks=[
                    proposal(100, 1, False, ROOT_B),
                    proposal(101, 2, True, ROOT_C),
                ],
            )
        ],
    )
    add(
        "fresh_leaf_surround_attestation",
        "Reject both strict surround directions using fresh leaves.",
        [
            step(
                interchange(item(attestations=[att(10, 20)])),
                attestations=[
                    vote(9, 21, 1, False, ROOT_B),
                    vote(11, 19, 2, False, ROOT_C),
                    vote(10, 21, 3, True, ROOT_B),
                ],
            )
        ],
    )
    add(
        "fresh_leaf_double_vote",
        "A different root at the same target epoch remains slashable.",
        [
            step(
                interchange(item(attestations=[att(10, 20)])),
                attestations=[
                    vote(10, 20, 1, False, ROOT_B),
                    vote(11, 20, 2, False, ROOT_C),
                ],
            )
        ],
    )
    add(
        "idempotent_same_signing_root_reused_leaf",
        "Repeat-root exceptions never override imported used leaves.",
        [step(interchange(item(((7, 7),), blocks=[block(100)])), blocks=[proposal(100, 7, False)])],
    )
    add(
        "repeat_block_fresh_leaf_strategy_difference",
        "Complete history may repeat a known block on a fresh leaf.",
        [
            step(
                interchange(item(((7, 7),), blocks=[block(100)])),
                blocks=[
                    proposal(100, 8, False, complete=True),
                    proposal(101, 9, True, ROOT_B),
                ],
            )
        ],
        refs=("EIP-3076:conditions-1-2", "EIP-8559:conditions"),
    )
    add(
        "repeat_attestation_fresh_leaf_strategy_difference",
        "Complete history may repeat a known vote on a fresh leaf.",
        [
            step(
                interchange(item(attestations=[att(10, 20)])),
                attestations=[
                    vote(10, 20, 1, False, complete=True),
                    vote(10, 21, 2, True, ROOT_B),
                ],
            )
        ],
    )
    add(
        "missing_block_root_is_not_zero",
        "An omitted root is unknown, not the known all-zero root.",
        [
            step(
                interchange(item(blocks=[block(100, None)])),
                blocks=[
                    proposal(100, 1, False, ZERO_ROOT),
                    proposal(101, 2, True, ZERO_ROOT),
                ],
            )
        ],
    )
    add(
        "missing_attestation_root",
        "An unknown-root imported vote cannot establish a repeat.",
        [
            step(
                interchange(item(attestations=[att(10, 20, None)])),
                attestations=[
                    vote(10, 20, 1, False, ZERO_ROOT),
                    vote(10, 21, 2, True, ROOT_B),
                ],
            )
        ],
    )
    add(
        "known_zero_root_can_repeat",
        "A genuine zero root is known history and distinct from absence.",
        [
            step(
                interchange(item(blocks=[block(100, ZERO_ROOT)])),
                blocks=[
                    proposal(100, 1, False, ZERO_ROOT, complete=True),
                ],
            )
        ],
    )
    add(
        "block_lower_watermark",
        "An unknown older block must not be signed after import.",
        [
            step(
                interchange(item(blocks=[block(100)])),
                blocks=[
                    proposal(99, 1, False, ROOT_B),
                    proposal(101, 2, True, ROOT_C),
                ],
            )
        ],
        refs=("EIP-3076:condition-2",),
    )
    add(
        "attestation_source_and_target_watermarks",
        "Enforce strict source and inclusive target lower bounds.",
        [
            step(
                interchange(item(attestations=[att(10, 20)])),
                attestations=[
                    vote(9, 21, 1, False, ROOT_B),
                    vote(10, 19, 2, False, ROOT_C),
                    vote(10, 21, 3, True, ROOT_B),
                ],
            )
        ],
        refs=("EIP-3076:conditions-4-5",),
    )
    add(
        "within_import_block_gap_strategy_difference",
        "A complete database can accept a safe interior slot.",
        [
            step(
                interchange(item(blocks=[block(10), block(100, ROOT_B)])),
                blocks=[
                    proposal(50, 1, False, ROOT_C, complete=True),
                    proposal(101, 2, True, ROOT_C),
                ],
            )
        ],
    )
    add(
        "within_import_attestation_gap_strategy_difference",
        "Detailed history distinguishes a safe interior vote.",
        [
            step(
                interchange(item(attestations=[att(5, 10), att(10, 20, ROOT_B)])),
                attestations=[
                    vote(5, 15, 1, False, ROOT_C, complete=True),
                    vote(10, 21, 2, True, ROOT_C),
                ],
            )
        ],
    )
    add(
        "multi_step_sequential_imports",
        "Overlapping imports monotonically union leaf history.",
        [
            step(interchange(item(((0, 100),)))),
            step(
                interchange(item(((50, 200),))),
                messages=[
                    message(0, False),
                    message(150, False),
                    message(200, False),
                    message(201, True),
                ],
            ),
        ],
    )
    add(
        "stale_and_empty_imports_never_erase_leaves",
        "Neither older ranges nor explicit empty history reset state.",
        [
            step(interchange(item(((100, 200),))), messages=[message(250, True)]),
            step(interchange(item(((10, 20),)))),
            step(
                interchange(item()),
                messages=[message(150, False), message(250, False), message(21, True)],
            ),
        ],
    )
    add(
        "sequential_block_import_floor",
        "A later imported lower bound survives accumulation of older records.",
        [
            step(interchange(item(blocks=[block(10)]))),
            step(
                interchange(item(blocks=[block(100, ROOT_B)])),
                blocks=[
                    proposal(50, 1, False, ROOT_C),
                    proposal(101, 2, True, ROOT_C),
                ],
            ),
        ],
        refs=("EIP-3076:advice-for-complete-databases", "EIP-3076:condition-2"),
    )
    add(
        "stale_block_import_floor",
        "A stale import never lowers an existing block watermark.",
        [
            step(interchange(item(blocks=[block(100)]))),
            step(
                interchange(item(blocks=[block(10, ROOT_B)])),
                blocks=[
                    proposal(50, 1, False, ROOT_C),
                    proposal(101, 2, True, ROOT_C),
                ],
            ),
        ],
    )
    add(
        "sequential_attestation_import_floor",
        "Imported source/target bounds never regress on stale history.",
        [
            step(interchange(item(attestations=[att(10, 20)]))),
            step(
                interchange(item(attestations=[att(5, 10, ROOT_B)])),
                attestations=[
                    vote(9, 21, 1, False, ROOT_C),
                    vote(10, 19, 2, False, ROOT_C),
                    vote(10, 21, 3, True, ROOT_C),
                ],
            ),
        ],
    )
    add(
        "duplicate_pubkey_histories_aggregate_before_minima",
        "Split entries are one import, not sequential imports.",
        [
            step(
                interchange(item(blocks=[block(10)]), item(blocks=[block(100, ROOT_B)])),
                blocks=[
                    proposal(50, 1, False, ROOT_C, complete=True),
                ],
            )
        ],
    )
    add(
        "successful_signing_consumes_leaf_across_message_types",
        "A successful proposal consumes its leaf for every duty.",
        [
            step(
                interchange(item()),
                blocks=[proposal(100, 10, True)],
                attestations=[
                    vote(10, 20, 10, False, ROOT_B),
                    vote(10, 21, 11, True, ROOT_C),
                ],
                messages=[message(10, False), message(11, False), message(12, True)],
            )
        ],
    )
    add(
        "signed_message_state_survives_empty_import",
        "Local signing state must persist across imports.",
        [
            step(interchange(item()), messages=[message(5, True)], blocks=[proposal(100, 6, True)]),
            step(
                interchange(item()),
                blocks=[
                    proposal(101, 5, False, ROOT_B),
                    proposal(100, 7, False, ROOT_C),
                    proposal(101, 8, True, ROOT_B),
                ],
            ),
        ],
    )
    add(
        "builder_key_empty_blocks_attestations",
        "Builder messages use identical range protection.",
        [
            step(
                interchange(item(((GENERAL_FIRST, 1049000),))),
                messages=[
                    message(1049000, False),
                    message(1049001, True),
                ],
            )
        ],
    )
    add(
        "multi_key_isolation",
        "Leaf history and successful signing are isolated by public key.",
        [
            step(
                interchange(item(((0, 1000),)), item(((5000, 6000),), pubkey=KEY_B)),
                messages=[
                    message(500, True, pubkey=KEY_B),
                    message(500, False),
                    message(5000, True),
                    message(5000, False, pubkey=KEY_B),
                ],
            )
        ],
    )
    add(
        "multi_key_slashing_history_isolation",
        "One key's block/attestation history does not constrain another.",
        [
            step(
                interchange(
                    item(blocks=[block(100)], attestations=[att(10, 20)]), item(pubkey=KEY_B)
                ),
                blocks=[{**proposal(100, 1, True, ROOT_B), "pubkey": KEY_B}],
                attestations=[{**vote(10, 20, 2, True, ROOT_B), "pubkey": KEY_B}],
            )
        ],
    )
    add(
        "uint64_slot_boundary",
        "Slot parsing must not lose precision above JavaScript's safe integer range.",
        [
            step(
                interchange(item(blocks=[block(UINT64_MAX - 1)])),
                blocks=[
                    proposal(UINT64_MAX, 1, True, ROOT_B),
                ],
            )
        ],
    )
    add(
        "genesis_attestation",
        "Source and target zero are valid interchange history.",
        [
            step(
                interchange(item(attestations=[att(0, 0, None)])),
                attestations=[
                    vote(0, 0, 1, False),
                    vote(0, 1, 2, True, ROOT_B),
                ],
            )
        ],
    )
    add(
        "inverted_epoch_history_preserved",
        "Import preserves source>target history rather than clamping or dropping it.",
        [
            step(
                interchange(item(attestations=[att(10, 5)])),
                attestations=[
                    vote(9, 11, 1, False, ROOT_B),
                    vote(10, 11, 2, True, ROOT_C),
                ],
            )
        ],
    )
    add(
        "slashable_block_history_conditional_import",
        "A client may reject slashable history, or import it and enforce every check.",
        [
            step(
                interchange(item(blocks=[block(100), block(100, ROOT_B)])),
                slashable=True,
                blocks=[proposal(100, 1, False), proposal(101, 2, True, ROOT_C)],
            ),
            step(interchange(item()), messages=[message(2, False)]),
        ],
    )
    add(
        "slashable_attestation_history_conditional_import",
        "A repeat match cannot override another conflicting imported vote.",
        [
            step(
                interchange(item(attestations=[att(10, 20), att(10, 20, ROOT_B)])),
                slashable=True,
                attestations=[vote(10, 20, 1, False), vote(10, 21, 2, True, ROOT_C)],
            )
        ],
    )

    for profile in ("erc8570-duty", "erc8570-occasional"):
        duty = profile == "erc8570-duty"
        add(
            "signer_kind_partition_boundaries",
            "A signer must stay in the leaf range assigned to its kind.",
            [
                step(
                    interchange(item()),
                    messages=[
                        message(0, not duty),
                        message(GENERAL_FIRST - 1, not duty),
                        message(GENERAL_FIRST, duty),
                        message(UINT32_MAX, duty),
                    ],
                )
            ],
            profile=profile,
            refs=("ERC-8570:leaf-ranges",),
        )
        add(
            "import_history_from_both_ranges",
            "Import retains both leaf zones, regardless of the signer's own zone.",
            [
                step(
                    interchange(item(((42000, 42000), (GENERAL_FIRST, 1050000)))),
                    messages=[
                        message(42000, False),
                        message(GENERAL_FIRST, False),
                        message(1050001 if duty else 42001, True),
                    ],
                )
            ],
            profile=profile,
            refs=("ERC-8570:leaf-ranges", "EIP-8559:conditions"),
        )
        lo, hi = (GENERAL_FIRST, UINT32_MAX) if duty else (0, GENERAL_FIRST - 1)
        add(
            "signer_kind_range_exhausted",
            "Exhausting one zone does not permit crossing into the other.",
            [
                step(
                    interchange(item(((lo, hi),))),
                    messages=[
                        message(lo, False),
                        message(hi, False),
                        message(0 if duty else GENERAL_FIRST, False),
                    ],
                )
            ],
            profile=profile,
            refs=("ERC-8570:leaf-ranges",),
        )
        add(
            "local_signing_history_enforced",
            "The signer consumes fresh leaves within its allowed range.",
            [
                step(
                    interchange(item()),
                    messages=[message(lo, True), message(lo, False), message(lo + 1, True)],
                )
            ],
            profile=profile,
            refs=("ERC-8570:definitions-history",),
        )

    # Ensure callers cannot mutate generator-owned state through shared payloads.
    return deepcopy(dict(sorted(cases.items())))
