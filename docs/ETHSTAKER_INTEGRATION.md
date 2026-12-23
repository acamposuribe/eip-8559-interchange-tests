# Independent implementation integration: EthStaker deposit CLI

## What was actually exercised

Repository: [ethstaker/ethstaker-deposit-cli](https://github.com/ethstaker/ethstaker-deposit-cli)

Revision: [`3f8ac0156576b7c19df0183b53991e532c9baea1`](https://github.com/ethstaker/ethstaker-deposit-cli/tree/3f8ac0156576b7c19df0183b53991e532c9baea1)

Public APIs: `create_signing_protection` and `use_pop_leaf` in [`ethstaker_deposit/signing_protection.py`](https://github.com/ethstaker/ethstaker-deposit-cli/blob/3f8ac0156576b7c19df0183b53991e532c9baea1/ethstaker_deposit/signing_protection.py).

This is a **real, independently maintained key-management implementation**, not another copy of our oracle. Its PoP reservation API reads existing protection history, chooses an unused occasional leaf, records that reservation, and writes the file before returning.

It is **not** a validator-client signer or a full interchange/slashing-protection importer. The bounded public-source search found no suitable v6 validator-client importer; that is a search result, not proof none exists.

A [2026-12-23 freshness check](FRESHNESS_CHECK.md) confirmed this is still the latest default-branch revision. The tested module is absent at the latest stable release, v1.4.0: this is **development/pre-release hardening**, not a demonstrated issue in that released version or on Ethereum mainnet.

We call unmodified upstream code from a clean checkout. The integration checks the revision and hashes of every imported upstream source file. There are no fake dependency modules, replaced validators, real private keys, real signatures, node, or network in the test run. Only `secrets.randbelow` is temporarily given a finite candidate sequence, matching the test seam upstream itself uses. This tests allocation decisions, **not randomness quality**.

## Observed results

The deterministic [full report](../reports/ethstaker-deposit-cli/3f8ac0156576b7c19df0183b53991e532c9baea1.json) records:

| Outcome | Checks |
| --- | ---: |
| Matched the expected behavior | 39 |
| Clear malformed-record validation differences | 6 |
| Interpretation/scope-sensitive differences, kept separate | 8 |
| Total | 53 |

Thirty-six existing negative fixtures are passed directly to the real reservation API, without our validator filtering them first. Ten existing leaf-history fixtures drive allocation boundary cases; seven additional checks cover export, persistence, isolation, exhaustion, and one-way handoff to our reference consumer.

The upstream module's **12 unmodified tests also pass** locally, including its multi-process reservation test. The additional fixtures therefore identify coverage not present in that upstream test file; they do not imply its existing tests are defective.

### One finding, six reproductions

**PoP reservation accepts and preserves malformed EIP-8559 protection records.**

| Existing fixture | Invalid input |
| --- | --- |
| `missing_signed_blocks` | Required array is absent |
| `missing_signed_attestations` | Required array is absent |
| `leaf_json_number` | Endpoint is a JSON number rather than a string |
| `inverted_leaf_range` | `first = 100`, `last = 99` |
| `first_out_of_bounds_high` | Both endpoints are `4294967296` |
| `leaf_negative` | `first = "-1"` |

At the tested revision, all six reach reservation, return leaf `1048575` under the controlled test draw, and rewrite the file while retaining the malformed fields.

The parser checks version, matching root/key, and integer-convertibility, but does not check all required arrays, endpoint JSON types, bounds, or ordering before clipping ranges to its own region. The production PoP path calls this helper with the adjacent history file; it does not first run a full independent protection-file validator.

**Claim boundary:** these are six examples of **one validation/output-conformance hardening issue**, not six security vulnerabilities. Invalidity follows directly from the draft's schema and range prose. The draft does not state a universal explicit “MUST reject every malformed document”; refusal is this suite's fail-closed expectation. No leaf reuse, forgery, lost valid history, or slashing bypass was demonstrated.

The remaining eight differences concern lexical spelling or validation of preserved block/attestation payloads outside this helper's purpose. They are reported separately and are **not included in the finding**. Random occasional allocation is not called a violation: the newer deterministic recommendation is a SHOULD, and this target snapshot predates that wording.

## Reproduce from a fresh checkout

```sh
uv sync --locked --extra dev --extra integration
mkdir -p .external
git clone https://github.com/ethstaker/ethstaker-deposit-cli.git .external/ethstaker-deposit-cli
git -C .external/ethstaker-deposit-cli checkout --detach 3f8ac0156576b7c19df0183b53991e532c9baea1

uv run --locked --extra integration python -m eip8559.integrations.ethstaker \
  --checkout .external/ethstaker-deposit-cli
```

The last command deliberately returns **1** because the pinned target has six failed checks. Setup errors return 2. Add `--json` for the full machine-readable result or `--output PATH` to save a report.

Compare with the recorded observations:

```sh
make integration-ethstaker-baseline
```

That command returns 0 only when the observations match the checked-in report. It prints **“not a conformance pass.”** A green baseline-reproduction CI job must not be presented as a conformant upstream implementation.

Run upstream's existing tests without installing its unrelated key-generation/signature stack:

```sh
PYTHONPATH="$PWD/.external/ethstaker-deposit-cli" \
  uv run --locked --extra dev --extra integration pytest --noconftest \
  -c pyproject.toml .external/ethstaker-deposit-cli/tests/test_signing_protection.py -q
```

The integration extra installs `eth-utils` because upstream's settings module imports it. No upstream functions or dependency objects are stubbed.

## Contribution prepared

[`contributions/ethstaker-deposit-cli/validation.patch`](../contributions/ethstaker-deposit-cli/validation.patch) contains a minimal validation fix and six regression tests. It retains existing allocation, locking, valid cross-zone ranges, and history preservation, and does not invent a canonical decimal spelling.

See the [local contribution note](../contributions/ethstaker-deposit-cli/README.md) for before/after commands and limits. The proposal is reported in [upstream issue #844](https://github.com/ethstaker/ethstaker-deposit-cli/issues/844); no pull request, acceptance, or merge is claimed.

## Still unproven

- No actual consensus client has consumed this suite.
- One-way handoff is an independent producer feeding **our** consumer, not two independent clients.
- Actual signing, domains, deterministic randomizers, crash durability, and deployment behavior are outside these tests.
- This module-specific driver cannot stand in for the general `--adapter` signer contract.

This integration demonstrates concrete test utility for a real Ethereum tool. It does not establish broad ecosystem adoption or complete signer interoperability.
