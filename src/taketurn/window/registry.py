"""Session-bound window ownership registry (Phase 3 Sprint 1 Task 5).

Single ownership enforcement point: converts adapter-reported windows into
session-bound WindowBinding records with zero-dispatch local refusals.

Public interface:
    WindowRegistry: session-to-window ownership bindings.
    WindowRegistry.__init__(adapter): bind to a WindowPlatformAdapter.
    WindowRegistry.enumerate(selector): list adapter-reported windows.
    WindowRegistry.bind(session_id, selector): bind one matching window.
    WindowRegistry.resolve(session_id, handle): resolve the bound handle.
    WindowRegistry.refresh_bounds(session_id): re-derive bounds/decoration.
    WindowRegistry.unbind(session_id): idempotently drop a binding.
    _derive_decoration(bounds_pair): derive DecorationDelta at runtime.
"""

# CHANGELOG:
# - Phase 3 Sprint 1 Task 5: Created WindowRegistry with ownership-bound bindings.

from __future__ import annotations

import time
from datetime import datetime, timezone

from taketurn.errors import TakeTurnError, WindowNotFoundError, WindowOwnershipError
from taketurn.models import SessionId
from taketurn.window.adapters.base import (
    BoundsPair,
    WindowPlatformAdapter,
    wrap_adapter_error,
)
from taketurn.window.models import (
    DecorationDelta,
    WindowBinding,
    WindowInfo,
    WindowSelector,
)


