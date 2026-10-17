"""Phase 2 Sprint 2 Task 9 -- timeout abandonment and frame cap."""

from __future__ import annotations

import threading

from src.instrumentation.core.errors import ErrorCode
from src.instrumentation.dispatcher import MainThreadDispatcher
from src.instrumentation.dispatcher.constants import (
    DEFAULT_TIMEOUT_S,
    MAX_ITEMS_PER_FRAME,
    TIMEOUT_TT_CODE,
)
from src.instrumentation.dispatcher.dispatcher import WorkItem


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


class RecordingEventFactory:
    """Event factory recording wait budgets with a controllable signal."""

    def __init__(self, signal=True):
        """Initialise counters and the signal flag."""
        self.wait_calls = 0
        self.budgets = []
        self.signal = signal

    def make(self):
        """Build a recording event bound to this factory."""
        return RecordingEvent(self)


class RecordingEvent:
    """Recording event delegating to a real event when signalled."""

    def __init__(self, factory):
        """Bind to the owning factory with a fresh real event."""
        self._factory = factory
        self._inner = threading.Event()

    def wait(self, timeout=None):
        """Record the budget; block on the real event or return False."""
        self._factory.wait_calls += 1
        self._factory.budgets.append(timeout)
        if not self._factory.signal:
            return False
        return self._inner.wait(timeout)

    def set(self):
        """Signal the inner event."""
        self._inner.set()


def test_timeout_abandons_item():
    # Arrange
    core = FakeCore()
    factory = RecordingEventFactory(signal=False)
    dispatcher = MainThreadDispatcher(
        core,
        owner_thread_id=threading.get_ident(),
        event_factory=factory.make,
        default_timeout_s=DEFAULT_TIMEOUT_S,
        game_over_source=lambda: False,
    )
    outcomes = []

    def _worker():
        outcomes.append(dispatcher.submit("get_state", timeout_s=0.25))

    # Act
    worker = threading.Thread(target=_worker, daemon=True)
    worker.start()
    worker.join(timeout=5.0)
    assert not worker.is_alive(), "worker still blocked after bounded join"
    # Assert (outcome shape, AC-2)
    assert len(outcomes) == 1
    assert outcomes[0]["ok"] is False
    assert outcomes[0]["error"]["code"] == ErrorCode.TIMEOUT.name
    assert outcomes[0]["error"]["jsonrpc_code"] == ErrorCode.TIMEOUT.value == -32001
    assert outcomes[0]["error"]["tt_code"] == TIMEOUT_TT_CODE == "TT-131"
    # Assert (per-call budget propagation, AC-4)
    assert factory.wait_calls == 1
    assert factory.budgets == [0.25]
    assert factory.budgets[0] != DEFAULT_TIMEOUT_S
    # Assert (abandonment means zero core calls, AC-3)
    calls_before = core.call_count()
    assert calls_before == 0
    executed = dispatcher.service_frame()
    assert executed == 0
    assert core.call_count() == calls_before
    assert core.calls == []
    assert dispatcher._queue.qsize() == 0


def test_frame_cap_32():
    # Arrange
    core = FakeCore()
    factory = RecordingEventFactory(signal=True)
    dispatcher = MainThreadDispatcher(
        core,
        owner_thread_id=threading.get_ident(),
        event_factory=factory.make,
        game_over_source=lambda: False,
    )
    total_items = 40
    for index in range(total_items):
        item = WorkItem(
            name="get_state",
            params={"index": index},
            event=dispatcher._event_factory(),
        )
        dispatcher._queue.put(item)
    assert dispatcher._queue.qsize() == total_items
    # Act
    first_executed = dispatcher.service_frame()
    second_executed = dispatcher.service_frame()
    # Assert
    assert first_executed == MAX_ITEMS_PER_FRAME == 32
    assert second_executed == total_items - MAX_ITEMS_PER_FRAME == 8
    assert core.call_count() == total_items
    assert dispatcher._queue.qsize() == 0
    assert dispatcher.frame == 2
