"""Runnable wiring example, not an independent Ethereum client implementation.

    uv run python -m eip8559 validate --adapter examples.reference_adapter:make_adapter

Replace the methods with calls to your actual protection database. Do not forward
expected outcomes into it, and do not replace real leaf allocation in production.
"""

from typing import Any

from eip8559.model import Profile, ProtectionDB, Strategy


class ExampleAdapter:
    def __init__(self, chain_root: str, strategy: Strategy, profile: Profile):
        self.database = ProtectionDB(chain_root, strategy, profile)

    def start(self) -> None:
        self.database.start()

    def stop(self) -> None:
        self.database.stop()

    def import_interchange(self, document: Any) -> str:
        # Translate your import API's documented rejection, not arbitrary errors.
        return self.database.import_interchange(document)

    def attempt(self, kind: str, request: dict[str, Any]) -> bool:
        # Test authorization/reservation + persistence, not cached signatures.
        return self.database.attempt(kind, request)

    def close(self) -> None:
        # Close database handles/subprocesses and remove isolated temporary state.
        pass


def make_adapter(chain_root: str, strategy: Strategy, profile: Profile) -> ExampleAdapter:
    return ExampleAdapter(chain_root, strategy, profile)
