"""Phase 2 Sprint 2 Task 9 -- idle frame budget."""

from __future__ import annotations

import queue
import statistics
import threading
import time

from src.instrumentation.dispatcher import MainThreadDispatcher
from src.instrumentation.dispatcher.constants import IDLE_BUDGET_NS, IDLE_SAMPLE_FRAMES


class FakeCore:
    """Fake core recording calls and returning canned payloads."""

    def __init__(self):
        """Store an empty call log."""
        self.calls = []

    def call(self, name, params=None):
        """Record the call and return a canned payload."""
        self.calls.append({"kind": "call", "name": name, "params": params})
        return {"ok_payload": name}

    def read_resource(self, name):
        """Record the resource read and return a canned payload."""
        self.calls.append({"kind": "resource", "name": name})
        return {"uri": name}

    def call_count(self):
        """Return the number of recorded calls."""
        return len(self.calls)


class SpyQueue:
    """Queue wrapper recording every attribute name accessed."""

    def __init__(self, delegate=None):
        """Wrap a real SimpleQueue and start the access log."""
        self._delegate = delegate if delegate is not None else queue.SimpleQueue()
        self.accessed = []

    def get_nowait(self):
        """Record get_nowait and delegate, propagating queue.Empty."""
        self.accessed.append("get_nowait")
        return self._delegate.get_nowait()

    def put(self, item):
        """Record put and delegate."""
        self.accessed.append("put")
        self._delegate.put(item)

    def qsize(self):
        """Record qsize and delegate."""
        self.accessed.append("qsize")
        return self._delegate.qsize()

    def __getattr__(self, name):
        """Record any other attribute access and delegate."""
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)
        self.accessed.append(name)
        return getattr(self.__dict__["_delegate"], name)


def test_idle_frame_under_1ms():
    # Arrange
    core = FakeCore()
    dispatcher = MainThreadDispatcher(
        core,
        owner_thread_id=threading.get_ident(),
        game_over_source=lambda: False,
    )
    spy = SpyQueue(queue.SimpleQueue())
    dispatcher._queue = spy
    samples_ns = []
    # Act
    for _ in range(IDLE_SAMPLE_FRAMES):
        start_ns = time.perf_counter_ns()
        executed = dispatcher.service_frame()
        elapsed_ns = time.perf_counter_ns() - start_ns
        assert executed == 0
        samples_ns.append(elapsed_ns)
    # Assert (per-frame budget, AC-9)
    assert len(samples_ns) == IDLE_SAMPLE_FRAMES == 600
    worst_ns = max(samples_ns)
    mean_ns = statistics.fmean(samples_ns)
    ordered = sorted(samples_ns)
    p95_ns = ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))]
    assert worst_ns < IDLE_BUDGET_NS, (
        f"idle frame over budget: worst={worst_ns}ns mean={mean_ns:.1f}ns "
        f"p95={p95_ns}ns budget={IDLE_BUDGET_NS}ns"
    )
    # Assert (non-blocking drain only, AC-10)
    allowed = {"get_nowait", "qsize", "put", "_delegate"}
    assert set(spy.accessed) <= allowed, f"unexpected queue access: {sorted(set(spy.accessed))}"
    assert "get_nowait" in spy.accessed
    assert "get" not in spy.accessed
    assert core.call_count() == 0
