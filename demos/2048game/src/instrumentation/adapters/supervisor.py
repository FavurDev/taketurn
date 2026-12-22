"""Adapter supervisor (I-13, I-18, ADR-310). Stdlib plus _log and _errors only."""

from __future__ import annotations

import atexit
import sys
import threading
import time
from dataclasses import dataclass

from src.instrumentation import _log
from src.instrumentation.adapters._errors import AdapterStartError

ADAPTER_JOIN_TIMEOUT_S: float = 3.0
STOP_HELPER_THREAD_PREFIX = "favur2048-stop-"

__all__ = ["ADAPTER_JOIN_TIMEOUT_S", "AdapterSet", "StopReport", "start_adapters"]


@dataclass(frozen=True)
class StopReport:
    """Immutable stop summary shared across all concurrent stop_all() callers."""

    stopped: tuple[str, ...]
    timed_out: tuple[str, ...]
    elapsed_s: float


def _scrub(reason: str, token: str | None) -> str:
    """Replace the token with *** when present."""
    text = str(reason)
    if isinstance(token, str) and token and token in text:
        text = text.replace(token, "***")
    return text


def _default_mcp_factory(
    config: object, dispatcher: object, stdout: object, stderr: object
) -> object:
    """Build a zero-arg closure constructing the MCP adapter lazily."""

    def _factory():
        from src.instrumentation.adapters.mcp_server.server import McpServerAdapter

        return McpServerAdapter(
            dispatcher, host=config.mcp_host, port=config.mcp_port, stdout=stdout, stderr=stderr
        )

    return _factory


def _default_ttic_factory(config: object, dispatcher: object, stderr: object) -> object:
    """Build a zero-arg closure constructing the TTIC bridge lazily."""

    def _factory():
        from src.instrumentation.adapters.ttic_bridge import TticBridge

        return TticBridge(
            dispatcher,
            url=config.ttic_url,
            token=config.ttic_token,
            session_id=config.ttic_session,
            stderr=stderr,
        )

    return _factory


