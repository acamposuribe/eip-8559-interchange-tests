"""Opt-in black-box checks of an independent v6 exporter/PoP reservation module.

This is deliberately NOT a full signer adapter. No target validation is replaced
with our validator, and no secret keys or signatures are used. Only the random
candidate source is controlled to make boundary tests finite and reproducible.
"""

import argparse
import importlib
import json
import subprocess
import sys
import tempfile
from collections import Counter
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from importlib.resources import files
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import patch

from ..encoding import GENERAL_FIRST, UINT32_MAX
from ..jsonio import dumps, load, loads
from ..model import ProtectionDB
from ..validation import validate_interchange
from ..vectors import CHAIN, KEY_A, KEY_B, att, block, build_cases, interchange, item

# These cases depend on our interpretation of lexical canonicality or validation
# of preserved block/attestation payloads outside the reservation API's purpose.
# Report differences honestly; don't label these additional normative range bugs.
INTERPRETATION_CASES = frozenset(
    {
        "attestation_epoch_non_decimal",
        "block_slot_above_uint64",
        "block_slot_non_decimal",
        "signing_root_wrong_length",
        "leaf_non_ascii_decimal",
        "leaf_plus_sign",
        "leaf_trailing_newline",
        "leaf_whitespace",
    }
)


def target_pin() -> dict[str, Any]:
    return loads(
        files("eip8559").joinpath("integrations", "ethstaker-target.json").read_text("utf-8")
    )


