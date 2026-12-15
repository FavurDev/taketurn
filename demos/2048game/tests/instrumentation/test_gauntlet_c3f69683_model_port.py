"""Gauntlet c3f69683 ModelPort regressions. Headless, stdlib + pytest only."""

from __future__ import annotations

import inspect

import pytest

from src.game.board import Board
from src.instrumentation.core.errors import CoreError
from src.instrumentation.core.model_port import ModelPort
from src.game.score import HighScoreError


def test_board_returns_fresh_nested_copy(seeded_app):
    # Arrange
    port = ModelPort(seeded_app)
    # Act
    first = port.board()
    first[0][0] = 999999
    second = port.board()
    # Assert: mutating result does not change app state
    assert second[0][0] != 999999
    live = seeded_app.board._grid
    assert live[0][0] != 999999


def test_board_has_no_grid_method():
    # Arrange / Act
    grid_attr = getattr(Board, "grid", None)
    # Assert: 'grid' must not be a method on frozen Board
    assert not (inspect.isfunction(grid_attr) or inspect.ismethod(grid_attr)), (
        "Board defines a grid method; frozen boundary requires attribute access"
    )


def test_board_works_without_grid_method(seeded_app, monkeypatch):
    # Arrange: port.board() must work via _grid even though Board.grid exists today;
    # this pins the REQUIRED behavior (fails while implementation calls app.board.grid()).
    port = ModelPort(seeded_app)
    # Act: delete the method at instance level is impossible; instead assert the
    # implementation does not rely on a callable grid attribute.
    grid_attr = getattr(seeded_app.board, "grid", None)
    # Assert
    assert not callable(grid_attr) or port.board() == [list(r) for r in seeded_app.board._grid]
    # The real requirement: Board must not define grid as a method.
    _grid_attr = getattr(Board, "grid", None)
    assert not (inspect.isfunction(_grid_attr) or inspect.ismethod(_grid_attr))


def test_set_high_score_corrupt_file_raises_and_preserves_state(tmp_path, seeded_app):
    # Arrange
    port = ModelPort(seeded_app)
    before_path = seeded_app.high_score_path
    before_best = seeded_app.best
    corrupt = tmp_path / "hs.bin"
    corrupt.write_bytes(b"\xff\xfe\x00not-utf8-json\x00")
    # Act
    with pytest.raises((HighScoreError, CoreError, ValueError)):
        port.set_high_score(str(corrupt), 999)
    # Assert: prior in-memory state intact
    assert seeded_app.high_score_path == before_path, "path mutated before failed read"
    assert seeded_app.best == before_best, "best mutated before failed read"


def test_set_high_score_valid_file_reads_once_and_sets_state(tmp_path, seeded_app, monkeypatch):
    # Arrange
    import src.instrumentation.core.model_port as mp_mod

    calls = {"n": 0}
    real_load = mp_mod.load_high_score

    def counting(path):
        calls["n"] += 1
        return real_load(path)

    monkeypatch.setattr(mp_mod, "load_high_score", counting)
    valid = tmp_path / "hs.txt"
    valid.write_text("42", encoding="utf-8")
    port = ModelPort(seeded_app)
    # Act
    port.set_high_score(str(valid), 42)
    # Assert
    assert calls["n"] == 1, f"expected exactly one read, got {calls['n']}"
    assert seeded_app.high_score_path == str(valid)
    assert seeded_app.best == 42
