"""TTIC bridge state machine (I-16) over injected connector, sleep, clock and thread factory."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from dataclasses import dataclass
from enum import Enum

from src.instrumentation import _log
from src.instrumentation.adapters.mcp_server.server import AdapterStartError
from src.instrumentation.adapters.ttic_bridge.frames import build_register_frame, route

THREAD_NAME = "favur2048-ttic"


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
        self._state = BridgeState.IDLE
        self._reconnects_used = 0
        self._thread: object = None
        self._loop: object = None
        self._main_task: object = None
        self._ws: object = None
        self._stop_requested = False

    @property
    def state(self) -> BridgeState:
        """Return the current lifecycle state."""
        return self._state

    def __repr__(self) -> str:
        """Return a token-free repr with state name and session id."""
        return "TticBridge(state=" + str(self._state.name) + ", session_id=" + repr(self.session_id) + ")"

    def start(self) -> None:
        """Start the bridge thread with its own event loop."""
        if self._thread is not None:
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

    def _thread_main(self) -> None:
        """Own the private event loop and convert top-level failure to GAVE_UP."""
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        try:
            self._main_task = loop.create_task(self._run())
            if self._stop_requested:
                self._schedule_stop_on_loop()
            loop.run_until_complete(self._main_task)
        except asyncio.CancelledError:
            pass
        except Exception as exc:  # noqa: BLE001 -- isolation point: thread top-level boundary
            _log.emit_line(self.stderr, "ttic internal error: " + type(exc).__name__)
            if self._state not in (BridgeState.DETACHED, BridgeState.GAVE_UP, BridgeState.STOPPED):
                self._state = BridgeState.GAVE_UP
        finally:
            self._ws = None
            self._main_task = None
            self._loop = None
            try:
                loop.close()
            except Exception:  # noqa: BLE001, S110 -- isolation point: terminal teardown close
                pass

    async def _run(self) -> None:
        """Run the I-16 state machine loop."""
        while True:
            if self._stop_requested:
                self._state = BridgeState.STOPPED
                return
            outcome = await self._attempt()
            if outcome == "DETACHED":
                self._state = BridgeState.DETACHED
                return
            if outcome == "GAVE_UP":
                self._state = BridgeState.GAVE_UP
                return
            if outcome == "STOPPED":
                self._state = BridgeState.STOPPED
                return
            if self._reconnects_used == 0:
                self._state = BridgeState.RECONNECTING
                await self._sleep(self.limits.TTIC_RECONNECT_DELAY_S)
                self._reconnects_used = 1
                continue
            _log.emit_line(self.stderr, "ttic disconnected; giving up")
            self._state = BridgeState.GAVE_UP
            return

    async def _attempt(self) -> str:
        """Run one connection lifetime; close the socket on every exit."""
        self._state = BridgeState.CONNECTING
        try:
            cm = self.connector(  # type: ignore[operator]
                self.url,
                open_timeout=self.limits.TTIC_OPEN_TIMEOUT_S,
                max_size=self.limits.TRANSPORT_MAX_BYTES,
                close_timeout=self.limits.TTIC_CLOSE_TIMEOUT_S,
            )
            ws = await cm.__aenter__()
        except Exception as exc:  # noqa: BLE001 -- isolation point: connection boundary
            _log.emit_line(self.stderr, "ttic unavailable: connect failed (" + type(exc).__name__ + ")")
            return "GAVE_UP"
        self._ws = ws
        try:
            self._state = BridgeState.REGISTERING
            frame = build_register_frame(self.session_id, self.token)
            try:
                await ws.send(json.dumps(frame))
            except Exception as exc:  # noqa: BLE001 -- isolation point: send boundary
                _log.emit_line(self.stderr, "ttic unavailable: connect failed (" + type(exc).__name__ + ")")
                return "GAVE_UP"
            result = await self._await_register_response(ws)
            if result["kind"] == "timeout":
                _log.emit_line(self.stderr, "ttic unavailable: registration timed out")
                return "GAVE_UP"
            if result["kind"] == "closed":
                _log.emit_line(self.stderr, "ttic unavailable: registration rejected (" + str(result["code"]) + ")")
                return "GAVE_UP"
            parsed = parse_json(result["raw"])
            if not isinstance(parsed, dict):
                _log.emit_line(self.stderr, "ttic unavailable: registration rejected (invalid)")
                return "GAVE_UP"
            if "error" in parsed:
                error = parsed.get("error")
                code = error.get("code") if isinstance(error, dict) else None
                _log.emit_line(self.stderr, "ttic unavailable: registration rejected (" + str(code) + ")")
                return "GAVE_UP"
            self._state = BridgeState.SERVING
            while True:
                try:
                    message = await ws.recv()
                except Exception as exc:  # noqa: BLE001 -- isolation point: recv boundary
                    code = close_code(exc)
                    if code == 1000:
                        return "DETACHED"
                    return "TRANSIENT"
                try:
                    response = await asyncio.to_thread(route, message, self._submit, stderr=self.stderr)
                except Exception as exc:  # noqa: BLE001 -- isolation point: dispatch boundary
                    _log.emit_line(self.stderr, "ttic internal error: " + type(exc).__name__)
                    continue
                if response is None:
                    continue
                try:
                    await ws.send(json.dumps(response))
                except Exception as exc:  # noqa: BLE001 -- isolation point: send boundary
                    code = close_code(exc)
                    if code == 1000:
                        return "DETACHED"
                    return "TRANSIENT"
        finally:
            self._ws = None
            try:
                await ws.close(code=1001 if self._stop_requested else 1000)
            except Exception:  # noqa: BLE001, S110 -- isolation point: terminal teardown close
                pass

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
        """Shut down idempotently with a bounded join."""
        if self._state == BridgeState.STOPPED:
            return
        self._stop_requested = True
        self._schedule_stop_on_loop()
        thread = self._thread
        if thread is not None and thread.is_alive():  # type: ignore[union-attr]
            thread.join(self.limits.ADAPTER_JOIN_TIMEOUT_S)  # type: ignore[union-attr]
            if thread.is_alive():  # type: ignore[union-attr]
                _log.emit_line(self.stderr, "ttic stop timed out")
        self._state = BridgeState.STOPPED

    def _schedule_stop_on_loop(self) -> None:
        """Schedule cancellation of the run task on the loop thread."""
        loop = self._loop
        if loop is None or not loop.is_running():  # type: ignore[union-attr]
            return
        try:
            loop.call_soon_threadsafe(self._cancel_main_task)  # type: ignore[union-attr]
        except RuntimeError:
            pass

    def _cancel_main_task(self) -> None:
        """Cancel the run task; socket close happens in _attempt finally."""
        task = self._main_task
        if task is not None and not task.done():  # type: ignore[union-attr]
            task.cancel()  # type: ignore[union-attr]
