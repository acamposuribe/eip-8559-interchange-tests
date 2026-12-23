"""Non-production stateful signing-decision model. No real keys or signatures."""

from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Literal

from .encoding import GENERAL_FIRST, UINT32_MAX, decimal, hex_bytes
from .intervals import Intervals
from .validation import InvalidInterchange, require_valid_interchange

Strategy = Literal["minimal", "complete"]
Profile = Literal["eip8559", "erc8570-duty", "erc8570-occasional"]
PROFILES = ("eip8559", "erc8570-duty", "erc8570-occasional")
STRATEGIES = ("minimal", "complete")


@dataclass(frozen=True)
class Block:
    slot: int
    root: str | None


@dataclass(frozen=True)
class Attestation:
    source: int
    target: int
    root: str | None


@dataclass
class KeyHistory:
    leaves: Intervals = field(default_factory=Intervals)
    blocks: set[Block] = field(default_factory=set)
    attestations: set[Attestation] = field(default_factory=set)
    block_floor: int | None = None
    source_floor: int | None = None
    target_floor: int | None = None


def _advance(old: int | None, new: int) -> int:
    return new if old is None else max(old, new)


def _root(record: dict[str, Any]) -> str | None:
    return hex_bytes(record["signing_root"], 32) if "signing_root" in record else None


def _same_block(a: Block, b: Block) -> bool:
    return a.slot == b.slot and a.root is not None and a.root == b.root


def _same_attestation(a: Attestation, b: Attestation) -> bool:
    return a.source == b.source and a.target == b.target and a.root is not None and a.root == b.root


def _surround(a: Attestation, b: Attestation) -> bool:
    return a.source < b.source and b.target < a.target


