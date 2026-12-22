"""Headless TDD red-phase integration tests for autoplayer.replay (AC-5, real Pillow)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw
from taketurn.errors import AnimationSizeBudgetError

from autoplayer.replay import assemble_replay


@dataclass(frozen=True)
class _FakeAnimationExport:
    """Stand-in for taketurn.media.models.AnimationExport."""

    webp_path: Path
    poster_path: Path
    bytes_written: int
    frame_count: int


class _RealPillowExportRuns:
    """Fake turn.runs namespace whose export_animation writes a real Pillow WebP + poster."""

    def __init__(self, export_dir: Path, *, raise_exc: Exception | None = None) -> None:
        self._export_dir = export_dir
        self._raise_exc = raise_exc
        self.calls: list[dict[str, Any]] = []

    def export_animation(
        self,
        run_ids: list[str],
        *,
        preset: str = "social",
        pacing: Any = None,
        captions: Path | None = None,
        stop_reason: str | None = None,
    ) -> _FakeAnimationExport:
        self.calls.append(
            {
                "run_ids": list(run_ids),
                "preset": preset,
                "pacing": pacing,
                "captions": captions,
                "stop_reason": stop_reason,
            }
        )
        if self._raise_exc is not None:
            raise self._raise_exc

        self._export_dir.mkdir(parents=True, exist_ok=True)
        frame_0 = Image.new("RGB", (700, 800), (250, 248, 239))
        frame_1 = Image.new("RGB", (700, 800), (238, 228, 218))
        frames = [frame_0, frame_1]
        if stop_reason:
            card = Image.new("RGB", (700, 800), (30, 30, 36))
            draw = ImageDraw.Draw(card)
            draw.rectangle((40, 320, 660, 480), fill=(180, 40, 40))
            draw.text((80, 380), stop_reason, fill=(255, 255, 255))
            frames.append(card)

        webp_path = self._export_dir / "animation.webp"
        poster_path = self._export_dir / "animation_poster.png"
        frames[0].save(
            webp_path,
            format="WEBP",
            save_all=True,
            append_images=frames[1:],
            duration=200,
            loop=0,
        )
        frames[0].save(poster_path, format="PNG")
        return _FakeAnimationExport(
            webp_path=webp_path,
            poster_path=poster_path,
            bytes_written=webp_path.stat().st_size,
            frame_count=len(frames),
        )


class _FakeReplayTurn:
    """Minimal fake TakeTurn facade exposing only runs.export_animation."""

    def __init__(self, export_dir: Path, *, raise_exc: Exception | None = None) -> None:
        self.runs = _RealPillowExportRuns(export_dir, raise_exc=raise_exc)


def _write_game(
    tmp_path: Path,
    *,
    status: str,
    stop_reason: str | None = None,
    halt_reason: str | None = None,
    game_id: str = "game-replay-001",
) -> Path:
    """Create a game.json and sibling frames.jsonl under tmp_path."""
    game_dir = tmp_path / game_id
    game_dir.mkdir(parents=True, exist_ok=True)
    frames_path = game_dir / "frames.jsonl"
    frames_path.write_text(
        json.dumps({"index": 0, "label": "start"})
        + "\n"
        + json.dumps({"index": 1, "label": "move-00001"})
        + "\n",
        encoding="utf-8",
    )
    game_path = game_dir / "game.json"
    payload = {
        "schema": "taketurn-demo/game/1",
        "game_id": game_id,
        "seed": 42,
        "policy": "expectimax",
        "status": status,
        "stop_reason": stop_reason,
        "halt_reason": halt_reason,
        "moves": 1,
        "run_ids": ["run_aabbccddeeff"],
        "frames": "frames.jsonl",
        "replay": None,
    }
    game_path.write_text(json.dumps(payload), encoding="utf-8")
    return game_path


def test_assemble_replay_halted_game_produces_real_webp_with_stop_card_and_updates_game_json(
    tmp_path: Path,
) -> None:
    """Halted game replay writes a real Pillow WebP with stop-reason card and records game.json.replay."""
    # Arrange
    game_path = _write_game(tmp_path, status="halted", stop_reason="forced_failure")
    replays_dir = tmp_path / "replays"
    fake_turn = _FakeReplayTurn(tmp_path / "exports")

    # Act
    info = assemble_replay(game_path, turn=fake_turn, replays_dir=replays_dir)

    # Assert
    assert fake_turn.runs.calls[0]["stop_reason"] == "forced_failure"
    assert fake_turn.runs.calls[0]["preset"] == "social"
    webp_out = Path(info.webp)
    poster_out = Path(info.poster)
    assert webp_out.exists()
    assert poster_out.exists()
    assert webp_out.parent == replays_dir
    assert poster_out.parent == replays_dir

    with Image.open(webp_out) as img:
        assert img.size == (700, 800)
        assert getattr(img, "n_frames", 1) == 3
        img.seek(2)
        card_pixel = img.convert("RGB").getpixel((350, 400))
        assert (
            card_pixel[0] > 120 and card_pixel[1] < 80
        ), f"Expected stop-card red region, got {card_pixel}"

    updated = json.loads(game_path.read_text(encoding="utf-8"))
    assert updated["replay"] == {
        "webp": str(webp_out),
        "poster": str(poster_out),
        "bytes": info.bytes,
        "frames": 3,
        "width": 0,
        "height": 0,
    }


def test_assemble_replay_completed_game_passes_none_stop_reason(tmp_path: Path) -> None:
    """Completed game replay passes stop_reason=None to export_animation."""
    # Arrange
    game_path = _write_game(
        tmp_path, status="completed", stop_reason=None, game_id="game-replay-002"
    )
    replays_dir = tmp_path / "replays"
    fake_turn = _FakeReplayTurn(tmp_path / "exports")

    # Act
    info = assemble_replay(game_path, turn=fake_turn, replays_dir=replays_dir)

    # Assert
    assert fake_turn.runs.calls[0]["stop_reason"] is None
    assert info.frames == 2


def test_assemble_replay_propagates_size_budget_error_and_leaves_game_json_replay_null(
    tmp_path: Path,
) -> None:
    """AnimationSizeBudgetError propagates and leaves game.json.replay untouched (null)."""
    # Arrange
    game_path = _write_game(
        tmp_path, status="halted", stop_reason="max_moves", game_id="game-replay-003"
    )
    replays_dir = tmp_path / "replays"
    fake_turn = _FakeReplayTurn(
        tmp_path / "exports",
        raise_exc=AnimationSizeBudgetError(
            reason="budget_exceeded", smallest_bytes=9_000_000, max_bytes=8_000_000
        ),
    )

    # Act / Assert
    with pytest.raises(AnimationSizeBudgetError):
        assemble_replay(game_path, turn=fake_turn, replays_dir=replays_dir)

    unchanged = json.loads(game_path.read_text(encoding="utf-8"))
    assert unchanged["replay"] is None


def test_assemble_replay_halted_game_prefers_halt_reason_over_stop_reason(
    tmp_path: Path,
) -> None:
    """Halted game replay prefers halt_reason over stop_reason when halt_reason is present."""
    # Arrange
    game_path = _write_game(
        tmp_path,
        status="halted",
        halt_reason="key_dropped",
        stop_reason=None,
        game_id="game-replay-004",
    )
    replays_dir = tmp_path / "replays"
    fake_turn = _FakeReplayTurn(tmp_path / "exports")

    # Act
    info = assemble_replay(game_path, turn=fake_turn, replays_dir=replays_dir)

    # Assert
    assert fake_turn.runs.calls[0]["stop_reason"] == "key_dropped"
    assert info.frames == 3


def test_assemble_replay_writes_portable_relative_paths_under_demo_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Replay paths inside DEMO_ROOT are stored as POSIX relative paths in game.json."""
    # Arrange
    from autoplayer import replay as replay_mod

    monkeypatch.setattr(replay_mod, "DEMO_ROOT", tmp_path.resolve())
    game_path = _write_game(
        tmp_path,
        status="completed",
        stop_reason="game_over",
        game_id="game-replay-005",
    )
    replays_dir = tmp_path / "autoplayer" / "replays"
    fake_turn = _FakeReplayTurn(tmp_path / "exports")

    # Act
    info = assemble_replay(game_path, turn=fake_turn, replays_dir=replays_dir)

    # Assert
    saved = json.loads(game_path.read_text(encoding="utf-8"))
    assert info.webp == "autoplayer/replays/42-run_aabbccddeeff.webp"
    assert info.poster == "autoplayer/replays/42-run_aabbccddeeff-poster.png"
    assert saved["replay"]["webp"] == "autoplayer/replays/42-run_aabbccddeeff.webp"
    assert saved["replay"]["poster"] == "autoplayer/replays/42-run_aabbccddeeff-poster.png"


