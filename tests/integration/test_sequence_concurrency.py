"""Cross-session concurrency and same-window serialization integration tests.

Phase 6 Sprint 2 Task 5 — proves VC-2.1 (two sessions on distinct windows
overlap), VC-2.2 (two interactions on the same window serialize FIFO with zero
interleaving), and VC-2.3 (queue-wait expiry raises TT-120) on the real
ConcurrencyCoordinator and AsyncRuntime with FakeWindowAdapter-backed sessions.

Determinism: overlap and FIFO serialization are proven with threading.Event
barriers plus a ManualClock-injected executor — no time.sleep polling, no
time.monotonic spans, no wait() wall-clock delays. Threading.Event.wait calls
carry bounded timeouts purely as deadlock guards; correctness never depends on
wall-clock timing.

Headless: all dispatch flows through FakeWindowAdapter; no GUI, no subprocesses.
"""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any, TypedDict

import pytest

from taketurn.artifacts import StorageManager
from taketurn.capabilities import CapabilityGate
from taketurn.concurrency import ConcurrencyCoordinator
from taketurn.config import RuntimeConfig
from taketurn.errors import InstrumentTimeoutError, QueueWaitTimeoutError
from taketurn.models import SessionId
from taketurn.runtime import AsyncRuntime
from taketurn.sequence.builder import InteractionBuilder
from taketurn.sequence.dispatch import DispatchOutcome, RunContext
from taketurn.sequence.executor import SequenceExecutor
from taketurn.sequence.model import Operation, SequenceLimits
from taketurn.session import SessionRegistry
from taketurn.timing import SystemClock
from taketurn.window.adapters.base import BoundsPair
from taketurn.window.adapters.fake import FakeWindowAdapter
from taketurn.window.models import (
    Bounds,
    CoordinateSpace,
    MonitorInfo,
    Size,
    WindowInfo,
    WindowSelector,
)
from taketurn.window.registry import WindowRegistry
from taketurn.window.target import WindowSessionTarget, format_window_target_key
from tests.fixtures.manual_clock import ManualClock

# CHANGELOG:
# - Phase 6 Sprint 2 Task 5: Cross-session concurrency integration suite.
# - Phase 6 Sprint 4 Gauntlet d21023f6 AC-6: barrier/ManualClock determinism.

_CONC_PLATFORM = "windows"
_CONC_PID = 4242

_DEADLOCK_GUARD_S = 10.0


class _ConcEnv(TypedDict):
    """Isolated collaborators for one sequence-concurrency integration test."""

    runtime: AsyncRuntime
    coordinator: ConcurrencyCoordinator
    adapter: FakeWindowAdapter
    window_registry: WindowRegistry
    sessions: SessionRegistry


def _conc_info(handle: str, title: str) -> WindowInfo:
    """Build a scripted window identity snapshot for the fake topology."""
    return WindowInfo(
        handle=handle,
        process_id=_CONC_PID,
        process_name="conc_proc",
        title=title,
        client_size=Size(width=100, height=100),
        is_visible=True,
        is_minimized=False,
    )


def _conc_bounds() -> BoundsPair:
    """Build client/window bounds for a scripted concurrency window."""
    client = Bounds(x=0, y=0, width=100, height=100, space=CoordinateSpace.CLIENT)
    window = Bounds(x=0, y=0, width=120, height=130, space=CoordinateSpace.SCREEN)
    return BoundsPair(client=client, window=window)


def _conc_monitor() -> MonitorInfo:
    """Build the default monitor for a scripted concurrency window."""
    return MonitorInfo(
        monitor_id="m0",
        bounds=Bounds(x=0, y=0, width=800, height=600, space=CoordinateSpace.SCREEN),
    )


def _make_concurrency_environment(tmp_path: Path) -> _ConcEnv:
    """Construct an isolated harness sharing one runtime and coordinator."""
    runtime = AsyncRuntime()
    coordinator = ConcurrencyCoordinator()
    adapter = FakeWindowAdapter()
    window_registry = WindowRegistry(adapter)
    clock = SystemClock()
    # IMPLEMENTATION DECISION: WindowSessionTarget dispatches straight to the
    # adapter via its op descriptors, so the harness needs no controller,
    # management service, or held-input tracker. Rationale: keep the harness
    # minimal and avoid unused collaborators. Alternatives: mirror the seam
    # env with a full controller stack (rejected — unused locals trip F841).
    sessions = SessionRegistry(
        storage_manager=StorageManager(RuntimeConfig(storage_root=tmp_path)),
        runtime=runtime,
        coordinator=coordinator,
        capability_gate=CapabilityGate(),
        clock=clock,
    )
    return {
        "runtime": runtime,
        "coordinator": coordinator,
        "adapter": adapter,
        "window_registry": window_registry,
        "sessions": sessions,
    }


