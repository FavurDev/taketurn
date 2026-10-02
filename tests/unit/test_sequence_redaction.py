"""Red-phase unit tests for EvidenceRedactor (Phase 6 Sprint 3 Task 1)."""

from __future__ import annotations

import copy
from dataclasses import dataclass

from taketurn.sequence.evidence import EvidenceRedactor


def test_redactor_key_pattern_masks_sensitive_keys() -> None:
    # Arrange
    payload = {
        "session_token": "abc",
        "api_key": "abc",
        "Api-Key": "abc",
        "api-key": "abc",
        "password": "abc",
        "Authorization": "abc",
        "credential": "abc",
        "cookie": "abc",
        "bearer_token": "abc",
        "BEARER": "abc",
        "secret": "abc",
        "label": "keep-me",
    }
    # Act
    result = EvidenceRedactor.redact(payload)
    # Assert
    assert isinstance(result, dict)
    for key in (
        "session_token",
        "api_key",
        "Api-Key",
        "api-key",
        "password",
        "Authorization",
        "credential",
        "cookie",
        "bearer_token",
        "BEARER",
        "secret",
    ):
        assert result[key] == "[REDACTED]", f"key {key!r} not masked"
    assert result["label"] == "keep-me"


def test_redactor_string_values_delegated_to_redact_value() -> None:
    # Arrange
    payload = {
        "a": "tok_123456789abc",
        "b": "Bearer secret_value_xyz",
        "c": "abcdef0123456789abcdef0123456789",
    }
    # Act
    result = EvidenceRedactor.redact(payload)
    # Assert
    assert isinstance(result, dict)
    assert result["a"] == "[REDACTED]"
    assert result["b"] == "[REDACTED]"
    assert result["c"] == "[REDACTED]"


def test_redactor_truncates_large_string_payload() -> None:
    # Arrange
    large_str = "x " * 150000
    # Act
    result = EvidenceRedactor.redact(large_str)
    # Assert
    assert isinstance(result, dict)
    assert result["truncated"] is True
    assert result["original_bytes"] == 300000
    assert result["preview"].startswith("x " * 512)
    assert "[TRUNCATED" in result["preview"]


def test_redactor_truncation_preview_contains_no_secret_substring() -> None:
    # Arrange: oversized string with a planted Bearer secret inside the preview window.
    planted_token = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789ab"
    secret = "Bearer " + planted_token
    large_str = secret + " " + ("x" * 300000)
    assert len(large_str.encode("utf-8")) > 262144
    # Act
    result = EvidenceRedactor.redact(large_str)
    # Assert: preview is built from the redacted string, no secret survives.
    assert isinstance(result, dict)
    assert result["truncated"] is True
    assert result["original_bytes"] == len(large_str.encode("utf-8"))
    preview = result["preview"]
    assert planted_token not in preview
    assert secret not in preview
    assert "[REDACTED]" in preview


def test_redactor_truncates_large_bytes_payload() -> None:
    # Arrange
    large_bytes = b"y" * 300000
    # Act
    result = EvidenceRedactor.redact(large_bytes)
    # Assert
    assert result == {"truncated": True, "original_bytes": 300000}


def test_regression_secret_across_truncation_boundary_never_leaks() -> None:
    """Regression: gauntlet-0bf07e4eee61 qa_engineer — secret leakage in truncated evidence.

    A Bearer secret planted so it straddles the 1024-char preview boundary must
    never survive in the truncated preview produced by the real
    EvidenceRedactor (redact-before-truncate). Fails on truncate-then-redact.
    """
    # Arrange: filler pushes the secret across the preview cut point.
    planted_token = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789ab"
    secret = "Bearer " + planted_token
    prefix = "x" * 1000
    assert len(prefix) < 1024 < len(prefix) + len(secret)
    large_str = prefix + secret + ("y" * 300000)
    assert len(large_str.encode("utf-8")) > 262144
    # Act
    result = EvidenceRedactor.redact(large_str)
    # Assert: preview carries the redaction marker, never the secret.
    assert isinstance(result, dict)
    assert result["truncated"] is True
    preview = result["preview"]
    assert planted_token not in preview
    assert secret not in preview
    assert "[REDACTED]" in preview


def test_redactor_purity_totality_on_odd_shapes() -> None:
    # Arrange
    @dataclass
    class Odd:
        token: str = "tok_123456789abc"

    class Raiser:
        @property
        def __dict__(self) -> dict:  # type: ignore[override]
            raise RuntimeError("boom")

    odd_input = {
        "nested": {"deep": [{"k": ("a", "b")}]},
        "as_set": {1, 2, 3},
        "as_frozen": frozenset({4, 5}),
        "as_tuple": (1, [2, {"secret": "s"}]),
        "as_none": None,
        "as_obj": Odd(),
        "as_raiser": Raiser(),
        "as_bytes": bytearray(b"abc"),
    }
    snapshot = copy.deepcopy({"nested": odd_input["nested"], "as_tuple": odd_input["as_tuple"]})
    # Act
    result = EvidenceRedactor.redact(odd_input)
    # Assert
    assert result is not None
    assert odd_input["nested"] == snapshot["nested"]
    assert odd_input["as_tuple"] == snapshot["as_tuple"]
