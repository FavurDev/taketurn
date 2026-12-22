"""Live GUI Sub-suite 9 tests for the 2048 closed-loop autoplayer (Phase 6 Sprint 3 Task 3).

Covers cases (a)-(d): short seeded game with fair-play audit and rules-check accounting,
forced key-drop halt with retained package, forced rules-mismatch halt with retained package,
and halted-game replay with a stop-reason card on the final frame.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import taketurn
from PIL import Image

import harness
from autoplayer.audit import audit_games
from autoplayer.replay import assemble_replay

pytestmark = [pytest.mark.gui]

DEMO_ROOT = Path(__file__).resolve().parents[2]
EVIDENCE_DIR = DEMO_ROOT / "docs" / "evidence" / "phase-6-sprint-3"
REPLAYS_DIR = DEMO_ROOT / "autoplayer" / "replays"
_SOCIAL_MAX_BYTES = 15_728_640
_SUBPROCESS_TIMEOUT_S = 900


def _run_cli(extra_args: list[str]) -> subprocess.CompletedProcess[str]:
    """Run ``python -m autoplayer <extra_args>`` from the demo root."""
    return subprocess.run(
        [sys.executable, "-m", "autoplayer", *extra_args],
        cwd=DEMO_ROOT,
        capture_output=True,
        text=True,
        timeout=_SUBPROCESS_TIMEOUT_S,
        check=False,
    )


def _parse_summary(stdout: str) -> dict[str, str]:
    """Parse the ``GAME=... STATUS=... SCORE=... MAX_TILE=... MOVES=...`` line."""
    for line in stdout.splitlines():
        if line.startswith("GAME="):
            stripped = line.strip()
            parts: dict[str, str] = {}
            marker = " STATUS="
            if marker in stripped:
                game_part, rest = stripped.split(marker, 1)
                parts["GAME"] = game_part.removeprefix("GAME=")
                rest = "STATUS=" + rest
            else:
                rest = stripped
            for token in rest.split():
                if "=" in token:
                    key, value = token.split("=", 1)
                    parts[key] = value
            return parts
    raise AssertionError(f"No GAME= summary line found in stdout:\n{stdout}")


def _parse_export_path(stdout: str) -> Path:
    """Parse the ``EXPORT=<path>`` line from ``autoplayer replay`` stdout."""
    for line in stdout.splitlines():
        if line.startswith("EXPORT="):
            return Path(line.strip().removeprefix("EXPORT="))
    raise AssertionError(f"No EXPORT= line found in stdout:\n{stdout}")


def _load_game(game_path: Path) -> dict[str, Any]:
    """Load and parse a ``game.json`` artifact."""
    return dict(json.loads(game_path.read_text(encoding="utf-8")))


def _frames(game_path: Path) -> list[dict[str, Any]]:
    """Load the sibling ``frames.jsonl`` sidecar lines as dicts."""
    frames_path = game_path.parent / "frames.jsonl"
    lines = [line for line in frames_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [dict(json.loads(line)) for line in lines]


def _turn() -> tuple[Any, taketurn.TakeTurn]:
    """Build the Windows harness config and real ``TakeTurn`` facade."""
    config = harness.load_config(platform="windows")
    return config, taketurn.TakeTurn(storage_root=config.storage_root)


def test_subsuite9_short_seeded_game_is_clean() -> None:
    """Case (a): short seeded game completes cleanly with zero audit violations and moves+1 rules checks."""
    # Arrange
    harness.require_interactive_desktop()
    settle = int(os.environ.get("SUBSuite9_SETTLE_MS", "60"))

    # Act
    result = _run_cli(
        [
            "play",
            "--seed",
            "3",
            "--max-moves",
            "60",
            "--platform",
            "windows",
            "--settle-ms",
            str(settle),
        ]
    )

    # Assert
    assert (
        result.returncode == 0
    ), f"Expected exit 0, got {result.returncode}\nstderr:\n{result.stderr}"
    summary = _parse_summary(result.stdout)
    game_path = Path(summary["GAME"])
    assert game_path.exists(), f"Expected game.json to exist at {game_path}"

    game = _load_game(game_path)
    moves = int(game["moves"])
    assert game["status"] == "completed"
    assert game["stop_reason"] in ("max_moves", "game_over")
    assert game["stop_reason"] != "rules_mismatch"
    assert game["halt_reason"] is None
    assert moves <= 60

    frames = _frames(game_path)
    assert len(frames) == moves + 2
    assert frames[0]["label"] == "start"
    assert frames[-1]["label"] == "game-over"
    assert all(frame.get("label") != "halt" for frame in frames)
    rules_check_count = sum(1 for frame in frames if frame.get("rules_check") is True)
    assert rules_check_count == moves + 1

    run_ids = game["run_ids"]
    assert len(run_ids) == moves + 2

    _config, turn = _turn()
    try:
        report = audit_games([game_path], turn=turn)
        assert report.violations == 0
        assert report.games[0].disallowed_calls == ()
        assert report.games[0].non_arrow_inputs == ()
        assert report.games[0].screenshot_count == moves + 2
        assert report.games[0].frames_count == moves + 2

        first_package = turn.runs.load(run_ids[0])
        assert len(first_package.operations) >= 1
    finally:
        turn.shutdown()


def test_subsuite9_forced_key_drop_halts_with_retained_package() -> None:
    """Case (b): forced key-drop halts with exit 1, halt.json reason key_dropped, and retained package."""
    # Arrange
    harness.require_interactive_desktop()

    # Act
    result = _run_cli(
        [
            "play",
            "--seed",
            "3",
            "--max-moves",
            "60",
            "--platform",
            "windows",
            "--force-failure",
            "key-drop",
        ]
    )

    # Assert
    assert (
        result.returncode == 1
    ), f"Expected exit 1, got {result.returncode}\nstderr:\n{result.stderr}"
    summary = _parse_summary(result.stdout)
    game_path = Path(summary["GAME"])
    assert game_path.exists(), f"Expected game.json to exist at {game_path}"

    game = _load_game(game_path)
    assert game["status"] == "halted"
    assert game["halt_reason"] == "key_dropped"
    assert game["exit_code"] == 1

    halt_path = game_path.parent / "halt.json"
    assert halt_path.exists(), f"Expected halt.json at {halt_path}"
    halt_data = json.loads(halt_path.read_text(encoding="utf-8"))
    assert halt_data["reason"] == "key_dropped"

    frames = _frames(game_path)
    assert frames[-1]["label"] == "halt"
    assert bool(frames[-1].get("path"))

    run_ids = game["run_ids"]
    assert len(run_ids) >= 1
    _config, turn = _turn()
    try:
        last_package = turn.runs.load(run_ids[-1])
        assert len(last_package.operations) >= 1
    finally:
        turn.shutdown()


def test_subsuite9_forced_rules_mismatch_halts_with_retained_package() -> None:
    """Case (c): forced rules-mismatch halts with exit 1, halt.json reason rules_mismatch, and retained package."""
    # Arrange
    harness.require_interactive_desktop()

    # Act
    result = _run_cli(
        [
            "play",
            "--seed",
            "3",
            "--max-moves",
            "60",
            "--platform",
            "windows",
            "--force-failure",
            "rules-mismatch",
        ]
    )

    # Assert
    assert (
        result.returncode == 1
    ), f"Expected exit 1, got {result.returncode}\nstderr:\n{result.stderr}"
    summary = _parse_summary(result.stdout)
    game_path = Path(summary["GAME"])
    assert game_path.exists(), f"Expected game.json to exist at {game_path}"

    game = _load_game(game_path)
    assert game["status"] == "halted"
    assert game["halt_reason"] == "rules_mismatch"
    assert game["exit_code"] == 1
    assert game["moves"] == 0

    halt_path = game_path.parent / "halt.json"
    assert halt_path.exists(), f"Expected halt.json at {halt_path}"
    halt_data = json.loads(halt_path.read_text(encoding="utf-8"))
    assert halt_data["reason"] == "rules_mismatch"
    assert halt_data["gate"] == "pre_game"

    frames = _frames(game_path)
    assert frames[-1]["label"] == "halt"
    assert bool(frames[-1].get("path"))

    run_ids = game["run_ids"]
    assert len(run_ids) >= 1
    _config, turn = _turn()
    try:
        halt_package = turn.runs.load(run_ids[-1])
        assert len(halt_package.operations) >= 1
    finally:
        turn.shutdown()


def test_subsuite9_halted_game_replay_has_stop_reason_card(tmp_path: Path) -> None:
    """Case (d): replaying a halted game produces a 700x800 WebP <= 15 MB with a stop-reason card."""
    # Arrange
    harness.require_interactive_desktop()
    play_result = _run_cli(
        [
            "play",
            "--seed",
            "3",
            "--max-moves",
            "60",
            "--platform",
            "windows",
            "--force-failure",
            "key-drop",
        ]
    )
    assert play_result.returncode == 1, f"Expected halted play exit 1, got {play_result.returncode}"
    game_path = Path(_parse_summary(play_result.stdout)["GAME"])
    assert game_path.exists()

    # Act
    _config, turn = _turn()
    try:
        record = assemble_replay(game_path, turn=turn, preset="social", replays_dir=tmp_path)
    finally:
        turn.shutdown()

    # Assert
    webp_path = Path(record.webp)
    assert webp_path.exists(), f"Expected WebP at {webp_path}"
    assert webp_path.parent == tmp_path
    assert webp_path.stat().st_size <= _SOCIAL_MAX_BYTES

    with Image.open(webp_path) as img:
        assert img.size == (700, 800)
        n_frames = getattr(img, "n_frames", 1)
        assert n_frames >= 2
        img.seek(n_frames - 2)
        prev_bytes = img.convert("RGB").tobytes()
        img.seek(n_frames - 1)
        last_rgb = img.convert("RGB")
        assert last_rgb.tobytes() != prev_bytes, "Expected final frame to differ (stop-reason card)"
        last_rgb.save(tmp_path / "halt-final-frame.png")

    game = _load_game(game_path)
    replay_meta = game["replay"]
    assert isinstance(replay_meta, dict)
    for key in ("webp", "poster", "bytes", "frames"):
        assert key in replay_meta
