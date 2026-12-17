"""Single parser for the frozen game readiness line ``MCP_PORT=<n>``.

Shared by the harness launcher and the conformance launcher so there is
exactly one ``MCP_PORT=`` grammar in the harness environment.
"""

from __future__ import annotations

from harness.errors import PortLineError

PREFIX: str = "MCP_PORT="
MIN_PORT: int = 1
MAX_PORT: int = 65535


def parse_port_line(line: str) -> int | None:
    """Parse a single stdout line for the ``MCP_PORT=<n>`` readiness marker.

    Args:
        line: One line of child stdout text (may include surrounding whitespace
            or line endings).

    Returns:
        The parsed TCP port in ``1..65535`` when the line is a valid
        ``MCP_PORT=`` line, or ``None`` for any unrelated line.

    Raises:
        PortLineError: With ``reason="malformed_port_line"`` if ``line`` is not
            a ``str`` or starts with ``MCP_PORT=`` followed by an empty,
            non-ASCII-digit, signed, out-of-range, or trailing-garbage value.
    """
    if not isinstance(line, str):
        raise PortLineError("port line must be text", reason="malformed_port_line")

    stripped = line.strip()
    if not stripped.startswith(PREFIX):
        return None

    value = stripped[len(PREFIX) :]
    if not value:
        raise PortLineError("empty MCP_PORT value", reason="malformed_port_line")
    if not (value.isascii() and value.isdigit()):
        raise PortLineError(
            f"malformed MCP_PORT value: {value}",
            reason="malformed_port_line",
        )
    if len(value) > 5:
        raise PortLineError(
            f"MCP_PORT out of range: {value[:32]}",
            reason="malformed_port_line",
        )

    number = int(value)
    if number < MIN_PORT or number > MAX_PORT:
        raise PortLineError(
            f"MCP_PORT out of range: {number}",
            reason="malformed_port_line",
        )
    return number
