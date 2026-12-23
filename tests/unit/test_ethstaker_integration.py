"""Offline runner contracts; synthetic modules do not establish upstream conformance."""

import json
import subprocess
import sys
from collections import Counter
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock

import pytest

from eip8559.integrations import ethstaker
from eip8559.jsonio import dumps, load
from eip8559.vectors import CHAIN, KEY_A, KEY_B, build_cases

ROOT = Path(__file__).resolve().parents[2]
REVISION = "3f8ac0156576b7c19df0183b53991e532c9baea1"
FIRM_FAILURES = {
    "first_out_of_bounds_high",
    "inverted_leaf_range",
    "leaf_json_number",
    "leaf_negative",
    "missing_signed_attestations",
    "missing_signed_blocks",
}
REVIEW_CASES = {
    "attestation_epoch_non_decimal",
    "block_slot_above_uint64",
    "block_slot_non_decimal",
    "signing_root_wrong_length",
    "leaf_non_ascii_decimal",
    "leaf_plus_sign",
    "leaf_trailing_newline",
    "leaf_whitespace",
}


def synthetic_module():
    module = ModuleType("synthetic_signing_protection")
    module.ValidationError = type("ValidationError", (Exception,), {})
    # Never patch the process-wide stdlib secrets namespace.
    module.secrets = SimpleNamespace(randbelow=Mock(name="original_randbelow"))
    return module


@pytest.fixture
def recorded_report():
    return load(ROOT / "reports" / "ethstaker-deposit-cli" / f"{REVISION}.json")


def test_target_pin_identifies_all_imported_source_files_and_returns_fresh_data():
    pin = ethstaker.target_pin()
    assert pin["format_version"] == "1"
    assert pin["name"] == "ethstaker-deposit-cli"
    assert pin["repository"] == "https://github.com/ethstaker/ethstaker-deposit-cli.git"
    assert pin["revision"] == REVISION
    assert pin["module"] == "ethstaker_deposit.signing_protection"
    assert "NOT a validator" in pin["scope"]
    assert pin["files"] == [
        {
            "path": "ethstaker_deposit/signing_protection.py",
            "sha256": "af60dadfc06be4f8988f867a1c550c72f233026e09c8c646e11270c6f2cc2afc",
        },
        {
            "path": "ethstaker_deposit/settings.py",
            "sha256": "042f1107753f4b3bb05ec810e89e69fb40b606c5713e6cfaca36b6b3816cf1a6",
        },
        {
            "path": "ethstaker_deposit/exceptions.py",
            "sha256": "3860b3dfa3fcf2a306f0495a444de89933cc3ed0900bf42000d7263b1686928d",
        },
        {
            "path": "ethstaker_deposit/__init__.py",
            "sha256": "188b0f4156111845318a9c74c249f94514f4a2c8b477634420fc0cad24c8c65a",
        },
        {
            "path": "ethstaker_deposit/VERSION",
            "sha256": "d8cd4dfc22fcf918b45fd7f03e9b74d179f5a54373a85ac987c1ffc4b69f2258",
        },
    ]
    pin["files"].clear()
    assert len(ethstaker.target_pin()["files"]) == 5


