"""Live GUI teardown leak-contract tests (Sub-suite 5, AC-5)."""

from __future__ import annotations

import socket
import subprocess
import sys
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

import psutil
import pytest
import taketurn

from harness import (
    GameProcess,
    LaunchMode,
    attach_game,
    bind_instrument,
    bounded_teardown,
    ttic_prepare,
)
from harness.desktop import require_interactive_desktop


@pytest.mark.gui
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


class _TticSessionTarget:
    """Minimal public SessionTarget for creating a TTIC-bound session."""

    def __init__(self, target_key: str) -> None:
        self._target_key = target_key

    def target_key(self) -> str:
        """Return the stable target identity."""
        return self._target_key

    def required_capabilities(self) -> frozenset[str]:
        """Return required capabilities (none for TTIC session birth)."""
        return frozenset()

    async def execute(self, op: str, payload: Any = None) -> dict[str, Any]:
        """No-op target execute hook."""
        _ = (op, payload)
        return {}

    async def release(self) -> None:
        """No-op target release hook."""
        return


@pytest.mark.gui
def test_ttic_bind_deterministic_repeated_runs(
    turn: taketurn.TakeTurn,
    launch_game_fixture: Callable[..., AbstractContextManager[GameProcess]],
) -> None:
    """GR-ace8aea2.2.2 (T13): >=20 consecutive TTIC launches bind with 0 TT-137 timeouts and 0 leftover PIDs."""
    # Arrange
    require_interactive_desktop()

    # Act & Assert
    for idx in range(20):
        session_id = str(turn.sessions.create(_TticSessionTarget(f"ttic-repeat-{idx}")))
        prep = ttic_prepare(turn, session_id=session_id)
        with launch_game_fixture(LaunchMode.TTIC, ttic=prep) as proc:
            binding = bind_instrument(
                turn,
                session_id,
                instrument_id="ttic",
                game=proc,
                prep=prep,
                timeout_ms=10000,
            )
            assert binding.session_id == session_id
            report = bounded_teardown(turn, [session_id], [proc], shutdown=False)
            assert report.leftover_pids == ()
            assert proc.alive() is False


def test_game_process_force_kill_kills_live_process(tmp_path) -> None:
    """GR-ace8aea2.2.2 (T16): GameProcess.force_kill() terminates a live child process cleanly."""
    # Arrange
    popen = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(60)"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    proc = GameProcess(
        pid=popen.pid,
        mode=LaunchMode.PLAIN,
        seed=None,
        port=None,
        evidence_dir=tmp_path,
        _proc=popen,
    )
    pid = proc.pid
    assert proc.alive() is True

    try:
        # Act
        proc.force_kill()

        # Assert
        assert proc.alive() is False
        until = time.monotonic() + 5.0  # Windows may name a process for a moment after its end
        while psutil.pid_exists(pid) and time.monotonic() < until:
            time.sleep(0.05)
        assert not psutil.pid_exists(pid)
    finally:
        if popen.poll() is None:
            popen.kill()
            popen.wait(timeout=5.0)
