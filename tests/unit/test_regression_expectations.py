"""Green suite for regression expectations (Phase 8 Sprint 1 Task 2).

Covers the three expectation kinds (StepStatusExpectation,
StructuredFieldExpectation, ObservationExpectation), ExpectationSet
validate() determinism (TT-151 first, then first TT-152 in caller
order), and RFC 6901 pointer resolution in resolve_pointer().
"""

from __future__ import annotations

import pytest

from taketurn.errors import ExpectationStepMissingError, RunNotEligibleError
from taketurn.regression import (
    Expectation,
    ExpectationSet,
    ObservationExpectation,
    StepStatusExpectation,
    StructuredFieldExpectation,
    resolve_pointer,
)
from taketurn.sequence.model import (
    EvidencePolicy,
    Interaction,
    Operation,
    RecordingPolicy,
    SequenceLimits,
)
from taketurn.sequence.package import PackageBuilder, RunPackage
from taketurn.sequence.results import SequenceResult, StepResult


def _build_package(specs: list[dict[str, object]]) -> RunPackage:
    """Build an in-memory completed RunPackage from step specs."""
    ops: list[Operation] = []
    steps: list[StepResult] = []
    for i, spec in enumerate(specs, start=1):
        family = str(spec["family"])
        verb = str(spec["verb"])
        ops.append(
            Operation(
                operation_id=f"op_{i:04d}",
                position=i,
                family=family,  # type: ignore[arg-type]
                verb=verb,  # type: ignore[arg-type]
                args={},
            )
        )
        steps.append(
            StepResult(
                operation_id=f"op_{i:04d}",
                index=i - 1,
                family=family,
                verb=verb,
                status=str(spec.get("status", "ok")),  # type: ignore[arg-type]
                value=spec.get("value"),  # type: ignore[arg-type]
            )
        )
    interaction = Interaction(
        interaction_id="int_5eed000100aa",
        session_id="ses_seed_0001",  # type: ignore[arg-type]
        operations=tuple(ops),
        limits=SequenceLimits(),
        evidence=EvidencePolicy(retention="always"),
        recording=RecordingPolicy(),
    )
    result = SequenceResult(
        interaction_id="int_5eed000100aa",
        run_id="run_abcdef123456",
        session_id="ses_seed_0001",  # type: ignore[arg-type]
        status="completed",
        steps=tuple(steps),
    )
    return PackageBuilder.build(interaction, result, "2026-10-03T12:00:00+00:00")


def _three_step_package() -> RunPackage:
    # Arrange helper.
    return _build_package(
        [
            {"family": "window", "verb": "click", "status": "ok"},
            {
                "family": "instrument",
                "verb": "call",
                "status": "ok",
                "value": {"count": 5, "items": ["a", "b"]},
            },
            {"family": "observe", "verb": "screenshot", "status": "ok"},
        ]
    )


def test_validate_well_formed_set_returns_none() -> None:
    # Arrange
    pkg = _three_step_package()
    expectation_set = ExpectationSet(
        items=(
            StepStatusExpectation(step=1, status="ok"),
            StructuredFieldExpectation(step=2, pointer="/count", equals=5),
            ObservationExpectation(step=3, present=True),
        )
    )
    # Act
    result = expectation_set.validate(pkg)
    # Assert
    assert result is None


def test_validate_out_of_range_step_raises_tt152() -> None:
    # Arrange
    pkg = _build_package(
        [
            {"family": "window", "verb": "click"},
            {"family": "window", "verb": "click"},
        ]
    )
    expectation_set = ExpectationSet(items=(StepStatusExpectation(step=3, status="ok"),))
    # Act
    with pytest.raises(ExpectationStepMissingError) as exc_info:
        expectation_set.validate(pkg)
    # Assert
    assert exc_info.value.step == 3
    assert exc_info.value.reason == "step_out_of_range"
    assert str(exc_info.value).startswith("[TT-152]")
    assert "step 3" in str(exc_info.value)


def test_validate_empty_selection_raises_tt151() -> None:
    # Arrange
    pkg = _build_package([{"family": "window", "verb": "click"}])
    expectation_set = ExpectationSet(items=())
    # Act
    with pytest.raises(RunNotEligibleError) as exc_info:
        expectation_set.validate(pkg)
    # Assert
    assert exc_info.value.reason == "empty_selection"
    assert str(exc_info.value).startswith("[TT-151]")
    assert "empty_selection" in str(exc_info.value)


def test_validate_first_violation_determinism() -> None:
    # Arrange
    pkg = _build_package(
        [
            {"family": "window", "verb": "click"},
            {"family": "window", "verb": "click"},
        ]
    )
    case_a = ExpectationSet(
        items=(
            StepStatusExpectation(step=5),
            StructuredFieldExpectation(step=1, pointer="/val", equals=10),
        )
    )
    case_b = ExpectationSet(
        items=(
            StructuredFieldExpectation(step=1, pointer="/val", equals=10),
            StepStatusExpectation(step=5),
        )
    )
    # Act + Assert case A
    with pytest.raises(ExpectationStepMissingError) as exc_a:
        case_a.validate(pkg)
    assert exc_a.value.step == 5
    assert exc_a.value.reason == "step_out_of_range"
    # Act + Assert case B
    with pytest.raises(ExpectationStepMissingError) as exc_b:
        case_b.validate(pkg)
    assert exc_b.value.step == 1
    assert exc_b.value.reason == "family_mismatch"


