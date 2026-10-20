"""Phase 1 Sprint 3 Task 3 red-phase headless S5 recording probe suite (stub facade)."""

from __future__ import annotations

import argparse
from typing import Any

import pytest
import spikes.s5_recording_probe as probe


class _FakeVideo:
    def __init__(self, status: str = "available") -> None:
        self.status = status


class _FakeStep:
    def __init__(self, artifact_ref: str | None = "shot-1") -> None:
        self.artifact_ref = artifact_ref


class _FakeResult:
    def __init__(
        self, run_id: str | None = "run-1", n_steps: int = 3, video_status: str = "available"
    ) -> None:
        self.run_id = run_id
        self.status = "ok"
        self.steps = [_FakeStep(f"shot-{i}") for i in range(n_steps)]
        self.video = _FakeVideo(video_status)


class _StubObserve:
    def __init__(self, builder: _StubBuilder) -> None:
        self._builder = builder

    def screenshot(self, label: str = "") -> None:
        self._builder.shots.append(label)


class _StubWindow:
    def __init__(self, builder: _StubBuilder) -> None:
        self._builder = builder

    def key(self, name: str) -> None:
        self._builder.keys.append(name)


class _StubBuilder:
    def __init__(self) -> None:
        self.keys: list[str] = []
        self.shots: list[str] = []
        self.observe = _StubObserve(self)
        self.window = _StubWindow(self)

    def run(self) -> object:
        return object()


class _StubTurn:
    def __init__(self, results: list[Any] | None = None, exc: BaseException | None = None) -> None:
        self._results = list(results) if results else [_FakeResult()]
        self._exc = exc
        self.execute_calls = 0
        self.shutdown_calls: list[int] = []
        self.builders: list[_StubBuilder] = []

    def interact(self, *args: Any, **kwargs: Any) -> _StubBuilder:
        builder = _StubBuilder()
        self.builders.append(builder)
        return builder

    def execute(self, interaction: Any) -> Any:
        self.execute_calls += 1
        if self._exc is not None:
            raise self._exc
        idx = min(self.execute_calls - 1, len(self._results) - 1)
        return self._results[idx]

    def shutdown(self, timeout_s: int = 5) -> None:
        self.shutdown_calls.append(timeout_s)


class _StubGameProcess:
    def __init__(self, **kwargs: Any) -> None:
        self.started = False
        self.stopped = 0

    def start(self) -> _StubGameProcess:
        self.started = True
        return self

    def stop(self) -> None:
        self.stopped += 1


class _StubEvidenceWriter:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, path: str, record: dict) -> None:
        self.calls.append((path, record))


class _StubStillExporter:
    def __init__(self, nbytes: int = 1024) -> None:
        self.nbytes = nbytes
        self.calls: list[tuple[str, str]] = []

    def __call__(self, source: str, dest: str) -> int:
        self.calls.append((source, dest))
        return self.nbytes


class _FakeSleep:
    def __init__(self) -> None:
        self.calls: list[float] = []

    def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


class _FakeClock:
    def __init__(self, values: list[float] | None = None) -> None:
        self._values = list(values) if values else [1000.0, 1020.0]
        self._idx = 0

    def __call__(self) -> float:
        value = self._values[min(self._idx, len(self._values) - 1)]
        self._idx += 1
        return value


def make_args(platform: str = "windows", assert_mode: bool = False) -> argparse.Namespace:
    return argparse.Namespace(
        platform=platform,
        assert_mode=assert_mode,
        launch_timeout=15,
        evidence_name=None,
    )


def run_with_stubs(
    turn: _StubTurn,
    game: _StubGameProcess,
    args: argparse.Namespace | None = None,
    still_bytes: int = 1024,
) -> tuple[int, dict, _StubTurn, _StubGameProcess, _StubEvidenceWriter, _StubStillExporter]:
    args = args if args is not None else make_args()
    evidence = _StubEvidenceWriter()
    still = _StubStillExporter(still_bytes)
    code = probe.run_spike(
        args,
        turn_factory=lambda: turn,
        game_process_factory=lambda **kw: game,
        evidence_writer=evidence,
        still_exporter=still,
        sleep_fn=_FakeSleep(),
        clock=_FakeClock(),
    )
    record = dict(evidence.calls[-1][1]) if evidence.calls else {}
    return code, record, turn, game, evidence, still


