# Contributing

This is an unofficial draft-aligned proposal. Useful first contributions are an **independent client adapter**, spec-review corrections, and cross-client export/import integration tests.

## Local workflow

```sh
uv sync --locked --extra dev
uv run ruff format .
uv run ruff check .
uv run eip8559 generate
make check
```

Change `src/eip8559/vectors.py`, not generated JSON. Every case needs a clear rule reference and a manually reasoned expectation for each applicable strategy. Add a regression test for every bug fixed.

- Do not use the oracle to generate its own expected answers.
- Do not expand inclusive leaf intervals into individual leaves.
- Keep optional ERC-8570 allocation policy out of baseline EIP-8559.
- Preserve unknown-versus-known roots and state across steps.
- Treat allowed slashable-history rejection as conditional skip, never full signing coverage.
- Document conservative policy/liveness assumptions and unresolved draft wording.
- Do not add a cryptographic implementation or real key material to fixtures.
- Do not introduce stricter normative schema rules without upstream agreement.

Source-update procedure and provenance limitations: [docs/SOURCES.md](docs/SOURCES.md).
Runner contract and production integration gaps: [docs/INTEGRATION.md](docs/INTEGRATION.md).
Interpretation decisions: [docs/SPEC_DECISIONS.md](docs/SPEC_DECISIONS.md).

## Before an upstream PR

Run the suite against at least one independently implemented client/database if possible. Clearly distinguish source review, oracle self-consistency, and real implementation results. Resolve the sequential-import watermark interpretation and public-key encoding with maintainers; don't present local policy as settled consensus.

Python/source files, fixtures, and documentation in this project are CC0-1.0; preserve attribution in vendored specification snapshots.