def test_all_three_expectation_kinds_supported() -> None:
    # Arrange
    kind1 = StepStatusExpectation(step=1, status="ok")
    kind2 = StructuredFieldExpectation(step=2, pointer="/val", equals="hello")
    kind3 = ObservationExpectation(step=3, present=True, width=800, height=600)
    # Act
    expectation_set = ExpectationSet(items=(kind1, kind2, kind3))
    # Assert
    assert isinstance(kind1, StepStatusExpectation)
    assert isinstance(kind2, StructuredFieldExpectation)
    assert isinstance(kind3, ObservationExpectation)
    item: Expectation
    for item in expectation_set.items:
        assert isinstance(
            item, (StepStatusExpectation, StructuredFieldExpectation, ObservationExpectation)
        )


def test_structured_field_expectation_mutually_exclusive_args() -> None:
    # Arrange: invalid and valid constructions defined inline.
    # Act + Assert: both set raises
    with pytest.raises(ValueError):
        StructuredFieldExpectation(step=1, pointer="/x", equals=1, contains="abc")
    # Act + Assert: neither set raises
    with pytest.raises(ValueError):
        StructuredFieldExpectation(step=1, pointer="/x")
    # Act + Assert: valid cases instantiate
    valid_equals = StructuredFieldExpectation(step=1, pointer="/x", equals=1)
    valid_contains = StructuredFieldExpectation(step=1, pointer="/x", contains="abc")
    assert valid_equals.equals == 1
    assert valid_contains.contains == "abc"


def test_validate_structured_field_failures_raise_tt152() -> None:
    # Arrange
    pkg = _build_package(
        [
            {"family": "window", "verb": "click"},
            {"family": "instrument", "verb": "call", "value": {"status": "ok"}},
        ]
    )
    case_a = ExpectationSet(
        items=(StructuredFieldExpectation(step=1, pointer="/status", equals="ok"),)
    )
    case_b = ExpectationSet(
        items=(StructuredFieldExpectation(step=2, pointer="/missing_field", equals="ok"),)
    )
    # Act + Assert case A: non-instrument step
    with pytest.raises(ExpectationStepMissingError) as exc_a:
        case_a.validate(pkg)
    assert exc_a.value.reason == "family_mismatch"
    # Act + Assert case B: unresolved pointer
    with pytest.raises(ExpectationStepMissingError) as exc_b:
        case_b.validate(pkg)
    assert exc_b.value.reason == "pointer_unresolved"
    assert exc_b.value.pointer == "/missing_field"


def test_validate_observation_non_observe_raises_tt152() -> None:
    # Arrange
    pkg = _build_package([{"family": "window", "verb": "click"}])
    expectation_set = ExpectationSet(items=(ObservationExpectation(step=1, present=True),))
    # Act
    with pytest.raises(ExpectationStepMissingError) as exc_info:
        expectation_set.validate(pkg)
    # Assert
    assert exc_info.value.reason == "family_mismatch"
    assert exc_info.value.step == 1


def test_describe_formatting_all_kinds() -> None:
    # Arrange
    exp1 = StepStatusExpectation(step=1, status="ok")
    exp2 = StructuredFieldExpectation(step=2, pointer="/output/id", equals=42)
    exp3 = StructuredFieldExpectation(step=2, pointer="/output/log", contains="error")
    exp4 = ObservationExpectation(step=3, present=True, width=1920, height=1080)
    # Act + Assert
    assert exp1.describe() == "step 1 status == 'ok'"
    assert exp2.describe() == "step 2 field '/output/id' == 42"
    assert exp3.describe() == "step 2 field '/output/log' contains 'error'"
    assert exp4.describe() == "step 3 observation present, size 1920x1080"


def test_resolve_pointer_rfc6901_conformance() -> None:
    # Arrange
    data: dict[str, object] = {
        "foo": ["bar", "baz"],
        "": 0,
        "a/b": 1,
        "c%d": 2,
        "e^f": 3,
        "g|h": 4,
        "i\\j": 5,
        'k"l': 6,
        "m~n": 7,
    }
    # Act + Assert
    assert resolve_pointer(data, "") == data
    assert resolve_pointer(data, "/foo") == ["bar", "baz"]
    assert resolve_pointer(data, "/foo/0") == "bar"
    assert resolve_pointer(data, "/foo/1") == "baz"
    assert resolve_pointer(data, "/") == 0
    assert resolve_pointer(data, "/a~1b") == 1
    assert resolve_pointer(data, "/m~0n") == 7
    assert resolve_pointer({"~1": "tilde-one"}, "/~01") == "tilde-one"
    with pytest.raises(KeyError) as exc_missing:
        resolve_pointer(data, "/missing")
    assert "/missing" in str(exc_missing.value)
    with pytest.raises(KeyError) as exc_index:
        resolve_pointer(data, "/foo/9")
    assert "/foo/9" in str(exc_index.value)
    with pytest.raises(KeyError) as exc_noslash:
        resolve_pointer(data, "no_leading_slash")
    assert "no_leading_slash" in str(exc_noslash.value)
    with pytest.raises(KeyError) as exc_zero:
        resolve_pointer(data, "/foo/01")
    assert "/foo/01" in str(exc_zero.value)


def test_regression_module_exports_and_isolation() -> None:
    # Arrange
    import taketurn.regression as regression_pkg

    # Act
    exported_names = dir(regression_pkg)
    # Assert
    assert "ExpectationSet" in exported_names
    assert "Expectation" in exported_names
    assert "StepStatusExpectation" in exported_names
    assert "StructuredFieldExpectation" in exported_names
    assert "ObservationExpectation" in exported_names
    assert "resolve_pointer" in exported_names
    assert "WindowTarget" in exported_names
    assert "InstrumentTarget" in exported_names
    assert "FactoryTarget" in exported_names
    assert "TargetSpec" in exported_names
    assert "GenerationResult" in exported_names
    assert "RegressionGenerator" in exported_names
    assert "FailureEvidenceRecorder" not in exported_names
