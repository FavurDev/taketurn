"""Deterministic corpus generator, live MCP recorder, and offline reader.

Produces and validates JSONL corpora of ``simulate_move`` tool outputs from the
live 2048 game for Sub-suite 8 offline verification against the frozen engine
oracle (:mod:`autoplayer.engine.model`).
"""

from __future__ import annotations

import copy
import json
import os
import random
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from autoplayer.engine import model
from autoplayer.engine.rules_spec import CANONICAL_SPEC
from harness.errors import HarnessError

CORPUS_SCHEMA_ID: str = "taketurn-demo/simulate-corpus/1"
SIMULATE_SCHEMA_ID: str = "favur2048/simulate-move/1"
RULES_SCHEMA_ID: str = "favur2048/rules/1"
DIRECTIONS: tuple[str, ...] = ("up", "down", "left", "right")
EDGE_CLASSES: tuple[str, ...] = (
    "full_no_merges",
    "full_with_merges",
    "single_empty",
    "high_tile_2_15",
    "all_same_rows",
    "partially_illegal",
)

EDGE_BOARDS: tuple[tuple[str, list[list[int]]], ...] = (
    (
        "full_no_merges",
        [
            [2, 4, 8, 16],
            [32, 64, 128, 256],
            [512, 1024, 2048, 4096],
            [2, 4, 8, 16],
        ],
    ),
    (
        "full_with_merges",
        [
            [2, 2, 4, 8],
            [16, 32, 64, 128],
            [256, 512, 1024, 2048],
            [4, 8, 16, 32],
        ],
    ),
    (
        "single_empty",
        [
            [2, 4, 8, 16],
            [32, 64, 128, 256],
            [512, 1024, 2048, 4096],
            [2, 4, 8, 0],
        ],
    ),
    (
        "high_tile_2_15",
        [
            [32768, 16384, 8192, 4096],
            [2048, 1024, 512, 256],
            [128, 64, 32, 16],
            [8, 4, 2, 0],
        ],
    ),
    (
        "all_same_rows",
        [
            [2, 2, 2, 2],
            [4, 4, 4, 4],
            [8, 8, 8, 8],
            [16, 16, 16, 16],
        ],
    ),
    (
        "partially_illegal",
        [
            [2, 0, 0, 0],
            [0, 0, 0, 0],
            [0, 0, 0, 0],
            [0, 0, 0, 0],
        ],
    ),
)


class CorpusError(HarnessError):
    """Typed error raised on corpus recording or validation failures."""

    def __init__(self, message: str, *, reason: str) -> None:
        """Initialise the corpus error with a message and machine-readable reason.

        Args:
            message: Human-readable failure description.
            reason: Short machine-readable reason identifier.
        """
        super().__init__(message, reason=reason)


@dataclass(frozen=True)
class CorpusFile:
    """Parsed and validated offline corpus artifact."""

    header: dict[str, Any]
    entries: list[dict[str, Any]]


def _playout_one(rng: random.Random) -> list[list[int]]:
    """Run one seeded random-legal playout over the frozen engine oracle."""
    state: tuple[int, ...] = (0,) * 16
    for _ in range(2):
        empties = [idx for idx, val in enumerate(state) if val == 0]
        cell = rng.choice(empties)
        value = 2 if rng.random() < 0.9 else 4
        state = model.apply_spawn(state, cell, value)

    steps = rng.randint(1, 40)
    for _ in range(steps):
        legal = model.legal_moves(state)
        if not legal:
            break
        direction = rng.choice(legal)
        slid, _delta, _changed = model.slide(state, direction)
        outcomes = model.spawn_outcomes(slid, CANONICAL_SPEC)
        if not outcomes:
            state = slid
            break
        roll = rng.random()
        cumulative = 0.0
        chosen = outcomes[-1]
        for outcome in outcomes:
            cumulative += outcome[2]
            if cumulative > roll:
                chosen = outcome
                break
        state = model.apply_spawn(slid, chosen[0], chosen[1])
    return model.to_board(state)


def generate_boards(n: int, seed: int) -> list[list[list[int]]]:
    """Generate ``n`` deterministic 4x4 boards: fixed edge set first, then playouts.

    Args:
        n: Number of boards to generate. Must be >= 0.
        seed: Integer seed for the local ``random.Random`` playout RNG.

    Returns:
        List of ``n`` 4x4 integer grids (0 = empty, powers of two = tiles).

    Raises:
        ValueError: If ``n < 0``.
    """
    if n < 0:
        raise ValueError(f"n must be >= 0, got {n}")
    if n == 0:
        return []

    result: list[list[list[int]]] = []
    for _class_name, grid in EDGE_BOARDS:
        if len(result) == n:
            break
        result.append(copy.deepcopy(grid))

    rng = random.Random(seed)
    while len(result) < n:
        result.append(_playout_one(rng))
    return result


