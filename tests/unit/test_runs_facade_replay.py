"""Unit tests for RunsFacade.replay/compare (Phase 7 Sprint 3 Task 3).

Complements tests/integration/test_runs_facade.py with mock-based unit
coverage plus the UT-7.3.21 signature contract. Headless, deterministic,
FakeTarget-only; AAA-structured. No nested pytest subprocesses.
"""

from __future__ import annotations

import inspect
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

from taketurn import TakeTurn
from taketurn.errors import RunNotFoundError, RunPackageCorruptError, SessionNotFoundError
from taketurn.sequence.evidence import RunPackageWriter
from taketurn.sequence.model import (
    EvidencePolicy,
    Interaction,
    Operation,
    RecordingPolicy,
    SequenceLimits,
)
from taketurn.sequence.package import PackageBuilder, RunPackage
from taketurn.sequence.replay import ReplayComparison
from taketurn.sequence.results import SequenceResult, StepResult
from tests.fixtures.fake_target import FakeTarget

_INTERACTION_ID = "int_facade765432"
_SESSION_ID = "ses_facade765432"
_ALWAYS = EvidencePolicy(retention="always")


def _make_tt(tmp_path: Path) -> TakeTurn:
    """Build a TakeTurn facade on an isolated storage root."""
    return TakeTurn(storage_root=tmp_path / "store")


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
        evidence=_ALWAYS,
        recording=RecordingPolicy(),
    )


def _steps(*, target_key: str | None = None) -> tuple[StepResult, ...]:
    """Build one ok step result matching _interaction()."""
    value: dict[str, Any] | None = None
    if target_key is not None:
        value = {
            "status": "ok",
            "op": "click",
            "target_key": target_key,
            "echo": {"x": 10, "y": 20},
            "marker": "execute:click:1",
            "call_index": 1,
        }
    return (
        StepResult(
            operation_id="op_0001",
            index=0,
            family="window",
            verb="click",
            status="ok",
            started_ms=10,
            ended_ms=40,
            value=value,
        ),
    )


def _seed_package(
    tmp_path: Path,
    run_id: str,
    *,
    target_key: str | None = None,
) -> RunPackage:
    """Seed a valid completed run package under tmp_path storage."""
    from taketurn.artifacts import StorageManager

    result = SequenceResult(
        interaction_id=_INTERACTION_ID,
        run_id=run_id,
        session_id=_SESSION_ID,  # type: ignore[arg-type]
        status="completed",  # type: ignore[arg-type]
        steps=_steps(target_key=target_key),
        failing_operation_id=None,
        failing_index=None,
    )
    pkg = PackageBuilder.build(
        _interaction(),
        result,
        "2026-10-03T12:00:00+00:00",
        ended_utc="2026-10-03T12:00:05+00:00",
    )
    writer = RunPackageWriter(StorageManager(tmp_path / "store"))
    writer.write(pkg, _ALWAYS)
    return pkg


def test_runs_facade_replay_signature_keyword_only_and_no_bypass() -> None:
    # Arrange
    from taketurn import RunsFacade

    # Act
    params = inspect.signature(RunsFacade.replay).parameters
    # Assert
    assert "session_id" in params
    assert params["session_id"].kind == inspect.Parameter.KEYWORD_ONLY
    assert params["session_id"].default == inspect.Parameter.empty
    for name in params:
        assert name not in (
            "force",
            "skip_check",
            "ignore_drift",
            "bypass",
            "allow_drift",
            "override",
        )


