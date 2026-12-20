"""Headless unit and integration tests for autoplayer.audit (AC-2, AC-3, AC-4)."""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import taketurn
from taketurn.artifacts import StorageManager
from taketurn.errors import RunPackageCorruptError
from taketurn.sequence.evidence import RunPackageWriter
from taketurn.sequence.model import (
    EvidencePolicy,
    Interaction,
    Operation,
    RecordingPolicy,
    SequenceLimits,
)
from taketurn.sequence.package import PackageBuilder, WindowTargetSnapshot
from taketurn.sequence.results import SequenceResult, StepResult

from autoplayer.__main__ import _run_audit
from autoplayer.audit import AUDIT_SCHEMA, audit_games


@dataclass(frozen=True)
class _FakeOp:
    """Minimal stand-in for PackagedOperation."""

    position: int
    family: str
    verb: str
    args: dict[str, Any]


@dataclass(frozen=True)
class _FakePackage:
    """Minimal stand-in for RunPackage."""

    run_id: str
    operations: tuple[_FakeOp, ...]


class _FakeRunsNamespace:
    """Minimal fake for turn.runs supporting load(run_id)."""

    def __init__(self, packages: dict[str, _FakePackage | Exception]) -> None:
        self._packages = packages

    def load(self, run_id: str) -> _FakePackage:
        item = self._packages[run_id]
        if isinstance(item, Exception):
            raise item
        return item


class _FakeAuditTurn:
    """Minimal fake TakeTurn facade exposing only runs.load."""

    def __init__(self, packages: dict[str, _FakePackage | Exception]) -> None:
        self.runs = _FakeRunsNamespace(packages)


def _write_game_bundle(
    tmp_path: Path,
    *,
    run_ids: list[str],
    frames_count: int,
    moves: int = 0,
    game_id: str = "game-test-001",
    status: str = "completed",
) -> Path:
    """Write a game.json and sibling frames.jsonl under tmp_path."""
    game_dir = tmp_path / game_id
    game_dir.mkdir(parents=True, exist_ok=True)
    frames_path = game_dir / "frames.jsonl"
    frames_lines = [
        json.dumps({"index": idx, "label": f"frame-{idx}", "run_id": run_ids[0] if run_ids else ""})
        for idx in range(frames_count)
    ]
    frames_path.write_text(
        "\n".join(frames_lines) + ("\n" if frames_lines else ""), encoding="utf-8"
    )
    game_path = game_dir / "game.json"
    game_payload = {
        "schema": "taketurn-demo/game/1",
        "game_id": game_id,
        "seed": 7,
        "policy": "expectimax",
        "status": status,
        "moves": moves,
        "run_ids": run_ids,
        "frames": "frames.jsonl",
        "replay": None,
    }
    game_path.write_text(json.dumps(game_payload), encoding="utf-8")
    return game_path


def test_audit_reports_one_violation_and_exits_1_for_load_board_after_reset(tmp_path: Path) -> None:
    """One load_board after reset produces violations == 1 and CLI exit code 1."""
    # Arrange
    run_id = "run_aabbccddeeff"
    pkg = _FakePackage(
        run_id=run_id,
        operations=(
            _FakeOp(position=1, family="instrument", verb="call", args={"name": "reset"}),
            _FakeOp(position=2, family="instrument", verb="call", args={"name": "load_board"}),
            _FakeOp(position=3, family="observe", verb="screenshot", args={"label": "start"}),
            _FakeOp(position=4, family="observe", verb="screenshot", args={"label": "game-over"}),
        ),
    )
    fake_turn = _FakeAuditTurn({run_id: pkg})
    game_path = _write_game_bundle(tmp_path, run_ids=[run_id], frames_count=2, moves=0)

    # Act
    report = audit_games([game_path], turn=fake_turn)
    exit_code = _run_audit(
        argparse.Namespace(results=[game_path], debug=False, out=tmp_path / "audit.json"),
        turn=fake_turn,
    )

    # Assert
    assert report.schema == AUDIT_SCHEMA
    assert report.violations == 1
    assert list(report.games[0].disallowed_calls) == [
        {"run_id": run_id, "op_index": 1, "tool": "load_board"}
    ]
    assert report.games[0].ok is False
    assert exit_code == 1


