"""Headless TDD red-phase unit tests for GameCapture and CaptureError (Task 6).

Stdlib plus pytest and ``autoplayer`` only; never imports ``taketurn``.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from autoplayer.capture import CaptureError, GameCapture
from autoplayer.player import GameOutcome, HaltDiagnostic


def _read_jsonl(path: Path) -> list[dict[str, object]]:
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


@pytest.fixture
def game_dir(tmp_path: Path) -> Path:
    """Return an isolated per-test game package directory under tmp_path."""
    return tmp_path / "game"


@pytest.fixture
def capture(game_dir: Path) -> GameCapture:
    """Return a GameCapture pointed at the per-test game_dir."""
    return GameCapture(game_dir, policy_name="scripted", settle_ms=120)


def test_frames_accounting_moves_plus_two_and_run_ids_order(
    game_dir: Path,
    capture: GameCapture,
) -> None:
    """AC-7: frames.jsonl has moves + 2 lines and run_ids match game.json in order."""
    # Arrange
    n_moves = 3
    capture.start()
    capture.record_frame("start", path="observations/start.png")
    expected_run_ids: list[str] = []
    for i in range(1, n_moves + 1):
        run_id = f"run_{i:04d}"
        expected_run_ids.append(run_id)
        capture.record_move(
            i,
            run_id=run_id,
            label=f"move-{i:05d}",
            path=f"runs/{run_id}/observations/move-{i:05d}.png",
        )
    outcome = GameOutcome(
        status="completed",
        exit_code=0,
        moves=n_moves,
        run_ids=tuple(expected_run_ids),
        terminal_label="game-over",
        terminal_path="observations/game-over.png",
        stop_reason="game_over",
    )

    # Act
    capture.finish(outcome)
    frames = _read_jsonl(game_dir / "frames.jsonl")
    index = json.loads((game_dir / "game.json").read_text(encoding="utf-8"))

    # Assert
    assert len(frames) == n_moves + 2
    assert [f["label"] for f in frames] == [
        "start",
        "move-00001",
        "move-00002",
        "move-00003",
        "game-over",
    ]
    frame_run_ids = [f["run_id"] for f in frames if f["run_id"] is not None]
    assert frame_run_ids == index["run_ids"] == expected_run_ids
    assert index["schema"] == "taketurn-demo/autoplayer-game/1"
    assert index["status"] == "completed"
    assert index["moves"] == n_moves
    assert index["exit_code"] == 0


def test_existing_non_empty_game_dir_raises_capture_error(
    game_dir: Path,
    capture: GameCapture,
) -> None:
    """AC-7: existing non-empty game_dir raises CaptureError(reason='game_dir_exists')."""
    # Arrange
    game_dir.mkdir(parents=True)
    (game_dir / "occupant.txt").write_text("occupied", encoding="utf-8")

    # Act & Assert
    with pytest.raises(CaptureError) as exc_info:
        capture.start()
    assert exc_info.value.reason == "game_dir_exists"
    assert not (game_dir / "game.json").exists()
    assert not (game_dir / "frames.jsonl").exists()


def test_empty_existing_game_dir_is_accepted(game_dir: Path, capture: GameCapture) -> None:
    """An existing empty game_dir is accepted by start()."""
    # Arrange
    game_dir.mkdir(parents=True)

    # Act
    capture.start()

    # Assert
    index = json.loads((game_dir / "game.json").read_text(encoding="utf-8"))
    assert index["status"] == "running"
    assert (game_dir / "frames.jsonl").exists()


def test_halt_json_fields_and_atomic_write(game_dir: Path, capture: GameCapture) -> None:
    """write_halt persists halt.json with required fields and leaves no .tmp files."""
    # Arrange
    capture.start()
    diagnostic = HaltDiagnostic(
        reason="key_dropped",
        exit_code=1,
        message="move_count unchanged",
        move_index=1,
        gate=None,
        direction="left",
        expected={"move_count": 1},
        actual={"move_count": 0},
    )

    # Act
    capture.write_halt(diagnostic)
    payload = json.loads((game_dir / "halt.json").read_text(encoding="utf-8"))
    entries = [p.name for p in game_dir.iterdir()]

    # Assert
    assert payload["schema"] == "taketurn-demo/autoplayer-halt/1"
    assert payload["reason"] == "key_dropped"
    assert payload["exit_code"] == 1
    assert payload["message"] == "move_count unchanged"
    assert payload["move_index"] == 1
    assert payload["direction"] == "left"
    assert payload["expected"] == {"move_count": 1}
    assert payload["actual"] == {"move_count": 0}
    assert not any(name.endswith(".tmp") for name in entries)


def test_finish_halted_writes_halt_terminal_frame(game_dir: Path, capture: GameCapture) -> None:
    """finish() for a halted outcome appends the halt terminal frame and records halt_reason."""
    # Arrange
    capture.start()
    capture.record_frame("start", path="observations/start.png")
    capture.record_move(1, run_id="run_0001", label="move-00001")
    outcome = GameOutcome(
        status="halted",
        exit_code=1,
        moves=1,
        run_ids=("run_0001",),
        halt=HaltDiagnostic(
            reason="key_dropped",
            exit_code=1,
            message="move_count unchanged",
            expected={"move_count": 1},
            actual={"move_count": 0},
        ),
        terminal_label="halt",
        terminal_path="observations/halt.png",
    )

    # Act
    capture.finish(outcome)
    frames = _read_jsonl(game_dir / "frames.jsonl")
    index = json.loads((game_dir / "game.json").read_text(encoding="utf-8"))

    # Assert
    assert len(frames) == 3
    assert frames[-1]["label"] == "halt"
    assert index["status"] == "halted"
    assert index["halt_reason"] == "key_dropped"
    assert index["exit_code"] == 1


def test_frames_jsonl_flushed_and_fsynced_per_line(
    game_dir: Path,
    capture: GameCapture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each record_frame call flushes and fsyncs frames.jsonl immediately."""
    # Arrange
    fsync_calls: list[int] = []
    real_fsync = os.fsync

    def _counting_fsync(fd: int) -> None:
        fsync_calls.append(fd)
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", _counting_fsync)
    capture.start()
    before_count = len(fsync_calls)

    # Act
    capture.record_frame("start", path="observations/start.png")
    frames = _read_jsonl(game_dir / "frames.jsonl")

    # Assert
    assert len(frames) == 1
    assert frames[0]["label"] == "start"
    assert len(fsync_calls) - before_count >= 1


