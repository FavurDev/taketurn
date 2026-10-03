"""Project-owned Loguru logging seam.

Sole boundary between application logic and Loguru. Provides session_id
binding, central secret redaction, and library-safe import-time discipline.

The ``session_id`` extra key is exempt from redaction only when its value
is a string matching the ADR-202 opaque-ID shape
(``_OPAQUE_ID_PATTERN``); all other values pass through ``_redact_value``.
"""

# CHANGELOG:
# - Phase 2 Sprint 1: Created project-owned Loguru seam with session_id binding and central redaction.
# - Phase 2 Sprint 2 Task 8: Conditional session_id redaction exemption constrained to ADR-202 opaque IDs.
# - Phase 3 Sprint 3 Task 2: Narrowed high-entropy masking via exemption callback (UUID/obs_/hex-handle legibility).

from __future__ import annotations

import re
import sys
from typing import Any, Callable, Mapping, TextIO

from loguru import logger

REDACTION_MASK = "[REDACTED]"

_TOKEN_PATTERN = re.compile(r"tok_[A-Za-z0-9_\-]{8,}")
_BEARER_PATTERN = re.compile(r"Bearer\s+[A-Za-z0-9_\-\.~\+/=]+")
_HIGH_ENTROPY_PATTERN = re.compile(r"\b[A-Za-z0-9_\-]{32,}\b")
_OPAQUE_ID_PATTERN = re.compile(r"^(?:ses|con)_[0-9a-f]{32}$")
_UUID_PATTERN = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_OBS_ID_PATTERN = re.compile(r"^obs_[0-9a-fA-F]{32}$")
_HEX_HANDLE_PATTERN = re.compile(r"^0x[0-9a-fA-F]+$")
_FINGERPRINT_PATTERN = re.compile(r"sha256:[0-9a-f]{64}")

_DEFAULT_FORMAT = (
    "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
    "<level>{level: <8}</level> | "
    "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> - "
    "<level>{message}</level>"
)


def _high_entropy_replacer(match: re.Match[str]) -> str:
    """Inspect a high-entropy candidate and exempt valid identifier shapes.

    Args:
        match: Regex match whose group 0 is the candidate string.

    Returns:
        The candidate unchanged when it is an exempt identifier, else the redaction mask.
    """
    candidate = match.group(0)
    if _OBS_ID_PATTERN.fullmatch(candidate):
        return candidate
    if _UUID_PATTERN.fullmatch(candidate):
        return candidate
    if _OPAQUE_ID_PATTERN.fullmatch(candidate):
        return candidate
    if _HEX_HANDLE_PATTERN.fullmatch(candidate):
        return candidate
    return REDACTION_MASK


def _redact_string(text: str) -> str:
    """Redact secret material from a string.

    Args:
        text: Raw text that may contain secrets.

    Returns:
        Sanitized text with secrets replaced by the redaction mask.
    """
    if not text or not isinstance(text, str):
        return text
    # IMPLEMENTATION DECISION: shield sha256 content fingerprints before
    # redaction. Rationale: RunPackageWriter persists binding fingerprints
    # (sha256:<64hex> integrity hashes, not secrets) through this redactor,
    # and the replay preflight compares them verbatim — masking the digest
    # makes every bound package unreplayable (TT-142 on all subjects).
    # Alternatives: exempt in _high_entropy_replacer (rejected — the replacer
    # sees only the bare digest without the sha256: prefix, so it cannot
    # distinguish a fingerprint from a genuine secret).
    shields: list[str] = []
    shielded = _FINGERPRINT_PATTERN.sub(lambda m: _shield_fingerprint(m, shields), text)
    redacted = _TOKEN_PATTERN.sub(REDACTION_MASK, shielded)
    redacted = _BEARER_PATTERN.sub(REDACTION_MASK, redacted)
    redacted = _HIGH_ENTROPY_PATTERN.sub(_high_entropy_replacer, redacted)
    for index, digest in enumerate(shields):
        redacted = redacted.replace("\x00" + str(index) + "\x00", digest)
    return redacted


def _shield_fingerprint(match: re.Match[str], shields: list[str]) -> str:
    """Park a sha256 fingerprint behind a control-character placeholder.

    Args:
        match: Regex match whose group 0 is the full fingerprint token.
        shields: Collector receiving parked tokens in encounter order.

    Returns:
        Placeholder restored verbatim after redaction completes.
    """
    shields.append(match.group(0))
    return "\x00" + str(len(shields) - 1) + "\x00"


