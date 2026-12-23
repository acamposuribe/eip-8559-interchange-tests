"""Runner control flow tested with an independent, observable fake adapter."""

from copy import deepcopy

import pytest

from eip8559.runner import RunResult, run_case

CHAIN = "0x" + "11" * 32
ROOT = "0x" + "22" * 32
KEY = "0xaabb"


def message(expected=True, complete=None, leaf=1):
    value = {"pubkey": KEY, "leaf_index": str(leaf), "should_succeed": expected}
    if complete is not None:
        value["should_succeed_complete"] = complete
    return value


def step(*, should_succeed=True, slashable=False, messages=(), blocks=(), attestations=()):
    return {
        "should_succeed": should_succeed,
        "contains_slashable_data": slashable,
        "interchange": {"intentionally": "opaque to harness schema"},
        "blocks": list(blocks),
        "attestations": list(attestations),
        "messages": list(messages),
    }


def case(*steps):
    return {
        "format_version": "1",
        "name": "runner_unit_case",
        "description": "Independent adapter control-flow test.",
        "spec_refs": ["EIP-8559"],
        "profile": "eip8559",
        "genesis_validators_root": CHAIN,
        "steps": list(steps or (step(),)),
    }


class FakeAdapter:
    def __init__(self, outcomes=("accepted",), answers=(), error_at=None):
        self.outcomes = iter(outcomes)
        self.answers = iter(answers)
        self.error_at = error_at
        self.events = []
        self.last_reason = "fake diagnostic"

    def record(self, name, *args):
        self.events.append((name, *args))
        if self.error_at == name:
            raise RuntimeError(f"failure in {name}")

    def start(self):
        self.record("start")

    def stop(self):
        self.record("stop")

    def import_interchange(self, document):
        self.record("import", document)
        return next(self.outcomes)

    def attempt(self, kind, request):
        self.record("attempt", kind, request)
        return next(self.answers)


def factory_for(adapter, calls):
    def factory(chain_root, strategy, profile, /):
        calls.append((chain_root, strategy, profile))
        return adapter

    return factory


def run_fake(document, *, strategy="complete", outcomes=("accepted",), answers=(), error_at=None):
    adapter = FakeAdapter(outcomes, answers, error_at)
    calls = []
    result = run_case(document, strategy, factory_for(adapter, calls))
    return result, adapter, calls


def event_names(adapter):
    return [event[0] for event in adapter.events]


def test_accepted_import_uses_positional_factory_and_lifecycle_order():
    document = case(step(messages=[message()]))
    result, adapter, calls = run_fake(document, answers=[True])
    assert calls == [(CHAIN, "complete", "eip8559")]
    assert result.passed
    assert not result.skipped
    assert result.failures == []
    assert result.assertions == 2
    assert event_names(adapter) == ["stop", "import", "start", "attempt", "stop"]
    assert adapter.events[1][1] == document["steps"][0]["interchange"]
    assert adapter.events[3][1:] == ("message", {"pubkey": KEY, "leaf_index": "1"})


@pytest.mark.parametrize("outcome", ["accepted", "rejected", "partial"])
@pytest.mark.parametrize("slashable", [False, True])
def test_valid_import_outcome_branches_and_counts(outcome, slashable):
    result, adapter, _ = run_fake(
        case(step(slashable=slashable, messages=[message()]), step()),
        outcomes=[outcome, "accepted"],
        answers=[True],
    )
    if outcome == "accepted":
        assert result.passed
        assert result.assertions == 3
        assert event_names(adapter).count("import") == 2
        assert event_names(adapter).count("attempt") == 1
    else:
        assert not result.passed
        assert result.skipped is slashable
        assert bool(result.failures) is (not slashable)
        assert result.assertions == 1
        assert event_names(adapter) == ["stop", "import", "stop"]


@pytest.mark.parametrize("outcome", ["accepted", "rejected", "partial"])
@pytest.mark.parametrize("slashable", [False, True])
def test_expected_rejection_always_stops_without_requests_or_later_imports(outcome, slashable):
    document = case(
        step(should_succeed=False, slashable=slashable, messages=[message()]),
        step(messages=[message()]),
    )
    result, adapter, _ = run_fake(document, outcomes=[outcome])
    assert result.passed is (outcome == "rejected")
    assert not result.skipped
    assert bool(result.failures) is (outcome != "rejected")
    assert result.assertions == 1
    assert event_names(adapter) == ["stop", "import", "stop"]