def test_record_move_out_of_order_raises_capture_error(capture: GameCapture) -> None:
    """record_move with an out-of-order move_index raises CaptureError(move_out_of_order)."""
    # Arrange
    capture.start()

    # Act & Assert
    with pytest.raises(CaptureError) as exc_info:
        capture.record_move(2, run_id="run_0001", label="move-00002")
    assert exc_info.value.reason == "move_out_of_order"


def test_finish_is_idempotent(game_dir: Path, capture: GameCapture) -> None:
    """Calling finish() a second time is a no-op and does not append another frame."""
    # Arrange
    capture.start()
    capture.record_frame("start", path="observations/start.png")
    outcome = GameOutcome(
        status="completed",
        exit_code=0,
        moves=0,
        run_ids=(),
        terminal_label="game-over",
        terminal_path="observations/game-over.png",
        stop_reason="game_over",
    )
    capture.finish(outcome)
    snapshot = len(_read_jsonl(game_dir / "frames.jsonl"))

    # Act
    capture.finish(outcome)

    # Assert
    assert len(_read_jsonl(game_dir / "frames.jsonl")) == snapshot


def test_start_creates_parent_directories(tmp_path: Path) -> None:
    """start() creates nested parent directories for game_dir."""
    # Arrange
    nested_dir = tmp_path / "a" / "b" / "game"
    cap = GameCapture(nested_dir, policy_name="scripted", settle_ms=120)

    # Act
    cap.start()

    # Assert
    assert nested_dir.is_dir()
    assert (nested_dir / "game.json").exists()
    assert (nested_dir / "frames.jsonl").exists()


