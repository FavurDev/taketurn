"""StructuralPolicyScan suite (Phase 10 Sprint 2 Task 1, ADR-003 verify-first)."""

from __future__ import annotations

import ast
import dataclasses
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

TRACKED_RULES = (
    "baseexception-no-reraise",
    "b023-loop-binding",
    "silent-pass",
    "concrete-provider-import",
    "private-ledger",
    "eager-mcp-import",
)


def _truncate_snippet(text: str) -> str:
    cleaned = text.strip()
    if len(cleaned) > 120:
        return cleaned[:117] + "..."
    return cleaned


def _line_snippet(source_lines: list[str], lineno: int) -> str:
    if 1 <= lineno <= len(source_lines):
        return _truncate_snippet(source_lines[lineno - 1])
    return ""


@dataclass(frozen=True)
class PolicyViolation:
    """Frozen record of a single structural policy violation."""

    rule: str
    path: str
    line: int
    snippet: str

    def __post_init__(self) -> None:
        if self.rule not in TRACKED_RULES:
            raise ValueError(f"Unknown rule: {self.rule}")
        if not self.path or "\\" in self.path:
            raise ValueError(f"path must be non-empty POSIX: {self.path!r}")
        if self.line < 1:
            raise ValueError("line must be >= 1")
        if len(self.snippet) > 120:
            object.__setattr__(self, "snippet", self.snippet[:117] + "...")


def check_baseexception_no_reraise(
    tree: ast.AST, rel_path: str, source_lines: list[str]
) -> list[PolicyViolation]:
    """Detect broad except handlers lacking a bare raise.

    Args:
        tree: Parsed AST of the scanned module.
        rel_path: POSIX path of the module relative to the repo root.
        source_lines: Source text split into lines for snippet extraction.

    Returns:
        PolicyViolation records, one per broad handler without a bare raise.
    """
    # Arrange inside: traverse Try/TryStar handlers
    violations: list[PolicyViolation] = []
    try_star_type: Any = getattr(ast, "TryStar", None)
    for node in ast.walk(tree):
        if isinstance(node, ast.Try):
            handlers: list[ast.ExceptHandler] = node.handlers
        elif try_star_type is not None and isinstance(node, try_star_type):
            handlers = node.handlers
        else:
            continue
        for handler in handlers:
            broad = False
            if handler.type is None:
                broad = True
            elif isinstance(handler.type, ast.Name) and handler.type.id == "BaseException":
                broad = True
            elif isinstance(handler.type, ast.Tuple):
                for elt in handler.type.elts:
                    if isinstance(elt, ast.Name) and elt.id == "BaseException":
                        broad = True
            if not broad:
                continue
            has_bare_raise = any(
                isinstance(n, ast.Raise) and n.exc is None
                for n in ast.walk(ast.Module(body=handler.body, type_ignores=[]))
            )
            if not has_bare_raise:
                violations.append(
                    PolicyViolation(
                        rule="baseexception-no-reraise",
                        path=rel_path,
                        line=handler.lineno,
                        snippet=_line_snippet(source_lines, handler.lineno),
                    )
                )
    return violations


def _loop_target_names(target: ast.AST) -> list[str]:
    names: list[str] = []
    if isinstance(target, ast.Name):
        names.append(target.id)
    elif isinstance(target, (ast.Tuple, ast.List)):
        for elt in target.elts:
            names.extend(_loop_target_names(elt))
    elif isinstance(target, ast.Starred):
        names.extend(_loop_target_names(target.value))
    return names


def check_b023_loop_binding(
    tree: ast.AST, rel_path: str, source_lines: list[str]
) -> list[PolicyViolation]:
    """Detect closures reading loop variables without default-arg binding.

    Args:
        tree: Parsed AST of the scanned module.
        rel_path: POSIX path of the module relative to the repo root.
        source_lines: Source text split into lines for snippet extraction.

    Returns:
        PolicyViolation records, one per closure reading an unbound loop variable.
    """
    violations: list[PolicyViolation] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.For, ast.AsyncFor)):
            continue
        loop_vars = _loop_target_names(node.target)
        if not loop_vars:
            continue
        for child in ast.walk(ast.Module(body=node.body, type_ignores=[])):
            if not isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                continue
            bound_defaults: set[str] = set()
            args = child.args
            all_args = list(args.posonlyargs) + list(args.args) + list(args.kwonlyargs)
            defaults = list(args.defaults) + [d for d in args.kw_defaults if d is not None]
            offset = len(all_args) - len(defaults)
            for i, arg in enumerate(all_args):
                if i >= offset:
                    bound_defaults.add(arg.arg)
            if args.vararg is not None:
                bound_defaults.add(args.vararg.arg)
            if args.kwarg is not None:
                bound_defaults.add(args.kwarg.arg)
            for name_node in ast.walk(child):
                if isinstance(name_node, ast.Name) and isinstance(name_node.ctx, ast.Load):
                    if name_node.id in loop_vars and name_node.id not in bound_defaults:
                        violations.append(
                            PolicyViolation(
                                rule="b023-loop-binding",
                                path=rel_path,
                                line=child.lineno,
                                snippet=_line_snippet(source_lines, child.lineno),
                            )
                        )
                        break
    return violations


