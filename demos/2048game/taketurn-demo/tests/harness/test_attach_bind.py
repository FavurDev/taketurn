"""Live GUI attach and instrument-bind tests (Sub-suite 5, AC-5)."""

from __future__ import annotations

import psutil
import pytest
import taketurn

from harness import GameProcess, InstrumentBinding

pytestmark = pytest.mark.gui


def test_attached_finds_single_game_window(
    turn: taketurn.TakeTurn,
    game: GameProcess,
    attached: str,
) -> None:
    """The ``attached`` fixture binds to the single ``Favur 2048`` window for ``game.pid``."""
    # Arrange
    pids = [game.pid]
    try:
        pids.extend(child.pid for child in psutil.Process(game.pid).children(recursive=True))
    except psutil.Error:
        pass
    # Act
    windows = [
        win
        for pid in pids
        for win in turn.window.find_windows(title_contains="Favur 2048", process_id=pid)
    ]
    # Assert
    assert isinstance(attached, str)
    assert len(attached) > 0
    assert len(windows) == 1


@pytest.mark.parametrize(
    "instrumented",
    ["mcp", "ttic"],
    indirect=True,
    ids=["mcp", "ttic"],
)
def test_instrumented_binds_and_calls_get_state(
    turn: taketurn.TakeTurn,
    instrumented: tuple[str, InstrumentBinding],
) -> None:
    """Both MCP and TTIC bindings succeed and serve ``get_state`` with explicit IDs."""
    # Arrange
    session_id, binding = instrumented
    # Act
    result = turn.instrument.call(
        session_id,
        "get_state",
        {},
        instrument=binding.instrument_id,
    )
    # Assert
    assert binding.session_id == session_id
    assert binding.instrument_id in ("mcp", "ttic")
    assert result is not None
    assert not getattr(result, "is_error", False)
