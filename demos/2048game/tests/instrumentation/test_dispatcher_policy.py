"""Red-phase policy tests for MainThreadDispatcher (AC-3..AC-14). Headless, AAA, no threads."""

from __future__ import annotations

import ast
import pathlib
import threading

import pytest
from src.instrumentation.core.tools import RESOURCES, TOOLS, CoreTools
from src.instrumentation.dispatcher import CallOutcome, MainThreadDispatcher
from src.instrumentation.dispatcher.constants import (
    DEFAULT_TIMEOUT_S,
    GAME_OVER_ALLOWED,
    GAME_OVER_REFUSED,
    MAX_ITEMS_PER_FRAME,
)
from src.instrumentation.dispatcher.dispatcher import WorkItem


class FakeCore:
    """Fake core recording calls and returning canned dicts."""

    def __init__(self, raise_for=None, return_for=None):
        """Store canned behaviours and empty call logs."""
        self.calls = []
        self.resource_calls = []
        self.raise_for = dict(raise_for or {})
        self.return_for = dict(return_for or {})

    def call(self, name, params=None):
        """Record the call, then raise or return the canned value."""
        self.calls.append((name, dict(params) if params is not None else {}))
        if name in self.raise_for:
            raise self.raise_for[name]
        if name in self.return_for:
            return self.return_for[name]
        return {"ok_payload": name}

    def read_resource(self, uri):
        """Record the resource read and return a canned envelope."""
        self.resource_calls.append(uri)
        if uri in self.raise_for:
            raise self.raise_for[uri]
        if uri in self.return_for:
            return self.return_for[uri]
        return {"uri": uri, "mimeType": "application/json", "text": "{}"}


class _RecordingStream:
    """Stderr double capturing written lines."""

    def __init__(self):
        """Initialise the empty writes list."""
        self.writes = []

    def write(self, text):
        """Record one write."""
        self.writes.append(text)
        return len(text)

    def flush(self):
        """Accept flush as a no-op."""


class _RecordingEventFactory:
    """Event factory recording wait calls; wait returns True immediately."""

    def __init__(self):
        """Initialise the wait-call counter."""
        self.wait_calls = 0

    def __call__(self):
        """Build a recording event."""
        factory = self

        class _Event:
            def __init__(self):
                """Create a preset real event."""
                self._inner = threading.Event()
                self._inner.set()

            def wait(self, timeout=None):
                """Record the wait and report signalled."""
                factory.wait_calls += 1
                return True

            def set(self):
                """Set the inner event."""
                self._inner.set()

            def is_set(self):
                """Report the inner event state."""
                return self._inner.is_set()

        return _Event()


def test_submit_owner_thread_inline():
    # Arrange
    core = FakeCore()
    dispatcher = MainThreadDispatcher(core, game_over_source=lambda: False)
    assert dispatcher.frame == 0
    # Act
    outcome = dispatcher.submit("get_state")
    # Assert
    assert outcome["ok"] is True
    assert outcome["result"] == {"ok_payload": "get_state"}
    assert core.calls == [("get_state", {})]
    assert dispatcher.frame == 0
    assert dispatcher.service_frame() == 0


def test_submit_owner_thread_inline_applies_i9():
    # Arrange
    core = FakeCore()
    dispatcher = MainThreadDispatcher(core, game_over_source=lambda: True)
    # Act
    outcome = dispatcher.submit("load_board", {"board": [[0] * 4] * 4, "score": 0})
    # Assert
    assert outcome["ok"] is False
    assert outcome["error"]["code"] == "GAME_OVER"
    assert outcome["error"]["jsonrpc_code"] == -32004
    assert core.calls == []


@pytest.mark.parametrize("name", sorted(TOOLS), ids=lambda n: "tool:" + n)
def test_i9_game_over_policy_tools(seeded_port, tmp_path, name):
    # Arrange
    seeded_port._app.game_over = True
    core = CoreTools(seeded_port)
    dispatcher = MainThreadDispatcher(core, game_over_source=lambda: True)
    params = None
    if name == "load_board":
        params = {"board": [[0] * 4] * 4, "score": 0}
    elif name == "set_seed":
        params = {"seed": 1}
    elif name == "set_high_score_path":
        params = {"path": str(tmp_path / "hs.json")}
    elif name == "simulate_move":
        params = {"direction": "up"}
    # Act
    outcome = dispatcher.submit(name, params, kind="tool")
    # Assert
    if name in GAME_OVER_REFUSED:
        assert outcome["ok"] is False
        assert outcome["error"]["code"] == "GAME_OVER"
        assert outcome["error"]["jsonrpc_code"] == -32004
    else:
        assert outcome["ok"] is True


