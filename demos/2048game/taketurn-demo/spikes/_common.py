# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup
"""Throwaway Phase 1 spike helper; removed during Phase 9 cleanup."""

from __future__ import annotations

import ast
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops
from taketurn.errors import TakeTurnError

WINDOW_TITLE = "Favur 2048"
CLIENT_SIZE = (700, 800)
STORAGE_ROOT = ".taketurn"
LAUNCH_TIMEOUT_S = 15
STDOUT_POLL_INTERVAL_S = 0.02
REAP_WAIT_TIMEOUT_S = 1.0
READER_JOIN_TIMEOUT_S = 1.0
MIN_ARROW_KEYS = 4
# 4x4 board region derived from src/game/palette.py (operator directive 220a546):
# GRID_ORIGIN_X=87, GRID_ORIGIN_Y=120, TILE_SIZE=120, GUTTER=15, 4x4 ->
# side = 4*120 + 5*15 = 555.
# Panel-inclusive rect per discovery.md §1.6 -> (87-15, 120-15, 4*120+5*15, same) = (72, 105, 555, 555).
BOARD_REGION = (72, 105, 555, 555)
HUD_BAND = (0, 0, 700, 120)


def _tt_code(exc: BaseException) -> str | None:
    """Extract a TakeTurn TT code string from a caught exception, else None."""
    code = getattr(type(exc), "code", None)
    if code is None:
        code = getattr(exc, "code", None)
    if isinstance(code, str) and code != "":
        return code
    return None


class SpikeError(Exception):
    """Base spike failure carrying the architecture SP code and TT code."""

    spike_code: str = ""
    tt_code: str | None

    def __init__(self, message: str, *, tt_code: str | None = None) -> None:
        super().__init__(message)
        self.tt_code = tt_code


class LaunchTimeoutError(SpikeError):
    """SP-E01: game window never became discoverable within the budget."""

    spike_code = "SP-E01"


class AttachFailedError(SpikeError):
    """SP-E02: window discovery/attach failed."""

    spike_code = "SP-E02"


class BoundsMismatchError(SpikeError):
    """SP-E03: client bounds do not match the native size."""

    spike_code = "SP-E03"


class FocusRefusedError(SpikeError):
    """SP-E04: window focus was refused."""

    spike_code = "SP-E04"


class NoBoardChangeError(SpikeError):
    """SP-E05: no board change was observed."""

    spike_code = "SP-E05"


def _default_probe(_timeout_s: float) -> bool:
    """Readiness probe used when the caller injects none (never ready)."""
    return False


def _bounded_stderr_read(stream: Any, timeout: float = 1.0) -> str:
    """Drain stderr without blocking: read1 fast-path, else daemon-thread join."""
    try:
        read1 = getattr(stream, "read1", None)
        if callable(read1):
            try:
                chunk = read1(65536)
                if isinstance(chunk, bytes):
                    return chunk.decode("utf-8", errors="replace")
                if isinstance(chunk, str):
                    return chunk
            except (OSError, ValueError):
                pass
    # Intentional swallow: fast-path probe must never raise; daemon-thread join below handles reads.
    except Exception:
        pass
    box: dict[str, str] = {}

    def _read() -> None:
        try:
            raw = stream.read()
            if isinstance(raw, str):
                box["text"] = raw
            elif isinstance(raw, bytes):
                box["text"] = raw.decode("utf-8", errors="replace")
            else:
                box["text"] = ""
        except (OSError, ValueError):
            box["text"] = ""

    t = threading.Thread(target=_read, daemon=True)
    t.start()
    t.join(timeout=timeout)
    return box.get("text", "")


def _mask(value: str) -> str:
    """Mask a secret value keeping at most first and last char.

    Args:
        value: Raw secret string; empty stays empty.

    Returns:
        Masked string (first + "***" + last, or stars when short).
    """
    if not value:
        return ""
    if len(value) <= 2:
        return "*" * len(value)
    return f"{value[0]}***{value[-1]}"