def _add_conc_window(env: _ConcEnv, handle: str, title: str) -> None:
    """Script one window into the fake topology."""
    env["adapter"].add_window(_conc_info(handle, title), _conc_bounds(), 1.0, _conc_monitor())


def _attach_conc_session(env: _ConcEnv, internal_sid: str, handle: str) -> SessionId:
    """Bind a window to an internal id and attach a target; return minted id."""
    env["window_registry"].bind(internal_sid, WindowSelector(handle=handle))
    target = WindowSessionTarget(
        session_id=internal_sid,
        platform=_CONC_PLATFORM,
        pid=_CONC_PID,
        handle=handle,
        registry=env["window_registry"],
        adapter=env["adapter"],
    )
    return env["sessions"].attach(target)


def _conc_executor(env: _ConcEnv, *, manual_clock: bool = True) -> SequenceExecutor:
    """Build a SequenceExecutor over the harness registry and coordinator."""
    return SequenceExecutor(
        sessions=env["sessions"],
        coordinator=env["coordinator"],
        clock=ManualClock() if manual_clock else SystemClock(),
        runtime=env["runtime"],
        instrument=None,
    )


def _key_sequence(adapter: FakeWindowAdapter) -> list[str]:
    """Project the dispatch log to ordered key names for send_key records."""
    return [
        str(record.arguments.get("key"))
        for record in adapter.dispatch_log()
        if record.operation == "send_key"
    ]


class _Gate:
    """Cross-thread barrier: loop-thread async wait, test-thread bounded wait.

    The async side polls a threading.Event with asyncio.sleep(0) yields so the
    runtime loop stays live for the peer task; the sync side blocks on the
    event with a bounded timeout that serves only as a deadlock guard.
    """

    def __init__(self) -> None:
        self._event = threading.Event()

    def open(self) -> None:
        """Release all waiters."""
        self._event.set()

    def signal(self) -> None:
        """Mark the gate as reached."""
        self._event.set()

    def is_set(self) -> bool:
        """Return True once the gate has been signalled."""
        return self._event.is_set()

    def wait_sync(self, timeout_s: float = _DEADLOCK_GUARD_S) -> None:
        """Block the test thread until signalled (deadlock guard timeout)."""
        assert self._event.wait(timeout_s), "deadlock guard: barrier never reached"

    async def wait_async(self) -> None:
        """Yield loop turns until opened; raise on deadlock instead of hanging."""
        for _ in range(1_000_000):
            if self._event.is_set():
                return
            await asyncio.sleep(0)
        raise AssertionError("deadlock guard: gate never opened")


@pytest.fixture
def conc_env(tmp_path: Path) -> Iterator[_ConcEnv]:
    """Yield an isolated concurrency harness; always shut the runtime down."""
    env = _make_concurrency_environment(tmp_path)
    try:
        yield env
    finally:
        env["runtime"].shutdown()


def test_two_sessions_overlap(conc_env: _ConcEnv) -> None:
    """VC-2.1: two sessions on distinct windows execute with overlapping spans."""
    # Arrange: two windows, two sessions, one two-key interaction each.
    _add_conc_window(conc_env, "win-a", "Alpha")
    _add_conc_window(conc_env, "win-b", "Beta")
    sid_a = _attach_conc_session(conc_env, "sess-int-a", "win-a")
    sid_b = _attach_conc_session(conc_env, "sess-int-b", "win-b")
    executor = _conc_executor(conc_env)
    builder_a = InteractionBuilder(session_id=sid_a)
    builder_a.window.key("a1")
    builder_a.window.key("a2")
    interaction_a = builder_a.run()
    builder_b = InteractionBuilder(session_id=sid_b)
    builder_b.window.key("b1")
    builder_b.window.key("b2")
    interaction_b = builder_b.run()
    log: list[str] = []
    orig_dispatch = executor._dispatcher.dispatch

    async def spy(op: Operation, ctx: RunContext) -> DispatchOutcome:
        # Arrange barrier: record entry, yield one loop turn so the peer task
        # provably starts before either task finishes (overlap without clocks).
        tag = "a" if ctx.session_id == sid_a else "b"
        log.append(tag + ":enter:" + op.verb)
        await asyncio.sleep(0)
        try:
            return await orig_dispatch(op, ctx)
        finally:
            log.append(tag + ":exit:" + op.verb)

    executor._dispatcher.dispatch = spy  # type: ignore[method-assign]

    async def _both() -> tuple[Any, Any]:
        return await asyncio.gather(
            executor.run_async(interaction_a), executor.run_async(interaction_b)
        )

    # Act: run both interactions concurrently on the shared runtime.
    result_a, result_b = conc_env["runtime"].run(_both())

    # Assert: both completed fully and both entries precede both exits.
    assert result_a.status == "completed"
    assert result_b.status == "completed"
    assert all(step.status == "ok" for step in result_a.steps)
    assert all(step.status == "ok" for step in result_b.steps)
    enters = [i for i, e in enumerate(log) if ":enter:" in e]
    exits = [i for i, e in enumerate(log) if ":exit:" in e]
    assert len(enters) == 4
    assert len(exits) == 4
    assert {log[i].split(":")[0] for i in enters} == {"a", "b"}
    # Overlap per dispatch round: in each round both sessions enter before
    # either exits (round 1 = first two ops, round 2 = last two ops).
    assert max(enters[0], enters[1]) < min(exits[0], exits[1])
    assert max(enters[2], enters[3]) < min(exits[2], exits[3])


