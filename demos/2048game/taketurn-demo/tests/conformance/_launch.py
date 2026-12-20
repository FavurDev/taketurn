"""Conformance game launcher (Phase 3 Sprint 3 Task 2, I-20).

Stdlib-only context manager that spawns the game interpreter with
``python -m src.game.main``, parses ``MCP_PORT=<n>`` within a bound,
and always reaps the child. Evidence is retained under
``taketurn-demo/docs/evidence/phase-3-sprint-3/``.
"""

from __future__ import annotations

import contextlib
import itertools
import os
import subprocess
import sys
import threading
import time
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path

from harness.containment import create_containment
from harness.errors import PortLineError
from harness.launch import BASE_ENV_ALLOWLIST
from harness.portline import parse_port_line

GAME_ROOT = Path(__file__).resolve().parents[3]
EVIDENCE_ROOT = Path(__file__).resolve().parents[2] / "docs" / "evidence" / "phase-3-sprint-3"
DEFAULT_TIMEOUT_S = 60.0
REAP_WAIT_S = 5.0
READER_JOIN_S = 2.0
STDERR_TAIL_CHARS = 4000
_RUN_COUNTER = itertools.count(1)


class LaunchError(RuntimeError):
    """Setup-failure exception carrying a short machine-readable reason."""

    def __init__(self, message: str, reason: str = "launch_failed") -> None:
        """Store reason and initialise the base error with message.

        Args:
            message: Human-readable failure description.
            reason: Short machine-readable reason code.
        """
        self.reason = reason
        super().__init__(message)


@dataclass
class GameHandle:
    """Live child process handle with parsed port and evidence location."""

    proc: subprocess.Popen
    port: int
    _stdout_lines: list[str] = field(default_factory=list, repr=False)
    _stderr_lines: list[str] = field(default_factory=list, repr=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    evidence_dir: Path = field(default_factory=lambda: EVIDENCE_ROOT)

    @property
    def pid(self) -> int:
        """Return the child process id."""
        return self.proc.pid

    def stdout_snapshot(self) -> list[str]:
        """Return a lock-guarded copy of captured stdout lines."""
        with self._lock:
            return list(self._stdout_lines)

    def stderr_snapshot(self) -> list[str]:
        """Return a lock-guarded copy of captured stderr lines."""
        with self._lock:
            return list(self._stderr_lines)


def resolve_game_interpreter() -> Path:
    """Resolve the game interpreter path, honouring FAVUR2048_GAME_PYTHON.

    Returns:
        Path to the game interpreter from ``FAVUR2048_GAME_PYTHON`` when it
        points at an existing file, otherwise the ``.venv-spike`` default
        under ``GAME_ROOT``.
    """
    override = os.environ.get("FAVUR2048_GAME_PYTHON", "")
    if override:
        candidate = Path(override)
        if candidate.exists() and candidate.is_file():
            return candidate
    subdir = "Scripts/python.exe" if os.name == "nt" else "bin/python"
    return GAME_ROOT / ".venv-spike" / subdir


def _reap(proc: subprocess.Popen | None, wait_timeout: float = REAP_WAIT_S) -> None:
    """Terminate and reap a child process; never raises."""
    if proc is None:
        return
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
    except OSError:
        pass
    try:
        proc.wait(timeout=wait_timeout)
        return
    except subprocess.TimeoutExpired:
        pass
    except OSError:
        pass
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=wait_timeout)
    except (subprocess.TimeoutExpired, OSError):
        pass


def _read_stream(
    stream,
    sink: list,
    lock: threading.Lock,
    port_event: threading.Event | None,
    port_box: dict | None,
) -> None:
    """Drain one child pipe, recording lines and detecting the port line."""
    try:
        for raw_line in stream:
            line = raw_line.rstrip("\r\n")
            with lock:
                sink.append(line)
            if (
                port_event is not None
                and not port_event.is_set()
                and port_box is not None
                and "port" not in port_box
            ):
                try:
                    parsed = parse_port_line(line)
                except PortLineError:
                    parsed = None
                if parsed is not None:
                    port_box["port"] = parsed
                    port_event.set()
    except (OSError, ValueError):
        pass
    finally:
        try:
            stream.close()
        except OSError:
            pass


def _allocate_run_dir(parent: Path) -> Path:
    """Create a unique per-run evidence directory under parent."""
    parent.mkdir(parents=True, exist_ok=True)
    while True:
        n = next(_RUN_COUNTER)
        candidate = parent / ("run-" + str(os.getpid()) + "-" + str(n))
        try:
            candidate.mkdir(parents=False, exist_ok=False)
            return candidate
        except FileExistsError:
            continue


def _build_child_env(env_overrides: Mapping[str, str]) -> dict[str, str]:
    """Build an allowlisted child environment for the conformance game subprocess."""
    env = {name: os.environ[name] for name in BASE_ENV_ALLOWLIST if name in os.environ}
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env.update(env_overrides)
    return env


