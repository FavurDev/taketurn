"""Gauntlet c3f69683 dispatcher regressions. Headless, stdlib + pytest only."""

from __future__ import annotations

import threading
import time

from src.instrumentation.core.errors import ErrorCode
from src.instrumentation.dispatcher import hook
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


def _make(owner=None, **kw):
    core = FakeCore()
    kw.setdefault("game_over_source", lambda: False)
    if owner is not None:
        kw["owner_thread_id"] = owner
    return core, MainThreadDispatcher(core, **kw)


def _code(outcome):
    err = outcome.get("error", {})
    return err.get("code"), err.get("jsonrpc_code")


def test_non_mapping_list_params_rejected_invalid_params():
    # Arrange
    core, disp = _make()
    # Act: non-owner thread path
    out = []
    t = threading.Thread(target=lambda: out.append(disp.submit("get_state", params=[1, 2])), daemon=True)
    t.start()
    t.join(timeout=5)
    # Assert
    assert out, "worker did not finish"
    assert out[0]["ok"] is False
    code, num = _code(out[0])
    assert code == ErrorCode.INVALID_PARAMS.name, f"got {out[0]}"
    assert num == -32602


def test_pair_sequence_params_not_coerced_to_dict():
    # Arrange
    core, disp = _make()
    out = []
    t = threading.Thread(
        target=lambda: out.append(disp.submit("get_state", params=[("a", 1)])), daemon=True
    )
    t.start()
    t.join(timeout=5)
    # Assert
    assert out and out[0]["ok"] is False
    code, num = _code(out[0])
    assert code == ErrorCode.INVALID_PARAMS.name, f"coerced into dict: {out[0]}"
    assert num == -32602


def test_owner_inline_object_params_invalid_params():
    # Arrange: owner is the current thread so submit runs inline
    core, disp = _make(owner=threading.get_ident())
    # Act
    out = disp.submit("get_state", params=object())
    # Assert
    assert out["ok"] is False
    code, num = _code(out)
    assert code == ErrorCode.INVALID_PARAMS.name, f"got {out}"
    assert num == -32602


def test_non_string_name_after_shutdown_no_raise():
    # Arrange
    core, disp = _make(owner=threading.get_ident())
    disp.shutdown()
    # Act
    out = disp.submit(123)  # type: ignore[arg-type]
    # Assert
    assert out["ok"] is False
    code, _ = _code(out)
    assert code == ErrorCode.SHUTTING_DOWN.name, f"got {out}"


def test_concurrent_submit_racing_shutdown_never_timeout():
    # Arrange: blocking core gated by an event; owner runs service frames
    release = threading.Event()
    entered_call = threading.Event()

    class BlockingCore(FakeCore):
        def call(self, name, params=None):
            entered_call.set()
            release.wait(timeout=5)
            return super().call(name, params)

    core = BlockingCore()
    _ = threading.get_ident()
    disp = MainThreadDispatcher(core, owner_thread_id=999999999, default_timeout_s=5,
                                game_over_source=lambda: False)
    # Use a dedicated owner thread id: run service frames from a thread pretending ownership
    # Simpler: submit from N threads with real blocking events, shutdown while in flight.
    n = 4
    outcomes = [None] * n
    _ = threading.Event()

    def worker(i):
        outcomes[i] = disp.submit("get_state", timeout_s=5)

    # Patch owner check: make this thread the owner by constructing with our ident
    disp2_core = BlockingCore()
    disp2 = MainThreadDispatcher(disp2_core, owner_thread_id=threading.get_ident(),
                                 default_timeout_s=5, game_over_source=lambda: False)
    workers = []
    for i in range(n):
        wth = threading.Thread(target=(lambda i=i: outcomes.__setitem__(i, disp2.submit("get_state", timeout_s=5))), daemon=True)
        workers.append(wth)
    for wth in workers:
        wth.start()
    # Act: wait until queued, then shutdown while in flight
    deadline = time.monotonic() + 2
    while disp2._queue.qsize() < n and time.monotonic() < deadline:
        time.sleep(0.005)
    disp2.shutdown()
    release.set()
    for wth in workers:
        wth.join(timeout=5)
    # Assert
    for wth in workers:
        assert not wth.is_alive(), "worker still blocked after bounded join"
    for o in outcomes:
        assert o is not None, "missing outcome"
        assert o["ok"] is False or o["ok"] is True
        if o["ok"] is False:
            code, _ = _code(o)
            assert code != ErrorCode.TIMEOUT.name, f"stranded waiter timed out: {o}"


