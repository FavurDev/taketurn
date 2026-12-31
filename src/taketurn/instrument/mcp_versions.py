"""The MCP versions that TakeTurn speaks. This is their one home.

``2026-07-28`` has no handshake: each request names its version, and
``server/discover`` says which versions a server knows. ``2025-11-25`` agrees on
a version once, with ``initialize``.
"""

from __future__ import annotations

from typing import Final

PREFERRED_VERSION: Final[str] = "2026-07-28"
HANDSHAKE_VERSION: Final[str] = "2025-11-25"

SUPPORTED_VERSIONS: Final[tuple[str, ...]] = ("2026-07-28", "2025-11-25")
"""In order of preference."""

SUPPORTED_TEXT: Final[str] = "2026-07-28 or 2025-11-25"
"""The versions as an error names them."""
