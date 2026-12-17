"""Live GUI teardown leak-contract tests (Sub-suite 5, AC-5)."""

from __future__ import annotations

import socket
from collections.abc import Callable
from contextlib import AbstractContextManager

import psutil
import pytest
import taketurn

from harness import (
    GameProcess,
    LaunchMode,
    attach_game,
    bind_instrument,
    bounded_teardown,
)

pytestmark = pytest.mark.gui


def test_bounded_teardown_leaves_no_pid_session_or_open_mcp_port(
    turn: taketurn.TakeTurn,
    launch_game_fixture: Callable[..., AbstractContextManager[GameProcess]],
) -> None:
    """After teardown, child pid is dead, pre-shutdown sessions are empty, and MCP port is closed."""
    # Arrange
    with launch_game_fixture(LaunchMode.MCP) as proc:
        child_pid = proc.pid
        mcp_port = proc.port
        assert isinstance(mcp_port, int)
        session_id = attach_game(turn, proc)
        binding = bind_instrument(turn, session_id, instrument_id="mcp", game=proc)
        assert binding.session_id == session_id

        # Act
        report = bounded_teardown(turn, [session_id], [proc])

    # Assert: (a) no child pid alive
    assert report.leftover_pids == ()
    assert proc.alive() is False
    assert not psutil.pid_exists(child_pid)

    # Assert: (b) pre-shutdown sessions.list() empty
    assert report.leftover_sessions == ()

    # Assert: (c) connect to former MCP port refused
    with (
        pytest.raises(OSError),
        socket.create_connection(("127.0.0.1", mcp_port), timeout=1.0),
    ):
        pass