"""Protocol-conforming test double for SessionTarget with delay and markers."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping


class FakeTarget:
    """Protocol-conforming test double for SessionTarget."""

    target_id: str
    delay_s: float
    alive: bool
    release_count: int
    markers: list[str]
    call_log: list[tuple[str, Mapping[str, object]]]

    def __init__(self, target_key: str = "fake_target_1", delay_s: float = 0.0) -> None:
        """Initialize the fake target with key and execution delay.

        Args:
            target_key: Stable non-empty target identifier.
            delay_s: Artificial execution delay in seconds.

        Raises:
            ValueError: If target_key is empty or whitespace-only.
        """
        if not target_key or not target_key.strip():
            raise ValueError("target_key must be non-empty")
        self.target_id = target_key
        self.delay_s = delay_s
        self.alive = True
        self.release_count = 0
        self.markers: list[str] = []
        self.call_log: list[tuple[str, Mapping[str, object]]] = []

    def target_key(self) -> str:
        """Return non-empty stable target identifier string."""
        return self.target_id

    def required_capabilities(self) -> frozenset[str]:
        """Return required capability strings (always empty frozenset)."""
        return frozenset()

    async def execute(
        self, op: str, payload: Mapping[str, object]
    ) -> Mapping[str, object]:
        """Simulate async operation execution with delay, markers, and call logging."""
        self.call_log.append((op, dict(payload)))
        if self.delay_s > 0.0:
            await asyncio.sleep(self.delay_s)
        marker = f"execute:{op}:{len(self.call_log)}"
        self.markers.append(marker)
        return {
            "status": "ok",
            "op": op,
            "target_key": self.target_id,
            "echo": payload,
            "marker": marker,
            "call_index": len(self.call_log),
        }

    async def release(self) -> None:
        """Increment release count; does not terminate or change alive flag."""
        self.release_count += 1
        self.markers.append(f"release:{self.release_count}")
