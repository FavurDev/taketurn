# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup
"""Headless TDD red-phase suite for N1 per-move key/capture interleaving (Sprint 3 round-3).

Tests only — no production changes. Fake facade records a unified press/capture
event log; stub capturer returns distinct bytes per label.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import spikes.s6_per_move_capture as s6


class FakeCaptureFacade:
    """Builder-seam stub facade with unified press/capture-resolve event log."""

    def __init__(self, moves: int = 8, capturer=None) -> None:
        self.events: list[tuple[str, str]] = []
        self.sent_keys: list[str] = []
        self.shot_labels: list[str] = []
        self._moves = moves
        self._capturer = capturer
        self._chunk_count = 0

    def _make_result(self, labels: list[str]):
        facade = self

        class _Step:
            def __init__(self, ref: str) -> None:
                self.artifact_ref = ref

        class _Result:
            def __init__(self) -> None:
                facade._chunk_count += 1
                self.run_id = f"run-{facade._chunk_count}"
                self.steps = tuple(_Step(f"frames/{lb}.png") for lb in labels)
                self.move_labels = list(labels)

        return _Result()

    def _capturer_for(self, label: str):
        # Arrange hook: capture-bytes resolution logs a capture event.
        self.events.append(("capture", label))
        if self._capturer is not None:
            return self._capturer(label)
        return None

    def interact(self, session_id: str = "", **kw):
        facade = self

        class _Win:
            def key(self, key: str, **k):
                # Derive label from press order (move-NNNNN).
                idx = len([e for e in facade.events if e[0] == "press"]) + 1
                label = f"move-{idx:05d}"
                facade.events.append(("press", label))
                facade.sent_keys.append(str(key))
                return {"op": "key"}

        class _Obs:
            def screenshot(self, label: str | None = None, **k):
                facade.shot_labels.append(str(label))
                return {"op": "screenshot"}

        class _Builder:
            def __init__(self) -> None:
                self.window = _Win()
                self.observe = _Obs()

            def run(self):
                return self

        return _Builder()

    def execute(self, interaction):
        labels = list(self.shot_labels)
        self.shot_labels = []
        return self._make_result(labels)

    def shutdown(self, **kw):
        return None


def _distinct_capturer(label: str) -> bytes:
    # Arrange: distinct bytes per label (label encoded into payload).
    digest = hashlib.sha256(label.encode()).digest()
    return b"PNG:" + label.encode() + b":" + digest


def test_ordering_key_precedes_capture_per_move(tmp_path: Path) -> None:
    # Arrange
    facade = FakeCaptureFacade(moves=8, capturer=_distinct_capturer)
    run = s6.PerMoveCaptureRun(
        facade,
        moves=8,
        out_dir=tmp_path,
        frame_capturer=facade._capturer_for,
    )
    # Act
    run.run()
    # Assert: strict per-move interleaving press(i), capture(i).
    labels = [f"move-{i:05d}" for i in range(1, 9)]
    expected: list[tuple[str, str]] = []
    for lb in labels:
        expected.append(("press", lb))
        expected.append(("capture", lb))
    assert facade.events == expected, f"op order not interleaved: {facade.events}"


def test_distinct_frame_hash_stub_capturer(tmp_path: Path) -> None:
    # Arrange
    facade = FakeCaptureFacade(moves=8, capturer=_distinct_capturer)
    run = s6.PerMoveCaptureRun(
        facade,
        moves=8,
        out_dir=tmp_path,
        frame_capturer=facade._capturer_for,
    )
    # Act
    run.run()
    result = s6.assert_distinct_frame_hashes(tmp_path / "s6_frames", min_distinct=8)
    # Assert
    assert result.passed is True
    assert result.distinct_hash_count == 8


def test_assert_gate_fails_on_collapse(tmp_path: Path) -> None:
    # Arrange
    frames = tmp_path / "frames"
    frames.mkdir()
    for i in range(1, 11):
        payload = f"variant-{(i % 4)}".encode()
        (frames / f"move-{i:05d}.png").write_bytes(payload)
    # Act
    result = s6.assert_distinct_frame_hashes(frames, min_distinct=8)
    # Assert
    assert result.passed is False
    assert result.distinct_hash_count == 4
    assert len(result.duplicate_label_groups) > 0


def test_assert_gate_passes_on_distinct(tmp_path: Path) -> None:
    # Arrange
    frames = tmp_path / "frames"
    frames.mkdir()
    for i in range(1, 11):
        (frames / f"move-{i:05d}.png").write_bytes(f"unique-{i}".encode())
    # Act
    result = s6.assert_distinct_frame_hashes(frames, min_distinct=8)
    # Assert
    assert result.passed is True
    assert result.distinct_hash_count == 10


def test_assert_gate_reports_noop(tmp_path: Path) -> None:
    # Arrange: genuine no-op run — all frames identical.
    frames = tmp_path / "frames"
    frames.mkdir()
    for i in range(1, 11):
        (frames / f"move-{i:05d}.png").write_bytes(b"same-board")
    # Act
    result = s6.assert_distinct_frame_hashes(frames, min_distinct=8)
    # Assert
    assert result.passed is False
    assert "no-op" in result.report.lower()


def test_assert_gate_empty_dir_fails(tmp_path: Path) -> None:
    # Arrange
    frames = tmp_path / "frames"
    frames.mkdir()
    # Act
    result = s6.assert_distinct_frame_hashes(frames, min_distinct=1)
    # Assert
    assert result.passed is False
    assert result.total_frames == 0


def test_invariants_preserved_after_restructure(tmp_path: Path) -> None:
    # Arrange
    from tests.spikes.test_s6_capture import _stub_facade, fake_proc_factory

    stub = _stub_facade(moves=1000)
    run = s6.PerMoveCaptureRun(
        turn=stub, moves=1000, out_dir=tmp_path, proc_factory=fake_proc_factory
    )
    # Act
    summary = run.run()
    # Assert
    assert summary.chunk_run_ids == ["run-1", "run-2", "run-3", "run-4"]
    rows = (tmp_path / "s6_metrics.csv").read_text(encoding="utf-8").splitlines()
    assert len(rows) - 1 == 10
    import json

    lines = (tmp_path / "frames.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1000
    labels = [json.loads(line)["label"] for line in lines]
    assert labels[0] == "move-00001" and labels[-1] == "move-01000"
    assert list(tmp_path.glob("*.tmp")) == []
