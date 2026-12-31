"""Find and mask secrets in text, so reports never print a token."""

from __future__ import annotations

import re
from collections.abc import Sequence

TTIC_TOKEN_PATTERN = re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])")
IDENTIFIER_SHAPED_PATTERN = re.compile(r"^[a-z0-9_]{43}$")
BEARER_PATTERN = re.compile(r"\bbearer\s+([A-Za-z0-9._~+/-]{8,})", re.IGNORECASE)
AUTH_HEADER_PATTERN = re.compile(
    r"""authorization\s*[:=]\s*(?:bearer\s+)?["']?([^\s,;"']{8,})["']?""",
    re.IGNORECASE,
)
MCP_SESSION_ID_PATTERN = re.compile(
    r"""mcp-session-id\s*[:=]\s*["']?([A-Za-z0-9._~+/=-]{8,})["']?""",
    re.IGNORECASE,
)
CREDENTIAL_KEYWORDS = (
    "authorization",
    "bearer",
    "token",
    "api_key",
    "apikey",
    "secret",
    "credential",
    "password",
)
CREDENTIAL_ADJACENCY_WINDOW = 80
MASK_MIN_LEN = 9
DEFAULT_KNOWN_SECRET_ENV = "TAKETURN_SCAN_SECRET"

_ELLIPSIS = "\u2026"


def mask_value(value: str | None) -> str:
    """Return the masked representation of a secret value.

    Values of length >= ``MASK_MIN_LEN`` (9) are rendered as ``abcd…wxyz``
    using U+2026 ellipsis; shorter or ``None`` values collapse to ``…`` so no
    characters are revealed.

    Args:
        value: Raw secret string to mask, or ``None``.

    Returns:
        Masked string safe for reports and logs.
    """
    if value is None or len(value) < MASK_MIN_LEN:
        return _ELLIPSIS
    return f"{value[:4]}{_ELLIPSIS}{value[-4:]}"


def detect_line(line: str, known_secrets: Sequence[str]) -> list[tuple[str, str]]:
    """Find secrets in one line.

    A 43 character lowercase name with an underscore is an identifier, not a token.

    Args:
        line: Single text line.
        known_secrets: Known secret strings to match literally.

    Returns:
        List of ``(detector_name, raw_value)`` tuples, de-duplicated per line.
    """
    candidates: list[tuple[str, str]] = []

    for secret in known_secrets:
        if secret and secret in line:
            candidates.append(("known_secret", secret))

    for match in TTIC_TOKEN_PATTERN.finditer(line):
        candidate = match.group(0)
        if IDENTIFIER_SHAPED_PATTERN.fullmatch(candidate) and "_" in candidate:
            continue
        candidates.append(("ttic_token", candidate))

    for match in BEARER_PATTERN.finditer(line):
        candidates.append(("auth_header", match.group(1)))
    for match in AUTH_HEADER_PATTERN.finditer(line):
        candidates.append(("auth_header", match.group(1)))

    lowered = line.lower()
    line_len = len(line)
    for match in MCP_SESSION_ID_PATTERN.finditer(line):
        window_start = max(0, match.start() - CREDENTIAL_ADJACENCY_WINDOW)
        window_end = min(line_len, match.end() + CREDENTIAL_ADJACENCY_WINDOW)
        window = lowered[window_start:window_end]
        if any(keyword in window for keyword in CREDENTIAL_KEYWORDS):
            candidates.append(("mcp_session_id", match.group(1)))

    emitted: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for pair in candidates:
        if pair not in seen:
            seen.add(pair)
            emitted.append(pair)
    return emitted
