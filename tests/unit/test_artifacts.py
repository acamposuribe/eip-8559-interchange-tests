"""Reproducibility and reference self-consistency, not independent client certification."""

from collections import Counter
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from shutil import copytree

import pytest

from eip8559.artifacts import (
    check_sources,
    discover_cases,
    expected_artifacts,
    generate,
)
from eip8559.jsonio import dumps, load
from eip8559.model import PROFILES, STRATEGIES
from eip8559.runner import run_case
from eip8559.validation import schema_validator
from eip8559.vectors import build_cases

ROOT = Path(__file__).resolve().parents[2]
CASES = build_cases()


@pytest.mark.parametrize("strategy", STRATEGIES)
@pytest.mark.parametrize("name", list(CASES))
def test_every_hand_specified_case_matches_both_reference_strategies(name, strategy):
    case = deepcopy(CASES[name])
    assert schema_validator("test-case.schema.json").is_valid(case)
    result = run_case(case, strategy)
    assert result.passed, f"{name} [{strategy}]: {result.failures}"
    assert not result.skipped
    expected_assertions = 0
    for step in case["steps"]:
        expected_assertions += 1
        if not step["should_succeed"]:
            break
        expected_assertions += sum(
            len(step[field])
            for field in (
                "blocks",
                "attestations",
                "messages",
            )
        )
    assert result.assertions == expected_assertions


def test_build_cases_is_sorted_and_returns_fresh_payloads():
    first = build_cases()
    second = build_cases()
    assert list(first) == sorted(first)
    assert first == second
    first[next(iter(first))]["steps"][0]["interchange"] = {"mutated": True}
    assert build_cases() == second


def test_public_core_success_cases_do_not_require_local_leading_zero_policy():
    for case in build_cases().values():
        if case["profile"] != "eip8559":
            continue
        for step in case["steps"]:
            if not step["should_succeed"]:
                continue
            for item in step["interchange"]["data"]:
                for field, numeric_fields in (
                    ("used_leaf_ranges", ("first", "last")),
                    ("signed_blocks", ("slot",)),
                    ("signed_attestations", ("source_epoch", "target_epoch")),
                ):
                    for record in item[field]:
                        for numeric in numeric_fields:
                            value = record[numeric]
                            assert value == "0" or not value.startswith("0"), case["name"]
            for field in ("blocks", "attestations", "messages"):
                for request in step[field]:
                    if not (request["should_succeed"] or request.get("should_succeed_complete")):
                        continue
                    for numeric in ("leaf_index", "slot", "source_epoch", "target_epoch"):
                        if numeric in request:
                            value = request[numeric]
                            assert value == "0" or not value.startswith("0"), case["name"]


def tree_bytes(directory):
    return {
        path.relative_to(directory).as_posix(): path.read_bytes()
        for path in directory.rglob("*")
        if path.is_file()
    }


def test_generated_directories_are_byte_identical_and_manifest_accounts_for_every_case(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    assert generate(first) == []
    assert generate(second) == []
    actual = tree_bytes(first)
    assert actual == tree_bytes(second)
    assert actual == {
        name: content.encode("utf-8") for name, content in expected_artifacts().items()
    }
    manifest = load(first / "manifest.json")
    cases = build_cases()
    assert manifest["format_version"] == "1"
    assert manifest["generator"] == "eip8559.vectors.build_cases"
    assert manifest["case_count"] == len(cases)
    assert manifest["profiles"] == dict(Counter(case["profile"] for case in cases.values()))
    assert set(manifest["profiles"]) == set(PROFILES)
    assert len(manifest["files"]) == len(cases)
    assert len(actual) == len(cases) + 1
    assert {record["path"] for record in manifest["files"]} == set(cases)
    for record in manifest["files"]:
        name = record["path"]
        assert record["sha256"] == sha256(actual[name]).hexdigest()
        assert record["name"] == cases[name]["name"]
        assert record["profile"] == cases[name]["profile"]
        assert record["spec_refs"] == cases[name]["spec_refs"]
    before = tree_bytes(first)
    assert generate(first, check=True) == []
    assert generate(first) == []
    assert tree_bytes(first) == before


@pytest.fixture
def generated(tmp_path):
    directory = tmp_path / "generated"
    assert generate(directory) == []
    return directory


@pytest.mark.parametrize("damage", ["changed", "truncated", "missing", "extra", "manifest"])
def test_generate_check_detects_drift_without_repairing_it(generated, damage):
    name = next(iter(CASES))
    path = generated / name
    expected_message = f"out of date: {name}"
    if damage == "changed":
        path.write_bytes(path.read_bytes() + b"\n")
    elif damage == "truncated":
        path.write_bytes(path.read_bytes()[:20])
    elif damage == "missing":
        path.unlink()
    elif damage == "extra":
        path = generated / "unowned" / "unexpected.json"
        path.parent.mkdir()
        path.write_text("{}\n", encoding="utf-8")
        expected_message = "unexpected generated file: unowned/unexpected.json"
    else:
        path = generated / "manifest.json"
        path.write_text("{}\n", encoding="utf-8")
        expected_message = "out of date: manifest.json"
    before = tree_bytes(generated)
    assert generate(generated, check=True) == [expected_message]
    assert tree_bytes(generated) == before


def test_generate_repairs_owned_files_but_never_deletes_unknown_json(generated):
    owned = generated / next(iter(CASES))
    owned.write_text("broken", encoding="utf-8")
    unknown = generated / "review-me.json"
    unknown.write_text('{"user_data": true}\n', encoding="utf-8")
    unknown_bytes = unknown.read_bytes()
    assert generate(generated) == ["unexpected generated file: review-me.json"]
    assert owned.read_text(encoding="utf-8") == expected_artifacts()[next(iter(CASES))]
    assert unknown.read_bytes() == unknown_bytes
    assert generate(generated, check=True) == ["unexpected generated file: review-me.json"]


def test_generate_check_reports_missing_directory_without_creating_it(tmp_path):
    directory = tmp_path / "absent"
    differences = generate(directory, check=True)
    assert set(differences) == {f"out of date: {name}" for name in expected_artifacts()}
    assert not directory.exists()


def test_discover_cases_is_recursive_sorted_deduplicated_and_ignores_manifest(generated):
    paths = discover_cases([generated, generated / next(iter(CASES)), generated])
    assert paths == sorted(generated / name for name in CASES)
    assert all(path.name != "manifest.json" for path in paths)


@pytest.mark.parametrize("selection", ["empty", "missing", "text", "manifest"])
def test_discover_cases_rejects_empty_or_non_case_selection(tmp_path, selection):
    path = tmp_path / selection
    if selection == "empty":
        path.mkdir()
    elif selection in ("text", "manifest"):
        path = path.with_name("manifest.json" if selection == "manifest" else "case.txt")
        path.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError):
        discover_cases([path])


