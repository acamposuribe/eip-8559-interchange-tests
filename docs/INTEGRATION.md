# Running the fixtures against a client

## Two integration routes

1. **Native runner:** parse `tests/generated/**/*.json` in your client's language. Read the protocol below and validate the harness shape with `schema/test-case.schema.json`.
2. **Python adapter:** expose a factory and let this runner perform the same protocol:

```sh
uv run eip8559 validate --adapter your_package:make_adapter --profile eip8559
uv run eip8559 validate --adapter your_package:make_adapter --strategy complete --json
```

Adapters are trusted executable Python code selected by the operator. They are **never** imported from fixture fields. A native CLI wrapper, Python bindings, or a test-only API can sit behind the adapter.

See [the runnable adapter example](../examples/reference_adapter.py):

```sh
uv run python -m eip8559 validate --adapter examples.reference_adapter:make_adapter
```

That example wraps the same reference model; it proves wiring only, **not an independent implementation**.

## Factory and interface

```python
def make_adapter(chain_root: str, strategy: str, profile: str):
    # Return a NEW empty isolated database/signer, initially stopped.
    ...
```

The object supplies:

| Method | Contract |
| --- | --- |
| `stop() -> None` | Stop new signing and wait for in-flight work to finish. Idempotent. |
| `start() -> None` | Enable signing operations. |
| `import_interchange(document) -> str` | Exactly `"accepted"`, `"rejected"`, or `"partial"`; only `"accepted"` means a full protected import. |
| `attempt(kind, request) -> bool` | Exactly a Python boolean; authorize/reserve/sign and commit successful history before returning. |
| `close() -> None` (optional) | Release subprocesses, connections, or temporary resources. Called during cleanup even if stopping fails. |

Request kinds are `"block"`, `"attestation"`, and `"message"`. All have `pubkey` and `leaf_index` decimal string. Blocks add `slot`, `signing_root`; attestations add `source_epoch`, `target_epoch`, `signing_root`. Expected-result fields are stripped before calling `attempt`. Inputs are copied so adapter mutations cannot change the fixture or the other strategy's run.

The adapter must provision/register the fixture's synthetic public-key identities for the database-under-test. **Do not needlessly implement real signing**: call the production protection database's authorization/reservation APIs when possible. If the signer chooses leaves internally, expose a controlled test seam, or test the same protection decision through its reservation API. Never ship a production endpoint allowing arbitrary callers to override leaf allocation.

The `message` operation tests leaf protection for builder bids/other messages, without assigning block/attestation slashing rules. It is not a complete builder-bid, registration, or voluntary-exit API.

The factory receives a profile and strategy. Select only modes your integration actually implements; don't pretend to support a complete database by ignoring its expectations.

## Step-by-step protocol

For each case and selected strategy:

1. Create a fresh empty database with the top-level `genesis_validators_root`.
2. For each step, stop the signer and import `interchange`.
3. Interpret outcomes:
   - `should_succeed: false`: require `"rejected"`, then terminate the case. No subsequent state or rollback assertion.
   - `should_succeed: true, contains_slashable_data: false`: require `"accepted"`.
   - `should_succeed: true, contains_slashable_data: true`: either accept and execute all checks, or reject/partially import and conditionally skip **the remaining entire case**.
4. After an accepted import, start the signer.
5. Attempt all `blocks` **in list order**, then all `attestations`, then all `messages`.
6. Minimal mode uses `should_succeed`. Complete mode uses `should_succeed_complete` when present, otherwise falls back to `should_succeed`.
7. Each accepted operation changes the database immediately. The next operation and the next step must see it. An importer may not reset local leaf/signing history.
8. Stop and clean up on **every exit**. Stop at the first mismatch; continuing would test against a diverged state.

The three arrays impose cross-kind ordering. To test a generic message before a block, put the message in an earlier step.

An adapter exception is a test failure, not an expected rejection or a conditional skip. Translate documented importer rejection into `"rejected"` explicitly.

## Fixture meaning

- `format_version: "1"` versions **this test harness**, not the interchange.
- `profile` selects baseline EIP-8559 versus an ERC-8570 signer kind.
- `description` and `spec_refs` explain the case.
- A step embeds an actual interchange document, sometimes intentionally malformed.
- `should_succeed/` and `should_fail/` directory names classify imports, not individual signing attempts.
- All fixture public keys are synthetic 40-byte identifiers. Roots are opaque 32-byte test values, not actual signed protocol objects.
- No network, private key, or real validator should be used.

## Coverage reports and CI

`--json` writes machine-readable summary/results, including per-case assertion counts and failures. Conditional skips are separate from passed runs; don't treat many skipped imports as signing-path coverage.

Run integrity checks before executing a vendored release:

```sh
uv run eip8559 check-sources
uv run eip8559 generate --check
uv run eip8559 validate --adapter your_package:make_adapter --json
```

A packaged Python install can validate explicit case directories using its bundled schemas. Generating/checking source snapshots with default paths requires a source checkout. `generate --output PATH` also works explicitly.

## Additional integration tests still needed

The portable fixtures don't exercise these production behaviors:

- Import/export only after the actual signing process is stopped.
- Crash/restart after reserving a leaf, including possible signature production.
- Atomic persistence across slashing history and consumed/reserved leaves.
- Stale backups, migration ownership, concurrent signers, and authenticated file transport.
- Export completeness and independent cross-client round trips.
- Actual public-key encoding, signature validity, fork domains, deterministic signing, and randomizer requirements.

The reference lifecycle unit tests are executable examples, not certification of an external client's lifecycle.
