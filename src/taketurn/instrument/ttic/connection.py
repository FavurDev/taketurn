"""Session-bound TTIC connection correlator (stdlib only)."""

# CHANGELOG:
# - Phase 5 Sprint 3 Task 2: Created TticConnection correlator with
#   one-request-in-flight and response-wait-only timeout.
# - Phase 5 Sprint 4 Task 9: Hardened orphan/buffer release and
#   pending-Future resolution on timeout/disconnect (TD-518/519).

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Protocol, runtime_checkable

from taketurn._logging import get_logger
from taketurn.errors import (
    InstrumentTimeoutError,
    InstrumentUnavailableError,
    PayloadTooLargeError,
    ProtocolViolationError,
    ToolCallFailedError,
)
from taketurn.instrument.ttic.wire import DEFAULT_MAX_MESSAGE_BYTES, decode_frame, encode_request
from taketurn.models import ResourceKind, SessionId
from taketurn.session import ResourceLedger
from taketurn.timing import Clock, SystemClock

MAX_ORPHANED_IDS: int = 1024
MAX_BUFFERED_FRAMES: int = 1024


@runtime_checkable
class AsyncSocketLike(Protocol):
    """Protocol for abstracting the underlying async bidirectional WebSocket connection."""

    async def send_text(self, text: str) -> None:
        """Send a UTF-8 text frame."""
        ...

    async def receive_text(self) -> str | bytes:
        """Receive the next incoming frame."""
        ...

    async def close(self, code: int = 1000, reason: str = "") -> None:
        """Close the socket connection with an RFC 6455 status code."""
        ...


