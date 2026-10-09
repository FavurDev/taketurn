"""Red-phase documentation-verification suite for the TTIC v1 contract.

Verifies protocol/ttic-v1.md per blueprint TDD Test Structure.
Filesystem read-only; no GUI, no network, no external services.
"""

from __future__ import annotations

import re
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
    section = text[text.lower().find("taketurn/register") :] if "taketurn/register" in text else ""
    tokens = ["protocolVersion", "token", "sessionId", "application"]
    missing = [t for t in tokens if t not in section]
    lowered = section.lower()
    # Assert
    assert section, "taketurn/register section missing"
    assert not missing, f"missing handshake fields: {missing}"
    assert (
        "success" in lowered and "failure" in lowered
    ), "handshake missing success/failure responses"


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
    assert (
        "open question" not in section.lower()
    ), "error-shape section contains open-question marker"
    assert (
        "open-question" not in section.lower()
    ), "error-shape section contains open-question marker"


def test_doc_06_version_rejection_actionable():
    # Arrange
    text = _read_doc()
    lowered = text.lower()
    # Act
    has_reject = "unsupported major version" in lowered
    names_supported = (
        "supported version" in lowered
        or "supports version 1" in lowered
        or "supported: 1" in lowered
    )
    # Assert
    assert has_reject, "version rejection rule missing"
    assert names_supported, "actionable rejection must name the supported version"


def test_doc_07_bounds_and_limits_specified():
    # Arrange
    text = _read_doc()
    lowered = text.lower()
    # Act
    checks = {
        "1048576": "1048576" in text,
        "1 MiB": "1 mib" in lowered,
        "5s call timeout": (
            "5 seconds" in lowered or "5s call timeout" in lowered or "timeout: 5s" in lowered
        ),
        "connection limit 4": (
            "4 connections" in lowered
            or "max 4 connections" in lowered
            or "connection limit 4" in lowered
            or "connection limit: 4" in lowered
        ),
        "competing-instance": "competing" in lowered,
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


EXPECTED_MODE_RESPONSES = {
    "invalid token": ["-32000", "registration rejected"],
    "wrong session": ["-32001", "session conflict"],
    "rejected origin": ["-32000", "origin rejected"],
    "unsupported major version": ["-32600", "supported version: 1"],
    "oversized message": ["-32002", "1048576"],
    "malformed json": ["-32700", "parse error"],
    "unknown request id": ["-32600", "unknown request id"],
    "duplicate response": ["-32600", "duplicate response"],
}


def test_doc_09_all_eight_failure_modes_present():
    # Arrange
    text = _read_doc()
    marker = "## 10. Failure-Mode Response Table"
    assert marker in text, "missing §10 table section"
    section = text[text.find(marker) :]
    nxt = section.find("## 11.")
    if nxt >= 0:
        section = section[:nxt]
    rows = [ln for ln in section.splitlines() if ln.strip().startswith("|")]
    parsed = []
    for ln in rows[2:]:
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if len(cells) >= 3:
            parsed.append((cells[1], cells[2]))
    # Act + Assert
    for mode_name, expected_tokens in EXPECTED_MODE_RESPONSES.items():
        match = next((r for f, r in parsed if mode_name in f.lower()), None)
        assert match is not None, f"Failure mode '{mode_name}' not found in §10 table rows"
        for token in expected_tokens:
            assert (
                token in match.lower()
            ), f"Row for '{mode_name}' missing expected response token '{token}'"


def test_doc_10_task_5_placeholders_updated():
    # Arrange
    text = _read_doc()
    marker = "## 11."
    assert marker in text, "missing §11 section"
    section = text[text.find(marker) :]
    lowered_section = section.lower()
    # Act
    blocks = re.findall(r"```json\s*(.*?)\s*```", section, re.DOTALL)
    # Assert
    assert "placeholder for task 5" not in lowered_section, "§11 still contains Task 5 placeholders"
    assert len(blocks) >= 13, f"§11 must contain worked examples, found {len(blocks)} json blocks"


def test_doc_11_adr_013_boundary_clean():
    # Arrange
    # Authoritative layout: Phase 2 base plus sanctioned later-phase additions —
    # window/ + instrument/ + sequence/ packages (Phase 3/5/6), facades/ split
    # (Phase 8 Sprint 2), regression/ package (Phase 8 Sprint 1), and the
    # session.py split-outs resource_ledger/session_registry/session_target
    # (Phase 8 Sprint 2). Anything else under src/taketurn/ still fails.
    PHASE2_ALLOWED = {
        "__init__.py",
        "py.typed",
        "errors.py",
        "models.py",
        "_logging.py",
        "config.py",
        "artifacts.py",
        "session.py",
        "timing.py",
        "runtime.py",
        "capabilities.py",
        "concurrency.py",
        "connections.py",
        "resource_ledger.py",
        "session_registry.py",
        "session_target.py",
        "packaging.py",
        "release_integrity.py",
    }
    src = SRC_DIR
    # Act
    assert src.is_dir(), f"missing src dir: {src}"
    files = sorted(
        p.relative_to(src).as_posix()
        for p in src.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts and not p.name.endswith((".pyc", ".pyo"))
    )
    # Assert
    # Sprint 1 Task 2 / ADR-501: Phase 5 instrument package added;
    # Phase 6 sequence, Phase 8 Sprint 1 regression, Phase 8 Sprint 2 facades.
    assert [
        f
        for f in files
        if f.endswith(".py")
        and f not in PHASE2_ALLOWED
        and not f.startswith("window/")
        and not f.startswith("instrument/")
        and not f.startswith("sequence/")
        and not f.startswith("facades/")
        and not f.startswith("regression/")
    ] == [], f"ADR-013 boundary violated: {files}"
    assert "__init__.py" in files