def test_frame_record_and_game_index_architecture_fields(game_dir: Path) -> None:
    """MEDIUM-3: frames.jsonl and game.json include architecture FrameRecord and GameIndex fields."""
    # Arrange
    cap = GameCapture(game_dir, policy_name="expectimax", settle_ms=60, seed=7, game_id="g-001")
    cap.start()
    cap.record_frame(
        "start", run_id="run_0001", path="runs/run_0001/observations/start.png", move=0, score=0
    )
    cap.record_move(
        1,
        run_id="run_0002",
        label="move-00001",
        path="runs/run_0002/observations/move-00001.png",
        direction="left",
        score=8,
        max_tile=4,
        decision_ms=12.5,
        rules_check=True,
    )
    outcome = GameOutcome(
        status="completed",
        exit_code=0,
        moves=1,
        final_score=8,
        max_tile=4,
        run_ids=("run_0001", "run_0002", "run_0003"),
        terminal_label="game-over",
        terminal_path="runs/run_0003/observations/game-over.png",
        terminal_run_id="run_0003",
        stop_reason="game_over",
    )

    # Act
    cap.finish(outcome)
    frames = _read_jsonl(game_dir / "frames.jsonl")
    index = json.loads((game_dir / "game.json").read_text(encoding="utf-8"))

    # Assert FrameRecord fields
    for frame in frames:
        for field in (
            "index",
            "label",
            "run_id",
            "step",
            "move",
            "direction",
            "score",
            "max_tile",
            "decision_ms",
            "rules_check",
            "ts",
        ):
            assert field in frame, f"Missing FrameRecord field {field!r}"
    assert frames[1]["max_tile"] == 4
    assert frames[1]["decision_ms"] == 12.5
    assert frames[1]["rules_check"] is True

    # Assert GameIndex fields
    for field in (
        "schema",
        "seed",
        "policy",
        "game_id",
        "run_ids",
        "status",
        "stop_reason",
        "score",
        "max_tile",
        "moves",
        "achievements",
        "decisions",
        "frames",
        "replay",
    ):
        assert field in index, f"Missing GameIndex field {field!r}"
    assert index["seed"] == 7
    assert index["game_id"] == "g-001"
    assert index["score"] == 8
    assert index["max_tile"] == 4
    assert index["frames"] == "frames.jsonl"
    assert index["replay"] is None
    assert index["run_ids"] == ["run_0001", "run_0002", "run_0003"]


def test_start_closes_frames_handle_on_initial_game_json_write_failure(
    game_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """LOW: GameCapture.start closes frames.jsonl handle if initial game.json write fails."""
    # Arrange
    import autoplayer.capture as capture_mod

    def _boom(target: Path, payload: dict[str, object]) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(capture_mod, "_atomic_write_json", _boom)
    cap = GameCapture(game_dir)

    # Act & Assert
    with pytest.raises(OSError, match="disk full"):
        cap.start()
    assert cap._frames_handle is None


def test_capture_close_is_idempotent_and_closes_handle(game_dir: Path) -> None:
    """GameCapture.close() flushes, closes _frames_handle, and is safe to call twice."""
    cap = GameCapture(game_dir)
    cap.start()
    assert cap._frames_handle is not None

    cap.close()
    assert cap._frames_handle is None
    assert (game_dir / "frames.jsonl").exists()

    # Second call is a no-op
    cap.close()
    assert cap._frames_handle is None


def test_capture_context_manager_closes_on_exception(game_dir: Path) -> None:
    """GameCapture context manager flushes and closes _frames_handle even on exception."""
    with pytest.raises(RuntimeError, match="mid-capture"):
        with GameCapture(game_dir) as cap:
            cap.start()
            cap.record_frame("start", run_id="run_0001")
            raise RuntimeError("mid-capture")

    assert cap._frames_handle is None
    frames = _read_jsonl(game_dir / "frames.jsonl")
    assert len(frames) == 1
    assert frames[0]["label"] == "start"
