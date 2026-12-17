"""Phase 3 Sprint 1 Task 1 debt reconciliation pins. Headless, stdlib + pytest only."""

from __future__ import annotations

import threading

import pytest

from src.instrumentation.core.errors import CoreError, ErrorCode
from src.instrumentation.core.tools import CoreTools
from src.instrumentation.dispatcher import dispatcher as disp_mod
from src.instrumentation.dispatcher.dispatcher import MainThreadDispatcher


class FakeCore:
    """Fake core returning canned payloads."""

    def __init__(self):
        """Store an empty call log."""
        self.calls = []

    def call(self, name, params=None):
        """Record the call and return a canned payload."""
        self.calls.append({"name": name, "params": params})
        return {"ok_payload": name}

    def read_resource(self, name):
        """Record the resource read."""
        self.calls.append({"kind": "resource", "name": name})
        return {"uri": name}

    def refused_on_game_over_names(self):
        """Return the refused set for the fail-closed tests."""
        return frozenset({"reset"})


def _make(owner=None, **kw):
    core = kw.pop("core", None) or FakeCore()
    kw.setdefault("game_over_source", lambda: False)
    if owner is not None:
        kw["owner_thread_id"] = owner
    return core, MainThreadDispatcher(core, **kw)


def test_raising_game_over_probe_refuses_reset_with_internal_and_one_log_line(monkeypatch):
    # Arrange
    core, disp = _make(owner=threading.get_ident())
    log_calls = []

    def recorder(stream, message):
        log_calls.append((stream, message))

    monkeypatch.setattr(disp_mod._log, "emit_line", recorder)

    def raising_source():
        raise RuntimeError("probe boom")

    _, disp = _make(owner=threading.get_ident(), core=core, game_over_source=raising_source)
    # Act
    outcome = disp.submit("reset", {"seed": 1})
    # Assert
    assert outcome["ok"] is False
    assert outcome["error"]["code"] == ErrorCode.INTERNAL.name
    assert outcome["error"]["message"] == "reset: RuntimeError"
    assert core.calls == []
    assert len(log_calls) == 1
    assert "reset" in log_calls[0][1]
    assert "RuntimeError" in log_calls[0][1]
    assert "probe boom" not in log_calls[0][1]


def test_raising_game_over_probe_leaves_read_tool_unaffected(monkeypatch):
    # Arrange
    core, _ = _make(owner=threading.get_ident())
    log_calls = []

    def recorder(stream, message):
        log_calls.append((stream, message))

    monkeypatch.setattr(disp_mod._log, "emit_line", recorder)

    def raising_source():
        raise RuntimeError("probe boom")

    _, disp = _make(owner=threading.get_ident(), core=core, game_over_source=raising_source)
    # Act
    outcome = disp.submit("get_state")
    # Assert
    assert outcome["ok"] is True
    assert outcome["result"] == {"ok_payload": "get_state"}
    assert len(core.calls) == 1
    assert log_calls == []


def test_default_source_propagates_core_game_over_exception_to_fail_closed_path(monkeypatch):
    # Arrange
    class RaisingCore(FakeCore):
        def game_over(self):
            raise ValueError("port boom")

    core = RaisingCore()
    log_calls = []

    def recorder(stream, message):
        log_calls.append((stream, message))

    monkeypatch.setattr(disp_mod._log, "emit_line", recorder)
    disp = MainThreadDispatcher(core, owner_thread_id=threading.get_ident())
    # Act
    outcome = disp.submit("reset", {"seed": 1})
    # Assert
    assert outcome["error"]["code"] == ErrorCode.INTERNAL.name
    assert outcome["error"]["message"] == "reset: ValueError"
    assert core.calls == []
    assert len(log_calls) == 1


def test_probe_returning_false_still_executes_refused_tool():
    # Arrange
    core, disp = _make(owner=threading.get_ident(), game_over_source=lambda: False)
    # Act
    outcome = disp.submit("reset", {"seed": 1})
    # Assert
    assert outcome["ok"] is True
    assert len(core.calls) == 1


def test_probe_returning_true_still_refuses_with_game_over():
    # Arrange
    core, disp = _make(owner=threading.get_ident(), game_over_source=lambda: True)
    # Act
    outcome = disp.submit("reset", {"seed": 1})
    # Assert
    assert outcome["error"]["code"] == ErrorCode.GAME_OVER.name
    assert core.calls == []


def test_core_tools_game_over_propagates_port_exception():
    # Arrange
    class RaisingPort:
        def game_over(self):
            raise ValueError("boom")

    core = CoreTools(RaisingPort())
    # Act / Assert
    with pytest.raises(CoreError) as exc_info:
        core.game_over()
    assert exc_info.value.code is ErrorCode.INTERNAL
    assert "ValueError" in exc_info.value.message


def test_core_tools_game_over_raises_internal_without_probe():
    # Arrange
    class NoProbePort:
        pass

    core = CoreTools(NoProbePort())
    # Act / Assert
    with pytest.raises(CoreError) as exc_info:
        core.game_over()
    assert exc_info.value.code is ErrorCode.INTERNAL


def test_owner_and_queued_submit_copy_params_identically():
    # Arrange
    core = FakeCore()
    disp_owner = MainThreadDispatcher(core, owner_thread_id=threading.get_ident())
    disp_worker = MainThreadDispatcher(core, owner_thread_id=threading.get_ident())
    params = {"seed": 7}
    # Act
    disp_owner.submit("reset", params)
    outcomes = []
    worker = threading.Thread(
        target=lambda: outcomes.append(disp_worker.submit("reset", dict(params), timeout_s=5)),
        daemon=True,
    )
    try:
        worker.start()
        for _ in range(1000):
            if disp_worker.service_frame() == 1:
                break
    finally:
        worker.join(timeout=5)
    # Assert
    assert len(outcomes) == 1
    assert core.calls[0]["params"] == {"seed": 7}
    assert core.calls[1]["params"] == {"seed": 7}
    assert core.calls[0]["params"] is not params
    assert core.calls[1]["params"] is not params
    assert core.calls[0]["params"] is not core.calls[1]["params"]


def test_caller_dict_mutation_after_submit_does_not_alter_executed_params():
    # Arrange
    core = FakeCore()
    disp = MainThreadDispatcher(core, owner_thread_id=threading.get_ident())
    params = {"seed": 7}
    # Act
    disp.submit("reset", params)
    params["seed"] = 99
    disp.submit("reset", params)
    # Assert
    assert core.calls[0]["params"] == {"seed": 7}
    assert core.calls[1]["params"] == {"seed": 99}