@pytest.mark.parametrize("uri", sorted(RESOURCES), ids=lambda u: "resource:" + u)
def test_i9_game_over_policy_resources(seeded_port, uri):
    # Arrange
    seeded_port._app.game_over = True
    core = CoreTools(seeded_port)
    dispatcher = MainThreadDispatcher(core, game_over_source=lambda: True)
    # Act
    outcome = dispatcher.submit(uri, None, kind="resource")
    # Assert
    assert outcome["ok"] is True


def test_i9_policy_covers_every_registered_name():
    # Arrange
    policy = GAME_OVER_ALLOWED | GAME_OVER_REFUSED
    registry = set(TOOLS) | set(RESOURCES)
    # Act
    covered = policy == registry
    # Assert
    assert covered, f"policy={sorted(policy)} registry={sorted(registry)}"


def test_handler_exception_maps_internal(monkeypatch):
    # Arrange
    import src.instrumentation.dispatcher.dispatcher as dispatcher_module

    core = FakeCore(raise_for={"get_state": ValueError("secret")})
    dispatcher = MainThreadDispatcher(core, game_over_source=lambda: False)
    stream = _RecordingStream()
    monkeypatch.setattr(dispatcher_module.sys, "stderr", stream)
    # Act
    outcome = dispatcher.submit("get_state")
    # Assert
    assert outcome["ok"] is False
    assert outcome["error"]["code"] == "INTERNAL"
    assert outcome["error"]["jsonrpc_code"] == -32603
    assert outcome["error"]["message"] == "get_state: ValueError"
    assert "secret" not in repr(outcome)
    assert "Traceback" not in repr(outcome)
    assert len(stream.writes) == 1
    assert stream.writes[0].startswith("favur2048: instrumentation ")
    assert "ValueError" in stream.writes[0]
    assert "secret" not in stream.writes[0]


def test_oversize_result_is_outcome():
    # Arrange
    core = FakeCore(return_for={"get_state": {"blob": "x" * 70000}})
    dispatcher = MainThreadDispatcher(core, game_over_source=lambda: False)
    # Act
    outcome = dispatcher.submit("get_state")
    # Assert
    assert outcome["ok"] is False
    assert outcome["error"]["code"] == "RESULT_TOO_LARGE"
    assert outcome["error"]["jsonrpc_code"] == -32003


def test_oversize_resource_result_is_outcome():
    # Arrange
    core = FakeCore(return_for={"game://state": {"blob": "x" * 70000}})
    dispatcher = MainThreadDispatcher(
        core,
        owner_thread_id=threading.get_ident(),
        game_over_source=lambda: False,
    )
    item = WorkItem(name="game://state", params={}, event=threading.Event(), kind="resource")
    dispatcher._queue.put(item)
    # Act
    count = dispatcher.service_frame()
    # Assert
    assert count == 1
    assert item.outcome["ok"] is False
    assert item.outcome["error"]["code"] == "RESULT_TOO_LARGE"


def test_service_frame_non_owner_raises():
    # Arrange
    dispatcher = MainThreadDispatcher(FakeCore(), owner_thread_id=-1)
    # Act / Assert
    with pytest.raises(RuntimeError):
        dispatcher.service_frame()
    assert dispatcher.frame == 0


def test_service_frame_returns_zero_on_empty_queue():
    # Arrange
    dispatcher = MainThreadDispatcher(FakeCore(), game_over_source=lambda: False)
    # Act
    count = dispatcher.service_frame()
    # Assert
    assert count == 0
    assert dispatcher.frame == 1


def test_service_frame_respects_max_items_per_frame():
    # Arrange
    core = FakeCore()
    dispatcher = MainThreadDispatcher(
        core,
        owner_thread_id=threading.get_ident(),
        max_items_per_frame=2,
        game_over_source=lambda: False,
    )
    for name in ("get_state", "list_achievements", "get_ready"):
        dispatcher._queue.put(WorkItem(name=name, params={}, event=threading.Event(), kind="tool"))
    # Act
    count = dispatcher.service_frame()
    # Assert
    assert count == 2
    assert dispatcher.frame == 1
    assert dispatcher.service_frame() == 1
    assert dispatcher.frame == 2


