"""Red-phase documentation-verification suite for the TTIC v1 contract.

Verifies protocol/ttic-v1.md per blueprint TDD Test Structure.
Filesystem read-only; no GUI, no network, no external services.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC_PATH = ROOT / "protocol" / "ttic-v1.md"
SRC_DIR = ROOT / "src" / "taketurn"

FAILURE_MODES = [
    "invalid token",
    "wrong session",
    "rejected origin",
    "unsupported major version",
    "oversized message",
    "malformed JSON",
    "unknown request ID",
    "duplicate response",
]


def _read_doc() -> str:
    # Arrange helper: raises FileNotFoundError while doc absent (red phase).
    return DOC_PATH.read_text(encoding="utf-8")


def test_doc_01_exists_and_substantial():
    # Arrange
    path = DOC_PATH
    # Act
    assert path.exists(), f"missing doc: {path}"
    size = path.stat().st_size
    # Assert
    assert size > 2000, f"doc too small: {size} bytes"


def test_doc_02_mcp_non_conformance_statement():
    # Arrange
    text = _read_doc()
    # Act
    lowered = text.lower()
    # Assert
    assert "mcp-shaped" in lowered or "mcp shaped" in lowered, "missing MCP-shaped statement"
    assert "not a conforming mcp server" in lowered, "missing non-conformance statement"


def test_doc_03_transport_marked_provisional():
    # Arrange
    text = _read_doc()
    upper = text.upper()
    # Act
    checks = {
        "PROVISIONAL": "PROVISIONAL" in upper,
        "Phase 4 browser spike": ("PHASE 4" in upper and "BROWSER" in upper),
    }
    missing = [k for k, v in checks.items() if not v]
    # Assert
    assert not missing, f"missing provisional markers: {missing}"


def test_doc_04_handshake_fields_complete():
    # Arrange
    text = _read_doc()
    # Act
    section = text[text.lower().find("taketurn/register"):] if "taketurn/register" in text else ""
    tokens = ["protocolVersion", "token", "sessionId", "application"]
    missing = [t for t in tokens if t not in section]
    lowered = section.lower()
    # Assert
    assert section, "taketurn/register section missing"
    assert not missing, f"missing handshake fields: {missing}"
    assert "success" in lowered and "failure" in lowered, "handshake missing success/failure responses"


def test_doc_05_error_shape_closed_with_rationale():
    # Arrange
    text = _read_doc()
    # Act
    lowered = text.lower()
    err_idx = lowered.find("error")
    section = text[err_idx:] if err_idx >= 0 else ""
    upper_section = section.upper()
    # Assert
    assert "rationale" in section.lower(), "error-shape rationale missing"
    assert "decision" in section.lower(), "error-shape decision missing"
    assert "TBD" not in upper_section, "error-shape section contains TBD"
    assert "TODO" not in upper_section, "error-shape section contains TODO"
    assert "open question" not in section.lower(), "error-shape section contains open-question marker"
    assert "open-question" not in section.lower(), "error-shape section contains open-question marker"


def test_doc_06_version_rejection_actionable():
    # Arrange
    text = _read_doc()
    lowered = text.lower()
    # Act
    has_reject = "unsupported major version" in lowered
    names_supported = "supported version" in lowered or "supports version 1" in lowered or "supported: 1" in lowered
    # Assert
    assert has_reject, "version rejection rule missing"
    assert names_supported, "actionable rejection must name the supported version"


def test_doc_07_bounds_and_limits_specified():
    # Arrange
    text = _read_doc()
    # Act
    checks = {
        "1048576": "1048576" in text,
        "1 MiB": ("1 mib" in text.lower()),
        "5s call timeout": ("5" in text and "timeout" in text.lower()),
        "connection limit 4": ("4" in text and "connection" in text.lower()),
        "competing-instance": ("competing" in text.lower()),
    }
    missing = [k for k, v in checks.items() if not v]
    # Assert
    assert not missing, f"missing bounds: {missing}"


def test_doc_08_unknown_fields_preserved():
    # Arrange
    text = _read_doc()
    lowered = text.lower()
    # Act
    assert "unknown" in lowered and "preserv" in lowered, "unknown-field preservation missing"


def test_doc_09_all_eight_failure_modes_present():
    # Arrange
    text = _read_doc()
    lowered = text.lower()
    # Act
    missing = [m for m in FAILURE_MODES if m.lower() not in lowered]
    # Assert
    assert not missing, f"missing failure modes: {missing}"
    assert "response" in lowered, "failure modes lack specified responses"


def test_doc_10_task_5_example_placeholders():
    # Arrange
    text = _read_doc()
    # Act
    assert "placeholder" in text.lower() and "task 5" in text.lower(), "Task 5 placeholders missing"


def test_doc_11_adr_013_boundary_clean():
    # Arrange
    src = SRC_DIR
    # Act
    assert src.is_dir(), f"missing src dir: {src}"
    files = sorted(p.name for p in src.rglob("*") if p.is_file())
    # Assert
    assert files == ["__init__.py"], f"ADR-013 boundary violated: {files}"
