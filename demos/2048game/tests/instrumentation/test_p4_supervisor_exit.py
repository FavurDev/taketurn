"""TDD suite for Phase 4 Sprint 1 Task 3: supervisor exit ordering and HookHandle composition (ADR-403, ADR-404)."""

from __future__ import annotations

import io
import threading
import time

import pytest
from src.instrumentation import activate
from src.instrumentation.adapters import supervisor
from src.instrumentation.adapters.supervisor import (
    ADAPTER_JOIN_TIMEOUT_S,
    AdapterSet,
    StopReport,
    start_adapters,
)
from src.instrumentation.config.settings import InstrumentationConfig
from src.instrumentation.core.errors import CoreError, ErrorCode, to_envelope
from src.instrumentation.dispatcher.constants import DEFAULT_TIMEOUT_S
from src.instrumentation.dispatcher.dispatcher import MainThreadDispatcher
from src.instrumentation.dispatcher.hook import install

SENTINEL_TOKEN = "favur-sentinel-token-9f3a7c1d"


def make_config(
    mcp_enabled: bool, ttic_enabled: bool, token: str = SENTINEL_TOKEN
) -> InstrumentationConfig:
    """Build an InstrumentationConfig for headless supervisor tests."""
    return InstrumentationConfig(
        ttic_enabled=ttic_enabled,
        ttic_url="ws://127.0.0.1:9/ttic" if ttic_enabled else None,
        ttic_token=token,
        ttic_session="sess-1",
        mcp_enabled=mcp_enabled,
        mcp_host="127.0.0.1",
        mcp_port=0,
    )


class GatedDispatcher:
    """Event-gated dispatcher double that releases in-flight submits on shutdown."""

    def __init__(self, log: list[str]) -> None:
        self.log = log
        self.shutdown_called = threading.Event()
        self.released = threading.Event()
        self._lock = threading.Lock()
        self.held: list[dict] = []

    def shutdown(self) -> None:
        self.log.append("dispatcher.shutdown")
        self.shutdown_called.set()
        self.released.set()

    def submit(
        self,
        name: str,
        params: dict | None = None,
        *,
        timeout_s: float | None = None,
        kind: str = "tool",
    ) -> dict:
        del params, kind
        self.log.append(f"{name}.submit")
        wait_s = DEFAULT_TIMEOUT_S if timeout_s is None else timeout_s
        if self.released.wait(wait_s):
            outcome: dict = {
                "ok": False,
                "error": to_envelope(
                    CoreError(ErrorCode.SHUTTING_DOWN, "dispatcher is shutting down")
                ),
            }
        else:
            outcome = {
                "ok": False,
                "error": to_envelope(CoreError(ErrorCode.TIMEOUT, "timed out")),
            }
        with self._lock:
            self.held.append(outcome)
        return outcome

    def service_frame(self) -> int:
        return 0


class GatedAdapter:
    """Event-gated adapter double with optional stop gate and stop exception."""

    def __init__(
        self,
        name: str,
        log: list[str],
        *,
        stop_gate: threading.Event | None = None,
        stop_wait_s: float = ADAPTER_JOIN_TIMEOUT_S,
        stop_error: Exception | None = None,
    ) -> None:
        self.name = name
        self.log = log
        self.stop_gate = stop_gate
        self.stop_wait_s = stop_wait_s
        self.stop_error = stop_error
        self.stop_entered = threading.Event()
        self.stop_returned = threading.Event()

    def start(self) -> None:
        self.log.append(f"{self.name}.start")

    def stop(self) -> None:
        self.log.append(f"{self.name}.stop")
        self.stop_entered.set()
        if self.stop_gate is not None:
            self.stop_gate.wait(self.stop_wait_s)
        if self.stop_error is not None:
            raise self.stop_error
        self.stop_returned.set()


