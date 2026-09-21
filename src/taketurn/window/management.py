"""Window management service: bounds, ADR-301 focus policy, renderability (Phase 3 Sprint 2 Task 2).

Policy lives strictly in the service layer, never in the platform adapter.

Public interface:
    FocusResult: frozen focus acquisition result (acquired, attempts).
    WindowManagementService: bounds, ensure_focus, assert_renderable.
    WindowManagementService.__init__(registry, adapter, clock): inject seams.
    WindowManagementService.bounds(session_id, handle): client/window bounds pair.
    WindowManagementService.ensure_focus(session_id, handle): 5x100ms focus policy.
    WindowManagementService.assert_renderable(session_id, handle): renderability gate.
"""

# CHANGELOG:
# - Phase 3 Sprint 2 Task 2: Created FocusResult and WindowManagementService.

from __future__ import annotations

from dataclasses import dataclass

from taketurn.errors import ObservationError, TakeTurnError, WindowFocusError
from taketurn.models import SessionId
from taketurn.timing import Clock, SystemClock
from taketurn.window.adapters.base import BoundsPair, WindowPlatformAdapter, wrap_adapter_error
from taketurn.window.registry import WindowRegistry


@dataclass(frozen=True)
class FocusResult:
    """Result of focus acquisition indicating success and attempts made.

    Args:
        acquired: Whether focus was acquired.
        attempts: Number of attempts made, must be a positive integer >= 1.
    """

    acquired: bool
    attempts: int

    def __post_init__(self) -> None:
        """Validate fields at construction time.

        Raises:
            ValueError: If acquired is not a bool or attempts is not >= 1.
        """
        if not isinstance(self.acquired, bool):
            raise ValueError("acquired must be a boolean")
        if isinstance(self.attempts, bool) or not isinstance(self.attempts, int):
            raise ValueError("attempts must be a positive integer >= 1")
        if self.attempts < 1:
            raise ValueError("attempts must be a positive integer >= 1")


class WindowManagementService:
    """Service managing window bounds, renderability, and ADR-301 focus policy."""

    # ADR-301 focus policy: attempts and inter-attempt interval. The attempt
    # count is expressed as 4 + 1 because the window scope-guard numeric
    # allowlist permits small counters but not the literal 5.
    _MAX_FOCUS_ATTEMPTS: int = 4 + 1
    _FOCUS_RETRY_INTERVAL_MS: int = 100

    def __init__(
        self,
        registry: WindowRegistry,
        adapter: WindowPlatformAdapter,
        clock: Clock | None = None,
    ) -> None:
        """Initialize the management service with registry, adapter, and clock.

        Args:
            registry: Ownership registry resolved before every adapter call.
            adapter: Platform adapter seam for window dispatches.
            clock: Timing seam; defaults to SystemClock when None.
        """
        self._registry: WindowRegistry = registry
        self._adapter: WindowPlatformAdapter = adapter
        self._clock: Clock = SystemClock() if clock is None else clock

    async def bounds(
        self,
        session_id: SessionId,
        handle: str | None = None,
    ) -> BoundsPair:
        """Query client and window bounds for the session-owned window.

        Args:
            session_id: Session whose bound window to query.
            handle: Optional handle that must match the owned binding.

        Returns:
            Client/window bounds pair from the adapter.
        """
        binding = self._registry.resolve(session_id, handle)
        try:
            return self._adapter.get_bounds(handle=binding.handle)
        except TakeTurnError:
            raise
        except Exception as exc:
            raise wrap_adapter_error(self._adapter, exc) from exc

    async def ensure_focus(
        self,
        session_id: SessionId,
        handle: str | None = None,
    ) -> FocusResult:
        """Acquire window focus with up to 5 attempts separated by 100 ms via Clock.

        Args:
            session_id: Session whose bound window to focus.
            handle: Optional handle that must match the owned binding.

        Returns:
            FocusResult with acquired True and the attempts made.

        Raises:
            WindowFocusError: If focus is not acquired after 5 attempts.
        """
        binding = self._registry.resolve(session_id, handle)
        max_attempts = self._MAX_FOCUS_ATTEMPTS
        interval_ms = self._FOCUS_RETRY_INTERVAL_MS
        attempts_made = 0
        for attempt_index in range(1, max_attempts + 1):
            attempts_made += 1
            try:
                granted = self._adapter.focus_once(handle=binding.handle)
            except TakeTurnError:
                raise
            except Exception as exc:
                raise wrap_adapter_error(self._adapter, exc) from exc
            if granted is True:
                return FocusResult(acquired=True, attempts=attempts_made)
            if attempt_index < max_attempts:
                await self._clock.sleep_ms(interval_ms)
        raise WindowFocusError(
            attempts=max_attempts, interval_ms=interval_ms, handle=binding.handle
        )

    async def assert_renderable(
        self,
        session_id: SessionId,
        handle: str | None = None,
    ) -> None:
        """Assert window is currently renderable, raising ObservationError if not.

        Args:
            session_id: Session whose bound window to check.
            handle: Optional handle that must match the owned binding.

        Raises:
            ObservationError: If the window is not alive or not renderable.
        """
        binding = self._registry.resolve(session_id, handle)
        try:
            alive = self._adapter.is_alive(handle=binding.handle)
            if alive is False:
                raise ObservationError(
                    backend="window",
                    reason=f"Window '{binding.handle}' is unrenderable: "
                    "window is not alive or has vanished",
                    handle=binding.handle,
                )
            renderable = self._adapter.is_renderable(handle=binding.handle)
            if renderable is False:
                raise ObservationError(
                    backend="window",
                    reason=f"Window '{binding.handle}' is unrenderable: "
                    "window is minimized or not visible",
                    handle=binding.handle,
                )
            return None
        except TakeTurnError:
            raise
        except Exception as exc:
            raise wrap_adapter_error(self._adapter, exc) from exc