def verify_checkout(checkout: Path) -> dict[str, Any]:
    """Verify the commit and all imported upstream source before executing it."""
    pin = target_pin()
    checkout = checkout.resolve()
    result = subprocess.run(
        ["git", "-C", str(checkout), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if result.stdout.strip() != pin["revision"]:
        raise ValueError(f"expected upstream revision {pin['revision']}")
    for record in pin["files"]:
        path = checkout / record["path"]
        if not path.is_file() or sha256(path.read_bytes()).hexdigest() != record["sha256"]:
            raise ValueError(f"upstream source differs from pin: {record['path']}")
    # Also disallow shadow modules in the upstream tree that could alter imports.
    dirty = subprocess.run(
        ["git", "-C", str(checkout), "status", "--porcelain", "--untracked-files=normal"],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if dirty.stdout.strip():
        raise ValueError("upstream checkout must be clean (tracked and untracked files)")
    return pin


def load_upstream(checkout: Path) -> ModuleType:
    checkout = checkout.resolve()
    pin = verify_checkout(checkout)
    expected = checkout / "ethstaker_deposit" / "signing_protection.py"
    existing = sys.modules.get(pin["module"])
    if existing is not None and Path(existing.__file__).resolve() != expected:
        raise ValueError("another ethstaker_deposit checkout is already imported")
    sys.path.insert(0, str(checkout))
    try:
        module = importlib.import_module(pin["module"])
    finally:
        sys.path.pop(0)
    if Path(module.__file__).resolve() != expected:
        raise ValueError("import did not resolve to the verified upstream source")
    return module


@dataclass
class Check:
    name: str
    category: str
    expected: str
    observed: str
    verdict: str
    fixture: str | None = None
    details: dict[str, Any] = field(default_factory=dict)


@dataclass
class Reservation:
    outcome: str
    leaf: int | None = None
    error: str | None = None
    draws: list[int] = field(default_factory=list)


def reserve(
    module: ModuleType,
    path: Path,
    candidates: tuple[int, ...],
    *,
    last_leaf: int = UINT32_MAX,
    pubkey: str = KEY_A,
) -> Reservation:
    """Call the *actual* public upstream API with a finite candidate sequence."""
    sequence = iter(candidates)
    draws: list[int] = []

    def draw(bound: int) -> int:
        try:
            candidate = next(sequence)
        except StopIteration as error:
            raise RuntimeError("test candidate sequence exhausted") from error
        if not 0 <= candidate < bound:
            raise RuntimeError(f"candidate {candidate} outside upstream draw bound {bound}")
        draws.append(candidate)
        return candidate

    try:
        with patch.object(module.secrets, "randbelow", draw):
            leaf = module.use_pop_leaf(
                str(path),
                bytes.fromhex(CHAIN[2:]),
                bytes.fromhex(pubkey[2:]),
                last_leaf,
            )
    except module.ValidationError as error:
        return Reservation(
            "rejected", error=str(error).replace(str(path), "<history.json>"), draws=draws
        )
    except Exception as error:
        message = f"{type(error).__name__}: {error}".replace(str(path), "<history.json>")
        return Reservation("error", error=message, draws=draws)
    return Reservation("reserved", leaf=leaf, draws=draws)


def _negative_checks(module: ModuleType, directory: Path) -> list[Check]:
    checks = []
    for fixture, case in build_cases().items():
        step = case["steps"][0]
        if case["profile"] != "eip8559" or step["should_succeed"]:
            continue
        path = directory / (case["name"] + ".json")
        original = dumps(step["interchange"])
        path.write_text(original, encoding="utf-8")
        # Do NOT prevalidate: doing so would hide upstream validation differences.
        result = reserve(module, path, (GENERAL_FIRST - 1,))
        interpretation = case["name"] in INTERPRETATION_CASES
        if result.outcome == "rejected":
            verdict = "passed"
        elif result.outcome == "reserved" and interpretation:
            verdict = "interpretation_difference"
        else:
            verdict = "failed"
        details: dict[str, Any] = {
            "file_changed": path.read_text(encoding="utf-8") != original,
            "draws": result.draws,
        }
        if result.leaf is not None:
            details["reserved_leaf"] = str(result.leaf)
            details["output_validation_issues"] = sorted(
                {issue.code for issue in validate_interchange(load(path), CHAIN)}
            )
        if result.error:
            details["error"] = result.error
        checks.append(
            Check(
                name=case["name"],
                category="interpretation" if interpretation else "invalid-interchange-reservation",
                expected="rejected",
                observed=result.outcome,
                verdict=verdict,
                fixture="tests/generated/" + fixture,
                details=details,
            )
        )
    return checks


# Expectations are manually selected from existing leaf fixtures, not from either
# the independent allocator or our oracle. Entries are (name, draws, result).
ALLOCATION_CASES: tuple[tuple[str, tuple[int, ...], int | None], ...] = (
    ("unused_key_empty_ranges", (0,), 0),
    ("single_leaf_pop_handoff", (0, 1), 1),
    ("inclusive_bounds_zero_and_max", (0, 1), 1),
    ("overlapping_and_unsorted_ranges", (100, 525, 600, 601), 601),
    ("adjacent_ranges", (20, 21, 31), 31),
    ("disjoint_ranges_preserve_unused_gap", (200, 300, 250), 250),
    ("gap_treated_as_used", (32768, 35775, 35776, 35777), 35777),
    ("duplicate_pubkey_entries", (1, 10, 4), 4),
    ("multi_key_isolation", (500, 5000), 5000),
    ("full_leaf_space_exhausted", (), None),
)


def _allocation_checks(module: ModuleType, directory: Path) -> list[Check]:
    cases = {
        case["name"]: (name, case)
        for name, case in build_cases().items()
        if case["profile"] == "eip8559"
    }
    checks = []
    for name, candidates, expected_leaf in ALLOCATION_CASES:
        fixture, case = cases[name]
        document = deepcopy(case["steps"][0]["interchange"])
        path = directory / ("allocation_" + name + ".json")
        path.write_text(dumps(document), encoding="utf-8")
        result = reserve(module, path, candidates)
        expected = "rejected" if expected_leaf is None else f"reserved:{expected_leaf}"
        observed = f"reserved:{result.leaf}" if result.outcome == "reserved" else result.outcome
        valid = observed == expected
        if result.outcome == "reserved":
            first = next(entry for entry in document["data"] if entry["pubkey"] == KEY_A)
            first["used_leaf_ranges"].append(
                {"first": str(expected_leaf), "last": str(expected_leaf)}
            )
            valid = valid and load(path) == document and not validate_interchange(load(path), CHAIN)
        checks.append(
            Check(
                name="allocation_" + name,
                category="leaf-reservation",
                expected=expected,
                observed=observed,
                verdict="passed" if valid else "failed",
                fixture="tests/generated/" + fixture,
                details={"draws": result.draws, "history_preserved": valid},
            )
        )
    return checks


def _workflow_checks(module: ModuleType, directory: Path) -> list[Check]:
    checks = []
    path = directory / "fresh.json"
    module.create_signing_protection(str(path), bytes.fromhex(CHAIN[2:]), bytes.fromhex(KEY_A[2:]))
    valid = load(path) == interchange(item()) and not validate_interchange(load(path), CHAIN)
    checks.append(
        Check(
            "fresh_key_export",
            "export",
            "valid empty v6 history",
            "valid empty v6 history" if valid else "different output",
            "passed" if valid else "failed",
        )
    )

    # Preserve other keys, block/attestation histories, extension data, and ranges
    # from both zones. The allocator isn't a validator slashing-check engine.
    document = interchange(
        item(
            ((9, 9), (GENERAL_FIRST, UINT32_MAX)), blocks=[block(100)], attestations=[att(10, 20)]
        ),
        item(((10, 10),), pubkey=KEY_B),
    )
    document["extension"] = {"preserve": True}
    path = directory / "preservation.json"
    path.write_text(dumps(document), encoding="utf-8")
    result = reserve(module, path, (9, 10))
    document["data"][0]["used_leaf_ranges"].append({"first": "10", "last": "10"})
    valid = result.outcome == "reserved" and result.leaf == 10 and load(path) == document
    checks.append(
        Check(
            "preserve_other_keys_and_message_histories",
            "reservation-persistence",
            "reserve 10 and preserve all other records",
            result.outcome,
            "passed" if valid else "failed",
        )
    )

    path = directory / "sequential.json"
    module.create_signing_protection(str(path), bytes.fromhex(CHAIN[2:]), bytes.fromhex(KEY_A[2:]))
    first = reserve(module, path, (7,))
    second = reserve(module, path, (7, 8))
    used = load(path)["data"][0]["used_leaf_ranges"]
    valid = (first.leaf, second.leaf) == (7, 8) and used == [
        {"first": "7", "last": "7"},
        {"first": "8", "last": "8"},
    ]
    checks.append(
        Check(
            "sequential_reservations_consume_leaves",
            "reservation-persistence",
            "reserve 7 then 8",
            f"reserve {first.leaf} then {second.leaf}",
            "passed" if valid else "failed",
        )
    )

    # One independent producer + OUR consumer, not two independent client signers.
    consumer = ProtectionDB(CHAIN, "complete", "erc8570-occasional")
    accepted = consumer.import_interchange(load(path)) == "accepted"
    consumer.start()
    blocked = all(
        not consumer.attempt("message", {"pubkey": KEY_A, "leaf_index": leaf})
        for leaf in ("7", "8")
    )
    fresh = consumer.attempt("message", {"pubkey": KEY_A, "leaf_index": "9"})
    consumer.stop()
    valid = accepted and blocked and fresh
    checks.append(
        Check(
            "upstream_export_to_reference_consumer",
            "one-way-interoperability",
            "import and block 7/8; permit 9",
            "matched" if valid else "different",
            "passed" if valid else "failed",
            details={"producer": "ethstaker-deposit-cli", "consumer": "our reference model"},
        )
    )

    path = directory / "pruned.json"
    leaves = [reserve(module, path, (leaf,), last_leaf=15).leaf for leaf in range(16)]
    exhausted = reserve(module, path, (), last_leaf=15)
    valid = leaves == list(range(16)) and exhausted.outcome == "rejected"
    checks.append(
        Check(
            "pruned_devnet_key_exhaustion",
            "upstream-specific-contract",
            "16 distinct reservations then rejection",
            "matched" if valid else "different",
            "passed" if valid else "failed",
        )
    )

    path = directory / "occasional_exhausted.json"
    path.write_text(dumps(interchange(item(((0, GENERAL_FIRST - 1),)))), encoding="utf-8")
    exhausted = reserve(module, path, ())
    valid = exhausted.outcome == "rejected"
    checks.append(
        Check(
            "occasional_exhaustion_no_general_fallback",
            "leaf-reservation",
            "rejected",
            exhausted.outcome,
            "passed" if valid else "failed",
        )
    )

    path = directory / "wrong_key.json"
    path.write_text(dumps(interchange(item(pubkey=KEY_B))), encoding="utf-8")
    result = reserve(module, path, (0,))
    valid = result.outcome == "rejected"
    checks.append(
        Check(
            "mismatched_key_identity",
            "invalid-interchange-reservation",
            "rejected",
            result.outcome,
            "passed" if valid else "failed",
        )
    )
    return checks


def run_checks(checkout: Path) -> dict[str, Any]:
    pin = target_pin()
    module = load_upstream(checkout)
    with tempfile.TemporaryDirectory(prefix="eip8559-ethstaker-") as temporary:
        directory = Path(temporary)
        checks = [
            *_negative_checks(module, directory),
            *_allocation_checks(module, directory),
            *_workflow_checks(module, directory),
        ]
    counts = Counter(check.verdict for check in checks)
    return {
        "format_version": "1",
        "target": {
            "repository": pin["repository"],
            "revision": pin["revision"],
            "module": pin["module"],
            "files": pin["files"],
        },
        "scope": pin["scope"],
        "method": (
            "Unmodified upstream public APIs; finite test-only randbelow candidates; "
            "synthetic identities; no signatures."
        ),
        "not_tested": [
            "actual signatures or key generation",
            "validator block/attestation authorization",
            "a second independent consumer",
            "crash durability",
            "randomness quality",
            "ERC-8570 recommended deterministic allocation",
        ],
        "summary": {
            "checks": len(checks),
            "passed": counts["passed"],
            "failed": counts["failed"],
            "interpretation_differences": counts["interpretation_difference"],
        },
        "checks": [asdict(check) for check in checks],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--checkout", required=True, type=Path, help="clean checkout at the pinned revision"
    )
    parser.add_argument("--json", action="store_true", help="write the complete report to stdout")
    parser.add_argument("--output", type=Path, help="also save the deterministic report")
    parser.add_argument(
        "--baseline",
        type=Path,
        help="compare observations to a recorded report; matching is NOT conformance",
    )
    args = parser.parse_args(argv)
    try:
        if args.output and args.baseline and args.output.resolve() == args.baseline.resolve():
            raise ValueError("report output must not overwrite the comparison baseline")
        baseline = load(args.baseline) if args.baseline else None
        report = run_checks(args.checkout)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(dumps(report), encoding="utf-8")
        baseline_matches: bool | None = None
        if args.baseline:
            baseline_matches = report == baseline
        if args.json:
            payload = {"report": report, "baseline_matches": baseline_matches}
            print(json.dumps(payload, indent=2))
        else:
            summary = report["summary"]
            print(
                f"{summary['checks']} upstream checks: {summary['passed']} passed, "
                f"{summary['failed']} failed, "
                f"{summary['interpretation_differences']} interpretation differences"
            )
            for check in report["checks"]:
                if check["verdict"] != "passed":
                    print(
                        f"{check['verdict'].upper()} {check['name']}: "
                        f"expected {check['expected']}; observed {check['observed']}"
                    )
            if baseline_matches is not None:
                print(
                    "Recorded observations match (not a conformance pass)."
                    if baseline_matches
                    else "Recorded observations DIFFER."
                )
        if baseline_matches is not None:
            return 0 if baseline_matches else 1
        return 1 if report["summary"]["failed"] else 0
    except (OSError, ValueError, ImportError, subprocess.SubprocessError) as error:
        print(f"integration setup error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