class FakeApp:
    """Fake app with plain instance-attribute functions so `is` identity holds."""

    def __init__(self, log: list[str]) -> None:
        self._log = log

        def _render_frame() -> None:
            log.append("app.render_frame")

        def _request_exit() -> None:
            log.append("app.original_request_exit")

        self.render_frame = _render_frame
        self.request_exit = _request_exit


class FakeAtexit:
    """Spy replacing supervisor.atexit without touching the real atexit registry."""

    def __init__(self) -> None:
        self.registered: list[object] = []
        self.unregistered: list[object] = []

    def register(self, fn: object) -> None:
        self.registered.append(fn)

    def unregister(self, fn: object) -> None:
        self.unregistered.append(fn)


@pytest.mark.flaky(reruns=3)
def test_exit_with_inflight_mcp_and_ttic_calls_completes_before_dispatcher_timeout(
    monkeypatch,
) -> None:
    """TR-1 (AC-1): exit with in-flight MCP and TTIC calls finishes strictly before 2.0 s."""
    # Arrange
    log: list[str] = []
    dispatcher = GatedDispatcher(log)
    mcp_adapter = GatedAdapter(
        "mcp", log, stop_gate=dispatcher.released, stop_wait_s=ADAPTER_JOIN_TIMEOUT_S
    )
    ttic_adapter = GatedAdapter(
        "ttic", log, stop_gate=dispatcher.released, stop_wait_s=ADAPTER_JOIN_TIMEOUT_S
    )
    app = FakeApp(log)
    install(app, dispatcher)
    monkeypatch.setattr(supervisor, "atexit", FakeAtexit())
    adapter_set = start_adapters(
        make_config(True, True),
        dispatcher,
        app,
        stdout=io.StringIO(),
        stderr=io.StringIO(),
        mcp_factory=lambda: mcp_adapter,
        ttic_factory=lambda: ttic_adapter,
    )
    log.clear()

    outcomes: dict[str, dict] = {}
    entered = [threading.Event(), threading.Event()]

    def _run_mcp() -> None:
        entered[0].set()
        outcomes["mcp"] = dispatcher.submit("mcp_call")

    def _run_ttic() -> None:
        entered[1].set()
        outcomes["ttic"] = dispatcher.submit("ttic_call")

    worker_a = threading.Thread(target=_run_mcp, daemon=True)
    worker_b = threading.Thread(target=_run_ttic, daemon=True)
    worker_a.start()
    worker_b.start()
    assert entered[0].wait(2.0), "MCP worker did not enter submit"
    assert entered[1].wait(2.0), "TTIC worker did not enter submit"

    # Act
    t0 = time.monotonic()
    app.request_exit()
    elapsed = time.monotonic() - t0
    worker_a.join(2.0)
    worker_b.join(2.0)

    # Assert
    assert elapsed < DEFAULT_TIMEOUT_S, f"Exit took {elapsed:.3f}s, expected < {DEFAULT_TIMEOUT_S}s"
    assert (
        elapsed < ADAPTER_JOIN_TIMEOUT_S
    ), f"Exit took {elapsed:.3f}s, expected < {ADAPTER_JOIN_TIMEOUT_S}s"
    assert not worker_a.is_alive()
    assert not worker_b.is_alive()
    for key in ("mcp", "ttic"):
        outcome = outcomes[key]
        assert outcome["ok"] is False
        assert outcome["error"]["code"] == ErrorCode.SHUTTING_DOWN.name
        assert outcome["error"]["jsonrpc_code"] == ErrorCode.SHUTTING_DOWN.value
    assert log.index("dispatcher.shutdown") < log.index("ttic.stop")
    assert log.index("dispatcher.shutdown") < log.index("mcp.stop")
    assert log[-1] == "app.original_request_exit"
    assert adapter_set.stopped is True
    assert mcp_adapter.stop_returned.is_set()
    assert ttic_adapter.stop_returned.is_set()


