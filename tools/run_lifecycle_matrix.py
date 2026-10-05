"""Headless lifecycle-matrix stdout runner (Phase 9 Sprint 1 Task 10).

 Runs the 7-row TTIC lifecycle matrix and prints one summary line per row.
"""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 10: Created headless lifecycle-matrix stdout runner.
from __future__ import annotations

import argparse
import asyncio
import shutil
import sys
import threading
import types
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any, TextIO

from taketurn.instrument.service import InstrumentService
from taketurn.instrument.ttic.listener import TticListener
from taketurn.regression.lifecycle_models import LifecycleOutcome

SUMMARY_LINE_FORMAT = "{language}: {status} - {reason}"
EXIT_SUCCESS = 0
EXIT_FAILURE = 1
EXIT_RUNNER_ERROR = 2


def probe_toolchain(toolchain: str) -> bool:
    """Check if the required toolchain executable is present on PATH.

    Args:
        toolchain: Executable name to probe (e.g., 'python', 'node').

    Returns:
        True if found via shutil.which (or toolchain is 'python'), else False.
    """
    if toolchain == "python":
        return True
    return shutil.which(toolchain) is not None


def format_row_summary(outcome: LifecycleOutcome) -> str:
    """Format a single matrix row outcome into a stdout summary line.

    Args:
        outcome: The LifecycleOutcome instance to format.

    Returns:
        A formatted one-line string summary.
    """
    language = outcome.language
    status = outcome.status
    reason = outcome.reason or ""
    if status == "PASS":
        display = reason if reason else "ok"
        return f"{language}: PASS - {display}"
    if status == "ENVIRONMENT_LIMITED":
        display = reason if reason else "toolchain not found"
        return f"{language}: ENVIRONMENT_LIMITED - {display}"
    if reason:
        display = reason
    else:
        failed = next((s for s in outcome.steps if not s.ok), None)
        if failed is not None:
            display = f"{failed.name} failed: {failed.detail}"
        else:
            display = "unknown lifecycle error"
    return f"{language}: FAIL - {display}"


def format_all_summaries(outcomes: Sequence[LifecycleOutcome]) -> list[str]:
    """Format all row outcomes in order.

    Args:
        outcomes: Sequence of LifecycleOutcome records.

    Returns:
        List of formatted string lines, one per outcome.
    """
    return [format_row_summary(outcome) for outcome in outcomes]


def evaluate_matrix_verdicts(
    outcomes: Sequence[LifecycleOutcome],
) -> tuple[int, list[str]]:
    """Evaluate matrix outcomes into exit code and failure messages.

    Args:
        outcomes: Sequence of LifecycleOutcome records.

    Returns:
        Tuple of exit code (0 unless any FAIL, then 1) and failure messages.
    """
    failure_messages: list[str] = []
    failed = False
    for outcome in outcomes:
        if outcome.status == "FAIL":
            failed = True
            failed_steps = [s for s in outcome.steps if not s.ok]
            if failed_steps:
                info = ", ".join(f"(step={s.name}, detail={s.detail})" for s in failed_steps)
                msg = f"Row '{outcome.language}' failed: {outcome.reason or 'step error'} [{info}]"
            else:
                msg = f"Row '{outcome.language}' failed: {outcome.reason or 'unknown error'}"
            failure_messages.append(msg)
    return (EXIT_FAILURE if failed else EXIT_SUCCESS, failure_messages)


