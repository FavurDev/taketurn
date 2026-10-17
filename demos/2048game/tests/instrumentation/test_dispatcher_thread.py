"""Phase 2 Sprint 2 Task 9 -- dispatcher cross-thread marshalling."""

from __future__ import annotations

import pathlib
import threading

import pytest
from src.instrumentation.dispatcher import MainThreadDispatcher


class ThreadRecordingCore:
    """Spy core recording handler thread idents and calls."""

    def __init__(self):
        """Store empty ident and call logs."""
        self.calls = []
        self.idents = []

    def call(self, name, params=None):
        """Record the handler ident and return a canned payload."""
        self.idents.append(threading.get_ident())
        self.calls.append({"name": name, "params": params})
        return {"ok_payload": name}

    def read_resource(self, name):
        """Record the handler ident and return a canned payload."""
        self.idents.append(threading.get_ident())
        return {"uri": name}


class RecordingEventFactory:
    """Event factory recording wait budgets; wait blocks on a real event."""

    def __init__(self, signal=True):
        """Initialise counters and the signal flag."""
        self.wait_calls = 0
        self.budgets = []
        self.signal = signal

    def make(self):
        """Build a recording event bound to this factory."""
        return RecordingEvent(self)


class RecordingEvent:
    """Recording event delegating to a real threading.Event when signalled."""

    def __init__(self, factory):
        """Bind to the owning factory with a fresh real event."""
        self._factory = factory
        self._inner = threading.Event()
        self._set_called = False

    def wait(self, timeout=None):
        """Record the budget; block on the real event or return False."""
        self._factory.wait_calls += 1
        self._factory.budgets.append(timeout)
        if not self._factory.signal:
            return False
        return self._inner.wait(timeout)

    def set(self):
        """Record set and signal the inner event."""
        self._set_called = True
        self._inner.set()


def test_worker_submit_runs_on_main_thread():
    # Arrange
    core = ThreadRecordingCore()
    main_ident = threading.get_ident()
    factory = RecordingEventFactory(signal=True)
    dispatcher = MainThreadDispatcher(
        core,
        owner_thread_id=main_ident,
        event_factory=factory.make,
        game_over_source=lambda: False,
    )
    worker_outcomes = []
    submitted = threading.Event()

    def _worker():
        outcome = dispatcher.submit("get_state")
        worker_outcomes.append(outcome)
        submitted.set()

    worker = threading.Thread(target=_worker, daemon=True)
    worker.start()
    # Act
    for _ in range(200):
        if dispatcher._queue.qsize() > 0:
            break
        submitted.wait(0.001)
    else:
        if dispatcher._queue.qsize() == 0:
            pytest.fail("worker did not queue an item within the 200-iteration ceiling")
    executed = dispatcher.service_frame()
    # Assert
    assert executed == 1
    assert len(core.idents) == 1
    assert core.idents[0] == main_ident
    assert core.idents[0] != worker.ident
    assert submitted.wait(5.0), "worker did not report its outcome within 5.0s"
    assert len(worker_outcomes) == 1
    assert worker_outcomes[0]["ok"] is True
    worker.join(timeout=5.0)
    assert not worker.is_alive(), "worker still blocked after bounded join"
    assert dispatcher._queue.qsize() == 0


def test_no_sleep_and_bounded_joins():
    # Arrange
    here = pathlib.Path(__file__).resolve().parent
    names = [
        "test_dispatcher_thread.py",
        "test_dispatcher_timeout.py",
        "test_dispatcher_lifecycle.py",
        "test_dispatcher_idle.py",
    ]
    paths = [here / n for n in names]
    # Act
    sources = [p.read_text(encoding="utf-8") for p in paths]
    # Assert
    forbidden = "time" + "." + "sle" + "ep"
    join_token = "." + "join("
    allowed_roots = {
        "__future__",
        "pathlib",
        "threading",
        "pytest",
        "queue",
        "time",
        "statistics",
        "ast",
        "src",
    }
    for source in sources:
        assert forbidden not in source
        for line in source.splitlines():
            if join_token in line:
                assert "timeout" in line, f"unbounded join: {line.strip()}"
    import ast as _ast

    for source in sources:
        tree = _ast.parse(source)
        for node in _ast.walk(tree):
            if isinstance(node, _ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] in allowed_roots, alias.name
            elif isinstance(node, _ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] in allowed_roots, node.module
