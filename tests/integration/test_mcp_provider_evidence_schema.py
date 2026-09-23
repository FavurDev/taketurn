"""Appended TEST 7/8 evidence-schema tests."""

from __future__ import annotations

import json
from pathlib import Path

ROOT_EVIDENCE = Path(__file__).resolve().parent.parent.parent
_HTTP_PATH = (
    ROOT_EVIDENCE / "probes" / "spikes" / "reports" / "mcp_provider_live_streamable_http.json"
)
_STDIO_PATH = ROOT_EVIDENCE / "probes" / "spikes" / "reports" / "mcp_provider_live_stdio.json"
_OPS = ["list_tools", "call_tool", "list_resources", "read_resource"]


def test_live_mcp_provider_evidence_streamable_http_schema() -> None:
    # Arrange
    required = [
        "provider",
        "transport",
        "endpoint",
        "handshake_revision",
        "operations_verified",
        "fingerprints_v1",
        "timestamp",
    ]
    # Act
    data = json.loads(_HTTP_PATH.read_text(encoding="utf-8"))
    # Assert
    for key in required:
        assert key in data and data[key], f"Missing key: {key}"
    assert data["transport"] == "streamable-http"
    assert data["operations_verified"] == _OPS


def test_live_mcp_provider_evidence_stdio_schema() -> None:
    # Arrange
    required = [
        "provider",
        "transport",
        "command",
        "handshake_revision",
        "operations_verified",
        "fingerprints_v1",
        "timestamp",
    ]
    # Act
    data = json.loads(_STDIO_PATH.read_text(encoding="utf-8"))
    # Assert
    for key in required:
        assert key in data and data[key], f"Missing key: {key}"
    assert data["transport"] == "stdio"
    assert data["operations_verified"] == _OPS