def check_silent_pass(
    tree: ast.AST, rel_path: str, source_lines: list[str]
) -> list[PolicyViolation]:
    """Detect except handlers whose body is only pass (sequence/ scoped).

    Args:
        tree: Parsed AST of the scanned module.
        rel_path: POSIX path of the module relative to the repo root.
        source_lines: Source text split into lines for snippet extraction.

    Returns:
        PolicyViolation records for silent-pass handlers in sequence/; empty elsewhere.
    """
    lowered = rel_path.lower()
    if "sequence/" not in lowered and not lowered.startswith("sequence"):
        return []
    violations: list[PolicyViolation] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ExceptHandler):
            continue
        filtered = [
            s
            for s in node.body
            if not (isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant))
        ]
        if filtered and all(isinstance(s, ast.Pass) for s in filtered):
            violations.append(
                PolicyViolation(
                    rule="silent-pass",
                    path=rel_path,
                    line=node.lineno,
                    snippet=_line_snippet(source_lines, node.lineno),
                )
            )
    return violations


def check_concrete_provider_import(
    tree: ast.AST, rel_path: str, source_lines: list[str]
) -> list[PolicyViolation]:
    """Detect concrete provider imports/construction in instrument/service.py.

    Args:
        tree: Parsed AST of the scanned module.
        rel_path: POSIX path of the module relative to the repo root.
        source_lines: Source text split into lines for snippet extraction.

    Returns:
        PolicyViolation records for concrete provider imports or construction; empty outside service.py.
    """
    if not (rel_path.endswith("instrument/service.py") or rel_path.endswith("service.py")):
        return []
    violations: list[PolicyViolation] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod in (
                ".providers.mcp",
                ".providers.ttic",
                "taketurn.instrument.providers.mcp",
                "taketurn.instrument.providers.ttic",
            ):
                violations.append(
                    PolicyViolation(
                        rule="concrete-provider-import",
                        path=rel_path,
                        line=node.lineno,
                        snippet=_line_snippet(source_lines, node.lineno),
                    )
                )
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "mcp" or alias.name.startswith("taketurn.instrument.providers"):
                    violations.append(
                        PolicyViolation(
                            rule="concrete-provider-import",
                            path=rel_path,
                            line=node.lineno,
                            snippet=_line_snippet(source_lines, node.lineno),
                        )
                    )
                    break
        elif isinstance(node, ast.Call):
            callee = ""
            if isinstance(node.func, ast.Name):
                callee = node.func.id
            elif isinstance(node.func, ast.Attribute):
                callee = node.func.attr
            if callee in ("McpProvider", "TticProvider"):
                violations.append(
                    PolicyViolation(
                        rule="concrete-provider-import",
                        path=rel_path,
                        line=node.lineno,
                        snippet=_line_snippet(source_lines, node.lineno),
                    )
                )
    return violations


def check_private_ledger(
    tree: ast.AST, rel_path: str, source_lines: list[str]
) -> list[PolicyViolation]:
    """Detect _ledgers attribute access outside owner files.

    Args:
        tree: Parsed AST of the scanned module.
        rel_path: POSIX path of the module relative to the repo root.
        source_lines: Source text split into lines for snippet extraction.

    Returns:
        PolicyViolation records for private ledger access; empty in owner files.
    """
    if rel_path.endswith("session_registry.py") or rel_path.endswith("resource_ledger.py"):
        return []
    violations: list[PolicyViolation] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == "_ledgers":
            violations.append(
                PolicyViolation(
                    rule="private-ledger",
                    path=rel_path,
                    line=node.lineno,
                    snippet=_line_snippet(source_lines, node.lineno),
                )
            )
    return violations


def _is_mcp_module(name: str | None) -> bool:
    return name is not None and (name == "mcp" or name.startswith("mcp."))