def test_audit_records_unreadable_package_instead_of_raising(tmp_path: Path) -> None:
    """A corrupt package (RunPackageCorruptError TT-144) is recorded in unreadable, not raised."""
    # Arrange
    run_id = "run_deadbeef0001"
    corrupt_exc = RunPackageCorruptError(run_id, "manifest.json", "manifest_missing")
    fake_turn = _FakeAuditTurn({run_id: corrupt_exc})
    game_path = _write_game_bundle(tmp_path, run_ids=[run_id], frames_count=0, moves=0)

    # Act
    report = audit_games([game_path], turn=fake_turn)

    # Assert
    assert list(report.games[0].unreadable) == [
        {"run_id": run_id, "reason": "RunPackageCorruptError"}
    ]
    assert report.games[0].ok is False
    assert report.violations >= 1


def test_audit_flags_second_reset_as_violation(tmp_path: Path) -> None:
    """A second reset call after the initial reset is recorded in second_resets."""
    # Arrange
    run_id = "run_112233445566"
    pkg = _FakePackage(
        run_id=run_id,
        operations=(
            _FakeOp(position=1, family="instrument", verb="call", args={"name": "reset"}),
            _FakeOp(position=2, family="instrument", verb="call", args={"name": "reset"}),
            _FakeOp(position=3, family="instrument", verb="call", args={"name": "get_state"}),
            _FakeOp(position=4, family="observe", verb="screenshot", args={"label": "start"}),
            _FakeOp(position=5, family="observe", verb="screenshot", args={"label": "game-over"}),
        ),
    )
    fake_turn = _FakeAuditTurn({run_id: pkg})
    game_path = _write_game_bundle(tmp_path, run_ids=[run_id], frames_count=2, moves=0)

    # Act
    report = audit_games([game_path], turn=fake_turn)

    # Assert
    assert len(report.games[0].second_resets) == 1
    assert report.games[0].ok is False
    assert report.violations >= 1


def test_audit_flags_non_arrow_window_key_as_violation(tmp_path: Path) -> None:
    """A non-arrow window key such as 'undo' is recorded in non_arrow_inputs and not counted as a move."""
    # Arrange
    run_id = "run_223344556677"
    pkg = _FakePackage(
        run_id=run_id,
        operations=(
            _FakeOp(position=1, family="instrument", verb="call", args={"name": "reset"}),
            _FakeOp(position=2, family="window", verb="key", args={"key": "undo"}),
            _FakeOp(position=3, family="observe", verb="screenshot", args={"label": "start"}),
            _FakeOp(position=4, family="observe", verb="screenshot", args={"label": "game-over"}),
        ),
    )
    fake_turn = _FakeAuditTurn({run_id: pkg})
    game_path = _write_game_bundle(tmp_path, run_ids=[run_id], frames_count=2, moves=0)

    # Act
    report = audit_games([game_path], turn=fake_turn)

    # Assert
    assert len(report.games[0].non_arrow_inputs) == 1
    assert report.games[0].non_arrow_inputs[0]["key"] == "undo"
    assert report.games[0].moves == 0
    assert report.games[0].ok is False


def test_audit_frames_jsonl_mismatch_counts_as_violation(tmp_path: Path) -> None:
    """Disagreement between frames.jsonl line count and package screenshot count is a violation."""
    # Arrange
    run_id = "run_334455667788"
    pkg = _FakePackage(
        run_id=run_id,
        operations=(
            _FakeOp(position=1, family="instrument", verb="call", args={"name": "reset"}),
            _FakeOp(position=2, family="window", verb="key", args={"key": "up"}),
            _FakeOp(position=3, family="observe", verb="screenshot", args={"label": "start"}),
            _FakeOp(position=4, family="observe", verb="screenshot", args={"label": "move-00001"}),
            _FakeOp(position=5, family="observe", verb="screenshot", args={"label": "game-over"}),
        ),
    )
    fake_turn = _FakeAuditTurn({run_id: pkg})
    game_path = _write_game_bundle(tmp_path, run_ids=[run_id], frames_count=2, moves=1)

    # Act
    report = audit_games([game_path], turn=fake_turn)

    # Assert
    assert report.games[0].frames_count == 2
    assert report.games[0].screenshot_count == 3
    assert report.games[0].ok is False
    assert report.violations >= 1