def test_concurrent_stop_all_callers_wait_for_completion_and_get_identical_reports(
    monkeypatch,
) -> None:
    """TR-2 (AC-2): N concurrent stop_all() callers wait for completion and share identical StopReports."""
    # Arrange
    gate = threading.Event()
    log: list[str] = []
    mcp_adapter = GatedAdapter("mcp", log, stop_gate=gate)
    ttic_adapter = GatedAdapter("ttic", log, stop_gate=gate)
    dispatcher = GatedDispatcher(log)
    monkeypatch.setattr(supervisor, "atexit", FakeAtexit())
    adapter_set = start_adapters(
        make_config(True, True),
        dispatcher,
        FakeApp(log),
        stdout=io.StringIO(),
        stderr=io.StringIO(),
        mcp_factory=lambda: mcp_adapter,
        ttic_factory=lambda: ttic_adapter,
    )
    caller_count = 4
    barrier = threading.Barrier(caller_count)
    returns: list[tuple[float, object]] = []
    returns_lock = threading.Lock()

    def _caller() -> None:
        barrier.wait(2.0)
        report = adapter_set.stop_all()
        done_at = time.monotonic()
        with returns_lock:
            returns.append((done_at, report))

    threads = [threading.Thread(target=_caller, daemon=True) for _ in range(caller_count)]
    for t in threads:
        t.start()
    entered = mcp_adapter.stop_entered.wait(2.0) or ttic_adapter.stop_entered.wait(2.0)
    assert entered, "No adapter entered stop()"

    # Act
    early_wait = threading.Event()
    early_wait.wait(0.05)
    with returns_lock:
        early_count = len(returns)
    gate_set_at = time.monotonic()
    gate.set()
    for t in threads:
        t.join(ADAPTER_JOIN_TIMEOUT_S)

    # Assert

    assert early_count == 0, f"Expected 0 callers finished before gate.set(), got {early_count}"
    assert len(returns) == caller_count
    for done_at, report in returns:
        assert done_at >= gate_set_at
        assert isinstance(report, StopReport)
    first_report = returns[0][1]
    for _, report in returns[1:]:
        assert report == first_report
    assert first_report.stopped == ("ttic", "mcp")
    assert first_report.timed_out == ()
    assert first_report.elapsed_s >= 0.0
    assert adapter_set.stopped is True
    assert mcp_adapter.stop_returned.is_set()
    assert ttic_adapter.stop_returned.is_set()


def test_stop_all_clean_completion_unregisters_atexit(monkeypatch) -> None:
    """TR-3 (AC-4): clean stop_all() unregisters the atexit callback once."""
    # Arrange
    fake_atexit = FakeAtexit()
    monkeypatch.setattr(supervisor, "atexit", fake_atexit)
    log: list[str] = []
    adapter_set = start_adapters(
        make_config(True, True),
        GatedDispatcher(log),
        FakeApp(log),
        stdout=io.StringIO(),
        stderr=io.StringIO(),
        mcp_factory=lambda: GatedAdapter("mcp", log),
        ttic_factory=lambda: GatedAdapter("ttic", log),
    )
    assert fake_atexit.registered == [adapter_set.stop_all]

    # Act
    report = adapter_set.stop_all()
    adapter_set.stop_all()

    # Assert

    assert isinstance(report, StopReport)
    assert report.timed_out == ()
    assert fake_atexit.unregistered == [adapter_set.stop_all]
    assert adapter_set._atexit_registered is False
    assert len(fake_atexit.unregistered) == 1


