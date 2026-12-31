"""Keeps the steps of one action together on a backend whose windows share one keyboard.

Windows and Linux X11 adapters do not have the extra methods of
:class:`~taketurn.window.adapters.base.SharedSeatAdapter`. For them everything here does nothing,
and they work as they always did.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator, Sequence

from taketurn.errors import CapabilityUnavailableError
from taketurn.window.adapters.base import SharedSeatAdapter, WindowPlatformAdapter

_SHARED_SEAT_BACKEND = "selkies-wayland"


def shared_seat(adapter: object) -> SharedSeatAdapter | None:
    """Return the adapter as a shared-seat adapter, or None when it is not one."""
    return adapter if isinstance(adapter, SharedSeatAdapter) else None


def require_whole(adapter: WindowPlatformAdapter, operation: str) -> SharedSeatAdapter | None:
    """Return the shared-seat adapter, or None for a backend that needs none.

    Raises:
        CapabilityUnavailableError: If the backend has a shared seat, but a wrapper around its
            adapter hides the methods for it. The steps could then not be kept together.
    """
    seat = shared_seat(adapter)
    if seat is None:
        profile = adapter.capability_profile()
        if getattr(profile, "backend", None) == _SHARED_SEAT_BACKEND:
            error = CapabilityUnavailableError(
                "shared_seat",
                profile.platform,
                profile.backend,
                operation,
                "UNAVAILABLE",
                "The adapter is wrapped by a program that does not forward the methods of "
                "SharedSeatAdapter, so the steps of this action could not be kept together. "
                "Nothing was sent",
            )
            error.recovery_hint = (
                "Forward seat_sequence, input_batch, take_receipt, verify_owner, let_go and "
                "capability_contract in the wrapper, or send single keys and clicks."
            )
            raise error
    return seat


@contextlib.contextmanager
def input_batch(
    adapter: WindowPlatformAdapter,
    handle: str,
    operation: str,
    keys: Sequence[str] = (),
    held_button: str | None = None,
) -> Iterator[None]:
    """Run the steps of one action as one, where the backend can.

    Raises:
        CapabilityUnavailableError: If the action holds a button down that the desktop can only
            click with. Nothing was sent then.
    """
    seat = require_whole(adapter, operation)
    if seat is None:
        yield
        return
    refuse = getattr(seat, "refuse_unholdable", None)
    if held_button is not None and refuse is not None:
        refuse(held_button, operation)
    with seat.input_batch(handle, operation, keys):
        yield


__all__ = ["input_batch", "require_whole", "shared_seat"]
