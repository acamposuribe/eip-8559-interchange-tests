# EIP-8559 interchange conformance tests

An **unofficial, draft-aligned** test suite for version `"6"` leanXMSS signing-protection interchange. It tests import decisions, used-leaf history, and inherited EIP-3076 slashing protection. Separate profiles cover ERC-8570 signer-kind boundaries.

**84 deterministic JSON cases**, a Python reference model, a pluggable client runner, standalone interchange validation, property tests, and CI. Core checks need no real keys, signatures, node, or network after dependencies are installed. An opt-in integration also exercises a pinned, independently maintained key-management implementation.

> This is a contribution-ready starting point, not Ethereum Foundation endorsement, a production signer, or evidence that any Ethereum client passes. Expected outcomes are hand-specified; the reference model passing them establishes internal consistency, not independent conformance. See [decisions and limitations](docs/SPEC_DECISIONS.md).

## Purpose, provenance, and review status

This project was initiated by a non-Ethereum developer looking for practical ways to contribute to **Ethereum PQAI hardening, particularly Hegotá/Izar tooling**. An AI coding agent selected this approach, authored the implementation, fixtures, and proposed upstream patch, and executed the documented tests.

The technical interpretations and patch have **not received independent human expert or upstream-maintainer review**. Reproducible observations are offered for assessment, not as an audited security finding. This repository is unofficial; no client-team adoption or Ethereum Foundation endorsement is claimed.

## Run locally

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --locked --extra dev
make check
```

Without uv:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
python -m eip8559 generate --check
python -m eip8559 check-sources
python -m eip8559 validate
python -m pytest
```

The pip route uses the bounded requirements in `pyproject.toml`; uv additionally honors exact versions in `uv.lock`.

### Useful commands

```sh
# Regenerate checked-in vectors and their SHA-256 manifest
uv run eip8559 generate
uv run eip8559 generate --check

# Execute both minimal and complete reference strategies
uv run eip8559 validate
uv run eip8559 validate --profile eip8559 --strategy complete
uv run eip8559 validate tests/generated/erc8570-duty --json

# Execute against your own database/signer adapter
uv run eip8559 validate --adapter your_package:make_adapter --profile eip8559

# Check an actual interchange document, not a harness fixture
uv run eip8559 validate-interchange history.json --genesis-root 0x1111111111111111111111111111111111111111111111111111111111111111

# Original-brief-compatible script entrypoints (after installation)
uv run python scripts/generate_tests.py --check
uv run python scripts/validate_vectors.py
```

Exit codes: `0` successful checks, `1` validation/assertion/drift failures, `2` usage/input errors. `validate --json` distinguishes passed, failed, and conditionally skipped strategy runs. An allowed slashable-history rejection is **skipped**, not reported as full coverage.

## Profiles

| Profile | Scope |
| --- | --- |
| `eip8559` | v6 imports, inclusive uint32 ranges, duplicate-key unions, persistent history, and all five EIP-3076 conditions |
| `erc8570-duty` | A duty signer may sign only at `1048576..4294967295`, and never at a used leaf |
| `erc8570-occasional` | An occasional signer may sign only at `0..1048575`, and never at a used leaf |

ERC-8570 profiles are opt-in and do **not** make low leaves illegal in the base EIP-8559 profile. The recommended message-derived occasional allocator is unit-tested separately; these profiles do not certify deterministic signature generation or its randomizer requirements.

## Layout

```text
schema/                  Verbatim upstream v6 schema + strict local harness schema
sources/                 SHA-256-pinned specification snapshots and provenance
src/eip8559/             Validator, interval operations, reference model, runner, CLI
scripts/                 Convenience entrypoints
examples/                Minimal adapter example
reports/                 Recorded independent-implementation observations
contributions/           Proposed upstream patch and regression tests
tests/generated/         Language-independent JSON fixtures and manifest
tests/unit/              Unit, regression, CLI, and property tests
docs/                    Runner contract, interpretation choices, contribution guide
.github/workflows/       Core tests + pinned upstream observation reproduction
```

`tests/generated/manifest.json` lists every case, profile, source-rule reference, and file digest. Case directories describe **import** outcomes; a successful-import case can contain signing requests that must be refused.

## What the suite covers

- Missing fields, wrong version/chain, malformed encodings, inverted/out-of-bounds intervals.
- Inclusive endpoints, the entire uint32 space, overlapping/unsorted/adjacent ranges, real gaps, and duplicate public-key entries.
- Leaf reuse versus safe blocks, fresh leaves versus slashable messages, known/unknown signing roots, both surround directions, and strategy-specific safe gaps/repeats.
- Successive and stale imports, preservation of local signing history, cross-message consumption, and multi-key isolation.
- Builder-style generic messages and separate occasional/general signer boundaries.
- Reference-model lifecycle and conservative export/reimport safety, tested separately from portable fixtures.

## Independent implementation results

The real **EthStaker deposit CLI** was tested at a pinned revision: **53 checks, 39 matched expectations, 6 malformed-record validation failures, and 8 separately labeled interpretation differences**. Its 12 existing module tests pass. The six cases represent one validation-hardening finding, not six security vulnerabilities.

The validation-hardening proposal is reported in [EthStaker issue #844](https://github.com/ethstaker/ethstaker-deposit-cli/issues/844), with a minimal patch and regression tests available for review. No upstream acceptance is claimed. This integration exercises history export and PoP leaf reservation—not a full validator signer. [Results, reproduction commands, and limitations](docs/ETHSTAKER_INTEGRATION.md).

## For client developers

Start with [the runner contract](docs/INTEGRATION.md). Consume the JSON directly in your language or provide a trusted Python adapter. The format is inspired by the [existing EIP-3076 suite](https://github.com/eth-clients/slashing-protection-interchange-tests), but adds profiles, leaf indices, and generic messages: an unchanged v5 runner cannot consume it correctly.

The published drafts contain unresolved details. In particular, public-key byte length is not fixed by this suite's semantic validator; fixture keys are synthetic **40-byte** identities. See [spec decisions](docs/SPEC_DECISIONS.md) before treating exact acceptance behavior as normative.

## Boundaries

- An empty imported range list is explicit history; an omitted field is invalid. A file cannot prove that a key is fresh or that history is complete/authentic.
- No production database, cryptographic implementation, live-client integration, crash recovery, concurrency guarantee, or signature verification is provided.
- Import/export while stopped and migration handoff rules need lifecycle integration testing, not just JSON parsing.
- No activation date, client implementation status, or roadmap deadline is assumed.

## Sources and license

[EIP-8559](https://eips.ethereum.org/EIPS/eip-8559), [EIP-3076](https://eips.ethereum.org/EIPS/eip-3076), and [ERC-8570 PR #2401](https://github.com/ethereum/ERCs/pull/2401). Exact local snapshots are pinned in [`sources/manifest.json`](sources/manifest.json); see [source provenance](docs/SOURCES.md). CI does not fetch changing drafts.

CC0-1.0; see [LICENSE](LICENSE). Vendored specifications retain their original author attribution and CC0 notices.
