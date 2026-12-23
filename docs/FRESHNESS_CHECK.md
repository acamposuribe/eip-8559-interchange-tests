# Freshness verification — 2026-12-23 UTC

This is a **dated observation**, not a promise to follow every future draft change.

## Specifications

We queried the authoritative repositories for the latest file revisions or open pull-request head, then fetched the files at those immutable commits. Every source matched its local snapshot **byte-for-byte**.

| Source | Current authoritative revision checked | Result |
| --- | --- | --- |
| EIP-8559 | [`a38a2ca2e7cd25b32281c1c55eeccc290a2e77f8`](https://github.com/ethereum/EIPs/commit/a38a2ca2e7cd25b32281c1c55eeccc290a2e77f8), latest file change 2026-12-16 | Exact match; Draft |
| EIP-3076 | [`bd168d370b1298c123fe7442f8563075b4160cea`](https://github.com/ethereum/EIPs/commit/bd168d370b1298c123fe7442f8563075b4160cea), latest file change 2023-07-10 | Exact match; Last Call |
| ERC-8570 | [`25b16f9bc0899dd110798436a13f47fa4595a560`](https://github.com/nalepae/ERCs/commit/25b16f9bc0899dd110798436a13f47fa4595a560), current head of [ERCs PR #2401](https://github.com/ethereum/ERCs/pull/2401) | Exact match; PR open, not merged |

The manifest in `sources/manifest.json` now records the verified revisions and immutable raw URLs alongside the original retrieval references and content digests. The specification files themselves were not changed.

This confirms the versions this suite relies on are current at this check. It does **not** establish that the draft interpretations are final, that every related Ethereum proposal was reviewed, or that any protocol activation date is decided.

## Independently tested implementation

GitHub's current `main` commit for `ethstaker/ethstaker-deposit-cli` was:

[`3f8ac0156576b7c19df0183b53991e532c9baea1`](https://github.com/ethstaker/ethstaker-deposit-cli/commit/3f8ac0156576b7c19df0183b53991e532c9baea1), dated 2026-12-19.

That is the exact revision tested. The remote `signing_protection.py` at this commit also matched the unmodified local target byte-for-byte. The latest commit touching that module was [`a9f70c9d20f1eebbd48712703ce17a0d7c5f56e6`](https://github.com/ethstaker/ethstaker-deposit-cli/commit/a9f70c9d20f1eebbd48712703ce17a0d7c5f56e6), also dated 2026-12-19.

### Development code versus releases

The latest stable release was [v1.4.0](https://github.com/ethstaker/ethstaker-deposit-cli/releases/tag/v1.4.0), published 2026-12-18, targeting `f5bb1faf8a72f2aaedca806c3b46ffaa8162eb0e`.

The tested `ethstaker_deposit/signing_protection.py` path is absent at that stable-release commit. Its release notes say the *next* release adds post-quantum generation and registration. Therefore:

- The finding reproduces on current **development/main** code.
- It must **not** be presented as demonstrated in the latest stable release.
- Prereleases and installed package/binary distributions were not assessed.
- This is a useful opportunity for hardening before release, not evidence that current Ethereum mainnet validators are affected.

## Communication check

The current [`SECURITY.md`](https://github.com/ethstaker/ethstaker-deposit-cli/blob/main/SECURITY.md) enables private GitHub vulnerability reporting.

A narrow public-issue search for `"signing protection" validation` found PR #818, not a separately titled report of these six cases. This is **not** an exhaustive duplicate check and cannot reveal private reports or maintainers' existing plans.

At the time of this freshness check nothing had been submitted. Subsequently, [upstream issue #844](https://github.com/ethstaker/ethstaker-deposit-cli/issues/844) was opened with the AI-assisted provenance, exact revision, six reproductions, and two-file patch. It describes a validation-hardening proposal, not a demonstrated exploit or an assigned security severity.

## Primary queries used

- [Latest EIP-8559 file commit](https://api.github.com/repos/ethereum/EIPs/commits?path=EIPS/eip-8559.md&per_page=1)
- [Latest EIP-3076 file commit](https://api.github.com/repos/ethereum/EIPs/commits?path=EIPS/eip-3076.md&per_page=1)
- [ERC-8570 pull-request state/head](https://api.github.com/repos/ethereum/ERCs/pulls/2401)
- [EthStaker main commit](https://api.github.com/repos/ethstaker/ethstaker-deposit-cli/commits/main)
- [Latest stable release](https://api.github.com/repos/ethstaker/ethstaker-deposit-cli/releases/latest)

These API endpoints can change. The immutable revision links and local content pins above preserve what was actually checked.