def _redact_value(val: Any) -> Any:
    """Recursively redact secrets in arbitrary values.

    Args:
        val: Value to sanitize (str, mapping, list, tuple, or other).

    Returns:
        Sanitized value with structure preserved.
    """
    if isinstance(val, str):
        return _redact_string(val)
    if isinstance(val, Mapping):
        return {k: _redact_value(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_redact_value(item) for item in val]
    if isinstance(val, tuple):
        return tuple(_redact_value(item) for item in val)
    return val


def _central_redact_patcher(record: Any) -> None:
    """Sanitize a Loguru record in place before sink emission.

    Args:
        record: Loguru record mapping with ``message`` and ``extra`` keys.
    """
    message = record.get("message")
    if isinstance(message, str):
        record["message"] = _redact_string(message)
    extra = record.get("extra")
    if isinstance(extra, dict):
        for key, val in list(extra.items()):
            if key == "session_id" and isinstance(val, str) and _OPAQUE_ID_PATTERN.fullmatch(val):
                continue
            extra[key] = _redact_value(val)


logger.remove()
logger.configure(patcher=_central_redact_patcher)


class TakeTurnLogger:
    """Project-owned logger wrapping a Loguru logger."""

    def __init__(self, inner_logger: Any) -> None:
        """Store the wrapped Loguru logger.

        Args:
            inner_logger: Bound or patched Loguru logger instance.
        """
        self._inner: Any = inner_logger

    def bind(self, **kwargs: Any) -> TakeTurnLogger:
        """Return a new logger with extra context bound.

        Args:
            kwargs: Extra context keys to bind.

        Returns:
            New TakeTurnLogger wrapping the bound inner logger.
        """
        return TakeTurnLogger(self._inner.bind(**kwargs))

    def debug(self, message: str, *args: Any, **kwargs: Any) -> None:
        """Emit a debug record.

        Args:
            message: Message template to emit.
            args: Positional format arguments forwarded to Loguru.
            kwargs: Keyword arguments forwarded to Loguru.
        """
        self._inner.opt(depth=1).debug(message, *args, **kwargs)

    def info(self, message: str, *args: Any, **kwargs: Any) -> None:
        """Emit an info record.

        Args:
            message: Message template to emit.
            args: Positional format arguments forwarded to Loguru.
            kwargs: Keyword arguments forwarded to Loguru.
        """
        self._inner.opt(depth=1).info(message, *args, **kwargs)

    def warning(self, message: str, *args: Any, **kwargs: Any) -> None:
        """Emit a warning record.

        Args:
            message: Message template to emit.
            args: Positional format arguments forwarded to Loguru.
            kwargs: Keyword arguments forwarded to Loguru.
        """
        self._inner.opt(depth=1).warning(message, *args, **kwargs)

    def error(self, message: str, *args: Any, **kwargs: Any) -> None:
        """Emit an error record.

        Args:
            message: Message template to emit.
            args: Positional format arguments forwarded to Loguru.
            kwargs: Keyword arguments forwarded to Loguru.
        """
        self._inner.opt(depth=1).error(message, *args, **kwargs)

    def critical(self, message: str, *args: Any, **kwargs: Any) -> None:
        """Emit a critical record.

        Args:
            message: Message template to emit.
            args: Positional format arguments forwarded to Loguru.
            kwargs: Keyword arguments forwarded to Loguru.
        """
        self._inner.opt(depth=1).critical(message, *args, **kwargs)

    def exception(self, message: str, *args: Any, **kwargs: Any) -> None:
        """Emit an exception record with traceback.

        Args:
            message: Message template to emit.
            args: Positional format arguments forwarded to Loguru.
            kwargs: Keyword arguments forwarded to Loguru.
        """
        self._inner.opt(depth=1).exception(message, *args, **kwargs)


def get_logger(session_id: str | None = None) -> TakeTurnLogger:
    """Retrieve a project logger, optionally bound to a session.

    Args:
        session_id: Optional session identifier to bind into extra context.

    Returns:
        TakeTurnLogger wrapping a redaction-patched Loguru logger.
    """
    base: Any = logger.patch(_central_redact_patcher)
    if session_id is not None:
        return TakeTurnLogger(base.bind(session_id=session_id))
    return TakeTurnLogger(base)


def add_sink(
    sink: TextIO | Callable[[str], None] | str,
    level: str = "DEBUG",
    format_string: str | None = None,
    **kwargs: Any,
) -> int:
    """Attach a sink to the shared Loguru logger.

    Args:
        sink: Stream, callable, or path sink.
        level: Minimum level for this sink.
        format_string: Optional format; defaults to the safe default format.
        kwargs: Additional options forwarded to ``logger.add``.

    Returns:
        Sink identifier usable with :func:`remove_sink`.
    """
    chosen = format_string if format_string is not None else _DEFAULT_FORMAT
    return int(logger.add(sink, level=level, format=chosen, **kwargs))


def remove_sink(sink_id: int) -> None:
    """Remove a previously added sink.

    Args:
        sink_id: Identifier returned by :func:`add_sink`.
    """
    logger.remove(sink_id)


def configure_logging(
    sink: TextIO | Callable[[str], None] | str | None = None,
    level: str = "INFO",
    format_string: str | None = None,
) -> int:
    """Reset sinks and attach a single consumer-configured sink.

    Args:
        sink: Stream, callable, or path sink; defaults to stderr.
        level: Minimum level for the sink.
        format_string: Optional format override.

    Returns:
        Sink identifier for the newly added sink.
    """
    logger.remove()
    target: TextIO | Callable[[str], None] | str = sink if sink is not None else sys.stderr
    return add_sink(sink=target, level=level, format_string=format_string)


def reset_logging() -> None:
    """Remove all sinks, leaving a clean no-sink state."""
    logger.remove()