@pytest.mark.parametrize("outcome", [None, True, False, 1, "ACCEPTED", "", "unknown"])
def test_unknown_import_outcome_is_failure_not_a_skip_or_boolean_coercion(outcome):
    result, adapter, _ = run_fake(case(step(slashable=True)), outcomes=[outcome])
    assert not result.passed
    assert not result.skipped
    assert any("outcome" in failure for failure in result.failures)
    assert result.assertions == 0
    assert event_names(adapter) == ["stop", "import", "stop"]


@pytest.mark.parametrize("strategy,expected", [("minimal", False), ("complete", True)])
def test_complete_override_and_minimal_default_are_used(strategy, expected):
    document = case(step(messages=[message(False, complete=True)]))
    result, _, _ = run_fake(document, strategy=strategy, answers=[expected])
    assert result.passed
    assert result.assertions == 2


@pytest.mark.parametrize("expected", [False, True])
def test_complete_falls_back_to_required_expectation_when_override_absent(expected):
    result, _, _ = run_fake(case(step(messages=[message(expected)])), answers=[expected])
    assert result.passed


def test_explicit_false_complete_override_is_not_treated_as_missing():
    result, _, _ = run_fake(case(step(messages=[message(True, complete=False)])), answers=[False])
    assert result.passed


@pytest.mark.parametrize("actual,expected", [(1, True), (0, False), ("yes", True), (None, False)])
def test_attempt_results_must_be_actual_bools_not_truthy_or_equal_values(actual, expected):
    result, adapter, _ = run_fake(
        case(step(messages=[message(expected), message()])), answers=[actual, True]
    )
    assert not result.passed
    assert result.assertions == 2
    assert len(result.failures) == 1
    assert "messages/0" in result.failures[0]
    assert "fake diagnostic" in result.failures[0]
    assert event_names(adapter) == ["stop", "import", "start", "attempt", "stop"]


@pytest.mark.parametrize("expected,actual", [(True, False), (False, True)])
def test_divergent_attempt_is_fail_stop_even_with_later_requests_and_imports(expected, actual):
    document = case(step(messages=[message(expected), message(leaf=2)]), step())
    result, adapter, _ = run_fake(
        document, outcomes=["accepted", "accepted"], answers=[actual, True]
    )
    assert not result.passed
    assert not result.skipped
    assert result.assertions == 2
    assert len(result.failures) == 1
    assert event_names(adapter) == ["stop", "import", "start", "attempt", "stop"]


def test_request_order_kinds_and_assertion_counts_across_multiple_steps():
    b = {**message(leaf=1), "slot": "10", "signing_root": ROOT}
    a = {**message(leaf=2), "source_epoch": "5", "target_epoch": "10", "signing_root": ROOT}
    m = message(False, leaf=3)
    document = case(
        step(blocks=[b], attestations=[a], messages=[m]), step(messages=[message(leaf=4)])
    )
    result, adapter, _ = run_fake(
        document, outcomes=["accepted", "accepted"], answers=[True, True, False, True]
    )
    assert result.passed
    assert result.assertions == 6
    assert [event[1] for event in adapter.events if event[0] == "attempt"] == [
        "block",
        "attestation",
        "message",
        "message",
    ]
    assert event_names(adapter) == [
        "stop",
        "import",
        "start",
        "attempt",
        "attempt",
        "attempt",
        "stop",
        "import",
        "start",
        "attempt",
        "stop",
    ]


@pytest.mark.parametrize("error_at", ["stop", "import", "start", "attempt"])
def test_adapter_exceptions_are_reported_without_propagating_or_continuing(error_at):
    result, adapter, _ = run_fake(
        case(step(messages=[message(), message(leaf=2)])), answers=[True, True], error_at=error_at
    )
    assert not result.passed
    assert not result.skipped
    assert len(result.failures) == (2 if error_at == "stop" else 1)
    assert "RuntimeError" in result.failures[0]
    assert error_at in result.failures[0]
    assert adapter.events[-2][0] == error_at
    assert adapter.events[-1][0] == "stop"
    assert result.assertions == (0 if error_at in ("stop", "import") else 1)