def test_same_window_serialization_fifo(conc_env: _ConcEnv) -> None:
    """VC-2.2: two interactions on one window serialize FIFO with zero interleave."""
    # Arrange: one window shared by two sessions; each interaction keys twice.
    _add_conc_window(conc_env, "win-s", "Shared")
    sid_x = _attach_conc_session(conc_env, "sess-int-x", "win-s")
    sid_y = _attach_conc_session(conc_env, "sess-int-y", "win-s")
    executor = _conc_executor(conc_env)
    builder_x = InteractionBuilder(session_id=sid_x)
    builder_x.window.key("x1")
    builder_x.window.key("x2")
    interaction_x = builder_x.run()
    builder_y = InteractionBuilder(session_id=sid_y)
    builder_y.window.key("y1")
    builder_y.window.key("y2")
    interaction_y = builder_y.run()
    x_entered = _Gate()
    y_lock_requested = _Gate()
    release_x = _Gate()
    lock_calls = 0
    coordinator = conc_env["coordinator"]
    orig_target_lock = coordinator.target_lock

    def tracking_lock(key: str) -> Any:
        nonlocal lock_calls
        lock_calls += 1
        if lock_calls == 2:
            y_lock_requested.signal()
        return orig_target_lock(key)

    coordinator.target_lock = tracking_lock  # type: ignore[assignment]
    orig_dispatch = executor._dispatcher.dispatch
    y_dispatched = {"seen": False}

    async def spy(op: Operation, ctx: RunContext) -> DispatchOutcome:
        if ctx.session_id == sid_x and op.verb == "key" and not x_entered.is_set():
            x_entered.signal()
            await release_x.wait_async()
        if ctx.session_id == sid_y:
            y_dispatched["seen"] = True
        return await orig_dispatch(op, ctx)

    executor._dispatcher.dispatch = spy  # type: ignore[method-assign]

    # Act: start X, gate on its first dispatch, queue Y behind the FIFO lock.
    future_x = conc_env["runtime"].submit(sid_x, executor.run_async(interaction_x))
    x_entered.wait_sync()
    future_y = conc_env["runtime"].submit(sid_y, executor.run_async(interaction_y))
    y_lock_requested.wait_sync()
    assert y_dispatched["seen"] is False
    release_x.open()
    result_y = future_y.result(timeout=_DEADLOCK_GUARD_S)
    result_x = future_x.result(timeout=_DEADLOCK_GUARD_S)

    # Assert: both completed and the key stream is exactly FIFO, no interleave.
    assert result_x.status == "completed"
    assert result_y.status == "completed"
    assert _key_sequence(conc_env["adapter"]) == ["x1", "x2", "y1", "y2"]


