"""State-management conformance; these tests perform no key/signature operations."""

from copy import deepcopy
from itertools import product

import pytest

from eip8559.encoding import GENERAL_FIRST, UINT32_MAX, UINT64_MAX
from eip8559.model import Attestation, Block, ProtectionDB, make_reference

CHAIN = "0x" + "11" * 32
ROOT = "0x" + "22" * 32
OTHER_ROOT = "0x" + "33" * 32
ZERO_ROOT = "0x" + "00" * 32
KEY = "0xaabb"
OTHER_KEY = "0xccdd"


def block(slot, root=ROOT):
    record = {"slot": str(slot)}
    if root is not None:
        record["signing_root"] = root
    return record


def attestation(source, target, root=ROOT):
    record = {"source_epoch": str(source), "target_epoch": str(target)}
    if root is not None:
        record["signing_root"] = root
    return record


def entry(pubkey=KEY, ranges=(), blocks=(), attestations=()):
    return {
        "pubkey": pubkey,
        "used_leaf_ranges": [{"first": str(a), "last": str(b)} for a, b in ranges],
        "signed_blocks": list(blocks),
        "signed_attestations": list(attestations),
    }


def interchange(*entries, chain=CHAIN):
    return {
        "metadata": {"interchange_format_version": "6", "genesis_validators_root": chain},
        "data": list(entries),
    }


def request(kind, leaf=100, pubkey=KEY, root=ROOT, slot=30, source=20, target=30):
    record = {"pubkey": pubkey, "leaf_index": str(leaf)}
    if kind == "block":
        record.update(block(slot, root))
    elif kind == "attestation":
        record.update(attestation(source, target, root))
    return record


def running_db(*entries, strategy="complete", profile="eip8559"):
    db = ProtectionDB(CHAIN, strategy, profile)
    assert db.import_interchange(interchange(*(entries or (entry(),)))) == "accepted"
    db.start()
    return db


@pytest.mark.parametrize("strategy", ["minimal", "complete"])
def test_import_aggregates_duplicate_keys_ranges_and_histories_before_minima(strategy):
    db = ProtectionDB(CHAIN, strategy)
    document = interchange(
        entry("0xAABB", [(9, 12), (3, 5), (3, 5)], [block(20)], [attestation(8, 15)]),
        entry(KEY, [(5, 9), (0, 0)], [block(5)], [attestation(2, 10)]),
    )
    original = deepcopy(document)
    assert db.import_interchange(document) == "accepted"
    assert document == original
    assert set(db.history) == {KEY}
    state = db.history[KEY]
    assert state.leaves.ranges == ((0, 0), (3, 12))
    assert state.blocks == {Block(5, ROOT), Block(20, ROOT)}
    assert state.attestations == {Attestation(2, 10, ROOT), Attestation(8, 15, ROOT)}
    assert (state.block_floor, state.source_floor, state.target_floor) == (5, 2, 10)


def test_source_and_target_import_minima_are_computed_independently():
    # Slashable imported histories may still be accepted. Minima need not be
    # supplied by the same record, and source > target is not a schema violation.
    db = running_db(entry(attestations=[attestation(30, 20), attestation(10, 40)]))
    state = db.history[KEY]
    assert (state.source_floor, state.target_floor) == (10, 20)
    assert Attestation(30, 20, ROOT) in state.attestations


def test_source_greater_than_target_is_imported_without_clamping():
    db = running_db(entry(attestations=[attestation(30, 20)]))
    state = db.history[KEY]
    assert state.attestations == {Attestation(30, 20, ROOT)}
    assert (state.source_floor, state.target_floor) == (30, 20)
    assert db.attempt("attestation", request("attestation", source=30, target=20)) is True


@pytest.mark.parametrize("size", [1, 2, 32, 48, 96, 257])
def test_arbitrary_nonempty_pubkey_byte_lengths_are_deliberately_supported(size):
    pubkey = "0x" + "AB" * size
    db = running_db(entry(pubkey))
    assert db.attempt("message", request("message", pubkey=pubkey.lower())) is True
    assert list(db.history) == [pubkey.lower()]


