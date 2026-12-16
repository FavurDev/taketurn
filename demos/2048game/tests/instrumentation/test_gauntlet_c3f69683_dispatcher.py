"""Gauntlet c3f69683 dispatcher regressions. Headless, stdlib + pytest only."""

from __future__ import annotations

import threading

from src.instrumentation.core.errors import ErrorCode
from src.instrumentation.dispatcher import hook
from src.instrumentation.dispatcher.constants import MAX_QUEUE_DEPTH
from src.instrumentation.dispatcher.dispatcher import MainThreadDispatcher, WorkItem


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


class BlockingCore(FakeCore):
    """Fake core blocking on release event after signalling entered."""

    def __init__(self):
        """Initialise entered/release handshake events."""
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()

    def call(self, name, params=None):
        """Signal entered then wait for release before delegating."""
        self.entered.set()
        self.release.wait(timeout=5)
        return super().call(name, params)


def _make(owner=None, **kw):
    core = kw.pop("core", None) or FakeCore()
    kw.setdefault("game_over_source", lambda: False)
    if owner is not None:
        kw["owner_thread_id"] = owner
    return core, MainThreadDispatcher(core, **kw)


def _code(outcome):
    err = outcome.get("error", {})
    return err.get("code"), err.get("jsonrpc_code")


def test_non_mapping_list_params_rejected_invalid_params():
    # Arrange
    _core, disp = _make(owner=-1)
    outcomes = []
    worker = threading.Thread(
        target=lambda: outcomes.append(disp.submit("get_state", params=[1, 2])),
        daemon=True,
    )
    # Act
    try:
        worker.start()
        worker.join(timeout=5)
    finally:
        worker.join(timeout=5)
    # Assert
    assert len(outcomes) == 1
    assert outcomes[0]["ok"] is False
    code, num = _code(outcomes[0])
    assert code == ErrorCode.INVALID_PARAMS.name
    assert num == -32602


def test_pair_sequence_params_not_coerced_to_dict():
    # Arrange
    _, disp = _make(owner=-1)
    # Act
    outcome = disp.submit("get_state", params=[("a", 1)])
    # Assert
    assert outcome["ok"] is False
    code, num = _code(outcome)
    assert code == ErrorCode.INVALID_PARAMS.name
    assert num == -32602


def test_owner_inline_object_params_invalid_params():
    # Arrange
    _, disp = _make(owner=threading.get_ident())
    # Act
    outcome = disp.submit("get_state", params=object())
    # Assert
    assert outcome["ok"] is False
    code, num = _code(outcome)
    assert code == ErrorCode.INVALID_PARAMS.name
    assert num == -32602


def test_non_string_name_after_shutdown_no_raise():
    # Arrange
    _, disp = _make(owner=threading.get_ident())
    disp.shutdown()
    # Act
    outcome = disp.submit(123)  # type: ignore[arg-type]
    # Assert
    assert outcome["ok"] is False
    code, _ = _code(outcome)
    assert code == ErrorCode.SHUTTING_DOWN.name


def test_claimed_item_timeout_on_live_dispatcher_returns_timeout():
    # Arrange
    core = BlockingCore()
    _, disp = _make(core=core, owner=threading.get_ident())
    outcomes = []
    worker = threading.Thread(
        target=lambda: outcomes.append(disp.submit("get_state", timeout_s=0.05)),
        daemon=True,
    )
    # Act
    try:
        worker.start()
        executed = 0
        for _ in range(1000):
            executed = disp.service_frame()
            if executed == 1:
                break
        assert executed == 1
    finally:
        core.release.set()
        worker.join(timeout=5)
    # Assert
    assert len(outcomes) == 1
    assert outcomes[0]["ok"] is False
    code, _ = _code(outcomes[0])
    assert code == ErrorCode.TIMEOUT.name
    assert outcomes[0]["error"]["message"] == "get_state: timeout"
    assert disp._closed is False


def test_queue_full_returns_timeout_with_queue_full_message():
    # Arrange
    _, disp = _make(owner=-1)
    for i in range(MAX_QUEUE_DEPTH):
        disp._queue.put_nowait(
            WorkItem(name=f"tool-{i}", params={}, event=threading.Event(), kind="tool")
        )
    # Act
    outcome = disp.submit("get_state")
    # Assert
    assert outcome["ok"] is False
    code, _ = _code(outcome)
    assert code == ErrorCode.TIMEOUT.name
    assert outcome["error"]["message"] == "get_state: queue full"


