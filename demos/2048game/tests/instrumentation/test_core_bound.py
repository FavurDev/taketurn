"""Red-phase tests for core/bound.py encode_bounded (64 KiB bound)."""

from __future__ import annotations

import importlib
import json
import sys

import pytest

from src.instrumentation.core import bound
from src.instrumentation.core.bound import MAX_RESULT_BYTES, encode_bounded
from src.instrumentation.core.errors import CoreError, ErrorCode


def _payload_of_exact_bytes(target_bytes: int) -> dict[str, str]:
    # Arrange: probe overhead of base dict with compact args.
    overhead = len(json.dumps({"k": ""}, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    # Act: build padded payload.
    pad = target_bytes - overhead
    payload = {"k": "x" * pad}
    # Assert: helper invariant.
    encoded = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    assert len(encoded) == target_bytes
    return payload


def test_bound_uses_compact_separators() -> None:
    # Arrange
    obj = {"a": 1, "b": 2}
    # Act
    result = encode_bounded(obj)
    small = encode_bounded({"s": "é"})
    # Assert
    assert result == b'{"a":1,"b":2}'
    assert b": " not in result
    assert b", " not in result
    assert "é".encode("utf-8") in small
    assert b"\\u00e9" not in small


def test_bound_round_trip_equals_original() -> None:
    # Arrange
    obj = {"a": 1, "b": [True, None, "x"], "c": {"d": 2.5}}
    # Act
    result = encode_bounded(obj)
    decoded = json.loads(result.decode("utf-8"))
    # Assert
    assert decoded == obj


def test_bound_empty_containers_round_trip() -> None:
    # Arrange
    empty_dict = {}
    empty_list: list[object] = []
    # Act
    r1 = encode_bounded(empty_dict)
    r2 = encode_bounded(empty_list)
    # Assert
    assert r1 == b"{}"
    assert r2 == b"[]"


def test_bound_accepts_exact_limit() -> None:
    # Arrange
    payload = _payload_of_exact_bytes(65536)
    # Act
    result = encode_bounded(payload)
    # Assert
    assert len(result) == 65536


def test_bound_rejects_one_over() -> None:
    # Arrange
    payload = _payload_of_exact_bytes(65537)
    # Act
    with pytest.raises(CoreError) as exc_info:
        encode_bounded(payload)
    # Assert
    assert exc_info.value.code is ErrorCode.RESULT_TOO_LARGE


def test_bound_rejects_far_over_limit() -> None:
    # Arrange
    payload = {"k": "x" * 500000}
    # Act
    with pytest.raises(CoreError) as exc_info:
        encode_bounded(payload)
    # Assert
    assert exc_info.value.code is ErrorCode.RESULT_TOO_LARGE


def test_bound_accepts_just_under_default_limit() -> None:
    # Arrange
    payload = _payload_of_exact_bytes(65535)
    # Act
    result = encode_bounded(payload)
    # Assert
    assert len(result) == 65535


def test_max_result_bytes_constant() -> None:
    # Arrange / Act
    value = MAX_RESULT_BYTES
    bound_mod = bound
    # Assert
    assert value == 65536
    assert bound_mod.MAX_RESULT_BYTES == 65536


def test_bound_counts_bytes_not_chars() -> None:
    # Arrange
    text = "é" * 40000
    big_payload = {"k": text}
    # Act
    with pytest.raises(CoreError) as exc_info:
        encode_bounded(big_payload)
    small = encode_bounded({"s": "é"})
    # Assert
    assert exc_info.value.code is ErrorCode.RESULT_TOO_LARGE
    assert len(small) == len('{"s":"é"}'.encode("utf-8"))
    assert len(small) > len('{"s":"é"}')


def test_bound_rejects_nan_and_unserializable() -> None:
    # Arrange
    nan_payload = {"v": float("nan")}
    bad_payload = {"v": object()}
    # Act
    with pytest.raises(CoreError) as e1:
        encode_bounded(nan_payload)
    with pytest.raises(CoreError) as e2:
        encode_bounded(bad_payload)
    # Assert
    assert e1.value.code is ErrorCode.INTERNAL
    assert e2.value.code is ErrorCode.INTERNAL


def test_bound_internal_message_does_not_leak_payload() -> None:
    # Arrange
    class _Bad:
        def __repr__(self) -> str:
            return "SENTINEL-LEAK-CANARY"

    bad = _Bad()
    # Act
    with pytest.raises(CoreError) as exc_info:
        encode_bounded({"v": bad})
    # Assert
    assert "SENTINEL-LEAK-CANARY" not in exc_info.value.message
    assert "TypeError" in exc_info.value.message


def test_bound_import_isolation() -> None:
    # Arrange
    before = set(sys.modules)
    # Act
    importlib.import_module("src.instrumentation.core.bound")
    # Assert
    after = set(sys.modules) - before
    assert "taketurn" not in after
    assert not any(m == "taketurn" or m.startswith("taketurn.") for m in after)
    assert not any(m == "socket" or m.startswith("socket.") for m in after)
    assert not any(m == "mcp" or m.startswith("mcp.") for m in after)
    assert not any(m == "websockets" or m.startswith("websockets.") for m in after)


def test_bound_custom_limit_and_deep_nesting() -> None:
    # Arrange
    nested: object = {"l": 0}
    for _ in range(50):
        nested = {"n": nested}
    # Act
    small = encode_bounded({"k": "x" * 100}, limit=200)
    with pytest.raises(CoreError) as exc_info:
        encode_bounded({"k": "x" * 100}, limit=50)
    rt = encode_bounded(nested)
    # Assert
    assert len(small) > 0
    assert exc_info.value.code is ErrorCode.RESULT_TOO_LARGE
    assert json.loads(rt.decode("utf-8")) == nested