def test_audit_clean_game_has_zero_violations_and_exits_0(tmp_path: Path) -> None:
    """A clean game with allowed tools, arrow key, and matching frames passes with exit 0."""
    # Arrange
    run_id = "run_445566778899"
    pkg = _FakePackage(
        run_id=run_id,
        operations=(
            _FakeOp(position=1, family="instrument", verb="call", args={"name": "reset"}),
            _FakeOp(position=2, family="instrument", verb="call", args={"name": "get_state"}),
            _FakeOp(position=3, family="instrument", verb="call", args={"name": "simulate_move"}),
            _FakeOp(position=4, family="instrument", verb="call", args={"name": "get_rules"}),
            _FakeOp(position=5, family="instrument", verb="call", args={"name": "get_ready"}),
            _FakeOp(position=6, family="window", verb="key", args={"key": "up"}),
            _FakeOp(position=7, family="observe", verb="screenshot", args={"label": "start"}),
            _FakeOp(position=8, family="observe", verb="screenshot", args={"label": "move-00001"}),
            _FakeOp(position=9, family="observe", verb="screenshot", args={"label": "game-over"}),
        ),
    )
    fake_turn = _FakeAuditTurn({run_id: pkg})
    game_path = _write_game_bundle(tmp_path, run_ids=[run_id], frames_count=3, moves=1)

    # Act
    report = audit_games([game_path], turn=fake_turn)
    exit_code = _run_audit(
        argparse.Namespace(results=[game_path], debug=False, out=tmp_path / "audit.json"),
        turn=fake_turn,
    )

    # Assert
    assert report.violations == 0
    assert report.games[0].ok is True
    assert exit_code == 0


def test_audit_reads_real_taketurn_run_package_round_trip(tmp_path: Path) -> None:
    """Audit reads a real RunPackage written by RunPackageWriter through real TakeTurn.runs.load."""
    # Arrange
    run_id = "run_5566778899aa"
    interaction = Interaction(
        interaction_id="int_a00000000001",
        session_id="ses_audit_0001",  # type: ignore[arg-type]
        operations=(
            Operation(
                operation_id="op_0001",
                position=1,
                family="instrument",
                verb="call",
                args={"name": "reset", "arguments": {}},
            ),
            Operation(
                operation_id="op_0002",
                position=2,
                family="window",
                verb="key",
                args={"key": "up"},
            ),
            Operation(
                operation_id="op_0003",
                position=3,
                family="observe",
                verb="screenshot",
                args={"label": "start"},
            ),
            Operation(
                operation_id="op_0004",
                position=4,
                family="observe",
                verb="screenshot",
                args={"label": "move-00001"},
            ),
            Operation(
                operation_id="op_0005",
                position=5,
                family="observe",
                verb="screenshot",
                args={"label": "game-over"},
            ),
        ),
        limits=SequenceLimits(),
        evidence=EvidencePolicy(retention="always"),
        recording=RecordingPolicy(),
    )
    result = SequenceResult(
        interaction_id="int_a00000000001",
        run_id=run_id,
        session_id="ses_audit_0001",  # type: ignore[arg-type]
        status="completed",
        steps=tuple(
            StepResult(
                operation_id=op.operation_id,
                index=idx,
                family=op.family,
                verb=op.verb,
                status="ok",
                started_ms=idx * 10,
                ended_ms=(idx + 1) * 10,
            )
            for idx, op in enumerate(interaction.operations)
        ),
        failing_operation_id=None,
        failing_index=None,
    )
    package = PackageBuilder.build(
        interaction,
        result,
        "2026-12-20T12:00:00+00:00",
        bindings=(),
        window_target=WindowTargetSnapshot(
            target_key="win-audit-1",
            title="Favur 2048",
            client_width=700,
            client_height=800,
        ),
        ended_utc="2026-12-20T12:00:05+00:00",
    )
    storage_root = tmp_path / "store"
    store = StorageManager(storage_root)
    RunPackageWriter(store).write(package, EvidencePolicy(retention="always"))
    game_path = _write_game_bundle(tmp_path, run_ids=[run_id], frames_count=3, moves=1)
    real_turn = taketurn.TakeTurn(storage_root=storage_root)

    try:
        # Act
        report = audit_games([game_path], turn=real_turn)

        # Assert
        assert report.games[0].unreadable == ()
        assert report.games[0].moves == 1
        assert report.games[0].screenshot_count == 3
        assert report.games[0].ok is True
        assert report.violations == 0
    finally:
        real_turn.shutdown()
