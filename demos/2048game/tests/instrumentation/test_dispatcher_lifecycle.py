"""Phase 2 Sprint 2 Task 9 -- shutdown lifecycle."""

from __future__ import annotations

import threading

from src.instrumentation.core.errors import ErrorCode
from src.instrumentation.dispatcher import MainThreadDispatcher
from src.instrumentation.dispatcher.constants import DEFAULT_TIMEOUT_S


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
        """Record the budget, then block on the real event."""
        self._factory.wait_calls += 1
        self._factory.budgets.append(timeout)
        return self._inner.wait(timeout)

    def set(self):
        """Signal the inner event."""
        self._inner.set()


def test_shutdown_releases_waiters():
    # Arrange
    core = FakeCore()
    factory = RecordingEventFactory(signal=True)
    dispatcher = MainThreadDispatcher(
        core,
        owner_thread_id=threading.get_ident(),
        event_factory=factory.make,
        game_over_source=lambda: False,
    )
    worker_outcomes = []
    entered = threading.Event()

    def _worker():
        entered.set()
        worker_outcomes.append(dispatcher.submit("get_state"))

    worker = threading.Thread(target=_worker, daemon=True)
    worker.start()
    # Act (wait until the worker is blocked inside submit, then shut down)
    for _ in range(200):
        if dispatcher._queue.qsize() > 0:
            break
        entered.wait(0.001)
    if dispatcher._queue.qsize() == 0:
        raise AssertionError(
            "worker did not queue an item within the 200-iteration ceiling"
        )
    wait_calls_before_shutdown = factory.wait_calls
    dispatcher.shutdown()
    # Assert (the blocked worker was released, AC-7)
    worker.join(timeout=1.0)
    assert not worker.is_alive(), "worker still blocked after bounded join"
    assert 1.0 < DEFAULT_TIMEOUT_S
    assert len(worker_outcomes) == 1
    assert worker_outcomes[0]["ok"] is False
    assert worker_outcomes[0]["error"]["code"] == ErrorCode.SHUTTING_DOWN.name
    assert worker_outcomes[0]["error"]["jsonrpc_code"] == -32005
    assert worker_outcomes[0]["error"]["jsonrpc_code"] == ErrorCode.SHUTTING_DOWN.value
    assert factory.wait_calls == wait_calls_before_shutdown
    # Assert (post-shutdown submit refuses without waiting, AC-6)
    refused = dispatcher.submit("get_state")
    assert refused["ok"] is False
    assert refused["error"]["code"] == ErrorCode.SHUTTING_DOWN.name
    assert factory.wait_calls == wait_calls_before_shutdown
    assert core.call_count() == 0
    # Assert (idempotency, AC-8)
    dispatcher.shutdown()
    dispatcher.shutdown()
    assert factory.wait_calls == wait_calls_before_shutdown
    assert core.call_count() == 0
    assert dispatcher._queue.qsize() == 0
