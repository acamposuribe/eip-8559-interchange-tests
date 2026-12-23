# Specification decisions and limits

This repository is an independent proposal, not an accepted extension of the upstream v5 test suite. Its oracle and expected outcomes need maintainer/client review.

## Authority and reproducibility

1. `sources/eip-8559.md` is the retrieved draft's normative source for v6.
2. Its inherited rules come from `sources/eip-3076.md`.
3. `sources/erc-8570.md` is a pull-request snapshot, used only for opt-in signer-kind profiles.
4. The upstream v5 README informed the harness's minimal/complete expectations and conditional slashable-import branch. It was inspected at commit `bb7900688eecd287d8723154faac6addb5e63336`, not vendored as executable tests.

Source-content hashes and verified upstream revisions are pinned. Initial retrieval used floating refs; a **2026-12-23 UTC** check resolved the current immutable revisions and confirmed all three snapshots match byte-for-byte. See [freshness verification](FRESHNESS_CHECK.md). Local snapshots, not future changes to upstream pages, define this suite revision.

`schema/eip-8559.schema.json` is the **verbatim first JSON block** from the vendored EIP, including its permissiveness. It has no added patterns, version constant, maximum, fixed key length, or `additionalProperties: false`. It is evaluated using Draft 2020-12; that dialect is a suite choice because the upstream block declares none. Prose-derived checks live in Python. `schema/test-case.schema.json` is independently strict about **harness** fields and deliberately permits any interchange payload, including null/arrays, for negative tests.

## Rule map

| Rule reference | Interpretation / coverage |
| --- | --- |
| EIP-8559 Specification / Additional Information | Required arrays; string version 6; matching chain root; ordered inclusive decimal uint32 intervals |
| EIP-8559 Condition 2 | Union every matching key's intervals across entries and imports; never sign at imported used leaves |
| EIP-8559 range example | 35775 is blocked only if covered by actual history, not globally reserved |
| EIP-8559 Conditions 1 + EIP-3076 Conditions 1–5 | Leaf-use and block/attestation checks are independent requirements |
| EIP-3076 Conditions 1, 3 | Same-slot proposal conflict, same-target vote conflict, strict surrounds in both directions |
| EIP-3076 Conditions 2, 4, 5 | Block/target inclusive lower bounds, source strict lower bound, known-root repeat exceptions only where stated |
| EIP-3076 database guidance | Monotone protection through successive/stale imports; minimal/complete strategy differences |
| ERC-8570 Leaf ranges | Signer-kind partition and imported/local used-leaf prohibition |
| EIP-8559 Security Considerations | Stopped import/export and export handoff lock, tested in reference lifecycle unit tests |

Case `spec_refs` values are human-readable traceability labels, not another normative ruleset.

## Encodings: explicit requirements versus compatibility choices

- All generated public keys have 40 bytes. They are **identifiers**, not generated leanXMSS keypairs.
- The EIP's public-key example has a different length. No public-key byte length is imposed by the semantic validator until the interchange specification settles this. A production integration should still enforce its actual key type.
- Public keys, genesis roots, and supplied signing roots use nonempty byte-aligned `0x` hex. Hex digits are case-insensitive identities. Genesis and signing roots have 32 bytes.
- Leaves use decimal strings bounded by `2**32-1`. Slots and epochs use the underlying consensus uint64 range.
- Decimal parser accepts ASCII digits only, with leading zeros allowed. The EIP does not explicitly settle canonical decimal spelling. Generated core cases **do not require acceptance of leading-zero spellings**; that behavior is only a local unit-test choice.
- Unknown JSON properties are accepted in interchange documents, as in the upstream schema. They are not interpreted as signing history.
- Duplicate JSON object members and non-finite numeric tokens are rejected by the local JSON loader. This is a safe parser policy, not an assertion that the EIP independently specifies a duplicate-member recovery algorithm.
- No universal v5 support is required: the reference importer is explicitly **v6-only** and rejects v5. Testing a v5-only client's refusal of v6 belongs in that client's runner; this project does not implement a BLS/v5 signer.

The malformed-encoding fixture expectations reflect the listed wire-type interpretation; they are not claims that the bare upstream schema alone rejects those files.

## State model and strategy expectations

Every test starts with one empty protection database and explicitly imports its synthetic keys. Steps preserve state. Each successful signing consumes its leaf for **all** message kinds and adds the corresponding slashing history.