class TticConnection:
    """Session-bound TTIC connection correlator owning an authenticated socket."""

    def __init__(
        self,
        session_id: SessionId,
        socket: AsyncSocketLike,
        ledger: ResourceLedger | None = None,
        clock: Clock | None = None,
        max_message_bytes: int = DEFAULT_MAX_MESSAGE_BYTES,
    ) -> None:
        """Initialize connection correlator and register cleanup on ledger.

        Args:
            session_id: Target session identity bound to this connection.
            socket: Underlying transport socket.
            ledger: Optional session resource ledger for cleanup registration.
            clock: Deterministic clock seam for response timeout.
            max_message_bytes: Upper bound for incoming frame byte length.
        """
        self._session_id = session_id
        self._socket = socket
        self._ledger = ledger
        self._clock: Clock = clock if clock is not None else SystemClock()
        self._max_message_bytes = max_message_bytes
        self._lock = asyncio.Lock()
        self._next_id = 1
        self._pending_id: int | None = None
        self._pending_future: asyncio.Future[dict[str, Any]] | None = None
        self._closed = False
        self._orphaned_ids: set[int] = set()
        self._orphaned_order: deque[int] = deque()
        self._buffer: dict[int, dict[str, Any]] = {}
        self._receiver_task: asyncio.Task[None] | None = asyncio.create_task(self._receive_loop())
        if ledger is not None:
            handle = f"ttic:{session_id}"

            async def _releaser() -> None:
                await self.close(code=1000, reason="session ledger release")

            ledger.register(kind=ResourceKind.CONNECTION, handle=handle, releaser=_releaser)

    @property
    def session_id(self) -> SessionId:
        """Return the bound session id."""
        return self._session_id

    @property
    def is_closed(self) -> bool:
        """Return True if connection or underlying socket has been closed."""
        return self._closed

    async def request(
        self,
        method: str,
        params: Mapping[str, Any] | None = None,
        timeout_ms: int = 5000,
    ) -> dict[str, Any]:
        """Dispatch a single JSON-RPC 2.0 request and wait for correlated response.

        Guarantees strict FIFO ordering across callers on the same binding.
        Timeout covers response wait only, starting after FIFO lock acquisition.

        Args:
            method: JSON-RPC method name.
            params: Optional params mapping.
            timeout_ms: Response-wait timeout in milliseconds.

        Returns:
            Decoded result dictionary.

        Raises:
            InstrumentUnavailableError: On mid-call disconnect (TT-130).
            ProtocolViolationError: On malformed, unknown-id, or duplicate-id frame (TT-135).
            PayloadTooLargeError: On oversized response frame (TT-136).
            InstrumentTimeoutError: On response wait expiration (TT-137).
            ToolCallFailedError: On JSON-RPC error response from peer (TT-138).
        """
        if self._closed:
            raise InstrumentUnavailableError(
                session_id=str(self._session_id), kind="ttic", reason="Connection is closed"
            )
        async with self._lock:
            if self._closed:
                raise InstrumentUnavailableError(
                    session_id=str(self._session_id),
                    kind="ttic",
                    reason="Connection closed while queued",
                )
            req_id = self._next_id
            self._next_id += 1
            self._pending_id = req_id
            loop = asyncio.get_running_loop()
            future: asyncio.Future[dict[str, Any]] = loop.create_future()
            self._pending_future = future
            wire_text = encode_request(request_id=req_id, method=method, params=params)
            start_ms = self._clock.monotonic_ms()
            try:
                await self._socket.send_text(wire_text)
            except Exception as send_err:
                self._pending_future = None
                self._pending_id = None
                raise InstrumentUnavailableError(
                    session_id=str(self._session_id),
                    kind="ttic",
                    reason=f"Socket send failed: {send_err}",
                ) from send_err
            if req_id in self._buffer:
                buffered = self._buffer.pop(req_id)
                self._pending_future = None
                self._pending_id = None
                if "error" in buffered:
                    err = buffered["error"]
                    err_code = err.get("code", -32603) if isinstance(err, dict) else -32603
                    err_msg = (
                        err.get("message", "Tool call failed")
                        if isinstance(err, dict)
                        else "Tool call failed"
                    )
                    raise ToolCallFailedError(
                        tool_name=f"method_id_{req_id}", content=f"[{err_code}] {err_msg}"
                    )
                buffered_result: dict[str, Any] = buffered.get("result", {})
                return buffered_result
            timeout_seconds = timeout_ms / 1000.0
            try:
                result = await asyncio.wait_for(asyncio.shield(future), timeout=timeout_seconds)
                return result
            except asyncio.TimeoutError as exc:
                elapsed_ms = float(self._clock.monotonic_ms() - start_ms)
                if elapsed_ms < timeout_ms:
                    elapsed_ms = float(timeout_ms)
                if not future.done():
                    future.cancel()
                self._track_orphan(req_id)
                raise InstrumentTimeoutError(
                    operation=method, elapsed_ms=elapsed_ms, timeout_ms=timeout_ms
                ) from exc
            finally:
                self._pending_future = None
                self._pending_id = None

    async def _receive_loop(self) -> None:
        """Read frames, decode, and correlate to the active pending request."""
        logger = get_logger(str(self._session_id))
        while not self._closed:
            try:
                raw_frame: Any = await self._socket.receive_text()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                if self._closed:
                    break
                if self._pending_future is not None and not self._pending_future.done():
                    self._pending_future.set_exception(
                        InstrumentUnavailableError(
                            session_id=str(self._session_id),
                            kind="ttic",
                            reason=f"Socket dropped mid-call: {exc}",
                        )
                    )
                await self.close(code=1006, reason=f"Socket read failure: {exc}")
                break
            if raw_frame is None:
                if self._pending_future is not None and not self._pending_future.done():
                    self._pending_future.set_exception(
                        InstrumentUnavailableError(
                            session_id=str(self._session_id),
                            kind="ttic",
                            reason="Socket disconnected mid-call (EOF)",
                        )
                    )
                await self.close(code=1000, reason="Peer closed socket")
                break
            try:
                parsed = decode_frame(raw_frame, max_bytes=self._max_message_bytes)
            except PayloadTooLargeError as oversize_err:
                if self._pending_future is not None and not self._pending_future.done():
                    self._pending_future.set_exception(oversize_err)
                await self.close(code=1009, reason="Message payload exceeded limit")
                break
            except ProtocolViolationError as proto_err:
                if self._pending_future is not None and not self._pending_future.done():
                    self._pending_future.set_exception(proto_err)
                else:
                    logger.warning(f"Unattributable protocol violation: {proto_err.detail}")
                continue
            frame_id = parsed.get("id")
            if frame_id is None:
                if self._pending_future is not None and not self._pending_future.done():
                    self._pending_future.set_exception(
                        ProtocolViolationError(
                            operation="correlate",
                            detail="Response missing 'id' field",
                            attributable=True,
                            call_info=f"pending_id={self._pending_id}",
                        )
                    )
                else:
                    logger.warning("Dropped frame missing 'id'")
                continue
            if frame_id in self._orphaned_ids:
                self._orphaned_ids.discard(frame_id)
                try:
                    self._orphaned_order.remove(frame_id)
                except ValueError:
                    pass
                logger.info(f"Dropped unmatched/late response frame for id {frame_id}")
                continue
            if self._pending_id is not None and frame_id == self._pending_id:
                if self._pending_future is not None and not self._pending_future.done():
                    if "error" in parsed:
                        err = parsed["error"]
                        err_code = err.get("code", -32603) if isinstance(err, dict) else -32603
                        err_msg = (
                            err.get("message", "Tool call failed")
                            if isinstance(err, dict)
                            else "Tool call failed"
                        )
                        self._pending_future.set_exception(
                            ToolCallFailedError(
                                tool_name=f"method_id_{frame_id}", content=f"[{err_code}] {err_msg}"
                            )
                        )
                    else:
                        result_val: dict[str, Any] = parsed.get("result", {})
                        self._pending_future.set_result(result_val)
                else:
                    logger.warning(f"Duplicate response frame for id {frame_id} received")
            else:
                if self._pending_future is not None and not self._pending_future.done():
                    self._pending_future.set_exception(
                        ProtocolViolationError(
                            operation="correlate",
                            detail=f"Received response id {frame_id} does not match pending id {self._pending_id}",
                            attributable=True,
                            call_info=f"pending_id={self._pending_id}",
                        )
                    )
                else:
                    if isinstance(frame_id, int) and frame_id not in self._orphaned_ids:
                        self._store_buffered(frame_id, parsed, logger)
                    else:
                        logger.info(f"Dropped unmatched/late response frame for id {frame_id}")

    def _track_orphan(self, req_id: int) -> None:
        """Record an orphaned id with oldest eviction at capacity."""
        if req_id in self._orphaned_ids:
            return
        while len(self._orphaned_ids) >= MAX_ORPHANED_IDS and self._orphaned_order:
            oldest = self._orphaned_order.popleft()
            self._orphaned_ids.discard(oldest)
        self._orphaned_ids.add(req_id)
        self._orphaned_order.append(req_id)

    def _store_buffered(self, frame_id: int, parsed: dict[str, Any], logger: Any) -> None:
        """Store a buffered frame with oldest eviction at capacity."""
        if frame_id in self._buffer:
            self._buffer[frame_id] = parsed
            return
        while len(self._buffer) >= MAX_BUFFERED_FRAMES:
            oldest_key = next(iter(self._buffer))
            del self._buffer[oldest_key]
            logger.warning("TTIC buffer capacity exceeded; dropped oldest frame")
        self._buffer[frame_id] = parsed

    async def close(self, code: int = 1000, reason: str = "normal closure") -> None:
        """Idempotently close the connection, cancel receiver task, and fail pending request.

        Args:
            code: RFC 6455 close code.
            reason: Human-readable close reason.
        """
        if self._closed:
            return
        self._closed = True
        if self._pending_future is not None and not self._pending_future.done():
            self._pending_future.set_exception(
                InstrumentUnavailableError(
                    session_id=str(self._session_id),
                    kind="ttic",
                    reason=f"Connection closed ({reason})",
                )
            )
        self._pending_future = None
        self._pending_id = None
        self._orphaned_ids.clear()
        self._orphaned_order.clear()
        self._buffer.clear()
        if self._receiver_task is not None and not self._receiver_task.done():
            self._receiver_task.cancel()
            try:
                await self._receiver_task
            except (asyncio.CancelledError, Exception):
                pass
        try:
            await self._socket.close(code=code, reason=reason)
        except Exception:
            pass


_Releaser = Callable[[], Awaitable[None]]
__all__ = ["AsyncSocketLike", "MAX_BUFFERED_FRAMES", "MAX_ORPHANED_IDS", "TticConnection"]
