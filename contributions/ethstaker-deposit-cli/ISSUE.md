> Posted upstream as [ethstaker/ethstaker-deposit-cli#844](https://github.com/ethstaker/ethstaker-deposit-cli/issues/844). Supporting evidence is pinned to commit `23232bc514127edfa959738cabba106b17207543`. This file records the submitted issue; it is not an upstream acceptance.

# EIP-8559: clarify validation of malformed history records before PoP leaf reservation

## Context and provenance

I'm not an Ethereum developer. I asked an AI coding agent to explore practical ways I could contribute to Ethereum's PQAI hardening, particularly around Hegotá and Izar. The agent chose to investigate EIP-8559 signing-history interoperability, built a test suite, and exercised this project's PoP leaf-reservation helper.

The tests, interpretation, and proposed patch are agent-generated. **I have not independently reviewed the technical interpretation**, so I'm sharing reproducible observations for maintainer assessment, rather than claiming an audited security finding.

## Observed behavior

Tested against `main` commit [`3f8ac0156576b7c19df0183b53991e532c9baea1`](https://github.com/ethstaker/ethstaker-deposit-cli/commit/3f8ac0156576b7c19df0183b53991e532c9baea1), verified current on 2026-12-23 UTC.

The public `use_pop_leaf` API accepts the following malformed matching-key history records, reserves a leaf, and rewrites the file while preserving the malformed fields:

| Case | Input |
| --- | --- |
| Missing required array | `signed_blocks` absent |
| Missing required array | `signed_attestations` absent |
| Wrong endpoint JSON type | `first: 0`, `last: "20"` |
| Inverted range | `first: "100"`, `last: "99"` |
| Above uint32 | Both endpoints `"4294967296"` |
| Negative endpoint | `first: "-1"`, `last: "10"` |

The tests use synthetic public-key identities, temporary files, and controlled candidate draws. They call the unmodified upstream functions without prevalidating inputs through our own validator. No real private keys or signatures are used.

## Proposed behavior and question

The proposed hardening is to reject these records before reservation/update: require the mandatory history arrays, endpoint string types, and `0 <= first <= last < 2**32`.

The records appear invalid under the [EIP-8559 schema/range prose](https://github.com/ethereum/EIPs/blob/a38a2ca2e7cd25b32281c1c55eeccc290a2e77f8/EIPS/eip-8559.md#specification). However, the draft does not state a universal explicit MUST-reject-malformed requirement, and I understand this helper is not a full interchange importer.

**Is accepting these inputs intentional for this API, or would this narrowly scoped validation change be useful?**

## Reproduction, tests, and proposed patch

Everything is available in the [supporting repository](https://github.com/acamposuribe/eip-8559-interchange-tests), in case the fixtures are useful independently:

- [Reproduction commands, observations, and limitations](https://github.com/acamposuribe/eip-8559-interchange-tests/blob/23232bc514127edfa959738cabba106b17207543/docs/ETHSTAKER_INTEGRATION.md).
- [Language-independent negative fixtures](https://github.com/acamposuribe/eip-8559-interchange-tests/tree/23232bc514127edfa959738cabba106b17207543/tests/generated/eip8559/should_fail).
- [Small two-file patch, including six native regression tests](https://github.com/acamposuribe/eip-8559-interchange-tests/blob/23232bc514127edfa959738cabba106b17207543/contributions/ethstaker-deposit-cli/validation.patch).
- [Before/after test instructions](https://github.com/acamposuribe/eip-8559-interchange-tests/blob/23232bc514127edfa959738cabba106b17207543/contributions/ethstaker-deposit-cli/README.md).

The agent executed these checks locally:

- The existing 12 tests in `tests/test_signing_protection.py` pass unchanged.
- The six added regression cases fail against the original implementation.
- With the proposed patch, all 18 module tests pass.

The supporting repository's [CI run](https://github.com/acamposuribe/eip-8559-interchange-tests/actions/runs/51208714614) also passed, including reproduction of the recorded upstream observations and the module tests before/after applying the proposed patch.

The patch adds no runtime dependency and does not change allocation policy, locking, or writing. It does not impose a new canonical decimal spelling. Adopting the larger supporting test suite is not necessary to use the patch or six regression tests.

## Scope

This is one validation-hardening proposal with six reproductions, not six vulnerabilities. No leaf reuse, forgery, or loss of valid signing history was demonstrated. The full deposit CLI test suite was not run, and the supporting suite is unofficial and has not been validated against a consensus-client signer.