def test_key_histories_and_leaf_indices_are_isolated_by_normalized_pubkey():
    db = running_db(entry(), entry(OTHER_KEY))
    assert db.attempt("block", request("block", leaf=7, slot=10)) is True
    assert (
        db.attempt("block", request("block", leaf=7, pubkey=OTHER_KEY, slot=10, root=OTHER_ROOT))
        is True
    )
    assert db.attempt("message", request("message", leaf=7, pubkey="0xAABB")) is False
    assert db.attempt("message", request("message", leaf=8, pubkey="0xdead")) is False
    assert "unknown" in db.last_reason
    assert "0xdead" not in db.history
    assert db.attempt("block", request("block", leaf=8, pubkey=OTHER_KEY, slot=11)) is True


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {},
        {"metadata": {}, "data": []},
        interchange(entry(ranges=[(2, 1)])),
        interchange(entry(ranges=[(0, UINT32_MAX + 1)])),
        interchange(entry(blocks=[block(UINT64_MAX + 1)])),
        interchange(entry(attestations=[attestation(-1, 2)])),
        interchange(entry("0xabc")),
        interchange(entry(blocks=[block(1, "0x00")])),
        interchange(entry(), chain="0x" + "ff" * 32),
    ],
)
def test_failed_import_is_rejected_without_changing_existing_state(bad):
    db = running_db(entry(ranges=[(2, 5)], blocks=[block(10)]))
    db.stop()
    before = deepcopy(db.history)
    assert db.import_interchange(bad) == "rejected"
    assert db.last_reason
    assert db.history == before


def test_failed_import_is_atomic_when_a_later_key_is_malformed():
    db = running_db(entry())
    db.stop()
    before = deepcopy(db.history)
    document = interchange(entry(ranges=[(100, 200)]), entry(OTHER_KEY, [(9, 8)]))
    assert db.import_interchange(document) == "rejected"
    assert db.history == before


@pytest.mark.parametrize("kind", ["block", "attestation"])
@pytest.mark.parametrize("imported_root", [None, ZERO_ROOT])
def test_missing_roots_are_not_equal_to_real_zero_roots(kind, imported_root):
    imported = (
        entry(blocks=[block(10, imported_root)])
        if kind == "block"
        else entry(attestations=[attestation(5, 10, imported_root)])
    )
    db = running_db(imported)
    attempt = request(kind, slot=10, source=5, target=10, root=ZERO_ROOT)
    assert db.attempt(kind, attempt) is (imported_root == ZERO_ROOT)


@pytest.mark.parametrize("kind", ["block", "attestation"])
def test_two_absent_roots_do_not_establish_a_repeat(kind):
    imported = (
        entry(blocks=[block(10, None)])
        if kind == "block"
        else entry(attestations=[attestation(5, 10, None)])
    )
    db = running_db(imported)
    assert db.attempt(kind, request(kind, slot=10, source=5, target=10, root=None)) is False


@pytest.mark.parametrize("strategy", ["minimal", "complete"])
def test_eip3076_condition_1_rejects_conflicting_block_at_imported_slot(strategy):
    db = running_db(entry(blocks=[block(10), block(20)]), strategy=strategy)
    assert db.attempt("block", request("block", slot=20, root=OTHER_ROOT)) is False


@pytest.mark.parametrize("strategy", ["minimal", "complete"])
@pytest.mark.parametrize("slot", [0, 9, 10])
def test_eip3076_condition_2_rejects_at_or_below_imported_block_minimum(strategy, slot):
    db = running_db(entry(blocks=[block(10)]), strategy=strategy)
    assert db.attempt("block", request("block", slot=slot, root=OTHER_ROOT)) is False


@pytest.mark.parametrize("strategy", ["minimal", "complete"])
@pytest.mark.parametrize("source,target", [(6, 10), (6, 9), (4, 11)])
def test_eip3076_condition_3_rejects_double_vote_and_both_surround_directions(
    strategy, source, target
):
    db = running_db(entry(attestations=[attestation(0, 1), attestation(5, 10)]), strategy=strategy)
    assert (
        db.attempt(
            "attestation", request("attestation", source=source, target=target, root=OTHER_ROOT)
        )
        is False
    )


@pytest.mark.parametrize("strategy", ["minimal", "complete"])
def test_eip3076_condition_4_rejects_source_below_imported_minimum(strategy):
    db = running_db(entry(attestations=[attestation(5, 10)]), strategy=strategy)
    assert db.attempt("attestation", request("attestation", source=4, target=12)) is False


