"""Unit tests for harness.portline.parse_port_line (Phase 4 Sprint 2 Task 1, AC-1)."""

from __future__ import annotations

import pytest

from harness.errors import PortLineError
from harness.portline import parse_port_line


def test_parse_port_line_returns_one_for_minimum_port() -> None:
    # Arrange
    line = "MCP_PORT=1"
    # Act
    result = parse_port_line(line)
    # Assert
    assert result == 1
    assert type(result) is int


def test_parse_port_line_returns_65535_for_maximum_port() -> None:
    # Arrange
    line = "MCP_PORT=65535"
    # Act
    result = parse_port_line(line)
    # Assert
    assert result == 65535


def test_parse_port_line_strips_surrounding_whitespace() -> None:
    # Arrange
    line = "  MCP_PORT=4321  \r\n"
    # Act
    result = parse_port_line(line)
    # Assert
    assert result == 4321


def test_parse_port_line_accepts_leading_zeros() -> None:
    # Arrange
    line = "MCP_PORT=0042"
    # Act
    result = parse_port_line(line)
    # Assert
    assert result == 42


@pytest.mark.parametrize(
    "line",
    [
        "",
        "   ",
        "noise",
        "MCP_PORT",
        "PORT=5",
        "mcp_port=5",
        "xMCP_PORT=5",
        "prefix MCP_PORT=5",
    ],
)
def test_parse_port_line_returns_none_for_unrelated_lines(line: str) -> None:
    # Act
    result = parse_port_line(line)
    # Assert
    assert result is None


def test_parse_port_line_raises_for_empty_value() -> None:
    # Arrange
    line = "MCP_PORT="
    # Act
    with pytest.raises(PortLineError) as excinfo:
        parse_port_line(line)
    # Assert
    assert excinfo.value.reason == "malformed_port_line"


@pytest.mark.parametrize(
    "line",
    [
        "MCP_PORT=abc",
        "MCP_PORT=12x",
        "MCP_PORT=1.5",
        "MCP_PORT=0x10",
    ],
)
def test_parse_port_line_raises_for_non_digit_values(line: str) -> None:
    # Act
    with pytest.raises(PortLineError) as excinfo:
        parse_port_line(line)
    # Assert
    assert excinfo.value.reason == "malformed_port_line"


@pytest.mark.parametrize("line", ["MCP_PORT=+5", "MCP_PORT=-5"])
def test_parse_port_line_raises_for_signed_values(line: str) -> None:
    # Act / Assert
    with pytest.raises(PortLineError) as excinfo:
        parse_port_line(line)
    assert excinfo.value.reason == "malformed_port_line"


def test_parse_port_line_raises_for_zero() -> None:
    # Arrange
    line = "MCP_PORT=0"
    # Act / Assert
    with pytest.raises(PortLineError) as excinfo:
        parse_port_line(line)
    assert excinfo.value.reason == "malformed_port_line"


@pytest.mark.parametrize("line", ["MCP_PORT=65536", "MCP_PORT=999999999999"])
def test_parse_port_line_raises_for_out_of_range(line: str) -> None:
    # Act / Assert
    with pytest.raises(PortLineError) as excinfo:
        parse_port_line(line)
    assert excinfo.value.reason == "malformed_port_line"


def test_parse_port_line_raises_port_line_error_for_overlong_digit_string() -> None:
    # Arrange
    line = "MCP_PORT=" + ("9" * 5000)
    # Act / Assert
    with pytest.raises(PortLineError) as excinfo:
        parse_port_line(line)
    assert excinfo.value.reason == "malformed_port_line"


@pytest.mark.parametrize(
    "line",
    [
        "MCP_PORT=8080 extra",
        "MCP_PORT=8080x",
        "MCP_PORT=80 80",
    ],
)
def test_parse_port_line_raises_for_trailing_garbage(line: str) -> None:
    # Act / Assert
    with pytest.raises(PortLineError) as excinfo:
        parse_port_line(line)
    assert excinfo.value.reason == "malformed_port_line"


def test_parse_port_line_rejects_non_text_input() -> None:
    # Act / Assert
    with pytest.raises(PortLineError) as excinfo:
        parse_port_line(None)  # type: ignore[arg-type]
    assert excinfo.value.reason == "malformed_port_line"
