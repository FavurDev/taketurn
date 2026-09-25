"""Deterministic clock test double tracking sleep calls and event ordering.

Zero-sleep contract: sleep_ms(ms) with ms <= 0 is yield-only — it yields
an execution turn via asyncio.sleep(0) and records nothing (no sleeps
entry, no events entry, no clock advance). Positive sleeps are recorded
in sleeps/events and advance the clock. Mirrors SystemClock semantics.
"""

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

        Zero-sleep contract: for ms <= 0, yield an execution turn only
        (asyncio.sleep(0)) with no recording, no clock advance, and no
        event — mirroring SystemClock yield-only semantics.

        Args:
            ms: Requested sleep duration in milliseconds.
        """
        if ms <= 0:
            await asyncio.sleep(0)
            return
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
