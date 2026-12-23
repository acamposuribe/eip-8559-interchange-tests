"""Client-neutral runner contract. Adapter import is explicit, never from fixture data."""

from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Protocol

from .model import Profile, Strategy, make_reference
from .validation import schema_validator


class Adapter(Protocol):
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def import_interchange(self, document: Any) -> str: ...
    def attempt(self, kind: str, request: dict[str, Any]) -> bool: ...


Factory = Callable[[str, Strategy, Profile], Adapter]


@dataclass
class RunResult:
    name: str
    strategy: str
    assertions: int = 0
    skipped: bool = False
    failures: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.failures and not self.skipped


def run_case(
    case: dict[str, Any], strategy: Strategy, factory: Factory = make_reference
) -> RunResult:
    result = RunResult(case.get("name", "<unnamed>"), strategy)
    errors = list(schema_validator("test-case.schema.json").iter_errors(case))
    if errors:
        result.failures.extend(
            f"/{'/'.join(map(str, e.absolute_path))}: {e.message}" for e in errors
        )
        return result
    adapter: Adapter | None = None
    try:
        adapter = factory(case["genesis_validators_root"], strategy, case["profile"])
        for index, step in enumerate(case["steps"]):
            context = f"step {index}"
            adapter.stop()
            outcome = adapter.import_interchange(deepcopy(step["interchange"]))
            if outcome not in ("accepted", "rejected", "partial"):
                result.failures.append(f"{context}: invalid adapter import outcome {outcome!r}")
                return result
            result.assertions += 1
            if not step["should_succeed"]:
                if outcome != "rejected":
                    result.failures.append(f"{context}: invalid interchange was {outcome}")
                # No rollback semantics asserted; do not make checks on uncertain state.
                return result
            if outcome != "accepted":
                if step["contains_slashable_data"]:
                    result.skipped = True
                else:
                    result.failures.append(f"{context}: required import was {outcome}")
                return result
            adapter.start()
            for collection, kind in (
                ("blocks", "block"),
                ("attestations", "attestation"),
                ("messages", "message"),
            ):
                for number, request in enumerate(step.get(collection, [])):
                    expected = request["should_succeed"]
                    if strategy == "complete":
                        expected = request.get("should_succeed_complete", expected)
                    wire_request = {
                        key: deepcopy(value)
                        for key, value in request.items()
                        if key not in ("should_succeed", "should_succeed_complete")
                    }
                    actual = adapter.attempt(kind, wire_request)
                    result.assertions += 1
                    if type(actual) is not bool or actual != expected:
                        reason = getattr(adapter, "last_reason", "")
                        result.failures.append(
                            f"{context}/{collection}/{number}: expected {expected}, "
                            f"got {actual!r}" + (f" ({reason})" if reason else "")
                        )
                        # Never run later requests against a diverged state.
                        return result
    except Exception as error:
        result.failures.append(f"adapter error: {type(error).__name__}: {error}")
    finally:
        if adapter is not None:
            try:
                adapter.stop()
            except Exception as error:
                result.failures.append(f"adapter cleanup error: {type(error).__name__}: {error}")
            close = getattr(adapter, "close", None)
            if callable(close):
                try:
                    close()
                except Exception as error:
                    result.failures.append(f"adapter close error: {type(error).__name__}: {error}")
    return result
