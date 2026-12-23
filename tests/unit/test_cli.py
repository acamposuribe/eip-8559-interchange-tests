"""CLI contracts for a reference self-consistency harness, not real-client evidence."""

import json
from pathlib import Path
from shutil import copytree

import pytest

from eip8559.artifacts import generate
from eip8559.cli import main
from eip8559.jsonio import dumps
from eip8559.model import PROFILES
from eip8559.vectors import CHAIN, build_cases, interchange, item

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def generated(tmp_path):
    directory = tmp_path / "cases"
    assert generate(directory) == []
    return directory


def write_json(path, value):
    path.write_text(dumps(value), encoding="utf-8")
    return path


def test_generate_to_explicit_output_then_check_passes(tmp_path, capsys):
    output = tmp_path / "generated"
    assert main(["generate", "--output", str(output)]) == 0
    captured = capsys.readouterr()
    assert "Generated" in captured.out
    assert captured.err == ""
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["case_count"] == len(build_cases())
    assert main(["generate", "--output", str(output), "--check"]) == 0
    captured = capsys.readouterr()
    assert "Checked" in captured.out
    assert captured.err == ""


def test_generate_check_drift_returns_one_and_does_not_repair(generated, capsys):
    path = generated / next(iter(build_cases()))
    path.write_bytes(path.read_bytes() + b"\n")
    damaged = path.read_bytes()
    assert main(["generate", "--output", str(generated), "--check"]) == 1
    captured = capsys.readouterr()
    assert "out of date:" in captured.err
    assert path.relative_to(generated).as_posix() in captured.err
    assert path.read_bytes() == damaged


