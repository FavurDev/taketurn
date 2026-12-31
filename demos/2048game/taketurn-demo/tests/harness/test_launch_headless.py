"""Headless unit tests for harness.launch (Phase 4 Sprint 2 Task 2, AC-1, AC-2, AC-6).

Uses scripted FakePopen, FakeStream, and FakeClock doubles via the popen/clock
seams. No real subprocess, window, socket, or wall-clock sleep is used.
"""

from __future__ import annotations

import dataclasses
import inspect
import queue
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

import harness.launch as launch_mod
from harness.config import HarnessConfig, load_config
from harness.errors import HarnessConfigError, LaunchError
from harness.instrument import TticPrep
from harness.launch import FROZEN_ENV_NAMES, LaunchMode, launch_game


class _StubContainment:
    """Headless containment double for FakePopen tests (fake pid 4242 has no real OS process)."""

    kind: str = "job"

    def popen_kwargs(self) -> dict[str, object]:
        return {}

    def assign(self, pid: int) -> bool:
        _ = pid
        return True

    def terminate(self, proc: Any, wait_timeout: float) -> None:
        _ = (proc, wait_timeout)

    def close(self) -> None:
        pass


@pytest.fixture(autouse=True)
def _stub_containment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Patch create_containment so FakePopen pid 4242 succeeds fail-closed assign()."""
    monkeypatch.setattr(launch_mod, "create_containment", _StubContainment)


class FakeStream:
    """In-memory text stream double for FakePopen stdout/stderr."""

    def __init__(self, lines: tuple[str, ...] | list[str] = (), *, keep_open: bool = False) -> None:
        self.lines: list[str] = list(lines)
        self.closed: bool = False
        self._keep_open: bool = keep_open
        self._queue: queue.Queue[str | None] = queue.Queue()
        for line in self.lines:
            self._queue.put(line)
        if not keep_open:
            self._queue.put(None)

    def push(self, line: str) -> None:
        """Append a line to an open stream so the reader thread consumes it."""
        self.lines.append(line)
        self._queue.put(line)

    def __iter__(self) -> Iterator[str]:
        while True:
            item = self._queue.get()
            if item is None:
                return
            yield item + "\n"

    def close(self) -> None:
        """Mark the stream closed and unblock any waiting reader."""
        if not self.closed:
            self.closed = True
            self._queue.put(None)


class FakePopen:
    """Scripted subprocess.Popen double recording reap calls."""

    def __init__(
        self,
        stdout_lines: tuple[str, ...] | list[str] = (),
        stderr_lines: tuple[str, ...] | list[str] = (),
        *,
        exit_code: int | None = None,
        wait_timeout_on_terminate: bool = False,
        wait_timeout_on_kill: bool = False,
        keep_stdout_open: bool = False,
    ) -> None:
        self.pid: int = 4242
        self.stdout: FakeStream = FakeStream(stdout_lines, keep_open=keep_stdout_open)
        self.stderr: FakeStream = FakeStream(stderr_lines)
        self.calls: list[str] = []
        self._returncode: int | None = exit_code
        self._wait_timeout_on_terminate: bool = wait_timeout_on_terminate
        self._wait_timeout_on_kill: bool = wait_timeout_on_kill

    def poll(self) -> int | None:
        """Return the current return code, or None while still running."""
        return self._returncode

    def terminate(self) -> None:
        """Record terminate and set return code unless terminate timeout is scripted."""
        self.calls.append("terminate")
        if not self._wait_timeout_on_terminate:
            self._returncode = -15

    def kill(self) -> None:
        """Record kill and set return code unless kill timeout is scripted."""
        self.calls.append("kill")
        if not self._wait_timeout_on_kill:
            self._returncode = -9

    def wait(self, timeout: float | None = None) -> int:
        """Record wait(timeout) and raise TimeoutExpired if still running."""
        self.calls.append(f"wait:{timeout}")
        if self._returncode is None:
            raise subprocess.TimeoutExpired("fake", timeout if timeout is not None else 0.0)
        return self._returncode


class FakeClock:
    """Deterministic monotonic clock advancing by a fixed step on each call."""

    def __init__(self, start: float = 0.0, step: float = 1.0) -> None:
        self._now: float = start
        self._step: float = step

    def __call__(self) -> float:
        current = self._now
        self._now += self._step
        return current


def popen_factory(
    fake: FakePopen,
) -> tuple[Callable[..., FakePopen], list[tuple[list[str], dict[str, Any]]]]:
    """Return a Popen callable that records (argv, kwargs) and returns fake."""
    recorded: list[tuple[list[str], dict[str, Any]]] = []

    def _popen(argv: list[str], **kwargs: Any) -> FakePopen:
        recorded.append((list(argv), dict(kwargs)))
        return fake

    return _popen, recorded


def make_config(tmp_path: Path, *, launch_timeout_s: float = 60.0) -> HarnessConfig:
    """Build a HarnessConfig backed by a dummy interpreter file in tmp_path."""
    dummy_python = tmp_path / "python.exe"
    dummy_python.write_text("", encoding="utf-8")
    base = load_config(storage_root=tmp_path)
    return dataclasses.replace(
        base,
        game_root=tmp_path,
        game_python=dummy_python,
        launch_timeout_s=launch_timeout_s,
    )


def test_launch_mcp_yields_port_from_scripted_line(tmp_path: Path) -> None:
    # Arrange
    fake = FakePopen(stdout_lines=["banner", "MCP_PORT=54321"])
    config = make_config(tmp_path)
    popen, calls = popen_factory(fake)
    clock = FakeClock()

    # Act
    with launch_game(config, "mcp", popen=popen, clock=clock) as game:
        port = game.port
        mode = game.mode
        pid = game.pid
        snap = game.stdout_snapshot()

    # Assert
    assert port == 54321
    assert mode is LaunchMode.MCP
    assert pid == 4242
    assert "banner" in snap
    assert "MCP_PORT=54321" in snap
    assert len(calls) == 1
    assert calls[0][0] == [str(config.game_python), "-m", "src.game.main"]
    assert calls[0][1]["cwd"] == str(config.game_root)


def test_launch_malformed_port_line_raises_and_reaps(tmp_path: Path) -> None:
    # Arrange
    fake = FakePopen(stdout_lines=["MCP_PORT=abc"])
    config = make_config(tmp_path)
    popen, _ = popen_factory(fake)
    clock = FakeClock()

    # Act
    with pytest.raises(LaunchError) as ei:
        with launch_game(config, "mcp", popen=popen, clock=clock):
            pass

    # Assert
    assert ei.value.reason == "malformed_port_line"
    assert "terminate" in fake.calls
    assert "wait:5.0" in fake.calls
    assert fake.poll() is not None


def test_launch_duplicate_port_line_raises_and_reaps(tmp_path: Path) -> None:
    # Arrange
    fake = FakePopen(stdout_lines=["MCP_PORT=5000", "MCP_PORT=5001"])
    config = make_config(tmp_path)
    popen, _ = popen_factory(fake)
    clock = FakeClock()

    # Act
    with pytest.raises(LaunchError) as ei:
        with launch_game(config, "mcp", popen=popen, clock=clock):
            pass

    # Assert
    assert ei.value.reason == "duplicate_port_line"
    assert "terminate" in fake.calls
    assert "wait:5.0" in fake.calls
    assert fake.poll() is not None


def test_launch_plain_unexpected_port_line_raises_and_reaps(tmp_path: Path) -> None:
    # Arrange
    fake = FakePopen(stdout_lines=["MCP_PORT=5000"])
    config = make_config(tmp_path)
    popen, _ = popen_factory(fake)
    clock = FakeClock(step=1.0)

    # Act
    with pytest.raises(LaunchError) as ei:
        with launch_game(config, "plain", popen=popen, clock=clock):
            pass

    # Assert
    assert ei.value.reason == "unexpected_port_line"
    assert "terminate" in fake.calls
    assert fake.poll() is not None


def test_launch_run_seed_refusal_raises_early_exit_quoting_stderr_line(tmp_path: Path) -> None:
    """TEST L1 (AC-2 item 7, D-1): game seed refusal surfaces as LaunchError(reason='early_exit') quoting stderr."""
    # Arrange
    refusal_line = (
        "instrumentation: run seed refused (TAKETURN_RUN_SEED='abc'): "
        "must be a decimal integer in 0..4294967295"
    )
    fake = FakePopen(stdout_lines=[], stderr_lines=[refusal_line], exit_code=2)
    config = make_config(tmp_path)
    popen, _ = popen_factory(fake)
    clock = FakeClock()

    # Act
    with pytest.raises(LaunchError) as ei:  # noqa: SIM117
        with launch_game(config, "mcp", popen=popen, clock=clock):
            pass

    # Assert
    assert ei.value.reason == "early_exit"
    assert "run seed refused" in str(ei.value)


def test_launch_writes_seed_into_child_env(tmp_path: Path) -> None:
    """Verify launch_game propagates a non-zero seed as TAKETURN_RUN_SEED."""
    # Arrange
    config = make_config(tmp_path)
    fake = FakePopen(stdout_lines=["MCP_PORT=5000"])
    popen, calls = popen_factory(fake)
    clock = FakeClock()

    # Act
    with launch_game(config, "mcp", seed=42, popen=popen, clock=clock):
        pass

    # Assert
    assert calls[0][1]["env"]["TAKETURN_RUN_SEED"] == "42"


def test_launch_writes_seed_zero_as_string_zero(tmp_path: Path) -> None:
    """Verify launch_game propagates seed=0 as '0' rather than dropping falsy zero."""
    # Arrange
    config = make_config(tmp_path)
    fake = FakePopen(stdout_lines=["MCP_PORT=5000"])
    popen, calls = popen_factory(fake)
    clock = FakeClock()

    # Act
    with launch_game(config, "mcp", seed=0, popen=popen, clock=clock):
        pass

    # Assert
    assert calls[0][1]["env"]["TAKETURN_RUN_SEED"] == "0"


def test_launch_without_seed_omits_run_seed_var(tmp_path: Path) -> None:
    """Verify launch_game omits TAKETURN_RUN_SEED when seed is None."""
    # Arrange
    config = make_config(tmp_path)
    fake = FakePopen(stdout_lines=["MCP_PORT=5000"])
    popen, calls = popen_factory(fake)
    clock = FakeClock()

    # Act
    with launch_game(config, "mcp", popen=popen, clock=clock):
        pass

    # Assert
    assert "TAKETURN_RUN_SEED" not in calls[0][1]["env"]


def test_launch_extra_env_cannot_override_run_seed_var(tmp_path: Path) -> None:
    """Verify extra_env overriding TAKETURN_RUN_SEED raises frozen_env_override before spawn."""
    # Arrange
    config = make_config(tmp_path)
    fake = FakePopen(stdout_lines=["MCP_PORT=5000"])
    popen, calls = popen_factory(fake)

    # Act
    with (
        pytest.raises(HarnessConfigError) as ei,
        launch_game(config, "mcp", seed=42, extra_env={"TAKETURN_RUN_SEED": "7"}, popen=popen),
    ):
        pass

    # Assert
    assert ei.value.reason == "frozen_env_override"
    assert calls == []


def test_launch_game_signature_is_fully_annotated() -> None:
    # Arrange
    sig = inspect.signature(launch_game)

    # Act
    params = sig.parameters
    return_annotation = sig.return_annotation

    # Assert
    for name, param in params.items():
        assert param.annotation is not inspect.Parameter.empty, f"Parameter {name!r} is unannotated"
    assert return_annotation is not inspect.Signature.empty
    assert list(params.keys()) == [
        "config",
        "mode",
        "seed",
        "extra_env",
        "ttic",
        "popen",
        "clock",
        "settle_s",
    ]
    kw_only = [
        name for name, param in params.items() if param.kind is inspect.Parameter.KEYWORD_ONLY
    ]
    assert kw_only == ["seed", "extra_env", "ttic", "popen", "clock", "settle_s"]


def test_launch_plain_malformed_port_line_is_unexpected(tmp_path: Path) -> None:
    # Arrange
    fake = FakePopen(stdout_lines=["MCP_PORT="])
    config = make_config(tmp_path)
    popen, _ = popen_factory(fake)
    clock = FakeClock()

    # Act
    with pytest.raises(LaunchError) as ei:
        with launch_game(config, "plain", popen=popen, clock=clock):
            pass

    # Assert
    assert ei.value.reason == "unexpected_port_line"
    assert "terminate" in fake.calls
    assert fake.poll() is not None


def test_launch_ttic_unexpected_port_line_raises(tmp_path: Path) -> None:
    # Arrange
    fake = FakePopen(stdout_lines=["MCP_PORT=5000"])
    prep = TticPrep(url="ws://127.0.0.1:1", session="s", token="tok")
    config = make_config(tmp_path)
    popen, _ = popen_factory(fake)
    clock = FakeClock()

    # Act
    with pytest.raises(LaunchError) as ei:
        with launch_game(config, "ttic", ttic=prep, popen=popen, clock=clock):
            pass

    # Assert
    assert ei.value.reason == "unexpected_port_line"
    assert "terminate" in fake.calls
    assert fake.poll() is not None


def test_launch_early_exit_includes_redacted_stderr_tail(tmp_path: Path) -> None:
    # Arrange
    fake = FakePopen(stdout_lines=[], stderr_lines=["boom", "token=tok-123"], exit_code=3)
    prep = TticPrep(url="ws://127.0.0.1:1", session="s", token="tok-123")
    config = make_config(tmp_path)
    popen, _ = popen_factory(fake)
    clock = FakeClock()

    # Act
    with pytest.raises(LaunchError) as ei:
        with launch_game(config, "mcp", ttic=prep, popen=popen, clock=clock):
            pass

    # Assert
    assert ei.value.reason == "early_exit"
    assert "boom" in str(ei.value)
    assert "tok-123" not in str(ei.value)
    assert "***" in str(ei.value)


def test_launch_port_timeout_raises_and_reaps(tmp_path: Path) -> None:
    # Arrange
    fake = FakePopen(stdout_lines=[], stderr_lines=["waiting"])
    config = make_config(tmp_path, launch_timeout_s=1.0)
    popen, _ = popen_factory(fake)
    clock = FakeClock(step=1.0)

    # Act
    with pytest.raises(LaunchError) as ei:
        with launch_game(config, "mcp", popen=popen, clock=clock):
            pass

    # Assert
    assert ei.value.reason == "port_timeout"
    assert "waiting" in str(ei.value)
    assert "terminate" in fake.calls
    assert fake.poll() is not None


def test_launch_normal_exit_reaps_and_joins_threads(tmp_path: Path) -> None:
    # Arrange
    fake = FakePopen(stdout_lines=["MCP_PORT=5000"])
    config = make_config(tmp_path)
    popen, _ = popen_factory(fake)
    clock = FakeClock()
    before = set(threading.enumerate())

    # Act
    with launch_game(config, "mcp", popen=popen, clock=clock) as game:
        pass
    after = set(threading.enumerate())

    # Assert
    assert fake.calls[0:2] == ["terminate", "wait:5.0"]
    assert game.alive() is False
    leftover_threads = [t for t in (after - before) if t.is_alive()]
    assert leftover_threads == []


def test_launch_exception_in_with_block_reaps_and_propagates(tmp_path: Path) -> None:
    # Arrange
    fake = FakePopen(stdout_lines=["MCP_PORT=5000"])
    config = make_config(tmp_path)
    popen, _ = popen_factory(fake)
    clock = FakeClock()
    before = set(threading.enumerate())

    # Act
    with pytest.raises(ValueError, match="boom"):
        with launch_game(config, "mcp", popen=popen, clock=clock) as game:
            raise ValueError("boom")
    after = set(threading.enumerate())

    # Assert
    assert "terminate" in fake.calls
    assert "wait:5.0" in fake.calls
    assert game.alive() is False
    leftover_threads = [t for t in (after - before) if t.is_alive()]
    assert leftover_threads == []


def test_launch_reap_escalates_to_kill_when_terminate_times_out(tmp_path: Path) -> None:
    # Arrange
    fake = FakePopen(
        stdout_lines=["MCP_PORT=5000"],
        wait_timeout_on_terminate=True,
        wait_timeout_on_kill=False,
    )
    config = make_config(tmp_path)
    popen, _ = popen_factory(fake)
    clock = FakeClock()

    # Act
    with launch_game(config, "mcp", popen=popen, clock=clock):
        pass

    # Assert
    assert fake.calls == ["terminate", "wait:5.0", "kill", "wait:5.0"]
    assert fake.poll() is not None


@pytest.mark.flaky(reruns=3)
def test_launch_reap_waits_are_bounded_at_five_seconds(tmp_path: Path) -> None:
    # Arrange
    fake = FakePopen(
        stdout_lines=["MCP_PORT=5000"],
        wait_timeout_on_terminate=True,
        wait_timeout_on_kill=True,
    )
    config = make_config(tmp_path)
    popen, _ = popen_factory(fake)
    clock = FakeClock()
    t0 = time.monotonic()

    # Act
    with launch_game(config, "mcp", popen=popen, clock=clock):
        pass
    elapsed = time.monotonic() - t0

    # Assert
    assert fake.calls == ["terminate", "wait:5.0", "kill", "wait:5.0"]
    assert elapsed < 3.0


def test_launch_extra_env_override_frozen_name_raises_config_error(tmp_path: Path) -> None:
    # Arrange
    config = make_config(tmp_path)
    popen, calls = popen_factory(FakePopen())

    # Act
    with pytest.raises(HarnessConfigError) as ei:
        with launch_game(config, "plain", extra_env={"FAVUR2048_MCP": "0"}, popen=popen):
            pass

    # Assert
    assert ei.value.reason == "frozen_env_override"
    assert calls == []


def test_launch_extra_env_override_ttic_token_raises_config_error(tmp_path: Path) -> None:
    # Arrange
    config = make_config(tmp_path)
    popen, calls = popen_factory(FakePopen())

    # Act
    with pytest.raises(HarnessConfigError) as ei:
        with launch_game(config, "plain", extra_env={"TAKETURN_TTIC_TOKEN": "x"}, popen=popen):
            pass

    # Assert
    assert ei.value.reason == "frozen_env_override"
    assert calls == []


def test_launch_plain_env_has_no_frozen_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    monkeypatch.setenv("FAVUR2048_MCP", "1")
    fake = FakePopen(stdout_lines=[])
    config = make_config(tmp_path)
    popen, calls = popen_factory(fake)
    clock = FakeClock()

    # Act
    with launch_game(config, "plain", popen=popen, clock=clock):
        pass

    # Assert
    captured_env = calls[0][1]["env"]
    for name in FROZEN_ENV_NAMES:
        assert name not in captured_env
    assert captured_env["PYTHONUNBUFFERED"] == "1"


def test_launch_mcp_env_sets_frozen_mcp_names(tmp_path: Path) -> None:
    # Arrange
    fake = FakePopen(stdout_lines=["MCP_PORT=5000"])
    config = make_config(tmp_path)
    popen, calls = popen_factory(fake)
    clock = FakeClock()

    # Act
    with launch_game(config, "mcp", popen=popen, clock=clock):
        pass

    # Assert
    captured_env = calls[0][1]["env"]
    assert captured_env["FAVUR2048_MCP"] == "1"
    assert captured_env["FAVUR2048_MCP_HOST"] == "127.0.0.1"
    assert captured_env["FAVUR2048_MCP_PORT"] == "0"


def test_launch_ttic_env_uses_prep(tmp_path: Path) -> None:
    # Arrange
    fake = FakePopen(stdout_lines=[], stderr_lines=["TTIC_BRIDGE=started\n"])
    prep = TticPrep(url="ws://127.0.0.1:9", session="sess-1", token="tok-9")
    config = make_config(tmp_path)
    popen, calls = popen_factory(fake)
    clock = FakeClock()

    # Act
    with launch_game(config, "ttic", ttic=prep, popen=popen, clock=clock):
        pass

    # Assert
    captured_env = calls[0][1]["env"]
    assert captured_env["TAKETURN_ENABLED"] == "1"
    assert captured_env["TAKETURN_TTIC_URL"] == "ws://127.0.0.1:9"
    assert captured_env["TAKETURN_TTIC_TOKEN"] == "tok-9"
    assert captured_env["TAKETURN_TTIC_SESSION"] == "sess-1"


def test_launch_missing_interpreter_raises_before_spawn(tmp_path: Path) -> None:
    # Arrange
    config = dataclasses.replace(make_config(tmp_path), game_python=tmp_path / "nope")
    popen, calls = popen_factory(FakePopen())

    # Act
    with pytest.raises(LaunchError) as ei:
        with launch_game(config, "plain", popen=popen):
            pass

    # Assert
    assert ei.value.reason == "missing_interpreter"
    assert calls == []


def test_launch_spawn_failure_raises_spawn_failed(tmp_path: Path) -> None:
    # Arrange
    config = make_config(tmp_path)

    def _failing_popen(argv: list[str], **kwargs: Any) -> Any:
        raise OSError("no exec")

    # Act
    with pytest.raises(LaunchError) as ei:
        with launch_game(config, "plain", popen=_failing_popen):
            pass

    # Assert
    assert ei.value.reason == "spawn_failed"


def test_launch_invalid_mode_raises_config_error(tmp_path: Path) -> None:
    # Arrange
    config = make_config(tmp_path)
    popen, calls = popen_factory(FakePopen())

    # Act
    with pytest.raises(HarnessConfigError) as ei:
        with launch_game(config, "bogus", popen=popen):
            pass

    # Assert
    assert ei.value.reason == "invalid_launch_mode"
    assert calls == []


def test_launch_ttic_mode_without_prep_raises_config_error(tmp_path: Path) -> None:
    # Arrange
    config = make_config(tmp_path)
    popen, calls = popen_factory(FakePopen())

    # Act
    with pytest.raises(HarnessConfigError) as ei:
        with launch_game(config, "ttic", ttic=None, popen=popen):
            pass

    # Assert
    assert ei.value.reason == "missing_ttic_prep"
    assert calls == []


def test_launch_plain_stray_port_line_after_yield_raises_on_normal_exit(tmp_path: Path) -> None:
    """Verify a stray MCP_PORT= line emitted after plain-mode settle raises on exit.

    Note: Because the reader thread consumes lines asynchronously, this test uses a
    queue-backed open FakeStream and polls game.stdout_snapshot() with a hard 1.0 s
    real-time bound before exiting the context manager.
    """
    # Arrange
    fake = FakePopen(stdout_lines=[], keep_stdout_open=True)
    config = make_config(tmp_path)
    popen, _ = popen_factory(fake)
    clock = FakeClock(step=0.1)

    # Act
    with pytest.raises(LaunchError) as ei:
        with launch_game(config, "plain", popen=popen, clock=clock) as game:
            fake.stdout.push("MCP_PORT=5000")
            deadline = time.monotonic() + 1.0
            while "MCP_PORT=5000" not in game.stdout_snapshot() and time.monotonic() < deadline:
                time.sleep(0.01)
            fake.stdout.close()

    # Assert
    assert ei.value.reason == "unexpected_port_line"
    assert "terminate" in fake.calls
    assert fake.poll() is not None
