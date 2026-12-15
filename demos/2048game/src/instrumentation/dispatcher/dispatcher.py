"""Main-thread dispatcher (Phase 2 Sprint 2 Task 8). Stdlib only plus core/contracts."""

from __future__ import annotations

import queue
import sys
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from src.instrumentation import _log
from src.instrumentation.core.bound import encode_bounded
from src.instrumentation.core.errors import CoreError, ErrorCode, to_envelope
from src.instrumentation.dispatcher.constants import (
    DEFAULT_TIMEOUT_S,
    FRAME_BUDGET_S,
    GAME_OVER_REFUSED,
    MAX_ITEMS_PER_FRAME,
    MAX_QUEUE_DEPTH,
)

CallOutcome = dict[str, object]


@dataclass
class WorkItem:
    """Mutable internal work record carrying one submitted call."""

    name: str
    params: dict[str, object]
    event: object
    kind: str = "tool"
    outcome: CallOutcome | None = None
    abandoned: bool = False
    claimed: bool = False


def _refused_names(core: object) -> frozenset:
    """Derive the refused set from ToolSpec metadata, falling back to constants."""
    try:
        specs = getattr(core, "_specs", None)
        if isinstance(specs, dict) and specs:
            names = {n for n, s in specs.items() if bool(getattr(s, "refused_on_game_over", False))}
            if names:
                return frozenset(names)
        import src.instrumentation.core.tools as tools_mod

        names2 = {n for n, s in tools_mod.TOOLS.items() if bool(getattr(s, "refused_on_game_over", False))}
        if names2:
            return frozenset(names2)
    except Exception:
        pass
    return GAME_OVER_REFUSED


