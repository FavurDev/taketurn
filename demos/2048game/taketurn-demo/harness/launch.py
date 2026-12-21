"""Subprocess launcher for the 2048 game in plain, MCP, and TTIC modes.

Builds an allowlisted child environment using the frozen enablement variable
names, streams stdout/stderr on lock-guarded reader threads, enforces the
``MCP_PORT=`` readiness contract, and guarantees bounded process reaping and
thread joining on every exit path.
"""

from __future__ import annotations

import logging
import os
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any

from harness.config import HarnessConfig
from harness.containment import Containment, create_containment, wrap_argv
from harness.errors import HarnessConfigError, LaunchError, PortLineError
from harness.instrument import TticPrep
from harness.portline import parse_port_line

logger = logging.getLogger("harness.launch")

REAP_WAIT_S: float = 5.0
READER_JOIN_S: float = 2.0
STDERR_TAIL_CHARS: int = 4000
STREAM_LINE_CAP: int = 2000
POLL_S: float = 0.02
PLAIN_SETTLE_S: float = 0.25

# Frozen enablement variable names copied verbatim from
# demos/2048game/src/instrumentation/config/settings.py (read-only).
ENV_TTIC_ENABLED: str = "TAKETURN_ENABLED"
ENV_TTIC_URL: str = "TAKETURN_TTIC_URL"
ENV_TTIC_TOKEN: str = "TAKETURN_TTIC_TOKEN"
ENV_TTIC_SESSION: str = "TAKETURN_TTIC_SESSION"
ENV_MCP_ENABLED: str = "FAVUR2048_MCP"
ENV_MCP_HOST: str = "FAVUR2048_MCP_HOST"
ENV_MCP_PORT: str = "FAVUR2048_MCP_PORT"
ENV_ALLOW_NON_LOOPBACK: str = "TAKETURN_ALLOW_NON_LOOPBACK"
ENV_RUN_SEED: str = "TAKETURN_RUN_SEED"

FROZEN_ENV_NAMES: tuple[str, ...] = (
    ENV_TTIC_ENABLED,
    ENV_TTIC_URL,
    ENV_TTIC_TOKEN,
    ENV_TTIC_SESSION,
    ENV_MCP_ENABLED,
    ENV_MCP_HOST,
    ENV_MCP_PORT,
    ENV_ALLOW_NON_LOOPBACK,
)

BASE_ENV_ALLOWLIST: tuple[str, ...] = (
    "PATH",
    "SYSTEMROOT",
    "SYSTEMDRIVE",
    "WINDIR",
    "COMSPEC",
    "PATHEXT",
    "TEMP",
    "TMP",
    "HOME",
    "USERPROFILE",
    "APPDATA",
    "LOCALAPPDATA",
    "PROGRAMDATA",
    "PROGRAMFILES",
    "NUMBER_OF_PROCESSORS",
    "OS",
    "USERNAME",
    "DISPLAY",
    "WAYLAND_DISPLAY",
    "XAUTHORITY",
    "XDG_RUNTIME_DIR",
    "LANG",
    "LC_ALL",
    "SDL_VIDEODRIVER",
    "SDL_AUDIODRIVER",
)

MCP_HOST_DEFAULT: str = "127.0.0.1"
MCP_PORT_DEFAULT: str = "0"
TTIC_BRIDGE_STARTED_MARKER: str = "TTIC_BRIDGE=started"


class LaunchMode(str, Enum):
    """Supported launch modes for the 2048 game subprocess."""

    PLAIN = "plain"
    MCP = "mcp"
    TTIC = "ttic"


def _normalize_mode(mode: LaunchMode | str) -> LaunchMode:
    """Validate and convert a launch mode string or enum member."""
    if isinstance(mode, LaunchMode):
        return mode
    if isinstance(mode, str):
        try:
            return LaunchMode(mode)
        except ValueError as exc:
            raise HarnessConfigError(
                f"unknown launch mode: {mode}",
                reason="invalid_launch_mode",
            ) from exc
    raise HarnessConfigError(
        f"unknown launch mode: {mode}",
        reason="invalid_launch_mode",
    )


def _redact(text: str, secrets: Iterable[str]) -> str:
    """Replace every non-empty secret string with ``***``."""
    redacted = text
    for secret in secrets:
        if secret:
            redacted = redacted.replace(secret, "***")
    return redacted


def _tail(lines: list[str], max_chars: int) -> str:
    """Join lines and return at most the trailing ``max_chars`` characters."""
    text = "\n".join(lines)
    return text[-max_chars:] if len(text) > max_chars else text