def check_eager_mcp_import(
    tree: ast.AST, rel_path: str, source_lines: list[str]
) -> list[PolicyViolation]:
    """Scan an AST for eager module-level imports of mcp or subpackages.

    Args:
        tree: Parsed AST of the Python module.
        rel_path: Slash-separated workspace-relative path of the source file.
        source_lines: Full source lines of the module for error context.

    Returns:
        list[PolicyViolation]: Detected eager-mcp-import policy violations.
    """
    violations: list[PolicyViolation] = []

    def _check_import_node(node: ast.Import | ast.ImportFrom) -> None:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if _is_mcp_module(alias.name):
                    violations.append(
                        PolicyViolation(
                            rule="eager-mcp-import",
                            path=rel_path,
                            line=node.lineno,
                            snippet=_line_snippet(source_lines, node.lineno),
                        )
                    )
        elif _is_mcp_module(node.module):
            violations.append(
                PolicyViolation(
                    rule="eager-mcp-import",
                    path=rel_path,
                    line=node.lineno,
                    snippet=_line_snippet(source_lines, node.lineno),
                )
            )

    body: list[ast.stmt] = getattr(tree, "body", [])
    for node in body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            _check_import_node(node)
        elif isinstance(node, ast.ClassDef):
            for class_stmt in node.body:
                if isinstance(class_stmt, (ast.Import, ast.ImportFrom)):
                    _check_import_node(class_stmt)
    return violations


def _find_repo_root(start: Path) -> Path:
    current = start.resolve()
    for candidate in [current, *current.parents]:
        if (candidate / "pyproject.toml").exists():
            return candidate
    return current


def run_structural_policy_scan(
    targets: Sequence[Path] | None = None, repo_root: Path | None = None
) -> list[PolicyViolation]:
    """Traverse target dirs, parse .py files, run all checks.

    Args:
        targets: Directories to scan; defaults to sequence/ and instrument/.
        repo_root: Repository root for POSIX relativization; auto-detected if None.

    Returns:
        All violations found, sorted by path, line, and rule.
    """
    root = repo_root.resolve() if repo_root is not None else _find_repo_root(Path(__file__).parent)
    if targets is None:
        resolved: Sequence[Path] = [
            root / "src/taketurn/sequence",
            root / "src/taketurn/instrument",
        ]
    else:
        resolved = targets
    all_violations: list[PolicyViolation] = []
    for target_dir in resolved:
        if not target_dir.exists():
            continue
        for file_path in sorted(target_dir.rglob("*.py")):
            content = file_path.read_text(encoding="utf-8")
            lines = content.splitlines()
            try:
                rel_path = file_path.resolve().relative_to(root).as_posix()
            except ValueError:
                rel_path = file_path.name
            try:
                parsed = ast.parse(content, filename=rel_path)
            except SyntaxError:
                continue
            all_violations.extend(check_baseexception_no_reraise(parsed, rel_path, lines))
            all_violations.extend(check_b023_loop_binding(parsed, rel_path, lines))
            all_violations.extend(check_silent_pass(parsed, rel_path, lines))
            all_violations.extend(check_concrete_provider_import(parsed, rel_path, lines))
            all_violations.extend(check_private_ledger(parsed, rel_path, lines))
            all_violations.extend(check_eager_mcp_import(parsed, rel_path, lines))
    all_violations.sort(key=lambda v: (v.path, v.line, v.rule))
    return all_violations


def generate_baseline_verdict_report(violations: list[PolicyViolation]) -> dict[str, Any]:
    """Aggregate violations into per-rule PASS/FAIL verdicts.

    Args:
        violations: PolicyViolation records from the structural scan.

    Returns:
        Report dict with total_violations, per-rule verdicts, and timestamp.
    """
    verdicts: dict[str, Any] = {}
    for rule_name in TRACKED_RULES:
        matching = [v for v in violations if v.rule == rule_name]
        if not matching:
            verdicts[rule_name] = {"verdict": "PASS", "count": 0, "violations": []}
        else:
            verdicts[rule_name] = {
                "verdict": "FAIL",
                "count": len(matching),
                "violations": [
                    {"path": v.path, "line": v.line, "snippet": v.snippet} for v in matching
                ],
            }
    report: dict[str, Any] = {
        "total_violations": len(violations),
        "verdicts": verdicts,
        "timestamp": datetime.now(UTC).isoformat(),
    }
    print("rule | verdict | count | locations")
    for rule_name in TRACKED_RULES:
        entry = verdicts[rule_name]
        locs = ", ".join(f"{item['path']}:{item['line']}" for item in entry["violations"])
        print(f"{rule_name} | {entry['verdict']} | {entry['count']} | {locs}")
    return report