def test_bounded_queue_backpressure_explicit():
    # Arrange: fill queue with N pending items (no service_frame running)
    core, disp = _make()
    n = 64
    outs = []

    def worker():
        outs.append(disp.submit("get_state", timeout_s=0.3))

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(n)]
    for t in threads:
        t.start()
    deadline = time.monotonic() + 2
    while disp._queue.qsize() < n and time.monotonic() < deadline:
        time.sleep(0.005)
    # Act: one more submit with short timeout
    _ = disp.submit("get_state", timeout_s=0.2) if threading.get_ident() == disp._owner_thread_id else None
    # Non-owner extra from a fresh thread
    holder = []
    t = threading.Thread(target=lambda: holder.append(disp.submit("get_state", timeout_s=0.2)), daemon=True)
    t.start()
    t.join(timeout=5)
    for t2 in threads:
        t2.join(timeout=5)
    # Assert: explicit non-ok backpressure, not a silent accept and not TIMEOUT
    assert holder, "extra submit produced no outcome"
    assert holder[0]["ok"] is False, f"silently accepted: {holder[0]}"
    code, _ = _code(holder[0])
    assert code != ErrorCode.TIMEOUT.name, f"backpressure surfaced as TIMEOUT: {holder[0]}"


def test_abandoned_items_do_not_consume_frame_slots():
    # Arrange
    core = FakeCore()
    disp = MainThreadDispatcher(core, owner_thread_id=threading.get_ident(),
                                max_items_per_frame=2, game_over_source=lambda: False)
    outs = []

    def worker():
        outs.append(disp.submit("get_state", timeout_s=0.05))

    threads = [threading.Thread(target=worker, daemon=True) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)
    assert all(o["ok"] is False for o in outs), f"expected abandonment: {outs}"
    live = []
    for _ in range(2):
        th = threading.Thread(target=lambda: live.append(disp.submit("get_state", timeout_s=5)), daemon=True)
        th.start()
        threads.append(th)
    # Act
    time.sleep(0.1)
    executed = disp.service_frame()
    for t in threads[3:]:
        t.join(timeout=5)
    # Assert
    assert executed == 2, f"abandoned items starved live work: executed={executed}"
    assert core.call_count() == 2 if hasattr(core, "call_count") else len(core.calls) == 2


def test_service_frame_zero_after_shutdown_and_frame_budget():
    # Arrange: shutdown short-circuit even with a raced item injected
    core = FakeCore()
    disp = MainThreadDispatcher(core, owner_thread_id=threading.get_ident(),
                                max_items_per_frame=32, game_over_source=lambda: False)
    disp.shutdown()
    import threading as _th

    _ = []
    # Inject a raced item directly (simulates submit racing shutdown)
    from src.instrumentation.dispatcher.dispatcher import WorkItem

    raced = WorkItem(name="get_state", params={}, event=_th.Event())
    disp._queue.put(raced)
    # Act
    executed = disp.service_frame()
    # Assert
    assert executed == 0, f"executed after shutdown: {executed}"
    assert len(core.calls) == 0
    # Arrange 2: frame budget via injected clock advancing past budget
    ticks = {"n": 0}

    def clock():
        ticks["n"] += 1
        return ticks["n"] * 100.0  # jump far each call

    core2 = FakeCore()
    disp2 = MainThreadDispatcher(core2, owner_thread_id=threading.get_ident(),
                                 max_items_per_frame=32, clock=clock,
                                 game_over_source=lambda: False)
    outs2 = []

    def w():
        outs2.append(disp2.submit("get_state", timeout_s=5))

    # queue 5 items from non-owner threads
    disp3_core = FakeCore()
    disp3 = MainThreadDispatcher(disp3_core, owner_thread_id=threading.get_ident(),
                                 max_items_per_frame=32, clock=clock,
                                 game_over_source=lambda: False)
    wth = [threading.Thread(target=lambda: disp3.submit("get_state", timeout_s=5), daemon=True) for _ in range(5)]
    for t in wth:
        t.start()
    deadline = time.monotonic() + 2
    while disp3._queue.qsize() < 5 and time.monotonic() < deadline:
        time.sleep(0.005)
    executed2 = disp3.service_frame()
    # Assert: budget stops the drain early
    assert executed2 < 5, f"no frame budget enforced: executed={executed2}"
    for t in wth:
        t.join(timeout=2)


def test_hook_reinstall_binds_new_dispatcher(seeded_app):
    # Arrange
    app = seeded_app
    core_a, disp_a = _make()
    core_b, disp_b = _make()
    h1 = hook.install(app, disp_a)
    # Simulate displaced wrappers: render_frame no longer the wrapper but attr remains
    app.render_frame = h1._original_render
    assert h1.installed is False
    assert getattr(app, hook._HANDLE_ATTR) is h1
    # Act
    _ = hook.install(app, disp_b)
    # Assert
    assert getattr(app, hook._HANDLE_ATTR)._dispatcher is disp_b, "rebound to stale dispatcherA"
    assert getattr(app, hook._HANDLE_ATTR) is not disp_a or getattr(app, hook._HANDLE_ATTR)._dispatcher is disp_b
