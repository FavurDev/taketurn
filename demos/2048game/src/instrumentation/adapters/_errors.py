"""Adapter start error shared by both adapters and the supervisor. Stdlib only, no imports."""


class AdapterStartError(Exception):
    """Typed class (a) start failure carrying a token-free reason phrase."""

    def __init__(self, reason: str) -> None:
        """Store the reason and pass it to the base exception."""
        super().__init__(reason)
        self.reason = reason

    def __str__(self) -> str:
        """Return the reason unchanged."""
        return self.reason

    def __repr__(self) -> str:
        """Return a debug representation with the reason."""
        return "AdapterStartError(reason=" + repr(self.reason) + ")"


__all__ = ["AdapterStartError"]