class LiveTticEnvironment:
    """Host a live InstrumentService and TticListener on a background loop thread."""

    def __init__(self, host: str = "127.0.0.1", port: int = 0) -> None:
        """Initialize environment configuration.

        Args:
            host: Loopback interface address.
            port: Ephemeral port number (0 binds a free OS port).
        """
        self._host = host
        self._port = port
        self._ready_event = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._service: InstrumentService | None = None
        self._listener: TticListener | None = None
        self._listener_url: str | None = None

    def __enter__(self) -> tuple[InstrumentService, str, asyncio.AbstractEventLoop]:
        """Start the background loop, start the listener, return handles.

        Returns:
            Tuple of (service, listener_url, loop).
        """

        def _worker() -> None:
            new_loop = asyncio.new_event_loop()
            asyncio.set_event_loop(new_loop)
            self._loop = new_loop
            self._ready_event.set()
            try:
                new_loop.run_forever()
            finally:
                pending = [t for t in asyncio.all_tasks(new_loop) if not t.done()]
                for task in pending:
                    task.cancel()
                if pending:
                    new_loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                new_loop.run_until_complete(new_loop.shutdown_asyncgens())
                new_loop.run_until_complete(new_loop.shutdown_default_executor())
                new_loop.close()

        self._thread = threading.Thread(target=_worker, daemon=True)
        self._thread.start()
        if not self._ready_event.wait(timeout=5.0):
            raise RuntimeError("Failed to start background loop thread")
        assert self._loop is not None
        self._service = InstrumentService()
        self._listener = TticListener(service=self._service, host=self._host, port=self._port)
        start_future = asyncio.run_coroutine_threadsafe(self._listener.start(), self._loop)
        start_future.result(timeout=10.0)
        assert self._listener is not None
        self._listener_url = f"ws://127.0.0.1:{self._listener.port}/ttic/v1"
        return (self._service, self._listener_url, self._loop)

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: types.TracebackType | None,
    ) -> None:
        """Stop the listener and shut down the background loop thread.

        Args:
            exc_type: Exception type from the with-block, if any.
            exc_val: Exception value from the with-block, if any.
            exc_tb: Traceback from the with-block, if any.
        """
        if self._listener is not None and self._loop is not None and self._loop.is_running():
            try:
                stop_future = asyncio.run_coroutine_threadsafe(self._listener.stop(), self._loop)
                stop_future.result(timeout=5.0)
            except Exception:
                pass
        if self._loop is not None and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=3.0)


def run_lifecycle_matrix(
    workspace_root: Path | None = None,
    probe: Callable[[str], bool] | None = None,
    rows: Sequence[Mapping[str, Any]] | None = None,
) -> list[LifecycleOutcome]:
    """Execute the full TTIC lifecycle matrix sequentially.

    Args:
        workspace_root: Repository root; defaults to parents[1] of this module.
        probe: Toolchain presence callable; defaults to probe_toolchain.
        rows: Raw spec dicts; defaults to LIFECYCLE_ROWS.

    Returns:
        List of LifecycleOutcome instances, one per row.
    """
    from taketurn.regression.lifecycle_spec import LIFECYCLE_ROWS
    from tests.contract.lifecycle_harness import LifecycleHarnessLauncher, adapt_spec_row, run_row

    if workspace_root is None:
        workspace_root = Path(__file__).resolve().parents[1]
    if probe is None:
        probe = probe_toolchain
    if rows is None:
        rows = LIFECYCLE_ROWS
    outcomes: list[LifecycleOutcome] = []
    with LiveTticEnvironment() as (service, listener_url, loop):
        launcher = LifecycleHarnessLauncher(
            service=service,
            listener_url=listener_url,
            loop=loop,
            workspace_root=workspace_root,
        )
        for raw_row in rows:
            typed_row = adapt_spec_row(raw_row)
            outcomes.append(run_row(typed_row, launcher, probe))
    return outcomes


def main(
    argv: Sequence[str] | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """CLI entry point for the lifecycle matrix runner.

    Args:
        argv: Command-line args; defaults to sys.argv[1:].
        stdout: Stream for row summaries; defaults to sys.stdout.
        stderr: Stream for error diagnostics; defaults to sys.stderr.

    Returns:
        Exit code (0 success, 1 test failure, 2 runner error).
    """
    if stdout is None:
        stdout = sys.stdout
    if stderr is None:
        stderr = sys.stderr
    parser = argparse.ArgumentParser(description="Run the TTIC lifecycle matrix.")
    parser.add_argument("--workspace-root", default=None)
    args = parser.parse_args(list(argv) if argv is not None else None)
    parsed_root = Path(args.workspace_root) if args.workspace_root else None
    try:
        outcomes = run_lifecycle_matrix(workspace_root=parsed_root)
        for line in format_all_summaries(outcomes):
            stdout.write(line + "\n")
        stdout.flush()
        exit_code, failure_messages = evaluate_matrix_verdicts(outcomes)
        if exit_code != EXIT_SUCCESS:
            stderr.write("FAIL: Lifecycle matrix reported errors in one or more language rows:\n")
            for msg in failure_messages:
                stderr.write(f"  - {msg}\n")
            stderr.flush()
        return exit_code
    except Exception as exc:
        stderr.write(f"FATAL: Unhandled runner error: {exc}\n")
        stderr.flush()
        return EXIT_RUNNER_ERROR


if __name__ == "__main__":
    sys.exit(main())