def test_stop_all_timeout_keeps_atexit_registered(monkeypatch) -> None:
    """TR-4 (AC-4 boundary): timed-out adapter keeps atexit registered and emits one line."""
    # Arrange
    fake_atexit = FakeAtexit()
    monkeypatch.setattr(supervisor, "atexit", fake_atexit)
    monkeypatch.setattr(supervisor, "ADAPTER_JOIN_TIMEOUT_S", 0.2)
    stuck_gate = threading.Event()
    stderr = io.StringIO()
    log: list[str] = []
    stuck = GatedAdapter("mcp", log, stop_gate=stuck_gate, stop_wait_s=5.0)
    adapter_set = start_adapters(
        make_config(True, False),
        GatedDispatcher(log),
        FakeApp(log),
        stdout=io.StringIO(),
        stderr=stderr,
        mcp_factory=lambda: stuck,
    )

    try:
        # Act
        report = adapter_set.stop_all()

        # Assert

        assert isinstance(report, StopReport)
        assert report.timed_out == ("mcp",)
        assert report.stopped == ()
        assert fake_atexit.unregistered == []
        lines = [line for line in stderr.getvalue().splitlines() if line.strip()]
        assert lines == ["favur2048: instrumentation mcp stop timed out"]
    finally:
        stuck_gate.set()


def test_uninstall_after_activation_restores_originals_by_identity(monkeypatch) -> None:
    """TR-5 (AC-3): HookHandle.uninstall() restores original request_exit and render_frame by identity."""
    # Arrange
    log: list[str] = []
    app = FakeApp(log)
    original_render = app.render_frame
    original_exit = app.request_exit
    dispatcher = GatedDispatcher(log)
    handle = install(app, dispatcher)
    monkeypatch.setattr(supervisor, "atexit", FakeAtexit())
    start_adapters(
        make_config(True, True),
        dispatcher,
        app,
        stdout=io.StringIO(),
        stderr=io.StringIO(),
        mcp_factory=lambda: GatedAdapter("mcp", log),
        ttic_factory=lambda: GatedAdapter("ttic", log),
    )
    assert app.request_exit is handle._exit_wrapper

    # Act
    handle.uninstall()
    log.clear()
    app.request_exit()
    handle.uninstall()

    # Assert
    assert app.request_exit is original_exit
    assert app.render_frame is original_render
    assert handle.installed is False
    assert log == ["app.original_request_exit"]


def test_activate_retains_adapter_set_on_hook_handle(monkeypatch) -> None:
    """TR-6 (AC-3): activate() retains AdapterSet on handle.adapters (None when not started)."""
    # Arrange (a): hook installed without adapters
    log_disabled: list[str] = []
    app_disabled = FakeApp(log_disabled)

    # Act (a)
    handle_disabled = install(app_disabled, GatedDispatcher(log_disabled))

    # Assert (a)
    assert handle_disabled.installed is True
    assert handle_disabled.adapters is None
    handle_disabled.uninstall()

    # Arrange (b): activate() with MCP enabled and stubbed start_adapters
    log_enabled: list[str] = []
    app_enabled = FakeApp(log_enabled)
    original_render = app_enabled.render_frame
    original_exit = app_enabled.request_exit
    sentinel_set = AdapterSet(
        make_config(True, False),
        GatedDispatcher(log_enabled),
        app_enabled,
        stdout=io.StringIO(),
        stderr=io.StringIO(),
    )

    def _fake_start_adapters(
        config, dispatcher, app, *, stdout=None, stderr=None, mcp_factory=None, ttic_factory=None
    ):
        del config, dispatcher, app, stdout, stderr, mcp_factory, ttic_factory
        return sentinel_set

    monkeypatch.setattr("src.instrumentation.adapters.start_adapters", _fake_start_adapters)

    # Act (b)
    handle_enabled = activate(
        app_enabled,
        environ={"FAVUR2048_MCP": "1"},
        stderr=io.StringIO(),
    )

    # Assert (b)
    assert handle_enabled is not None
    assert handle_enabled.installed is True
    assert handle_enabled.adapters is sentinel_set
    handle_enabled.uninstall()
    assert app_enabled.request_exit is original_exit
    assert app_enabled.render_frame is original_render
    assert handle_enabled.installed is False


