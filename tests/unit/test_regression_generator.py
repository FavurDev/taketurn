"""Red-phase TDD suite for RegressionGenerator (Phase 8 Sprint 1 Task 4, TEST 1..8)."""

from __future__ import annotations

import dataclasses
import os
from pathlib import Path

import pytest

from taketurn.errors import (
    ExpectationStepMissingError,
    OutputPathRefusedError,
    RegressionGenerationError,
    RunNotEligibleError,
    UnsupportedOperationError,
)
from taketurn.regression.emitter import InstrumentTarget, WindowTarget
from taketurn.regression.expectations import ExpectationSet, StepStatusExpectation
from taketurn.regression.generator import GenerationResult, RegressionGenerator
from taketurn.sequence.catalog import RunCatalog
from tests.fixtures.run_seed import seed_replay_package
from tests.fixtures.spy_replay_doubles import SpyInstrumentationProvider


def _make_targets(spy: SpyInstrumentationProvider, target_key: str = "win_main") -> tuple:
    # Arrange helper: targets covering the seeded window + spy bindings.
    return (
        WindowTarget(binding_ref=target_key, title="Seed Window"),
        InstrumentTarget(binding_ref=spy.label, connection_name="loopback"),
    )


def _make_expectations() -> ExpectationSet:
    # Arrange helper: single valid step-status expectation.
    return ExpectationSet(items=(StepStatusExpectation(step=1, status="ok"),))


def _seed(tmp_path: Path, run_id: str, target_key: str = "win_main"):
    # Arrange helper: seed package and return (storage, spy, catalog, generator).
    spy = SpyInstrumentationProvider()
    storage = seed_replay_package(tmp_path=tmp_path, run_id=run_id, spy=spy, target_key=target_key)
    catalog = RunCatalog(storage)
    generator = RegressionGenerator(catalog=catalog)
    return storage, spy, catalog, generator


def test_generate_successful_write_and_result_metrics(tmp_path: Path) -> None:
    # Arrange
    out_dir = tmp_path / "gen_out"
    out_dir.mkdir(parents=True, exist_ok=True)
    _, spy, _, generator = _seed(tmp_path / "storage", "run_ac1cce550001")
    expectations = _make_expectations()
    targets = _make_targets(spy)
    out_path = out_dir / "test_generated_ac1.py"
    snap_before = sorted(os.listdir(out_dir))
    # Act
    result = generator.generate(
        "run_ac1cce550001", expectations=expectations, targets=targets, output_path=out_path
    )
    # Assert
    assert isinstance(result, GenerationResult)
    assert result.output_path == out_path.resolve()
    assert result.run_id == "run_ac1cce550001"
    assert result.test_name == "test_regression_run_ac1cce550001"
    assert result.step_count == 1
    assert result.expectation_count == 1
    assert out_path.exists()
    disk_text = out_path.read_text(encoding="utf-8")
    assert disk_text == result.source
    assert "\r\n" not in disk_text
    assert sorted(os.listdir(out_dir)) == sorted(snap_before + ["test_generated_ac1.py"])


def test_refusal_ineligible_runs_leave_directory_unchanged(tmp_path: Path) -> None:
    # Arrange
    out_dir = tmp_path / "ineligible_out"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "test_should_not_exist.py"
    _, spy, catalog, generator = _seed(tmp_path / "storage", "run_ba5e00000001")
    pkg = catalog.load("run_ba5e00000001")
    targets = _make_targets(spy)
    failed_pkg = dataclasses.replace(pkg, status="failed")
    empty_pkg = dataclasses.replace(pkg, operations=(), steps=())
    # Act + Assert per scenario
    scenarios = [
        ("run_000000000000", _make_expectations(), targets, "not_found", True),
        (failed_pkg, _make_expectations(), targets, "status", False),
        (empty_pkg, _make_expectations(), targets, "no_steps", False),
        (pkg, ExpectationSet(items=()), targets, "empty_selection", False),
    ]
    for run_arg, expectations, tgts, reason, _ in scenarios:
        # Arrange
        snap_before = sorted(os.listdir(out_dir))
        # Act
        with pytest.raises(RunNotEligibleError) as exc_info:
            generator.generate(
                run_arg, expectations=expectations, targets=tgts, output_path=out_file
            )
        # Assert
        assert exc_info.value.code == "TT-151"
        assert exc_info.value.reason == reason
        assert str(exc_info.value).startswith("[TT-151]")
        assert sorted(os.listdir(out_dir)) == snap_before
        assert not out_file.exists()
        assert len([f for f in sorted(os.listdir(out_dir)) if ".tmp-" in f]) == 0


def test_refusal_output_path_refused_leaves_directory_unchanged(tmp_path: Path) -> None:
    # Arrange
    storage, spy, _, generator = _seed(tmp_path / "storage", "run_ac3000000003")
    expectations = _make_expectations()
    targets = _make_targets(spy)
    bad_suffix = tmp_path / "invalid_ext.txt"
    missing_parent = tmp_path / "nonexistent_dir" / "test.py"
    inside_runs = storage.resolve("runs") / "test.py"
    cases = [
        (bad_suffix, tmp_path, "suffix_not_py"),
        (missing_parent, tmp_path, "parent_dir_missing"),
        (inside_runs, storage.resolve("runs"), "inside_runs_root"),
    ]
    for out_path, parent_dir, reason in cases:
        # Arrange
        snap_before = sorted(os.listdir(parent_dir))
        # Act
        with pytest.raises(OutputPathRefusedError) as exc_info:
            generator.generate(
                "run_ac3000000003", expectations=expectations, targets=targets, output_path=out_path
            )
        # Assert
        assert exc_info.value.code == "TT-154"
        assert exc_info.value.reason == reason
        assert sorted(os.listdir(parent_dir)) == snap_before
        assert not Path(out_path).exists()


