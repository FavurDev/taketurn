"""Cross-session concurrency and same-window serialization integration tests.

Phase 6 Sprint 2 Task 5 — proves VC-2.1 (two sessions on distinct windows
overlap), VC-2.2 (two interactions on the same window serialize FIFO with zero
interleaving), and VC-2.3 (queue-wait expiry raises TT-120) on the real
ConcurrencyCoordinator and AsyncRuntime with FakeWindowAdapter-backed sessions.

Headless: all dispatch flows through FakeWindowAdapter; no GUI, no subprocesses.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Iterator
from pathlib import Path
from typing import TypedDict

import pytest

from taketurn.artifacts import StorageManager
from taketurn.capabilities import CapabilityGate
from taketurn.concurrency import ConcurrencyCoordinator
from taketurn.config import RuntimeConfig
from taketurn.errors import InstrumentTimeoutError, QueueWaitTimeoutError
from taketurn.models import SessionId
from taketurn.runtime import AsyncRuntime
from taketurn.sequence.builder import InteractionBuilder
from taketurn.sequence.executor import SequenceExecutor
from taketurn.sequence.model import SequenceLimits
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

# CHANGELOG:
# - Phase 6 Sprint 2 Task 5: Cross-session concurrency integration suite.

_CONC_PLATFORM = "windows"
_CONC_PID = 4242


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


def _conc_executor(env: _ConcEnv) -> SequenceExecutor:
    """Build a SequenceExecutor over the harness registry and coordinator."""
    return SequenceExecutor(
        sessions=env["sessions"],
        coordinator=env["coordinator"],
        clock=SystemClock(),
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


def _wait_for_keys(adapter: FakeWindowAdapter, count: int, timeout_s: float = 10.0) -> None:
    """Poll the dispatch log until at least count keys landed (no fixed sleep)."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if len(_key_sequence(adapter)) >= count:
            return
        time.sleep(0.005)
    raise AssertionError(f"Timed out waiting for {count} dispatched keys")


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
    # Arrange: two windows, two sessions, one key-wait-key interaction each.
    _add_conc_window(conc_env, "win-a", "Alpha")
    _add_conc_window(conc_env, "win-b", "Beta")
    sid_a = _attach_conc_session(conc_env, "sess-int-a", "win-a")
    sid_b = _attach_conc_session(conc_env, "sess-int-b", "win-b")
    executor = _conc_executor(conc_env)
    builder_a = InteractionBuilder(session_id=sid_a)
    builder_a.window.key("a1")
    builder_a.wait(200)
    builder_a.window.key("a2")
    interaction_a = builder_a.run()
    builder_b = InteractionBuilder(session_id=sid_b)
    builder_b.window.key("b1")
    builder_b.wait(200)
    builder_b.window.key("b2")
    interaction_b = builder_b.run()
    spans: dict[str, tuple[float, float]] = {}

    async def _timed(name: str, interaction: object) -> object:
        start = time.monotonic()
        try:
            return await executor.run_async(interaction)  # type: ignore[arg-type]
        finally:
            spans[name] = (start, time.monotonic())

    async def _both() -> tuple[object, object]:
        return await asyncio.gather(_timed("a", interaction_a), _timed("b", interaction_b))

    # Act: run both interactions concurrently on the shared runtime.
    result_a, result_b = conc_env["runtime"].run(_both())

    # Assert: both completed fully and their wall-clock spans overlapped.
    assert result_a.status == "completed"  # type: ignore[union-attr]
    assert result_b.status == "completed"  # type: ignore[union-attr]
    assert all(step.status == "ok" for step in result_a.steps)  # type: ignore[union-attr]
    assert all(step.status == "ok" for step in result_b.steps)  # type: ignore[union-attr]
    span_a, span_b = spans["a"], spans["b"]
    assert span_a[0] < span_b[1] and span_b[0] < span_a[1]


def test_same_window_serialization_fifo(conc_env: _ConcEnv) -> None:
    """VC-2.2: two interactions on one window serialize FIFO with zero interleave."""
    # Arrange: one window shared by two sessions; each interaction keys twice.
    _add_conc_window(conc_env, "win-s", "Shared")
    sid_x = _attach_conc_session(conc_env, "sess-int-x", "win-s")
    sid_y = _attach_conc_session(conc_env, "sess-int-y", "win-s")
    executor = _conc_executor(conc_env)
    builder_x = InteractionBuilder(session_id=sid_x)
    builder_x.window.key("x1")
    builder_x.wait(120)
    builder_x.window.key("x2")
    interaction_x = builder_x.run()
    builder_y = InteractionBuilder(session_id=sid_y)
    builder_y.window.key("y1")
    builder_y.wait(120)
    builder_y.window.key("y2")
    interaction_y = builder_y.run()

    # Act: start X, wait for its first key to land, then run Y behind the lock.
    future_x = conc_env["runtime"].submit(sid_x, executor.run_async(interaction_x))
    _wait_for_keys(conc_env["adapter"], 1)
    result_y = conc_env["runtime"].run(executor.run_async(interaction_y))
    result_x = future_x.result(timeout=10.0)

    # Assert: both completed and the key stream is exactly FIFO, no interleave.
    assert result_x.status == "completed"
    assert result_y.status == "completed"
    assert _key_sequence(conc_env["adapter"]) == ["x1", "x2", "y1", "y2"]


def test_queue_wait_expiry_tt120(conc_env: _ConcEnv) -> None:
    """VC-2.3: a waiter queued behind a held lock raises TT-120, never TT-123."""
    # Arrange: holder occupies the window lock ~250ms; waiter allows only 80ms.
    _add_conc_window(conc_env, "win-q", "Queued")
    sid_holder = _attach_conc_session(conc_env, "sess-int-h", "win-q")
    sid_waiter = _attach_conc_session(conc_env, "sess-int-w", "win-q")
    executor = _conc_executor(conc_env)
    builder_h = InteractionBuilder(session_id=sid_holder)
    builder_h.window.key("h1")
    builder_h.wait(250)
    builder_h.window.key("h2")
    interaction_h = builder_h.run()
    builder_w = InteractionBuilder(session_id=sid_waiter, limits=SequenceLimits(max_runtime_ms=80))
    builder_w.window.key("w1")
    builder_w.window.key("w2")
    interaction_w = builder_w.run()
    expected_key = "interaction:" + format_window_target_key(_CONC_PLATFORM, _CONC_PID, "win-q")

    # Act: start the holder, gate on its first key, then run the waiter into TT-120.
    future_h = conc_env["runtime"].submit(sid_holder, executor.run_async(interaction_h))
    _wait_for_keys(conc_env["adapter"], 1)
    with pytest.raises(QueueWaitTimeoutError) as exc_info:
        conc_env["runtime"].run(executor.run_async(interaction_w))
    result_h = future_h.result(timeout=10.0)

    # Assert: TT-120 identity, bounded wait, failed partial, holder unaffected.
    error = exc_info.value
    assert error.code == "TT-120"
    assert isinstance(error, QueueWaitTimeoutError)
    assert not isinstance(error, InstrumentTimeoutError)
    assert 80 <= error.waited_ms <= 180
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
