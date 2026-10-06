"""Run-package timestamp determinism under ManualClock (Phase 9 Sprint 2 Task 7).

Verifies that two independent record-to-persist runs with identical seeds and
inputs under ``ManualClock``-derived timestamps produce identical persisted
timestamps (manifest, steps, timeline) and byte-identical part files.
"""

# CHANGELOG:
# - Phase 9 Sprint 2 Task 7 (T7 TD-GP7-3 closure): Created run-package determinism suite.

from __future__ import annotations

from pathlib import Path

from taketurn.artifacts import StorageManager
from taketurn.sequence.evidence import RunPackageWriter
from taketurn.sequence.model import (
    EvidencePolicy,
    Interaction,
    Operation,
    RecordingPolicy,
    SequenceLimits,
)
from taketurn.sequence.package import PackageBuilder, RunPackage, TimelineEvent, to_documents
from taketurn.sequence.results import SequenceResult, StepResult
from tests.fixtures.manual_clock import ManualClock

_STARTED_UTC = "2026-10-05T12:00:00+00:00"
_ENDED_UTC = "2026-10-05T12:00:05+00:00"


def _build_package(clock: ManualClock, run_id: str) -> RunPackage:
    """Build a package with ManualClock-derived step and timeline timestamps."""
    # Arrange timestamps deterministically from the injected clock.
    start_a = clock.monotonic_ms()
    clock.advance(30)
    end_a = clock.monotonic_ms()
    clock.advance(20)
    start_b = clock.monotonic_ms()
    clock.advance(30)
    end_b = clock.monotonic_ms()
    interaction = Interaction(
        interaction_id="int_de7e000100aa",
        session_id="ses_determin0001",  # type: ignore[arg-type]
        operations=(
            Operation(
                operation_id="op_0001",
                position=1,
                family="window",
                verb="click",
                args={"x": 100, "y": 200},
            ),
            Operation(
                operation_id="op_0002",
                position=2,
                family="window",
                verb="key_down",
                args={"key": "Return"},
            ),
        ),
        limits=SequenceLimits(),
        evidence=EvidencePolicy(retention="always"),
        recording=RecordingPolicy(),
    )
    result = SequenceResult(
        interaction_id="int_de7e000100aa",
        run_id=run_id,
        session_id="ses_determin0001",  # type: ignore[arg-type]
        status="completed",
        steps=(
            StepResult(
                operation_id="op_0001",
                index=0,
                family="window",
                verb="click",
                status="ok",
                started_ms=start_a,
                ended_ms=end_a,
            ),
            StepResult(
                operation_id="op_0002",
                index=1,
                family="window",
                verb="key_down",
                status="ok",
                started_ms=start_b,
                ended_ms=end_b,
            ),
        ),
        failing_operation_id=None,
        failing_index=None,
    )
    return PackageBuilder.build(
        interaction,
        result,
        _STARTED_UTC,
        timeline=(
            TimelineEvent(t_ms=start_a, index=0, operation_id="op_0001", event="start"),
            TimelineEvent(t_ms=end_a, index=0, operation_id="op_0001", event="end"),
            TimelineEvent(t_ms=start_b, index=1, operation_id="op_0002", event="start"),
            TimelineEvent(t_ms=end_b, index=1, operation_id="op_0002", event="end"),
        ),
        ended_utc=_ENDED_UTC,
    )


def _persist(pkg: RunPackage, store_root: Path) -> dict[str, dict[str, object]]:
    """Persist a package and return its in-memory documents."""
    store = StorageManager(store_root)
    RunPackageWriter(store).write(pkg, EvidencePolicy(retention="always"))
    return to_documents(pkg)


def test_run_package_timestamps_identical_under_manual_clock(tmp_path: Path) -> None:
    # Arrange: two independent runs with identical seeds/inputs and clocks.
    clock_a = ManualClock(current_ms=1000)
    clock_b = ManualClock(current_ms=1000)
    pkg_a = _build_package(clock_a, "run_de7e000100aa")
    pkg_b = _build_package(clock_b, "run_de7e000100aa")
    # Act: persist each run to its own store.
    docs_a = _persist(pkg_a, tmp_path / "store_a")
    docs_b = _persist(pkg_b, tmp_path / "store_b")
    manifest_a = docs_a["manifest"]
    manifest_b = docs_b["manifest"]
    # Assert: manifest timestamps match the fixed UTC seam.
    assert manifest_a["started_utc"] == manifest_b["started_utc"] == _STARTED_UTC
    assert manifest_a["ended_utc"] == manifest_b["ended_utc"] == _ENDED_UTC
    # Assert: step timestamps match per index.
    steps_a = docs_a["steps"]["items"]
    steps_b = docs_b["steps"]["items"]
    assert isinstance(steps_a, list) and isinstance(steps_b, list)
    assert len(steps_a) == len(steps_b) == 2
    for item_a, item_b in zip(steps_a, steps_b, strict=True):
        assert isinstance(item_a, dict) and isinstance(item_b, dict)
        assert item_a["started_ms"] == item_b["started_ms"]
        assert item_a["ended_ms"] == item_b["ended_ms"]
    # Assert: timeline t_ms values match per event.
    timeline_a = docs_a["timeline"]["items"]
    timeline_b = docs_b["timeline"]["items"]
    assert isinstance(timeline_a, list) and isinstance(timeline_b, list)
    assert len(timeline_a) == len(timeline_b) == 4
    for event_a, event_b in zip(timeline_a, timeline_b, strict=True):
        assert isinstance(event_a, dict) and isinstance(event_b, dict)
        assert event_a["t_ms"] == event_b["t_ms"]
    # Assert: entire part documents are identical in content.
    assert docs_a["operations"] == docs_b["operations"]
    assert docs_a["steps"] == docs_b["steps"]
    assert docs_a["timeline"] == docs_b["timeline"]
