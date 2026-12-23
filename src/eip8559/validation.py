"""Keep the verbatim upstream schema separate from prose-derived validation."""

from dataclasses import dataclass
from functools import lru_cache
from importlib.resources import files
from typing import Any

from jsonschema import Draft202012Validator

from .encoding import UINT32_MAX, decimal, hex_bytes
from .jsonio import loads


@dataclass(frozen=True)
class Issue:
    code: str
    path: str
    message: str


class InvalidInterchange(ValueError):
    def __init__(self, issues: list[Issue]):
        self.issues = issues
        super().__init__("; ".join(f"{i.path}: {i.message}" for i in issues))


@lru_cache
def schema_validator(name: str = "eip-8559.schema.json") -> Draft202012Validator:
    schema = loads(files("eip8559").joinpath("schemas", name).read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def validate_interchange(document: Any, chain_root: str | None = None) -> list[Issue]:
    """Shape, encoding, bounds and chain checks; no invented pubkey byte length."""
    errors = sorted(
        schema_validator().iter_errors(document),
        key=lambda e: "/".join(map(str, e.absolute_path)),
    )
    if errors:
        return [
            Issue("schema", "/" + "/".join(map(str, error.absolute_path)), error.message)
            for error in errors
        ]

    issues: list[Issue] = []

    def check(code: str, path: str, parse: Any, value: Any) -> Any:
        try:
            return parse(value)
        except ValueError as error:
            issues.append(Issue(code, path, str(error)))
            return None

    metadata = document["metadata"]
    if metadata["interchange_format_version"] != "6":
        issues.append(Issue("version", "/metadata/interchange_format_version", 'expected "6"'))
    root = check(
        "root_encoding",
        "/metadata/genesis_validators_root",
        lambda value: hex_bytes(value, 32),
        metadata["genesis_validators_root"],
    )
    if chain_root is not None and root is not None and root != hex_bytes(chain_root, 32):
        issues.append(Issue("wrong_chain", "/metadata/genesis_validators_root", "chain mismatch"))

    for index, item in enumerate(document["data"]):
        base = f"/data/{index}"
        check("pubkey_encoding", base + "/pubkey", hex_bytes, item["pubkey"])
        for j, interval in enumerate(item["used_leaf_ranges"]):
            path = base + f"/used_leaf_ranges/{j}"
            first = check(
                "leaf_encoding",
                path + "/first",
                lambda value: decimal(value, UINT32_MAX),
                interval["first"],
            )
            last = check(
                "leaf_encoding",
                path + "/last",
                lambda value: decimal(value, UINT32_MAX),
                interval["last"],
            )
            if first is not None and last is not None and first > last:
                issues.append(Issue("inverted_range", path, "first exceeds last"))
        for field, numeric_fields in (
            ("signed_blocks", ("slot",)),
            ("signed_attestations", ("source_epoch", "target_epoch")),
        ):
            for j, record in enumerate(item[field]):
                path = base + f"/{field}/{j}"
                for numeric in numeric_fields:
                    check("integer_encoding", path + "/" + numeric, decimal, record[numeric])
                if "signing_root" in record:
                    check(
                        "signing_root_encoding",
                        path + "/signing_root",
                        lambda value: hex_bytes(value, 32),
                        record["signing_root"],
                    )
    return issues


def require_valid_interchange(document: Any, chain_root: str | None = None) -> None:
    issues = validate_interchange(document, chain_root)
    if issues:
        raise InvalidInterchange(issues)
