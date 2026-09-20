"""Phase 2 timing contract: OperationTiming, Clock seam, SystemClock, apply().

Leaf module: stdlib imports only, zero imports from taketurn.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol, TypeVar

OpResult = TypeVar("OpResult")


@dataclass(frozen=True)
class OperationTiming:
    """Frozen delay values applied around an operation."""

    before_ms: int = 0
    after_ms: int = 0
    timeout_ms: int | None = None

    def __post_init__(self) -> None:
        """Validate delay values at construction time.

        Raises:
            ValueError: If any field is a bool, non-int, or negative.
        """
        if (
            isinstance(self.before_ms, bool)
            or not isinstance(self.before_ms, int)
            or self.before_ms < 0
        ):
            raise ValueError("before_ms must be a non-negative integer")
        if (
            isinstance(self.after_ms, bool)
            or not isinstance(self.after_ms, int)
            or self.after_ms < 0
        ):
            raise ValueError("after_ms must be a non-negative integer")
        if self.timeout_ms is not None:
            if (
                isinstance(self.timeout_ms, bool)
                or not isinstance(self.timeout_ms, int)
                or self.timeout_ms < 0
            ):
                raise ValueError("timeout_ms must be a non-negative integer or None")


class Clock(Protocol):
    """Structural timing seam for injection and deterministic testing."""

    def monotonic_ms(self) -> int:
        """Return current monotonic clock reading in milliseconds."""
        ...

    async def sleep_ms(self, ms: int) -> None:
        """Pause execution for ms milliseconds."""
        ...


class SystemClock:
    """Production Clock backed by time.monotonic_ns and asyncio.sleep."""

    def monotonic_ms(self) -> int:
        """Return current monotonic time in integer milliseconds."""
        return time.monotonic_ns() // 1_000_000

    async def sleep_ms(self, ms: int) -> None:
        """Sleep for ms milliseconds; yields on non-positive values.

        Args:
            ms: Milliseconds to sleep.
        """
        if ms <= 0:
            await asyncio.sleep(0)
        else:
            await asyncio.sleep(ms / 1000.0)


async def apply(
    timing: OperationTiming, op: Callable[[], Awaitable[OpResult]], clock: Clock
) -> OpResult:
    """Apply wait-execute-wait timing around an operation.

    Args:
        timing: Validated timing values.
        op: Zero-argument callable returning an awaitable.
        clock: Clock used for pre/post delays.

    Returns:
        The result of op().

    Raises:
        Exception: Any exception raised by op() propagates unchanged;
            the post-operation sleep is skipped on failure.
    """
    await clock.sleep_ms(timing.before_ms)
    result = await op()
    await clock.sleep_ms(timing.after_ms)
    return result
