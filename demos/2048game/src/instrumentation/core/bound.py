"""Compact UTF-8 JSON serializer with 64 KiB bound (ADR-206). Stdlib only."""

from __future__ import annotations

import json

from src.instrumentation.core.errors import CoreError, ErrorCode

MAX_RESULT_BYTES: int = 65536


def encode_bounded(obj: object, limit: int = MAX_RESULT_BYTES) -> bytes:
    """Serialize obj to compact UTF-8 JSON bytes, rejecting output over limit.

    Args:
        obj: JSON-ready object to serialize.
        limit: Maximum accepted byte length (inclusive bound).

    Returns:
        Compact UTF-8 JSON encoding of obj.

    Raises:
        CoreError: RESULT_TOO_LARGE when encoded length exceeds limit;
            INTERNAL carrying only the exception class name on
            non-serializable input or NaN/Infinity.
    """
    try:
        encoded = json.dumps(
            obj, separators=(",", ":"), ensure_ascii=False, allow_nan=False
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise CoreError(ErrorCode.INTERNAL, "encode_bounded: " + type(exc).__name__) from exc
    if len(encoded) > limit:
        raise CoreError(
            ErrorCode.RESULT_TOO_LARGE, "encode_bounded: result exceeds " + str(limit) + " bytes"
        )
    return encoded