@pytest.mark.parametrize("strategy", ["minimal", "complete"])
@pytest.mark.parametrize("target", [8, 9, 10])
def test_eip3076_condition_5_rejects_at_or_below_imported_target_minimum(strategy, target):
    db = running_db(entry(attestations=[attestation(5, 10)]), strategy=strategy)
    assert (
        db.attempt("attestation", request("attestation", source=5, target=target, root=OTHER_ROOT))
        is False
    )


@pytest.mark.parametrize("kind", ["block", "attestation"])
@pytest.mark.parametrize("strategy,expected", [("minimal", False), ("complete", True)])
def test_complete_can_repeat_known_root_on_a_fresh_leaf_but_minimal_may_refuse(
    kind, strategy, expected
):
    imported = (
        entry(blocks=[block(10)]) if kind == "block" else entry(attestations=[attestation(5, 10)])
    )
    db = running_db(imported, strategy=strategy)
    assert db.attempt(kind, request(kind, slot=10, source=5, target=10)) is expected


@pytest.mark.parametrize("kind", ["block", "attestation"])
@pytest.mark.parametrize("strategy,expected", [("minimal", False), ("complete", True)])
def test_complete_retains_safe_gap_liveness_while_minimal_uses_maxima(kind, strategy, expected):
    imported = (
        entry(blocks=[block(10), block(30)])
        if kind == "block"
        else entry(attestations=[attestation(5, 10), attestation(5, 30)])
    )
    db = running_db(imported, strategy=strategy)
    assert db.attempt(kind, request(kind, slot=20, source=5, target=20)) is expected


@pytest.mark.parametrize("strategy", ["minimal", "complete"])
def test_new_slots_and_equal_source_higher_target_are_live(strategy):
    db = running_db(entry(blocks=[block(10)], attestations=[attestation(5, 10)]), strategy=strategy)
    assert db.attempt("block", request("block", leaf=100, slot=11)) is True
    assert db.attempt("attestation", request("attestation", leaf=101, source=5, target=11)) is True


def test_floors_advance_per_import_and_never_retreat_on_stale_or_empty_imports():
    db = ProtectionDB(CHAIN)
    assert (
        db.import_interchange(
            interchange(entry(blocks=[block(10)], attestations=[attestation(5, 10)]))
        )
        == "accepted"
    )
    assert (
        db.import_interchange(
            interchange(
                entry(
                    blocks=[block(100), block(110)],
                    attestations=[attestation(50, 100), attestation(60, 110)],
                )
            )
        )
        == "accepted"
    )
    for document in (
        interchange(entry(blocks=[block(1)], attestations=[attestation(1, 2)])),
        interchange(entry()),
        interchange(),
    ):
        assert db.import_interchange(document) == "accepted"
        state = db.history[KEY]
        assert (state.block_floor, state.source_floor, state.target_floor) == (100, 50, 100)
    db.start()
    assert db.attempt("block", request("block", slot=75)) is False
    assert db.attempt("attestation", request("attestation", source=40, target=75)) is False
    assert db.attempt("block", request("block", leaf=101, slot=111)) is True
    assert (
        db.attempt("attestation", request("attestation", leaf=102, source=60, target=111)) is True
    )


def test_one_sided_import_advances_only_its_own_message_floors():
    db = ProtectionDB(CHAIN)
    assert (
        db.import_interchange(
            interchange(entry(blocks=[block(10)], attestations=[attestation(5, 10)]))
        )
        == "accepted"
    )
    assert db.import_interchange(interchange(entry(blocks=[block(100)]))) == "accepted"
    state = db.history[KEY]
    assert (state.block_floor, state.source_floor, state.target_floor) == (100, 5, 10)
    assert (
        db.import_interchange(interchange(entry(attestations=[attestation(50, 90)]))) == "accepted"
    )
    state = db.history[KEY]
    assert (state.block_floor, state.source_floor, state.target_floor) == (100, 50, 90)


@pytest.mark.parametrize(
    "first_kind,second_kind", list(product(["block", "attestation", "message"], repeat=2))
)
def test_successful_sign_consumes_leaf_across_all_message_types(first_kind, second_kind):
    db = running_db()
    assert db.attempt(first_kind, request(first_kind, leaf=17)) is True
    assert 17 in db.history[KEY].leaves
    assert db.attempt(second_kind, request(second_kind, leaf=17)) is False
    assert "leaf" in db.last_reason


