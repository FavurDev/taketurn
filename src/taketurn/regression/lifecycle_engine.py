"""Parametrized lifecycle engine for the data-driven contract matrix.

Single run_lifecycle entry point executing the canonical 7-step sequence
(connect, auth_reject, list, call_ok, call_error, disconnect, reap) for any
LifecycleRow with honest PASS/FAIL/ENVIRONMENT_LIMITED verdicts (ADR-901/902).
Launcher, probe, and clock seams are dependency-injected for headless testing.

Seam protocol: the launcher returns a session object exposing a fixture-facing
client (list_tools/call_tool/close/is_alive) plus the launched process. Step
outcomes are driven solely by those seam results compared against the row
inputs (tools_expected, valid_call, invalid_call, expected_error_code).
Failure injection lives in test doubles implementing the protocol; production
code never inspects test-double internals.
"""

# CHANGELOG:
# - Phase 9 Sprint 1 Task 2: Created single parametrized run_lifecycle engine.
# - Phase 9 Sprint 1 Task 2 fix round: HIGH-001 seam protocol, per-step elapsed_s.

from __future__ import annotations

import shutil
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Protocol, cast

from taketurn.regression.lifecycle_models import (
    STATUS_ENVIRONMENT_LIMITED,
    STATUS_FAIL,
    STATUS_PASS,
    STEP_NAMES,
    LifecycleOutcome,
    LifecycleRow,
    StepVerdict,
)


class FixtureError(Exception):
    """Fixture-side tool-call failure carrying a JSON-RPC error code.

    Attributes:
        code: JSON-RPC error code (e.g. -32602 invalid params).
    """

    def __init__(self, code: int, message: str = "") -> None:
        super().__init__(message or f"fixture error {code}")
        self.code = code


class FixtureClient(Protocol):
    """Fixture-facing client seam consumed by the list/call/disconnect steps."""

    def list_tools(self) -> list[str]:
        """Return advertised tool names."""
        ...

    def call_tool(self, tool: str, args: Mapping[str, Any], timeout_s: float) -> Any:
        """Call a tool; raises FixtureError on fixture-side errors, TimeoutError on timeout."""
        ...

    def close(self) -> None:
        """Close the client connection."""
        ...

    def is_alive(self) -> bool:
        """Return True when the binding is still responsive."""
        ...


class FixtureSession(Protocol):
    """Session returned by the launcher: client plus launched process."""

    @property
    def client(self) -> FixtureClient:
        """Fixture-facing client for this session."""
        ...

    @property
    def process(self) -> Any:
        """Launched process handle tracked for reaping."""
        ...


class LifecycleLauncher(Protocol):
    """Launcher seam: launch sessions (optionally with a bad token) and reap processes."""

    def launch(
        self, cmd: tuple[str, ...], cwd: Path | None = None, *, bad_token: bool = False
    ) -> FixtureSession:
        """Launch a fixture session."""
        ...

    def reap(self, proc: Any, timeout: float = 5.0) -> None:
        """Reap a launched process; raises on reap failure."""
        ...


class EngineClock(Protocol):
    """Structural clock seam: now() seconds preferred, monotonic_ms() accepted."""

    def now(self) -> float:
        """Return current time in seconds."""
        ...


def _default_probe(toolchain: str) -> bool:
    """Return True when the toolchain binary resolves on PATH.

    Args:
        toolchain: Binary name to resolve via shutil.which.

    Returns:
        True when the binary resolves, False otherwise.
    """
    return shutil.which(toolchain) is not None


def _now(clock: EngineClock | Callable[[], float] | Any) -> float:
    """Read the current time from an injected clock or the system clock.

    Args:
        clock: Object exposing now() seconds, monotonic_ms(), or a plain
            monotonic callable; falls back to time.monotonic().

    Returns:
        Current time in seconds as a float.
    """
    now_fn = getattr(clock, "now", None)
    if callable(now_fn):
        return float(now_fn())
    monotonic_fn = getattr(clock, "monotonic_ms", None)
    if callable(monotonic_fn):
        return float(monotonic_fn()) / 1000.0
    if callable(clock):
        return float(clock())
    return time.monotonic()


def _not_reached(name: str) -> StepVerdict:
    """Build a skipped-step verdict for steps after the first failure.

    Args:
        name: Canonical step name for the skipped step.

    Returns:
        StepVerdict with ok=False and detail "not reached".
    """
    return StepVerdict(name=name, ok=False, detail="not reached", elapsed_s=0.0)


def _timed(
    clock: EngineClock | Callable[[], float] | Any, name: str, ok: bool, detail: str, start: float
) -> StepVerdict:
    """Build a step verdict with elapsed time measured from start."""
    return StepVerdict(name=name, ok=ok, detail=detail, elapsed_s=max(0.0, _now(clock) - start))