def test_service_frame_skips_abandoned_items():
    # Arrange
    core = FakeCore()
    dispatcher = MainThreadDispatcher(
        core,
        owner_thread_id=threading.get_ident(),
        game_over_source=lambda: False,
    )
    live = WorkItem(name="get_state", params={}, event=threading.Event(), kind="tool")
    dead = WorkItem(name="list_achievements", params={}, event=threading.Event(), kind="tool")
    dead.abandoned = True
    dead.event.set()
    dispatcher._queue.put(dead)
    dispatcher._queue.put(live)
    # Act
    count = dispatcher.service_frame()
    # Assert
    assert count == 1
    assert core.calls == [("get_state", {})]
    assert live.outcome["ok"] is True
    assert live.event.is_set() is True
    assert dispatcher.frame == 1
    assert dispatcher.service_frame() == 0


def test_frame_increments_once_per_service_frame():
    # Arrange
    dispatcher = MainThreadDispatcher(FakeCore(), game_over_source=lambda: False)
    # Act
    dispatcher.service_frame()
    dispatcher.service_frame()
    # Assert
    assert dispatcher.frame == 2


def test_shutdown_returns_shutting_down_without_waiting():
    # Arrange
    factory = _RecordingEventFactory()
    dispatcher = MainThreadDispatcher(
        FakeCore(), event_factory=factory, game_over_source=lambda: False
    )
    dispatcher.shutdown()
    # Act
    outcome = dispatcher.submit("get_state")
    # Assert
    assert outcome["ok"] is False
    assert outcome["error"]["code"] == "SHUTTING_DOWN"
    assert outcome["error"]["jsonrpc_code"] == -32005
    assert factory.wait_calls == 0
    assert dispatcher.service_frame() == 0


def test_shutdown_releases_every_waiter():
    # Arrange
    core = FakeCore()
    dispatcher = MainThreadDispatcher(core, owner_thread_id=-1, game_over_source=lambda: False)
    items = [
        WorkItem(name="get_state", params={}, event=threading.Event(), kind="tool"),
        WorkItem(name="list_achievements", params={}, event=threading.Event(), kind="tool"),
    ]
    for item in items:
        dispatcher._queue.put(item)
    # Act
    dispatcher.shutdown()
    # Assert
    for item in items:
        assert item.outcome["error"]["code"] == "SHUTTING_DOWN"
        assert item.event.is_set() is True
    assert dispatcher.frame == 0
    assert core.calls == []


def test_shutdown_is_idempotent():
    # Arrange
    dispatcher = MainThreadDispatcher(FakeCore(), game_over_source=lambda: False)
    dispatcher.shutdown()
    # Act
    dispatcher.shutdown()
    # Assert
    assert dispatcher.service_frame() == 0
    outcome = dispatcher.submit("get_state")
    assert outcome["ok"] is False
    assert outcome["error"]["code"] == "SHUTTING_DOWN"


def test_frame_property_is_read_only():
    # Arrange
    dispatcher = MainThreadDispatcher(FakeCore(), game_over_source=lambda: False)
    # Act / Assert
    assert dispatcher.frame == 0
    with pytest.raises(AttributeError):
        dispatcher.frame = 5


def test_constructor_parameters_are_keyword_only():
    # Arrange
    core = FakeCore()
    # Act / Assert
    with pytest.raises(TypeError):
        MainThreadDispatcher(core, 1)
    dispatcher = MainThreadDispatcher(core, game_over_source=lambda: False)
    assert dispatcher._default_timeout_s == DEFAULT_TIMEOUT_S
    assert dispatcher._max_items_per_frame == MAX_ITEMS_PER_FRAME
    assert dispatcher._owner_thread_id == threading.get_ident()


