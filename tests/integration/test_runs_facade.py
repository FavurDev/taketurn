"""Green-phase integration suite for tt.runs facade (Phase 7 Sprint 2 Task 6).

Headless, deterministic, FakeTarget-only; AAA-structured.

Implementation note: run packages are seeded through RunPackageWriter with
RUN_ID_PATTERN-conforming ids (mirroring tests/unit/test_run_catalog.py).
The facade delegates 1:1 to the underlying RunCatalog and is fully
exercised below across listing, loading, and error boundaries.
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
from tests.fixtures.fake_target import FakeTarget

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


def _ok_step(target_key: str = "target_comp_1") -> StepResult:
    """Build the single ok step matching _interaction()."""
    return StepResult(
        operation_id="op_0001",
        index=0,
        family="window",
        verb="click",
        status="ok",
        started_ms=10,
        ended_ms=40,
        value={
            "status": "ok",
            "op": "click",
            "target_key": target_key,
            "echo": {"x": 10, "y": 20},
            "marker": "execute:click:1",
            "call_index": 1,
        },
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
    target_key: str = "target_comp_1",
) -> RunPackage:
    """Persist one package under tmp_path/store and return it."""
    steps = (_ok_step(target_key=target_key),) if status == "completed" else (_failed_step(),)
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


def test_runs_facade_replay_into_new_session_success(tmp_path: Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        _seed_package(tmp_path, "run_aaaaaaaa0001", "2026-10-03T12:00:00+00:00", "completed")
        session_id = tt.sessions.create(FakeTarget(target_key="target_new_1"))
        # Act
        result = _runs(tt).replay("run_aaaaaaaa0001", session_id=session_id)
        # Assert
        assert isinstance(result, SequenceResult)
        assert result.status == "completed"
        assert len(result.steps) == 1
        assert result.run_id != "run_aaaaaaaa0001"
        assert getattr(result, "source_run_id", None) == "run_aaaaaaaa0001"
        summaries = _runs(tt).list()
        replay_summary = next((s for s in summaries if s.run_id == result.run_id), None)
        assert replay_summary is not None
        assert replay_summary.source_run_id == "run_aaaaaaaa0001"
    finally:
        tt.shutdown()


def test_runs_facade_replay_into_attached_session_success(tmp_path: Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        _seed_package(tmp_path, "run_aaaaaaaa0002", "2026-10-03T12:00:00+00:00", "completed")
        session_id = tt.sessions.attach(FakeTarget(target_key="target_attached_1"))
        # Act
        result = _runs(tt).replay("run_aaaaaaaa0002", session_id=session_id)
        # Assert
        assert result.status == "completed"
        assert result.source_run_id == "run_aaaaaaaa0002"
        assert _runs(tt).load(result.run_id).source_run_id == "run_aaaaaaaa0002"
    finally:
        tt.shutdown()


def test_runs_facade_replay_accepts_run_package_instance(tmp_path: Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        _seed_package(tmp_path, "run_aaaaaaaa0001", "2026-10-03T12:00:00+00:00", "completed")
        pkg = _runs(tt).load("run_aaaaaaaa0001")
        session_id = tt.sessions.create(FakeTarget(target_key="target_new_2"))
        # Act
        result = _runs(tt).replay(pkg, session_id=session_id)
        # Assert
        assert result.status == "completed"
        assert result.source_run_id == pkg.run_id
    finally:
        tt.shutdown()


def test_runs_facade_compare_equivalent_runs(tmp_path: Path) -> None:
    # Arrange
    from taketurn.sequence.replay import ReplayComparison

    tt = _make_tt(tmp_path)
    try:
        _seed_package(tmp_path, "run_cccccccc0001", "2026-10-03T12:00:00+00:00", "completed")
        sid = tt.sessions.create(FakeTarget(target_key="target_comp_1"))
        replay_result = _runs(tt).replay("run_cccccccc0001", session_id=sid)
        # Act
        comparison = _runs(tt).compare("run_cccccccc0001", replay_result.run_id)
        # Assert
        assert isinstance(comparison, ReplayComparison)
        assert comparison.equivalent is True
        assert comparison.original_run_id == "run_cccccccc0001"
        assert comparison.replay_run_id == replay_result.run_id
        assert len(comparison.differences) == 0
    finally:
        tt.shutdown()


def test_runs_facade_compare_accepts_objects(tmp_path: Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        _seed_package(
            tmp_path,
            "run_cccccccc0001",
            "2026-10-03T12:00:00+00:00",
            "completed",
            target_key="target_comp_2",
        )
        orig_pkg = _runs(tt).load("run_cccccccc0001")
        sid = tt.sessions.create(FakeTarget(target_key="target_comp_2"))
        replay_result = _runs(tt).replay(orig_pkg, session_id=sid)
        # Act
        comparison = _runs(tt).compare(orig_pkg, replay_result)
        # Assert
        assert comparison.equivalent is True
        assert comparison.original_run_id == orig_pkg.run_id
        assert comparison.replay_run_id == replay_result.run_id
    finally:
        tt.shutdown()


def test_runs_facade_replay_unknown_run_id_propagates_tt145(tmp_path: Path) -> None:
    # Arrange
    from taketurn.errors import RunNotFoundError

    tt = _make_tt(tmp_path)
    try:
        session_id = tt.sessions.create(FakeTarget(target_key="target_fail_1"))
        # Act & Assert
        with pytest.raises(RunNotFoundError) as exc_info:
            _runs(tt).replay("run_nonexistent99", session_id=session_id)
        assert exc_info.value.code == "TT-145"
        assert exc_info.value.run_id == "run_nonexistent99"
    finally:
        tt.shutdown()


def test_runs_facade_replay_unknown_session_id_propagates_tt080(tmp_path: Path) -> None:
    # Arrange
    from taketurn.errors import SessionNotFoundError

    tt = _make_tt(tmp_path)
    try:
        _seed_package(tmp_path, "run_dddddddd0001", "2026-10-03T12:00:00+00:00", "completed")
        # Act & Assert
        with pytest.raises(SessionNotFoundError) as exc_info:
            _runs(tt).replay("run_dddddddd0001", session_id="ses_nonexistent88")
        assert exc_info.value.code == "TT-080"
    finally:
        tt.shutdown()


def test_runs_facade_replay_corrupt_package_propagates_tt144_at_load(tmp_path: Path) -> None:
    # Arrange
    from taketurn.errors import RunPackageCorruptError

    tt = _make_tt(tmp_path)
    try:
        corrupt_dir = tmp_path / "store" / "runs" / "run_abcdef000099"
        corrupt_dir.mkdir(parents=True, exist_ok=True)
        (corrupt_dir / "manifest.json").write_text("INVALID_JSON_CONTENT", encoding="utf-8")
        session_id = tt.sessions.create(FakeTarget(target_key="target_corrupt_1"))
        # Act & Assert
        with pytest.raises(RunPackageCorruptError) as exc_info:
            _runs(tt).replay("run_abcdef000099", session_id=session_id)
        assert exc_info.value.code == "TT-144"
    finally:
        tt.shutdown()


def test_runs_facade_compare_unlinked_runs_raises_value_error(tmp_path: Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        _seed_package(tmp_path, "run_aaaaaaaa0011", "2026-10-03T12:00:00+00:00", "completed")
        _seed_package(tmp_path, "run_aaaaaaaa0012", "2026-10-03T12:00:00+00:00", "completed")
        # Act & Assert
        with pytest.raises(ValueError, match="replay run does not link to original run_id"):
            _runs(tt).compare("run_aaaaaaaa0011", "run_aaaaaaaa0012")
    finally:
        tt.shutdown()
