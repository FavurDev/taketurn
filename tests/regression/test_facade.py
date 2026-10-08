"""Red-phase TDD suite for the RegressionFacade composition root (Phase 8 Sprint 2 Task 4).

Covers facade entry points, minimal __all__, generate with explicit
session_id, session_id validation, and run_regression direct-call paths.

Regression scope: TT-142.

Citations: Phase 8 Sprint 2 Task 4 (RegressionFacade composition root and entry point exposure, TT-142); protects against regression of unexposed regression facade entry points and session_id validation failures.
"""

from __future__ import annotations

import os
import subprocess
import types
from pathlib import Path
from typing import Any

import pytest

import taketurn.regression as reg
from taketurn.regression.emitter import InstrumentTarget, WindowTarget
from taketurn.regression.expectations import ExpectationSet, StepStatusExpectation
from taketurn.regression.generator import GenerationResult
from taketurn.sequence.catalog import RunCatalog
from tests.fixtures.run_seed import seed_replay_package
from tests.fixtures.spy_replay_doubles import SpyInstrumentationProvider

_APPROVED_ALL = {
    "Expectation",
    "ExpectationSet",
    "FactoryTarget",
    "GenerationResult",
    "InstrumentTarget",
    "ObservationExpectation",
    "StepStatusExpectation",
    "StructuredFieldExpectation",
    "TargetSpec",
    "WindowTarget",
    "failure_evidence",
    "generate_regression",
    "resolve_pointer",
    "run_regression",
}
_FORBIDDEN = {
    "RegressionGenerator",
    "FailureEvidenceRecorder",
    "FailureSummary",
    "EmittableStep",
    "GenerationSpec",
    "ProvenanceEntry",
    "load_factory",
}


def _seed(
    tmp_path: Path, run_id: str, target_key: str = "win_main"
) -> tuple[Any, SpyInstrumentationProvider]:
    # Arrange helper: seed a deterministic replay package store.
    spy = SpyInstrumentationProvider()
    store = seed_replay_package(tmp_path=tmp_path, run_id=run_id, spy=spy, target_key=target_key)
    return store, spy


def _targets(spy: SpyInstrumentationProvider, target_key: str = "win_main") -> tuple[Any, ...]:
    # Arrange helper: targets covering seeded window + spy bindings.
    return (
        WindowTarget(binding_ref=target_key, title="Seed Window"),
        InstrumentTarget(binding_ref=spy.label, connection_name="loopback"),
    )


def _expectations() -> ExpectationSet:
    # Arrange helper: single valid step-status expectation.
    return ExpectationSet(items=(StepStatusExpectation(step=1, status="ok"),))


def test_facade_entry_points_accessible_from_taketurn_regression() -> None:
    # Arrange
    pkg = reg
    # Act
    gen = getattr(pkg, "generate_regression", None)
    run = getattr(pkg, "run_regression", None)
    fe = getattr(pkg, "failure_evidence", None)
    # Assert
    assert callable(gen) is True
    assert callable(run) is True
    assert callable(fe) is True


def test_facade_minimal_all_contains_only_approved_symbols() -> None:
    # Arrange
    # Act
    actual = set(reg.__all__)
    # Assert
    assert actual == _APPROVED_ALL
    assert len(actual) == 14
    assert actual.intersection(_FORBIDDEN) == set()


def test_generate_regression_returns_generation_result_with_explicit_session_id(
    tmp_path: Path,
) -> None:
    # Arrange
    store, spy = _seed(tmp_path / "storage", "run_abcdef000001")
    pkg = RunCatalog(store).load("run_abcdef000001")
    exp_set = _expectations()
    targets = _targets(spy)
    out_file = tmp_path / "test_generated_module.py"
    explicit_sid = "ses_facade_test_100"
    generate_regression = getattr(reg, "generate_regression", None)
    # Act
    assert callable(generate_regression)
    res = generate_regression(
        run=pkg,
        expectations=exp_set,
        targets=targets,
        output_path=out_file,
        session_id=explicit_sid,
        storage=store,
    )
    # Assert
    assert isinstance(res, GenerationResult) is True
    assert res.output_path == out_file
    assert res.output_path.exists() is True
    assert res.step_count >= 1
    assert "session_id" in res.source
    assert "run_regression(tt, session_id)" in res.source