def test_package_exports():
    # Arrange
    import src.instrumentation.dispatcher as pkg
    from src.instrumentation.dispatcher import constants

    # Act / Assert
    assert pkg.MainThreadDispatcher is MainThreadDispatcher
    assert pkg.CallOutcome is CallOutcome
    for name in (
        "DEFAULT_TIMEOUT_S",
        "TIMEOUT_TT_CODE",
        "MAX_ITEMS_PER_FRAME",
        "IDLE_BUDGET_NS",
        "IDLE_SAMPLE_FRAMES",
        "GAME_OVER_ALLOWED",
        "GAME_OVER_REFUSED",
    ):
        assert hasattr(pkg, name)
        assert getattr(pkg, name) is getattr(constants, name)
    assert {"MainThreadDispatcher", "CallOutcome"} <= set(pkg.__all__)


def test_no_thread_construction_and_stdlib_only_imports():
    # Arrange
    base = pathlib.Path(__file__).resolve().parents[2] / "src" / "instrumentation"
    log_source = (base / "_log.py").read_text(encoding="utf-8")
    dispatcher_source = (base / "dispatcher" / "dispatcher.py").read_text(encoding="utf-8")
    allowed = {
        "__future__",
        "queue",
        "threading",
        "time",
        "sys",
        "collections",
        "dataclasses",
    }
    # Act
    thread_found = False
    roots: set[str] = set()
    for source in (log_source, dispatcher_source):
        tree = ast.parse(source)
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr == "Thread":
                thread_found = True
            if isinstance(node, ast.Import):
                for alias in node.names:
                    roots.add(alias.name.split(".")[0])
            if isinstance(node, ast.ImportFrom) and node.module:
                roots.add(node.module.split(".")[0])
    # Assert
    assert thread_found is False
    assert roots <= allowed | {"src"}, f"unexpected import roots: {sorted(roots)}"
    for banned in ("taketurn", "mcp", "websockets", "socket", "pygame"):
        assert banned not in roots


def test_non_mapping_params_names_operation_invalid_params():
    # Arrange
    from src.instrumentation.core.errors import ErrorCode

    dispatcher = MainThreadDispatcher(FakeCore(), game_over_source=lambda: False)

    class BadParams:
        def __iter__(self):
            raise RuntimeError("SENTINEL_BAD_ITER")

    # Act
    outcome = dispatcher.submit("get_state", BadParams())
    # Assert
    assert outcome["ok"] is False
    assert outcome["error"]["code"] == ErrorCode.INVALID_PARAMS.name
    assert outcome["error"]["jsonrpc_code"] == -32602
    assert outcome["error"]["message"] == "get_state: params: expected object"
    assert "SENTINEL_BAD_ITER" not in repr(outcome)


def test_submit_never_raises_on_bad_params():
    # Arrange
    from src.instrumentation.core.errors import ErrorCode

    dispatcher = MainThreadDispatcher(FakeCore(), game_over_source=lambda: False)
    # Act
    outcome = dispatcher.submit("get_state", ["not", "a", "mapping"])
    # Assert
    assert isinstance(outcome, dict)
    assert outcome["ok"] is False
    assert outcome["error"]["code"] == ErrorCode.INVALID_PARAMS.name
    assert outcome["error"]["jsonrpc_code"] == -32602


def test_refused_names_uses_public_accessor_and_constant_fallback():
    # Arrange
    from src.instrumentation.core.errors import ErrorCode
    from src.instrumentation.dispatcher.constants import GAME_OVER_REFUSED

    class AccessorCore(FakeCore):
        def refused_on_game_over_names(self):
            """Return a custom refusal set."""
            return frozenset({"custom_tool"})

    accessor_disp = MainThreadDispatcher(
        AccessorCore(), game_over_source=lambda: True
    )
    # Act
    refused = accessor_disp.submit("custom_tool")
    allowed = accessor_disp.submit("load_board")
    # Assert
    assert refused["ok"] is False
    assert refused["error"]["code"] == ErrorCode.GAME_OVER.name
    assert allowed["ok"] is True
    # Arrange 2: no accessor falls back to constants
    plain_disp = MainThreadDispatcher(FakeCore(), game_over_source=lambda: True)
    assert not hasattr(FakeCore(), "refused_on_game_over_names")
    # Act
    fallback = plain_disp.submit("load_board")
    # Assert
    assert "load_board" in GAME_OVER_REFUSED
    assert fallback["ok"] is False
    assert fallback["error"]["code"] == ErrorCode.GAME_OVER.name