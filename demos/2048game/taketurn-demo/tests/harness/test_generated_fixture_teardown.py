"""Integration test for regression_target fixture teardown on injected bind failure (AC-2 item 5).

Desktop-gated via require_interactive_desktop(). Exercises the real
tests/generated/conftest.py regression_target fixture with an injected
bind_instrument failure and verifies zero live TakeTurn sessions and zero
surviving game processes via an OS process-table check.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes
import os
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import taketurn

from harness.config import load_config
from harness.desktop import require_interactive_desktop
from harness.errors import InstrumentError


def _pid_alive(pid: int) -> bool:
    """Check whether an OS process with the given PID is still running."""
    if os.name == "nt":
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.wintypes.DWORD()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return False
            return exit_code.value == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _wait_pid_dead(pid: int, deadline_s: float = 5.0) -> bool:
    """Poll the OS process table until PID exits or deadline elapses."""
    deadline = time.monotonic() + deadline_s
    while time.monotonic() < deadline:
        if not _pid_alive(pid):
            return True
        time.sleep(0.05)
    return not _pid_alive(pid)


class _StubPytestConfig:
    """Minimal pytest.Config double supplying regression_target CLI options."""

    def __init__(self, options: dict[str, Any]) -> None:
        self._options = options

    def getoption(self, name: str) -> Any:
        return self._options[name]


class _StubFixtureRequest:
    """Minimal pytest.FixtureRequest double for driving regression_target."""

    def __init__(self, options: dict[str, Any]) -> None:
        self.config = _StubPytestConfig(options)


@pytest.mark.gui
def test_regression_target_teardown_on_injected_bind_failure_leaves_no_leaks(
    request: pytest.FixtureRequest,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """TEST F1 (AC-2 item 5): bind_instrument failure leaves zero live sessions and zero game processes."""
    # Arrange
    require_interactive_desktop()

    import tests.generated.conftest as gen_conftest

    spawned_pids: list[int] = []
    real_launch_game = gen_conftest.launch_game

    @contextmanager
    def _tracking_launch_game(*args: Any, **kwargs: Any):
        with real_launch_game(*args, **kwargs) as game:
            spawned_pids.append(game.pid)
            yield game

    def _failing_bind_instrument(*args: Any, **kwargs: Any) -> Any:
        _ = (args, kwargs)
        raise InstrumentError("injected bind failure", reason="mcp_connect_failed")

    monkeypatch.setattr(gen_conftest, "launch_game", _tracking_launch_game)
    monkeypatch.setattr(gen_conftest, "bind_instrument", _failing_bind_instrument)

    build = SimpleNamespace(name="shipped", config=load_config(), patch_id=None)
    turn = taketurn.TakeTurn(storage_root=tmp_path / ".taketurn")
    fixture_fn = getattr(
        gen_conftest.regression_target, "__wrapped__", gen_conftest.regression_target
    )
    gen = fixture_fn(request, build, turn, tmp_path)

    # Act
    try:
        try:
            with pytest.raises(InstrumentError) as excinfo:
                next(gen)
        finally:
            gen.close()

        # Assert
        assert excinfo.value.reason == "mcp_connect_failed"
        assert len(spawned_pids) == 1
        assert (
            _wait_pid_dead(spawned_pids[0]) is True
        ), f"Leaked game process pid={spawned_pids[0]} still alive after bind failure"
        assert (
            list(turn.sessions.list()) == []
        ), f"Leaked TakeTurn sessions after bind failure: {turn.sessions.list()!r}"
    finally:
        try:
            for session in list(turn.sessions.list()):
                turn.sessions.close(session.session_id)
        except Exception:  # noqa: BLE001
            pass
        try:
            turn.shutdown(timeout_s=5.0)
        except Exception:  # noqa: BLE001
            pass