def test_current_checkout_source_snapshots_and_packaged_schemas_match():
    assert check_sources(ROOT) == []


@pytest.fixture
def source_tree(tmp_path):
    for relative in ("sources", "schema", "src/eip8559/schemas"):
        copytree(ROOT / relative, tmp_path / relative)
    return tmp_path


def test_copied_source_tree_passes_before_corruption(source_tree):
    assert check_sources(source_tree) == []


@pytest.mark.parametrize("name", ["eip-3076.md", "eip-8559.md", "erc-8570.md"])
def test_snapshot_byte_changes_are_detected_by_hash(source_tree, name):
    path = source_tree / "sources" / name
    path.write_bytes(path.read_bytes() + b"\n")
    assert f"source snapshot changed: sources/{name}" in check_sources(source_tree)


@pytest.mark.parametrize("name", ["eip-3076.md", "eip-8559.md", "erc-8570.md"])
def test_missing_source_snapshot_is_reported(source_tree, name):
    (source_tree / "sources" / name).unlink()
    assert f"missing source: sources/{name}" in check_sources(source_tree)


@pytest.mark.parametrize("directory", ["schema", "src/eip8559/schemas"])
@pytest.mark.parametrize("name", ["eip-8559.schema.json", "test-case.schema.json"])
def test_missing_schema_is_reported_without_aborting_checks(source_tree, directory, name):
    relative = f"{directory}/{name}"
    (source_tree / relative).unlink()
    assert check_sources(source_tree) == [f"missing schema: {relative}"]


def test_multiple_missing_inputs_accumulate_diagnostics_once_each(source_tree):
    missing = [
        "sources/eip-8559.md",
        "sources/eip-3076.md",
        "schema/eip-8559.schema.json",
        "src/eip8559/schemas/test-case.schema.json",
    ]
    for relative in missing:
        (source_tree / relative).unlink()
    errors = check_sources(source_tree)
    assert len(errors) == len(missing)
    assert all(any(relative in error for error in errors) for relative in missing)


@pytest.mark.parametrize("damage", ["non_utf8", "no_schema", "invalid_schema"])
def test_corrupt_primary_source_still_reports_independent_schema_drift(source_tree, damage):
    source = source_tree / "sources/eip-8559.md"
    contents = {
        "non_utf8": b"\xff",
        "no_schema": b"no JSON block here\n",
        "invalid_schema": b"```json\n{\n```\n",
    }
    source.write_bytes(contents[damage])
    schema = source_tree / "src/eip8559/schemas/test-case.schema.json"
    schema.write_bytes(b"{}\n")
    errors = check_sources(source_tree)
    assert "source snapshot changed: sources/eip-8559.md" in errors
    assert "packaged schema differs: test-case.schema.json" in errors
    diagnostic = {
        "non_utf8": "source snapshot is not UTF-8",
        "no_schema": "source has no JSON schema",
        "invalid_schema": "source JSON schema is invalid",
    }[damage]
    assert any(diagnostic in error for error in errors)


@pytest.mark.parametrize("name", ["eip-8559.schema.json", "test-case.schema.json"])
def test_packaged_schema_must_equal_root_schema_byte_for_byte(source_tree, name):
    path = source_tree / "src/eip8559/schemas" / name
    path.write_bytes(path.read_bytes() + b"\n")
    assert f"packaged schema differs: {name}" in check_sources(source_tree)


def test_normative_schema_must_remain_verbatim_even_if_packaged_copy_matches(source_tree):
    for relative in ("schema", "src/eip8559/schemas"):
        path = source_tree / relative / "eip-8559.schema.json"
        path.write_bytes(path.read_bytes() + b"\n")
    assert "normative schema is not the verbatim upstream schema" in check_sources(source_tree)


def test_changing_manifest_hash_does_not_bypass_verbatim_schema_check(source_tree):
    source = source_tree / "sources/eip-8559.md"
    content = source.read_text(encoding="utf-8")
    assert '"title": "leanXMSS signing history"' in content
    source.write_text(
        content.replace('"title": "leanXMSS signing history"', '"title": "changed title"', 1),
        encoding="utf-8",
    )
    manifest_path = source_tree / "sources/manifest.json"
    manifest = load(manifest_path)
    for record in manifest["files"]:
        if record["path"] == "sources/eip-8559.md":
            record["sha256"] = sha256(source.read_bytes()).hexdigest()
    manifest_path.write_text(dumps(manifest), encoding="utf-8")
    errors = check_sources(source_tree)
    assert "source snapshot changed: sources/eip-8559.md" not in errors
    assert "normative schema is not the verbatim upstream schema" in errors