def test_supervisor_does_not_overwrite_request_exit(monkeypatch) -> None:
    """TR-7 (AC-3 must-not): start_adapters never overwrites app.request_exit."""
    # Arrange
    log: list[str] = []
    app = FakeApp(log)
    dispatcher = GatedDispatcher(log)
    handle = install(app, dispatcher)
    monkeypatch.setattr(supervisor, "atexit", FakeAtexit())

    # Act
    start_adapters(
        make_config(True, True),
        dispatcher,
        app,
        stdout=io.StringIO(),
        stderr=io.StringIO(),
        mcp_factory=lambda: GatedAdapter("mcp", log),
        ttic_factory=lambda: GatedAdapter("ttic", log),
    )

    # Assert
    assert app.request_exit is handle._exit_wrapper
    assert not hasattr(app.request_exit, "_favur_adapter_set")
    assert app.render_frame is handle._render_wrapper


def test_hook_exit_callbacks_run_after_shutdown_before_original_in_order() -> None:
    """TR-8 (AC-3 composition): exit callbacks run after dispatcher.shutdown() and before original exit in order."""
    # Arrange
    log: list[str] = []
    app = FakeApp(log)
    dispatcher = GatedDispatcher(log)
    handle = install(app, dispatcher)
    handle.add_exit_callback(lambda: log.append("cb1"))
    handle.add_exit_callback(lambda: log.append("cb2"))

    # Act
    app.request_exit()

    # Assert
    assert log == ["dispatcher.shutdown", "cb1", "cb2", "app.original_request_exit"]


def test_hook_exit_callback_exception_is_logged_and_swallowed(capsys) -> None:
    """TR-9 (AC-3 composition): failing exit callback is logged once without traceback and does not block others."""
    # Arrange
    log: list[str] = []
    app = FakeApp(log)
    original_render = app.render_frame
    original_exit = app.request_exit
    dispatcher = GatedDispatcher(log)
    handle = install(app, dispatcher)

    def _boom() -> None:
        raise ValueError("boom")

    handle.add_exit_callback(_boom)
    handle.add_exit_callback(lambda: log.append("cb_after"))

    # Act
    app.request_exit()
    captured = capsys.readouterr()

    # Assert
    assert log == ["dispatcher.shutdown", "cb_after", "app.original_request_exit"]
    err_lines = [line for line in captured.err.splitlines() if line.strip()]
    assert len(err_lines) == 1
    assert "hook: exit callback failed: ValueError" in err_lines[0]
    assert "Traceback" not in captured.err
    handle.uninstall()
    assert app.request_exit is original_exit
    assert app.render_frame is original_render


def test_dispatcher_shutdown_releases_inflight_submit_immediately() -> None:
    """TR-10 (verify-only, passes pre-fix): MainThreadDispatcher.shutdown() releases in-flight submit immediately."""

    class _FakeCore:
        def call(self, name: str, params: dict | None = None, *, kind: str = "tool") -> dict:
            del name, params, kind
            return {"status": "ok"}

    # Arrange
    dispatcher = MainThreadDispatcher(
        _FakeCore(),
        owner_thread_id=threading.get_ident(),
        game_over_source=lambda: False,
    )
    outcome_box: dict[str, object] = {}

    def _worker() -> None:
        outcome_box["outcome"] = dispatcher.submit("get_state")
        outcome_box["done_at"] = time.monotonic()

    worker = threading.Thread(target=_worker, daemon=True)
    worker.start()

    poll_deadline = time.monotonic() + 2.0
    while dispatcher._queue.qsize() == 0 and time.monotonic() < poll_deadline:
        threading.Event().wait(0.005)
    assert dispatcher._queue.qsize() > 0, "Worker submit did not enqueue"

    # Act
    t0 = time.monotonic()
    dispatcher.shutdown()
    worker.join(2.0)

    # Assert
    assert not worker.is_alive()
    done_at = outcome_box["done_at"]
    assert isinstance(done_at, float)
    assert (done_at - t0) < DEFAULT_TIMEOUT_S
    outcome = outcome_box["outcome"]
    assert isinstance(outcome, dict)
    assert outcome["ok"] is False
    assert outcome["error"]["code"] == ErrorCode.SHUTTING_DOWN.name
    assert outcome["error"]["jsonrpc_code"] == ErrorCode.SHUTTING_DOWN.value

    post_outcome = dispatcher.submit("get_state")
    assert post_outcome["ok"] is False
    assert post_outcome["error"]["code"] == ErrorCode.SHUTTING_DOWN.name
    assert post_outcome["error"]["jsonrpc_code"] == ErrorCode.SHUTTING_DOWN.value


