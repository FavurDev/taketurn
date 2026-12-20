"""Headless TDD red-phase fingerprint guard for the 8 frozen Phase 5 tool descriptors (F1).

The 8 expected sha256: digests below were derived from the pre-change 8-entry
``TOOLS`` registry in ``demos/2048game/src/instrumentation/core/tools.py`` using
the frozen v1 algorithm (canonical JSON of ``{"name", "inputSchema"}``,
``sort_keys=True``, ``separators=(",", ":")``, ``ensure_ascii=False``,
``allow_nan=False``, UTF-8, SHA-256). Stdlib + pytest only; no ``taketurn`` import.
"""

from __future__ import annotations

import hashlib
import json

from src.instrumentation.core.tools import TOOLS

PHASE5_TOOL_FINGERPRINTS: dict[str, str] = {
    "get_state": "sha256:cba571304633ba586fd757111e0254570415c7333c7b8183a501519dc7fae4f7",
    "list_achievements": "sha256:c376d918507cd13ba965a644e477ff32ed9749e778906b909a7d7c01d90e90fd",
    "get_ready": "sha256:46c8603bee01137305b89dcfe305a616ae1266db3fe993701b67543b80f04a4b",
    "reset": "sha256:57ee0c9e11441606a8c70b4f16c2c98c7fa51d742d3d9ad80f1f0c66a5cf45d1",
    "load_board": "sha256:42e63fa203376db486ff7d3161777f0ab5b83fa41d6fec569e3b35977ac30dee",
    "set_seed": "sha256:0c0335d5bd758589eb22ad3f925d0fdef95fa84c0962f08182587e69c1407650",
    "set_high_score_path": "sha256:ff67e578a7a9cec1f49d5156a6e99e954eb68992ff37dcdfcc705f5e8469170c",
    "get_capabilities": "sha256:72b992cde8d139255f8605fbde02886c3c08c1bfc0f31169bd2096156dbc0326",
}


def _fingerprint_v1(name: str, input_schema: dict) -> str:
    """Compute the frozen v1 canonical-JSON SHA-256 tool descriptor fingerprint."""
    payload = {"name": name, "inputSchema": input_schema}
    canonical = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(canonical).hexdigest()


def test_phase5_tool_fingerprints_byte_stable():
    """F1: the 8 prior tool descriptors match frozen Phase 5 digests and precede the 2 new tools."""
    # Arrange
    frozen_names = list(PHASE5_TOOL_FINGERPRINTS.keys())

    # Act
    actual_digests = {
        name: _fingerprint_v1(TOOLS[name].name, TOOLS[name].input_schema)
        for name in frozen_names
        if name in TOOLS
    }
    tool_order = list(TOOLS.keys())

    # Assert
    assert len(actual_digests) == 8
    for name, expected_digest in PHASE5_TOOL_FINGERPRINTS.items():
        assert actual_digests[name] == expected_digest, f"fingerprint drift on tool {name}"
    assert "simulate_move" in TOOLS
    assert "get_rules" in TOOLS
    assert "simulate_move" not in PHASE5_TOOL_FINGERPRINTS
    assert "get_rules" not in PHASE5_TOOL_FINGERPRINTS
    assert tool_order[:8] == frozen_names
