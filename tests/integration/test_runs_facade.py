"""Green-phase integration suite for tt.runs facade (Phase 7 Sprint 2 Task 6).

Headless, deterministic, FakeTarget-only; AAA-structured.

Implementation note: run packages are seeded through RunPackageWriter with
RUN_ID_PATTERN-conforming ids (mirroring tests/unit/test_run_catalog.py).
Allocator-generated ids (run_<UTC ts>_<hex> from IdAllocator.new_run_id) do
not match RUN_ID_PATTERN (^run_[0-9a-f]{12,32}$), so executor-persisted runs
are skipped by RunCatalog.list/load with TT-145. That allocator/pattern
mismatch is owned by Task 5 / Phase 6 scope, not by this facade task; the
facade itself delegates 1:1 and is fully exercised below.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from taketurn import TakeTurn
from taketurn.artifacts import StorageManager
from taketurn.sequence.evidence import RunPackageWriter
from taketurn.sequence.model import (
    EvidencePolicy,
    Interaction,
    Operation,
    RecordingPolicy,
    SequenceLimits,
)
from taketurn.sequence.package import PackageBuilder, RunPackage
from taketurn.sequence.results import SequenceResult, StepResult

_INTERACTION_ID = "int_facade765432"
_SESSION_ID = "ses_facade765432"
_ALWAYS = EvidencePolicy(retention="always")


def _make_tt(tmp_path: Path) -> TakeTurn:
    """Build a TakeTurn facade on an isolated storage root."""
    return TakeTurn(storage_root=tmp_path / "store")


def _runs(tt: TakeTurn) -> Any:
    """Reach the tt.runs namespace."""
    return tt.runs


def _interaction() -> Interaction:
    """Build a single-click interaction for package seeding."""
    return Interaction(
        interaction_id=_INTERACTION_ID,
        session_id=_SESSION_ID,  # type: ignore[arg-type]
        operations=(
            Operation(
                operation_id="op_0001",
                position=1,
                family="window",
                verb="click",
                args={"x": 10, "y": 20},
            ),
        ),
        limits=SequenceLimits(),
        evidence=EvidencePolicy(retention="always"),
        recording=RecordingPolicy(),
    )


def _ok_step() -> StepResult:
    """Build the single ok step matching _interaction()."""
    return StepResult(
        operation_id="op_0001",
        index=0,
        family="window",
        verb="click",
        status="ok",
        started_ms=10,
        ended_ms=40,
    )


def _failed_step() -> StepResult:
    """Build the single failed step matching _interaction()."""
    return StepResult(
        operation_id="op_0001",
        index=0,
        family="window",
        verb="click",
        status="failed",
        started_ms=10,
        ended_ms=40,
        error_code="TT-125",
    )


def _seed_package(
    tmp_path: Path,
    run_id: str,
    started_utc: str,
    status: str,
    primary_code: str | None = None,
    primary_class: str | None = None,
    primary_message: str | None = None,
) -> RunPackage:
    """Persist one package under tmp_path/store and return it."""
    steps = (_ok_step(),) if status == "completed" else (_failed_step(),)
    result = SequenceResult(
        interaction_id=_INTERACTION_ID,
        run_id=run_id,
        session_id=_SESSION_ID,  # type: ignore[arg-type]
        status=status,  # type: ignore[arg-type]
        steps=steps,
        failing_operation_id=None if status == "completed" else "op_0001",
        failing_index=None if status == "completed" else 0,
    )
    pkg = PackageBuilder.build(
        _interaction(),
        result,
        started_utc,
        ended_utc="2026-10-03T12:00:05+00:00",
        primary_code=primary_code,
        primary_class=primary_class,
        primary_message=primary_message,
    )
    assert pkg.status == status
    writer = RunPackageWriter(StorageManager(tmp_path / "store"))
    writer.write(pkg, _ALWAYS)
    return pkg


def test_runs_facade_three_run_listing_statuses(tmp_path: Path) -> None:
    # Arrange: completed, failed (TT-125 step failure), cancelled (failed
    # with cancellation diagnostics) seeded out of chronological order.
    tt = _make_tt(tmp_path)
    try:
        _seed_package(tmp_path, "run_000000000001", "2026-10-03T12:00:00+00:00", "completed")
        _seed_package(
            tmp_path,
            "run_000000000002",
            "2026-10-03T10:00:00+00:00",
            "failed",
            primary_code="TT-125",
            primary_class="SequenceStepError",
            primary_message="injected click failure",
        )
        _seed_package(
            tmp_path,
            "run_000000000003",
            "2026-10-03T14:00:00+00:00",
            "failed",
            primary_code="TT-123",
            primary_class="CancelledError",
            primary_message="injected cancellation",
        )
        # Act
        summaries = _runs(tt).list()
        # Assert
        assert len(summaries) == 3
        assert [s.run_id for s in summaries] == [
            "run_000000000002",
            "run_000000000001",
            "run_000000000003",
        ]
        keys = [(s.started_utc, s.run_id) for s in summaries]
        assert keys == sorted(keys)
        by_id = {s.run_id: s for s in summaries}
        assert by_id["run_000000000001"].status == "completed"
        assert by_id["run_000000000002"].status == "failed"
        assert by_id["run_000000000003"].status == "failed"
        assert all(s.package_schema_version == 1 for s in summaries) is True
    finally:
        tt.shutdown()


def test_runs_facade_load_round_trip_public_attributes(tmp_path: Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        _seed_package(tmp_path, "run_abcdef000001", "2026-10-03T12:00:00+00:00", "completed")
        # Act
        pkg = _runs(tt).load("run_abcdef000001")
        # Assert
        assert pkg.run_id == "run_abcdef000001"
        assert pkg.status == "completed"
        assert pkg.package_schema_version == 1
        assert len(pkg.operations) == 1
        assert len(pkg.steps) == 1
    finally:
        tt.shutdown()


def test_runs_facade_load_unknown_id_propagates_tt145(tmp_path: Path) -> None:
    # Arrange
    from taketurn.errors import RunNotFoundError

    tt = _make_tt(tmp_path)
    try:
        # Act & Assert
        with pytest.raises(RunNotFoundError) as exc_info:
            _runs(tt).load("run_99999999aaaa")
        assert exc_info.value.code == "TT-145"
        assert exc_info.value.run_id == "run_99999999aaaa"
    finally:
        tt.shutdown()


def test_runs_facade_load_corrupt_manifest_propagates_tt144(tmp_path: Path) -> None:
    # Arrange
    from taketurn.errors import RunPackageCorruptError

    tt = _make_tt(tmp_path)
    try:
        corrupt_dir = tmp_path / "store" / "runs" / "run_abcdef123456"
        corrupt_dir.mkdir(parents=True, exist_ok=True)
        (corrupt_dir / "manifest.json").write_text("INVALID_JSON_CONTENT", encoding="utf-8")
        # Act & Assert
        with pytest.raises(RunPackageCorruptError) as exc_info:
            _runs(tt).load("run_abcdef123456")
        assert exc_info.value.code == "TT-144"
        assert exc_info.value.part == "manifest"
    finally:
        tt.shutdown()


def test_runs_facade_list_empty_store_returns_empty_tuple(tmp_path: Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        # Act
        summaries = _runs(tt).list()
        # Assert
        assert summaries == ()
    finally:
        tt.shutdown()


def test_runs_facade_list_sorted_by_started_utc(tmp_path: Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        _seed_package(tmp_path, "run_000000000011", "2026-10-03T12:00:00+00:00", "completed")
        _seed_package(tmp_path, "run_000000000012", "2026-10-03T10:00:00+00:00", "completed")
        # Act
        summaries = _runs(tt).list()
        # Assert
        keys = [(s.started_utc, s.run_id) for s in summaries]
        assert keys == sorted(keys)
    finally:
        tt.shutdown()


def test_runs_facade_load_path_traversal_propagates_tt145(tmp_path: Path) -> None:
    # Arrange
    from taketurn.errors import RunNotFoundError

    tt = _make_tt(tmp_path)
    try:
        # Act & Assert
        with pytest.raises(RunNotFoundError) as exc_info:
            _runs(tt).load("../escape")
        assert exc_info.value.code == "TT-145"
    finally:
        tt.shutdown()


def test_runs_facade_cross_instance_storage_isolation(tmp_path: Path) -> None:
    # Arrange
    tt_a = TakeTurn(storage_root=tmp_path / "store_a")
    tt_b = TakeTurn(storage_root=tmp_path / "store_b")
    try:
        # Act
        list_a = _runs(tt_a).list()
        list_b = _runs(tt_b).list()
        # Assert
        assert list_a == ()
        assert list_b == ()
        assert getattr(tt_a, "_runs_facade", None) is not getattr(tt_b, "_runs_facade", None)
    finally:
        tt_a.shutdown()
        tt_b.shutdown()
