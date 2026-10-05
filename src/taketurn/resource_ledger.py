"""Per-session cleanup ownership ledger (split from session.py, ADR-207)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from taketurn.models import CleanupWarning, ResourceKind

__all__ = ["ResourceEntry", "ResourceLedger"]


@dataclass(frozen=True)
class ResourceEntry:
    """A registered resource and its async releaser."""

    kind: ResourceKind
    handle: str
    releaser: Callable[[], Awaitable[None]]


class ResourceLedger:
    """Per-session cleanup ownership ledger (ADR-207)."""

    def __init__(self) -> None:
        """Initialize an empty, unreleased resource ledger."""
        self._entries: list[ResourceEntry] = []
        self._released: bool = False

    def register(
        self,
        kind: ResourceKind,
        handle: str,
        releaser: Callable[[], Awaitable[None]],
    ) -> None:
        """Register a resource entry onto the ledger in append order.

        Args:
            kind: Kind of resource (TASK, LOCK, FILE_HANDLE, TOKEN, INPUT_HOLD).
            handle: Distinct string handle or identifier for the resource.
            releaser: Zero-argument async callable that releases the resource.

        Raises:
            ValueError: If handle is empty or releaser is not callable.
            RuntimeError: If called after the ledger has been released.
        """
        if self._released:
            raise RuntimeError("Cannot register resource on already-released ResourceLedger")
        if not isinstance(handle, str) or not handle:
            raise ValueError("handle must be a non-empty string")
        if not callable(releaser):
            raise ValueError("releaser must be a callable returning an Awaitable")
        self._entries.append(ResourceEntry(kind=kind, handle=handle, releaser=releaser))

    @property
    def resource_count(self) -> int:
        """Return the current number of registered resources."""
        return len(self._entries)

    async def release_all(self) -> list[CleanupWarning]:
        """Release all registered resources in reverse registration order.

        Awaits each releaser exactly once inside an isolated try/except.
        Captures any exception as a CleanupWarning without re-raising.
        Idempotent: Subsequent calls return [] immediately without invoking releasers.

        Returns:
            List of CleanupWarning instances for any releasers that raised.
        """
        if self._released:
            return []
        self._released = True
        warnings: list[CleanupWarning] = []
        remaining_entries = list(self._entries)
        self._entries = []
        while remaining_entries:
            current_entry = remaining_entries.pop()
            try:
                await current_entry.releaser()
            except Exception as exc:
                warnings.append(
                    CleanupWarning(
                        kind=current_entry.kind,
                        handle=current_entry.handle,
                        message=str(exc),
                    )
                )
        return warnings
