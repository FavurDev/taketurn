"""Integration tests verifying emitted regression modules run as emitted (Defect 1)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

import taketurn.regression as reg
from taketurn.regression.emitter import InstrumentTarget, WindowTarget
from taketurn.regression.expectations import ExpectationSet, StepStatusExpectation
from taketurn.sequence.catalog import RunCatalog
from tests.fixtures.run_seed import seed_replay_package
from tests.fixtures.spy_replay_doubles import SpyInstrumentationProvider


def _load_module_from_path(module_path: Path, module_name: str) -> ModuleType:
    """Import a generated Python file by filesystem path via importlib."""
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_emitted_regression_test_function_runs_as_emitted_and_passes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Emitted test function imports via importlib and passes against the recorded run."""
    # Arrange
    storage_dir = tmp_path / "storage"
    output_file = tmp_path / "test_emitted_pass.py"
    spy = SpyInstrumentationProvider()
    store = seed_replay_package(
        tmp_path=storage_dir,
        run_id="run_aabbccdd11223344",
        spy=spy,
        target_key="win_main",
    )
    package = RunCatalog(store).load("run_aabbccdd11223344")
    window_target = WindowTarget(binding_ref="win_main", title="Seed Window")
    instrument_target = InstrumentTarget(binding_ref=spy.label, connection_name="loopback")
    expectations = ExpectationSet(items=(StepStatusExpectation(step=1, status="ok"),))
    gen_result = reg.generate_regression(
        run=package,
        expectations=expectations,
        targets=(window_target, instrument_target),
        output_path=output_file,
        session_id="ses_emitted_pass",
        storage=store,
    )
    monkeypatch.setenv("TAKETURN_STORAGE_ROOT", str(storage_dir / "store"))

    # Act
    module = _load_module_from_path(gen_result.output_path, "test_emitted_pass_mod")
    test_fn: Any = getattr(module, gen_result.test_name)
    test_fn()

    # Assert
    assert callable(test_fn)


def test_emitted_regression_test_function_fails_on_mismatched_expectation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Emitted test function reports a failure when its expectation does not match the run."""
    # Arrange
    storage_dir = tmp_path / "storage"
    output_file = tmp_path / "test_emitted_fail.py"
    spy = SpyInstrumentationProvider()
    store = seed_replay_package(
        tmp_path=storage_dir,
        run_id="run_aabbccdd11223345",
        spy=spy,
        target_key="win_main",
    )
    package = RunCatalog(store).load("run_aabbccdd11223345")
    window_target = WindowTarget(binding_ref="win_main", title="Seed Window")
    instrument_target = InstrumentTarget(binding_ref=spy.label, connection_name="loopback")
    expectations = ExpectationSet(items=(StepStatusExpectation(step=1, status="failed"),))
    gen_result = reg.generate_regression(
        run=package,
        expectations=expectations,
        targets=(window_target, instrument_target),
        output_path=output_file,
        session_id="ses_emitted_fail",
        storage=store,
    )
    monkeypatch.setenv("TAKETURN_STORAGE_ROOT", str(storage_dir / "store"))
    module = _load_module_from_path(gen_result.output_path, "test_emitted_fail_mod")
    test_fn: Any = getattr(module, gen_result.test_name)

    # Act & Assert
    with pytest.raises(AssertionError):
        test_fn()