def _reap(proc: Any) -> None:
    """Reap a child: terminate, wait(REAP_WAIT_TIMEOUT_S), kill, wait. Already-gone is success."""
    try:
        try:
            poll = proc.poll()
        except (OSError, ValueError, AttributeError):
            poll = None
        if poll is not None:
            return
        _signal_process_tree(proc)
        try:
            proc.terminate()
        except (ProcessLookupError, OSError):
            return
        try:
            proc.wait(timeout=REAP_WAIT_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            try:
                _signal_process_tree(proc, fatal=True)
            except Exception:
                pass
            try:
                proc.kill()
            except (ProcessLookupError, OSError):
                return
            try:
                proc.wait(timeout=REAP_WAIT_TIMEOUT_S)
            except (subprocess.TimeoutExpired, OSError):
                pass
    except ProcessLookupError:
        return


TASKKILL_TIMEOUT_S: float = 5.0
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9

_ALLOW_ENV_EXACT: frozenset = frozenset(
    {
        "PATH",
        "SYSTEMROOT",
        "TEMP",
        "TMP",
        "PATHEXT",
        "COMSPEC",
        "WINDIR",
        "LANG",
        "PYTHONPATH",
        "PYTHONHOME",
        "PYTHONIOENCODING",
        "PYTHONUTF8",
        "VIRTUAL_ENV",
        "DISPLAY",
        "XAUTHORITY",
        "WAYLAND_DISPLAY",
        "SDL_VIDEODRIVER",
        "XDG_RUNTIME_DIR",
        "APPDATA",
        "LOCALAPPDATA",
        "HOMEDRIVE",
        "HOMEPATH",
        "USERNAME",
        "USERDOMAIN",
    }
)


def _kernel32() -> object | None:
    """Return the Win32 kernel32 module seam, or None when unavailable."""
    try:
        import ctypes as _ct

        return getattr(getattr(_ct, "windll", None), "kernel32", None)
    except Exception:  # noqa: BLE001 -- seam must never raise
        return None


def _build_child_env(extra_env: Mapping[str, str], home: str) -> dict[str, str]:
    """Build the child env from an explicit allowlist plus extras and HOME redirect."""
    env: dict[str, str] = {}
    for key, value in os.environ.items():
        if (
            key in _ALLOW_ENV_EXACT
            or key.startswith("LC_")
            or key.startswith("PYTHON")
            or key.startswith("XAUTHORITY")
        ):
            env[key] = value
    env.update(extra_env)
    env["HOME"] = home
    env["USERPROFILE"] = home
    return env


def _assign_job_object(proc: Any, kernel32: object | None = None) -> int | None:
    """Assign a Win32 child to a KILL_ON_CLOSE Job Object; return int handle or None."""
    try:
        import ctypes as _ct

        if kernel32 is None:
            kernel32 = _kernel32()
        if kernel32 is None:
            return None

        class _BasicLimit(_ct.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", _ct.c_longlong),
                ("PerJobUserTimeLimit", _ct.c_longlong),
                ("LimitFlags", _ct.c_uint32),
                ("MinimumWorkingSetSize", _ct.c_size_t),
                ("MaximumWorkingSetSize", _ct.c_size_t),
                ("ActiveProcessLimit", _ct.c_uint32),
                ("Affinity", _ct.c_size_t),
                ("PriorityClass", _ct.c_uint32),
                ("SchedulingClass", _ct.c_uint32),
            ]

        class _IoCounters(_ct.Structure):
            _fields_ = [
                ("ReadOperationCount", _ct.c_ulonglong),
                ("WriteOperationCount", _ct.c_ulonglong),
                ("OtherOperationCount", _ct.c_ulonglong),
                ("ReadTransferCount", _ct.c_ulonglong),
                ("WriteTransferCount", _ct.c_ulonglong),
                ("OtherTransferCount", _ct.c_ulonglong),
            ]

        class _JobInfo(_ct.Structure):
            _fields_ = [
                ("BasicLimitInformation", _BasicLimit),
                ("IoInfo", _IoCounters),
                ("ProcessMemoryLimit", _ct.c_size_t),
                ("JobMemoryLimit", _ct.c_size_t),
                ("PeakProcessMemoryUsed", _ct.c_size_t),
                ("PeakJobMemoryUsed", _ct.c_size_t),
            ]

        try:
            kernel32.CreateJobObjectW.argtypes = [_ct.c_void_p, _ct.c_wchar_p]
            kernel32.CreateJobObjectW.restype = _ct.c_void_p
            kernel32.SetInformationJobObject.argtypes = [
                _ct.c_void_p,
                _ct.c_int,
                _ct.c_void_p,
                _ct.c_uint32,
            ]
            kernel32.SetInformationJobObject.restype = _ct.c_int
            kernel32.AssignProcessToJobObject.argtypes = [_ct.c_void_p, _ct.c_void_p]
            kernel32.AssignProcessToJobObject.restype = _ct.c_int
            kernel32.OpenProcess.argtypes = [_ct.c_uint32, _ct.c_int, _ct.c_uint32]
            kernel32.OpenProcess.restype = _ct.c_void_p
            kernel32.CloseHandle.argtypes = [_ct.c_void_p]
            kernel32.CloseHandle.restype = _ct.c_int
        except Exception:  # noqa: BLE001 -- fake doubles may not allow attribute sets
            pass
        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return None
        info = _JobInfo()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        try:
            ok = kernel32.SetInformationJobObject(
                job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS, _ct.byref(info), _ct.sizeof(info)
            )
        except Exception:  # noqa: BLE001 -- treat as failure below
            ok = 0
        if not ok:
            try:
                kernel32.CloseHandle(job)
            except Exception:  # noqa: BLE001, S110 -- best-effort close
                pass
            return None
        handle = getattr(proc, "_handle", None)
        if handle is None:
            try:
                kernel32.CloseHandle(job)
            except Exception:  # noqa: BLE001, S110 -- best-effort close
                pass
            return None
        try:
            assigned = kernel32.AssignProcessToJobObject(job, handle)
        except Exception:  # noqa: BLE001 -- treat as failure below
            assigned = 0
        if not assigned:
            try:
                kernel32.CloseHandle(job)
            except Exception:  # noqa: BLE001, S110 -- best-effort close
                pass
            return None
        return int(job)
    except Exception:  # noqa: BLE001 -- never raise from the seam
        return None


def _start_in_new_process_tree() -> dict[str, Any]:
    """Return Popen kwargs owning the child process tree on this platform."""
    if sys.platform == "win32":
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        detached = getattr(subprocess, "DETACHED_PROCESS", 0)
        return {"creationflags": flags | detached}
    return {"start_new_session": True}


def _signal_process_tree(proc: Any, fatal: bool = False) -> None:
    """Best-effort whole-tree signal: POSIX killpg, Windows taskkill."""
    if sys.platform == "win32":
        try:
            pid = int(getattr(proc, "pid", 0) or 0)
        except (TypeError, ValueError):
            return
        if not pid:
            return
        argv = ["taskkill", "/PID", str(pid), "/T"]
        if fatal:
            argv.append("/F")
        try:
            subprocess.run(argv, timeout=TASKKILL_TIMEOUT_S, capture_output=True, check=False)
        except (OSError, subprocess.SubprocessError):
            return
        return
    try:
        pid = int(getattr(proc, "pid", 0) or 0)
    except (TypeError, ValueError):
        return
    if not pid:
        return
    try:
        import signal as _sig

        pgid = os.getpgid(pid)
    except (OSError, AttributeError):
        return
    try:
        os.killpg(pgid, _sig.SIGKILL if fatal else _sig.SIGTERM)
    except (OSError, AttributeError, PermissionError):
        return


def _install_signal_handlers(
    cleanup: Callable[[], None], codes: Mapping[str, int]
) -> Callable[[], None]:
    """Install SIGINT/SIGTERM handlers running cleanup then exiting with codes.

    Args:
        cleanup: Zero-arg callable stopping the child and shutting down.
        codes: Mapping of signal name to exit code (e.g. {"SIGINT": 130}).

    Returns:
        Zero-arg restore callable reinstalling the previous handlers.
    """
    previous: dict[int, Any] = {}
    targets: list[tuple[int, int]] = []
    for name, code in codes.items():
        signum = getattr(signal, name, None)
        if isinstance(signum, int):
            targets.append((signum, int(code)))

    def _make_handler(exit_code: int) -> Any:
        def _handler(signum: int, frame: Any) -> None:
            try:
                cleanup()
            finally:
                raise SystemExit(exit_code)

        return _handler

    for signum, code in targets:
        try:
            previous[signum] = signal.getsignal(signum)
            signal.signal(signum, _make_handler(code))
        except (OSError, ValueError, RuntimeError):
            continue

    def _restore() -> None:
        for signum, prev in previous.items():
            try:
                signal.signal(signum, prev)
            except (OSError, ValueError, RuntimeError):
                continue

    return _restore


def path_permitted_by_dr005(path: str | Path) -> bool:
    """Return True only for paths under src/taketurn/window/adapters/.

    Args:
        path: Candidate path string to check against the DR-005 allowance.

    Returns:
        True when the normalized path is inside the adapters directory.
    """
    text = str(path).replace("\\", "/").strip()
    if text.startswith("./"):
        text = text[2:]
    return text == "src/taketurn/window/adapters" or text.startswith(
        "src/taketurn/window/adapters/"
    )


class GameProcess:
    """Launch the demo game with an isolated home dir and guaranteed reap."""

    def __init__(
        self,
        *,
        spike_name: str,
        cwd: str | Path,
        popen: Callable[..., Any] = subprocess.Popen,
        probe: Callable[[float], bool] | None = None,
        timeout_s: int = LAUNCH_TIMEOUT_S,
        out_dir: str | Path = "spikes/out",
        interpreter: str | None = None,
        argv: Sequence[str] | None = None,
        extra_env: Mapping[str, str] | None = None,
        ready: Callable[[], bool] | None = None,
    ) -> None:
        """Capture the launch seam; defaults preserve Spike 2 behavior.

        Args:
            spike_name: Spike label used for the stderr file name.
            cwd: Child working directory.
            popen: Subprocess factory (injectable for hermetic tests).
            probe: Readiness probe used when ready is None.
            timeout_s: Launch readiness budget in seconds.
            out_dir: Directory for captured stderr.
            interpreter: Child python; defaults to sys.executable.
            argv: Child argv; defaults to ["-m", "src.game.main"].
            extra_env: Extra child env vars; HOME/USERPROFILE redirect wins.
            ready: Zero-arg readiness callable; wins over probe when given.
        """
        self._spike_name = spike_name
        self._cwd = str(cwd)
        self._popen = popen
        self._probe = probe if probe is not None else _default_probe
        self._timeout_s = timeout_s
        self._out_dir = Path(out_dir)
        self._interpreter = sys.executable if interpreter is None else interpreter
        self._resolved_argv = ["-m", "src.game.main"] if argv is None else list(argv)
        self._extra_env: dict[str, str] = {} if extra_env is None else dict(extra_env)
        self._ready = ready
        self._home: Path | None = None
        self._stderr_path = self._out_dir / f"{spike_name}_stderr.txt"
        self._proc: Any | None = None
        self._tree_handle: Any | None = None
        self._job_handle: Any | None = None
        self._stdout_queue: queue.Queue[str | None] = queue.Queue(maxsize=256)
        self._stdout_reader: threading.Thread | None = None

    def __repr__(self) -> str:
        """Return a debug string with extra_env values masked."""
        masked = {k: _mask(v) for k, v in self._extra_env.items()}
        return (
            f"GameProcess(spike_name={self._spike_name!r}, cwd={self._cwd!r}, "
            f"interpreter={self._interpreter!r}, argv={self._resolved_argv!r}, "
            f"extra_env={masked!r}, timeout_s={self._timeout_s!r}, "
            f"out_dir={str(self._out_dir)!r})"
        )

    @property
    def pid(self) -> int | None:
        """Child pid when started, else None (additive read-only accessor)."""
        if self._proc is None:
            return None
        return int(self._proc.pid)

    @property
    def stderr_path(self) -> Path:
        """Path of the captured-stderr file written on launch timeout."""
        return self._stderr_path

    def start(self) -> GameProcess:
        """Launch the child and wait until its window is discoverable.

        When ready is supplied it wins over probe; otherwise probe is used.

        Returns:
            Self on readiness.

        Raises:
            LaunchTimeoutError: SP-E01 when the deadline passes or the child exits.
        """
        self._out_dir.mkdir(parents=True, exist_ok=True)
        if self._home is None:
            self._home = Path(tempfile.mkdtemp())
        argv = [self._interpreter, *self._resolved_argv]
        env = _build_child_env(self._extra_env, str(self._home))
        tree_kw = _start_in_new_process_tree()
        try:
            proc = self._popen(
                argv,
                cwd=self._cwd,
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                **tree_kw,
            )
        except BaseException:
            self._remove_home()
            raise
        self._proc = proc
        if sys.platform == "win32":
            try:
                self._job_handle = _assign_job_object(proc)
            except Exception:  # noqa: BLE001 -- best-effort job assignment
                self._job_handle = None
        self._start_stdout_reader(proc)
        try:
            print(f"phase: launch spike={self._spike_name!r}", flush=True)
            deadline = time.monotonic() + self._timeout_s
            ready = False
            while True:
                is_ready = (
                    self._ready() if self._ready is not None else self._probe(self._timeout_s)
                )
                if is_ready:
                    ready = True
                    break
                if proc.poll() is not None:
                    break
                if time.monotonic() >= deadline:
                    break
                elapsed = time.monotonic() - (deadline - self._timeout_s)
                print(f"probe poll: elapsed={elapsed:.1f}s", flush=True)
                remaining = deadline - time.monotonic()
                time.sleep(min(0.1, max(0.0, remaining)))
            if ready:
                elapsed = time.monotonic() - (deadline - self._timeout_s)
                print(f"phase: ready elapsed={elapsed:.1f}s", flush=True)
                return self
            print("readiness deadline reached; terminating child", flush=True)
            stream = getattr(proc, "stderr", None)
            text = _bounded_stderr_read(stream, timeout=2.0) if stream is not None else ""
            self._stderr_path.parent.mkdir(parents=True, exist_ok=True)
            self._write_atomic_text(self._stderr_path, text)
            print(f"phase: timeout stderr at {self._stderr_path}", flush=True)
            raise LaunchTimeoutError(
                f"spike {self._spike_name!r} not ready within "
                f"{self._timeout_s}s; stderr at {self._stderr_path}",
                tt_code=None,
            )
        except BaseException:
            self._rollback_start(proc)
            raise

    def _rollback_start(self, proc: Any | None) -> None:
        """Roll back partial start state: pipes, reader, job, reap, home."""
        if proc is not None:
            try:
                self._close_pipes(proc)
            except Exception:  # noqa: BLE001 -- best-effort rollback
                pass
        reader = self._stdout_reader
        if reader is not None and reader is not threading.current_thread():
            try:
                reader.join(timeout=READER_JOIN_TIMEOUT_S)
            except Exception:  # noqa: BLE001 -- best-effort rollback
                pass
        self._stdout_reader = None
        try:
            self._close_job()
        except Exception:  # noqa: BLE001 -- best-effort rollback
            pass
        if proc is not None:
            try:
                self._reap(proc)
            except Exception:  # noqa: BLE001 -- best-effort rollback
                pass
        self._proc = None
        self._remove_home()

    def __enter__(self) -> GameProcess:
        """Return self for use as a context manager."""
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> bool:
        """Stop the child on context exit; never suppress exceptions."""
        self.stop()
        return False

    def _start_stdout_reader(self, proc: Any) -> None:
        """Drain child stdout on a daemon thread into the bounded queue."""
        stream = getattr(proc, "stdout", None)
        if stream is None:
            return

        def _drain() -> None:
            readline = getattr(stream, "readline", None)
            while True:
                try:
                    line = readline() if callable(readline) else None
                except (OSError, ValueError):
                    break
                if not line:
                    break
                try:
                    self._stdout_queue.put_nowait(line)
                except queue.Full:
                    try:
                        self._stdout_queue.get_nowait()
                    except queue.Empty:
                        pass
                    try:
                        self._stdout_queue.put_nowait(line)
                    except queue.Full:
                        pass

        reader = threading.Thread(target=_drain, daemon=True)
        self._stdout_reader = reader
        reader.start()

    def _reap(self, proc: Any) -> None:
        """Reap one child via the module-level terminate/wait/kill/wait."""
        _reap(proc)

    def _close_pipes(self, proc: Any) -> None:
        """Best-effort close of child stdout/stderr pipes."""
        for name in ("stdout", "stderr"):
            stream = getattr(proc, name, None)
            if stream is None:
                continue
            closer = getattr(stream, "close", None)
            if callable(closer):
                try:
                    closer()
                except (OSError, ValueError):
                    pass

    def _remove_home(self) -> None:
        """Best-effort removal of the isolated mkdtemp home directory."""
        if self._home is None:
            return
        try:
            shutil.rmtree(str(self._home), ignore_errors=True)
        except OSError:
            pass
        self._home = None

    @staticmethod
    def _write_atomic_text(path: Path, text: str) -> None:
        """Write text atomically via temp file in the same dir plus os.replace."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                dir=str(target.parent),
                delete=False,
                suffix=".tmp",
                encoding="utf-8",
            ) as tmp:
                tmp_path = Path(tmp.name)
                tmp.write(text)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp_path, target)
        except BaseException:
            if tmp_path is not None:
                try:
                    tmp_path.unlink(missing_ok=True)
                except OSError:
                    pass
            raise

    def _close_job(self) -> None:
        """Best-effort close of the Win32 Job Object handle so the tree dies."""
        job = self._job_handle
        self._job_handle = None
        if job is None:
            return
        try:
            closer = getattr(job, "close", None)
            if callable(closer):
                closer()
                return
        except OSError:
            pass
        except Exception:
            pass
        try:
            kernel32 = _kernel32()
            if kernel32 is not None and isinstance(job, int) and job:
                try:
                    kernel32.CloseHandle(job)
                except Exception:  # noqa: BLE001 -- best-effort close
                    pass
        except Exception:  # noqa: BLE001 -- best-effort close
            pass

    def stdout_line(self, pattern: str, timeout_s: float) -> str:
        """Return the first child stdout line matching pattern via re.search.

        Lines are drained by a daemon reader thread into a bounded queue;
        the caller thread only polls the queue, never blocking on readline.

        Args:
            pattern: Regular expression searched per line with re.search.
            timeout_s: Budget in seconds before giving up.

        Returns:
            First matching line including its newline, or None on
            no-output timeout (SP-E07 contract).

        Raises:
            LaunchTimeoutError: SP-E01 before start, without stdout, or on timeout (reaps child).
        """
        if self._proc is None:
            raise LaunchTimeoutError("stdout_line called before start", tt_code=None)
        proc = self._proc
        deadline = time.monotonic() + timeout_s
        saw_output = False
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                if saw_output:
                    try:
                        self.stop()
                    finally:
                        raise LaunchTimeoutError(
                            f"pattern {pattern!r} not seen within {timeout_s}s",
                            tt_code=None,
                        )
                return None  # type: ignore[return-value]
            try:
                line = self._stdout_queue.get(
                    timeout=min(STDOUT_POLL_INTERVAL_S, max(0.001, remaining))
                )
            except queue.Empty:
                poll = None
                try:
                    poll = proc.poll()
                except (OSError, ValueError, AttributeError):
                    poll = None
                if poll is not None and self._stdout_queue.empty():
                    try:
                        self.stop()
                    finally:
                        raise LaunchTimeoutError(
                            f"pattern {pattern!r} not seen within {timeout_s}s",
                            tt_code=None,
                        )
                continue
            if line is None:
                continue
            saw_output = True
            if line and re.search(pattern, line):
                return line

    def stop(self) -> None:
        """Reap the child, close pipes, remove home; idempotent, safe before start."""
        proc = self._proc
        if sys.platform == "win32" and proc is not None:
            try:
                self._close_job()
            except Exception:  # noqa: BLE001 -- best-effort close
                pass
        if proc is None:
            self._remove_home()
            self._close_job()
            reader = self._stdout_reader
            if reader is not None and reader is not threading.current_thread():
                try:
                    reader.join(timeout=READER_JOIN_TIMEOUT_S)
                except Exception:
                    pass
            self._stdout_reader = None
            return
        try:
            _reap(proc)
        finally:
            try:
                self._close_pipes(proc)
            finally:
                try:
                    _signal_process_tree(proc)
                finally:
                    self._proc = None
                    reader = self._stdout_reader
                    if reader is not None and reader is not threading.current_thread():
                        try:
                            reader.join(timeout=READER_JOIN_TIMEOUT_S)
                        except Exception:
                            pass
                    self._stdout_reader = None
                    self._close_job()
                    self._remove_home()


def attach_by_title(turn: Any, title: str = WINDOW_TITLE) -> str:
    """Attach to the window matching title via the public facade."""
    try:
        matches = turn.window.find_windows(title_contains=title)
        if not matches:
            raise AttachFailedError(f"no window matching {title!r}")
        # OWNERSHIP OPT-IN: the spike launches the game as its own child
        # process, so the window is self-owned (no focus theft). Without this,
        # attach_window derives focus_window for later-spawned (higher-pid)
        # windows and the static Phase 1 table refuses it with TT-090.
        return str(turn.window.attach_window(title_contains=title, assume_ownership=True))
    except TakeTurnError as exc:
        raise AttachFailedError(
            f"attach to {title!r} failed: {exc} (tt_code={_tt_code(exc)})",
            tt_code=_tt_code(exc),
        ) from exc


@dataclass(frozen=True)
class ClientBounds:
    """Physical client size plus whether it matches the native size."""

    width: int
    height: int
    dpi_scale: float
    matches_native: bool
    reason: str | None = None

    @classmethod
    def from_report(cls, width: int, height: int, dpi_scale: float) -> ClientBounds:
        """Normalise logical dimensions to physical pixels."""
        phys_w = round(width * dpi_scale)
        phys_h = round(height * dpi_scale)
        if (phys_w, phys_h) == (CLIENT_SIZE[0], CLIENT_SIZE[1]):
            return cls(
                width=phys_w, height=phys_h, dpi_scale=dpi_scale, matches_native=True, reason=None
            )
        parts: list[str] = []
        if phys_w != CLIENT_SIZE[0]:
            parts.append(f"width mismatch: expected {CLIENT_SIZE[0]}, got {phys_w}")
        if phys_h != CLIENT_SIZE[1]:
            parts.append(f"height mismatch: expected {CLIENT_SIZE[1]}, got {phys_h}")
        return cls(
            width=phys_w,
            height=phys_h,
            dpi_scale=dpi_scale,
            matches_native=False,
            reason="; ".join(parts),
        )


@dataclass(frozen=True)
class BoardDelta:
    """Fraction of board-region pixels that differ, plus a changed flag."""

    changed_pixels_ratio: float
    changed: bool


def board_delta(
    before_img: Image.Image,
    after_img: Image.Image,
    region: tuple[int, int, int, int] = BOARD_REGION,
) -> BoardDelta:
    """Compare two screenshots over the board region only."""
    left, top, w, h = region
    box = (left, top, left + w, top + h)
    before_crop = before_img.convert("RGB").crop(box)
    after_crop = after_img.convert("RGB").crop(box)
    if before_crop.size != after_crop.size:
        raise ValueError(f"crop size mismatch: {before_crop.size} vs {after_crop.size}")
    total = before_crop.size[0] * before_crop.size[1]
    if total == 0:
        return BoardDelta(changed_pixels_ratio=0.0, changed=False)
    diff = ImageChops.difference(before_crop, after_crop).convert("L")
    changed_count = total - diff.histogram()[0]
    ratio = changed_count / total
    return BoardDelta(changed_pixels_ratio=ratio, changed=ratio > 0)


def parse_requirements_pin(text: str, name: str) -> str:
    """Return the pinned specifier token for a named requirement line.

    Args:
        text: Full requirements file text.
        name: Requirement name to look up (e.g. "mcp").

    Returns:
        The full "name<operator><version>" token, the bare token when no
        operator is present, or "MISSING" when no matching line exists.
    """
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        token = line.split("#", 1)[0].strip().split()[0] if line.split("#", 1)[0].strip() else ""
        if not token:
            continue
        if token == name or token.startswith(
            (
                name + "==",
                name + ">=",
                name + "<=",
                name + "~=",
                name + "!=",
                name + ">",
                name + "<",
            )
        ):
            return token
    return "MISSING"


def load_json_evidence(path: str | Path) -> dict[str, Any]:
    """Read a JSON evidence file and return the parsed mapping.

    Args:
        path: Path to the JSON evidence file.

    Returns:
        Parsed JSON mapping.

    Raises:
        AssertionError: If the file contains malformed JSON.
    """
    text = Path(path).read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise AssertionError(f"malformed JSON in {path}: {exc}") from exc
    return data


def find_dynamic_taketurn_imports(source_text: str) -> list[int]:
    """Detect dynamic imports of taketurn in a source string via AST.

    Matches importlib.import_module("taketurn") and __import__("taketurn")
    where the first argument is the string literal "taketurn" (or a dotted
    submodule beneath it). Aliased module objects and non-literal
    arguments are known limitations (not flagged).

    Args:
        source_text: Python source text to scan.

    Returns:
        List of line numbers with dynamic taketurn imports (empty when clean).

    Raises:
        AssertionError: If the source has a syntax error.
    """
    try:
        tree = ast.parse(source_text)
    except SyntaxError as exc:
        raise AssertionError(f"syntax error in scanned source: {exc}") from exc
    violations: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        is_dynamic = False
        if isinstance(func, ast.Attribute):
            if (
                func.attr == "import_module"
                and isinstance(func.value, ast.Name)
                and func.value.id == "importlib"
            ):
                is_dynamic = True
        elif isinstance(func, ast.Name) and func.id == "__import__":
            is_dynamic = True
        if not is_dynamic or not node.args:
            continue
        first = node.args[0]
        if (
            isinstance(first, ast.Constant)
            and isinstance(first.value, str)
            and (first.value == "taketurn" or first.value.startswith("taketurn" + "."))
        ):
            violations.append(node.lineno)
    return violations


def write_evidence(path: str | Path, record: Mapping[str, Any]) -> Path:
    """Write a JSON evidence record atomically via temp file + os.replace."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        text = json.dumps(record, indent=2, sort_keys=True)
    except TypeError as exc:
        raise TypeError(f"record value is not JSON-serialisable: {exc}") from exc
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            dir=str(target.parent),
            delete=False,
            suffix=".tmp",
            encoding="utf-8",
        ) as tmp:
            tmp_path = Path(tmp.name)
            tmp.write(text)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_path, target)
    except BaseException:
        if tmp_path is not None:
            try:
                tmp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    return target