def test_factory_exception_is_reported_as_adapter_error():
    def bad_factory(chain_root, strategy, profile, /):
        raise ValueError("factory unavailable")

    result = run_case(case(), "complete", bad_factory)
    assert not result.passed
    assert result.assertions == 0
    assert any(
        "ValueError" in failure and "factory unavailable" in failure for failure in result.failures
    )


@pytest.mark.parametrize(
    "missing",
    [
        "format_version",
        "name",
        "description",
        "spec_refs",
        "profile",
        "genesis_validators_root",
        "steps",
    ],
)
def test_invalid_harness_schema_prevents_factory_creation(missing):
    document = case()
    del document[missing]
    result, adapter, calls = run_fake(document)
    assert not result.passed
    assert result.failures
    assert result.assertions == 0
    assert calls == []
    assert adapter.events == []


@pytest.mark.parametrize(
    "missing",
    [
        "should_succeed",
        "contains_slashable_data",
        "interchange",
        "blocks",
        "attestations",
        "messages",
    ],
)
def test_every_step_requires_explicit_harness_fields(missing):
    document = case()
    del document["steps"][0][missing]
    result, _, calls = run_fake(document)
    assert not result.passed
    assert calls == []


@pytest.mark.parametrize(
    "patch",
    [
        {"format_version": "2"},
        {"spec_refs": []},
        {"steps": []},
        {"profile": "unknown"},
        {"genesis_validators_root": "0x00"},
    ],
)
def test_invalid_harness_values_are_validation_failures(patch):
    document = case()
    document.update(patch)
    result, _, calls = run_fake(document)
    assert not result.passed
    assert result.failures
    assert calls == []


def test_schema_does_not_prevalidate_intentionally_malformed_interchange():
    document = case(step(should_succeed=False))
    document["steps"][0]["interchange"] = None
    result, adapter, _ = run_fake(document, outcomes=["rejected"])
    assert result.passed
    assert adapter.events[1] == ("import", None)


def test_harness_input_is_not_modified_by_runner():
    document = case(step(messages=[message()]))
    before = deepcopy(document)
    result, _, _ = run_fake(document, answers=[True])
    assert result.passed
    assert document == before


def test_real_reference_factory_smoke_test():
    document = case(
        step(messages=[message(True, leaf=7), message(False, leaf=7), message(True, leaf=8)])
    )
    document["steps"][0]["interchange"] = {
        "metadata": {"interchange_format_version": "6", "genesis_validators_root": CHAIN},
        "data": [
            {"pubkey": KEY, "used_leaf_ranges": [], "signed_blocks": [], "signed_attestations": []}
        ],
    }
    result = run_case(document, "complete")
    assert result.passed, result.failures
    assert result.assertions == 4


@pytest.mark.parametrize(
    "skipped,failures,expected",
    [
        (False, [], True),
        (True, [], False),
        (False, ["failure"], False),
        (True, ["failure"], False),
    ],
)
def test_run_result_passed_requires_no_skip_and_no_failures(skipped, failures, expected):
    result = RunResult("unit", "complete", skipped=skipped, failures=failures)
    assert result.passed is expected


def test_attempt_bool_validation_does_not_invoke_user_defined_truthiness():
    class NotABool:
        def __bool__(self):
            raise AssertionError("must not coerce adapter result")

    result, adapter, _ = run_fake(case(step(messages=[message()])), answers=[NotABool()])
    assert not result.passed
    assert result.assertions == 2
    assert "expected" in result.failures[0]
    assert "adapter error" not in result.failures[0]
    assert event_names(adapter)[-2:] == ["attempt", "stop"]


def test_divergence_diagnostic_does_not_require_optional_last_reason():
    adapter = FakeAdapter(answers=[False])
    del adapter.last_reason
    result = run_case(case(step(messages=[message()])), "complete", factory_for(adapter, []))
    assert not result.passed
    assert "expected" in result.failures[0]
    assert "adapter error" not in result.failures[0]


def test_final_stop_exception_is_reported_after_completed_assertions():
    class FinalStopError(FakeAdapter):
        def stop(self):
            super().stop()
            if event_names(self).count("stop") == 2:
                raise RuntimeError("final stop failed")

    adapter = FinalStopError(answers=[True])
    result = run_case(case(step(messages=[message()])), "complete", factory_for(adapter, []))
    assert not result.passed
    assert result.assertions == 2
    assert "final stop failed" in result.failures[0]


