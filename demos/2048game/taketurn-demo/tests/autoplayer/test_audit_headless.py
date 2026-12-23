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


# --- Phase 6 Sprint 3 Task 5: replay audit poster/width/height/ok and _resolve_inputs ---


def test_build_replay_audit_entry_ok_when_700x800_under_15mb_and_poster_exists(
    tmp_path: Path,
) -> None:
    """TEST C3: _build_replay_audit_entry includes poster, width, height, poster_exists, ok=True."""
    # Arrange
    from autoplayer.audit import _build_replay_audit_entry

    game_dir = tmp_path / "game-001"
    game_dir.mkdir(parents=True, exist_ok=True)
    poster_file = game_dir / "1-run_a-poster.png"
    poster_file.write_bytes(b"PNG")
    game_index = {
        "game_id": "game-001",
        "replay": {
            "webp": str(game_dir / "1-run_a.webp"),
            "poster": str(poster_file),
            "bytes": 1000,
            "frames": 5,
            "width": 700,
            "height": 800,
        },
    }

    # Act
    entry = _build_replay_audit_entry(game_index, game_dir=game_dir)

    # Assert
    assert entry["poster"] == str(poster_file)
    assert entry["width"] == 700
    assert entry["height"] == 800
    assert entry["poster_exists"] is True
    assert entry["ok"] is True


def test_build_replay_audit_entry_not_ok_when_bytes_exceed_15mb(tmp_path: Path) -> None:
    """TEST C4: _build_replay_audit_entry marks ok=False when bytes > 15728640."""
    # Arrange
    from autoplayer.audit import _build_replay_audit_entry

    game_dir = tmp_path / "game-002"
    game_dir.mkdir(parents=True, exist_ok=True)
    poster_file = game_dir / "p.png"
    poster_file.write_bytes(b"PNG")
    game_index = {
        "game_id": "game-002",
        "replay": {
            "webp": "a.webp",
            "poster": str(poster_file),
            "bytes": 15728641,
            "frames": 5,
            "width": 700,
            "height": 800,
        },
    }

    # Act
    entry = _build_replay_audit_entry(game_index, game_dir=game_dir)

    # Assert
    assert entry["ok"] is False
    assert entry["webp_bytes"] == 15728641


def test_build_replay_audit_entry_not_ok_for_wrong_dimensions(tmp_path: Path) -> None:
    """TEST C5: _build_replay_audit_entry marks ok=False for non-700x800 dimensions."""
    # Arrange
    from autoplayer.audit import _build_replay_audit_entry

    game_dir = tmp_path / "game-003"
    game_dir.mkdir(parents=True, exist_ok=True)
    poster_file = game_dir / "p.png"
    poster_file.write_bytes(b"PNG")
    bad_w = {
        "game_id": "g-w",
        "replay": {
            "poster": str(poster_file),
            "bytes": 1000,
            "frames": 5,
            "width": 699,
            "height": 800,
        },
    }
    bad_h = {
        "game_id": "g-h",
        "replay": {
            "poster": str(poster_file),
            "bytes": 1000,
            "frames": 5,
            "width": 700,
            "height": 799,
        },
    }

    # Act / Assert
    assert _build_replay_audit_entry(bad_w, game_dir=game_dir)["ok"] is False
    assert _build_replay_audit_entry(bad_h, game_dir=game_dir)["ok"] is False


def test_build_replay_audit_entry_not_ok_when_poster_missing_or_none(tmp_path: Path) -> None:
    """TEST C6: _build_replay_audit_entry marks ok=False when poster is None or absent."""
    # Arrange
    from autoplayer.audit import _build_replay_audit_entry

    game_dir = tmp_path / "game-004"
    game_dir.mkdir(parents=True, exist_ok=True)
    none_poster = {
        "game_id": "g-none",
        "replay": {"poster": None, "bytes": 1000, "frames": 5, "width": 700, "height": 800},
    }
    missing_poster = {
        "game_id": "g-miss",
        "replay": {
            "poster": "missing.png",
            "bytes": 1000,
            "frames": 5,
            "width": 700,
            "height": 800,
        },
    }

    # Act
    entry_none = _build_replay_audit_entry(none_poster, game_dir=game_dir)
    entry_miss = _build_replay_audit_entry(missing_poster, game_dir=game_dir)

    # Assert
    assert entry_none["poster_exists"] is False
    assert entry_none["ok"] is False
    assert entry_miss["poster_exists"] is False
    assert entry_miss["ok"] is False


def test_build_replay_audit_entry_handles_missing_replay_block(tmp_path: Path) -> None:
    """TEST C7: _build_replay_audit_entry handles a missing replay block without raising."""
    # Arrange
    from autoplayer.audit import _build_replay_audit_entry

    # Act
    entry = _build_replay_audit_entry({"game_id": "g-empty"}, game_dir=tmp_path)

    # Assert
    assert entry["ok"] is False
    assert entry["width"] is None
    assert entry["height"] is None
    assert entry["poster"] is None