@pytest.fixture
def fake_checkout(tmp_path, monkeypatch):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    pin = ethstaker.target_pin()
    for record in pin["files"]:
        path = checkout / record["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        content = f"# synthetic pinned file: {record['path']}\n".encode()
        path.write_bytes(content)
        record["sha256"] = sha256(content).hexdigest()
    monkeypatch.setattr(ethstaker, "target_pin", lambda: deepcopy(pin))
    run = Mock(side_effect=[SimpleNamespace(stdout=REVISION + "\n"), SimpleNamespace(stdout="")])
    monkeypatch.setattr(ethstaker.subprocess, "run", run)
    return checkout, pin, run


def test_verify_checkout_checks_revision_hashes_and_cleanliness(fake_checkout):
    checkout, pin, run = fake_checkout
    assert ethstaker.verify_checkout(checkout / ".." / checkout.name) == pin
    common = {"check": True, "capture_output": True, "text": True, "timeout": 30}
    assert run.call_args_list[0].args == (
        ["git", "-C", str(checkout.resolve()), "rev-parse", "HEAD"],
    )
    assert run.call_args_list[1].args == (
        ["git", "-C", str(checkout.resolve()), "status", "--porcelain", "--untracked-files=normal"],
    )
    assert all(call.kwargs == common for call in run.call_args_list)


@pytest.mark.parametrize(
    "damage", ["revision", "changed_file", "missing_file", "tracked", "untracked"]
)
def test_load_upstream_refuses_checkout_mismatches_before_import(
    fake_checkout, monkeypatch, damage
):
    checkout, pin, run = fake_checkout
    diagnostic = "upstream source differs from pin"
    expected_calls = 1
    if damage == "revision":
        run.side_effect = [SimpleNamespace(stdout="wrong-revision\n")]
        diagnostic = "expected upstream revision"
    elif damage in {"changed_file", "missing_file"}:
        path = checkout / pin["files"][-1]["path"]
        if damage == "missing_file":
            path.unlink()
        else:
            path.write_bytes(b"not the pinned file")
    else:
        status = " M ethstaker_deposit/settings.py\n" if damage == "tracked" else "?? shadow.py\n"
        run.side_effect = [SimpleNamespace(stdout=REVISION), SimpleNamespace(stdout=status)]
        diagnostic = "upstream checkout must be clean"
        expected_calls = 2
    importer = Mock(side_effect=AssertionError("unverified source must not execute"))
    monkeypatch.setattr(ethstaker.importlib, "import_module", importer)
    original_path = sys.path[:]
    with pytest.raises(ValueError, match=diagnostic):
        ethstaker.load_upstream(checkout)
    importer.assert_not_called()
    assert run.call_count == expected_calls
    assert sys.path == original_path


def test_load_upstream_rejects_cached_module_from_another_checkout(tmp_path, monkeypatch):
    pin = ethstaker.target_pin()
    checkout = tmp_path / "verified"
    verifier = Mock(return_value=pin)
    monkeypatch.setattr(ethstaker, "verify_checkout", verifier)
    monkeypatch.setitem(
        sys.modules, pin["module"], SimpleNamespace(__file__=str(tmp_path / "other.py"))
    )
    importer = Mock()
    monkeypatch.setattr(ethstaker.importlib, "import_module", importer)
    with pytest.raises(ValueError, match="another ethstaker_deposit checkout"):
        ethstaker.load_upstream(checkout)
    verifier.assert_called_once_with(checkout.resolve())
    importer.assert_not_called()


@pytest.mark.parametrize("result", ["verified", "wrong_source", "import_error"])
def test_load_upstream_resolves_import_source_and_restores_sys_path(tmp_path, monkeypatch, result):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    pin = ethstaker.target_pin()
    monkeypatch.setattr(ethstaker, "verify_checkout", Mock(return_value=pin))
    monkeypatch.delitem(sys.modules, pin["module"], raising=False)
    expected = checkout / "ethstaker_deposit" / "signing_protection.py"
    module = ModuleType(pin["module"])
    module.__file__ = str(expected if result != "wrong_source" else tmp_path / "shadow.py")
    original_path = sys.path[:]

    def import_module(name):
        assert name == pin["module"]
        assert sys.path == [str(checkout.resolve()), *original_path]
        if result == "import_error":
            raise ModuleNotFoundError("synthetic missing optional dependency")
        return module

    monkeypatch.setattr(ethstaker.importlib, "import_module", import_module)
    if result == "verified":
        assert ethstaker.load_upstream(checkout / ".." / checkout.name) is module
    else:
        error = ModuleNotFoundError if result == "import_error" else ValueError
        diagnostic = (
            "missing optional dependency"
            if result == "import_error"
            else "verified upstream source"
        )
        with pytest.raises(error, match=diagnostic):
            ethstaker.load_upstream(checkout)
    assert sys.path == original_path


@pytest.mark.parametrize("outcome", ["reserved", "rejected", "error"])
def test_reserve_calls_public_api_redacts_path_and_restores_candidate_source(tmp_path, outcome):
    module = synthetic_module()
    original = module.secrets.randbelow
    path = tmp_path / "private-directory" / "history.json"

    def use_pop_leaf(filename, genesis_root, pubkey, last_leaf):
        assert (filename, genesis_root, pubkey, last_leaf) == (
            str(path),
            bytes.fromhex("11" * 32),
            bytes.fromhex("b2" * 40),
            15,
        )
        assert module.secrets.randbelow(16) == 7
        assert module.secrets.randbelow(16) == 8
        if outcome != "reserved":
            exception = module.ValidationError if outcome == "rejected" else RuntimeError
            raise exception(f"cannot reserve in {filename}")
        return 8

    module.use_pop_leaf = Mock(side_effect=use_pop_leaf)
    result = ethstaker.reserve(module, path, (7, 8), last_leaf=15, pubkey=KEY_B)
    module.use_pop_leaf.assert_called_once()
    assert result.outcome == outcome
    assert result.draws == [7, 8]
    assert result.leaf == (8 if outcome == "reserved" else None)
    if outcome == "reserved":
        assert result.error is None
    else:
        assert result.error == (
            ("RuntimeError: " if outcome == "error" else "") + "cannot reserve in <history.json>"
        )
        assert str(tmp_path) not in result.error
    assert module.secrets.randbelow is original
    original.assert_not_called()


@pytest.mark.parametrize(
    "candidates,bound,draws,diagnostic",
    [
        ((), 10, [], "test candidate sequence exhausted"),
        ((4,), 10, [4], "test candidate sequence exhausted"),
        ((-1,), 10, [], "candidate -1 outside upstream draw bound 10"),
        ((10,), 10, [], "candidate 10 outside upstream draw bound 10"),
        ((0,), 0, [], "candidate 0 outside upstream draw bound 0"),
    ],
)
def test_reserve_candidate_bounds_and_exhaustion_are_errors(
    tmp_path, candidates, bound, draws, diagnostic
):
    module = synthetic_module()
    original = module.secrets.randbelow

    def use_pop_leaf(*args):
        module.secrets.randbelow(bound)
        return module.secrets.randbelow(bound)

    module.use_pop_leaf = use_pop_leaf
    result = ethstaker.reserve(module, tmp_path / "history.json", candidates)
    assert result.outcome == "error"
    assert result.error == "RuntimeError: " + diagnostic
    assert result.draws == draws
    assert module.secrets.randbelow is original


@pytest.mark.parametrize("outcome", ["rejected", "reserved", "error"])
def test_negative_checks_use_real_cases_without_prevalidating(tmp_path, monkeypatch, outcome):
    module = synthetic_module()
    cases = {
        fixture: case
        for fixture, case in build_cases().items()
        if case["profile"] == "eip8559" and not case["steps"][0]["should_succeed"]
    }
    by_name = {case["name"]: case for case in cases.values()}
    called = []
    validate = ethstaker.validate_interchange

    def use_pop_leaf(filename, genesis_root, pubkey, last_leaf):
        name = Path(filename).stem
        assert load(Path(filename)) == by_name[name]["steps"][0]["interchange"]
        assert genesis_root == bytes.fromhex(CHAIN[2:])
        assert pubkey == bytes.fromhex(KEY_A[2:])
        called.append(name)
        if outcome == "rejected":
            raise module.ValidationError(f"invalid history {filename}")
        if outcome == "error":
            raise TypeError(f"unexpected failure {filename}")
        return module.secrets.randbelow(ethstaker.GENERAL_FIRST)

    def postvalidate(document, chain):
        # Validation may annotate an accepted output, never gate the public API.
        assert outcome == "reserved"
        assert len(called) == postvalidator.call_count
        return validate(document, chain)

    module.use_pop_leaf = Mock(side_effect=use_pop_leaf)
    postvalidator = Mock(side_effect=postvalidate)
    monkeypatch.setattr(ethstaker, "validate_interchange", postvalidator)
    checks = ethstaker._negative_checks(module, tmp_path)
    assert set(called) == set(by_name)
    assert module.use_pop_leaf.call_count == len(cases) == len(checks) == 36
    assert postvalidator.call_count == (len(cases) if outcome == "reserved" else 0)
    for check, fixture in zip(checks, cases, strict=True):
        review = check.name in REVIEW_CASES
        assert check.fixture == "tests/generated/" + fixture
        assert check.category == ("interpretation" if review else "invalid-interchange-reservation")
        assert check.expected == "rejected"
        assert check.observed == outcome
        expected = (
            "passed"
            if outcome == "rejected"
            else ("interpretation_difference" if outcome == "reserved" and review else "failed")
        )
        assert check.verdict == expected
        assert check.details["file_changed"] is False
        assert check.details["draws"] == ([1048575] if outcome == "reserved" else [])
        if outcome == "reserved":
            assert check.details["reserved_leaf"] == "1048575"
            assert check.details["output_validation_issues"]
        else:
            assert "<history.json>" in check.details["error"]
            assert str(tmp_path) not in check.details["error"]


def allocation_module(*, damage_history=False):
    """Small interval-based fixture allocator, not a model of upstream validation."""
    module = synthetic_module()

    def use_pop_leaf(filename, genesis_root, pubkey, last_leaf):
        path = Path(filename)
        document = load(path)
        entries = [entry for entry in document["data"] if entry["pubkey"] == "0x" + pubkey.hex()]
        intervals = sorted(
            (int(record["first"]), int(record["last"]))
            for entry in entries
            for record in entry["used_leaf_ranges"]
        )
        bound = min(last_leaf + 1, 1048576)
        covered_until = 0
        for first, last in intervals:
            if first > covered_until:
                break
            covered_until = max(covered_until, last + 1)
        if covered_until >= bound:
            raise module.ValidationError("exhausted")
        while True:
            leaf = module.secrets.randbelow(bound)
            if not any(first <= leaf <= last for first, last in intervals):
                break
        entries[0]["used_leaf_ranges"].append({"first": str(leaf), "last": str(leaf)})
        if damage_history:
            document["metadata"]["lost_history"] = True
        path.write_text(dumps(document), encoding="utf-8")
        return leaf

    module.use_pop_leaf = use_pop_leaf
    return module


@pytest.mark.parametrize("damage_history", [False, True])
def test_allocation_checks_compare_manual_leaves_and_preserve_full_history(
    tmp_path, damage_history
):
    expected = {
        "unused_key_empty_ranges": 0,
        "single_leaf_pop_handoff": 1,
        "inclusive_bounds_zero_and_max": 1,
        "overlapping_and_unsorted_ranges": 601,
        "adjacent_ranges": 31,
        "disjoint_ranges_preserve_unused_gap": 250,
        "gap_treated_as_used": 35777,
        "duplicate_pubkey_entries": 4,
        "multi_key_isolation": 5000,
        "full_leaf_space_exhausted": None,
    }
    assert {name: leaf for name, _, leaf in ethstaker.ALLOCATION_CASES} == expected
    checks = ethstaker._allocation_checks(
        allocation_module(damage_history=damage_history), tmp_path
    )
    assert len(checks) == len(expected)
    for check in checks:
        name = check.name.removeprefix("allocation_")
        leaf = expected[name]
        observation = "rejected" if leaf is None else f"reserved:{leaf}"
        assert check.category == "leaf-reservation"
        assert check.expected == check.observed == observation
        valid = not damage_history or leaf is None
        assert check.verdict == ("passed" if valid else "failed")
        assert check.details["history_preserved"] is valid
        if leaf is None:
            assert check.details["draws"] == []
        else:
            assert check.details["draws"][-1] == leaf


def test_run_checks_aggregates_verdicts_and_removes_temporary_history(tmp_path, monkeypatch):
    module = synthetic_module()
    loader = Mock(return_value=module)
    monkeypatch.setattr(ethstaker, "load_upstream", loader)
    directories = []

    def checker(verdict):
        def checks(actual_module, directory):
            assert actual_module is module
            assert directory.is_dir()
            directories.append(directory)
            (directory / "synthetic-history.json").write_text("{}", encoding="utf-8")
            return [ethstaker.Check(verdict, "synthetic", "expected", "observed", verdict)]

        return checks

    monkeypatch.setattr(ethstaker, "_negative_checks", checker("failed"))
    monkeypatch.setattr(ethstaker, "_allocation_checks", checker("passed"))
    monkeypatch.setattr(ethstaker, "_workflow_checks", checker("interpretation_difference"))
    report = ethstaker.run_checks(tmp_path)
    loader.assert_called_once_with(tmp_path)
    assert len(set(directories)) == 1
    assert not directories[0].exists()
    assert report["summary"] == {
        "checks": 3,
        "passed": 1,
        "failed": 1,
        "interpretation_differences": 1,
    }
    assert [check["name"] for check in report["checks"]] == [
        "failed",
        "passed",
        "interpretation_difference",
    ]
    pin = ethstaker.target_pin()
    assert report["target"] == {
        key: pin[key] for key in ("repository", "revision", "module", "files")
    }
    assert report["scope"] == pin["scope"]
    assert "no signatures" in report["method"]
    assert "a second independent consumer" in report["not_tested"]


def test_recorded_report_retains_six_failures_and_eight_separate_review_labels(recorded_report):
    report = recorded_report
    assert report["summary"] == {
        "checks": 53,
        "passed": 39,
        "failed": 6,
        "interpretation_differences": 8,
    }
    checks = report["checks"]
    assert len(checks) == len({check["name"] for check in checks}) == 53
    assert Counter(check["verdict"] for check in checks) == {
        "passed": 39,
        "failed": 6,
        "interpretation_difference": 8,
    }
    assert {check["name"] for check in checks if check["verdict"] == "failed"} == FIRM_FAILURES
    review = [check for check in checks if check["verdict"] == "interpretation_difference"]
    assert {check["name"] for check in review} == REVIEW_CASES == ethstaker.INTERPRETATION_CASES
    assert all(check["category"] == "interpretation" for check in review)
    assert all(
        check["category"] != "interpretation" for check in checks if check["verdict"] == "failed"
    )
    pin = ethstaker.target_pin()
    assert report["target"] == {
        key: pin[key] for key in ("repository", "revision", "module", "files")
    }
    for check in checks:
        if check["fixture"] is not None:
            assert check["fixture"].startswith("tests/generated/")
            assert (ROOT / check["fixture"]).is_file()

    def assert_portable(value):
        if isinstance(value, dict):
            assert not {"timestamp", "generated_at", "checkout"}.intersection(value)
            for child in value.values():
                assert_portable(child)
        elif isinstance(value, list):
            for child in value:
                assert_portable(child)
        elif isinstance(value, str):
            assert not Path(value).is_absolute()
            assert "/private/" not in value and "/tmp/" not in value

    assert_portable(report)
    assert bytes.fromhex(KEY_A[2:]) == b"\xa1" * 40
    assert bytes.fromhex(KEY_B[2:]) == b"\xb2" * 40
    assert bytes.fromhex(CHAIN[2:]) == b"\x11" * 32


@pytest.fixture
def cli_runner(monkeypatch, recorded_report):
    runner = Mock(return_value=recorded_report)
    monkeypatch.setattr(ethstaker, "run_checks", runner)
    return runner


def test_main_failed_report_is_not_a_conformance_pass(cli_runner, tmp_path, capsys):
    assert ethstaker.main(["--checkout", str(tmp_path)]) == 1
    cli_runner.assert_called_once_with(tmp_path)
    captured = capsys.readouterr()
    assert captured.err == ""
    assert "53 upstream checks: 39 passed, 6 failed, 8 interpretation differences" in captured.out
    for name in FIRM_FAILURES:
        assert f"FAILED {name}:" in captured.out
    for name in REVIEW_CASES:
        assert f"INTERPRETATION_DIFFERENCE {name}:" in captured.out


@pytest.mark.parametrize("matches", [True, False])
def test_main_baseline_compares_observations_not_conformance(
    cli_runner, recorded_report, tmp_path, capsys, matches
):
    baseline = tmp_path / "baseline.json"
    baseline.write_text(dumps(recorded_report), encoding="utf-8")
    if not matches:
        changed = deepcopy(recorded_report)
        changed["checks"][0]["observed"] = "changed observation, same counts"
        cli_runner.return_value = changed
    before = baseline.read_bytes()
    assert ethstaker.main(["--checkout", str(tmp_path), "--baseline", str(baseline)]) == (
        0 if matches else 1
    )
    captured = capsys.readouterr()
    assert captured.err == ""
    assert "6 failed" in captured.out
    assert (
        "Recorded observations match (not a conformance pass)."
        if matches
        else "Recorded observations DIFFER."
    ) in captured.out
    assert baseline.read_bytes() == before


@pytest.mark.parametrize("baseline_state", ["absent", "matching", "changed"])
def test_main_json_wraps_report_and_baseline_status(
    cli_runner, recorded_report, tmp_path, capsys, baseline_state
):
    argv = ["--checkout", str(tmp_path), "--json"]
    expected_status = None
    if baseline_state != "absent":
        baseline = tmp_path / "baseline.json"
        baseline.write_text(dumps(recorded_report), encoding="utf-8")
        argv.extend(["--baseline", str(baseline)])
        expected_status = baseline_state == "matching"
        if not expected_status:
            cli_runner.return_value = deepcopy(recorded_report)
            cli_runner.return_value["checks"][0]["observed"] = "changed"
    assert ethstaker.main(argv) == (0 if expected_status else 1)
    captured = capsys.readouterr()
    assert captured.err == ""
    assert json.loads(captured.out) == {
        "report": cli_runner.return_value,
        "baseline_matches": expected_status,
    }


def test_main_output_writes_standalone_report_even_when_checks_fail(
    cli_runner, recorded_report, tmp_path, capsys
):
    output = tmp_path / "nested" / "report.json"
    assert ethstaker.main(["--checkout", str(tmp_path), "--output", str(output), "--json"]) == 1
    assert output.read_text(encoding="utf-8") == dumps(recorded_report)
    assert load(output) == recorded_report
    assert json.loads(capsys.readouterr().out)["report"] == load(output)


@pytest.mark.parametrize(
    "error",
    [
        ModuleNotFoundError("No module named 'eth_utils'"),
        OSError("missing checkout"),
        ValueError("pin mismatch"),
        subprocess.CalledProcessError(128, ["git", "rev-parse", "HEAD"]),
    ],
)
def test_main_setup_failures_return_two_without_report(cli_runner, tmp_path, capsys, error):
    cli_runner.side_effect = error
    output = tmp_path / "report.json"
    assert ethstaker.main(["--checkout", str(tmp_path), "--json", "--output", str(output)]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "integration setup error:" in captured.err
    assert str(error) in captured.err
    assert not output.exists()


@pytest.mark.parametrize("alias", [False, True])
def test_baseline_cannot_be_overwritten_to_create_a_false_match(
    cli_runner, recorded_report, tmp_path, capsys, alias
):
    baseline = tmp_path / "baseline.json"
    baseline.write_text(dumps(recorded_report), encoding="utf-8")
    output = baseline
    if alias:
        output = tmp_path / "alias.json"
        output.symlink_to(baseline)
    before = baseline.read_bytes()
    assert (
        ethstaker.main(
            [
                "--checkout",
                str(tmp_path),
                "--baseline",
                str(baseline),
                "--output",
                str(output),
            ]
        )
        == 2
    )
    cli_runner.assert_not_called()
    captured = capsys.readouterr()
    assert "must not overwrite" in captured.err
    assert captured.out == ""
    assert baseline.read_bytes() == before