The reference model rejects unknown, never-imported keys. That is a local registration policy; no public conformance case requires a particular unknown-key response.

A rejected request does not consume a leaf in the reference implementation. Actual signers may burn reserved leaves on failures. Fixtures do not require a rejected request's leaf to remain available.

### Complete

Keep detailed history. Enforce all conflicts before considering repeat-root exceptions. A repeat requires matching slot or source/target **and** a known matching root; absence is distinct from the known all-zero root.

For each public key, aggregate all its duplicate entries in an import **before** calculating that import's minimum slot/source/target. Advance retained lower bounds monotonically:

```text
block_floor  = max(previous_block_floor,  minimum_slot_in_this_import)
source_floor = max(previous_source_floor, minimum_source_in_this_import)
target_floor = max(previous_target_floor, minimum_target_in_this_import)
```

An empty corresponding history contributes no new bound. The source bound has no repeat exception. Signing-history bounds established locally are retained as well.

**Review point:** the EIP-3076 complete-database guidance warns about gaps between imports, but the upstream v5 suite's `multiple_interchanges_single_validator_single_message_gap` fixture allows some such gaps in its complete expectations. This suite follows the monotone per-import protection interpretation instead; `sequential_block_import_floor` makes that choice visible. It does **not** claim byte-for-byte compatibility with every upstream complete-strategy fixture. Maintainers should resolve this before upstream adoption.

### Minimal

Use independently maximum block slot, attestation source, and attestation target, without regressing on stale imports. Do not retain repeat availability. The Python oracle retains records for transparency rather than providing a space-optimized storage implementation.

Maximum source and maximum target can come from different attestations. Never attach one original signing root to a fabricated combined record.

### Liveness versus safety

`should_succeed` and `should_succeed_complete` select the suite's **specific minimal/complete test strategies**, not a claim that every refusal of an otherwise safe signature violates the EIP. An implementation with a different conservative policy must declare/map that policy rather than silently calling every safe refusal a conformance failure.

Minimal loses repeat availability; complete retains it where lower bounds permit it. An implementation returning a cached signature has not necessarily performed a new signing operation. Adapters must test the actual authorization/reservation path, not equate cached-signature retrieval with prohibited leaf reuse.

## Slashable imported histories

Following the existing v5 runner convention:

- Invalid interchange: require rejection and terminate the case. No rollback/atomicity rule is inferred.
- Valid, non-slashable interchange: require successful full import.
- Valid interchange marked `contains_slashable_data: true`: allow complete protected import, or rejection/partial import. The latter terminates the **whole case**, including all future steps, and reports a conditional skip.

The reference implementation imports slashable histories and conservatively enforces all their records. Its atomic import behavior is an implementation choice, not a normative transaction requirement.

`source_epoch > target_epoch` is preserved on import: the schema/conditions do not prohibit it. Fixtures do not demand acceptance of a newly requested inverted-epoch attestation; consensus-validity policy is outside the interchange oracle.

## Export and operational requirements

The reference exporter:

- requires a stopped signer;
- exports exact normalized leaf unions;
- deliberately **minifies** message histories to maximum slot/source/target, omitting roots;
- locks exported keys against further signing until another history import.

This conservative export preserves safety but loses detailed repeat/gap availability. It does not claim to implement a complete-history export. Lifecycle unit tests check protection after export/reimport; portable fixtures currently exercise imports and signing decisions only.

A file cannot prove that it came from the other client or contains its latest history. Reimporting one's own stale file is **not** safe operational recovery merely because the model can parse it. Authenticity, storage, backup freshness, crash consistency, concurrent reservations, and distributed ownership require separate engineering/integration tests.

## ERC-8570 scope

Partition constraints are opt-in. EIP-8559 alone does not reserve the entire occasional zone against duty messages.

The recommended `occasional_leaf` allocator is implemented with standard-library SHA-256 and interval search, and functionally tested, including wraparound and exhaustion. It is not a new cryptographic implementation. Choosing this algorithm is a **SHOULD** in the retrieved draft, not an unconditional MUST. The public profiles test partition/history behavior, not mandatory use of that recommendation.

The suite does not generate signatures, test smallest-randomizer compliance, validate PoPs, or demonstrate that concurrent signers own disjoint future leaf ranges.