def _reap_proc(proc: Any, wait_timeout: float, containment: Containment | None = None) -> None:
    """Terminate, wait, escalate to kill, and wait again; bounded by ``2 * wait_timeout``."""
    if proc is None:
        return
    try:
        if proc.poll() is not None:
            return
    except OSError:
        return
    if containment is not None:
        containment.terminate(proc, wait_timeout)
    try:
        proc.terminate()
    except OSError:
        pass
    try:
        proc.wait(timeout=wait_timeout)
        return
    except (subprocess.TimeoutExpired, OSError):
        pass
    try:
        proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=wait_timeout)
    except (subprocess.TimeoutExpired, OSError):
        pass


def build_child_env(
    config: HarnessConfig,
    mode: LaunchMode | str,
    *,
    seed: int | None = None,
    extra_env: Mapping[str, str] | None = None,
    ttic: TticPrep | None = None,
) -> dict[str, str]:
    """Build the allowlisted child environment for a game launch.

    Args:
        config: Harness configuration (reserved for future platform overrides).
        mode: Launch mode (``plain``, ``mcp``, or ``ttic``).
        seed: Optional scenario seed propagated via :data:`ENV_RUN_SEED` when not ``None``.
        extra_env: Optional non-frozen extra environment variables.
        ttic: Required :class:`~harness.instrument.TticPrep` when ``mode`` is ``ttic``.

    Returns:
        Child environment mapping containing only allowlisted host variables,
        Python I/O defaults, mode enablement variables, optional run seed,
        and ``extra_env``.

    Raises:
        HarnessConfigError: With reason ``invalid_launch_mode``,
            ``frozen_env_override``, ``invalid_env_value``, or ``missing_ttic_prep``.
    """
    _ = config
    resolved_mode = _normalize_mode(mode)
    if extra_env is not None:
        for key, value in extra_env.items():
            if key in FROZEN_ENV_NAMES or key == ENV_RUN_SEED:
                raise HarnessConfigError(
                    f"extra_env may not override reserved environment name: {key}",
                    reason="frozen_env_override",
                )
            if not isinstance(value, str):
                raise HarnessConfigError(
                    f"extra_env value for {key} must be str",
                    reason="invalid_env_value",
                )

    env: dict[str, str] = {}
    for name in BASE_ENV_ALLOWLIST:
        host_val = os.environ.get(name)
        if host_val is not None:
            env[name] = host_val
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"

    if resolved_mode is LaunchMode.MCP:
        env[ENV_MCP_ENABLED] = "1"
        env[ENV_MCP_HOST] = MCP_HOST_DEFAULT
        env[ENV_MCP_PORT] = MCP_PORT_DEFAULT
    elif resolved_mode is LaunchMode.TTIC:
        if ttic is None:
            raise HarnessConfigError(
                "ttic mode requires a TticPrep",
                reason="missing_ttic_prep",
            )
        env.update(ttic.env())

    if seed is not None:
        env[ENV_RUN_SEED] = str(seed)

    if extra_env is not None:
        env.update(extra_env)

    return env