class AdapterSet:
    """Hold started adapters in start order with bounded idempotent stop."""

    def __init__(
        self,
        config: object,
        dispatcher: object,
        app: object | None,
        *,
        stdout: object,
        stderr: object,
        token: str | None = None,
    ) -> None:
        """Store collaborators and initialise stop state."""
        self.config = config
        self.dispatcher = dispatcher
        self._app = app
        self._stdout = stdout
        self._stderr = stderr
        self.adapters: list = []
        self._stopped = False
        self._lock = threading.Lock()
        self._token = token
        self._exit_called = False
        self._atexit_registered = False
        self._stop_started = False
        self._stop_owner_ident: int | None = None
        self._stop_done = threading.Event()
        self._stop_report: StopReport | None = None
        self._exit_callback_registered = False

    @property
    def names(self) -> tuple[str, ...]:
        """Return adapter names in start order."""
        return tuple(name for name, _ in self.adapters)

    @property
    def stopped(self) -> bool:
        """Return True once stop_all has run."""
        return self._stopped

    def _start_one(self, name: str, factory: object) -> None:
        """Start one adapter; on failure emit one token-free line."""
        adapter = None
        try:
            adapter = factory()
            adapter.start()
        except (
            AdapterStartError
        ) as exc:  # I-13 isolation point: supervisor never raises to activate().
            reason = exc.reason if isinstance(exc.reason, str) and exc.reason else str(exc)
            _log.emit_line(self._stderr, name + " unavailable: " + _scrub(reason, self._token))
            if adapter is not None:
                try:
                    adapter.stop()
                except Exception:
                    pass
            return
        except Exception as exc:  # I-13 isolation point: token-free class-name-only diagnostic.
            _log.emit_line(self._stderr, name + " unavailable: " + type(exc).__name__)
            if adapter is not None:
                try:
                    adapter.stop()
                except Exception:
                    pass
            return
        with self._lock:
            self.adapters.append((name, adapter))

    def _stop_adapters_parallel(
        self, items: tuple[tuple[str, object], ...], deadline: float
    ) -> tuple[tuple[str, ...], tuple[str, ...]]:
        """Stop all adapters concurrently under one shared deadline.

        Args:
            items: Snapshot of (name, adapter) pairs in start order.
            deadline: Monotonic timestamp bounding all helper joins.

        Returns:
            Tuple of (stopped_names, timed_out_names) in reverse start order.
        """
        helpers: list[tuple[str, threading.Thread | None, dict]] = []
        for name, adapter in reversed(items):
            outcome: dict = {}

            def _runner(target: object = adapter, box: dict = outcome) -> None:
                try:
                    target.stop()
                except Exception as exc:  # noqa: BLE001 -- I-13 isolation point: never raises.
                    box["error"] = exc

            helper = threading.Thread(
                target=_runner, name=STOP_HELPER_THREAD_PREFIX + name, daemon=True
            )
            try:
                helper.start()
                helpers.append((name, helper, outcome))
            except Exception:  # noqa: BLE001 -- I-13 isolation point: fallback to direct stop.
                try:
                    adapter.stop()
                except Exception as stop_exc:  # noqa: BLE001
                    outcome["error"] = stop_exc
                helpers.append((name, None, outcome))

        stopped: list[str] = []
        timed_out: list[str] = []
        for name, helper, outcome in helpers:
            if helper is not None:
                remaining = deadline - time.monotonic()
                if remaining < 0.0:
                    remaining = 0.0
                helper.join(remaining)
                if helper.is_alive():
                    _log.emit_line(self._stderr, name + " stop timed out")
                    timed_out.append(name)
                    continue
            if outcome.get("error") is not None:
                _log.emit_line(
                    self._stderr, name + " stop failed: " + type(outcome["error"]).__name__
                )
                timed_out.append(name)
            else:
                stopped.append(name)
        return (tuple(stopped), tuple(timed_out))

    def _register_exit_callback(self) -> None:
        """Register _handle_exit on the installed HookHandle without overwriting app.request_exit."""
        if self._app is None:
            return
        if self._exit_callback_registered:
            return
        current_exit = getattr(self._app, "request_exit", None)
        hook = getattr(current_exit, "_favur_handle", None)
        if hook is None:
            return
        add = getattr(hook, "add_exit_callback", None)
        if not callable(add):
            return
        add(self._handle_exit)
        with self._lock:
            self._exit_callback_registered = True

    def _handle_exit(self) -> None:
        """Single-shot exit callback registered on HookHandle."""
        with self._lock:
            if self._exit_called:
                return
            self._exit_called = True
        try:
            self.stop_all()
        except Exception as exc:  # noqa: BLE001 -- I-13 isolation point: never raises.
            _log.emit_line(self._stderr, "exit stop failed: " + type(exc).__name__)

    def stop_all(self, timeout_s: float | None = None) -> StopReport:
        """Shut down dispatcher, stop adapters in parallel, and return a shared StopReport.

        Args:
            timeout_s: Optional join budget in seconds; defaults to ADAPTER_JOIN_TIMEOUT_S
                read at call time when None.

        Returns:
            Shared StopReport describing stopped and timed-out adapters.
        """
        current_ident = threading.get_ident()
        with self._lock:
            if not self._stop_started:
                self._stop_started = True
                self._stop_owner_ident = current_ident
                owner = True
                owner_ident = current_ident
            else:
                owner = False
                owner_ident = self._stop_owner_ident

        if not owner:
            if current_ident == owner_ident and not self._stop_done.is_set():
                return StopReport(stopped=(), timed_out=(), elapsed_s=0.0)
            self._stop_done.wait()
            with self._lock:
                report = self._stop_report
            return (
                report
                if report is not None
                else StopReport(stopped=(), timed_out=(), elapsed_s=0.0)
            )

        budget = timeout_s if timeout_s is not None else ADAPTER_JOIN_TIMEOUT_S
        start = time.monotonic()
        deadline = start + budget
        stopped: tuple[str, ...] = ()
        timed_out: tuple[str, ...] = ()
        should_unregister = False

        try:
            try:
                self.dispatcher.shutdown()
            except Exception as exc:  # noqa: BLE001 -- I-13 isolation point: never raises.
                _log.emit_line(self._stderr, "dispatcher shutdown failed: " + type(exc).__name__)

            with self._lock:
                items = tuple(self.adapters)

            stopped, timed_out = self._stop_adapters_parallel(items, deadline)
        finally:
            report = StopReport(
                stopped=stopped, timed_out=timed_out, elapsed_s=time.monotonic() - start
            )
            with self._lock:
                if self._stop_report is None:
                    self._stop_report = report
                self._stopped = True
                if not timed_out and self._atexit_registered:
                    self._atexit_registered = False
                    should_unregister = True
                else:
                    should_unregister = False
                self._stop_done.set()

            if should_unregister:
                try:
                    atexit.unregister(self.stop_all)
                except Exception as exc:  # noqa: BLE001 -- I-13 isolation point: never raises.
                    _log.emit_line(self._stderr, "atexit unregister failed: " + type(exc).__name__)

        return report


def start_adapters(
    config: object,
    dispatcher: object,
    app: object | None,
    *,
    stdout: object | None = None,
    stderr: object | None = None,
    mcp_factory: object | None = None,
    ttic_factory: object | None = None,
) -> AdapterSet:
    """Start MCP then TTIC adapters; never raise to the caller."""
    if stdout is None:
        stdout = sys.stdout
    if stderr is None:
        stderr = sys.stderr
    token = getattr(config, "ttic_token", None)
    adapter_set = AdapterSet(config, dispatcher, app, stdout=stdout, stderr=stderr, token=token)
    try:
        if config.mcp_enabled:
            factory = (
                mcp_factory
                if mcp_factory is not None
                else _default_mcp_factory(config, dispatcher, stdout, stderr)
            )
            adapter_set._start_one("mcp", factory)
        if config.ttic_enabled:
            factory = (
                ttic_factory
                if ttic_factory is not None
                else _default_ttic_factory(config, dispatcher, stderr)
            )
            adapter_set._start_one("ttic", factory)
        adapter_set._register_exit_callback()
        with adapter_set._lock:
            already_registered = adapter_set._atexit_registered
        if not already_registered:
            atexit.register(adapter_set.stop_all)
            with adapter_set._lock:
                adapter_set._atexit_registered = True
    except Exception as exc:  # I-13 isolation point: start_adapters never raises to activate().
        _log.emit_line(stderr, "adapters unavailable: " + type(exc).__name__)
    return adapter_set
