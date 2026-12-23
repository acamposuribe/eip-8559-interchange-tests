# Source provenance

The verbatim Markdown snapshots in `sources/` were retrieved on **2026-12-22 UTC** (2026-12-23 local time for the original work). Author attribution and original CC0 notices remain in each document.

| Snapshot | Retrieved from | Status in snapshot |
| --- | --- | --- |
| EIP-8559 | [ethereum/EIPs master](https://raw.githubusercontent.com/ethereum/EIPs/master/EIPS/eip-8559.md) | Draft |
| EIP-3076 | [ethereum/EIPs master](https://raw.githubusercontent.com/ethereum/EIPs/master/EIPS/eip-3076.md) | Last Call |
| ERC-8570 | [ethereum/ERCs PR #2401 head](https://raw.githubusercontent.com/ethereum/ERCs/refs/pull/2401/head/ERCS/erc-8570.md) | Draft pull request |

`sources/manifest.json` records fetch URLs, human-facing URLs, upstream refs, status, and exact local SHA-256 digests. On **2026-12-23 UTC**, all three snapshots were independently compared byte-for-byte with the current authoritative source revisions. The manifest now also records those immutable commit IDs and URLs. See [the dated freshness check](FRESHNESS_CHECK.md).

These content/revision pins are not signatures of authenticity, finalization, or automatic tracking of future changes. CI's source-integrity checks remain offline.

The existing [v5 interchange test repository](https://github.com/eth-clients/slashing-protection-interchange-tests) was inspected at `bb7900688eecd287d8723154faac6addb5e63336`. No v5 fixture payloads are copied wholesale. See the documented sequential-import interpretation difference before proposing an upstream merge.

## Offline verification

```sh
uv run eip8559 check-sources
```

This verifies:

1. Vendored specification files against their recorded digests.
2. The public v6 schema against the first JSON block, byte-for-byte with a final newline.
3. Public versus packaged copies of the v6 and harness schemas.

It does not assert that a draft is final, approved, unchanged online, or correctly interpreted.

## Updating snapshots

1. Retrieve the new authoritative source and identify its immutable upstream revision.
2. Review the complete textual/normative diff, including inherited requirements.
3. Update the source file, provenance record, content digest, and—if changed—the **verbatim** extracted v6 schema.
4. Keep `src/eip8559/schemas/` copies identical to `schema/`.
5. Amend semantic checks, hand-authored expected outcomes, and the decision log deliberately. Never compute expectations from the reference oracle.
6. Regenerate artifacts, run `make check`, and have a client/spec maintainer review changed semantics.

Dependencies are locked in `uv.lock`; CI does not retrieve live specifications. Installing dependencies still requires a package cache or network.
