"""Adapter supervisor (I-13, I-18, ADR-310). Stdlib plus _log and _errors only."""

from __future__ import annotations

import atexit
import sys
import threading

from src.instrumentation import _log
from src.instrumentation.adapters._errors import AdapterStartError

ADAPTER_JOIN_TIMEOUT_S: float = 3.0
STOP_HELPER_THREAD_PREFIX = "favur2048-stop-"

__all__ = ["ADAPTER_JOIN_TIMEOUT_S", "AdapterSet", "start_adapters"]


def _scrub(reason: str, token: str | None) -> str:
    """Replace the token with *** when present."""
    text = str(reason)
    if isinstance(token, str) and token and token in text:
        text = text.replace(token, "***")
    return text


def _default_mcp_factory(config: object, dispatcher: object, stdout: object, stderr: object) -> object:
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
            dispatcher, url=config.ttic_url, token=config.ttic_token,
            session_id=config.ttic_session, stderr=stderr,
        )

    return _factory


class AdapterSet:
    """Hold started adapters in start order with bounded idempotent stop."""

    def __init__(self, config: object, dispatcher: object, app: object | None, *, stdout: object, stderr: object, token: str | None = None) -> None:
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
        self._prev_request_exit = None
        self._exit_called = False
        self._atexit_registered = False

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
        except AdapterStartError as exc:  # I-13 isolation point: supervisor never raises to activate().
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
        self.adapters.append((name, adapter))

    def _stop_one(self, name: str, adapter: object) -> None:
        """Stop one adapter on a daemon helper with a bounded join."""
        outcome: dict = {}

        def _runner() -> None:
            try:
                adapter.stop()
            except Exception as exc:  # I-13 isolation point: _stop_one never raises.
                outcome["error"] = exc

        helper = threading.Thread(
            target=_runner, name=STOP_HELPER_THREAD_PREFIX + name, daemon=True
        )
        try:
            helper.start()
        except Exception as exc:  # I-13 isolation point: fallback to direct stop.
            try:
                adapter.stop()
            except Exception:
                _log.emit_line(self._stderr, name + " stop failed: " + type(exc).__name__)
            return
        helper.join(ADAPTER_JOIN_TIMEOUT_S)
        if helper.is_alive():
            _log.emit_line(self._stderr, name + " stop timed out")
            return
        if outcome.get("error") is not None:
            _log.emit_line(self._stderr, name + " stop failed: " + type(outcome["error"]).__name__)

    def _chain_request_exit(self) -> None:
        """Chain stop_all in front of the hooked app.request_exit."""
        if self._app is None:
            return
        prev = getattr(self._app, "request_exit", None)
        if not callable(prev):
            return
        if getattr(prev, "_favur_adapter_set", None) is not None:
            return
        self._prev_request_exit = prev

        def exit_wrapper() -> None:
            if self._exit_called:
                return
            self._exit_called = True
            self.stop_all()
            self._prev_request_exit()

        exit_wrapper._favur_adapter_set = self  # type: ignore[attr-defined]
        self._app.request_exit = exit_wrapper

    def stop_all(self) -> None:
        """Stop adapters in reverse start order; idempotent, never raises."""
        with self._lock:
            if self._stopped:
                return
            self._stopped = True
        for name, adapter in reversed(self.adapters):
            try:
                self._stop_one(name, adapter)
            except Exception as exc:  # I-13 isolation point: stop_all never raises.
                _log.emit_line(self._stderr, name + " stop failed: " + type(exc).__name__)


def start_adapters(config: object, dispatcher: object, app: object | None, *, stdout: object | None = None, stderr: object | None = None, mcp_factory: object | None = None, ttic_factory: object | None = None) -> AdapterSet:
    """Start MCP then TTIC adapters; never raise to the caller."""
    if stdout is None:
        stdout = sys.stdout
    if stderr is None:
        stderr = sys.stderr
    token = getattr(config, "ttic_token", None)
    adapter_set = AdapterSet(config, dispatcher, app, stdout=stdout, stderr=stderr, token=token)
    try:
        if config.mcp_enabled:
            factory = mcp_factory if mcp_factory is not None else _default_mcp_factory(
                config, dispatcher, stdout, stderr)
            adapter_set._start_one("mcp", factory)
        if config.ttic_enabled:
            factory = ttic_factory if ttic_factory is not None else _default_ttic_factory(
                config, dispatcher, stderr)
            adapter_set._start_one("ttic", factory)
        adapter_set._chain_request_exit()
        if not adapter_set._atexit_registered:
            atexit.register(adapter_set.stop_all)
            adapter_set._atexit_registered = True
    except Exception as exc:  # I-13 isolation point: start_adapters never raises to activate().
        _log.emit_line(stderr, "adapters unavailable: " + type(exc).__name__)
    return adapter_set
