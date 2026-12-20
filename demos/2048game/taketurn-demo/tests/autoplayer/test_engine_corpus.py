"""Sub-suite 8 corpus-match tests over the committed simulate_move corpus."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from autoplayer.corpus import (
    CORPUS_SCHEMA_ID,
    DIRECTIONS,
    SIMULATE_SCHEMA_ID,
    CorpusError,
    read_corpus,
)
from autoplayer.engine.model import check_against, from_board
from autoplayer.engine.rules_spec import CANONICAL_SPEC

CORPUS_PATH = Path(__file__).parent / "corpus" / "simulate-corpus-v1.jsonl"


def _write_tampered(
    tmp_path: Path,
    *,
    mutate_header: Callable[[dict[str, Any]], None] | None = None,
    mutate_entry: Callable[[dict[str, Any]], None] | None = None,
    drop_last: bool = False,
) -> Path:
    """Copy the committed corpus to ``tmp_path`` and apply a requested mutation."""
    lines = CORPUS_PATH.read_text(encoding="utf-8").splitlines()
    if mutate_header is not None:
        header = json.loads(lines[0])
        mutate_header(header)
        lines[0] = json.dumps(header, separators=(",", ":"))
    if mutate_entry is not None:
        entry = json.loads(lines[1])
        mutate_entry(entry)
        lines[1] = json.dumps(entry, separators=(",", ":"))
    if drop_last:
        lines = lines[:-1]
    tampered = tmp_path / "tampered.jsonl"
    tampered.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return tampered


def test_committed_corpus_header_and_size() -> None:
    # Arrange & Act
    assert CORPUS_PATH.exists(), f"Missing committed corpus artifact: {CORPUS_PATH}"
    corpus_file = read_corpus(CORPUS_PATH)
    line_count = len(CORPUS_PATH.read_text(encoding="utf-8").splitlines())

    # Assert
    assert corpus_file.header["schema"] == CORPUS_SCHEMA_ID
    assert corpus_file.header["result_schema"] == SIMULATE_SCHEMA_ID
    assert corpus_file.header["boards"] >= 1000
    assert len(corpus_file.entries) == corpus_file.header["boards"] * 4
    assert line_count == 1 + corpus_file.header["boards"] * 4


def test_every_corpus_entry_all_four_directions_matches_model() -> None:
    # Arrange
    corpus_file = read_corpus(CORPUS_PATH)
    mismatches: list[tuple[Any, str, Any]] = []

    # Act
    for entry in corpus_file.entries:
        state = from_board(entry["board"])
        check = check_against(entry["result"], state, CANONICAL_SPEC)
        if not check.match:
            mismatches.append((entry["board"], entry["direction"], check))

    # Assert
    assert len(mismatches) == 0, f"Found {len(mismatches)} mismatches; first={mismatches[0]!r}"
    boards_count = corpus_file.header["boards"]
    for idx in range(boards_count):
        group = corpus_file.entries[idx * 4 : idx * 4 + 4]
        assert tuple(entry["direction"] for entry in group) == DIRECTIONS


def test_tampered_header_schema_id_is_refused(tmp_path: Path) -> None:
    # Arrange
    def _tamper(header: dict[str, Any]) -> None:
        header["schema"] = "taketurn-demo/simulate-corpus/0"

    tampered = _write_tampered(tmp_path, mutate_header=_tamper)

    # Act & Assert
    with pytest.raises(CorpusError) as exc_info:
        read_corpus(tampered)
    assert exc_info.value.reason == "bad_header"


def test_tampered_result_schema_id_is_refused(tmp_path: Path) -> None:
    # Arrange
    def _tamper(header: dict[str, Any]) -> None:
        header["result_schema"] = "favur2048/simulate-move/0"

    tampered = _write_tampered(tmp_path, mutate_header=_tamper)

    # Act & Assert
    with pytest.raises(CorpusError) as exc_info:
        read_corpus(tampered)
    assert exc_info.value.reason == "bad_header"


def test_tampered_entry_result_schema_id_is_refused(tmp_path: Path) -> None:
    # Arrange
    def _tamper(entry: dict[str, Any]) -> None:
        entry["result"]["schema"] = "favur2048/simulate-move/0"

    tampered = _write_tampered(tmp_path, mutate_entry=_tamper)

    # Act & Assert
    with pytest.raises(CorpusError) as exc_info:
        read_corpus(tampered)
    assert exc_info.value.reason == "bad_entry"


def test_truncated_corpus_is_refused(tmp_path: Path) -> None:
    # Arrange
    tampered = _write_tampered(tmp_path, drop_last=True)

    # Act & Assert
    with pytest.raises(CorpusError) as exc_info:
        read_corpus(tampered)
    assert exc_info.value.reason == "bad_header"
