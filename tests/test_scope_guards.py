"""Scope-guard source-scan and import-surface tests (Phase 2 Sprint 4 Task 5, UT-18)."""

# CHANGELOG:
# - Phase 7 Sprint 4: added sanctioned-example allowlist entry for examples/workflow_7_replay.py (commit c790302).
# - Gauntlet 14a66799: added sanctioned-example allowlist entry for
#   examples/workflow_1_uninstrumented.py (blueprint AC-11 mandates the real
#   tt.window.find_windows/attach_window facade flow there).

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

import pytest

FORBIDDEN_IMPORT_ROOTS = frozenset({"websockets", "jsonschema", "probes", "examples"})

FORBIDDEN_CALL_OR_ATTR_TOKENS = frozenset(
    {"window", "capture", "mcp_client", "websocket", "ws_connect", "connect_mcp"}
)

# PHASE2_ALLOWED exempts legitimate capability enum members, error message
# citations, and model field names in Phase 2 that contain substring matches
# but are not out-of-scope window/capture implementations.
PHASE2_ALLOWED = frozenset(
    {
        "CAPTURE_GDI",
        "CAPTURE_ACCELERATED",
        "Capability.CAPTURE_GDI",
        "Capability.CAPTURE_ACCELERATED",
        "capture_gdi",
        "capture_accelerated",
        "window_title",
        "window_handle",
        "window_id",
    }
)


PHASE3_ALLOWED = frozenset(
    {
        "window",
        "capture",  # Phase 3 M3 observation runtime legitimately dispatches to WindowObserver.capture.
        "ScreenPoint",
        "BoundsPair",
        "KeyAction",
        "PointerAction",
        "WindowPlatformAdapter",
    }
)

_PHASE3_WINDOW_PREFIXES = ("src/taketurn/window", "src\	aketurn\\\\window")

# PHASE5_TTIC_ALLOWED exempts the ADR-503-sanctioned TTIC listener at the sole
# sanctioned path src/taketurn/instrument/ttic/listener.py, the only module
# permitted to import websockets (lazily, inside method bodies) and to use
# `websocket` as a local variable/parameter name.
PHASE5_TTIC_ALLOWED = frozenset(
    {
        "websockets",
        "websocket",
    }
)

_PHASE5_TTIC_LISTENER_SUFFIX = "src/taketurn/instrument/ttic/listener.py"


def _is_phase3_window_file(file_path: str) -> bool:
    normalized = file_path.replace("\\", "/")
    return normalized.startswith(_PHASE3_WINDOW_PREFIXES) or "/window/" in normalized


def _is_phase5_ttic_listener_file(file_path: str) -> bool:
    normalized = file_path.replace("\\", "/")
    return normalized.endswith(_PHASE5_TTIC_LISTENER_SUFFIX)


def scan_source_for_scope_violations(source_code: str, file_path: str) -> list[str]:
    """Scan source code for out-of-scope API references outside the allowlist."""
    tree = ast.parse(source_code, filename=file_path)
    violations: list[str] = []
    in_phase3_window = _is_phase3_window_file(file_path)
    in_phase5_ttic = _is_phase5_ttic_listener_file(file_path)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in FORBIDDEN_IMPORT_ROOTS:
                    if root in PHASE5_TTIC_ALLOWED and in_phase5_ttic:
                        continue
                    violations.append(f"{file_path}:{node.lineno}: forbidden import '{alias.name}'")
        elif isinstance(node, ast.ImportFrom):
            if node.module is not None:
                root = node.module.split(".")[0]
                if root in FORBIDDEN_IMPORT_ROOTS:
                    if root in PHASE5_TTIC_ALLOWED and in_phase5_ttic:
                        continue
                    violations.append(
                        f"{file_path}:{node.lineno}: forbidden import from '{node.module}'"
                    )
        elif isinstance(node, ast.Attribute):
            attr_name = node.attr
            if attr_name in FORBIDDEN_CALL_OR_ATTR_TOKENS:
                if attr_name in PHASE3_ALLOWED and in_phase3_window:
                    continue
                if attr_name in PHASE5_TTIC_ALLOWED and in_phase5_ttic:
                    continue
                full_expr = ast.unparse(node)
                if full_expr not in PHASE2_ALLOWED and attr_name not in PHASE2_ALLOWED:
                    violations.append(
                        f"{file_path}:{node.lineno}: forbidden attribute '{attr_name}'"
                    )
        elif isinstance(node, ast.Name):
            id_name = node.id
            if id_name in FORBIDDEN_CALL_OR_ATTR_TOKENS:
                if id_name in PHASE3_ALLOWED and in_phase3_window:
                    continue
                if id_name in PHASE5_TTIC_ALLOWED and in_phase5_ttic:
                    continue
                if id_name not in PHASE2_ALLOWED:
                    violations.append(f"{file_path}:{node.lineno}: forbidden name '{id_name}'")
    return violations


def test_source_scan_no_out_of_scope_apis() -> None:
    # Arrange
    src_dir = Path("src/taketurn")
    # Act
    assert src_dir.is_dir()
    python_files = sorted(src_dir.rglob("*.py"))
    assert len(python_files) >= 8
    all_violations: list[str] = []
    for py_file in python_files:
        content = py_file.read_text(encoding="utf-8")
        file_rel = str(py_file)
        all_violations.extend(scan_source_for_scope_violations(content, file_rel))
    # Assert
    assert all_violations == [], "Out-of-scope API references found:\n" + "\n".join(all_violations)


