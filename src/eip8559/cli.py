"""CLI for generation, fixture execution, and standalone interchange validation."""

import argparse
import importlib
import json
import sys
from collections import Counter
from dataclasses import asdict
from pathlib import Path

from .artifacts import check_sources, discover_cases, generate, repository_root
from .encoding import hex_bytes
from .jsonio import load
from .model import PROFILES, STRATEGIES, make_reference
from .runner import Factory, run_case
from .validation import validate_interchange


def _factory(value: str | None) -> Factory:
    if value is None:
        return make_reference
    module, separator, attribute = value.partition(":")
    if not separator or not module or not attribute:
        raise ValueError("adapter must be an explicit module:factory")
    factory = getattr(importlib.import_module(module), attribute)
    if not callable(factory):
        raise ValueError("adapter factory is not callable")
    return factory


def _validate(args: argparse.Namespace) -> int:
    paths = args.paths or [repository_root() / "tests" / "generated"]
    files = discover_cases(paths)
    factory = _factory(args.adapter)
    strategies = STRATEGIES if args.strategy == "both" else (args.strategy,)
    results = []
    input_errors = []
    selected = 0
    for path in files:
        try:
            case = load(path)
            if args.profile and isinstance(case, dict) and case.get("profile") != args.profile:
                continue
            if not isinstance(case, dict):
                raise ValueError("test case must be an object")
            selected += 1
            for strategy in strategies:
                result = run_case(case, strategy, factory)
                results.append({"path": str(path), **asdict(result), "passed": result.passed})
        except (OSError, ValueError, RecursionError) as error:
            input_errors.append({"path": str(path), "error": str(error)})
    if selected == 0 and not input_errors:
        raise ValueError("no test cases match the selected profile")
    summary = {
        "adapter": args.adapter or "reference",
        "cases": selected,
        "runs": len(results),
        "assertions": sum(r["assertions"] for r in results),
        "passed": sum(r["passed"] for r in results),
        "skipped": sum(r["skipped"] and not r["failures"] for r in results),
        "failed": sum(bool(r["failures"]) for r in results) + len(input_errors),
    }
    if args.json:
        print(
            json.dumps(
                {"summary": summary, "results": results, "input_errors": input_errors}, indent=2
            )
        )
    else:
        print(
            f"{summary['cases']} cases / {summary['runs']} strategy runs / "
            f"{summary['assertions']} assertions: {summary['passed']} passed, "
            f"{summary['skipped']} conditionally skipped, {summary['failed']} failed"
        )
        for result in results:
            for failure in result["failures"]:
                print(f"FAIL {result['path']} [{result['strategy']}]: {failure}")
        for error in input_errors:
            print(f"FAIL {error['path']}: {error['error']}")
    return 1 if summary["failed"] else 0


def _interchange(args: argparse.Namespace) -> int:
    if args.genesis_root is not None:
        hex_bytes(args.genesis_root, 32)
    issues = validate_interchange(load(args.path), args.genesis_root)
    if args.json:
        print(json.dumps({"valid": not issues, "issues": [asdict(i) for i in issues]}, indent=2))
    elif issues:
        for issue in issues:
            print(f"{issue.code} {issue.path}: {issue.message}")
    else:
        print("Valid v6 interchange (shape and semantics, not completeness or authenticity).")
    return 1 if issues else 0


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="eip8559", description=__doc__)
    commands = root.add_subparsers(dest="command", required=True)
    gen = commands.add_parser("generate", help="write deterministic case files and their manifest")
    gen.add_argument("--root", type=Path, help="source checkout root")
    gen.add_argument("--output", type=Path, help="output directory (default: tests/generated)")
    gen.add_argument("--check", action="store_true", help="fail on any byte-level generated drift")
    val = commands.add_parser(
        "validate", help="execute case assertions with both reference strategies"
    )
    val.add_argument("paths", nargs="*", type=Path, help="case files or directories")
    val.add_argument("--strategy", choices=("both", *STRATEGIES), default="both")
    val.add_argument("--profile", choices=PROFILES)
    val.add_argument("--adapter", help="trusted Python module:factory; never loaded from case data")
    val.add_argument("--json", action="store_true")
    inter = commands.add_parser(
        "validate-interchange", help="check a standalone v6 interchange file"
    )
    inter.add_argument("path", type=Path)
    inter.add_argument("--genesis-root", help="expected importing chain's 32-byte root")
    inter.add_argument("--json", action="store_true")
    sources = commands.add_parser(
        "check-sources", help="verify vendored snapshots and schemas offline"
    )
    sources.add_argument("--root", type=Path, help="source checkout root")
    return root


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    try:
        if args.command == "generate":
            directory = args.output or (args.root or repository_root()) / "tests" / "generated"
            errors = generate(directory, args.check)
            for error in errors:
                print(error, file=sys.stderr)
            if not errors:
                counts = Counter(p.parent.parent.name for p in discover_cases([directory]))
                print(f"{'Checked' if args.check else 'Generated'} {sum(counts.values())} cases.")
            return 1 if errors else 0
        if args.command == "validate":
            return _validate(args)
        if args.command == "validate-interchange":
            return _interchange(args)
        errors = check_sources(args.root or repository_root())
        for error in errors:
            print(error, file=sys.stderr)
        if not errors:
            print("Source snapshot hashes and verbatim/packaged schemas verified.")
        return 1 if errors else 0
    except (OSError, ValueError, RecursionError, ImportError, AttributeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