def test_video_pass_path() -> None:
    # Arrange
    turn = _StubTurn([_FakeResult("run-1", 3, "available")])
    game = _StubGameProcess()
    # Act
    code, record, turn, game, evidence, still = run_with_stubs(
        turn, game, make_args("windows", True)
    )
    # Assert
    assert code == 0
    assert evidence.calls[0][0] == "spikes/out/s5_windows.json"
    assert record["run_id"] == "run-1"
    assert record["frame_count"] > 0
    assert record["key_count"] == probe.EXPECTED_KEY_COUNT
    assert record["policy_used"] == "if_available"
    assert record["fallback_frames"] is False
    assert abs(record["duration_s"] - probe.RECORD_DURATION_S) < 5
    assert still.calls[0][1] == "docs/img/s5-windows.png"
    assert turn.shutdown_calls == [5]
    assert game.stopped == 1


def test_sp_e12_frames_fallback() -> None:
    # Arrange
    turn = _StubTurn(
        [_FakeResult("run-0", 3, "unavailable"), _FakeResult("run-2", 3, "unavailable")]
    )
    game = _StubGameProcess()
    # Act
    code, record, turn, game, evidence, _ = run_with_stubs(turn, game, make_args("windows", True))
    # Assert
    assert code == 0
    assert turn.execute_calls == 2
    assert record["fallback_frames"] is True
    assert record["policy_used"] == "off"
    assert record["run_id"]
    assert record["frame_count"] > 0
    assert evidence.calls
    assert turn.shutdown_calls == [5]
    assert game.stopped == 1


def test_zero_frame_assert_failure() -> None:
    # Arrange
    turn = _StubTurn(
        [_FakeResult("run-1", 0, "unavailable"), _FakeResult("run-1", 0, "unavailable")]
    )
    game = _StubGameProcess()
    # Act
    code, _record, turn, game, evidence, _ = run_with_stubs(turn, game, make_args("windows", True))
    # Assert
    assert code == 1
    assert evidence.calls
    assert turn.shutdown_calls == [5]
    assert game.stopped == 1


def test_platform_filenames() -> None:
    # Arrange
    turn = _StubTurn([_FakeResult("run-1", 3, "available")])
    game = _StubGameProcess()
    # Act
    _code, _record, _turn, _game, evidence, still = run_with_stubs(
        turn, game, make_args("linux", True)
    )
    # Assert
    assert evidence.calls[0][0] == "spikes/out/s5_x11.json"
    assert still.calls[0][1] == "docs/img/s5-x11.png"
    assert probe.evidence_filename("windows") == "s5_windows.json"
    assert probe.still_path("linux") == "docs/img/s5-x11.png"


def test_teardown_on_failure() -> None:
    # Arrange
    from spikes._common import SpikeError

    turn = _StubTurn(exc=SpikeError("attach failed"))
    game = _StubGameProcess()
    # Act
    code, record, turn, game, evidence, _ = run_with_stubs(turn, game, make_args("windows", True))
    # Assert
    assert code == 1
    assert turn.shutdown_calls == [5]
    assert game.stopped == 1
    assert evidence.calls
    assert record["status"] == "error"


def test_teardown_swallows_teardown_errors() -> None:
    # Arrange
    turn = _StubTurn([_FakeResult("run-1", 3, "available")])

    class _BadGame(_StubGameProcess):
        def stop(self) -> None:
            raise RuntimeError("stop boom")

    def _bad_shutdown(timeout_s: int = 5) -> None:
        raise RuntimeError("shutdown boom")

    turn.shutdown = _bad_shutdown  # type: ignore[method-assign]
    game = _BadGame()
    # Act
    code, _, _, _, _, _ = run_with_stubs(turn, game, make_args("windows", True))
    # Assert
    assert code == 0


def test_still_size_ceiling() -> None:
    # Arrange
    turn = _StubTurn([_FakeResult("run-1", 3, "available")])
    game = _StubGameProcess()
    # Act
    code, record, *_ = run_with_stubs(
        turn, game, make_args("windows", True), probe.MAX_STILL_BYTES + 1
    )
    # Assert
    assert code == 0
    assert record["still_bytes"] > probe.MAX_STILL_BYTES
    assert any("warn" in k.lower() for k in record)


def test_evidence_name_override() -> None:
    # Arrange
    turn = _StubTurn([_FakeResult("run-1", 3, "available")])
    game = _StubGameProcess()
    args = make_args("windows", True)
    args.evidence_name = "custom.json"
    # Act
    _, _, _, _, evidence, _ = run_with_stubs(turn, game, args)
    # Assert
    assert evidence.calls[0][0] == "custom.json"


def test_evidence_name_blank_falls_back() -> None:
    # Arrange
    turn = _StubTurn([_FakeResult("run-1", 3, "available")])
    game = _StubGameProcess()
    args = make_args("windows", True)
    args.evidence_name = "   "
    # Act
    _, _, _, _, evidence, _ = run_with_stubs(turn, game, args)
    # Assert
    assert evidence.calls[0][0] == "spikes/out/s5_windows.json"


