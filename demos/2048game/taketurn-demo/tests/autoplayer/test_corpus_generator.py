"""Headless unit tests for autoplayer.corpus and CLI parser (Phase 6 Sprint 2 Task 2)."""

from __future__ import annotations

import ast
import copy
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from autoplayer.__main__ import build_parser
from autoplayer.corpus import (
    CORPUS_SCHEMA_ID,
    DIRECTIONS,
    EDGE_BOARDS,
    EDGE_CLASSES,
    SIMULATE_SCHEMA_ID,
    CorpusError,
    classify_board,
    generate_boards,
    read_corpus,
    record_corpus,
)
from autoplayer.engine import model


@dataclass(frozen=True)
class _FakeToolResult:
    """Minimal ToolResult test double exposing ``structured`` and ``is_error``."""

    structured: dict[str, Any]
    is_error: bool = False


class _FakeInstrument:
    """Scriptable ``turn.instrument`` test double recording every ``call``."""

    def __init__(self, handler: Callable[[str, dict[str, Any]], dict[str, Any]]) -> None:
        self._handler = handler
        self.calls: list[tuple[str, str, dict[str, Any], str | None, bool]] = []

    def call(
        self,
        session_id: str,
        tool: str,
        params: dict[str, Any],
        *,
        instrument: str | None = None,
        raise_on_error: bool = True,
    ) -> _FakeToolResult:
        self.calls.append((session_id, tool, copy.deepcopy(params), instrument, raise_on_error))
        return _FakeToolResult(structured=self._handler(tool, params))


class _FakeTurn:
    """Minimal TakeTurn facade double exposing only ``.instrument``."""

    def __init__(self, handler: Callable[[str, dict[str, Any]], dict[str, Any]]) -> None:
        self.instrument = _FakeInstrument(handler)