def test_validate_json_summary_has_positive_counts_and_no_reference_failures(generated, capsys):
    assert main(["validate", str(generated), "--json"]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    report = json.loads(captured.out)
    summary = report["summary"]
    assert summary["adapter"] == "reference"
    assert summary["cases"] == len(build_cases()) > 0
    assert summary["runs"] == 2 * summary["cases"]
    assert summary["assertions"] > summary["runs"]
    assert summary["passed"] == summary["runs"]
    assert summary["failed"] == summary["skipped"] == 0
    assert report["input_errors"] == []
    assert len(report["results"]) == summary["runs"]
    assert all(result["passed"] and not result["failures"] for result in report["results"])
    assert {result["strategy"] for result in report["results"]} == {"minimal", "complete"}


def test_validate_one_file_text_summary(generated, capsys):
    path = generated / next(iter(build_cases()))
    assert main(["validate", str(path), "--strategy", "complete"]) == 0
    captured = capsys.readouterr()
    assert "1 cases / 1 strategy runs /" in captured.out
    assert "0 failed" in captured.out
    assert captured.err == ""


@pytest.mark.parametrize(
    "text,diagnostic",
    [
        ("{", ""),
        ('{"metadata": {}, "metadata": {}}', "duplicate JSON member"),
        ('{"value": NaN}', "not a JSON number"),
        ('{"value": Infinity}', "not a JSON number"),
        ('{"value": -Infinity}', "not a JSON number"),
    ],
)
@pytest.mark.parametrize("command", ["validate", "validate-interchange"])
def test_malformed_or_non_json_input_has_controlled_error_code(
    tmp_path, capsys, text, diagnostic, command
):
    path = tmp_path / "bad.json"
    path.write_text(text, encoding="utf-8")
    assert main([command, str(path), "--json"]) == (1 if command == "validate" else 2)
    captured = capsys.readouterr()
    if command == "validate":
        report = json.loads(captured.out)
        assert report["summary"]["failed"] == 1
        assert report["summary"]["runs"] == 0
        assert report["results"] == []
        assert len(report["input_errors"]) == 1
        assert report["input_errors"][0]["path"] == str(path)
        assert report["input_errors"][0]["error"]
        assert diagnostic in report["input_errors"][0]["error"]
        assert captured.err == ""
    else:
        assert captured.out == ""
        assert "error:" in captured.err
        assert diagnostic in captured.err


@pytest.mark.parametrize("value", [None, [], "case", 1])
def test_non_object_case_is_reported_as_input_error(tmp_path, capsys, value):
    path = write_json(tmp_path / "case.json", value)
    assert main(["validate", str(path), "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["summary"]["failed"] == 1
    assert report["summary"]["runs"] == 0
    assert "object" in report["input_errors"][0]["error"]


def test_validation_continues_to_report_good_cases_alongside_bad_json(generated, capsys):
    (generated / "broken.json").write_text("{", encoding="utf-8")
    assert main(["validate", str(generated), "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["summary"]["passed"] == 2 * len(build_cases())
    assert report["summary"]["failed"] == 1
    assert len(report["input_errors"]) == 1


@pytest.mark.parametrize("selection", ["empty", "missing", "manifest", "non_json"])
def test_empty_or_nonexistent_selection_returns_usage_error(tmp_path, capsys, selection):
    path = tmp_path / selection
    if selection == "empty":
        path.mkdir()
    elif selection in ("manifest", "non_json"):
        path = path.with_name("manifest.json" if selection == "manifest" else "case.txt")
        path.write_text("{}", encoding="utf-8")
    assert main(["validate", str(path), "--json"]) == 2
    captured = capsys.readouterr()
    assert "error:" in captured.err
    assert captured.out == ""


def test_profile_with_no_matching_cases_returns_usage_error(tmp_path, capsys):
    case = next(case for case in build_cases().values() if case["profile"] == "eip8559")
    path = write_json(tmp_path / "case.json", case)
    assert main(["validate", str(path), "--profile", "erc8570-duty", "--json"]) == 2
    assert "no test cases match" in capsys.readouterr().err


@pytest.mark.parametrize("profile", PROFILES)
@pytest.mark.parametrize("strategy", ["minimal", "complete", "both"])
def test_profile_and_strategy_select_exactly_the_requested_reference_runs(
    generated, capsys, profile, strategy
):
    assert (
        main(["validate", str(generated), "--profile", profile, "--strategy", strategy, "--json"])
        == 0
    )
    report = json.loads(capsys.readouterr().out)
    cases = [case for case in build_cases().values() if case["profile"] == profile]
    strategies = {"minimal", "complete"} if strategy == "both" else {strategy}
    assert report["summary"]["cases"] == len(cases)
    assert report["summary"]["runs"] == len(cases) * len(strategies)
    assert report["summary"]["failed"] == 0
    assert {result["name"] for result in report["results"]} == {case["name"] for case in cases}
    assert {result["strategy"] for result in report["results"]} == strategies


def test_explicit_reference_adapter_import_works(generated, capsys):
    path = generated / next(iter(build_cases()))
    adapter = "eip8559.model:make_reference"
    assert main(["validate", str(path), "--adapter", adapter, "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["summary"]["adapter"] == adapter
    assert report["summary"]["runs"] == report["summary"]["passed"] == 2
    assert report["summary"]["failed"] == 0


@pytest.mark.parametrize(
    "adapter",
    [
        "",
        "eip8559.model",
        ":make_reference",
        "eip8559.model:",
        "no_such_eip8559_adapter:factory",
        "eip8559.model:no_such_factory",
        "eip8559.model:PROFILES",
    ],
)
def test_invalid_explicit_adapter_returns_usage_error(generated, capsys, adapter):
    path = generated / next(iter(build_cases()))
    assert main(["validate", str(path), "--adapter", adapter, "--json"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "error:" in captured.err


@pytest.mark.parametrize(
    "kind,expected_code,issue_code",
    [
        ("valid", 0, None),
        ("version", 1, "version"),
        ("chain", 1, "wrong_chain"),
        ("inverted_range", 1, "inverted_range"),
    ],
)
def test_validate_interchange_json_distinguishes_validity_from_semantic_errors(
    tmp_path,
    capsys,
    kind,
    expected_code,
    issue_code,
):
    document = interchange(item(((1, 2),)))
    if kind == "version":
        document["metadata"]["interchange_format_version"] = "5"
    elif kind == "chain":
        document["metadata"]["genesis_validators_root"] = "0x" + "22" * 32
    elif kind == "inverted_range":
        document["data"][0]["used_leaf_ranges"] = [{"first": "2", "last": "1"}]
    path = write_json(tmp_path / "interchange.json", document)
    assert (
        main(["validate-interchange", str(path), "--genesis-root", CHAIN, "--json"])
        == expected_code
    )
    captured = capsys.readouterr()
    assert captured.err == ""
    report = json.loads(captured.out)
    assert report["valid"] is (expected_code == 0)
    assert [issue["code"] for issue in report["issues"]] == (
        [] if issue_code is None else [issue_code]
    )
    for issue in report["issues"]:
        assert issue["path"].startswith("/")
        assert issue["message"]


@pytest.mark.parametrize("chain", ["", "0x11", "0x" + "gg" * 32, "11" * 32])
def test_invalid_chain_argument_is_usage_error_not_document_invalidity(tmp_path, capsys, chain):
    path = write_json(tmp_path / "interchange.json", interchange(item()))
    assert main(["validate-interchange", str(path), "--genesis-root", chain, "--json"]) == 2
    captured = capsys.readouterr()
    assert "error:" in captured.err
    assert captured.out == ""


def test_validate_interchange_text_does_not_claim_authenticity_or_completeness(tmp_path, capsys):
    path = write_json(tmp_path / "interchange.json", interchange(item()))
    assert main(["validate-interchange", str(path)]) == 0
    output = capsys.readouterr().out
    assert "not completeness or authenticity" in output


def test_check_sources_cli_uses_explicit_checkout_root(capsys):
    assert main(["check-sources", "--root", str(ROOT)]) == 0
    captured = capsys.readouterr()
    assert "verified" in captured.out
    assert captured.err == ""


@pytest.mark.parametrize(
    "missing",
    [
        "sources/eip-8559.md",
        "schema/eip-8559.schema.json",
        "schema/test-case.schema.json",
        "src/eip8559/schemas/eip-8559.schema.json",
        "src/eip8559/schemas/test-case.schema.json",
    ],
)
def test_missing_integrity_input_is_a_check_failure_not_usage_error(tmp_path, capsys, missing):
    for relative in ("sources", "schema", "src/eip8559/schemas"):
        copytree(ROOT / relative, tmp_path / relative)
    (tmp_path / missing).unlink()
    assert main(["check-sources", "--root", str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert missing in captured.err
    assert "error:" not in captured.err
    assert "verified" not in captured.out
