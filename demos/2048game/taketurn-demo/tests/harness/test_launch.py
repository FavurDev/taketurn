"""Live GUI launch tests for the taketurn-demo harness (Sub-suite 5, AC-5)."""

from __future__ import annotations

import pytest

from harness import GameProcess, LaunchMode

pytestmark = pytest.mark.gui


@pytest.mark.parametrize(
    "game",
    [LaunchMode.PLAIN, LaunchMode.MCP, LaunchMode.TTIC],
    indirect=True,
    ids=["plain", "mcp", "ttic"],
)
def test_game_fixture_launches_in_all_modes(game: GameProcess) -> None:
    """Each LaunchMode spawns a live game child with mode-appropriate port state."""
    # Arrange / Act: handled by the indirect `game` fixture.
    # Assert
    assert game.pid > 0
    assert game.alive() is True
    if game.mode is LaunchMode.MCP:
        assert isinstance(game.port, int)
        assert 1 <= game.port <= 65535
    elif game.mode is LaunchMode.PLAIN:
        assert game.port is None
        assert not any(
            line.strip().startswith("MCP_PORT=") for line in game.stdout_snapshot()
        )
    else:
        assert game.mode is LaunchMode.TTIC
        assert game.port is None
