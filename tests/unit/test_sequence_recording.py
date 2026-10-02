"""Red-phase unit tests for FrameRecorder, VideoBackend, NullVideoBackend, VideoOutcome (Task 2).

Headless, deterministic: FakeTarget + ManualClock + tmp_path only. No GUI,
no timing dependencies. All tests FAIL red until recording.py / results.py /
executor.py additions land (missing taketurn.sequence.recording module).
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path

import pytest

from taketurn.artifacts import StorageManager
from taketurn.capabilities import CapabilityGate
from taketurn.config import RuntimeConfig
from taketurn.models import SessionId
from taketurn.runtime import AsyncRuntime
from taketurn.sequence.builder import InteractionBuilder
from taketurn.sequence.dispatch import DispatchOutcome, RunContext
from taketurn.sequence.executor import SequenceExecutor
from taketurn.sequence.model import Operation, RecordingPolicy
from taketurn.sequence.recording import (
    NullVideoBackend,
    VideoAvailability,
    VideoOutcome,
)
from taketurn.sequence.results import CleanupIssue
from taketurn.session import SessionRegistry
from taketurn.timing import Clock, SystemClock
from tests.fixtures.fake_target import FakeTarget
from tests.fixtures.manual_clock import ManualClock

CADENCE_PATH = "probes/spikes/reports/spike_a/a2_single_session.json"


def _make_registry(tmp_path: Path) -> tuple[SessionRegistry, FakeTarget, SessionId]:
    # Arrange helper mirroring test_sequence_executor.py conventions.
    storage = StorageManager(RuntimeConfig(storage_root=tmp_path))
    runtime = AsyncRuntime()
    registry = SessionRegistry(
        storage_manager=storage,
        runtime=runtime,
        coordinator=None,
        capability_gate=CapabilityGate(),
        clock=SystemClock(),
    )
    target = FakeTarget()
    sid = registry.attach(target)
    return registry, target, sid


def _executor(registry: SessionRegistry, clock: Clock | None = None) -> SequenceExecutor:
    # Arrange helper mirroring test_sequence_executor.py conventions.
    coordinator = registry._coordinator
    assert coordinator is not None
    return SequenceExecutor(
        sessions=registry,
        coordinator=coordinator,
        clock=clock if clock is not None else SystemClock(),
        runtime=registry._runtime,
        instrument=None,
    )


class TestVideoOutcomeValidationMatrix:
    def test_video_outcome_construction_validation_matrix(self, tmp_path: Path) -> None:
        # Arrange
        zero_file = tmp_path / "empty.mp4"
        zero_file.write_bytes(b"")
        valid_file = tmp_path / "clip.mp4"
        valid_file.write_bytes(b"\x00\x01\x02")
        # Act / Assert: recorded with missing/empty/zero-byte path -> ValueError.
        with pytest.raises(ValueError):
            VideoOutcome(status="recorded", path=None)
        with pytest.raises(ValueError):
            VideoOutcome(status="recorded", path="")
        with pytest.raises(ValueError):
            VideoOutcome(status="recorded", path=str(tmp_path / "non_existent_file.mp4"))
        with pytest.raises(ValueError):
            VideoOutcome(status="recorded", path=str(zero_file))
        # Act / Assert: valid recorded + unavailable variants + not_requested.
        recorded = VideoOutcome(status="recorded", path=str(valid_file))
        assert recorded.path == str(valid_file)
        with pytest.raises(ValueError):
            VideoOutcome(status="unavailable", reason="")
        unavailable = VideoOutcome(status="unavailable", reason="ADR-609 citation")
        assert unavailable.reason == "ADR-609 citation"
        not_requested = VideoOutcome(status="not_requested")
        assert not_requested.status == "not_requested"
        with pytest.raises(AttributeError):
            object.__setattr__(recorded, "status", "unavailable")


class TestNullVideoBackendHonesty:
    def test_null_video_backend_honesty_and_citation(self) -> None:
        # Arrange
        backend = NullVideoBackend()
        # Act
        availability = backend.probe()
        backend.start("runs/run_test")
        outcome = backend.stop()
        # Assert
        assert availability.available is False
        assert availability.backend is None
        assert "ADR-609" in availability.reason
        assert CADENCE_PATH in availability.reason
        assert outcome.status == "unavailable"
        assert outcome.reason == availability.reason
        assert outcome.path is None


class RaisingVideoBackend:
    def probe(self) -> VideoAvailability:
        # Arrange double: probe claims available so start/stop are exercised.
        return VideoAvailability(available=True, backend="raising", reason="")

    def start(self, run_dir: str) -> None:
        raise RuntimeError("backend exploded")

    def stop(self) -> VideoOutcome:
        raise RuntimeError("backend stop failed")


class TestRaisingBackendIsolation:
    def test_raising_video_backend_isolated_with_cleanup_issue(self, tmp_path: Path) -> None:
        # Arrange
        registry, _target, sid = _make_registry(tmp_path)
        executor = _executor(registry, clock=ManualClock())
        executor._video_backend = RaisingVideoBackend()  # type: ignore[assignment]
        builder = InteractionBuilder(session_id=sid)
        builder.window.key("a")
        interaction = builder.run()
        object.__setattr__(
            interaction, "recording", RecordingPolicy(frames=False, video="if_available")
        )
        # Act
        result = executor.run(interaction)
        # Assert
        assert result.status == "completed"
        assert result.video.status == "unavailable"
        assert ("backend exploded" in result.video.reason) or (
            "backend stop failed" in result.video.reason
        )
        assert any(
            isinstance(i, CleanupIssue) and i.stage == "video" for i in result.cleanup_issues
        )
        registry._runtime.shutdown()


class TestFramesBoundariesAndIntervals:
    def test_frames_captured_at_boundaries_and_intervals_under_lock(self, tmp_path: Path) -> None:
        # Arrange
        registry, _target, sid = _make_registry(tmp_path)
        clock = ManualClock()
        executor = _executor(registry, clock=clock)
        builder = InteractionBuilder(session_id=sid)
        builder.window.click(at={"x": 10, "y": 20})
        builder.wait(300)
        builder.window.key("Return")
        interaction = builder.run()
        object.__setattr__(
            interaction, "recording", RecordingPolicy(frames=True, frame_interval_ms=100)
        )
        seen: list[tuple[str, Mapping[str, object]]] = []
        orig_dispatch = executor._dispatcher.dispatch

        async def spy(op: Operation, ctx: RunContext) -> DispatchOutcome:
            seen.append((op.family + "." + op.verb, dict(op.args)))
            return await orig_dispatch(op, ctx)

        executor._dispatcher.dispatch = spy  # type: ignore[method-assign]
        # Act
        result = executor.run(interaction)
        # Assert
        frame_ops = [
            s
            for s in seen
            if s[0] == "observe.screenshot" and "frames/" in str(s[1].get("image_ref", ""))
        ]
        assert len(frame_ops) >= 3
        for _, args in frame_ops:
            assert args.get("detect_stale") is False
        offsets = [s[1].get("image_ref", "") for s in frame_ops]
        assert offsets == sorted(offsets)
        assert len(set(offsets)) == len(offsets)
        assert result.frames_captured >= 3
        registry._runtime.shutdown()


class TestFramesCap:
    def test_frames_capped_at_max_frames_with_warning(self, tmp_path: Path) -> None:
        # Arrange
        registry, _target, sid = _make_registry(tmp_path)
        executor = _executor(registry, clock=ManualClock())
        builder = InteractionBuilder(session_id=sid)
        for _ in range(10):
            builder.window.click(at={"x": 1, "y": 2})
        interaction = builder.run()
        object.__setattr__(interaction, "recording", RecordingPolicy(frames=True, max_frames=3))
        # Act
        result = executor.run(interaction)
        # Assert
        assert result.status == "completed"
        assert result.frames_captured == 3
        index_path = tmp_path / "runs" / result.run_id / "frames" / "index.json"
        data = json.loads(index_path.read_text())
        assert any(
            "max_frames cap exceeded" in str(s.get("reason", "")) for s in data["skipped_frames"]
        )
        registry._runtime.shutdown()


class FailingFrameTarget(FakeTarget):
    async def execute(self, op: str, payload: Mapping[str, object]) -> Mapping[str, object]:
        ref = str(payload.get("image_ref", ""))
        if "frame_000002" in ref:
            from taketurn.errors import StaleFrameRefusalError

            raise StaleFrameRefusalError("frame_000002", "injected TT-014")
        return await super().execute(op, payload)


class TestFrameObserveError:
    def test_frame_observe_error_recorded_as_skipped_and_run_completes(
        self, tmp_path: Path
    ) -> None:
        # Arrange
        storage = StorageManager(RuntimeConfig(storage_root=tmp_path))
        runtime = AsyncRuntime()
        registry = SessionRegistry(
            storage_manager=storage,
            runtime=runtime,
            coordinator=None,
            capability_gate=CapabilityGate(),
            clock=SystemClock(),
        )
        target = FailingFrameTarget()
        sid = registry.attach(target)
        executor = _executor(registry, clock=ManualClock())
        builder = InteractionBuilder(session_id=sid)
        builder.window.key("a")
        builder.window.key("b")
        builder.window.key("c")
        interaction = builder.run()
        object.__setattr__(interaction, "recording", RecordingPolicy(frames=True))
        # Act
        result = executor.run(interaction)
        # Assert
        assert result.status == "completed"
        index_path = tmp_path / "runs" / result.run_id / "frames" / "index.json"
        data = json.loads(index_path.read_text())
        assert any(
            "TT-014" in str(s.get("reason", "")) or "StaleFrame" in str(s.get("reason", ""))
            for s in data["skipped_frames"]
        )
        assert result.frames_captured >= 1
        registry._runtime.shutdown()


class TestFramesIndexJson:
    def test_frames_index_json_written_with_manifest_and_skipped(self, tmp_path: Path) -> None:
        # Arrange
        registry, _target, sid = _make_registry(tmp_path)
        executor = _executor(registry, clock=ManualClock())
        builder = InteractionBuilder(session_id=sid)
        for _ in range(5):
            builder.window.click(at={"x": 3, "y": 4})
        interaction = builder.run()
        object.__setattr__(interaction, "recording", RecordingPolicy(frames=True, max_frames=2))
        # Act
        result = executor.run(interaction)
        # Assert
        index_path = tmp_path / "runs" / result.run_id / "frames" / "index.json"
        assert index_path.exists()
        data = json.loads(index_path.read_text())
        assert data["run_id"] == result.run_id
        assert data["total_frames_captured"] == 2
        assert data["total_frames_skipped"] >= 1
        assert all({"sequence", "offset_ms", "artifact_ref"} <= set(f) for f in data["frames"])
        assert all("reason" in s for s in data["skipped_frames"])
        registry._runtime.shutdown()


class TestRegressionHonestVideoOutcome:
    def test_regression_null_backend_video_outcome_is_honest(self, tmp_path: Path) -> None:
        """Regression: gauntlet-0bf07e4eee61 qa_engineer — dishonest VideoOutcome.

        A run requesting video through the real SequenceExecutor with the real
        NullVideoBackend must report unavailable (never recorded), zero frames,
        and a non-empty reason. Fails if the outcome ever claims recorded
        frames without a backend.
        """
        # Arrange
        registry, _target, sid = _make_registry(tmp_path)
        executor = _executor(registry, clock=ManualClock())
        builder = InteractionBuilder(session_id=sid)
        builder.window.key("a")
        interaction = builder.run()
        object.__setattr__(
            interaction, "recording", RecordingPolicy(frames=False, video="if_available")
        )
        # Act
        result = executor.run(interaction)
        # Assert
        assert result.status == "completed"
        assert result.video.status == "unavailable"
        assert result.video.reason.strip() != ""
        assert result.video.path is None
        assert result.frames_captured == 0
        registry._runtime.shutdown()


class TestExplicitScreenshotPreserved:
    def test_explicit_screenshot_never_replaced_by_frames(self, tmp_path: Path) -> None:
        # Arrange
        registry, _target, sid = _make_registry(tmp_path)
        executor = _executor(registry, clock=ManualClock())
        builder = InteractionBuilder(session_id=sid)
        builder.window.click(at={"x": 50, "y": 50})
        builder.observe.screenshot(label="explicit_shot")
        builder.window.key("Space")
        interaction = builder.run()
        object.__setattr__(interaction, "recording", RecordingPolicy(frames=True))
        # Act
        result = executor.run(interaction)
        # Assert
        explicit = [
            s
            for s in result.steps
            if s.family == "observe" and "frames/" not in str(s.artifact_ref or "")
        ]
        assert len(explicit) >= 1
        assert explicit[0].verb == "screenshot"
        frames = [s for s in result.steps if "frames/" in str(s.artifact_ref or "")]
        assert len(frames) >= 1
        registry._runtime.shutdown()