class MainThreadDispatcher:
    """Marshal instrumentation calls onto the owner thread; never raise from submit."""

    def __init__(
        self,
        core: object,
        *,
        owner_thread_id: int | None = None,
        default_timeout_s: float = DEFAULT_TIMEOUT_S,
        max_items_per_frame: int = MAX_ITEMS_PER_FRAME,
        clock: Callable[[], float] = time.monotonic,
        event_factory: Callable[[], object] = threading.Event,
        game_over_source: Callable[[], bool] | None = None,
    ) -> None:
        """Bind the dispatcher to its core and owner thread.

        Args:
            core: Instrumentation core receiving executed calls.
            owner_thread_id: Thread allowed to run service_frame; defaults
                to the constructing thread when None.
            default_timeout_s: Wait budget for queued submits.
            max_items_per_frame: Drain cap per service_frame call.
            clock: Injectable clock (tests only).
            event_factory: Injectable event factory (tests only).
            game_over_source: Injectable game-over probe; defaults to the
                core port probe.
        """
        self._core = core
        if owner_thread_id is None:
            self._owner_thread_id = threading.get_ident()
        else:
            self._owner_thread_id = owner_thread_id
        self._default_timeout_s = default_timeout_s
        self._max_items_per_frame = max_items_per_frame
        self._clock = clock
        self._event_factory = event_factory
        if game_over_source is None:
            self._game_over_source = self._default_game_over_source
        else:
            self._game_over_source = game_over_source
        self._queue: queue.Queue = queue.Queue(maxsize=MAX_QUEUE_DEPTH)
        self._closed = False
        self._frame = 0
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)

    def _default_game_over_source(self) -> bool:
        try:
            core = self._core
            direct = getattr(core, "game_over", None)
            if callable(direct):
                return bool(direct())
            public = getattr(core, "port", None)
            if public is not None:
                method = getattr(public, "game_over", None)
                if callable(method):
                    return bool(method())
            return False
        except Exception:  # noqa: BLE001 -- defensive never-raise boundary
            return False

    def _success_outcome(self, result: object) -> CallOutcome:
        return {"ok": True, "result": result}

    def _error_outcome(self, code: ErrorCode, message: str) -> CallOutcome:
        return {"ok": False, "error": to_envelope(CoreError(code, message))}

    def _execute(self, item: WorkItem) -> CallOutcome:
        """Run one work item with the shared I-9/error/bound policy.

        Args:
            item: Work record carrying the call name, params, and kind.

        Returns:
            Success outcome with the bounded result, or an error outcome
            (GAME_OVER, CoreError code, INTERNAL, or RESULT_TOO_LARGE).
        """
        try:
            try:
                game_over = bool(self._game_over_source())
            except Exception:  # noqa: BLE001 -- broken policy source means not over
                game_over = False
            if game_over and item.name in _refused_names(self._core):
                return self._error_outcome(ErrorCode.GAME_OVER, str(item.name) + ": game over")
            if item.kind == "resource":
                result = self._core.read_resource(str(item.name))
            else:
                result = self._core.call(str(item.name), item.params)
            encode_bounded(result)
            return self._success_outcome(result)
        except CoreError as err:
            return self._error_outcome(err.code, err.message)
        except Exception as exc:  # noqa: BLE001 -- never-raise INTERNAL mapping
            name = type(exc).__name__
            try:
                _log.emit_line(sys.stderr, str(item.name) + ": " + name)
            except Exception:  # noqa: BLE001, S110 -- broken stderr must not propagate
                pass
            return self._error_outcome(ErrorCode.INTERNAL, str(item.name) + ": " + name)

    def _is_mapping(self, params: object) -> bool:
        return params is None or isinstance(params, Mapping)

    def submit(
        self,
        name: str,
        params: Mapping[str, object] | None = None,
        *,
        timeout_s: float | None = None,
        kind: str = "tool",
    ) -> CallOutcome:
        """Submit a call; inline on the owner thread, queue otherwise.

        Args:
            name: Tool or resource name to invoke.
            params: Call parameters; copied defensively, None means empty.
            timeout_s: Wait budget overriding the default for queued calls.
            kind: "tool" for core.call, "resource" for core.read_resource.

        Returns:
            CallOutcome dict; never raises — failures arrive as error
            outcomes (TIMEOUT, SHUTTING_DOWN, or INTERNAL).
        """
        label = str(name)
        with self._lock:
            closed = self._closed
        if closed:
            return self._error_outcome(ErrorCode.SHUTTING_DOWN, label + ": shutting down")
        if threading.get_ident() == self._owner_thread_id:
            try:
                if params is None:
                    copied = {}
                elif isinstance(params, Mapping):
                    copied = dict(params)
                else:
                    try:
                        dict(params)
                    except TypeError:
                        return self._error_outcome(
                            ErrorCode.INVALID_PARAMS, label + ": params: expected object"
                        )
                    except Exception as exc:  # noqa: BLE001 -- submit never raises
                        return self._error_outcome(ErrorCode.INTERNAL, label + ": " + type(exc).__name__)
                    return self._error_outcome(
                        ErrorCode.INVALID_PARAMS, label + ": params: expected object"
                    )
            except Exception as exc:  # noqa: BLE001 -- submit never raises
                return self._error_outcome(ErrorCode.INTERNAL, label + ": " + type(exc).__name__)
            item = WorkItem(name=name, params=copied, event=self._event_factory(), kind=kind)
            return self._execute(item)
        try:
            try:
                if params is None:
                    copied = {}
                elif isinstance(params, Mapping):
                    copied = dict(params)
                else:
                    try:
                        dict(params)
                    except TypeError:
                        return self._error_outcome(
                            ErrorCode.INVALID_PARAMS, label + ": params: expected object"
                        )
                    except Exception as exc:  # noqa: BLE001 -- submit never raises
                        return self._error_outcome(ErrorCode.INTERNAL, label + ": " + type(exc).__name__)
                    return self._error_outcome(
                        ErrorCode.INVALID_PARAMS, label + ": params: expected object"
                    )
            except Exception as exc:  # noqa: BLE001 -- submit never raises
                return self._error_outcome(ErrorCode.INTERNAL, label + ": " + type(exc).__name__)
            item = WorkItem(name=name, params=copied, event=self._event_factory(), kind=kind)
            budget = timeout_s if timeout_s is not None else self._default_timeout_s
            try:
                self._queue.put_nowait(item)
            except queue.Full:
                # Frozen error table (see test_core_errors): reuse INVALID_PARAMS
                # with an explicit queue-full message for backpressure.
                return self._error_outcome(ErrorCode.INVALID_PARAMS, label + ": queue full")
            signalled = item.event.wait(budget)
            with self._lock:
                if item.outcome is not None:
                    return item.outcome
                if signalled:
                    if item.outcome is not None:
                        return item.outcome
                    return self._error_outcome(ErrorCode.SHUTTING_DOWN, label + ": shutting down")
                if item.claimed:
                    if item.outcome is not None:
                        return item.outcome
                    return self._error_outcome(ErrorCode.SHUTTING_DOWN, label + ": shutting down")
                item.abandoned = True
                return self._error_outcome(ErrorCode.TIMEOUT, label + ": timeout")
        except Exception as exc:  # noqa: BLE001 -- submit never raises
            return self._error_outcome(ErrorCode.INTERNAL, label + ": " + type(exc).__name__)

    def service_frame(self) -> int:
        """Drain up to max_items_per_frame queued calls on the owner thread.

        Returns:
            Number of non-abandoned items executed this frame.

        Raises:
            RuntimeError: Called from a thread other than the owner.
        """
        with self._lock:
            if self._closed:
                return 0
        if threading.get_ident() != self._owner_thread_id:
            raise RuntimeError("service_frame must run on the owner thread")
        frame_start = self._clock()
        executed = 0
        while executed < self._max_items_per_frame:
            try:
                item = self._queue.get_nowait()
            except queue.Empty:
                break
            with self._lock:
                if item.abandoned:
                    continue
                item.claimed = True
            try:
                outcome = self._execute(item)
            finally:
                with self._lock:
                    if not item.abandoned and item.outcome is None:
                        item.outcome = outcome
                    item.event.set()
            if not item.abandoned:
                executed += 1
            try:
                if self._clock() - frame_start > FRAME_BUDGET_S:
                    break
            except Exception:  # noqa: BLE001 -- broken clock must not break drain
                pass
        self._frame += 1
        return executed

    def shutdown(self) -> None:
        """Close the dispatcher and release every waiter.

        Idempotent: repeated calls return immediately. Queued items with no
        outcome receive SHUTTING_DOWN and every waiter event is set.
        """
        with self._lock:
            if self._closed:
                return
            self._closed = True
            pending: list[WorkItem] = []
            while True:
                try:
                    pending.append(self._queue.get_nowait())
                except queue.Empty:
                    break
            for item in pending:
                try:
                    if item.outcome is None and not item.claimed:
                        item.outcome = self._error_outcome(
                            ErrorCode.SHUTTING_DOWN, str(item.name) + ": shutting down"
                        )
                finally:
                    try:
                        item.event.set()
                    except Exception:  # noqa: BLE001 -- release must not raise
                        pass
            try:
                self._cond.notify_all()
            except Exception:  # noqa: BLE001 -- defensive
                pass

    @property
    def frame(self) -> int:
        """Number of service_frame calls completed."""
        return self._frame
