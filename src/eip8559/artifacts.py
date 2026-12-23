"""Reproducible vector artifacts and offline source-snapshot integrity checks."""

import re
from collections import Counter
from hashlib import sha256
from pathlib import Path
from typing import Any

from .jsonio import dumps, load, loads
from .vectors import build_cases


def repository_root() -> Path:
    """Source-checkout commands require a checkout, not a guessed site-packages path."""
    root = Path(__file__).resolve().parents[2]
    if (
        not (root / "sources" / "manifest.json").is_file()
        or not (root / "pyproject.toml").is_file()
    ):
        raise ValueError("this command requires the source checkout; use --root PATH")
    return root


def expected_artifacts() -> dict[str, str]:
    cases = build_cases()
    content = {name: dumps(case) for name, case in cases.items()}
    manifest: dict[str, Any] = {
        "format_version": "1",
        "generator": "eip8559.vectors.build_cases",
        "case_count": len(cases),
        "profiles": dict(sorted(Counter(case["profile"] for case in cases.values()).items())),
        "files": [
            {
                "path": name,
                "sha256": sha256(content[name].encode("utf-8")).hexdigest(),
                "name": case["name"],
                "profile": case["profile"],
                "spec_refs": case["spec_refs"],
            }
            for name, case in cases.items()
        ],
    }
    content["manifest.json"] = dumps(manifest)
    return content


def generate(directory: Path, check: bool = False) -> list[str]:
    """Report differences, or regenerate owned artifacts. Never delete unknown files."""
    expected = expected_artifacts()
    existing = (
        {str(p.relative_to(directory).as_posix()) for p in directory.rglob("*.json")}
        if directory.exists()
        else set()
    )
    stale = sorted(existing - set(expected))
    differences = [f"unexpected generated file: {name}" for name in stale]
    for name, content in expected.items():
        path = directory / name
        if not path.is_file() or path.read_bytes() != content.encode("utf-8"):
            differences.append(f"out of date: {name}")
            if not check:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content.encode("utf-8"))
    # In write mode changed owned files are now fixed; stale files require review.
    return differences if check else [f"unexpected generated file: {name}" for name in stale]


def check_sources(root: Path) -> list[str]:
    errors: list[str] = []
    cache: dict[str, bytes | None] = {}

    def read_input(relative: str) -> bytes | None:
        # A missing input must not abort unrelated checks or duplicate diagnostics.
        if relative not in cache:
            try:
                cache[relative] = (root / relative).read_bytes()
            except FileNotFoundError:
                kind = "source" if relative.startswith("sources/") else "schema"
                errors.append(f"missing {kind}: {relative}")
                cache[relative] = None
            except OSError as error:
                errors.append(f"cannot read {relative}: {error}")
                cache[relative] = None
        return cache[relative]

    manifest = load(root / "sources" / "manifest.json")
    for record in manifest["files"]:
        content = read_input(record["path"])
        if content is not None and sha256(content).hexdigest() != record["sha256"]:
            errors.append(f"source snapshot changed: {record['path']}")
    source = read_input("sources/eip-8559.md")
    if source is not None:
        try:
            text = source.decode("utf-8")
        except UnicodeDecodeError:
            errors.append("source snapshot is not UTF-8: sources/eip-8559.md")
        else:
            match = re.search(r"```json\s*\n([\s\S]*?)\n```", text)
            if match is None:
                errors.append("source has no JSON schema")
            else:
                literal = match[1] + "\n"
                schema = read_input("schema/eip-8559.schema.json")
                if schema is not None and schema != literal.encode("utf-8"):
                    errors.append("normative schema is not the verbatim upstream schema")
                try:
                    loads(literal)
                except ValueError as error:
                    errors.append(f"source JSON schema is invalid: {error}")
    for name in ("eip-8559.schema.json", "test-case.schema.json"):
        public = read_input(f"schema/{name}")
        packaged = read_input(f"src/eip8559/schemas/{name}")
        if public is not None and packaged is not None and public != packaged:
            errors.append(f"packaged schema differs: {name}")
    return errors


def discover_cases(paths: list[Path]) -> list[Path]:
    found: set[Path] = set()
    for path in paths:
        if path.is_dir():
            found.update(p for p in path.rglob("*.json") if p.name != "manifest.json")
        elif path.is_file() and path.suffix == ".json" and path.name != "manifest.json":
            found.add(path)
        else:
            raise ValueError(f"not a case JSON file or directory: {path}")
    if not found:
        raise ValueError("no test cases found")
    return sorted(found)