@pytest.mark.parametrize("kind", ["block", "attestation"])
def test_successful_sign_stores_slashing_history_and_rejects_conflict_on_fresh_leaf(kind):
    db = running_db()
    assert db.attempt(kind, request(kind, leaf=1, slot=10, source=5, target=10)) is True
    state = db.history[KEY]
    if kind == "block":
        assert Block(10, ROOT) in state.blocks
    else:
        assert Attestation(5, 10, ROOT) in state.attestations
    assert (
        db.attempt(kind, request(kind, leaf=2, slot=10, source=5, target=10, root=OTHER_ROOT))
        is False
    )
    assert db.attempt(kind, request(kind, leaf=3, slot=10, source=5, target=10)) is True


@pytest.mark.parametrize("leaf", [0, UINT32_MAX])
def test_eip8559_allows_full_uint32_leaf_domain(leaf):
    db = running_db()
    assert db.attempt("message", request("message", leaf=leaf)) is True


@pytest.mark.parametrize(
    "profile,leaf,expected",
    [
        ("erc8570-duty", GENERAL_FIRST - 1, False),
        ("erc8570-duty", GENERAL_FIRST, True),
        ("erc8570-duty", UINT32_MAX, True),
        ("erc8570-occasional", 0, True),
        ("erc8570-occasional", GENERAL_FIRST - 1, True),
        ("erc8570-occasional", GENERAL_FIRST, False),
    ],
)
def test_optional_profile_partition_boundaries(profile, leaf, expected):
    db = running_db(profile=profile)
    assert db.attempt("message", request("message", leaf=leaf)) is expected


@pytest.mark.parametrize(
    "patch",
    [
        {"leaf_index": "-1"},
        {"leaf_index": str(UINT32_MAX + 1)},
        {"leaf_index": "１"},
        {"leaf_index": 1},
        {"pubkey": "0xa"},
        {"slot": str(UINT64_MAX + 1)},
        {"signing_root": "0x00"},
    ],
)
def test_malformed_sign_requests_are_rejected(patch):
    db = running_db()
    value = request("block")
    value.update(patch)
    assert db.attempt("block", value) is False
    assert db.last_reason


@pytest.mark.parametrize("missing", ["pubkey", "leaf_index", "slot"])
def test_missing_required_sign_request_fields_are_rejected(missing):
    db = running_db()
    value = request("block")
    del value[missing]
    assert db.attempt("block", value) is False


def test_import_export_require_stopped_signer_and_stopped_signer_cannot_sign():
    db = ProtectionDB(CHAIN)
    assert db.import_interchange(interchange(entry())) == "accepted"
    assert db.attempt("message", request("message")) is False
    assert "stopped" in db.last_reason
    db.start()
    before = deepcopy(db.history)
    assert db.import_interchange(interchange(entry(ranges=[(0, 100)]))) == "rejected"
    assert "stopped" in db.last_reason
    assert db.history == before
    with pytest.raises(RuntimeError, match="stopped"):
        db.export_interchange()
    db.stop()
    assert db.export_interchange()["data"][0]["pubkey"] == KEY


def test_export_locks_keys_until_each_is_explicitly_imported_again():
    db = running_db(entry(), entry(OTHER_KEY))
    db.stop()
    exported = db.export_interchange()
    db.start()
    for pubkey in (KEY, OTHER_KEY):
        assert db.attempt("message", request("message", pubkey=pubkey)) is False
        assert "export" in db.last_reason
    db.stop()
    assert db.import_interchange(interchange()) == "accepted"
    assert db.import_interchange(interchange(entry(KEY))) == "accepted"
    db.start()
    assert db.attempt("message", request("message", leaf=101, pubkey=KEY)) is True
    assert db.attempt("message", request("message", leaf=101, pubkey=OTHER_KEY)) is False
    db.stop()
    assert db.import_interchange(exported) == "accepted"
    db.start()
    assert db.attempt("message", request("message", leaf=102, pubkey=OTHER_KEY)) is True