def classify_board(board: list[list[int]]) -> frozenset[str]:
    """Classify a 4x4 board into its documented edge-class membership.

    Args:
        board: 4x4 integer grid accepted by :func:`autoplayer.engine.model.from_board`.

    Returns:
        Frozen set of matching edge-class names from :data:`EDGE_CLASSES`.

    Raises:
        ValueError: If ``board`` is not a valid 4x4 power-of-two grid.
    """
    state = model.from_board(board)
    classes: set[str] = set()
    cells = [cell for row in board for cell in row]
    empties = cells.count(0)

    if empties == 0:
        has_adjacent_equal = False
        for r in range(4):
            for c in range(4):
                val = board[r][c]
                if c + 1 < 4 and board[r][c + 1] == val:
                    has_adjacent_equal = True
                if r + 1 < 4 and board[r + 1][c] == val:
                    has_adjacent_equal = True
        if has_adjacent_equal:
            classes.add("full_with_merges")
        else:
            classes.add("full_no_merges")

    if empties == 1:
        classes.add("single_empty")

    if 32768 in cells:
        classes.add("high_tile_2_15")

    if all(row[0] != 0 and all(cell == row[0] for cell in row) for row in board):
        classes.add("all_same_rows")

    legal = model.legal_moves(state)
    if 0 < len(legal) < 4:
        classes.add("partially_illegal")

    return frozenset(classes)


def _decode_tool_result(result: Any) -> dict[str, Any]:
    """Decode a TakeTurn ToolResult into a plain dictionary.

    Mirrors the decoding order of the clip helpers without importing ``scripts``.

    Raises:
        CorpusError: With ``reason="load_mismatch"`` if the result is an error
            or cannot be decoded into a mapping.
    """
    if getattr(result, "is_error", False):
        raise CorpusError(
            f"Instrument tool call returned error: {result!r}",
            reason="load_mismatch",
        )
    structured = getattr(result, "structured", None)
    if isinstance(structured, Mapping):
        return dict(structured)
    content = getattr(result, "content", result)
    if isinstance(content, Mapping):
        return dict(content)
    if isinstance(content, str):
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as exc:
            raise CorpusError(
                f"Could not decode JSON tool result: {exc}",
                reason="load_mismatch",
            ) from exc
        if isinstance(parsed, Mapping):
            return dict(parsed)
    if isinstance(content, Sequence):
        for item in content:
            if isinstance(item, Mapping) and ("board" in item or "schema" in item):
                return dict(item)
        for item in content:
            text = item.get("text") if isinstance(item, Mapping) else getattr(item, "text", None)
            if isinstance(text, str):
                try:
                    parsed = json.loads(text)
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed, Mapping):
                    return dict(parsed)
    raise CorpusError(
        f"Could not decode mapping from tool result: {result!r}",
        reason="load_mismatch",
    )


def _git_head() -> str | None:
    """Return the current git HEAD SHA or ``None`` if unavailable."""
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except Exception:  # noqa: BLE001 — git metadata is best-effort only
        return None
    if completed.returncode == 0:
        head = completed.stdout.strip()
        return head or None
    return None