def test_shutdown_race_barrier_every_admitted_waiter_gets_shutting_down():
    # Arrange
    n = 8
    barrier = threading.Barrier(n + 1)
    _, disp = _make(owner=-1)
    outcomes = [None] * n
    workers = []

    def _worker(i):
        barrier.wait(timeout=5)
        outcomes[i] = disp.submit("get_state", timeout_s=5)

    for i in range(n):
        workers.append(threading.Thread(target=_worker, args=(i,), daemon=True))
    # Act
    try:
        for wth in workers:
            wth.start()
        barrier.wait(timeout=5)
        disp.shutdown()
    finally:
        for wth in workers:
            wth.join(timeout=5)
    # Assert
    for wth in workers:
        assert not wth.is_alive()
    for outcome in outcomes:
        assert outcome is not None
        code, _ = _code(outcome)
        assert code == ErrorCode.SHUTTING_DOWN.name
        assert code != ErrorCode.TIMEOUT.name


def test_service_frame_non_owner_after_shutdown_raises_runtime_error():
    # Arrange
    _, disp = _make(owner=-1)
    disp.shutdown()
    # Act / Assert
    try:
        disp.service_frame()
    except RuntimeError:
        pass
    else:
        raise AssertionError("service_frame did not raise RuntimeError")


def test_service_frame_reraises_keyboard_interrupt_after_setting_event():
    # Arrange
    class RaisingCore(FakeCore):
        def call(self, name, params=None):
            raise KeyboardInterrupt()

    core = RaisingCore()
    _, disp = _make(core=core, owner=threading.get_ident())
    item = WorkItem(name="get_state", params={}, event=threading.Event(), kind="tool")
    disp._queue.put_nowait(item)
    # Act
    try:
        disp.service_frame()
    except KeyboardInterrupt:
        pass
    else:
        raise AssertionError("KeyboardInterrupt was not re-raised")
    # Assert
    assert item.event.is_set() is True
    assert item.claimed is True
    assert item.outcome["ok"] is False
    assert item.outcome["error"]["code"] == ErrorCode.INTERNAL.name
    assert item.outcome["error"]["message"].startswith("get_state: ")
    assert item.outcome["error"]["message"].endswith("KeyboardInterrupt")


def test_abandoned_items_do_not_consume_frame_slots():
    # Arrange
    core, disp = _make(owner=threading.get_ident(), max_items_per_frame=2)
    dead = WorkItem(name="get_state", params={}, event=threading.Event(), kind="tool")
    dead.abandoned = True
    dead.event.set()
    live1 = WorkItem(name="get_state", params={}, event=threading.Event(), kind="tool")
    live2 = WorkItem(name="list_achievements", params={}, event=threading.Event(), kind="tool")
    disp._queue.put_nowait(dead)
    disp._queue.put_nowait(live1)
    disp._queue.put_nowait(live2)
    # Act
    executed = disp.service_frame()
    # Assert
    assert executed == 2
    assert len(core.calls) == 2


def test_service_frame_zero_after_shutdown_and_frame_budget():
    # Arrange: shutdown short-circuit
    core, disp = _make(owner=threading.get_ident(), max_items_per_frame=32)
    disp.shutdown()
    raced = WorkItem(name="get_state", params={}, event=threading.Event())
    disp._queue.put(raced)
    # Act
    executed = disp.service_frame()
    # Assert
    assert executed == 0
    assert len(core.calls) == 0
    # Arrange 2: frame budget via injected clock
    ticks = {"n": 0}

    def clock():
        ticks["n"] += 1
        return ticks["n"] * 100.0

    _core3, disp3 = _make(owner=threading.get_ident(), max_items_per_frame=32, clock=clock)
    for i in range(5):
        disp3._queue.put_nowait(
            WorkItem(name=f"tool-{i}", params={}, event=threading.Event(), kind="tool")
        )
    # Act
    executed2 = disp3.service_frame()
    # Assert
    assert executed2 < 5


def test_hook_uninstall_removes_instance_attributes_and_installed_checks_both(seeded_app):
    # Arrange
    from src.game.app import App

    _, disp = _make()
    app = seeded_app
    handle = hook.install(app, disp)
    # Assert: install state
    assert "render_frame" in vars(app)
    assert "request_exit" in vars(app)
    assert handle.installed is True
    # Act: displace one wrapper
    saved = app.request_exit
    app.request_exit = lambda: None
    # Assert
    assert handle.installed is False
    # Act: restore and uninstall
    app.request_exit = saved
    assert handle.installed is True
    handle.uninstall()
    # Assert
    assert "render_frame" not in vars(app)
    assert "request_exit" not in vars(app)
    assert handle.installed is False
    assert App.render_frame is not None


def test_hook_reinstall_binds_new_dispatcher(seeded_app):
    # Arrange
    _, disp_a = _make()
    _, disp_b = _make()
    app = seeded_app
    h1 = hook.install(app, disp_a)
    app.render_frame = h1._original_render
    # Act
    h2 = hook.install(app, disp_b)
    # Assert
    assert h2 is not h1
    assert h2._dispatcher is disp_b
    assert h2.installed is True
    assert app.request_exit is h2._exit_wrapper