SNIPPET_BROAD_EXCEPT_NO_RERAISE = (
    "try:\n    do_work()\nexcept BaseException as exc:\n    log(exc)\n"
)
SNIPPET_BARE_EXCEPT_NO_RERAISE = "try:\n    do_work()\nexcept:\n    pass_work()\n"
SNIPPET_B023_LAMBDA = "for item in items:\n    fn = lambda: item.process()\n"
SNIPPET_B023_DEF = "for key in keys:\n    def handler():\n        return lookup(key)\n"
SNIPPET_SILENT_PASS = "try:\n    cleanup()\nexcept Exception:\n    pass\n"
SNIPPET_CONCRETE_MCP_IMPORT = "from taketurn.instrument.providers.mcp import McpProvider\n"
SNIPPET_CONCRETE_PROVIDER_CALL = "provider = McpProvider(endpoint=ep)\n"
SNIPPET_PRIVATE_LEDGER = "ledger = self._registry._ledgers[session_id]\n"
SNIPPET_CLEAN_BASEEXCEPTION_RERAISE = (
    "try:\n    persist()\nexcept BaseException:\n    cleanup()\n    raise\n"
)
SNIPPET_CLEAN_TYPED_EXCEPTION = (
    "try:\n    dispatch()\nexcept TakeTurnError as exc:\n    record(exc)\n"
)
SNIPPET_CLEAN_B023_DEFAULT_ARG = "for item in items:\n    fn = lambda item=item: item.process()\n"
SNIPPET_CLEAN_EXCEPT_LOG = (
    'try:\n    cleanup()\nexcept Exception as exc:\n    logger.warning("failed", error=str(exc))\n'
)
SNIPPET_CLEAN_INJECTED_PROVIDER = "provider = self._providers[kind](binding_request)\n"
SNIPPET_CLEAN_GET_LEDGER = "ledger = registry.get_ledger(session_id)\n"
SNIPPET_EAGER_MCP_IMPORT = "from mcp.shared.exceptions import MCPError\n"
SNIPPET_LAZY_MCP_IMPORT = "def _connect():\n    import mcp\n    return mcp\n"
SNIPPET_OTHER_MODULE_EAGER_MCP = "import mcp\n"


def _parse(source: str) -> tuple[ast.AST, list[str]]:
    tree = ast.parse(source)
    return tree, source.splitlines()


def test_policy_violation_model_immutability_and_truncation() -> None:
    # Arrange
    snippet = "x" * 150
    # Act
    violation = PolicyViolation(
        rule="baseexception-no-reraise",
        path="src/taketurn/sequence/executor.py",
        line=452,
        snippet=snippet,
    )
    # Assert
    assert violation.rule == "baseexception-no-reraise"
    assert violation.path == "src/taketurn/sequence/executor.py"
    assert violation.line == 452
    assert len(violation.snippet) == 120
    assert violation.snippet.endswith("...")
    try:
        violation.rule = "other"  # type: ignore[misc]
        raise AssertionError("mutation should have raised")
    except dataclasses.FrozenInstanceError:
        pass


def test_ut_10_2_1_detect_baseexception_without_reraise() -> None:
    # Arrange
    tree, lines = _parse(SNIPPET_BROAD_EXCEPT_NO_RERAISE)
    # Act
    violations = check_baseexception_no_reraise(tree, "src/taketurn/sequence/executor.py", lines)
    # Assert
    assert len(violations) == 1
    assert violations[0].rule == "baseexception-no-reraise"
    assert violations[0].line == 3


def test_ut_10_2_1_detect_bare_except_without_reraise() -> None:
    # Arrange
    tree, lines = _parse(SNIPPET_BARE_EXCEPT_NO_RERAISE)
    # Act
    violations = check_baseexception_no_reraise(tree, "src/taketurn/sequence/executor.py", lines)
    # Assert
    assert len(violations) == 1
    assert violations[0].rule == "baseexception-no-reraise"


def test_ut_10_2_1_detect_b023_loop_variable_late_binding() -> None:
    # Arrange
    tree_lam, lines_lam = _parse(SNIPPET_B023_LAMBDA)
    tree_def, lines_def = _parse(SNIPPET_B023_DEF)
    # Act
    v_lam = check_b023_loop_binding(tree_lam, "src/taketurn/sequence/executor.py", lines_lam)
    v_def = check_b023_loop_binding(tree_def, "src/taketurn/sequence/executor.py", lines_def)
    # Assert
    assert len(v_lam) == 1
    assert len(v_def) == 1
    assert v_lam[0].rule == "b023-loop-binding"
    assert v_def[0].rule == "b023-loop-binding"