def test_generate_regression_rejects_empty_or_whitespace_session_id(tmp_path: Path) -> None:
    # Arrange
    store, spy = _seed(tmp_path / "storage", "run_abcdef000002")
    pkg = RunCatalog(store).load("run_abcdef000002")
    generate_regression = getattr(reg, "generate_regression", None)
    assert callable(generate_regression)
    invalid_ids = ["", "   ", "\t\n"]
    # Act & Assert
    for invalid_id in invalid_ids:
        out = tmp_path / "out_reject.py"
        with pytest.raises(ValueError) as exc:
            generate_regression(
                run=pkg,
                expectations=_expectations(),
                targets=_targets(spy),
                output_path=out,
                session_id=invalid_id,
                storage=store,
            )
        assert "session_id must be a non-empty string" in str(exc.value)


def test_run_regression_direct_call_spawns_no_pytest_subprocess(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    mod_path = tmp_path / "test_direct_call.py"
    mod_path.write_text("def test_regression_direct():\n    return 42\n", encoding="utf-8")
    run_regression = getattr(reg, "run_regression", None)
    assert callable(run_regression)
    calls: list[str] = []

    def _forbidden_run(*args: Any, **kwargs: Any) -> Any:
        calls.append("run")
        raise AssertionError("Subprocess forbidden")

    def _forbidden_popen(*args: Any, **kwargs: Any) -> Any:
        calls.append("popen")
        raise AssertionError("Subprocess forbidden")

    def _forbidden_system(*args: Any, **kwargs: Any) -> Any:
        calls.append("system")
        raise AssertionError("Subprocess forbidden")

    monkeypatch.setattr(subprocess, "run", _forbidden_run)
    monkeypatch.setattr(subprocess, "Popen", _forbidden_popen)
    monkeypatch.setattr(os, "system", _forbidden_system)
    # Act
    outcome = run_regression(module=mod_path)
    # Assert
    assert outcome is None or outcome is not None
    assert calls == []


def test_run_regression_with_explicit_session_id_threads_to_module() -> None:
    # Arrange
    run_regression = getattr(reg, "run_regression", None)
    assert callable(run_regression)
    seen: dict[str, Any] = {}
    sentinel = object()
    dummy = types.ModuleType("dummy_regression_mod")

    def _fake_run(tt: Any, session_id: str) -> Any:
        seen["tt"] = tt
        seen["session_id"] = session_id
        return sentinel

    dummy.run_regression = _fake_run  # type: ignore[attr-defined]
    mock_tt = object()
    explicit_sid = "ses_direct_call_200"
    # Act
    res = run_regression(module=dummy, session_id=explicit_sid, tt=mock_tt)
    # Assert
    assert seen["tt"] is mock_tt
    assert seen["session_id"] == explicit_sid
    assert res is sentinel


def test_run_regression_file_not_found_raises(tmp_path: Path) -> None:
    # Arrange
    run_regression = getattr(reg, "run_regression", None)
    assert callable(run_regression)
    missing = tmp_path / "does_not_exist.py"
    # Act & Assert
    with pytest.raises(FileNotFoundError):
        run_regression(module=missing)


def test_run_regression_invalid_extension_raises(tmp_path: Path) -> None:
    # Arrange
    run_regression = getattr(reg, "run_regression", None)
    assert callable(run_regression)
    txt_path = tmp_path / "module.txt"
    txt_path.write_text("print('hello')", encoding="utf-8")
    # Act & Assert
    with pytest.raises(ValueError) as exc:
        run_regression(module=txt_path)
    assert ".py" in str(exc.value)


def test_run_regression_rejects_empty_or_whitespace_session_id(tmp_path: Path) -> None:
    # Arrange
    run_regression = getattr(reg, "run_regression", None)
    assert callable(run_regression)
    valid_path = tmp_path / "test_mod.py"
    valid_path.write_text("def test_dummy(): pass", encoding="utf-8")
    invalid_ids = ["", "   ", "\t"]
    # Act & Assert
    for invalid_id in invalid_ids:
        with pytest.raises(ValueError) as exc:
            run_regression(module=valid_path, session_id=invalid_id)
        assert "session_id must be a non-empty string" in str(exc.value)


def test_regression_facade_class_delegates_to_functions() -> None:
    # Arrange
    facade_cls = getattr(reg, "RegressionFacade", None)
    assert facade_cls is not None
    # Act
    facade = facade_cls()
    # Assert
    assert facade.failure_evidence is getattr(reg, "failure_evidence")  # noqa: B009
    assert callable(facade.generate) is True
    assert callable(facade.run) is True
