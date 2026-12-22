"""Root conftest: sys.path shim plus bounded session-finish teardown for the demo test run."""

from __future__ import annotations

import faulthandler
import importlib.util
import os
import sys
import threading
import time
import warnings
from collections.abc import Callable, Iterable
from pathlib import Path
from types import ModuleType

import pytest
from _pytest.warning_types import PytestWarning

sys.path.insert(0, str(Path(__file__).resolve().parent))

SPIKES_DIR: Path = Path(__file__).resolve().parent / "spikes"


def load_spike(name: str) -> ModuleType:
    """Load a spike module from ``spikes/`` via importlib (not a package)."""
    path = SPIKES_DIR / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load spike module {name!r} from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


LINGERING_JOIN_PER_THREAD_S: float = 0.5
LINGERING_JOIN_TOTAL_S: float = 2.0
_REPORT_PREFIX: str = "favur2048 session-finish:"

# Module-level seams replaceable by regression tests (AD-4, AD-6).
_PROCESS_EXIT: Callable[[int], None] = os._exit
_SESSION_EXITSTATUS: int = 0


def _describe_thread(thread: threading.Thread) -> str:
    """Render one thread as a single identifying string that includes its name.

    Args:
        thread: Thread object to describe.

    Returns:
        Formatted thread description including name, target, ident, and daemon flag.
    """
    name = getattr(thread, "name", "<unnamed>")
    target = getattr(thread, "_target", None)
    ident = getattr(thread, "ident", None)
    daemon = getattr(thread, "daemon", None)
    return f"{name} (target={target!r}, ident={ident}, daemon={daemon})"


def find_lingering_non_daemon(
    threads: Iterable[threading.Thread] | None = None,
) -> list[threading.Thread]:
    """Return alive non-daemon threads that would block interpreter exit.

    Excludes the main thread and the calling thread.

    Args:
        threads: Optional iterable of threads to inspect. Defaults to ``threading.enumerate()``.

    Returns:
        List of alive non-daemon threads excluding the current and main threads.
    """
    source = list(threading.enumerate()) if threads is None else list(threads)
    current = threading.current_thread()
    main = threading.main_thread()

    result: list[threading.Thread] = []
    for thread in source:
        if thread is current or thread is main:
            continue
        if not thread.is_alive():
            continue
        if thread.daemon:
            continue
        result.append(thread)
    return result


def format_lingering_report(lingering: Iterable[threading.Thread]) -> str:
    """Produce a one-line report naming every lingering non-daemon thread.

    Args:
        lingering: Iterable of lingering thread objects.

    Returns:
        Formatted report string, or an empty string when ``lingering`` is empty.
    """
    items = list(lingering)
    if not items:
        return ""
    descriptions = sorted(_describe_thread(thread) for thread in items)
    return f"{_REPORT_PREFIX} residual non-daemon threads: {', '.join(descriptions)}"


def bounded_join_lingering(
    lingering: Iterable[threading.Thread],
    per_thread_s: float | None = None,
    total_s: float | None = None,
) -> list[threading.Thread]:
    """Join lingering non-daemon threads within per-thread and total time budgets.

    Args:
        lingering: Iterable of lingering thread objects to join.
        per_thread_s: Maximum seconds to join each thread. Defaults to ``LINGERING_JOIN_PER_THREAD_S``.
        total_s: Maximum total seconds across all joins. Defaults to ``LINGERING_JOIN_TOTAL_S``.

    Returns:
        List of threads still alive after the join budget expires.
    """
    per_thread = LINGERING_JOIN_PER_THREAD_S if per_thread_s is None else per_thread_s
    total = LINGERING_JOIN_TOTAL_S if total_s is None else total_s

    deadline = time.monotonic() + total
    still_alive: list[threading.Thread] = []

    for thread in lingering:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            still_alive.append(thread)
            continue
        budget = min(per_thread, remaining)
        try:
            thread.join(budget)
        except RuntimeError:
            pass
        if thread.is_alive():
            still_alive.append(thread)

    return still_alive


def enforce_process_exit(
    exitstatus: int,
    lingering: Iterable[object],
    exit_fn: Callable[[int], None] | None = None,
) -> bool:
    """Flush output streams and force process exit when non-daemon threads survive.

    Args:
        exitstatus: Pytest exit status code to preserve on forced exit.
        lingering: Iterable of surviving non-daemon threads.
        exit_fn: Optional exit callable seam. Defaults to ``_PROCESS_EXIT`` (``os._exit``).

    Returns:
        ``False`` if ``lingering`` is empty; ``True`` after invoking ``exit_fn`` (only reached
        when ``exit_fn`` is a returning seam).
    """
    if not list(lingering):
        return False

    fn = _PROCESS_EXIT if exit_fn is None else exit_fn

    try:
        sys.stdout.flush()
    except Exception:
        pass
    try:
        sys.stderr.flush()
    except Exception:
        pass

    fn(int(exitstatus))
    return True


def _dump_thread_stacks() -> None:
    """Dump all Python thread tracebacks to stderr for lingering-thread diagnosis."""
    try:
        faulthandler.dump_traceback(file=sys.stderr)
    except Exception:
        pass


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Record exit status and report any lingering non-daemon threads at session finish.

    Args:
        session: Active pytest session for the completed run.
        exitstatus: Pytest exit status code for the completed run.
    """
    global _SESSION_EXITSTATUS
    _SESSION_EXITSTATUS = int(exitstatus)

    try:
        lingering = find_lingering_non_daemon()
        if lingering:
            report = format_lingering_report(lingering)
            print(report, file=sys.stderr)
            warnings.warn(PytestWarning(report), stacklevel=1)
            _dump_thread_stacks()
    except Exception as exc:
        print(f"{_REPORT_PREFIX} probe failed: {exc!r}", file=sys.stderr)


def pytest_unconfigure(config: pytest.Config) -> None:
    """Bound surviving non-daemon threads after the terminal summary and force exit if needed.

    Args:
        config: Active pytest config being unconfigured.
    """
    try:
        lingering = find_lingering_non_daemon()
        if not lingering:
            return
        still_alive = bounded_join_lingering(lingering)
        if not still_alive:
            return
        print(
            f"{format_lingering_report(still_alive)}"
            f" — forcing process exit with status {_SESSION_EXITSTATUS}",
            file=sys.stderr,
        )
        enforce_process_exit(_SESSION_EXITSTATUS, still_alive)
    except Exception as exc:
        print(f"{_REPORT_PREFIX} teardown failed: {exc!r}", file=sys.stderr)