def test_ut_10_2_1_detect_silent_pass_in_sequence() -> None:
    # Arrange
    tree, lines = _parse(SNIPPET_SILENT_PASS)
    # Act
    violations = check_silent_pass(tree, "src/taketurn/sequence/compensation_coordinator.py", lines)
    # Assert
    assert len(violations) == 1
    assert violations[0].rule == "silent-pass"


def test_ut_10_2_1_detect_concrete_provider_imports_and_construction() -> None:
    # Arrange
    tree_imp, lines_imp = _parse(SNIPPET_CONCRETE_MCP_IMPORT)
    tree_call, lines_call = _parse(SNIPPET_CONCRETE_PROVIDER_CALL)
    # Act
    v_imp = check_concrete_provider_import(
        tree_imp, "src/taketurn/instrument/service.py", lines_imp
    )
    v_call = check_concrete_provider_import(
        tree_call, "src/taketurn/instrument/service.py", lines_call
    )
    # Assert
    assert len(v_imp) == 1
    assert len(v_call) == 1
    assert v_imp[0].rule == "concrete-provider-import"
    assert v_call[0].rule == "concrete-provider-import"


def test_ut_10_2_1_detect_private_ledger_access() -> None:
    # Arrange
    tree, lines = _parse(SNIPPET_PRIVATE_LEDGER)
    # Act
    violations = check_private_ledger(tree, "src/taketurn/sequence/executor.py", lines)
    # Assert
    assert len(violations) == 1
    assert violations[0].rule == "private-ledger"


def test_ut_10_2_2_clean_baseexception_with_bare_raise_passes() -> None:
    # Arrange
    tree, lines = _parse(SNIPPET_CLEAN_BASEEXCEPTION_RERAISE)
    # Act
    violations = check_baseexception_no_reraise(tree, "src/taketurn/sequence/executor.py", lines)
    # Assert
    assert violations == []


def test_ut_10_2_2_clean_typed_exception_passes() -> None:
    # Arrange
    tree, lines = _parse(SNIPPET_CLEAN_TYPED_EXCEPTION)
    # Act
    violations = check_baseexception_no_reraise(tree, "src/taketurn/sequence/executor.py", lines)
    # Assert
    assert violations == []


def test_ut_10_2_2_clean_b023_default_argument_passes() -> None:
    # Arrange
    tree, lines = _parse(SNIPPET_CLEAN_B023_DEFAULT_ARG)
    # Act
    violations = check_b023_loop_binding(tree, "src/taketurn/sequence/executor.py", lines)
    # Assert
    assert violations == []


def test_ut_10_2_2_clean_silent_pass_outside_sequence_ignored() -> None:
    # Arrange
    tree, lines = _parse(SNIPPET_SILENT_PASS)
    # Act
    violations = check_silent_pass(tree, "src/taketurn/window/control.py", lines)
    # Assert
    assert violations == []


def test_ut_10_2_2_clean_injected_provider_passes() -> None:
    # Arrange
    tree, lines = _parse(SNIPPET_CLEAN_INJECTED_PROVIDER)
    # Act
    violations = check_concrete_provider_import(tree, "src/taketurn/instrument/service.py", lines)
    # Assert
    assert violations == []


def test_ut_10_2_2_clean_get_ledger_passes() -> None:
    # Arrange
    tree, lines = _parse(SNIPPET_CLEAN_GET_LEDGER)
    # Act
    violations = check_private_ledger(tree, "src/taketurn/sequence/executor.py", lines)
    # Assert
    assert violations == []


def test_baseline_pre_remediation_scan_records_verdicts() -> None:
    # Arrange
    root = _find_repo_root(Path(__file__).parent)
    assert (root / "src/taketurn/sequence").exists()
    assert (root / "src/taketurn/instrument").exists()
    # Act
    violations = run_structural_policy_scan(repo_root=root)
    report = generate_baseline_verdict_report(violations)
    # Assert
    assert isinstance(report["total_violations"], int)
    assert report["total_violations"] >= 0
    for rule_name in TRACKED_RULES:
        assert rule_name in report["verdicts"]
        entry = report["verdicts"][rule_name]
        assert entry["verdict"] in ("PASS", "FAIL")
        assert isinstance(entry["violations"], list)
        for item in entry["violations"]:
            assert isinstance(item["path"], str)
            assert isinstance(item["line"], int) and item["line"] >= 1