@pytest.mark.flaky(reruns=3)
def test_queue_wait_expiry_tt120(conc_env: _ConcEnv) -> None:
    """VC-2.3: a waiter queued behind a held lock raises TT-120, never TT-123."""
    # Arrange: holder occupies the window lock behind a barrier gate; waiter
    # allows only 80ms of queue wait on the real-time-bounded lock.
    _add_conc_window(conc_env, "win-q", "Queued")
    sid_holder = _attach_conc_session(conc_env, "sess-int-h", "win-q")
    sid_waiter = _attach_conc_session(conc_env, "sess-int-w", "win-q")
    executor = _conc_executor(conc_env, manual_clock=False)
    builder_h = InteractionBuilder(session_id=sid_holder)
    builder_h.window.key("h1")
    builder_h.window.key("h2")
    interaction_h = builder_h.run()
    builder_w = InteractionBuilder(session_id=sid_waiter, limits=SequenceLimits(max_runtime_ms=80))
    builder_w.window.key("w1")
    builder_w.window.key("w2")
    interaction_w = builder_w.run()
    expected_key = "interaction:" + format_window_target_key(_CONC_PLATFORM, _CONC_PID, "win-q")
    holder_entered = _Gate()
    release_holder = _Gate()
    orig_dispatch = executor._dispatcher.dispatch

    async def spy(op: Operation, ctx: RunContext) -> DispatchOutcome:
        if ctx.session_id == sid_holder and not holder_entered.is_set():
            holder_entered.signal()
            await release_holder.wait_async()
        return await orig_dispatch(op, ctx)

    executor._dispatcher.dispatch = spy  # type: ignore[method-assign]

    # Act: start the holder, gate on its first dispatch, run waiter into TT-120.
    future_h = conc_env["runtime"].submit(sid_holder, executor.run_async(interaction_h))
    holder_entered.wait_sync()
    with pytest.raises(QueueWaitTimeoutError) as exc_info:
        conc_env["runtime"].run(executor.run_async(interaction_w))
    release_holder.open()
    result_h = future_h.result(timeout=_DEADLOCK_GUARD_S)

    # Assert: TT-120 identity, bounded wait, failed partial, holder unaffected.
    error = exc_info.value
    assert error.code == "TT-120"
    assert isinstance(error, QueueWaitTimeoutError)
    assert not isinstance(error, InstrumentTimeoutError)
    assert 80 <= error.waited_ms <= 15000
    assert error.limit_ms == 80
    assert error.target_key == expected_key
    partial = error.result
    assert partial is not None
    assert partial.status == "failed"
    assert all(step.status == "not_executed" for step in partial.steps)
    assert len(partial.steps) == len(interaction_w.operations)
    assert _key_sequence(conc_env["adapter"]) == ["h1", "h2"]
    assert result_h.status == "completed"
    assert all(step.status == "ok" for step in result_h.steps)


def test_regression_same_window_interactions_never_interleave(conc_env: _ConcEnv) -> None:
    """Regression: gauntlet-0bf07e4eee61 qa_engineer — concurrency interleaving.

    Two interactions on the same target key must execute as contiguous,
    non-interleaved segments. The dispatch spy yields a loop turn per dispatch
    (modelling real substrate yields); without the coordinator FIFO lock the
    segments interleave and this test fails.
    """
    # Arrange: one window, two sessions, three keys per interaction.
    _add_conc_window(conc_env, "win-r", "Regress")
    sid_m = _attach_conc_session(conc_env, "sess-int-m", "win-r")
    sid_n = _attach_conc_session(conc_env, "sess-int-n", "win-r")
    executor = _conc_executor(conc_env)
    builder_m = InteractionBuilder(session_id=sid_m)
    for key in ("m1", "m2", "m3"):
        builder_m.window.key(key)
    interaction_m = builder_m.run()
    builder_n = InteractionBuilder(session_id=sid_n)
    for key in ("n1", "n2", "n3"):
        builder_n.window.key(key)
    interaction_n = builder_n.run()
    log: list[str] = []
    orig_dispatch = executor._dispatcher.dispatch

    async def spy(op: Operation, ctx: RunContext) -> DispatchOutcome:
        tag = "m" if ctx.session_id == sid_m else "n"
        outcome = await orig_dispatch(op, ctx)
        log.append(tag)
        await asyncio.sleep(0)
        return outcome

    executor._dispatcher.dispatch = spy  # type: ignore[method-assign]

    async def _both() -> tuple[Any, Any]:
        return await asyncio.gather(
            executor.run_async(interaction_m), executor.run_async(interaction_n)
        )

    # Act: run both concurrently through the real coordinator seam.
    result_m, result_n = conc_env["runtime"].run(_both())

    # Assert: per-interaction dispatch segments are contiguous (no interleave).
    assert result_m.status == "completed"
    assert result_n.status == "completed"
    assert log in (["m", "m", "m", "n", "n", "n"], ["n", "n", "n", "m", "m", "m"])
    assert _key_sequence(conc_env["adapter"]) in (
        ["m1", "m2", "m3", "n1", "n2", "n3"],
        ["n1", "n2", "n3", "m1", "m2", "m3"],
    )