def test_replay_into_new_session_success(tmp_path: Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        _seed_package(tmp_path, "run_aaaaaaaa0001")
        session_id = tt.sessions.create(FakeTarget(target_key="target_new_1"))
        # Act
        result = tt.runs.replay("run_aaaaaaaa0001", session_id=session_id)
        # Assert
        assert isinstance(result, SequenceResult)
        assert result.status == "completed"
        assert len(result.steps) == 1
        assert result.run_id != "run_aaaaaaaa0001"
        assert getattr(result, "source_run_id", None) == "run_aaaaaaaa0001"
        summaries = tt.runs.list()
        replay_summary = next((s for s in summaries if s.run_id == result.run_id), None)
        assert replay_summary is not None
        assert replay_summary.source_run_id == "run_aaaaaaaa0001"
    finally:
        tt.shutdown()


def test_replay_into_attached_session_success(tmp_path: Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        _seed_package(tmp_path, "run_aaaaaaaa0002")
        session_id = tt.sessions.attach(FakeTarget(target_key="target_attached_1"))
        # Act
        result = tt.runs.replay("run_aaaaaaaa0002", session_id=session_id)
        # Assert
        assert result.status == "completed"
        assert result.source_run_id == "run_aaaaaaaa0002"
        assert tt.runs.load(result.run_id).source_run_id == "run_aaaaaaaa0002"
    finally:
        tt.shutdown()


def test_replay_accepts_run_package_instance(tmp_path: Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        _seed_package(tmp_path, "run_aaaaaaaa0001")
        pkg = tt.runs.load("run_aaaaaaaa0001")
        session_id = tt.sessions.create(FakeTarget(target_key="target_new_2"))
        # Act
        with mock.patch.object(tt.runs, "_catalog") as catalog_spy:
            catalog_spy.load.side_effect = AssertionError(
                "catalog.load must not be called for instance"
            )
            result = tt.runs.replay(pkg, session_id=session_id)
        # Assert
        assert result.status == "completed"
        assert result.source_run_id == pkg.run_id
    finally:
        tt.shutdown()


def test_compare_equivalent_runs(tmp_path: Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        _seed_package(tmp_path, "run_cccccccc0001", target_key="target_comp_1")
        sid = tt.sessions.create(FakeTarget(target_key="target_comp_1"))
        replay_result = tt.runs.replay("run_cccccccc0001", session_id=sid)
        # Act
        comparison = tt.runs.compare("run_cccccccc0001", replay_result.run_id)
        # Assert
        assert isinstance(comparison, ReplayComparison)
        assert comparison.equivalent is True
        assert comparison.original_run_id == "run_cccccccc0001"
        assert comparison.replay_run_id == replay_result.run_id
        assert len(comparison.differences) == 0
    finally:
        tt.shutdown()


def test_compare_accepts_objects(tmp_path: Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        _seed_package(tmp_path, "run_cccccccc0001", target_key="target_comp_2")
        orig_pkg = tt.runs.load("run_cccccccc0001")
        sid = tt.sessions.create(FakeTarget(target_key="target_comp_2"))
        replay_result = tt.runs.replay(orig_pkg, session_id=sid)
        # Act
        comparison = tt.runs.compare(orig_pkg, replay_result)
        # Assert
        assert comparison.equivalent is True
        assert comparison.original_run_id == orig_pkg.run_id
        assert comparison.replay_run_id == replay_result.run_id
    finally:
        tt.shutdown()


def test_replay_unknown_run_id_propagates_tt145(tmp_path: Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        session_id = tt.sessions.create(FakeTarget(target_key="target_fail_1"))
        # Act & Assert
        with (
            mock.patch.object(
                tt.runs._catalog, "load", side_effect=RunNotFoundError("run_nonexistent99")
            ) as load_spy,
            pytest.raises(RunNotFoundError) as exc_info,
        ):
            tt.runs.replay("run_nonexistent99", session_id=session_id)
        assert exc_info.value.code == "TT-145"
        assert exc_info.value.run_id == "run_nonexistent99"
        assert load_spy.call_count == 1
    finally:
        tt.shutdown()


def test_replay_unknown_session_id_propagates_tt080(tmp_path: Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        _seed_package(tmp_path, "run_dddddddd0001")
        # Act & Assert
        with (
            mock.patch.object(tt.runs._tt._sequence_executor, "run_async") as exec_spy,  # type: ignore[attr-defined]
            pytest.raises(SessionNotFoundError) as exc_info,
        ):
            tt.runs.replay("run_dddddddd0001", session_id="ses_nonexistent88")
        assert exc_info.value.code == "TT-080"
        exec_spy.assert_not_called()
    finally:
        tt.shutdown()


def test_replay_corrupt_package_propagates_tt144_at_load(tmp_path: Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        corrupt_dir = tmp_path / "store" / "runs" / "run_abcdef000099"
        corrupt_dir.mkdir(parents=True, exist_ok=True)
        (corrupt_dir / "manifest.json").write_text("INVALID_JSON_CONTENT", encoding="utf-8")
        session_id = tt.sessions.create(FakeTarget(target_key="target_corrupt_1"))
        # Act & Assert
        with pytest.raises(RunPackageCorruptError) as exc_info:
            tt.runs.replay("run_abcdef000099", session_id=session_id)
        assert exc_info.value.code == "TT-144"
    finally:
        tt.shutdown()


def test_compare_unlinked_runs_raises_value_error(tmp_path: Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        _seed_package(tmp_path, "run_aaaaaaaa0011")
        _seed_package(tmp_path, "run_aaaaaaaa0012")
        # Act & Assert
        with pytest.raises(ValueError, match="replay run does not link to original run_id"):
            tt.runs.compare("run_aaaaaaaa0011", "run_aaaaaaaa0012")
    finally:
        tt.shutdown()


def test_resolve_package_accepts_sequence_result(tmp_path: Path) -> None:
    # Arrange
    tt = _make_tt(tmp_path)
    try:
        pkg = _seed_package(tmp_path, "run_eeeeeeee0001")
        sid = tt.sessions.create(FakeTarget(target_key="target_resolve_1"))
        replay_result = tt.runs.replay("run_eeeeeeee0001", session_id=sid)
        # Act
        resolved: Any = tt.runs._resolve_package(replay_result)
        # Assert
        assert isinstance(resolved, RunPackage)
        assert resolved.run_id == replay_result.run_id
        assert pkg.run_id == "run_eeeeeeee0001"
    finally:
        tt.shutdown()
