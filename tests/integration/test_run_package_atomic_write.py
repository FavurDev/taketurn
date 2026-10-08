"""Atomic-write no-partial-package proof for RunPackageWriter (Phase 9 Sprint 2 Task 7).

Fault-injection suite verifying that an injected ``StorageManager.write_json``
failure mid-write raises ``EvidenceWriteError`` (TT-126) and leaves zero
partial package files on disk.
"""

# CHANGELOG:
# - Phase 9 Sprint 2 Task 7 (T7 TD-GP7-3 closure): Created atomic-write no-partial-package proof suite.

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

import pytest

from taketurn.artifacts import StorageManager
from taketurn.errors import EvidenceWriteError
from taketurn.sequence.evidence import RunPackageWriter
from taketurn.sequence.model import (
    EvidencePolicy,
    Interaction,
    Operation,
    RecordingPolicy,
    SequenceLimits,
)
from taketurn.sequence.package import PackageBuilder, RunPackage, TimelineEvent
from taketurn.sequence.results import SequenceResult, StepResult

_RUN_ID = "run_a70c000100aa"


def _package() -> RunPackage:
    """Build a complete package with operations, steps, and timeline."""
    interaction = Interaction(
        interaction_id="int_a70c000100aa",
        session_id="ses_atomic000001",  # type: ignore[arg-type]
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
    result = SequenceResult(
        interaction_id="int_a70c000100aa",
        run_id=_RUN_ID,
        session_id="ses_atomic000001",  # type: ignore[arg-type]
        status="completed",
        steps=(
            StepResult(
                operation_id="op_0001",
                index=0,
                family="window",
                verb="click",
                status="ok",
                started_ms=10,
                ended_ms=40,
            ),
        ),
        failing_operation_id=None,
        failing_index=None,
    )
    return PackageBuilder.build(
        interaction,
        result,
        "2026-10-05T12:00:00+00:00",
        timeline=(
            TimelineEvent(t_ms=10, index=0, operation_id="op_0001", event="start"),
            TimelineEvent(t_ms=40, index=0, operation_id="op_0001", event="end"),
        ),
        ended_utc="2026-10-05T12:00:05+00:00",
    )


class FaultyMidWriteStorageManager(StorageManager):
    """Raise OSError when writing a chosen part file, recording all attempts."""

    def __init__(self, root: Path | str, fail_target: str) -> None:
        """Initialize with the failing part-file suffix."""
        self.recorded: list[str] = []
        self.fail_target = fail_target
        super().__init__(root)

    def write_json(self, relative_path: Path | str, payload: Mapping[str, object]) -> Path:
        """Record the attempt, fail on the target, else delegate."""
        rel = relative_path if isinstance(relative_path, str) else relative_path.as_posix()
        self.recorded.append(rel)
        if rel.endswith(self.fail_target):
            raise OSError("Injected storage failure mid-write")
        return super().write_json(relative_path, payload)


def _assert_zero_partials(store: StorageManager, run_rel_dir: str, root: Path) -> None:
    """Assert no partial package files remain via store listing and disk walk."""
    assert store.list_json(run_rel_dir) == []
    run_dir = root / run_rel_dir
    on_disk: list[str] = []
    if run_dir.exists():
        on_disk = sorted(p.name for p in run_dir.iterdir() if p.is_file())
    assert on_disk == []
    for part in ("manifest.json", "operations.json", "steps.json", "timeline.json"):
        assert (root / run_rel_dir / part).exists() is False


def test_atomic_write_failure_mid_write_leaves_zero_partial_files(tmp_path: Path) -> None:
    # Arrange: faulty store failing on timeline.json (middle document).
    root = tmp_path / "storage"
    store = FaultyMidWriteStorageManager(root, "timeline.json")
    writer = RunPackageWriter(store)
    pkg = _package()
    policy = EvidencePolicy(retention="always")
    run_rel_dir = "runs/" + pkg.run_id
    # Act + Assert: TT-126 raised.
    with pytest.raises(EvidenceWriteError) as exc_info:
        writer.write(pkg, policy)
    assert exc_info.value.code == "TT-126"
    # Assert: operations.json and steps.json were attempted before the fault.
    assert any(p.endswith("operations.json") for p in store.recorded)
    assert any(p.endswith("steps.json") for p in store.recorded)
    # Assert: zero partial files remain on disk.
    _assert_zero_partials(store, run_rel_dir, root)


def test_atomic_write_failure_on_manifest_leaves_zero_partial_files(tmp_path: Path) -> None:
    # Arrange: faulty store failing on manifest.json (final document).
    root = tmp_path / "storage"
    store = FaultyMidWriteStorageManager(root, "manifest.json")
    writer = RunPackageWriter(store)
    pkg = _package()
    policy = EvidencePolicy(retention="always")
    run_rel_dir = "runs/" + pkg.run_id
    # Act + Assert: TT-126 raised.
    with pytest.raises(EvidenceWriteError) as exc_info:
        writer.write(pkg, policy)
    assert exc_info.value.code == "TT-126"
    # Assert: all five part documents were attempted before manifest.
    for part in (
        "operations.json",
        "steps.json",
        "timeline.json",
        "instrumentation.json",
        "diagnostics.json",
    ):
        assert any(p.endswith(part) for p in store.recorded), part
    # Assert: zero partial documents remain on disk.
    _assert_zero_partials(store, run_rel_dir, root)