def test_atomic_write_os_error_cleans_temp_and_raises_tt150(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    _, spy, _, generator = _seed(tmp_path / "storage", "run_ac4000000004")
    out_dir = tmp_path / "atomic_dir"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "test_atomic.py"
    snap_before = sorted(os.listdir(out_dir))

    def _failing_replace(src: object, dst: object) -> None:
        raise OSError("Permission denied: simulated replace error")

    monkeypatch.setattr(os, "replace", _failing_replace)
    # Act
    with pytest.raises(RegressionGenerationError) as exc_info:
        generator.generate(
            "run_ac4000000004",
            expectations=_make_expectations(),
            targets=_make_targets(spy),
            output_path=out_path,
        )
    # Assert
    assert exc_info.value.code == "TT-150"
    assert "os_error" in exc_info.value.reason
    assert sorted(os.listdir(out_dir)) == snap_before
    assert not out_path.exists()
    assert len([f for f in sorted(os.listdir(out_dir)) if ".tmp-" in f]) == 0


def test_regeneration_cross_catalog_load_byte_identical(tmp_path: Path) -> None:
    # Arrange
    spy = SpyInstrumentationProvider()
    storage = seed_replay_package(
        tmp_path=tmp_path, run_id="run_ac5000000005", spy=spy, target_key="win_main"
    )
    cat1 = RunCatalog(storage)
    cat2 = RunCatalog(storage)
    gen1 = RegressionGenerator(catalog=cat1)
    gen2 = RegressionGenerator(catalog=cat2)
    expectations = _make_expectations()
    targets = _make_targets(spy)
    out1 = tmp_path / "regen1.py"
    out2 = tmp_path / "regen2.py"
    # Act
    res1 = gen1.generate(
        "run_ac5000000005", expectations=expectations, targets=targets, output_path=out1
    )
    res2 = gen2.generate(
        "run_ac5000000005", expectations=expectations, targets=targets, output_path=out2
    )
    # Assert
    assert out1.read_bytes() == out2.read_bytes()
    assert res1.source == res2.source
    assert res1.run_id == res2.run_id
    assert res1.test_name == res2.test_name


def test_refusal_unmapped_binding_or_invalid_expectation_raises_tt152(tmp_path: Path) -> None:
    # Arrange
    out_dir = tmp_path / "tt152_out"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "test_tt152.py"
    _, spy, catalog, generator = _seed(tmp_path / "storage", "run_ac6000000006")
    pkg = catalog.load("run_ac6000000006")
    bad_pkg = dataclasses.replace(
        pkg,
        bindings=(*pkg.bindings, dataclasses.replace(pkg.bindings[0], label="missing_in_targets")),
    )
    snap_before = sorted(os.listdir(out_dir))
    # Act
    with pytest.raises(ExpectationStepMissingError) as exc_info:
        generator.generate(
            bad_pkg,
            expectations=_make_expectations(),
            targets=_make_targets(spy),
            output_path=out_file,
        )
    # Assert
    assert exc_info.value.code == "TT-152"
    assert exc_info.value.reason == "binding_missing"
    assert exc_info.value.binding_ref == "missing_in_targets"
    assert sorted(os.listdir(out_dir)) == snap_before


def test_refusal_unsupported_operation_raises_tt153(tmp_path: Path) -> None:
    # Arrange
    out_dir = tmp_path / "tt153_out"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "test_tt153.py"
    _, spy, catalog, generator = _seed(tmp_path / "storage", "run_ac7000000007")
    pkg = catalog.load("run_ac7000000007")
    bad_op = dataclasses.replace(pkg.operations[0], verb="unsupported_teleport")
    bad_pkg = dataclasses.replace(pkg, operations=(bad_op,))
    snap_before = sorted(os.listdir(out_dir))
    # Act
    with pytest.raises(UnsupportedOperationError) as exc_info:
        generator.generate(
            bad_pkg,
            expectations=_make_expectations(),
            targets=_make_targets(spy),
            output_path=out_file,
        )
    # Assert
    assert exc_info.value.code == "TT-153"
    assert exc_info.value.verb == "unsupported_teleport"
    assert sorted(os.listdir(out_dir)) == snap_before


def test_refusal_syntax_error_raises_tt150(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    out_dir = tmp_path / "tt150syn_out"
    out_dir.mkdir(parents=True, exist_ok=True)
    out_file = out_dir / "test_syn.py"
    _, spy, _, generator = _seed(tmp_path / "storage", "run_ac8000000008")
    monkeypatch.setattr(
        "taketurn.regression.generator.emit_module", lambda spec: "def syntax_broken(:"
    )
    snap_before = sorted(os.listdir(out_dir))
    # Act
    with pytest.raises(RegressionGenerationError) as exc_info:
        generator.generate(
            "run_ac8000000008",
            expectations=_make_expectations(),
            targets=_make_targets(spy),
            output_path=out_file,
        )
    # Assert
    assert exc_info.value.code == "TT-150"
    assert "syntax_error" in exc_info.value.reason
    assert sorted(os.listdir(out_dir)) == snap_before
    assert not out_file.exists()