def test_import_surface_cleanliness() -> None:
    # Arrange
    script = "import sys; import taketurn; leaked = [m for m in ('websockets', 'jsonschema') if m in sys.modules]; print(','.join(leaked))"  # noqa: E501
    # Act
    proc = subprocess.run(
        [sys.executable, "-c", script], capture_output=True, text=True, timeout=120
    )
    # Assert
    assert proc.returncode == 0, f"Import check failed: {proc.stderr}"
    assert (
        proc.stdout.strip() == ""
    ), f"Forbidden modules leaked into sys.modules: {proc.stdout.strip()}"


def test_import_graph_boundary() -> None:
    # Arrange
    src_dir = Path("src/taketurn")
    banned_prefixes = ("probes", "tests", "examples")
    # Act
    python_files = sorted(src_dir.rglob("*.py"))
    violations: list[str] = []
    for py_file in python_files:
        source = py_file.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.startswith(banned_prefixes):
                        violations.append(
                            f"{py_file}:{node.lineno}: forbidden import '{alias.name}'"
                        )
            elif isinstance(node, ast.ImportFrom):
                if node.module is not None and node.module.startswith(banned_prefixes):
                    violations.append(
                        f"{py_file}:{node.lineno}: forbidden import from '{node.module}'"
                    )
    # Assert
    assert violations == [], "Import graph boundary violations:\n" + "\n".join(violations)


def test_ast_scanner_flags_forbidden_websocket_import() -> None:
    # Arrange
    snippet = "import websockets\n"
    # Act
    violations = scan_source_for_scope_violations(snippet, "synthetic_ws.py")
    # Assert
    assert len(violations) >= 1
    assert "websockets" in violations[0]


def test_ast_scanner_flags_forbidden_probe_import() -> None:
    # Arrange
    snippet = "from probes.windows import enumerate_windows\n"
    # Act
    violations = scan_source_for_scope_violations(snippet, "synthetic_probe.py")
    # Assert
    assert len(violations) >= 1
    assert "probes" in violations[0]


def test_ast_scanner_flags_forbidden_capture_method_call() -> None:
    # Arrange
    snippet = "def capture_screen():\n    return target.capture()\n"
    # Act
    violations = scan_source_for_scope_violations(snippet, "synthetic_capture.py")
    # Assert
    assert len(violations) >= 1
    assert "capture" in violations[0]


def test_ast_scanner_allows_whitelisted_phase2_constants() -> None:
    # Arrange
    snippet = "from taketurn.models import Capability\ncap = Capability.CAPTURE_GDI\nval = 'window_title'\n"
    # Act
    violations = scan_source_for_scope_violations(snippet, "synthetic_allowed.py")
    # Assert
    assert violations == []


def test_examples_no_later_phase_namespace() -> None:
    # Arrange
    examples_dir = Path("examples")
    # Act / Assert
    if not examples_dir.exists() or not examples_dir.is_dir():
        pytest.skip("examples/ directory does not exist yet (Wave 2 deliverable)")
    example_files = sorted(examples_dir.glob("*.py"))
    if len(example_files) == 0:
        pytest.skip("No example python files present in examples/ yet")
    forbidden_attrs = frozenset({"window", "observe", "instrument", "runs", "regression"})
    violations: list[str] = []
    for ex_file in example_files:
        # Phase 3 Sprint 4 Task 4: workflow_5_window.py is the sanctioned facade demo.
        if ex_file.name == "workflow_5_window.py":
            continue
        # Phase 5 Sprint 4 Task 7: workflow_2_mcp.py is the sanctioned tt.instrument MCP example (VC-4.9).
        if ex_file.name == "workflow_2_mcp.py":
            continue
        # Phase 5 Sprint 4 Task 7: workflow_3_ttic.py is the sanctioned tt.instrument TTIC example (VC-4.9).
        if ex_file.name == "workflow_3_ttic.py":
            continue
        # Phase 6 Sprint 1 Task 8: workflow_6_sequence.py is the sanctioned
        # sequence Demo Carrier driving tt.interact's window/observe/instrument
        # recorder namespaces through the public facade (VC-1.1..VC-1.7).
        if ex_file.name == "workflow_6_sequence.py":
            continue
        # Phase 7 Sprint 4 Task 4: workflow_7_replay.py is the sanctioned facade replay example driving tt.runs/tt.window through the public facade
        if ex_file.name == "workflow_7_replay.py":
            continue
        # Phase 9 Sprint 3 Task 5: workflow_9_ttic_reference.py is the sanctioned
        # TTIC loopback reference driving tt.instrument/tt.runs through the public
        # facade (FT-9.3.1); instrument/runs attribute uses there are facade calls.
        if ex_file.name == "workflow_9_ttic_reference.py":
            continue
        # Gauntlet 14a66799 AC-11: workflow_1_uninstrumented.py is the sanctioned
        # uninstrumented-session example driving tt.window/tt.observe through the
        # public facade (find_windows/attach_window); window/observe attribute
        # uses there are facade calls, not later-phase implementations.
        if ex_file.name == "workflow_1_uninstrumented.py":
            continue
        content = ex_file.read_text(encoding="utf-8")
        tree = ast.parse(content, filename=str(ex_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr in forbidden_attrs:
                violations.append(f"{ex_file}:{node.lineno}: forbidden attribute '{node.attr}'")
    assert violations == [], "Later-phase namespace references found:\n" + "\n".join(violations)