def test_resolve_inputs_follows_game_json_and_skips_none(tmp_path: Path) -> None:
    """TEST D1: _resolve_inputs follows game_json from bench results and skips None."""
    # Arrange
    from autoplayer.audit import _resolve_inputs

    g1 = tmp_path / "g1" / "game.json"
    g1.parent.mkdir(parents=True, exist_ok=True)
    g1.write_text("{}", encoding="utf-8")
    results_file = tmp_path / "r.json"
    results_file.write_text(
        json.dumps({"games": [{"game_json": str(g1)}, {"game_json": None}]}),
        encoding="utf-8",
    )

    # Act
    resolved = _resolve_inputs([results_file])

    # Assert
    assert resolved == [g1]


# --- Phase 8 Sprint 2 Task 4: full-session instrumentation call audit ---


def test_audit_flags_disallowed_tool_before_first_reset_with_index_and_tool_name(
    tmp_path: Path,
) -> None:
    """A disallowed setup/write call before the first reset fails the game with call index and tool."""
    # Arrange
    run_id = "run_p8s2t4_0001"
    pkg = _FakePackage(
        run_id=run_id,
        operations=(
            _FakeOp(position=1, family="instrument", verb="call", args={"name": "load_board"}),
            _FakeOp(position=2, family="instrument", verb="call", args={"name": "reset"}),
            _FakeOp(position=3, family="observe", verb="screenshot", args={"label": "start"}),
            _FakeOp(position=4, family="observe", verb="screenshot", args={"label": "game-over"}),
        ),
    )
    fake_turn = _FakeAuditTurn({run_id: pkg})
    game_path = _write_game_bundle(tmp_path, run_ids=[run_id], frames_count=2, moves=0)

    # Act
    report = audit_games([game_path], turn=fake_turn)

    # Assert
    assert report.games[0].ok is False
    assert report.violations >= 1
    assert list(report.games[0].disallowed_calls) == [
        {"run_id": run_id, "op_index": 0, "tool": "load_board"}
    ]


def test_audit_flags_disallowed_tool_when_session_has_no_reset(tmp_path: Path) -> None:
    """A disallowed instrumentation call in a session with no reset fails with call index and tool."""
    # Arrange
    run_id = "run_p8s2t4_0002"
    pkg = _FakePackage(
        run_id=run_id,
        operations=(
            _FakeOp(position=1, family="instrument", verb="call", args={"name": "set_score"}),
            _FakeOp(position=2, family="observe", verb="screenshot", args={"label": "start"}),
            _FakeOp(position=3, family="observe", verb="screenshot", args={"label": "game-over"}),
        ),
    )
    fake_turn = _FakeAuditTurn({run_id: pkg})
    game_path = _write_game_bundle(tmp_path, run_ids=[run_id], frames_count=2, moves=0)

    # Act
    report = audit_games([game_path], turn=fake_turn)

    # Assert
    assert report.games[0].ok is False
    assert report.violations >= 1
    assert list(report.games[0].disallowed_calls) == [
        {"run_id": run_id, "op_index": 0, "tool": "set_score"}
    ]


def test_audit_flags_instrument_call_before_first_reset_even_if_allowlisted(
    tmp_path: Path,
) -> None:
    """Any instrumentation call made before the first reset is flagged with call index and tool."""
    # Arrange
    run_id = "run_p8s2t4_0003"
    pkg = _FakePackage(
        run_id=run_id,
        operations=(
            _FakeOp(position=1, family="instrument", verb="call", args={"name": "get_state"}),
            _FakeOp(position=2, family="instrument", verb="call", args={"name": "reset"}),
            _FakeOp(position=3, family="observe", verb="screenshot", args={"label": "start"}),
            _FakeOp(position=4, family="observe", verb="screenshot", args={"label": "game-over"}),
        ),
    )
    fake_turn = _FakeAuditTurn({run_id: pkg})
    game_path = _write_game_bundle(tmp_path, run_ids=[run_id], frames_count=2, moves=0)

    # Act
    report = audit_games([game_path], turn=fake_turn)

    # Assert
    assert report.games[0].ok is False
    assert report.violations >= 1
    assert list(report.games[0].disallowed_calls) == [
        {"run_id": run_id, "op_index": 0, "tool": "get_state"}
    ]


def test_resolve_inputs_resolves_relative_game_json_against_results_parent(tmp_path: Path) -> None:
    """TEST D2: _resolve_inputs resolves relative game_json against results file parent."""
    # Arrange
    from autoplayer.audit import _resolve_inputs

    results_dir = tmp_path / "results"
    g1 = results_dir / "g1" / "game.json"
    g1.parent.mkdir(parents=True, exist_ok=True)
    g1.write_text("{}", encoding="utf-8")
    results_file = results_dir / "r.json"
    results_file.write_text(
        json.dumps({"games": [{"game_json": "g1/game.json"}]}),
        encoding="utf-8",
    )

    # Act
    resolved = _resolve_inputs([results_file])

    # Assert
    assert resolved == [g1]