def _write_evidence(run_dir: Path, stdout_lines: list, stderr_lines: list) -> None:
    """Atomically persist retained stdout and stderr via os.replace; never raises."""
    try:
        stdout_text = "\n".join(stdout_lines) + "\n" if stdout_lines else ""
        stderr_text = "\n".join(stderr_lines) + "\n" if stderr_lines else ""
        for filename, text in (("stdout.txt", stdout_text), ("stderr.txt", stderr_text)):
            tmp = run_dir / f"{filename}.tmp"
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, run_dir / filename)
    except OSError as exc:
        print(f"warning: failed to write evidence to {run_dir}: {exc}", file=sys.stderr)


def _tail(lines: list, max_chars: int) -> str:
    """Join lines and truncate to the last max_chars characters."""
    text = "\n".join(lines)
    return text[-max_chars:] if len(text) > max_chars else text


@contextlib.contextmanager
def launch_game(
    env_overrides: Mapping[str, str], *, interpreter, timeout_s: float, cwd=None, evidence_dir=None
) -> Iterator[GameHandle]:
    """Launch the game child, parse MCP_PORT, yield handle, always reap."""
    interpreter_path = Path(interpreter)
    if not interpreter_path.exists() or not interpreter_path.is_file():
        raise LaunchError(
            f"game interpreter not found: {interpreter_path}",
            reason="missing_interpreter",
        )
    effective_cwd = Path(cwd) if cwd is not None else GAME_ROOT
    if not effective_cwd.exists() or not effective_cwd.is_dir():
        raise LaunchError(
            f"game working directory not found: {effective_cwd}",
            reason="missing_cwd",
        )
    effective_evidence_parent = Path(evidence_dir) if evidence_dir is not None else EVIDENCE_ROOT

    child_env = _build_child_env(env_overrides)
    containment = create_containment()
    argv = [str(interpreter_path), "-m", "src.game.main"]
    try:
        proc = subprocess.Popen(
            argv,
            cwd=str(effective_cwd),
            env=child_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            **containment.popen_kwargs(),
        )
    except OSError as exc:
        containment.close()
        raise LaunchError(
            f"failed to spawn game interpreter: {exc}",
            reason="spawn_failed",
        ) from exc

    stdout_lines: list = []
    stderr_lines: list = []
    lock = threading.Lock()
    port_event = threading.Event()
    port_box: dict = {}
    stdout_thread = threading.Thread(
        target=_read_stream,
        args=(proc.stdout, stdout_lines, lock, port_event, port_box),
        daemon=True,
    )
    stderr_thread = threading.Thread(
        target=_read_stream,
        args=(proc.stderr, stderr_lines, lock, None, None),
        daemon=True,
    )
    stdout_thread.start()
    stderr_thread.start()

    run_dir = None
    handle = None
    try:
        if not containment.assign(proc.pid):
            raise LaunchError(
                f"containment.assign failed for pid={proc.pid}",
                reason="containment_failed",
            )
        deadline = time.monotonic() + timeout_s
        failure = None
        while True:
            if port_event.is_set():
                break
            exit_code = proc.poll()
            if exit_code is not None:
                port_event.wait(0.05)
                if port_event.is_set():
                    break
                with lock:
                    tail_text = _tail(list(stderr_lines), STDERR_TAIL_CHARS)
                failure = LaunchError(
                    f"game exited with code {exit_code} (pid={proc.pid}) "
                    f"before printing MCP_PORT line; stderr: {tail_text}",
                    reason="early_exit",
                )
                break
            if time.monotonic() >= deadline:
                with lock:
                    tail_text = _tail(list(stderr_lines), STDERR_TAIL_CHARS)
                failure = LaunchError(
                    f"no MCP_PORT line within {timeout_s}s (pid={proc.pid}); "
                    f"stderr: {tail_text}",
                    reason="port_timeout",
                )
                break
            port_event.wait(0.02)
        if failure is not None:
            raise failure
        port = port_box["port"]
        run_dir = _allocate_run_dir(effective_evidence_parent)
        handle = GameHandle(
            proc=proc,
            port=port,
            _stdout_lines=stdout_lines,
            _stderr_lines=stderr_lines,
            _lock=lock,
            evidence_dir=run_dir,
        )
        yield handle
    finally:
        if proc.poll() is None:
            containment.terminate(proc, REAP_WAIT_S)
        _reap(proc, REAP_WAIT_S)
        containment.close()
        stdout_thread.join(timeout=READER_JOIN_S)
        stderr_thread.join(timeout=READER_JOIN_S)
        if run_dir is None:
            run_dir = _allocate_run_dir(effective_evidence_parent)
            if handle is not None:
                handle.evidence_dir = run_dir
        with lock:
            out_copy = list(stdout_lines)
            err_copy = list(stderr_lines)
        _write_evidence(run_dir, out_copy, err_copy)
