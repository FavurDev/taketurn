"""Run-package timestamp determinism under ManualClock (Phase 9 Sprint 2 Task 7).

Verifies that two independent record-to-persist runs with identical seeds and
inputs under ``ManualClock``-derived timestamps produce identical persisted
timestamps (manifest, steps, timeline) and byte-identical part files.

TD-607 coverage sources timestamps via the ``TAKETURN_EVIDENCE_TIMESTAMP``
seam (``get_evidence_timestamp``) and compares the contracted part files as
on-disk bytes across two independent persist runs.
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

import json

import pytest
from probes.spikes._contract import get_evidence_timestamp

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


def _build_package_with_seam(
    clock: ManualClock, run_id: str, started_utc: str, ended_utc: str
) -> RunPackage:
    """Build a package with seam-sourced timestamps and clock-derived steps."""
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
        started_utc,
        timeline=(
            TimelineEvent(t_ms=start_a, index=0, operation_id="op_0001", event="start"),
            TimelineEvent(t_ms=end_a, index=0, operation_id="op_0001", event="end"),
            TimelineEvent(t_ms=start_b, index=1, operation_id="op_0002", event="start"),
            TimelineEvent(t_ms=end_b, index=1, operation_id="op_0002", event="end"),
        ),
        ended_utc=ended_utc,
    )


def test_run_package_persisted_bytes_identical_under_timestamp_seam(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange: seam timestamp and two independently built packages.
    fixed_ts = "2026-10-05T12:00:00+00:00"
    run_id = "run_de7e000100aa"
    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", fixed_ts)
    seam_started_utc = get_evidence_timestamp()
    seam_ended_utc = get_evidence_timestamp()
    assert seam_started_utc == fixed_ts
    assert seam_ended_utc == fixed_ts
    clock_a = ManualClock(current_ms=1000)
    clock_b = ManualClock(current_ms=1000)
    pkg_a = _build_package_with_seam(clock_a, run_id, seam_started_utc, seam_ended_utc)
    pkg_b = _build_package_with_seam(clock_b, run_id, seam_started_utc, seam_ended_utc)
    root_a = tmp_path / "storage_root_a"
    root_b = tmp_path / "storage_root_b"
    # Act: persist each package to its own storage root.
    rel_a = RunPackageWriter(StorageManager(root_a)).write(
        pkg_a, EvidencePolicy(retention="always")
    )
    rel_b = RunPackageWriter(StorageManager(root_b)).write(
        pkg_b, EvidencePolicy(retention="always")
    )
    assert rel_a == "runs/run_de7e000100aa"
    assert rel_b == "runs/run_de7e000100aa"
    # Assert: the four contracted part files are byte-identical on disk.
    part_filenames = ("manifest.json", "operations.json", "steps.json", "timeline.json")
    for filename in part_filenames:
        path_a = root_a / str(rel_a) / filename
        path_b = root_b / str(rel_b) / filename
        assert path_a.is_file()
        assert path_b.is_file()
        assert path_a.read_bytes() == path_b.read_bytes()
    manifest_json = json.loads((root_a / str(rel_a) / "manifest.json").read_bytes().decode("utf-8"))
    assert manifest_json["started_utc"] == fixed_ts
    assert manifest_json["ended_utc"] == fixed_ts
    assert manifest_json["run_id"] == run_id
    assert manifest_json["session_id"] == "ses_determin0001"


def test_run_package_manifest_seam_timestamp_alignment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange: distinct seam timestamp, single package build.
    fixed_ts = "2026-10-05T15:30:45+00:00"
    monkeypatch.setenv("TAKETURN_EVIDENCE_TIMESTAMP", fixed_ts)
    ts = get_evidence_timestamp()
    assert ts == fixed_ts
    clock = ManualClock(current_ms=5000)
    pkg = _build_package_with_seam(clock, "run_de7e000100aa", ts, ts)
    store_root = tmp_path / "store_manifest"
    # Act: persist and read the manifest bytes.
    rel = RunPackageWriter(StorageManager(store_root)).write(
        pkg, EvidencePolicy(retention="always")
    )
    assert rel == "runs/run_de7e000100aa"
    manifest_bytes = (store_root / str(rel) / "manifest.json").read_bytes()
    manifest_json = json.loads(manifest_bytes.decode("utf-8"))
    # Assert: manifest timestamps match the seam value.
    assert manifest_json["started_utc"] == fixed_ts
    assert manifest_json["ended_utc"] == fixed_ts
    assert manifest_json["status"] == "completed"
