"""Red-phase tests for _log.emit_line (AC-1, AC-2). Headless, deterministic, AAA."""

from __future__ import annotations

import io

from src.instrumentation._log import emit_line


class _RecordingStream:
    """Test double capturing written lines."""

    def __init__(self) -> None:
        """Initialise the empty writes list."""
        self.writes: list[str] = []

    def write(self, text: str) -> int:
        """Record one write and report its length."""
        self.writes.append(text)
        return len(text)

    def flush(self) -> None:
        """Accept the flush call as a no-op."""
        return None


class _RaisingStream:
    """Test double whose write raises a configured error."""

    def __init__(self, error: Exception) -> None:
        """Store the error to raise on write."""
        self.error = error
        self.attempts = 0

    def write(self, text: str) -> int:
        """Record the attempt then raise."""
        self.attempts += 1
        raise self.error


def test_emit_line_writes_exactly_one_prefixed_line():
    # Arrange
    stream = _RecordingStream()
    # Act
    emit_line(stream, "hello")
    # Assert
    assert len(stream.writes) == 1
    assert stream.writes[0].startswith("favur2048: instrumentation ")
    assert stream.writes[0].endswith("\n")
    assert "hello" in stream.writes[0]


def test_emit_line_collapses_embedded_newlines():
    # Arrange
    stream = _RecordingStream()
    # Act
    emit_line(stream, "a\nb\r\nc\rd")
    # Assert
    assert len(stream.writes) == 1
    assert "\r" not in stream.writes[0]
    assert stream.writes[0].count("\n") == 1
    assert stream.writes[0].endswith("\n")
    for token in ("a", "b", "c", "d"):
        assert token in stream.writes[0]


def test_emit_line_collapses_consecutive_newlines():
    # Arrange
    stream = _RecordingStream()
    # Act
    emit_line(stream, "x\n\n\ny")
    # Assert
    assert len(stream.writes) == 1
    assert stream.writes[0].endswith("\n")
    assert "\n" not in stream.writes[0][:-1]


def test_emit_line_swallows_oserror_from_write():
    # Arrange
    stream = _RaisingStream(OSError("boom"))
    # Act
    result = emit_line(stream, "msg")
    # Assert
    assert result is None
    assert stream.attempts == 1


def test_emit_line_swallows_closed_stream_value_error():
    # Arrange
    stream = io.StringIO()
    stream.close()
    # Act
    result = emit_line(stream, "msg")
    # Assert
    assert result is None


def test_emit_line_accepts_a_non_string_message():
    # Arrange
    stream = _RecordingStream()
    # Act
    emit_line(stream, 42)
    emit_line(stream, None)
    # Assert
    assert len(stream.writes) == 2
    assert stream.writes[0].startswith("favur2048: instrumentation ")
    assert stream.writes[1].startswith("favur2048: instrumentation ")
    assert "None" in stream.writes[1]


def test_emit_line_output_never_contains_a_token():
    # Arrange
    stream = _RecordingStream()
    # Act
    emit_line(stream, "tool failed")
    # Assert
    assert "token" not in stream.writes[0]
    assert "tool failed" in stream.writes[0]