class WindowRegistry:
    """Registry maintaining session-to-window ownership bindings."""

    def __init__(self, adapter: WindowPlatformAdapter) -> None:
        """Initialize the registry with an adapter and empty session bindings.

        Args:
            adapter: Platform adapter used for all window dispatches.
        """
        self._adapter: WindowPlatformAdapter = adapter
        self._bindings: dict[SessionId, WindowBinding] = {}

    def enumerate(self, session_id: SessionId) -> list[WindowInfo]:
        """Enumerate visible windows via the adapter for the given session.

        Args:
            session_id: Session requesting enumeration (not ownership-checked).

        Returns:
            Visible windows reported by the adapter.

        Raises:
            WindowAdapterError: When the adapter raises a non-TakeTurn error.
        """
        try:
            return self._adapter.enumerate_windows(selector=None)
        except TakeTurnError:
            raise
        except Exception as exc:
            raise wrap_adapter_error(self._adapter, exc) from exc

    def bind(self, session_id: SessionId, selector: WindowSelector) -> WindowBinding:
        """Bind a unique window matching the selector to the session.

        Args:
            session_id: Session to bind the window to.
            selector: Selector criteria requiring exactly one match.

        Returns:
            The stored WindowBinding for the session.

        Raises:
            WindowNotFoundError: If candidate count is 0 or > 1.
        """
        try:
            candidates = self._adapter.enumerate_windows(selector=selector)
        except TakeTurnError:
            raise
        except Exception as exc:
            raise wrap_adapter_error(self._adapter, exc) from exc
        if len(candidates) == 0:
            raise WindowNotFoundError(selector=selector, candidate_count=0)
        if len(candidates) > 1:
            raise WindowNotFoundError(selector=selector, candidate_count=len(candidates))
        target_window = candidates[0]
        try:
            bounds_pair = self._adapter.get_bounds(handle=target_window.handle)
            dpi = self._adapter.dpi_scale(handle=target_window.handle)
            monitor = self._adapter.monitor_of(handle=target_window.handle)
        except TakeTurnError:
            raise
        except Exception as exc:
            raise wrap_adapter_error(self._adapter, exc) from exc
        decoration = _derive_decoration(bounds_pair)
        binding = WindowBinding(
            session_id=session_id,
            handle=target_window.handle,
            process_id=target_window.process_id,
            process_name=target_window.process_name,
            title_at_bind=target_window.title or "",
            client_bounds=bounds_pair.client,
            window_bounds=bounds_pair.window,
            decoration=decoration,
            dpi_scale=dpi,
            monitor=monitor,
            bound_at=datetime.now(timezone.utc),
        )
        self._bindings[session_id] = binding
        return binding

    def resolve(self, session_id: SessionId, handle: str | None = None) -> WindowBinding:
        """Resolve the session's bound window or verify handle ownership.

        Args:
            session_id: Session whose binding to resolve.
            handle: Optional handle that must match the owned binding.

        Returns:
            The session's stored WindowBinding.

        Raises:
            WindowOwnershipError: If session is unbound or handle is foreign.
            WindowNotFoundError: If the bound window vanished.
        """
        if session_id not in self._bindings:
            raise WindowOwnershipError(requested_handle=handle, owned_handle=None)
        binding = self._bindings[session_id]
        if handle is not None and handle != binding.handle:
            raise WindowOwnershipError(requested_handle=handle, owned_handle=binding.handle)
        try:
            is_alive_status = self._adapter.is_alive(handle=binding.handle)
        except TakeTurnError:
            raise
        except Exception as exc:
            raise wrap_adapter_error(self._adapter, exc) from exc
        if not is_alive_status:
            raise WindowNotFoundError(
                selector=None,
                candidate_count=0,
                pid=binding.process_id,
                last_known_title=binding.title_at_bind,
                handle=binding.handle,
            )
        try:
            self._adapter.get_bounds(handle=binding.handle)
        except WindowNotFoundError:
            raise WindowNotFoundError(
                selector=None,
                candidate_count=0,
                pid=binding.process_id,
                last_known_title=binding.title_at_bind,
                handle=binding.handle,
            ) from None
        except TakeTurnError:
            raise
        except Exception as exc:
            raise wrap_adapter_error(self._adapter, exc) from exc
        return binding

    def refresh_bounds(self, session_id: SessionId) -> WindowBinding:
        """Refresh bounds, decoration delta, DPI, and monitor for the session's window.

        Args:
            session_id: Session whose binding to refresh.

        Returns:
            The updated WindowBinding.

        Raises:
            WindowOwnershipError: If session is unbound.
            WindowNotFoundError: If the window vanished.
        """
        if session_id not in self._bindings:
            raise WindowOwnershipError(requested_handle=None, owned_handle=None)
        current_binding = self._bindings[session_id]
        try:
            is_alive_status = self._adapter.is_alive(handle=current_binding.handle)
        except TakeTurnError:
            raise
        except Exception as exc:
            raise wrap_adapter_error(self._adapter, exc) from exc
        if not is_alive_status:
            raise WindowNotFoundError(
                selector=None,
                candidate_count=0,
                pid=current_binding.process_id,
                last_known_title=current_binding.title_at_bind,
                handle=current_binding.handle,
            )
        try:
            bounds_pair = self._adapter.get_bounds(handle=current_binding.handle)
            dpi = self._adapter.dpi_scale(handle=current_binding.handle)
            monitor = self._adapter.monitor_of(handle=current_binding.handle)
        except WindowNotFoundError:
            raise WindowNotFoundError(
                selector=None,
                candidate_count=0,
                pid=current_binding.process_id,
                last_known_title=current_binding.title_at_bind,
                handle=current_binding.handle,
            ) from None
        except TakeTurnError:
            raise
        except Exception as exc:
            raise wrap_adapter_error(self._adapter, exc) from exc
        decoration = _derive_decoration(bounds_pair)
        updated_binding = WindowBinding(
            session_id=session_id,
            handle=current_binding.handle,
            process_id=current_binding.process_id,
            process_name=current_binding.process_name,
            title_at_bind=current_binding.title_at_bind,
            client_bounds=bounds_pair.client,
            window_bounds=bounds_pair.window,
            decoration=decoration,
            dpi_scale=dpi,
            monitor=monitor,
            bound_at=current_binding.bound_at,
        )
        self._bindings[session_id] = updated_binding
        return updated_binding

    def unbind(self, session_id: SessionId) -> None:
        """Idempotently remove the session's binding.

        Args:
            session_id: Session whose binding to remove.
        """
        self._bindings.pop(session_id, None)


def _derive_decoration(bounds_pair: BoundsPair) -> DecorationDelta:
    """Derive decoration offsets from a bounds pair at runtime.

    Args:
        bounds_pair: Client/window bounds pair from the adapter.

    Returns:
        Runtime-derived DecorationDelta.
    """
    dx = bounds_pair.window.width - bounds_pair.client.width
    dy = bounds_pair.window.height - bounds_pair.client.height
    border_x = bounds_pair.client.x - bounds_pair.window.x
    titlebar_y = bounds_pair.client.y - bounds_pair.window.y
    derived_at_ms = int(time.monotonic() * 1000)
    return DecorationDelta(
        dx=dx,
        dy=dy,
        border_x=border_x,
        titlebar_y=titlebar_y,
        derived_at_ms=derived_at_ms,
    )
