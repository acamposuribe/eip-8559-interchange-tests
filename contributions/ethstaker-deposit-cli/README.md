# Proposed upstream contribution: validate protection records before PoP reservation

**Status: reported in [upstream issue #844](https://github.com/ethstaker/ethstaker-deposit-cli/issues/844); no pull request, acceptance, or merge is claimed.**

[Submitted issue text](ISSUE.md).

Target: `ethstaker/ethstaker-deposit-cli` at `3f8ac0156576b7c19df0183b53991e532c9baea1`.

## Proposed PR summary

`use_pop_leaf` currently accepts and preserves some records that are invalid under the EIP-8559 schema/range rules. Six focused cases reserve a leaf and rewrite the malformed document:

- Missing `signed_blocks` or `signed_attestations`.
- JSON-number rather than string range endpoints.
- Negative, inverted, or above-uint32 ranges.

The patch validates matching-key records before clipping ranges or reserving a leaf. It requires the three mandatory history arrays, endpoint string types, and `0 <= first <= last < 2**32`, using the existing `ValidationError` error path.

It **does not** replace the allocator, change locking/writing, remove valid higher-zone history, impose canonical decimal spelling, or claim to implement a complete interchange validator. It preserves current compatibility behavior for the separately reported interpretation-sensitive cases.

This is one validation/output-conformance hardening issue, not six vulnerabilities. No signature generation, leaf-reuse exploit, or slashing bypass is demonstrated. Although the documents are unambiguously invalid, the draft does not contain a universal explicit MUST-reject-malformed requirement; fail-closed rejection is the proposed behavior.

## Patch

[`validation.patch`](validation.patch) changes only:

- `ethstaker_deposit/signing_protection.py`: matching-record validation.
- `tests/test_signing_protection.py`: six parameterized regressions.

The regressions use synthetic identities and a controlled candidate draw; they never generate keys or signatures. The original implementation fails all six added cases. With the patch, all **18 tests in that module pass** (12 existing + 6 new). The entire deposit CLI test suite was **not** run.

## Reproduce locally

From this conformance-suite checkout, with the original upstream checkout already at the pinned revision:

```sh
uv sync --locked --extra dev --extra integration

# Confirm clean applicability without modifying the independent baseline checkout.
git -C .external/ethstaker-deposit-cli apply --check "$PWD/contributions/ethstaker-deposit-cli/validation.patch"

# Choose an unused review path; keep the independently tested original untouched.
git -C .external/ethstaker-deposit-cli worktree add --detach ../ethstaker-deposit-cli-review 3f8ac0156576b7c19df0183b53991e532c9baea1
git -C .external/ethstaker-deposit-cli-review apply "$PWD/contributions/ethstaker-deposit-cli/validation.patch"

PYTHONPATH="$PWD/.external/ethstaker-deposit-cli-review" \
  uv run --locked --extra dev --extra integration pytest --noconftest \
  -c pyproject.toml .external/ethstaker-deposit-cli-review/tests/test_signing_protection.py -q
```

Expected final result: **18 passed**. The baseline-integration driver intentionally refuses a modified checkout, so don't point it at this patched worktree and describe its results as unmodified upstream behavior.

To see the six regressions fail against the original implementation, run only the new tests from the patched test file while explicitly importing the original package:

```sh
PYTHONPATH="$PWD/.external/ethstaker-deposit-cli" \
  uv run --locked --extra dev --extra integration pytest --noconftest --import-mode=importlib \
  -c pyproject.toml .external/ethstaker-deposit-cli-review/tests/test_signing_protection.py \
  -k malformed_key_entries -q
```

The six failures are expected evidence of the missing checks, not a successful test run.

## Evidence and limits

- [Independent integration report and methodology](../../docs/ETHSTAKER_INTEGRATION.md).
- [Recorded observations](../../reports/ethstaker-deposit-cli/3f8ac0156576b7c19df0183b53991e532c9baea1.json).
- This patch is a proposed targeted improvement, not proof of complete EIP-8559 compliance or maintainer agreement.
- The public validation-hardening report is [issue #844](https://github.com/ethstaker/ethstaker-deposit-cli/issues/844). Follow upstream's `SECURITY.md` if a maintainer determines that further findings should be handled privately.