@pytest.mark.parametrize("strategy", ["minimal", "complete"])
def test_conservative_export_reimport_preserves_leaves_and_slashing_safety(strategy):
    source = running_db(
        entry(
            ranges=[(0, 5), (UINT32_MAX, UINT32_MAX)],
            blocks=[block(10), block(20)],
            attestations=[attestation(2, 5), attestation(5, 10)],
        ),
        strategy=strategy,
    )
    assert source.attempt("message", request("message", leaf=8)) is True
    source.stop()
    exported = source.export_interchange()
    item = exported["data"][0]
    # Export minifies histories and drops roots: repeat liveness is not promised.
    assert item["signed_blocks"] == [{"slot": "20"}]
    assert item["signed_attestations"] == [{"source_epoch": "5", "target_epoch": "10"}]
    target = ProtectionDB(CHAIN, strategy)
    assert target.import_interchange(exported) == "accepted"
    assert target.history[KEY].leaves == source.history[KEY].leaves
    target.start()
    for leaf in (0, 5, 8, UINT32_MAX):
        assert target.attempt("message", request("message", leaf=leaf)) is False
    for slot in (9, 10, 15, 20):
        assert (
            target.attempt("block", request("block", leaf=100 + slot, slot=slot, root=OTHER_ROOT))
            is False
        )
    for index, (s, t) in enumerate([(2, 5), (3, 4), (1, 11), (5, 10), (4, 9)]):
        assert (
            target.attempt(
                "attestation",
                request("attestation", leaf=200 + index, source=s, target=t, root=OTHER_ROOT),
            )
            is False
        )
    assert target.attempt("block", request("block", leaf=300, slot=21)) is True
    assert (
        target.attempt("attestation", request("attestation", leaf=301, source=5, target=11)) is True
    )


def test_make_reference_supports_the_positional_factory_contract_and_normalizes_chain():
    db = make_reference(CHAIN.upper().replace("0X", "0x"), "minimal", "eip8559")
    assert isinstance(db, ProtectionDB)
    assert (db.chain_root, db.strategy, db.profile) == (CHAIN, "minimal", "eip8559")
    assert db.running is False


@pytest.mark.parametrize("strategy,profile", [("unknown", "eip8559"), ("complete", "unknown")])
def test_unsupported_strategy_or_profile_is_explicit_error(strategy, profile):
    with pytest.raises(ValueError):
        ProtectionDB(CHAIN, strategy, profile)


def test_unknown_request_kind_is_explicit_error():
    db = running_db()
    with pytest.raises(ValueError, match="kind"):
        db.attempt("unknown", request("message"))


def test_advanced_source_floor_blocks_an_old_exact_repeat_without_a_new_slash_conflict():
    db = ProtectionDB(CHAIN)
    assert (
        db.import_interchange(interchange(entry(attestations=[attestation(5, 10)]))) == "accepted"
    )
    assert (
        db.import_interchange(interchange(entry(attestations=[attestation(20, 30)]))) == "accepted"
    )
    db.start()
    # The old known-root repeat passes the target repeat exception, but not the
    # independent monotone source bound introduced by the second import.
    assert db.attempt("attestation", request("attestation", source=5, target=10)) is False


def test_full_uint32_leaf_import_is_compact_and_prevents_any_sampled_leaf_reuse():
    db = running_db(entry(ranges=[(0, UINT32_MAX)]))
    assert db.history[KEY].leaves.ranges == ((0, UINT32_MAX),)
    for leaf in (0, 1, GENERAL_FIRST - 1, GENERAL_FIRST, UINT32_MAX):
        assert db.attempt("message", request("message", leaf=leaf)) is False


def test_failed_import_does_not_unlock_an_exported_key():
    db = running_db()
    db.stop()
    db.export_interchange()
    assert db.import_interchange(interchange(entry(), chain=OTHER_ROOT)) == "rejected"
    db.start()
    assert db.attempt("message", request("message")) is False
    assert "export" in db.last_reason


def test_successful_signing_above_import_floor_does_not_advance_the_complete_import_floor():
    db = running_db(entry(blocks=[block(10)], attestations=[attestation(5, 10)]))
    assert db.attempt("block", request("block", leaf=100, slot=30)) is True
    assert db.attempt("attestation", request("attestation", leaf=101, source=5, target=30)) is True
    assert db.attempt("block", request("block", leaf=102, slot=20)) is True
    assert db.attempt("attestation", request("attestation", leaf=103, source=5, target=20)) is True