def run_lifecycle(
    row: LifecycleRow,
    *,
    launcher: LifecycleLauncher | Callable[[], LifecycleLauncher] | None = None,
    probe: Callable[[str], bool] | None = None,
    clock: EngineClock | Callable[[], float] | Any = None,
) -> LifecycleOutcome:
    """Execute the 7-step lifecycle for one row with honest verdicts.

    Args:
        row: Lifecycle specification driving every step.
        launcher: Launcher seam instance (or factory). Defaults to a stdlib stub.
        probe: Toolchain availability probe. Defaults to a shutil.which check.
        clock: Clock seam exposing now() or monotonic_ms(). Defaults to system time.

    Returns:
        LifecycleOutcome with PASS, FAIL, or ENVIRONMENT_LIMITED status.

    Raises:
        Exception: Internal engine bugs (exceptions not caused by fixture
            misbehavior) propagate to the caller; launched processes are still
            reaped in a finally block.
    """
    active_probe: Callable[[str], bool] = probe if probe is not None else _default_probe
    if not active_probe(row.toolchain):
        return LifecycleOutcome(
            language=row.language,
            status=STATUS_ENVIRONMENT_LIMITED,
            steps=(),
            reason=f"toolchain '{row.toolchain}' not found",
        )

    launcher_instance: LifecycleLauncher
    if launcher is None:
        import subprocess

        class _DefaultSession:
            def __init__(self, proc: Any) -> None:
                self._proc = proc
                self._tools: list[str] = []

            @property
            def client(self) -> FixtureClient:
                proc: Any = self._proc
                outer = self

                class _Client:
                    def list_tools(self) -> list[str]:
                        return list(outer._tools)

                    def call_tool(
                        self, tool: str, args: Mapping[str, Any], timeout_s: float
                    ) -> Any:
                        raise FixtureError(-32601, f"unknown tool {tool}")

                    def close(self) -> None:
                        return None

                    def is_alive(self) -> bool:
                        return proc.poll() is None

                return _Client()

            @property
            def process(self) -> Any:
                return self._proc

        class _DefaultLauncher:
            def launch(
                self, cmd: tuple[str, ...], cwd: Path | None = None, *, bad_token: bool = False
            ) -> FixtureSession:
                proc = subprocess.Popen(list(cmd), cwd=cwd)
                return _DefaultSession(proc)

            def reap(self, proc: Any, timeout: float = 5.0) -> None:
                try:
                    proc.wait(timeout=timeout)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass

        launcher_instance = _DefaultLauncher()
    elif hasattr(launcher, "launch"):
        launcher_instance = cast(LifecycleLauncher, launcher)
    else:
        launcher_instance = launcher()

    active_clock: EngineClock | Callable[[], float] | Any = (
        clock if clock is not None else time.monotonic
    )
    tracked: list[Any] = []
    verdicts: list[StepVerdict] = []

    def _reap_all() -> None:
        for proc in tracked:
            try:
                launcher_instance.reap(proc, row.reap_timeout_s)
            except Exception:  # noqa: BLE001 - cleanup must never mask the verdict
                continue

    try:
        # Step 1: connect — spawn the fixture process.
        start = _now(active_clock)
        session = launcher_instance.launch(row.launch, cwd=row.fixture_dir)
        tracked.append(session.process)
        verdicts.append(_timed(active_clock, "connect", True, "connected and registered", start))

        # Step 2: auth_reject — rejected process must self-terminate.
        start = _now(active_clock)
        auth_session = launcher_instance.launch(row.launch, cwd=row.fixture_dir, bad_token=True)
        tracked.append(auth_session.process)
        auth_proc = auth_session.process
        poll = getattr(auth_proc, "poll", None)
        survived = bool(callable(poll) and poll() is None)
        if survived:
            verdicts.append(
                _timed(
                    active_clock,
                    "auth_reject",
                    False,
                    "process did not terminate after token rejection",
                    start,
                )
            )
            for name in STEP_NAMES[2:]:
                verdicts.append(_not_reached(name))
            return _finish(row, verdicts)
        verdicts.append(
            _timed(active_clock, "auth_reject", True, "rejected and terminated cleanly", start)
        )

        client = session.client

        # Step 3: list — expected tools advertised.
        start = _now(active_clock)
        try:
            advertised = client.list_tools()
        except TimeoutError:
            verdicts.append(
                _timed(active_clock, "list", False, f"timeout after {row.call_timeout_s}s", start)
            )
            for name in ("call_ok", "call_error", "disconnect", "reap"):
                verdicts.append(_not_reached(name))
            return _finish(row, verdicts)
        missing = sorted(set(row.tools_expected) - set(advertised))
        if missing:
            verdicts.append(
                _timed(
                    active_clock,
                    "list",
                    False,
                    f"missing expected tools: {', '.join(missing)}",
                    start,
                )
            )
            for name in ("call_ok", "call_error", "disconnect", "reap"):
                verdicts.append(_not_reached(name))
            return _finish(row, verdicts)
        verdicts.append(_timed(active_clock, "list", True, "expected tools advertised", start))

        # Step 4: call_ok — valid call returns expected output.
        start = _now(active_clock)
        tool_name, tool_args, expected = row.valid_call
        try:
            result = client.call_tool(tool_name, tool_args, row.call_timeout_s)
        except TimeoutError:
            verdicts.append(
                _timed(
                    active_clock, "call_ok", False, f"timeout after {row.call_timeout_s}s", start
                )
            )
            for name in ("call_error", "disconnect", "reap"):
                verdicts.append(_not_reached(name))
            return _finish(row, verdicts)
        if result != expected:
            verdicts.append(
                _timed(
                    active_clock,
                    "call_ok",
                    False,
                    f"result mismatch: expected {expected!r} got {result!r}",
                    start,
                )
            )
            for name in ("call_error", "disconnect", "reap"):
                verdicts.append(_not_reached(name))
            return _finish(row, verdicts)
        verdicts.append(
            _timed(active_clock, "call_ok", True, "tool returned expected output", start)
        )

        # Step 5: call_error — invalid call yields the expected error code.
        start = _now(active_clock)
        bad_tool, bad_args = row.invalid_call
        try:
            bad_result = client.call_tool(bad_tool, bad_args, row.call_timeout_s)
        except FixtureError as exc:
            if exc.code != row.expected_error_code:
                verdicts.append(
                    _timed(
                        active_clock,
                        "call_error",
                        False,
                        f"expected code {row.expected_error_code} but got {exc.code}",
                        start,
                    )
                )
                for name in ("disconnect", "reap"):
                    verdicts.append(_not_reached(name))
                return _finish(row, verdicts)
            if not client.is_alive():
                verdicts.append(
                    _timed(
                        active_clock, "call_error", False, "connection not alive after error", start
                    )
                )
                for name in ("disconnect", "reap"):
                    verdicts.append(_not_reached(name))
                return _finish(row, verdicts)
            verdicts.append(
                _timed(active_clock, "call_error", True, "received expected error code", start)
            )
        except TimeoutError:
            verdicts.append(
                _timed(
                    active_clock, "call_error", False, f"timeout after {row.call_timeout_s}s", start
                )
            )
            for name in ("disconnect", "reap"):
                verdicts.append(_not_reached(name))
            return _finish(row, verdicts)
        else:
            verdicts.append(
                _timed(
                    active_clock,
                    "call_error",
                    False,
                    f"expected code {row.expected_error_code} but call succeeded with {bad_result!r}",
                    start,
                )
            )
            for name in ("disconnect", "reap"):
                verdicts.append(_not_reached(name))
            return _finish(row, verdicts)

        # Step 6: disconnect — close the client connection.
        start = _now(active_clock)
        try:
            client.close()
        except Exception as exc:  # noqa: BLE001 - disconnect failure is a verdict, not a raise
            verdicts.append(
                _timed(active_clock, "disconnect", False, f"disconnect error: {exc}", start)
            )
            verdicts.append(_not_reached("reap"))
            return _finish(row, verdicts)
        verdicts.append(_timed(active_clock, "disconnect", True, "disconnected cleanly", start))

        # Step 7: reap — process must be terminated.
        start = _now(active_clock)
        try:
            launcher_instance.reap(session.process, row.reap_timeout_s)
        except Exception as exc:  # noqa: BLE001 - reap failure is a verdict, not a raise
            verdicts.append(_timed(active_clock, "reap", False, f"reap timeout: {exc}", start))
            return _finish(row, verdicts)
        poll_main = getattr(session.process, "poll", None)
        if callable(poll_main) and poll_main() is None:
            verdicts.append(
                _timed(active_clock, "reap", False, "process still running after reap", start)
            )
            return _finish(row, verdicts)
        verdicts.append(_timed(active_clock, "reap", True, "process reaped successfully", start))
        return _finish(row, verdicts)
    finally:
        _reap_all()


def _finish(row: LifecycleRow, verdicts: list[StepVerdict]) -> LifecycleOutcome:
    """Aggregate step verdicts into a final outcome record.

    Args:
        row: Lifecycle specification providing the language label.
        verdicts: The 7 collected step verdicts in canonical order.

    Returns:
        LifecycleOutcome with PASS when all 7 steps are ok, else FAIL
        carrying the first failing step name and detail as reason.
    """
    if len(verdicts) == 7 and all(v.ok for v in verdicts):
        return LifecycleOutcome(
            language=row.language,
            status=STATUS_PASS,
            steps=tuple(verdicts),
            reason="all 7 steps passed",
        )
    first_bad = next((v for v in verdicts if not v.ok), None)
    if first_bad is not None:
        reason = f"{first_bad.name}: {first_bad.detail}"
    else:
        reason = "lifecycle failed"
    return LifecycleOutcome(
        language=row.language,
        status=STATUS_FAIL,
        steps=tuple(verdicts),
        reason=reason,
    )
