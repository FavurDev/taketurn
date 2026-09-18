"""Red-phase verification suite for the MCP support-matrix document.

Verifies docs/discovery/mcp-2026-07-28.md per the Task 9 blueprint.
Headless, deterministic: pure filesystem/string inspection only.
"""

# CHANGELOG:
# - Phase 1 Sprint 1: created verification suite for the MCP support-matrix document.

from __future__ import annotations

from pathlib import Path

DOC_PATH = Path("docs/discovery/mcp-2026-07-28.md")
PIN_PATH = Path("probes/mcp/VERSION_PIN.md")
SRC_DIR = Path("src/taketurn")


def _read_doc() -> str:
    """Read the support-matrix document text.

    Returns:
        Full UTF-8 text of docs/discovery/mcp-2026-07-28.md.
    """
    return DOC_PATH.read_text(encoding="utf-8")


def test_support_matrix_exists():
    # Arrange
    path = DOC_PATH
    # Act
    exists = path.is_file()
    # Assert
    assert exists, f"Missing support matrix document: {path}"
    text = path.read_text(encoding="utf-8")
    assert len(text.encode("utf-8")) > 500
    assert text.strip() != ""


def test_escalation_prominence_at_top():
    # Arrange
    text = _read_doc()
    first_30 = text.splitlines()[:30]
    # Act
    header = "\n".join(first_30)
    # Assert
    assert "ESCALATION: REQUIRED_FOR_BLOCKER_REGISTER" in header
    assert "MITIGATED" in text
    assert "Workaround A" in text


def test_version_pin_exact_and_authoritative():
    # Arrange
    text = _read_doc()
    # Act
    pin_lines = [ln for ln in text.splitlines() if "2.2.0" in ln]
    pin_block = "\n".join(pin_lines)
    # Assert
    assert "mcp" in text
    assert "2.2.0" in text
    assert "^2.2.0" not in pin_block and "~2.2.0" not in pin_block
    assert ">=" not in pin_block and "<=" not in pin_block
    assert "v2.x" in text
    assert "poetry.lock" in text
    assert "importlib.metadata" in text


def test_revision_guard_verdict_definite():
    # Arrange
    text = _read_doc()
    # Act
    has_verdict = "FEASIBLE_WITH_CAVEATS" in text
    # Assert
    assert has_verdict
    assert "VERDICT: FEASIBLE\n" not in text
    assert "VERDICT: INFEASIBLE\n" not in text
    assert "NOT_EXPOSED" in text
    assert "DETECTED" in text
    assert "Workaround A" in text and "VIABLE" in text
    assert "Workaround B" in text
    assert "VIABLE_WITH_OPERATIONAL_RISK" in text


def test_downgrade_behavior_documented():
    # Arrange
    text = _read_doc()
    lowered = text.lower()
    # Act
    no_fallback = ("did not occur" in lowered) or ("no silent fallback" in lowered)
    # Assert
    assert no_fallback, "must state silent fallback did NOT occur"
    assert "detectable" in lowered and "yes" in lowered
    assert "preventable" in lowered and "yes" in lowered


def test_coverage_boundary_sprint_2_pending():
    # Arrange
    text = _read_doc()
    # Act
    ops = ["tools/list", "tools/call", "resources/list", "resources/read"]
    # Assert
    for op in ops:
        assert op in text, f"missing operation {op}"
    assert "PENDING" in text
    assert "Sprint 2" in text
    assert "Streamable HTTP" in text
    assert "stdio" in text


def test_clean_workspace_no_src_taketurn_created():
    # Arrange
    base = SRC_DIR
    # Act
    files = sorted(p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file()) if base.is_dir() else []
    # Assert
    assert files == ["__init__.py"], f"src/taketurn must contain only __init__.py, saw: {files}"


def test_cross_check_with_version_pin_file():
    # Arrange
    pin_text = PIN_PATH.read_text(encoding="utf-8")
    doc_text = _read_doc()
    # Act
    pin_has = ("mcp" in pin_text) and ("2.2.0" in pin_text)
    doc_has = ("mcp" in doc_text) and ("2.2.0" in doc_text)
    # Assert
    assert pin_has
    assert doc_has