def test_assert_mode_off_ignores_failure_conditions() -> None:
    # Arrange
    turn = _StubTurn(
        [_FakeResult("run-1", 0, "unavailable"), _FakeResult("run-1", 0, "unavailable")]
    )
    game = _StubGameProcess()
    # Act
    code, *_ = run_with_stubs(turn, game, make_args("windows", False))
    # Assert
    assert code == 0


def test_main_wires_real_collaborators(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    monkeypatch.setattr(probe, "parse_args", lambda argv=None: make_args("windows", False))
    monkeypatch.setattr(probe, "run_spike", lambda *a, **k: 0)
    # Act
    code = probe.main(["--platform", "windows"])
    # Assert
    assert isinstance(code, int)


def test_evidence_filename_windows() -> None:
    # Arrange / Act
    result = probe.evidence_filename("windows")
    # Assert
    assert result == "s5_windows.json"


def test_evidence_filename_linux() -> None:
    # Arrange / Act
    result = probe.evidence_filename("linux")
    # Assert
    assert result == "s5_x11.json"


def test_evidence_filename_unknown_platform() -> None:
    # Arrange / Act
    result = probe.evidence_filename("macos")
    # Assert
    assert "windows" in result


def test_still_path_windows() -> None:
    # Arrange / Act
    result = probe.still_path("windows")
    # Assert
    assert result == "docs/img/s5-windows.png"


def test_still_path_linux() -> None:
    # Arrange / Act
    result = probe.still_path("linux")
    # Assert
    assert result == "docs/img/s5-x11.png"


def test_build_key_sequence_count_and_cycle() -> None:
    # Arrange / Act
    keys = probe.build_key_sequence()
    # Assert
    assert len(keys) == probe.EXPECTED_KEY_COUNT
    assert keys[:4] == ["Up", "Down", "Left", "Right"]
    assert keys[-1] == probe.ARROW_CYCLE[(probe.EXPECTED_KEY_COUNT - 1) % 4]


def test_build_video_policy_fields() -> None:
    # Arrange / Act
    policy = probe.build_video_policy()
    # Assert
    assert policy.frames is True
    assert policy.frame_interval_ms == probe.KEY_INTERVAL_MS
    assert policy.video == "if_available"
    assert policy.max_frames >= 1


def test_build_frames_policy_fields() -> None:
    # Arrange / Act
    policy = probe.build_frames_policy()
    # Assert
    assert policy.frames is True
    assert policy.frame_interval_ms == probe.KEY_INTERVAL_MS
    assert policy.video == "off"
    assert policy.max_frames >= 1


def test_detect_video_unavailable_from_result() -> None:
    # Arrange
    result = _FakeResult("run-1", 3, "unavailable")
    # Act
    outcome = probe.detect_video_unavailable(result, None)
    # Assert
    assert outcome is True


def test_detect_video_unavailable_available_result() -> None:
    # Arrange
    result = _FakeResult("run-1", 3, "available")
    # Act
    outcome = probe.detect_video_unavailable(result, None)
    # Assert
    assert outcome is False


def test_detect_video_unavailable_from_spike_error() -> None:
    # Arrange
    from spikes._common import SpikeError

    # Act
    outcome = probe.detect_video_unavailable(None, SpikeError("video backend unavailable"))
    # Assert
    assert outcome is True


def test_detect_video_unavailable_ignores_other_errors() -> None:
    # Arrange
    from spikes._common import SpikeError

    # Act
    outcome = probe.detect_video_unavailable(None, SpikeError("attach failed"))
    # Assert
    assert outcome is False


def test_detect_video_unavailable_both_none() -> None:
    # Arrange / Act
    outcome = probe.detect_video_unavailable(None, None)
    # Assert
    assert outcome is False


def test_decide_assert_missing_run_id() -> None:
    # Arrange
    record = {"frame_count": 3, "key_count": 50}
    # Act
    outcome = probe.decide_assert(record)
    # Assert
    assert outcome is True


def test_decide_assert_zero_frames() -> None:
    # Arrange
    record = {"run_id": "run-1", "frame_count": 0, "key_count": 50}
    # Act
    outcome = probe.decide_assert(record)
    # Assert
    assert outcome is True


def test_decide_assert_zero_keys() -> None:
    # Arrange
    record = {"run_id": "run-1", "frame_count": 3, "key_count": 0}
    # Act
    outcome = probe.decide_assert(record)
    # Assert
    assert outcome is True


def test_decide_assert_success() -> None:
    # Arrange
    record = {"run_id": "run-1", "frame_count": 3, "key_count": 50, "fallback_frames": True}
    # Act
    outcome = probe.decide_assert(record)
    # Assert
    assert outcome is False