def _sample_boards() -> list[list[list[int]]]:
    """Return three small deterministic 4x4 grids for fake-turn recorder tests."""
    return [
        [[2, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
        [[2, 2, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
        [[2, 4, 8, 16], [0, 0, 0, 0], [0, 0, 0, 0], [0, 0, 0, 0]],
    ]


def _make_happy_fake_turn(
    *,
    sim_schema: str = SIMULATE_SCHEMA_ID,
    mismatch_get_state: bool = False,
) -> tuple[_FakeTurn, dict[tuple[int, str], dict[str, Any]]]:
    """Build a FakeTurn that echoes loaded boards and returns deterministic simulate payloads."""
    state: dict[str, Any] = {"board": None, "board_idx": -1}
    expected_results: dict[tuple[int, str], dict[str, Any]] = {}

    def _handler(tool: str, params: dict[str, Any]) -> dict[str, Any]:
        if tool == "load_board":
            state["board"] = copy.deepcopy(params["board"])
            state["board_idx"] += 1
            return {"ok": True}
        if tool == "get_state":
            board = copy.deepcopy(state["board"])
            if mismatch_get_state:
                board[3][3] = 2048 if board[3][3] != 2048 else 4096
            return {"board": board, "score": 0}
        if tool == "simulate_move":
            direction = str(params["direction"])
            payload: dict[str, Any] = {
                "schema": sim_schema,
                "direction": direction,
                "legal": True,
                "board_after_slide": copy.deepcopy(state["board"]),
                "board": copy.deepcopy(state["board"]),
                "score_delta": 0,
                "score": 0,
                "spawn": None,
                "game_over": False,
                "move_count": 1,
            }
            expected_results[(state["board_idx"], direction)] = copy.deepcopy(payload)
            return payload
        raise AssertionError(f"Unexpected tool call: {tool}")

    return _FakeTurn(_handler), expected_results


# ---------------------------------------------------------------------------
# TEST 1 - TEST 5: generate_boards and classify_board
# ---------------------------------------------------------------------------


def test_generate_boards_is_deterministic_across_two_calls() -> None:
    # Arrange & Act
    first = generate_boards(1000, 6)
    second = generate_boards(1000, 6)

    # Assert
    assert len(first) == 1000
    assert first == second


def test_generate_boards_differs_for_different_seed() -> None:
    # Arrange & Act
    boards_seed_6 = generate_boards(50, 6)
    boards_seed_7 = generate_boards(50, 7)

    # Assert
    assert boards_seed_6 != boards_seed_7


def test_generate_boards_covers_every_documented_edge_class() -> None:
    # Arrange
    boards = generate_boards(1000, 6)
    prefix = boards[: len(EDGE_BOARDS)]

    # Act
    covered_all: set[str] = set()
    for board in boards:
        covered_all.update(classify_board(board))

    covered_prefix: set[str] = set()
    for board in prefix:
        covered_prefix.update(classify_board(board))

    # Assert
    assert set(EDGE_CLASSES) <= covered_all
    assert set(EDGE_CLASSES) <= covered_prefix


def test_every_generated_board_is_valid_for_oracle() -> None:
    # Arrange
    boards = generate_boards(200, 6)

    # Act & Assert
    for board in boards:
        assert len(board) == 4
        for row in board:
            assert len(row) == 4
            for cell in row:
                assert isinstance(cell, int) and not isinstance(cell, bool)
        state = model.from_board(board)
        assert len(state) == 16


def test_generate_boards_boundary_counts() -> None:
    # Arrange & Act
    empty = generate_boards(0, 6)

    # Assert
    assert empty == []
    with pytest.raises(ValueError):
        generate_boards(-1, 6)


# ---------------------------------------------------------------------------
# TEST 6 - TEST 9: record_corpus atomic write and error paths
# ---------------------------------------------------------------------------


def test_record_corpus_happy_path_writes_header_and_four_entries_atomically(
    tmp_path: Path,
) -> None:
    # Arrange
    boards = _sample_boards()
    out_path = tmp_path / "out.jsonl"
    tmp_file = Path(f"{out_path}.tmp")
    fake, expected_results = _make_happy_fake_turn()

    # Act
    written = record_corpus(boards, 6, out_path, turn=fake, session_id="s1")

    # Assert
    assert written == 3
    assert out_path.exists()
    assert not tmp_file.exists()

    lines = out_path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 + 3 * 4

    header = json.loads(lines[0])
    assert header["schema"] == CORPUS_SCHEMA_ID
    assert header["result_schema"] == SIMULATE_SCHEMA_ID
    assert header["boards"] == 3
    assert header["seed"] == 6
    assert isinstance(header["generated_utc"], str) and header["generated_utc"].endswith("Z")
    assert isinstance(header["game_commit"], str)

    entries = [json.loads(line) for line in lines[1:]]
    for board_idx in range(3):
        group = entries[board_idx * 4 : board_idx * 4 + 4]
        assert tuple(entry["direction"] for entry in group) == DIRECTIONS
        for entry in group:
            assert entry["board"] == boards[board_idx]
            assert entry["result"] == expected_results[(board_idx, entry["direction"])]


def test_record_corpus_load_mismatch_raises_and_leaves_no_output_file(tmp_path: Path) -> None:
    # Arrange
    boards = _sample_boards()
    out_path = tmp_path / "out.jsonl"
    tmp_file = Path(f"{out_path}.tmp")
    fake, _ = _make_happy_fake_turn(mismatch_get_state=True)

    # Act & Assert
    with pytest.raises(CorpusError) as exc_info:
        record_corpus(boards, 6, out_path, turn=fake, session_id="s1")

    assert exc_info.value.reason == "load_mismatch"
    assert not out_path.exists()
    assert not tmp_file.exists()


def test_record_corpus_schema_mismatch_raises_and_leaves_no_output_file(tmp_path: Path) -> None:
    # Arrange
    boards = _sample_boards()
    out_path = tmp_path / "out.jsonl"
    tmp_file = Path(f"{out_path}.tmp")
    fake, _ = _make_happy_fake_turn(sim_schema="favur2048/simulate-move/0")

    # Act & Assert
    with pytest.raises(CorpusError) as exc_info:
        record_corpus(boards, 6, out_path, turn=fake, session_id="s1")

    assert exc_info.value.reason == "schema_mismatch"
    assert not out_path.exists()
    assert not tmp_file.exists()


def test_record_corpus_leaves_preexisting_output_untouched_on_failure(tmp_path: Path) -> None:
    # Arrange
    boards = _sample_boards()
    out_path = tmp_path / "out.jsonl"
    tmp_file = Path(f"{out_path}.tmp")
    out_path.write_text("previous", encoding="utf-8")
    fake, _ = _make_happy_fake_turn(mismatch_get_state=True)

    # Act & Assert
    with pytest.raises(CorpusError):
        record_corpus(boards, 6, out_path, turn=fake, session_id="s1")

    assert out_path.read_text(encoding="utf-8") == "previous"
    assert not tmp_file.exists()


# ---------------------------------------------------------------------------
# TEST 10 - TEST 12: read_corpus round-trip and refusal paths
# ---------------------------------------------------------------------------


def test_read_corpus_round_trips_recorded_file(tmp_path: Path) -> None:
    # Arrange
    boards = _sample_boards()
    out_path = tmp_path / "out.jsonl"
    fake, _ = _make_happy_fake_turn()
    record_corpus(boards, 6, out_path, turn=fake, session_id="s1")

    # Act
    corpus_file = read_corpus(out_path)

    # Assert
    assert corpus_file.header["schema"] == CORPUS_SCHEMA_ID
    assert len(corpus_file.entries) == 12


def test_read_corpus_refuses_tampered_header_schema_id(tmp_path: Path) -> None:
    # Arrange
    boards = _sample_boards()
    out_path = tmp_path / "out.jsonl"
    fake, _ = _make_happy_fake_turn()
    record_corpus(boards, 6, out_path, turn=fake, session_id="s1")

    lines = out_path.read_text(encoding="utf-8").splitlines()
    header = json.loads(lines[0])
    header["schema"] = "taketurn-demo/simulate-corpus/0"
    lines[0] = json.dumps(header, separators=(",", ":"))
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Act & Assert
    with pytest.raises(CorpusError) as exc_info:
        read_corpus(out_path)
    assert exc_info.value.reason == "bad_header"


def test_read_corpus_refuses_tampered_result_schema_and_wrong_entry_count(
    tmp_path: Path,
) -> None:
    # Arrange
    boards = _sample_boards()
    source_path = tmp_path / "source.jsonl"
    fake, _ = _make_happy_fake_turn()
    record_corpus(boards, 6, source_path, turn=fake, session_id="s1")
    original_lines = source_path.read_text(encoding="utf-8").splitlines()

    bad_result_schema_path = tmp_path / "bad_result_schema.jsonl"
    bad_header = json.loads(original_lines[0])
    bad_header["result_schema"] = "favur2048/simulate-move/0"
    bad_result_schema_lines = [
        json.dumps(bad_header, separators=(",", ":")),
        *original_lines[1:],
    ]
    bad_result_schema_path.write_text(
        "\n".join(bad_result_schema_lines) + "\n", encoding="utf-8"
    )

    truncated_path = tmp_path / "truncated.jsonl"
    truncated_path.write_text("\n".join(original_lines[:-1]) + "\n", encoding="utf-8")

    # Act & Assert
    with pytest.raises(CorpusError) as exc_schema:
        read_corpus(bad_result_schema_path)
    assert exc_schema.value.reason == "bad_header"

    with pytest.raises(CorpusError) as exc_count:
        read_corpus(truncated_path)
    assert exc_count.value.reason == "bad_header"


# ---------------------------------------------------------------------------
# TEST 13: AST import purity scan of autoplayer/corpus.py
# ---------------------------------------------------------------------------


def test_corpus_module_import_purity() -> None:
    # Arrange
    corpus_path = Path(__file__).resolve().parents[2] / "autoplayer" / "corpus.py"
    tree = ast.parse(corpus_path.read_text(encoding="utf-8"))

    # Act
    imported_modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_modules.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_modules.append(node.module)

    # Assert
    for mod in imported_modules:
        assert mod != "taketurn" and not mod.startswith("taketurn.")
        assert not mod.startswith("src.") and mod != "src"
        assert not mod.startswith("scripts.") and mod != "scripts"


# ---------------------------------------------------------------------------
# TEST 14: CLI argparse (autoplayer.__main__.build_parser)
# ---------------------------------------------------------------------------


def test_cli_parser_corpus_subcommand_defaults_and_options() -> None:
    # Arrange
    parser = build_parser()

    # Act
    default_args = parser.parse_args(["corpus", "--out", "out.jsonl"])
    custom_args = parser.parse_args(
        [
            "corpus",
            "--out",
            "custom.jsonl",
            "--boards",
            "25",
            "--seed",
            "99",
            "--platform",
            "windows",
            "--debug",
        ]
    )

    # Assert
    assert default_args.command == "corpus"
    assert default_args.boards == 1000
    assert default_args.seed == 6
    assert default_args.out == Path("out.jsonl")
    assert default_args.platform is None
    assert default_args.debug is False

    assert custom_args.command == "corpus"
    assert custom_args.boards == 25
    assert custom_args.seed == 99
    assert custom_args.out == Path("custom.jsonl")
    assert custom_args.platform == "windows"
    assert custom_args.debug is True

    with pytest.raises(SystemExit) as exc_missing_out:
        parser.parse_args(["corpus"])
    assert exc_missing_out.value.code == 2

    with pytest.raises(SystemExit) as exc_unknown_cmd:
        parser.parse_args(["play"])
    assert exc_unknown_cmd.value.code == 2