# --- Phase 6 Sprint 3 Task 5: ReplayRecord and game.json['replay'] width/height ---


def test_assemble_replay_copies_width_and_height_into_record_and_game_json(
    tmp_path: Path,
) -> None:
    """TEST C2: assemble_replay copies width and height into ReplayRecord and game.json."""
    # Arrange
    export_dir = tmp_path / "export"
    export_dir.mkdir(parents=True, exist_ok=True)
    webp_src = export_dir / "animation.webp"
    poster_src = export_dir / "animation_poster.png"
    webp_src.write_bytes(b"RIFFWEBP")
    poster_src.write_bytes(b"PNG")

    @dataclass(frozen=True)
    class _SizedExport:
        webp_path: Path
        poster_path: Path
        bytes: int
        frames: int
        width: int
        height: int

    class _SizedRuns:
        def export_animation(self, *args: Any, **kwargs: Any) -> _SizedExport:
            return _SizedExport(
                webp_path=webp_src,
                poster_path=poster_src,
                bytes=1000,
                frames=5,
                width=700,
                height=800,
            )

    class _SizedTurn:
        runs = _SizedRuns()

    game_path = _write_game(tmp_path, status="completed")

    # Act
    record = assemble_replay(
        game_path,
        turn=_SizedTurn(),
        replays_dir=tmp_path / "replays",
    )

    # Assert
    assert record.width == 700
    assert record.height == 800
    saved = json.loads(game_path.read_text(encoding="utf-8"))
    assert saved["replay"]["width"] == 700
    assert saved["replay"]["height"] == 800
    assert saved["replay"]["poster"]
    assert saved["replay"]["bytes"] == 1000
    assert saved["replay"]["frames"] == 5
