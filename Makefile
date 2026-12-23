.PHONY: setup generate check-generated validate test lint check-sources check integration-ethstaker integration-ethstaker-baseline

ETHSTAKER_CHECKOUT ?= .external/ethstaker-deposit-cli
ETHSTAKER_BASELINE = reports/ethstaker-deposit-cli/3f8ac0156576b7c19df0183b53991e532c9baea1.json

setup:
	uv sync --extra dev --locked

generate:
	uv run --locked eip8559 generate

check-generated:
	uv run --locked eip8559 generate --check

validate:
	uv run --locked eip8559 validate

test:
	uv run --locked pytest

lint:
	uv run --locked ruff check .
	uv run --locked ruff format --check .

check-sources:
	uv run --locked eip8559 check-sources

check: lint check-generated validate check-sources test

# Expected to return 1 while the pinned target has documented validation failures.
integration-ethstaker:
	uv run --locked --extra integration python -m eip8559.integrations.ethstaker --checkout "$(ETHSTAKER_CHECKOUT)"

# Reproduction of recorded findings, explicitly NOT a target-conformance pass.
integration-ethstaker-baseline:
	uv run --locked --extra integration python -m eip8559.integrations.ethstaker --checkout "$(ETHSTAKER_CHECKOUT)" --baseline "$(ETHSTAKER_BASELINE)"