def test_stop_all_reentered_from_owner_thread_returns_empty_report_without_deadlock(
    monkeypatch,
) -> None:
    """TR-12 (re-entrancy guard): owner thread re-entering stop_all() gets empty StopReport without deadlock."""
    # Arrange
    log: list[str] = []
    dispatcher = GatedDispatcher(log)
    monkeypatch.setattr(supervisor, "atexit", FakeAtexit())
    adapter_set = start_adapters(
        make_config(True, False),
        dispatcher,
        FakeApp(log),
        stdout=io.StringIO(),
        stderr=io.StringIO(),
        mcp_factory=lambda: GatedAdapter("mcp", log),
    )
    nested_box: dict[str, object] = {}

    def _reentrant_stop_parallel(items, deadline):
        del items, deadline
        nested_box["report"] = adapter_set.stop_all()
        return (("mcp",), ())

    monkeypatch.setattr(
        adapter_set, "_stop_adapters_parallel", _reentrant_stop_parallel, raising=False
    )
    outer_box: dict[str, object] = {}

    def _run_outer() -> None:
        outer_box["report"] = adapter_set.stop_all()

    # Act
    owner_thread = threading.Thread(target=_run_outer, daemon=True)
    owner_thread.start()
    owner_thread.join(ADAPTER_JOIN_TIMEOUT_S)

    # Assert

    assert not owner_thread.is_alive(), "Owner thread deadlocked on re-entrant stop_all()"
    outer = outer_box["report"]
    nested = nested_box.get("report")
    assert isinstance(outer, StopReport)
    assert outer.stopped == ("mcp",)
    assert outer.timed_out == ()
    assert isinstance(nested, StopReport)
    assert nested.stopped == ()
    assert nested.timed_out == ()
    assert nested.elapsed_s == 0.0
    assert adapter_set.stopped is True


def test_adapter_stop_exception_is_logged_recorded_and_keeps_atexit_registered(monkeypatch) -> None:
    """TR-13 (error path): adapter.stop() raising is logged once, recorded in timed_out, keeps atexit registered."""
    # Arrange
    fake_atexit = FakeAtexit()
    monkeypatch.setattr(supervisor, "atexit", fake_atexit)
    stderr = io.StringIO()
    log: list[str] = []
    failing = GatedAdapter("mcp", log, stop_error=RuntimeError("boom"))
    adapter_set = start_adapters(
        make_config(True, False),
        GatedDispatcher(log),
        FakeApp(log),
        stdout=io.StringIO(),
        stderr=stderr,
        mcp_factory=lambda: failing,
    )

    # Act
    report = adapter_set.stop_all()

    # Assert

    assert isinstance(report, StopReport)
    assert report.timed_out == ("mcp",)
    assert report.stopped == ()
    lines = [line for line in stderr.getvalue().splitlines() if line.strip()]
    assert lines == ["favur2048: instrumentation mcp stop failed: RuntimeError"]
    assert fake_atexit.unregistered == []