@dataclass
class GameProcess:
    """Live handle to a launched 2048 game subprocess."""

    pid: int
    mode: LaunchMode
    seed: int | None
    port: int | None
    evidence_dir: Path
    _proc: Any = field(repr=False, default=None)
    _stdout_lines: deque[str] = field(
        repr=False, default_factory=lambda: deque(maxlen=STREAM_LINE_CAP)
    )
    _stderr_lines: deque[str] = field(
        repr=False, default_factory=lambda: deque(maxlen=STREAM_LINE_CAP)
    )
    _lock: threading.Lock = field(repr=False, default_factory=threading.Lock)
    _stdout_thread: Any = field(repr=False, default=None)
    _stderr_thread: Any = field(repr=False, default=None)
    _containment: Containment | None = field(repr=False, default=None)
    _reaped: bool = field(repr=False, default=False)

    def alive(self) -> bool:
        """Return ``True`` if the child process has not been reaped and is still running."""
        with self._lock:
            if self._reaped or self._proc is None:
                return False
            proc = self._proc
        return proc.poll() is None

    def stdout_snapshot(self) -> list[str]:
        """Return a thread-safe copy of captured stdout lines."""
        with self._lock:
            return list(self._stdout_lines)

    def stderr_snapshot(self) -> list[str]:
        """Return a thread-safe copy of captured stderr lines."""
        with self._lock:
            return list(self._stderr_lines)

    def reap(self) -> None:
        """Idempotently reap the child process and join both reader threads."""
        with self._lock:
            if self._reaped:
                return
            proc = self._proc
        _reap_proc(proc, REAP_WAIT_S, self._containment)
        exited = False
        if proc is None:
            exited = True
        else:
            try:
                exited = proc.poll() is not None
            except OSError:
                exited = False
        if exited:
            with self._lock:
                self._reaped = True
        current = threading.current_thread()
        for thread in (self._stdout_thread, self._stderr_thread):
            if thread is not None and thread is not current:
                try:
                    thread.join(timeout=READER_JOIN_S)
                except RuntimeError:
                    pass

    def force_kill(self) -> None:
        """Escalate to hard OS termination for a surviving child process."""
        proc = self._proc
        if proc is not None:
            if self._containment is not None:
                try:
                    self._containment.terminate(proc, REAP_WAIT_S)
                except OSError:
                    pass
            try:
                proc.kill()
            except OSError:
                pass
            try:
                proc.wait(timeout=REAP_WAIT_S)
            except (subprocess.TimeoutExpired, OSError):
                pass
            try:
                if proc.poll() is not None:
                    with self._lock:
                        self._reaped = True
            except OSError:
                pass
        current = threading.current_thread()
        for thread in (self._stdout_thread, self._stderr_thread):
            if thread is not None and thread is not current:
                try:
                    thread.join(timeout=READER_JOIN_S)
                except RuntimeError:
                    pass


def _record_failure(
    state: dict[str, Any],
    lock: threading.Lock,
    failure_event: threading.Event,
    error: LaunchError,
) -> None:
    """Record the first port-line failure under ``lock`` and signal ``failure_event``."""
    with lock:
        if state["failure"] is None:
            state["failure"] = error
    failure_event.set()


def _classify_port_line(
    line: str,
    mode: LaunchMode,
    lock: threading.Lock,
    port_event: threading.Event,
    failure_event: threading.Event,
    state: dict[str, Any],
    secrets: tuple[str, ...],
) -> None:
    """Classify one stdout line against the ``MCP_PORT=`` contract for ``mode``."""
    if failure_event.is_set():
        return
    parsed: int | None = None
    malformed = False
    try:
        parsed = parse_port_line(line)
    except PortLineError:
        malformed = True

    if mode is LaunchMode.PLAIN:
        if parsed is not None or malformed:
            redacted = _redact(line, secrets)
            _record_failure(
                state,
                lock,
                failure_event,
                LaunchError(
                    f"unexpected MCP_PORT line in plain mode: {redacted}",
                    reason="unexpected_port_line",
                ),
            )
        return

    if mode is LaunchMode.TTIC:
        if parsed is not None:
            _record_failure(
                state,
                lock,
                failure_event,
                LaunchError(
                    f"unexpected MCP_PORT line in ttic mode: {_redact(line, secrets)}",
                    reason="unexpected_port_line",
                ),
            )
        elif malformed:
            _record_failure(
                state,
                lock,
                failure_event,
                LaunchError(
                    f"malformed MCP_PORT line: {_redact(line, secrets)}",
                    reason="malformed_port_line",
                ),
            )
        return

    # MCP mode
    if malformed:
        _record_failure(
            state,
            lock,
            failure_event,
            LaunchError(
                f"malformed MCP_PORT line: {_redact(line, secrets)}",
                reason="malformed_port_line",
            ),
        )
        return
    if parsed is not None:
        with lock:
            if state["port"] is None:
                state["port"] = parsed
                port_event.set()
                return
        _record_failure(
            state,
            lock,
            failure_event,
            LaunchError(
                f"duplicate MCP_PORT line: {parsed}",
                reason="duplicate_port_line",
            ),
        )


def _read_stdout(
    stream: Any,
    sink: list[str],
    lock: threading.Lock,
    mode: LaunchMode,
    port_event: threading.Event,
    failure_event: threading.Event,
    state: dict[str, Any],
    secrets: tuple[str, ...],
) -> None:
    """Drain child stdout into ``sink`` and classify each line."""
    try:
        if stream is not None:
            for raw_line in stream:
                line = raw_line.rstrip("\r\n")
                with lock:
                    sink.append(line)
                _classify_port_line(line, mode, lock, port_event, failure_event, state, secrets)
    except (OSError, ValueError):
        pass
    finally:
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass


def _read_stderr(
    stream: Any,
    sink: list[str],
    lock: threading.Lock,
    ttic_ready_event: threading.Event | None = None,
) -> None:
    """Drain child stderr into ``sink`` and signal TTIC bridge startup when seen."""
    try:
        if stream is not None:
            for raw_line in stream:
                line = raw_line.rstrip("\r\n")
                with lock:
                    sink.append(line)
                if ttic_ready_event is not None and TTIC_BRIDGE_STARTED_MARKER in line:
                    ttic_ready_event.set()
    except (OSError, ValueError):
        pass
    finally:
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass


def _stderr_tail(stderr_lines: list[str], lock: threading.Lock, secrets: tuple[str, ...]) -> str:
    """Snapshot stderr under ``lock``, truncate to ``STDERR_TAIL_CHARS``, and redact."""
    with lock:
        snapshot = list(stderr_lines)
    return _redact(_tail(snapshot, STDERR_TAIL_CHARS), secrets)


@contextmanager
def launch_game(
    config: HarnessConfig,
    mode: LaunchMode | str,
    *,
    seed: int | None = None,
    extra_env: Mapping[str, str] | None = None,
    ttic: TticPrep | None = None,
    popen: Callable[..., Any] = subprocess.Popen,
    clock: Callable[[], float] = time.monotonic,
    settle_s: float | None = None,
) -> Iterator[GameProcess]:
    """Launch the 2048 game subprocess and guarantee bounded reaping on exit.

    Args:
        config: Harness configuration providing ``game_python``, ``game_root``,
            ``storage_root``, and ``launch_timeout_s``.
        mode: Launch mode (``plain``, ``mcp``, or ``ttic``).
        seed: Optional seed metadata recorded on :class:`GameProcess`.
        extra_env: Optional non-frozen extra environment variables.
        ttic: Required :class:`~harness.instrument.TticPrep` for ``ttic`` mode
            (also supplies the redaction secret if provided in other modes).
        popen: Subprocess factory seam (defaults to :class:`subprocess.Popen`).
        clock: Monotonic clock seam (defaults to :func:`time.monotonic`).
        settle_s: Optional settle window in seconds for ``plain`` and ``ttic``
            modes; defaults to :data:`PLAIN_SETTLE_S` when ``None``.

    Yields:
        Live :class:`GameProcess` handle.

    Raises:
        HarnessConfigError: If ``mode``, ``extra_env``, or ``ttic`` is invalid.
        LaunchError: With reason ``missing_interpreter``, ``spawn_failed``,
            ``containment_failed``, ``early_exit``, ``port_timeout``,
            ``malformed_port_line``, ``duplicate_port_line``, or
            ``unexpected_port_line``.
    """
    resolved_mode = _normalize_mode(mode)
    env = build_child_env(config, resolved_mode, seed=seed, extra_env=extra_env, ttic=ttic)
    secrets: tuple[str, ...] = (ttic.token,) if ttic is not None and ttic.token else ()

    if not config.game_python.is_file():
        raise LaunchError(
            f"game interpreter not found: {config.game_python}",
            reason="missing_interpreter",
        )

    argv = [str(config.game_python), "-m", "src.game.main"]
    containment = create_containment()
    popen_kwargs = containment.popen_kwargs()
    if containment.kind == "group":
        try:
            argv = wrap_argv(argv)
        except OSError as exc:
            containment.close()
            raise LaunchError(
                f"parent-death shim unavailable: {exc}",
                reason="containment_failed",
            ) from exc
    try:
        proc = popen(
            argv,
            cwd=str(config.game_root),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            **popen_kwargs,
        )
    except OSError as exc:
        containment.close()
        raise LaunchError(
            f"failed to spawn game interpreter: {exc}",
            reason="spawn_failed",
        ) from exc
    try:
        assigned = containment.assign(proc.pid)
    except Exception as exc:  # noqa: BLE001 — fail-closed containment boundary
        logger.warning(
            "containment.assign failed for pid %s (kind=%s): %s",
            proc.pid,
            containment.kind,
            exc,
        )
        assigned = False
    if not assigned:
        _reap_proc(proc, REAP_WAIT_S, containment)
        for stream in (proc.stdout, proc.stderr):
            if stream is not None:
                try:
                    stream.close()
                except (OSError, AttributeError):
                    pass
        containment.close()
        raise LaunchError(
            f"containment not established for pid {proc.pid} (kind={containment.kind})",
            reason="containment_failed",
        )

    stdout_lines: deque[str] = deque(maxlen=STREAM_LINE_CAP)
    stderr_lines: deque[str] = deque(maxlen=STREAM_LINE_CAP)
    lock = threading.Lock()
    port_event = threading.Event()
    ttic_ready_event = threading.Event()
    failure_event = threading.Event()
    state: dict[str, Any] = {"port": None, "failure": None}

    stdout_thread = threading.Thread(
        target=_read_stdout,
        args=(
            proc.stdout,
            stdout_lines,
            lock,
            resolved_mode,
            port_event,
            failure_event,
            state,
            secrets,
        ),
        name=f"harness-stdout-{proc.pid}",
        daemon=True,
    )
    stderr_thread = threading.Thread(
        target=_read_stderr,
        args=(
            proc.stderr,
            stderr_lines,
            lock,
            ttic_ready_event if resolved_mode is LaunchMode.TTIC else None,
        ),
        name=f"harness-stderr-{proc.pid}",
        daemon=True,
    )
    stdout_thread.start()
    stderr_thread.start()

    game: GameProcess | None = None
    raised_inside_with = False
    try:
        if resolved_mode is LaunchMode.MCP:
            deadline = clock() + config.launch_timeout_s
            while True:
                if failure_event.is_set():
                    raise state["failure"]
                if port_event.is_set():
                    break
                code = proc.poll()
                if code is not None:
                    failure_event.wait(0.05)
                    if failure_event.is_set():
                        raise state["failure"]
                    if port_event.is_set():
                        break
                    tail = _stderr_tail(stderr_lines, lock, secrets)
                    raise LaunchError(
                        f"game exited with code {code} (pid={proc.pid}) before printing "
                        f"MCP_PORT line; stderr: {tail}",
                        reason="early_exit",
                    )
                if clock() >= deadline:
                    tail = _stderr_tail(stderr_lines, lock, secrets)
                    raise LaunchError(
                        f"no MCP_PORT line within {config.launch_timeout_s}s "
                        f"(pid={proc.pid}); stderr: {tail}",
                        reason="port_timeout",
                    )
                port_event.wait(POLL_S)
            port: int | None = state["port"]
        elif resolved_mode is LaunchMode.TTIC:
            deadline = clock() + config.launch_timeout_s
            while True:
                if failure_event.is_set():
                    raise state["failure"]
                if ttic_ready_event.is_set():
                    break
                code = proc.poll()
                if code is not None:
                    ttic_ready_event.wait(0.05)
                    if failure_event.is_set():
                        raise state["failure"]
                    if ttic_ready_event.is_set():
                        break
                    tail = _stderr_tail(stderr_lines, lock, secrets)
                    raise LaunchError(
                        f"game exited with code {code} (pid={proc.pid}) before emitting "
                        f"{TTIC_BRIDGE_STARTED_MARKER}; stderr: {tail}",
                        reason="early_exit",
                    )
                if clock() >= deadline:
                    tail = _stderr_tail(stderr_lines, lock, secrets)
                    raise LaunchError(
                        f"no {TTIC_BRIDGE_STARTED_MARKER} marker within {config.launch_timeout_s}s "
                        f"(pid={proc.pid}); stderr: {tail}",
                        reason="ttic_not_ready",
                    )
                ttic_ready_event.wait(POLL_S)
            if failure_event.is_set():
                raise state["failure"]
            port = None
        else:
            effective_settle = PLAIN_SETTLE_S if settle_s is None else settle_s
            settle_deadline = clock() + effective_settle
            while True:
                if failure_event.is_set():
                    raise state["failure"]
                if proc.poll() is not None:
                    break
                if clock() >= settle_deadline:
                    break
                failure_event.wait(POLL_S)
            if failure_event.is_set():
                raise state["failure"]
            port = None

        evidence_dir = config.storage_root / "harness-evidence" / f"pid-{proc.pid}"
        game = GameProcess(
            pid=proc.pid,
            mode=resolved_mode,
            seed=seed,
            port=port,
            evidence_dir=evidence_dir,
            _proc=proc,
            _stdout_lines=stdout_lines,
            _stderr_lines=stderr_lines,
            _lock=lock,
            _stdout_thread=stdout_thread,
            _stderr_thread=stderr_thread,
            _containment=containment,
        )
        yield game
    except BaseException:
        raised_inside_with = True
        raise
    finally:
        if game is not None:
            game.reap()
        else:
            _reap_proc(proc, REAP_WAIT_S, containment)
            stdout_thread.join(timeout=READER_JOIN_S)
            stderr_thread.join(timeout=READER_JOIN_S)
        containment.close()
        if not raised_inside_with and failure_event.is_set() and game is not None:
            raise state["failure"]
