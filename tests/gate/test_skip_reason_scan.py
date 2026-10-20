"""AST skip-reason scan regression suite (Phase 10 Sprint 1 Task 4, red phase).

Extended in Phase 1 Sprint 9 Task 2 to guard the Sprint 9 reclassified modules.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from _pytest.mark.expression import Expression

from tests.gate.skip_reasons import validate_skip_reason

REPO_ROOT = Path(__file__).resolve().parents[2]
TARGET_FILES = [
    REPO_ROOT / "tests" / "test_examples.py",
    REPO_ROOT / "tests" / "gui" / "test_demo_window_responsiveness.py",
    REPO_ROOT / "tests" / "gui" / "test_phase6_visual_proof.py",
    REPO_ROOT / "tests" / "gui" / "_require_desktop.py",
    REPO_ROOT / "tests" / "contract" / "test_ttic_matrix_rust.py",
    REPO_ROOT / "tests" / "test_linux_platform_report.py",
    REPO_ROOT / "tests" / "test_windows_platform_report.py",
    REPO_ROOT / "tests" / "test_mcp_pin.py",
    REPO_ROOT / "tests" / "unit" / "test_spike_c_evidence.py",
]
MARK_EXPR = "not gui and not linux and not interactive and not contract_live"
WIRE_E14 = "ENVIRONMENT_LIMITED:display - interactive desktop event loop required for demo window lifecycle"
WIRE_E5 = "ENVIRONMENT_LIMITED:display - interactive desktop session required for live tkinter widget interaction"
WIRE_E67 = (
    "ENVIRONMENT_LIMITED:display - live visible-window capture required for visual proof generation"
)


def _const_str(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _decorator_kind(dec: ast.AST) -> str | None:
    # Arrange: normalize decorator attribute chains like pytest.mark.skip.
    func = dec if not isinstance(dec, ast.Call) else dec.func
    parts: list[str] = []
    cur: ast.AST = func
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
    dotted = ".".join(reversed(parts))
    if dotted.endswith("mark.skipif"):
        return "skipif"
    if dotted.endswith("mark.skip"):
        return "skip"
    return None


def ast_scan_skip_reasons(file_path: Path | str) -> list[tuple[int, str]]:
    """Extract (lineno, reason) pairs from skip markers and pytest.skip calls."""
    # Arrange
    text = Path(file_path).read_text(encoding="utf-8")
    # Act
    tree = ast.parse(text, filename=str(file_path))
    results: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            for dec in node.decorator_list:
                kind = _decorator_kind(dec)
                if kind is None or not isinstance(dec, ast.Call):
                    continue
                reason: str | None = None
                for kw in dec.keywords:
                    if kw.arg == "reason":
                        reason = _const_str(kw.value)
                if reason is None and dec.args:
                    idx = 1 if kind == "skipif" and len(dec.args) >= 2 else 0
                    if len(dec.args) > idx:
                        reason = _const_str(dec.args[idx])
                if reason is not None:
                    results.append((dec.lineno, reason))
        elif isinstance(node, ast.Call):
            func = node.func
            parts: list[str] = []
            cur: ast.AST = func
            while isinstance(cur, ast.Attribute):
                parts.append(cur.attr)
                cur = cur.value
            if isinstance(cur, ast.Name):
                parts.append(cur.id)
            if ".".join(reversed(parts)).endswith("pytest.skip") or (
                len(parts) == 2 and parts[1] == "pytest" and parts[0] == "skip"
            ):
                reason = None
                for kw in node.keywords:
                    if kw.arg == "reason":
                        reason = _const_str(kw.value)
                if reason is None and node.args:
                    reason = _const_str(node.args[0])
                if reason is not None:
                    results.append((node.lineno, reason))
    # Assert (shape only)
    return results


def _marker_names(func: ast.FunctionDef) -> set[str]:
    names: set[str] = set()
    for dec in func.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, ast.Attribute) and target.attr == "mark":
            continue
        # pytest.mark.<name> or mark.<name>
        cur: ast.AST = target
        chain: list[str] = []
        while isinstance(cur, ast.Attribute):
            chain.append(cur.attr)
            cur = cur.value
        if isinstance(cur, ast.Name) and cur.id in ("pytest", "mark"):
            if chain:
                # last element before mark is the marker name
                names.add(chain[0])
    return names


def _funcs_by_name(path: Path) -> dict[str, ast.FunctionDef]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    return {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}


def test_reclassified_files_have_valid_skip_reasons() -> None:
    # Arrange
    # Act
    for path in TARGET_FILES:
        # Assert
        assert path.is_file(), f"missing target {path}"
        reasons = ast_scan_skip_reasons(path)
        assert reasons, f"no skip reasons found in {path}"
        for _lineno, reason in reasons:
            parsed = validate_skip_reason(reason)
            assert parsed.category == "ENVIRONMENT_LIMITED"
            assert parsed.qualifier in ENVIRONMENT_LIMITED_QUALIFIERS


def test_default_run_marker_expression_excludes_environment_tests() -> None:
    # Arrange
    compiled = Expression.compile(MARK_EXPR)
    items = {
        "E-1": {"interactive", "gui"},
        "E-2": {"interactive", "gui"},
        "E-3": {"interactive", "gui"},
        "E-4": {"interactive", "gui"},
        "E-5": {"gui"},
        "E-6": {"gui", "windows"},
        "E-7": {"gui", "windows"},
    }
    # Act + Assert
    for _node, markers in items.items():
        assert compiled.evaluate(lambda name, _m=markers: name in _m) is False


def test_default_run_marker_expression_includes_headless_tests() -> None:
    # Arrange
    compiled = Expression.compile(MARK_EXPR)
    # Act
    result = compiled.evaluate(lambda name: name in {"unit"})
    # Assert
    assert result is True


def test_ast_scanner_detects_non_conforming_skip_reason() -> None:
    # Arrange
    tree = ast.parse('@pytest.mark.skip(reason="malformed reason without colon")\ndef f(): pass\n')
    # Act
    dec = tree.body[0].decorator_list[0]
    reason = _const_str(dec.keywords[0].value) if isinstance(dec, ast.Call) else None
    # Assert
    assert reason is not None
    with pytest.raises(ValueError, match="Invalid skip reason"):
        validate_skip_reason(reason)


def test_workflow_5_reclassification_and_markers() -> None:
    # Arrange
    funcs = _funcs_by_name(REPO_ROOT / "tests" / "test_examples.py")
    names = [
        "test_workflow_5_window_execution",
        "test_workflow_5_output_contract",
        "test_workflow_5_exit_code_zero_and_clean_stderr",
        "test_workflow_5_bounded_window_lifecycle_regression",
    ]
    # Act + Assert
    for name in names:
        assert name in funcs, f"missing {name}"
        markers = _marker_names(funcs[name])
        assert "interactive" in markers, f"{name} missing interactive marker"
        assert "gui" in markers, f"{name} missing gui marker"
    reasons = dict(ast_scan_skip_reasons(REPO_ROOT / "tests" / "test_examples.py"))
    assert WIRE_E14 in reasons.values()


def test_demo_window_responsiveness_reclassification() -> None:
    # Arrange
    funcs = _funcs_by_name(REPO_ROOT / "tests" / "gui" / "test_demo_window_responsiveness.py")
    # Act
    target = funcs["test_workflow_5_builds_interactive_widgets"]
    # Assert
    assert "gui" in _marker_names(target)
    reasons = ast_scan_skip_reasons(
        REPO_ROOT / "tests" / "gui" / "test_demo_window_responsiveness.py"
    )
    assert any(r == WIRE_E5 for _, r in reasons)


def test_phase6_visual_proof_reclassification() -> None:
    # Arrange
    funcs = _funcs_by_name(REPO_ROOT / "tests" / "gui" / "test_phase6_visual_proof.py")
    # Act + Assert
    for name in (
        "test_live_visual_proof_generation_desktop",
        "test_manifest_operation_ids_live_parity_desktop",
    ):
        markers = _marker_names(funcs[name])
        assert "gui" in markers, f"{name} missing gui"
        assert "windows" in markers, f"{name} missing windows"
    reasons = ast_scan_skip_reasons(REPO_ROOT / "tests" / "gui" / "test_phase6_visual_proof.py")
    assert any(r == WIRE_E67 for _, r in reasons)


def test_no_nested_pytest_invocations() -> None:
    # Arrange
    tree = ast.parse(
        (REPO_ROOT / "tests" / "gate" / "test_skip_reason_scan.py").read_text(encoding="utf-8")
    )
    # Act
    bad = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and "pytester" in node.module:
            bad += 1
        if isinstance(node, ast.Name) and node.id in ("pytester", "testdir"):
            bad += 1
        if isinstance(node, ast.Attribute) and node.attr in ("runpytest", "Popen", "run"):
            if isinstance(node.value, ast.Name) and node.value.id == "subprocess":
                bad += 1
    # Assert
    assert bad == 0, "nested pytest/subprocess invocation found"


ENVIRONMENT_LIMITED_QUALIFIERS = {"platform", "display", "toolchain", "publish"}

SPRINT_9_MODULES = [
    REPO_ROOT / "tests" / "contract" / "test_ttic_matrix_rust.py",
    REPO_ROOT / "tests" / "test_linux_platform_report.py",
    REPO_ROOT / "tests" / "test_windows_platform_report.py",
    REPO_ROOT / "tests" / "test_mcp_pin.py",
    REPO_ROOT / "tests" / "unit" / "test_spike_c_evidence.py",
]

BAD_REASON_FIXTURE_SOURCE = (
    'import pytest\n\n\ndef test_planted() -> None:\n    pytest.skip("rust missing")\n'
)


def test_reclassified_files_list_covers_sprint_9_modules() -> None:
    # Arrange
    # Act + Assert
    for expected in SPRINT_9_MODULES:
        assert expected in TARGET_FILES, f"missing reclassified module {expected}"


def test_sprint_9_modules_skip_reasons_validate_full_qualifiers() -> None:
    # Arrange
    # Act + Assert
    for path in SPRINT_9_MODULES:
        assert path.is_file(), f"missing target {path}"
        reasons = ast_scan_skip_reasons(path)
        assert reasons, f"no skip reasons found in {path}"
        for _lineno, reason in reasons:
            parsed = validate_skip_reason(reason)
            assert parsed.category == "ENVIRONMENT_LIMITED"
            assert parsed.qualifier in ENVIRONMENT_LIMITED_QUALIFIERS


def test_planted_bad_skip_reason_is_rejected(tmp_path: Path) -> None:
    # Arrange
    scratch = tmp_path / "planted_bad_reason.py"
    scratch.write_text(BAD_REASON_FIXTURE_SOURCE, encoding="utf-8")
    # Act
    reasons = ast_scan_skip_reasons(scratch)
    # Assert
    assert reasons, "scanner did not extract planted reason"
    assert "rust missing" in [r for _, r in reasons]
    with pytest.raises(ValueError, match="Invalid skip reason"):
        validate_skip_reason("rust missing")