def test_dispatcher_shutdown_exception_is_logged_and_adapters_still_stop(monkeypatch) -> None:
    """TR-14 (error path): dispatcher.shutdown() raising is logged once and adapters still stop cleanly."""

    class _RaisingDispatcher(GatedDispatcher):
        def shutdown(self) -> None:
            self.log.append("dispatcher.shutdown")
            raise RuntimeError("boom")

    # Arrange
    fake_atexit = FakeAtexit()
    monkeypatch.setattr(supervisor, "atexit", fake_atexit)
    stderr = io.StringIO()
    log: list[str] = []
    dispatcher = _RaisingDispatcher(log)
    mcp_adapter = GatedAdapter("mcp", log, stop_gate=None)
    ttic_adapter = GatedAdapter("ttic", log, stop_gate=None)
    adapter_set = start_adapters(
        make_config(True, True),
        dispatcher,
        FakeApp(log),
        stdout=io.StringIO(),
        stderr=stderr,
        mcp_factory=lambda: mcp_adapter,
        ttic_factory=lambda: ttic_adapter,
    )

    # Act
    report = adapter_set.stop_all()

    # Assert

    assert isinstance(report, StopReport)
    lines = [line for line in stderr.getvalue().splitlines() if line.strip()]
    assert lines == ["favur2048: instrumentation dispatcher shutdown failed: RuntimeError"]
    assert sorted(report.stopped) == ["mcp", "ttic"]
    assert report.timed_out == ()
    assert mcp_adapter.stop_returned.is_set()
    assert ttic_adapter.stop_returned.is_set()
    assert fake_atexit.unregistered == [adapter_set.stop_all]


def test_register_exit_callback_without_hook_is_noop_and_never_overwrites_request_exit(
    monkeypatch,
) -> None:
    """TR-15 (missing-hook path): without HookHandle installed, supervisor never overwrites app.request_exit."""
    # Arrange
    log: list[str] = []
    app = FakeApp(log)
    original_exit = app.request_exit
    dispatcher = GatedDispatcher(log)
    fake_atexit = FakeAtexit()
    monkeypatch.setattr(supervisor, "atexit", fake_atexit)

    # Act
    adapter_set = start_adapters(
        make_config(True, True),
        dispatcher,
        app,
        stdout=io.StringIO(),
        stderr=io.StringIO(),
        mcp_factory=lambda: GatedAdapter("mcp", log),
        ttic_factory=lambda: GatedAdapter("ttic", log),
    )
    report = adapter_set.stop_all()

    # Assert

    assert app.request_exit is original_exit
    assert adapter_set._exit_callback_registered is False
    assert fake_atexit.registered == [adapter_set.stop_all]
    assert isinstance(report, StopReport)
    assert report.timed_out == ()


@pytest.mark.flaky(reruns=3)
def test_add_exit_callback_ignores_non_callable_and_stop_all_honours_explicit_timeout_s(
    monkeypatch, capsys
) -> None:
    """TR-16: add_exit_callback ignores non-callables and stop_all(timeout_s=...) overrides ADAPTER_JOIN_TIMEOUT_S."""
    # Arrange (a)
    log: list[str] = []
    app = FakeApp(log)
    dispatcher = GatedDispatcher(log)
    handle = install(app, dispatcher)
    handle.add_exit_callback(None)
    handle.add_exit_callback("not-callable")
    handle.add_exit_callback(lambda: log.append("cb"))

    # Act (a)
    app.request_exit()
    captured = capsys.readouterr()

    # Assert (a)
    assert log == ["dispatcher.shutdown", "cb", "app.original_request_exit"]
    assert captured.err == ""

    # Arrange (b)
    monkeypatch.setattr(supervisor, "atexit", FakeAtexit())
    stuck_gate = threading.Event()
    stuck_log: list[str] = []
    stuck = GatedAdapter("mcp", stuck_log, stop_gate=stuck_gate, stop_wait_s=5.0)
    adapter_set = start_adapters(
        make_config(True, False),
        GatedDispatcher(stuck_log),
        FakeApp(stuck_log),
        stdout=io.StringIO(),
        stderr=io.StringIO(),
        mcp_factory=lambda: stuck,
    )

    try:
        # Act (b)
        t0 = time.monotonic()
        report = adapter_set.stop_all(timeout_s=0.1)
        elapsed = time.monotonic() - t0

        # Assert (b)

        assert isinstance(report, StopReport)
        assert report.timed_out == ("mcp",)
        assert elapsed < 2.9, f"Explicit timeout_s=0.1 took {elapsed:.3f}s"
        assert supervisor.ADAPTER_JOIN_TIMEOUT_S == 3.0
    finally:
        stuck_gate.set()


