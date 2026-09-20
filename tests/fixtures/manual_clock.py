"""Deterministic clock test double tracking sleep calls and event ordering."""

from __future__ import annotations

import asyncio


class ManualClock:
    """Deterministic Clock double recording sleeps and markers."""

    current_ms: int
    sleeps: list[int]
    events: list[str]

    def __init__(self, current_ms: int = 0) -> None:
        """Initialize the clock with a starting monotonic reading.

        Args:
            current_ms: Initial monotonic reading in milliseconds.
        """
        self.current_ms = current_ms
        self.sleeps = []
        self.events = []

    def monotonic_ms(self) -> int:
        """Return the current monotonic reading in milliseconds."""
        return self.current_ms

    def advance(self, ms: int) -> None:
        """Advance the current reading by ms milliseconds.

        Args:
            ms: Milliseconds to advance.
        """
        self.current_ms += ms

    async def sleep_ms(self, ms: int) -> None:
        """Record a sleep, advance the clock, and yield an execution turn.

        Args:
            ms: Requested sleep duration in milliseconds.
        """
        self.sleeps.append(ms)
        self.events.append(f"sleep:{ms}")
        self.current_ms += ms
        await asyncio.sleep(0)

    def mark(self, label: str) -> None:
        """Append an execution marker event.

        Args:
            label: Marker label recorded as ``marker:<label>``.
        """
        self.events.append(f"marker:{label}")
