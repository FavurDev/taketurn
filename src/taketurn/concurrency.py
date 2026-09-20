"""ConcurrencyCoordinator: per-target FIFO locks and session-scoped cancel scopes."""

# CHANGELOG:
# - Phase 2 Sprint 3 Task 4: Created ConcurrencyCoordinator, CancelScope, _FifoLock.

from __future__ import annotations

import asyncio
import collections
import contextlib
import types
from collections.abc import AsyncIterator
from typing import Any

from taketurn.models import SessionId


class _FifoLock:
    """Strict FIFO async mutual exclusion lock."""

    def __init__(self) -> None:
        """Initialise unlocked with an empty waiter queue."""
        self._locked: bool = False
        self._waiters: collections.deque[asyncio.Future[None]] = collections.deque()
        self._loop: asyncio.AbstractEventLoop | None = None

    def _get_loop(self) -> asyncio.AbstractEventLoop:
        if self._loop is None:
            self._loop = asyncio.get_running_loop()
        return self._loop

    async def acquire(self) -> None:
        """Acquire the lock in FIFO order."""
        if not self._locked:
            self._locked = True
            return
        loop = self._get_loop()
        waiter: asyncio.Future[None] = loop.create_future()
        self._waiters.append(waiter)
        try:
            await waiter
        except asyncio.CancelledError:
            if waiter in self._waiters:
                self._waiters.remove(waiter)
            else:
                if waiter.done() and not waiter.cancelled():
                    self.release()
            raise
        return None

    def release(self) -> None:
        """Release the lock, waking the next uncancelled waiter."""
        if not self._locked:
            raise RuntimeError("Cannot release un-acquired lock")
        while self._waiters:
            waiter = self._waiters.popleft()
            if not waiter.done():
                waiter.set_result(None)
                return
        self._locked = False

    def is_idle(self) -> bool:
        """Return True when unlocked with no waiters."""
        return not self._locked and len(self._waiters) == 0


class CancelScope:
    """Session-scoped cancellation boundary handle."""

    def __init__(
        self, session_id: SessionId, coordinator: ConcurrencyCoordinator
    ) -> None:
        """Store session identity, coordinator back-reference, and empty task set.

        Args:
            session_id: Owning session identifier.
            coordinator: Coordinator that created this scope.
        """
        self._session_id: SessionId = session_id
        self._coordinator: ConcurrencyCoordinator = coordinator
        self._is_cancelled: bool = False
        self._tasks: set[asyncio.Task[Any]] = set()

    @property
    def session_id(self) -> SessionId:
        """Return the owning session identifier."""
        return self._session_id

    @property
    def is_cancelled(self) -> bool:
        """Return True after cancel() has fired."""
        return self._is_cancelled

    def register_task(self, task: asyncio.Task[Any]) -> None:
        """Track a task; cancel immediately if the scope already fired.

        Args:
            task: Task to track until done.
        """
        if self._is_cancelled:
            task.cancel()
            return
        self._tasks.add(task)

        def _done(_t: asyncio.Task[Any]) -> None:
            self._tasks.discard(task)

        task.add_done_callback(_done)

    def unregister_task(self, task: asyncio.Task[Any]) -> None:
        """Stop tracking a task.

        Args:
            task: Task to stop tracking.
        """
        self._tasks.discard(task)

    def is_empty(self) -> bool:
        """Return True if this scope currently tracks no tasks."""
        return len(self._tasks) == 0

    def cancel(self) -> None:
        """Cancel all registered tasks exactly once (idempotent)."""
        if self._is_cancelled:
            return
        self._is_cancelled = True
        for task in list(self._tasks):
            if not task.done() and not task.cancelled():
                task.cancel()
        self._tasks.clear()

    async def __aenter__(self) -> CancelScope:
        """Register the current task and return this scope."""
        current = asyncio.current_task()
        if current is not None:
            self.register_task(current)
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: types.TracebackType | None,
    ) -> bool | None:
        """Unregister the current task; propagate CancelledError.

        Args:
            exc_type: Exception type, if any.
            exc_val: Exception value, if any.
            exc_tb: Traceback, if any.

        Returns:
            Always False (never suppress).
        """
        current = asyncio.current_task()
        if current is not None:
            self.unregister_task(current)
        return False


class ConcurrencyCoordinator:
    """Coordinates per-target FIFO locking and session-scoped cancellation scopes."""

    def __init__(self) -> None:
        """Initialise empty lock/scope tables and the table guard."""
        self._target_locks: dict[str, _FifoLock] = {}
        self._cancel_scopes: dict[SessionId, CancelScope] = {}
        self._table_lock: asyncio.Lock = asyncio.Lock()

    def target_lock(
        self, target_key: str
    ) -> contextlib.AbstractAsyncContextManager[None]:
        """Serialize operations on equal target_key values in FIFO order.

        Args:
            target_key: Opaque caller-supplied key. Must be a non-empty string.

        Returns:
            Async context manager guarding the critical section.

        Raises:
            ValueError: If target_key is not a non-empty string.
        """
        if not isinstance(target_key, str) or not target_key.strip():
            raise ValueError("target_key must be a non-empty string")
        return self._target_lock_cm(target_key)

    @contextlib.asynccontextmanager
    async def _target_lock_cm(self, target_key: str) -> AsyncIterator[None]:
        async with self._table_lock:
            lock_entry = self._target_locks.get(target_key)
            if lock_entry is None:
                lock_entry = _FifoLock()
                self._target_locks[target_key] = lock_entry
        acquired = False
        try:
            await lock_entry.acquire()
            acquired = True
            yield
        finally:
            if acquired:
                lock_entry.release()
                async with self._table_lock:
                    if (
                        lock_entry.is_idle()
                        and self._target_locks.get(target_key) is lock_entry
                    ):
                        del self._target_locks[target_key]

    def cancel_scope(
        self, session_id: SessionId
    ) -> contextlib.AbstractAsyncContextManager[CancelScope]:
        """Create or reuse the cancel scope for a session.

        Args:
            session_id: Session identifier. Must be a non-empty string.

        Returns:
            Async context manager yielding the CancelScope handle.

        Raises:
            ValueError: If session_id is not a non-empty string.
        """
        if not isinstance(session_id, str) or not session_id:
            raise ValueError("session_id must be a non-empty SessionId")
        return self._cancel_scope_cm(session_id)

    @contextlib.asynccontextmanager
    async def _cancel_scope_cm(
        self, session_id: SessionId
    ) -> AsyncIterator[CancelScope]:
        async with self._table_lock:
            scope = self._cancel_scopes.get(session_id)
            if scope is None:
                scope = CancelScope(session_id, self)
                self._cancel_scopes[session_id] = scope
        try:
            async with scope:
                yield scope
        finally:
            async with self._table_lock:
                if session_id in self._cancel_scopes and scope.is_empty():
                    del self._cancel_scopes[session_id]

    def cancel(self, session_id: SessionId) -> None:
        """Cancel a session's registered tasks; silent for unknown sessions.

        Args:
            session_id: Session identifier to cancel.
        """
        if not isinstance(session_id, str) or not session_id:
            return
        scope = self._cancel_scopes.get(session_id)
        if scope is None:
            return
        scope.cancel()