def test_atexit_unregister_failure_is_logged_and_report_still_returned(monkeypatch) -> None:
    """TR-17 (error path): atexit.unregister raising is logged once and StopReport is still returned."""

    class _RaisingAtexit(FakeAtexit):
        def unregister(self, fn: object) -> None:
            del fn
            raise RuntimeError("boom")

    # Arrange
    monkeypatch.setattr(supervisor, "atexit", _RaisingAtexit())
    stderr = io.StringIO()
    log: list[str] = []
    adapter_set = start_adapters(
        make_config(True, True),
        GatedDispatcher(log),
        FakeApp(log),
        stdout=io.StringIO(),
        stderr=stderr,
        mcp_factory=lambda: GatedAdapter("mcp", log),
        ttic_factory=lambda: GatedAdapter("ttic", log),
    )

    # Act
    report = adapter_set.stop_all()

    # Assert

    assert isinstance(report, StopReport)
    assert report.timed_out == ()
    assert sorted(report.stopped) == ["mcp", "ttic"]
    lines = [line for line in stderr.getvalue().splitlines() if line.strip()]
    assert lines == ["favur2048: instrumentation atexit unregister failed: RuntimeError"]
    assert adapter_set._atexit_registered is False
    assert adapter_set.stopped is True


def test_stop_all_owner_base_exception_still_wakes_waiters(monkeypatch) -> None:
    """RF-3e9545f5: owner BaseException during stop_all() still publishes StopReport and wakes waiters."""

    class _Boom(BaseException):
        pass

    class _BaseExceptionDispatcher(GatedDispatcher):
        def __init__(
            self, log: list[str], in_shutdown: threading.Event, proceed: threading.Event
        ) -> None:
            super().__init__(log)
            self._in_shutdown = in_shutdown
            self._proceed = proceed

        def shutdown(self) -> None:
            self.log.append("dispatcher.shutdown")
            self._in_shutdown.set()
            self._proceed.wait(timeout=2.0)
            raise _Boom("owner boom")

    # Arrange
    fake_atexit = FakeAtexit()
    monkeypatch.setattr(supervisor, "atexit", fake_atexit)
    log: list[str] = []
    in_shutdown = threading.Event()
    proceed = threading.Event()
    dispatcher = _BaseExceptionDispatcher(log, in_shutdown, proceed)
    adapter_set = start_adapters(
        make_config(False, False),
        dispatcher,
        FakeApp(log),
        stdout=io.StringIO(),
        stderr=io.StringIO(),
    )
    owner_box: dict[str, object] = {}
    waiter_box: dict[str, object] = {}

    def _run_owner() -> None:
        try:
            owner_box["report"] = adapter_set.stop_all()
        except BaseException as exc:  # noqa: BLE001 -- test captures BaseException
            owner_box["error"] = exc

    def _run_waiter() -> None:
        waiter_box["report"] = adapter_set.stop_all()

    owner = threading.Thread(target=_run_owner, daemon=True)
    waiter = threading.Thread(target=_run_waiter, daemon=True)

    # Act
    owner.start()
    assert in_shutdown.wait(timeout=2.0), "owner did not reach dispatcher.shutdown()"
    waiter.start()
    threading.Event().wait(0.05)
    proceed.set()
    try:
        owner.join(timeout=2.0)
        waiter.join(timeout=1.0)
        waiter_finished = not waiter.is_alive()
    finally:
        adapter_set._stop_done.set()
        waiter.join(timeout=1.0)

    # Assert
    assert not owner.is_alive()
    assert isinstance(owner_box.get("error"), _Boom)
    assert waiter_finished, "waiter thread blocked indefinitely after owner BaseException"
    assert isinstance(waiter_box.get("report"), supervisor.StopReport)
    assert adapter_set.stopped is True
