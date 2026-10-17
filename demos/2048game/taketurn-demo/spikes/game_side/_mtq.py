# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup
"""Throwaway main-thread marshalling queue; removed in Phase 9 cleanup."""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass

DRAIN_MAX_ITEMS: int = 32
DEFAULT_TIMEOUT_S: float = 2.0
TIMEOUT_CODE: int = -32001
HANDLER_ERROR_CODE: int = -32603
TIMEOUT_MESSAGE: str = "main-thread timeout (2000 ms)"


@dataclass
class WorkItem:
    """One marshalled call carried from the bridge thread to the main thread."""

    method: str
    params: Mapping[str, object]
    event: threading.Event
    result: object | None = None
    error: dict[str, object] | None = None
    abandoned: bool = False


class MainThreadQueue:
    """Stdlib-only marshalling queue: submit from any thread, drain on the main thread."""

    def __init__(
        self,
        *,
        default_timeout_s: float = DEFAULT_TIMEOUT_S,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._queue: queue.SimpleQueue[WorkItem] = queue.SimpleQueue()
        self._default_timeout_s = default_timeout_s
        self._clock = clock

    def submit(
        self,
        method: str,
        params: Mapping[str, object] | None = None,
        timeout_s: float | None = None,
    ) -> object:
        """Enqueue a call and block until the draining thread services it or it times out.

        Spike note: method is typed str but _run_item also accepts a callable
        handler (callable shape); the annotation update needs Code mode.

        Args:
            method: TTIC tool name carried for the handler and diagnostics.
            params: Call arguments, never echoed in errors; None means an empty mapping.
            timeout_s: Wait bound in seconds; None falls back to the default timeout.

        Returns:
            Handler result on success, or a JSON-RPC error dict
            (-32001 fixed timeout message, -32603 handler error naming the class).
        """
        if params is None:
            params = {}
        if timeout_s is None:
            timeout_s = self._default_timeout_s
        event = threading.Event()
        item = WorkItem(method=method, params=params, event=event)
        self._queue.put(item)
        serviced = event.wait(timeout=timeout_s)
        if serviced:
            if item.error is not None:
                return item.error
            return item.result
        item.abandoned = True
        return {"code": TIMEOUT_CODE, "message": TIMEOUT_MESSAGE}

    def drain(self, max_items: int = DRAIN_MAX_ITEMS) -> int:
        """Run up to max_items pending handlers on the calling thread.

        Args:
            max_items: Maximum handlers to execute; abandoned items are skipped
                without running and without counting toward the total.

        Returns:
            Number of handlers actually executed.
        """
        processed = 0
        cap = max_items
        seen_any = False
        while processed < cap:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                if seen_any:
                    break
                try:
                    item = self._queue.get(timeout=0.5)
                except queue.Empty:
                    break
            seen_any = True
            if item.abandoned:
                continue
            self._run_item(item)
            processed += 1
        return processed

    def _run_item(self, item: WorkItem) -> None:
        """Execute one work item's handler and record its result or error.

        Args:
            item: Work item whose result or class-name-only error mapping is
                recorded and whose completion event is always set.
        """
        try:
            handler = item.method
            if callable(handler):
                if item.params:
                    value = handler(item.params)
                else:
                    value = handler()
            else:
                value = None
            item.result = value
            item.error = None
        except Exception as exc:
            item.result = None
            item.error = {"code": HANDLER_ERROR_CODE, "message": type(exc).__name__}
        finally:
            item.event.set()
