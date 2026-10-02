"""AsyncRuntime: single sync/async crossing on a dedicated background loop thread."""

# CHANGELOG:
# - Phase 2 Sprint 3 Task 1: Created AsyncRuntime (ADR-206 single crossing).
# - Phase 7 Sprint 1 Task 2: Added submit done-callback worker-failure observer (ADR-708).

from __future__ import annotations

import asyncio
import concurrent.futures
import threading
from collections.abc import Callable, Coroutine
from typing import Any

from taketurn._logging import _redact_value, get_logger
from taketurn.errors import RuntimeConflictError, RuntimeShutdownError


class AsyncRuntime:
    """Background event-loop thread manager providing run/submit/shutdown."""

    def __init__(self, thread_name: str = "taketurn-runtime-loop") -> None:
        """Start the daemon loop thread and wait until the loop is ready.

        Args:
            thread_name: Name assigned to the background loop thread.
        """
        self._shutdown_event = threading.Event()
        self._ready_event = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

        def _worker() -> None:
            new_loop = asyncio.new_event_loop()
            asyncio.set_event_loop(new_loop)
            self._loop = new_loop
            self._ready_event.set()
            try:
                new_loop.run_forever()
            finally:
                tasks = asyncio.all_tasks(new_loop)
                for task in tasks:
                    task.cancel()
                if tasks:
                    new_loop.run_until_complete(asyncio.gather(*tasks, return_exceptions=True))
                new_loop.run_until_complete(new_loop.shutdown_asyncgens())
                new_loop.run_until_complete(new_loop.shutdown_default_executor())
                new_loop.close()

        thread = threading.Thread(target=_worker, name=thread_name, daemon=True)
        self._thread = thread
        thread.start()
        self._ready_event.wait()

    @property
    def is_running(self) -> bool:
        """Return True while the runtime accepts new work."""
        if self._shutdown_event.is_set():
            return False
        loop = self._loop
        return loop is not None and loop.is_running()

    def run[T](self, coro: Coroutine[Any, Any, T]) -> T:
        """Block the caller until coro completes on the background loop.

        Args:
            coro: Awaitable to execute on the runtime loop.

        Returns:
            Result of the awaitable.

        Raises:
            RuntimeShutdownError: If the runtime is shut down.
            RuntimeConflictError: If called re-entrantly from the loop thread.
        """
        with self._lock:
            if self._shutdown_event.is_set():
                raise RuntimeShutdownError()
        if self._thread is not None and threading.current_thread() is self._thread:
            raise RuntimeConflictError(
                "Cannot call run() re-entrantly from within the runtime "
                "event loop thread; use await or submit() instead"
            )
        try:
            running_loop = asyncio.get_running_loop()
            if running_loop is self._loop:
                raise RuntimeConflictError(
                    "Cannot call run() re-entrantly from within the runtime event loop thread"
                )
        except RuntimeError:
            pass
        loop = self._loop
        assert loop is not None
        future: concurrent.futures.Future[T] = asyncio.run_coroutine_threadsafe(coro, loop)
        return future.result()

    def _make_observer(
        self, session_id: object
    ) -> Callable[[concurrent.futures.Future[Any]], None]:
        """Return a done-callback closure that logs worker exceptions without raising.

        Args:
            session_id: Owning session identifier to bind into log context.

        Returns:
            Callback accepting a completed Future.
        """

        def observer(completed_future: concurrent.futures.Future[Any]) -> None:
            try:
                if completed_future.cancelled():
                    return
                exc = completed_future.exception()
                if exc is None:
                    return
                exc_type_name = type(exc).__name__
                redacted_msg = _redact_value(str(exc))
                message = f"runtime worker failed: {exc_type_name}: {redacted_msg}"
                get_logger().bind(session_id=session_id).error(message)
            except BaseException:
                # Never let observer faults escape into the event loop — swallow deliberately.
                pass

        return observer

    def submit[T](
        self, session_id: object, coro: Coroutine[Any, Any, T]
    ) -> concurrent.futures.Future[T]:
        """Schedule coro concurrently without blocking the caller.

        Attaches a worker-failure observer done-callback before returning.

        Args:
            session_id: Owning session identifier (bookkeeping only).
            coro: Awaitable to schedule on the runtime loop.

        Returns:
            Future resolving to the coroutine result.

        Raises:
            RuntimeShutdownError: If the runtime is shut down.
        """
        with self._lock:
            if self._shutdown_event.is_set():
                raise RuntimeShutdownError(
                    "AsyncRuntime is shut down; cannot submit new operations"
                )
        loop = self._loop
        assert loop is not None
        future = asyncio.run_coroutine_threadsafe(coro, loop)
        future.add_done_callback(self._make_observer(session_id))
        return future

    def shutdown(self, timeout_s: float = 5.0) -> None:
        """Idempotently stop the loop and join the background thread.

        Args:
            timeout_s: Bounded join timeout for the loop thread.
        """
        with self._lock:
            if self._shutdown_event.is_set():
                return
            self._shutdown_event.set()
        loop = self._loop
        if loop is not None and loop.is_running():

            def _stop_callback() -> None:
                for task in asyncio.all_tasks(loop):
                    task.cancel()
                loop.stop()

            loop.call_soon_threadsafe(_stop_callback)
        thread = self._thread
        if thread is not None and thread.is_alive() and threading.current_thread() is not thread:
            thread.join(timeout=timeout_s)
            if thread.is_alive():
                get_logger().warning(
                    "AsyncRuntime background thread refused to terminate within timeout"
                )
