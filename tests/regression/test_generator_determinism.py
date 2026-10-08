"""UT-8.1.3 binding-order shuffle determinism suite (Phase 8 Sprint 2 Task 5).

Regression scope: TT-146.

Citations: Phase 8 Sprint 2 Task 5 (UT-8.1.3 binding-order shuffle determinism, TT-146); protects against regression of non-deterministic regression test generation across randomized binding evaluation orders.
"""

from __future__ import annotations

import hashlib
import random
from pathlib import Path
from typing import Any

import pytest

from taketurn.errors import ExpectationStepMissingError
from taketurn.regression import generate_regression
from taketurn.regression.emitter import InstrumentTarget, WindowTarget
from taketurn.regression.expectations import ExpectationSet, StepStatusExpectation
from taketurn.regression.generator import GenerationResult
from taketurn.sequence.catalog import RunCatalog
from tests.fixtures.run_seed import seed_replay_package
from tests.fixtures.spy_replay_doubles import SpyInstrumentationProvider

_SEEDS: tuple[int, ...] = (1, 2, 3, 42, 999)


def _seed_test_package(tmp_path: Path) -> tuple[Any, str, str]:
    """Seed an isolated replay package and return its store, run id, and spy label.

    Args:
        tmp_path: Pytest-provided isolated directory for test storage.

    Returns:
        Tuple of the storage manager, the seeded run id, and the spy label.
    """
    store = seed_replay_package(
        tmp_path=tmp_path / "storage",
        run_id="run_abcdef000010",
        spy=SpyInstrumentationProvider(),
        target_key="win_main",
    )
    spy = SpyInstrumentationProvider()
    return store, "run_abcdef000010", spy.label


def _build_valid_targets(spy_label: str) -> tuple[WindowTarget, InstrumentTarget]:
    """Build the valid window and instrument targets for the seeded package.

    Args:
        spy_label: Binding reference label of the seeded spy provider.

    Returns:
        Tuple of the window target and the instrument target.
    """
    return (
        WindowTarget(binding_ref="win_main", title="Seed Window"),
        InstrumentTarget(binding_ref=spy_label, connection_name="loopback"),
    )


def _build_valid_expectations() -> ExpectationSet:
    """Build the valid single-step expectation set for the seeded package.

    Returns:
        Expectation set asserting step 1 completed with status ok.
    """
    return ExpectationSet(items=(StepStatusExpectation(step=1, status="ok"),))


def test_generator_shuffle_determinism_ut_8_1_3(tmp_path: Path) -> None:
    # Arrange
    store, run_id, spy_label = _seed_test_package(tmp_path)
    pkg = RunCatalog(store).load(run_id)
    targets_original = _build_valid_targets(spy_label)
    expectations = _build_valid_expectations()
    baseline_dir = tmp_path / "baseline"
    baseline_dir.mkdir(parents=True, exist_ok=True)
    baseline_file = baseline_dir / "test_baseline_regression.py"
    # Act
    baseline_result = generate_regression(
        run=pkg,
        expectations=expectations,
        targets=targets_original,
        output_path=baseline_file,
        storage=store,
    )
    assert isinstance(baseline_result, GenerationResult)
    baseline_disk_bytes = baseline_file.read_bytes()
    # Assert
    assert baseline_result.source.encode("utf-8") == baseline_disk_bytes
    assert len(baseline_result.source) > 0
    assert baseline_result.step_count >= 1
    # Act & Assert permutations
    reversed_targets = tuple(reversed(targets_original))
    cases: list[tuple[str, tuple[Any, ...]]] = [("reversed", reversed_targets)]
    for seed in _SEEDS:
        rng = random.Random(seed)
        shuffled = list(targets_original)
        rng.shuffle(shuffled)
        cases.append((f"seed_{seed}", tuple(shuffled)))
    for run_label, current_targets in cases:
        perm_dir = tmp_path / f"out_{run_label}"
        perm_dir.mkdir(parents=True, exist_ok=True)
        perm_file = perm_dir / f"test_{run_label}_regression.py"
        current_result = generate_regression(
            run=pkg,
            expectations=expectations,
            targets=current_targets,
            output_path=perm_file,
            storage=store,
        )
        current_disk_bytes = perm_file.read_bytes()
        assert (
            current_result.source == baseline_result.source
        ), f"Generated source differs when targets are provided in {run_label} order"
        assert (
            current_disk_bytes == baseline_disk_bytes
        ), f"On-disk file bytes differ when targets are provided in {run_label} order"
        assert (
            hashlib.sha256(current_disk_bytes).hexdigest()
            == hashlib.sha256(baseline_disk_bytes).hexdigest()
        )
        assert current_result.step_count == baseline_result.step_count


def test_generator_duplicate_binding_key_refusal(tmp_path: Path) -> None:
    # Arrange
    store, run_id, spy_label = _seed_test_package(tmp_path)
    pkg = RunCatalog(store).load(run_id)
    expectations = _build_valid_expectations()
    win_1 = WindowTarget(binding_ref="win_main", title="Seed Window")
    win_2 = WindowTarget(binding_ref="win_main", title="Seed Window")
    inst = InstrumentTarget(binding_ref=spy_label, connection_name="loopback")
    out_file = tmp_path / "test_refusal_regression.py"
    duplicate_targets = (win_1, win_2, inst)
    # Act & Assert
    with pytest.raises(ExpectationStepMissingError) as exc_info:
        generate_regression(
            run=pkg,
            expectations=expectations,
            targets=duplicate_targets,
            output_path=out_file,
            storage=store,
        )
    assert exc_info.value.code == "TT-152"
    assert exc_info.value.binding_ref == "win_main"
    reason = exc_info.value.reason.lower()
    assert "duplicate" in reason or "already" in reason
    assert (
        not out_file.exists()
    ), "No output file should be written when duplicate targets are provided"


def test_generator_duplicate_binding_key_permutations(tmp_path: Path) -> None:
    # Arrange
    store, run_id, spy_label = _seed_test_package(tmp_path)
    pkg = RunCatalog(store).load(run_id)
    expectations = _build_valid_expectations()
    win_a = WindowTarget(binding_ref="win_main", title="Seed Window")
    win_b = WindowTarget(binding_ref="win_main", title="Seed Window")
    inst = InstrumentTarget(binding_ref=spy_label, connection_name="loopback")
    permutations: tuple[tuple[Any, ...], ...] = (
        (win_a, win_b, inst),
        (win_a, inst, win_b),
        (inst, win_a, win_b),
    )
    # Act & Assert
    for index, perm in enumerate(permutations):
        out_file = tmp_path / f"test_perm_{index}_regression.py"
        with pytest.raises(ExpectationStepMissingError) as exc_info:
            generate_regression(
                run=pkg,
                expectations=expectations,
                targets=perm,
                output_path=out_file,
                storage=store,
            )
        assert exc_info.value.code == "TT-152"
        assert exc_info.value.binding_ref == "win_main"
        assert (
            not out_file.exists()
        ), f"Output file must not be created on duplicate failure in permutation {index}"