def _utc_now() -> str:
    """Return the current UTC timestamp in ISO-8601 format ending in ``Z``."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_line(handle: Any, payload: Mapping[str, Any]) -> None:
    """Write one compact ASCII JSON line with LF terminator."""
    handle.write(json.dumps(payload, separators=(",", ":"), ensure_ascii=True) + "\n")


def record_corpus(
    boards: int | Sequence[list[list[int]]],
    seed: int,
    out: Path | str,
    *,
    turn: Any,
    session_id: str,
    instrument_id: str = "mcp",
) -> int:
    """Record ``simulate_move`` results from a live game session atomically.

    Args:
        boards: Either an integer count (boards generated via
            :func:`generate_boards`) or an explicit sequence of 4x4 grids.
        seed: Integer seed recorded in the header and used when generating boards.
        out: Destination JSONL path.
        turn: Active TakeTurn facade exposing ``turn.instrument.call``.
        session_id: Attached game session identifier.
        instrument_id: Bound instrument identifier (default ``"mcp"``).

    Returns:
        Number of boards written to ``out``.

    Raises:
        ValueError: If ``boards`` is a negative integer.
        CorpusError: On ``load_mismatch`` or ``schema_mismatch``.
    """
    out_path = Path(out)
    tmp_path = Path(f"{out_path}.tmp")

    if isinstance(boards, int) and not isinstance(boards, bool):
        if boards < 0:
            raise ValueError(f"boards must be >= 0, got {boards}")
        board_list = generate_boards(boards, seed)
    else:
        board_list = [copy.deepcopy(grid) for grid in boards]

    out_path.parent.mkdir(parents=True, exist_ok=True)

    header: dict[str, Any] = {
        "schema": CORPUS_SCHEMA_ID,
        "result_schema": SIMULATE_SCHEMA_ID,
        "rules_schema": RULES_SCHEMA_ID,
        "game_commit": _git_head() or "unknown",
        "boards": len(board_list),
        "seed": seed,
        "generated_utc": _utc_now(),
    }

    handle = tmp_path.open("w", encoding="utf-8", newline="\n")
    try:
        _write_line(handle, header)
        for board in board_list:
            turn.instrument.call(
                session_id,
                "load_board",
                {"board": board, "score": 0},
                instrument=instrument_id,
                raise_on_error=True,
            )
            state_result = turn.instrument.call(
                session_id,
                "get_state",
                {},
                instrument=instrument_id,
                raise_on_error=True,
            )
            state = _decode_tool_result(state_result)
            if state.get("board") != board:
                raise CorpusError(
                    "get_state board differs from loaded board",
                    reason="load_mismatch",
                )
            for direction in DIRECTIONS:
                sim_result = turn.instrument.call(
                    session_id,
                    "simulate_move",
                    {"direction": direction},
                    instrument=instrument_id,
                    raise_on_error=True,
                )
                result = _decode_tool_result(sim_result)
                if result.get("schema") != SIMULATE_SCHEMA_ID:
                    raise CorpusError(
                        f"simulate_move schema id mismatch: {result.get('schema')}",
                        reason="schema_mismatch",
                    )
                if result.get("direction") != direction:
                    raise CorpusError(
                        "simulate_move direction echo mismatch",
                        reason="schema_mismatch",
                    )
                _write_line(
                    handle,
                    {
                        "board": board,
                        "score": 0,
                        "direction": direction,
                        "result": result,
                    },
                )
            if state.get("game_over"):
                turn.instrument.call(
                    session_id,
                    "reset",
                    {"seed": seed},
                    instrument=instrument_id,
                    raise_on_error=True,
                )
        handle.flush()
        os.fsync(handle.fileno())
        handle.close()
    except BaseException:
        if not handle.closed:
            handle.close()
        if tmp_path.exists():
            tmp_path.unlink()
        raise

    try:
        os.replace(tmp_path, out_path)
    except BaseException:
        if tmp_path.exists():
            tmp_path.unlink()
        raise
    return len(board_list)


def read_corpus(path: Path | str) -> CorpusFile:
    """Read and validate an offline JSONL corpus artifact.

    Args:
        path: Path to the JSONL corpus file.

    Returns:
        Validated :class:`CorpusFile` with parsed header and entries.

    Raises:
        CorpusError: With ``reason="bad_header"`` or ``reason="bad_entry"`` if
            any schema id, count, or entry invariant fails.
    """
    raw_lines = Path(path).read_text(encoding="utf-8").splitlines()
    lines = [line for line in raw_lines if line.strip()]
    if not lines:
        raise CorpusError("empty corpus", reason="bad_header")

    try:
        header = json.loads(lines[0])
    except json.JSONDecodeError as exc:
        raise CorpusError(f"invalid header JSON: {exc}", reason="bad_header") from exc

    if not isinstance(header, Mapping):
        raise CorpusError("header is not an object", reason="bad_header")
    if header.get("schema") != CORPUS_SCHEMA_ID:
        raise CorpusError(
            f"corpus schema id mismatch: {header.get('schema')}",
            reason="bad_header",
        )
    if header.get("result_schema") != SIMULATE_SCHEMA_ID:
        raise CorpusError(
            f"result schema id mismatch: {header.get('result_schema')}",
            reason="bad_header",
        )
    boards = header.get("boards")
    if not isinstance(boards, int) or isinstance(boards, bool) or boards < 0:
        raise CorpusError("header boards invalid", reason="bad_header")

    entries: list[dict[str, Any]] = []
    for line in lines[1:]:
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as exc:
            raise CorpusError(f"invalid entry JSON: {exc}", reason="bad_entry") from exc
        if (
            not isinstance(entry, Mapping)
            or "board" not in entry
            or "direction" not in entry
            or "result" not in entry
        ):
            raise CorpusError("entry missing required keys", reason="bad_entry")
        if entry["direction"] not in DIRECTIONS:
            raise CorpusError("entry direction invalid", reason="bad_entry")
        result_obj = entry["result"]
        if not isinstance(result_obj, Mapping) or result_obj.get("schema") != SIMULATE_SCHEMA_ID:
            raise CorpusError("entry result schema id mismatch", reason="bad_entry")
        entries.append(dict(entry))

    if len(entries) != boards * 4:
        raise CorpusError("entry count does not equal boards * 4", reason="bad_header")

    for index in range(boards):
        group = entries[index * 4 : index * 4 + 4]
        if tuple(e["direction"] for e in group) != DIRECTIONS:
            raise CorpusError(
                "board group directions incomplete or out of order",
                reason="bad_entry",
            )

    return CorpusFile(header=dict(header), entries=entries)