class ProtectionDB:
    """A transparent oracle, NOT a production signer or persistent database.

    Import is atomic here as an implementation choice, not a new EIP requirement.
    Complete mode retains detailed history and monotone per-import lower bounds.
    Minimal mode deliberately does not retain repeat-signing availability.
    """

    def __init__(
        self, chain_root: str, strategy: Strategy = "complete", profile: Profile = "eip8559"
    ):
        if strategy not in STRATEGIES or profile not in PROFILES:
            raise ValueError("unsupported strategy or profile")
        self.chain_root = hex_bytes(chain_root, 32)
        self.strategy = strategy
        self.profile = profile
        self.history: dict[str, KeyHistory] = {}
        self.running = False
        self.handed_off: set[str] = set()
        self.last_reason = ""

    def start(self) -> None:
        self.running = True

    def stop(self) -> None:
        self.running = False

    def import_interchange(self, document: Any) -> str:
        if self.running:
            self.last_reason = "import requires a stopped signer"
            return "rejected"
        try:
            require_valid_interchange(document, self.chain_root)
        except InvalidInterchange as error:
            self.last_reason = str(error)
            return "rejected"

        # Aggregate duplicate entries BEFORE calculating this import's minima.
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for item in document["data"]:
            groups[hex_bytes(item["pubkey"])].append(item)
        updated = deepcopy(self.history)
        for pubkey, items in groups.items():
            state = updated.setdefault(pubkey, KeyHistory())
            ranges = Intervals.union(
                (decimal(r["first"], UINT32_MAX), decimal(r["last"], UINT32_MAX))
                for item in items
                for r in item["used_leaf_ranges"]
            )
            state.leaves = state.leaves.merged(ranges)
            blocks = {
                Block(decimal(record["slot"]), _root(record))
                for item in items
                for record in item["signed_blocks"]
            }
            attestations = {
                Attestation(
                    decimal(record["source_epoch"]),
                    decimal(record["target_epoch"]),
                    _root(record),
                )
                for item in items
                for record in item["signed_attestations"]
            }
            if blocks:
                state.block_floor = _advance(state.block_floor, min(b.slot for b in blocks))
            if attestations:
                state.source_floor = _advance(
                    state.source_floor, min(a.source for a in attestations)
                )
                state.target_floor = _advance(
                    state.target_floor, min(a.target for a in attestations)
                )
            state.blocks.update(blocks)
            state.attestations.update(attestations)
        self.history = updated
        self.handed_off.difference_update(groups)
        self.last_reason = ""
        return "accepted"

    def _block_allowed(self, state: KeyHistory, block: Block) -> bool:
        if any(b.slot == block.slot and not _same_block(b, block) for b in state.blocks):
            return False
        repeat = any(_same_block(b, block) for b in state.blocks)
        if self.strategy == "minimal" and state.blocks:
            return block.slot > max(b.slot for b in state.blocks)
        return state.block_floor is None or block.slot > state.block_floor or repeat

    def _attestation_allowed(self, state: KeyHistory, att: Attestation) -> bool:
        if any(
            (a.target == att.target and not _same_attestation(a, att))
            or _surround(a, att)
            or _surround(att, a)
            for a in state.attestations
        ):
            return False
        if self.strategy == "minimal" and state.attestations:
            return att.source >= max(a.source for a in state.attestations) and att.target > max(
                a.target for a in state.attestations
            )
        if state.source_floor is not None and att.source < state.source_floor:
            return False
        repeat = any(_same_attestation(a, att) for a in state.attestations)
        return state.target_floor is None or att.target > state.target_floor or repeat

    def attempt(self, kind: str, request: dict[str, Any]) -> bool:
        """Commit a successful signing decision before returning; rejection burns no leaf.

        Actual signers may burn reserved leaves on failures. Fixtures do not require
        rejected leaves to remain available. No cached-signature lookup is modeled.
        """
        if kind not in ("block", "attestation", "message"):
            raise ValueError("unknown signing request kind")
        if not self.running:
            return self._reject("signer is stopped")
        try:
            pubkey = hex_bytes(request["pubkey"])
            leaf = decimal(request["leaf_index"], UINT32_MAX)
            if kind == "block":
                record: Block | Attestation | None = Block(decimal(request["slot"]), _root(request))
            elif kind == "attestation":
                record = Attestation(
                    decimal(request["source_epoch"]),
                    decimal(request["target_epoch"]),
                    _root(request),
                )
            else:
                record = None
        except (ValueError, KeyError) as error:
            return self._reject(str(error))
        if pubkey not in self.history:
            # Explicitly registered/imported keys only; absent != known fresh.
            return self._reject("unknown key")
        if pubkey in self.handed_off:
            return self._reject("key exported for migration")
        state = self.history[pubkey]
        if leaf in state.leaves:
            return self._reject("leaf already used")
        if self.profile == "erc8570-duty" and leaf < GENERAL_FIRST:
            return self._reject("duty signer outside GENERAL")
        if self.profile == "erc8570-occasional" and leaf >= GENERAL_FIRST:
            return self._reject("occasional signer outside OCCASIONAL")
        if isinstance(record, Block) and not self._block_allowed(state, record):
            return self._reject("block slashing protection")
        if isinstance(record, Attestation) and not self._attestation_allowed(state, record):
            return self._reject("attestation slashing protection")
        state.leaves = state.leaves.add(leaf)
        if isinstance(record, Block):
            state.blocks.add(record)
            if state.block_floor is None:
                state.block_floor = record.slot
        elif isinstance(record, Attestation):
            state.attestations.add(record)
            if state.source_floor is None:
                state.source_floor = record.source
            if state.target_floor is None:
                state.target_floor = record.target
        self.last_reason = ""
        return True

    def _reject(self, reason: str) -> bool:
        self.last_reason = reason
        return False

    def export_interchange(self) -> dict[str, Any]:
        """Conservative minifying export; retains all leaves and monotone protection.

        Block/attestation roots are intentionally omitted. This may lose repeat
        availability, but must not lose safety. Export locks every exported key
        until history is imported again. The caller must supply the *latest* file.
        """
        if self.running:
            raise RuntimeError("export requires a stopped signer")
        data = []
        for pubkey, state in sorted(self.history.items()):
            blocks = []
            attestations = []
            if state.blocks:
                blocks = [{"slot": str(max(b.slot for b in state.blocks))}]
            if state.attestations:
                attestations = [
                    {
                        "source_epoch": str(max(a.source for a in state.attestations)),
                        "target_epoch": str(max(a.target for a in state.attestations)),
                    }
                ]
            data.append(
                {
                    "pubkey": pubkey,
                    "used_leaf_ranges": state.leaves.wire(),
                    "signed_blocks": blocks,
                    "signed_attestations": attestations,
                }
            )
        result = {
            "metadata": {
                "interchange_format_version": "6",
                "genesis_validators_root": self.chain_root,
            },
            "data": data,
        }
        require_valid_interchange(result, self.chain_root)
        self.handed_off.update(self.history)
        return result


def make_reference(chain_root: str, strategy: Strategy, profile: Profile) -> ProtectionDB:
    return ProtectionDB(chain_root, strategy, profile)
