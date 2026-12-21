"""TTIC bridge state machine (I-16) over injected connector, sleep, clock and thread factory.

Lifecycle hardening (ADR-402/ADR-404): every `_state` write goes through the
lock-guarded `_transition` table whose terminal states (`STOPPED`, `FAILED`) are
absorbing; teardown is ordered and bounded; every send and close is bounded by an
existing `AdapterLimits` constant; frame dispatch runs on a dedicated bounded
executor so the event loop keeps answering frames during a slow dispatch; and the
register reply is validated strictly before the bridge enters `SERVING`.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import json
import threading
import time
from dataclasses import dataclass
from enum import Enum

from src.instrumentation import _log
from src.instrumentation.adapters._errors import AdapterStartError
from src.instrumentation.adapters.ttic_bridge.frames import build_register_frame, route

THREAD_NAME = "favur2048-ttic"
DISPATCH_THREAD_PREFIX = "favur2048-ttic-dispatch"
DISPATCH_MAX_WORKERS = 4

# Three-valued result of a bounded send. Plain strings keep the module stdlib-only
# and avoid introducing a new exception type.
OK = "OK"
TIMEOUT = "TIMEOUT"
ERROR = "ERROR"


@dataclass(frozen=True)
class AdapterLimits:
    """Immutable limit constants for the bridge."""

    INBOUND_MAX_BYTES: int = 65536
    TRANSPORT_MAX_BYTES: int = 1048576
    TTIC_OPEN_TIMEOUT_S: float = 5.0
    TTIC_REGISTER_TIMEOUT_S: float = 5.0
    TTIC_CLOSE_TIMEOUT_S: float = 2.0
    TTIC_RECONNECT_DELAY_S: float = 0.5
    ADAPTER_JOIN_TIMEOUT_S: float = 3.0
    TTIC_REGISTER_POLL_S: float = 0.1


class BridgeState(Enum):
    """I-16 lifecycle states."""

    IDLE = "IDLE"
    CONNECTING = "CONNECTING"
    REGISTERING = "REGISTERING"
    SERVING = "SERVING"
    RECONNECTING = "RECONNECTING"
    DETACHED = "DETACHED"
    GAVE_UP = "GAVE_UP"
    STOPPED = "STOPPED"
    FAILED = "FAILED"


# Absorbing terminal states: once reached, no later transition may overwrite them.
TERMINAL_STATES = frozenset({BridgeState.STOPPED, BridgeState.FAILED})


def close_code(exc: BaseException) -> int | None:
    """Extract a websockets 13.x close code without importing websockets.

    Args:
        exc: Exception raised by the socket.

    Returns:
        Integer close code, or None when not a connection close.
    """
    rcvd = getattr(exc, "rcvd", None)
    code = getattr(rcvd, "code", None)
    if isinstance(code, int):
        return code
    sent = getattr(exc, "sent", None)
    code = getattr(sent, "code", None)
    if isinstance(code, int):
        return code
    return None


def parse_json(raw: object) -> object | None:
    """Parse JSON, returning None on any failure.

    Args:
        raw: Raw frame text.

    Returns:
        Parsed value, or None on failure.
    """
    try:
        return json.loads(raw)  # type: ignore[arg-type]
    except Exception:  # noqa: BLE001 -- isolation point: JSON parse boundary
        return None


class TticBridge:
    """Game-side TTIC bridge: connect, register, serve, reconnect once."""

    def __init__(
        self,
        dispatcher: object,
        *,
        url: str,
        token: str,
        session_id: str,
        stderr: object,
        connector: object = None,
        sleep: object = asyncio.sleep,
        clock: object = time.monotonic,
        thread_factory: object = threading.Thread,
        limits: AdapterLimits | None = None,
        dispatch_executor_factory: object = None,
    ) -> None:
        """Store injected doubles; start no thread, socket or loop.

        Args:
            dispatcher: Frozen dispatcher with submit(name, params, kind=...).
            url: TTIC server URL.
            token: Bearer token (never logged or repr'd).
            session_id: Configured session identifier.
            stderr: Diagnostics stream.
            connector: Injected websockets connector or None for lazy import.
            sleep: Injected async sleep callable.
            clock: Injected monotonic clock callable.
            thread_factory: Injected thread factory.
            limits: Immutable limit constants.
            dispatch_executor_factory: Optional zero-argument factory returning the
                dispatch executor (must expose submit/shutdown). Defaults to a bounded
                ThreadPoolExecutor created on the loop thread.
        """
        self.dispatcher = dispatcher
        self.url = url
        self.token = token
        self.session_id = session_id
        self.stderr = stderr
        self.connector = connector
        self.sleep = sleep
        self.clock = clock
        self.thread_factory = thread_factory
        self.limits = limits if limits is not None else AdapterLimits()
        self.dispatch_executor_factory = dispatch_executor_factory
        self._lock = threading.RLock()
        self._state = BridgeState.IDLE
        self._reconnects_used = 0
        self._thread: object = None
        self._loop: object = None
        self._main_task: object = None
        self._ws: object = None
        self._dispatch_executor: object = None
        self._stop_requested = False
        self._frame_outcome: str | None = None
        self._last_send_error_name = ""
        self._refused_writes = 0
        self._teardown_steps: list[str] = []

    @property
    def state(self) -> BridgeState:
        """Return the current lifecycle state."""
        with self._lock:
            return self._state

    @property
    def refused_writes(self) -> int:
        """Return the count of refused transition attempts."""
        with self._lock:
            return self._refused_writes

    @property
    def teardown_steps(self) -> tuple[str, ...]:
        """Return the ordered teardown step names recorded so far."""
        with self._lock:
            return tuple(self._teardown_steps)

    def __repr__(self) -> str:
        """Return a token-free repr with state name and session id."""
        return (
            "TticBridge(state="
            + str(self.state.name)
            + ", session_id="
            + repr(self.session_id)
            + ")"
        )

    def _transition(self, expected: object, new: BridgeState) -> bool:
        """Apply one guarded state transition.

        Args:
            expected: None for any non-terminal state, a BridgeState, or an iterable
                of BridgeState values the current state must match.
            new: Target state.

        Returns:
            True when the transition was applied, False when it was refused.
        """
        with self._lock:
            current = self._state
            if current in TERMINAL_STATES:
                self._refused_writes += 1
                return False
            if expected is not None:
                if isinstance(expected, BridgeState):
                    allowed = (expected,)
                else:
                    allowed = tuple(expected)  # type: ignore[arg-type]
                if current not in allowed:
                    self._refused_writes += 1
                    return False
            self._state = new
            return True

    def _record_teardown_step(self, step: str) -> None:
        """Append one teardown step name under the lock."""
        with self._lock:
            self._teardown_steps.append(step)

    def _stop_is_requested(self) -> bool:
        """Return the stop flag under the lock."""
        with self._lock:
            return self._stop_requested

    def _record_frame_outcome(self, outcome: str) -> None:
        """Record the first frame-task outcome for the receive loop."""
        with self._lock:
            if self._frame_outcome is None:
                self._frame_outcome = outcome

    def _take_frame_outcome(self) -> str | None:
        """Consume the recorded frame-task outcome, if any."""
        with self._lock:
            outcome = self._frame_outcome
            self._frame_outcome = None
            return outcome

    def start(self) -> None:
        """Start the bridge thread with its own event loop."""
        with self._lock:
            if self._thread is not None:
                return
            if self._state in TERMINAL_STATES:
                return
            if self.connector is None:
                try:
                    import websockets.asyncio.client as ws_client
                except ImportError:
                    raise AdapterStartError("websockets not installed") from None
                self.connector = ws_client.connect
            thread = self.thread_factory(target=self._thread_main, name=THREAD_NAME, daemon=False)  # type: ignore[operator]
            self._thread = thread
        thread.start()

    def _build_dispatch_executor(self) -> object:
        """Build the dedicated bounded dispatch executor on the loop thread."""
        if self.dispatch_executor_factory is not None:
            return self.dispatch_executor_factory()  # type: ignore[operator]
        return concurrent.futures.ThreadPoolExecutor(
            max_workers=DISPATCH_MAX_WORKERS,
            thread_name_prefix=DISPATCH_THREAD_PREFIX,
        )

    def _thread_main(self) -> None:
        """Own the private event loop, run the state machine and tear down in order."""
        loop = asyncio.new_event_loop()
        with self._lock:
            self._loop = loop
        asyncio.set_event_loop(loop)
        executor: object = None
        try:
            executor = self._build_dispatch_executor()
            _log.emit_line(self.stderr, "TTIC_BRIDGE=started")
            with self._lock:
                self._dispatch_executor = executor
                self._main_task = loop.create_task(self._run())
            if self._stop_is_requested():
                self._schedule_stop_on_loop()
            loop.run_until_complete(self._main_task)
        except asyncio.CancelledError:
            self._transition(None, BridgeState.STOPPED)
        except Exception as exc:  # noqa: BLE001 -- isolation point: thread top-level boundary
            _log.emit_line(self.stderr, "ttic internal error: " + type(exc).__name__)
            self._transition(None, BridgeState.GAVE_UP)
        finally:
            self._teardown(loop, executor)

    def _teardown(self, loop: asyncio.AbstractEventLoop, executor: object) -> None:
        """Shut down the dispatch executor, asyncgens and default executor, then close the loop.

        Order is test-observable through `teardown_steps`: the executor is shut down
        first (non-blocking so a gated dispatch cannot stall stop()), then asyncgens,
        then the default executor, then the loop is closed and `_loop` cleared.
        """
        if executor is not None:
            try:
                executor.shutdown(wait=False, cancel_futures=True)  # type: ignore[union-attr]
            except Exception:  # noqa: BLE001, S110 -- isolation point: terminal teardown
                pass
            self._record_teardown_step("dispatch_executor_shutdown")
        try:
            loop.run_until_complete(loop.shutdown_asyncgens())
        except Exception:  # noqa: BLE001, S110 -- isolation point: terminal teardown
            pass
        self._record_teardown_step("asyncgens_shutdown")
        try:
            loop.run_until_complete(loop.shutdown_default_executor())
        except Exception:  # noqa: BLE001, S110 -- isolation point: terminal teardown
            pass
        self._record_teardown_step("default_executor_shutdown")
        with self._lock:
            self._ws = None
            self._main_task = None
            self._dispatch_executor = None
        try:
            loop.close()
        except Exception:  # noqa: BLE001, S110 -- isolation point: terminal teardown close
            pass
        self._record_teardown_step("loop_closed")
        with self._lock:
            self._loop = None

    async def _run(self) -> None:
        """Run the I-16 state machine loop over the guarded transition table."""
        while True:
            if self._stop_is_requested():
                self._transition(None, BridgeState.STOPPED)
                return
            outcome = await self._attempt()
            if outcome == "DETACHED":
                self._transition(None, BridgeState.DETACHED)
                return
            if outcome == "GAVE_UP":
                self._transition(None, BridgeState.GAVE_UP)
                return
            if outcome == "FAILED":
                self._transition(None, BridgeState.FAILED)
                return
            if outcome == "STOPPED":
                self._transition(None, BridgeState.STOPPED)
                return
            if self._reconnects_used == 0:
                if not self._transition(None, BridgeState.RECONNECTING):
                    return
                await self._sleep(self.limits.TTIC_RECONNECT_DELAY_S)
                self._reconnects_used = 1
                continue
            _log.emit_line(self.stderr, "ttic disconnected; giving up")
            self._transition(None, BridgeState.GAVE_UP)
            return

    async def _attempt(self) -> str:
        """Run one connection lifetime; close the socket on every exit.

        Returns:
            One of "STOPPED", "GAVE_UP", "FAILED", "DETACHED" or "TRANSIENT".
        """
        if self._stop_is_requested():
            return "STOPPED"
        if not self._transition(None, BridgeState.CONNECTING):
            return "STOPPED"
        try:
            connector_call = self.connector(  # type: ignore[operator]
                self.url,
                open_timeout=self.limits.TTIC_OPEN_TIMEOUT_S,
                max_size=self.limits.TRANSPORT_MAX_BYTES,
                close_timeout=self.limits.TTIC_CLOSE_TIMEOUT_S,
            )
        except Exception as exc:  # noqa: BLE001 -- isolation point: connection boundary
            _log.emit_line(
                self.stderr, "ttic unavailable: connect failed (" + type(exc).__name__ + ")"
            )
            return "GAVE_UP"
        try:
            async with connector_call as ws:
                with self._lock:
                    self._ws = ws
                try:
                    if not self._transition(BridgeState.CONNECTING, BridgeState.REGISTERING):
                        return "STOPPED"
                    frame = build_register_frame(self.session_id, self.token)
                    sent = await self._bounded_send(
                        ws, json.dumps(frame), self.limits.TTIC_REGISTER_TIMEOUT_S
                    )
                    if sent == TIMEOUT:
                        _log.emit_line(self.stderr, "ttic unavailable: send timed out")
                        return "GAVE_UP"
                    if sent == ERROR:
                        _log.emit_line(
                            self.stderr,
                            "ttic unavailable: connect failed (" + self._last_send_error() + ")",
                        )
                        return "GAVE_UP"
                    result = await self._await_register_response(ws)
                    if result["kind"] == "timeout":
                        _log.emit_line(self.stderr, "ttic unavailable: registration timed out")
                        return "GAVE_UP"
                    if result["kind"] == "closed":
                        _log.emit_line(
                            self.stderr,
                            "ttic unavailable: registration rejected (" + str(result["code"]) + ")",
                        )
                        return "GAVE_UP"
                    ok, reason = self._validate_register_reply(result["raw"], expected_id=1)
                    if not ok:
                        _log.emit_line(
                            self.stderr, "ttic unavailable: registration rejected (" + reason + ")"
                        )
                        return "FAILED"
                    if not self._transition(BridgeState.REGISTERING, BridgeState.SERVING):
                        return "STOPPED"
                    return await self._serve_loop(ws)
                finally:
                    with self._lock:
                        self._ws = None
                    await self._bounded_close(ws, 1001 if self._stop_is_requested() else 1000)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 -- isolation point: connection boundary
            _log.emit_line(
                self.stderr, "ttic unavailable: connect failed (" + type(exc).__name__ + ")"
            )
            return "GAVE_UP"

    async def _serve_loop(self, ws: object) -> str:
        """Read frames and dispatch each on its own task so a slow dispatch cannot block the loop.

        Args:
            ws: Connected fake or real websocket.

        Returns:
            One of "STOPPED", "DETACHED" or "TRANSIENT".
        """
        loop = asyncio.get_running_loop()
        tasks: set[asyncio.Task] = set()
        try:
            while True:
                if self._stop_is_requested():
                    return "STOPPED"
                try:
                    message = await ws.recv()  # type: ignore[union-attr]
                except Exception as exc:  # noqa: BLE001 -- isolation point: recv boundary
                    recorded = self._take_frame_outcome()
                    if recorded is not None:
                        return recorded
                    code = close_code(exc)
                    if code == 1000:
                        return "DETACHED"
                    return "TRANSIENT"
                task = loop.create_task(self._handle_frame(ws, message))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
        finally:
            pending = list(tasks)
            for task in pending:
                task.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

    async def _handle_frame(self, ws: object, message: object) -> None:
        """Route one frame off the loop and send its response, bounded by the close budget.

        Args:
            ws: Connected fake or real websocket.
            message: Raw inbound frame.
        """
        loop = asyncio.get_running_loop()
        with self._lock:
            executor = self._dispatch_executor
        if executor is None:
            return
        try:
            response = await loop.run_in_executor(executor, self._route_off_loop, message)  # type: ignore[arg-type]
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 -- isolation point: dispatch boundary
            _log.emit_line(self.stderr, "ttic internal error: " + type(exc).__name__)
            return
        if response is None:
            return
        sent = await self._bounded_send(ws, json.dumps(response), self.limits.TTIC_CLOSE_TIMEOUT_S)
        if sent == OK:
            return
        if sent == TIMEOUT:
            _log.emit_line(self.stderr, "ttic unavailable: send timed out")
            self._record_frame_outcome("TRANSIENT")
        else:
            self._record_frame_outcome("TRANSIENT")
        await self._bounded_close(ws, 1001 if self._stop_is_requested() else 1000)

    def _route_off_loop(self, message: object) -> dict | None:
        """Executor entry point: route one frame with the frozen submit callable.

        Args:
            message: Raw inbound frame.

        Returns:
            Response dict, or None for a notification.
        """
        return route(message, self._submit, stderr=self.stderr)

    async def _bounded_send(self, ws: object, text: str, timeout_s: float) -> str:
        """Send one text frame bounded by an existing timeout constant.

        Args:
            ws: Connected fake or real websocket.
            text: Text frame to send.
            timeout_s: Existing AdapterLimits constant bounding the send.

        Returns:
            OK, TIMEOUT or ERROR.
        """
        try:
            await asyncio.wait_for(ws.send(text), timeout=timeout_s)  # type: ignore[union-attr]
            return OK
        except TimeoutError:
            return TIMEOUT
        except Exception as exc:  # noqa: BLE001 -- isolation point: send boundary
            with self._lock:
                self._last_send_error_name = type(exc).__name__
            return ERROR

    def _last_send_error(self) -> str:
        """Return the type name of the last failed send."""
        with self._lock:
            return self._last_send_error_name

    async def _bounded_close(self, ws: object, code: int) -> None:
        """Close the socket bounded by the existing close timeout constant.

        Args:
            ws: Connected fake or real websocket.
            code: WebSocket close code.
        """
        try:
            await asyncio.wait_for(ws.close(code=code), timeout=self.limits.TTIC_CLOSE_TIMEOUT_S)  # type: ignore[union-attr]
        except Exception:  # noqa: BLE001, S110 -- isolation point: terminal teardown close
            pass

    def _validate_register_reply(self, raw: object, expected_id: int) -> tuple[bool, str]:
        """Validate the register reply against the strict accepted shape.

        Args:
            raw: Raw reply frame text.
            expected_id: Request id the reply must echo.

        Returns:
            (True, "") when accepted, otherwise (False, reason) with a fixed
            token-free reason vocabulary.
        """
        parsed = parse_json(raw)
        if not isinstance(parsed, dict):
            return (False, "invalid")
        if parsed.get("jsonrpc") != "2.0":
            return (False, "jsonrpc")
        reply_id = parsed.get("id")
        if isinstance(reply_id, bool) or reply_id != expected_id:
            return (False, "id")
        if "error" in parsed:
            error = parsed.get("error")
            code = error.get("code") if isinstance(error, dict) else None
            return (False, str(code))
        result = parsed.get("result")
        if not isinstance(result, dict):
            return (False, "result")
        if result.get("status") != "registered":
            return (False, "status")
        version = result.get("protocolVersion")
        if isinstance(version, bool) or not isinstance(version, int) or version != 1:
            return (False, "protocolVersion")
        return (True, "")

    async def _await_register_response(self, ws: object) -> dict:
        """Wait for the register response within the injected-clock deadline.

        Args:
            ws: Connected fake or real websocket.

        Returns:
            Dict with kind response/timeout/closed.
        """
        deadline = self.clock() + self.limits.TTIC_REGISTER_TIMEOUT_S  # type: ignore[operator]
        while True:
            remaining = deadline - self.clock()  # type: ignore[operator]
            if remaining <= 0:
                return {"kind": "timeout"}
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=remaining)  # type: ignore[union-attr]
            except TimeoutError:
                await self._sleep(self.limits.TTIC_REGISTER_POLL_S)
                continue
            except Exception as exc:  # noqa: BLE001 -- isolation point: recv boundary
                return {"kind": "closed", "code": close_code(exc)}
            return {"kind": "response", "raw": raw}

    def _submit(self, name: str, params: object, kind: str) -> object:
        """Forward to the dispatcher with the frozen default timeout.

        Args:
            name: Tool name or resource URI.
            params: Arguments dict or None for resources.
            kind: Dispatch kind string.

        Returns:
            CallOutcome dict.
        """
        return self.dispatcher.submit(name, params, kind=kind)  # type: ignore[union-attr]

    async def _sleep(self, delay: float) -> None:
        """Await the injected sleep callable.

        Args:
            delay: Seconds to wait.
        """
        await self.sleep(delay)  # type: ignore[operator]

    def stop(self) -> None:
        """Shut down idempotently with a bounded join.

        Claims STOPPED before joining so a later worker transition is refused by the
        transition table. A bridge already in FAILED keeps FAILED (absorbing) while
        still performing the full teardown.
        """
        with self._lock:
            self._stop_requested = True
            thread = self._thread
            if self._state not in TERMINAL_STATES:
                self._transition(None, BridgeState.STOPPED)
        self._schedule_stop_on_loop()
        if thread is not None and thread.is_alive():  # type: ignore[union-attr]
            thread.join(self.limits.ADAPTER_JOIN_TIMEOUT_S)  # type: ignore[union-attr]
            if thread.is_alive():  # type: ignore[union-attr]
                _log.emit_line(self.stderr, "ttic stop timed out")

    def _schedule_stop_on_loop(self) -> None:
        """Schedule cancellation of the run task on the loop thread.

        Works whether or not the loop is already running: call_soon_threadsafe on a
        not-yet-running loop queues the callback for the first loop turn.
        """
        with self._lock:
            loop = self._loop
        if loop is None or loop.is_closed():  # type: ignore[union-attr]
            return
        try:
            loop.call_soon_threadsafe(self._cancel_main_task)  # type: ignore[union-attr]
        except RuntimeError:
            pass

    def _cancel_main_task(self) -> None:
        """Cancel the run task; socket close happens in _attempt finally."""
        with self._lock:
            task = self._main_task
        if task is not None and not task.done():  # type: ignore[union-attr]
            task.cancel()  # type: ignore[union-attr]