@pytest.mark.parametrize("field", ["blocks", "attestations", "messages"])
def test_complete_override_is_applied_to_every_request_kind(field):
    value = message(False, complete=True)
    if field == "blocks":
        value.update(slot="10", signing_root=ROOT)
    elif field == "attestations":
        value.update(source_epoch="5", target_epoch="10", signing_root=ROOT)
    document = case(step(**{field: [value]}))
    result, _, _ = run_fake(document, answers=[True])
    assert result.passed


@pytest.mark.parametrize("strategy", ["minimal", "complete"])
@pytest.mark.parametrize("field", ["blocks", "attestations", "messages"])
def test_adapter_never_receives_fixture_expectation_fields(strategy, field):
    value = message(True, complete=False)
    if field == "blocks":
        value.update(slot="10", signing_root=ROOT)
    elif field == "attestations":
        value.update(source_epoch="5", target_epoch="10", signing_root=ROOT)
    expected_wire = {
        key: value for key, value in value.items() if not key.startswith("should_succeed")
    }
    document = case(step(**{field: [value]}))
    result, adapter, _ = run_fake(document, strategy=strategy, answers=[strategy == "minimal"])
    assert result.passed
    received = next(event[2] for event in adapter.events if event[0] == "attempt")
    assert received == expected_wire
    assert received is not document["steps"][0][field][0]


def test_mutating_adapter_cannot_change_fixture_interchange_or_requests():
    class MutatingAdapter(FakeAdapter):
        def import_interchange(self, document):
            outcome = super().import_interchange(document)
            document["nested"]["items"].append("adapter mutation")
            document["added"] = True
            return outcome

        def attempt(self, kind, request):
            outcome = super().attempt(kind, request)
            request.clear()
            request["should_succeed"] = False
            return outcome

    document = case(step(messages=[message()]))
    document["steps"][0]["interchange"] = {"nested": {"items": ["original"]}}
    before = deepcopy(document)
    adapter = MutatingAdapter(answers=[True])
    result = run_case(document, "complete", factory_for(adapter, []))
    assert result.passed
    assert document == before
    assert adapter.events[1][1] is not document["steps"][0]["interchange"]


@pytest.mark.parametrize("outcome", ["accepted", "rejected", "partial"])
def test_optional_close_runs_after_stop_on_success_rejection_and_skip(outcome):
    class ClosingAdapter(FakeAdapter):
        def close(self):
            self.record("close")

    adapter = ClosingAdapter(outcomes=[outcome])
    result = run_case(case(step(slashable=True)), "complete", factory_for(adapter, []))
    assert result.passed is (outcome == "accepted")
    assert result.skipped is (outcome != "accepted")
    assert event_names(adapter)[-2:] == ["stop", "close"]


def test_optional_close_runs_even_if_cleanup_stop_raises():
    class CleanupErrorAdapter(FakeAdapter):
        def stop(self):
            super().stop()
            if event_names(self).count("stop") == 2:
                raise RuntimeError("cleanup failed")

        def close(self):
            self.record("close")

    adapter = CleanupErrorAdapter()
    result = run_case(case(), "complete", factory_for(adapter, []))
    assert not result.passed
    assert len(result.failures) == 1
    assert "cleanup" in result.failures[0]
    assert event_names(adapter)[-2:] == ["stop", "close"]


def test_close_failure_is_reported_without_hiding_original_attempt_failure():
    class CloseErrorAdapter(FakeAdapter):
        def close(self):
            self.record("close")
            raise RuntimeError("close failed")

    adapter = CloseErrorAdapter(answers=[False])
    result = run_case(case(step(messages=[message()])), "complete", factory_for(adapter, []))
    assert not result.passed
    assert len(result.failures) == 2
    assert "expected" in result.failures[0]
    assert "close" in result.failures[1]
    assert "RuntimeError" in result.failures[1]
    assert event_names(adapter)[-2:] == ["stop", "close"]


def test_noncallable_optional_close_is_ignored():
    adapter = FakeAdapter()
    adapter.close = "not callable"
    result = run_case(case(), "complete", factory_for(adapter, []))
    assert result.passed
    assert event_names(adapter)[-1] == "stop"
