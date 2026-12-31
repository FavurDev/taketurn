"""AST audit: no mutable module-level state under src/taketurn/ (M2 UT-11)."""

from __future__ import annotations

import ast
from pathlib import Path

_ALLOWED_CALL_NAMES = frozenset({"NewType", "TypeVar", "cast", "frozenset"})
_ALLOWED_SUBSCRIPT_ROOTS = frozenset({"Callable", "Awaitable", "Union", "Literal", "Optional"})
_ALLOWED_SINGLETON_CALLS = frozenset({"compile", "frozenset"})
# Immutable evidence containers: module-level UPPER_CASE construction calls whose
# instances block every mutation path (all mutators raise TypeError), making them
# effectively constant. Extended in Phase 2 Sprint 4 Task 7 for the explicit
# PHASE1_*_EVIDENCE_TABLE constants in taketurn/capabilities.py, which replaced
# dynamic globals() publication (the audit still rejects genuinely mutable state).
_IMMUTABLE_CONTAINER_CALLS = frozenset({"_EvidenceTable"})
# A ContextVar is the stdlib's way of not having global state: each task and thread sees its own
# value. window/adapters/selkies_seat.py keeps in one which lease the running task is under.
_CONTEXT_LOCAL_CALLS = frozenset({"ContextVar"})
# Frozen architectural integer constants (Phase 5 Sprint 1 Task 3): lowercase
# names holding a single immutable int literal (e.g. fingerprint_version = 1
# per ADR-507). Additive only; genuinely mutable state is still rejected.
_FROZEN_INT_CONSTANTS = frozenset({"fingerprint_version"})
# Frozen allowlist (gauntlet c5e7448 reconciliation, Sprint 2 Task 1): UPPER_CASE
# module constants that are never mutated at runtime (verified by grep: no
# assignment/index-store to these names outside their defining line). Additive only.
_FROZEN_ALLOWLIST = frozenset(
    {
        # A tuple of exception classes for `except`, in window/adapters/selkies_ipc.py.
        "BROKEN_ANSWER",
        "_WINDOW_VERB_SCHEMAS",
        # Gauntlet 2431d1eb R6: canonical verb schema tables in
        # taketurn/sequence/verbs.py. Verified read-only by grep (no
        # assignment or index-store to these names outside their defining
        # lines); consumed by identity via sequence/model.py,
        # sequence/dispatch.py, and regression/generator.py.
        "WINDOW_VERB_SCHEMAS",
        "OBSERVE_VERB_SCHEMAS",
        "INSTRUMENT_VERB_SCHEMAS",
        # Phase 9 Sprint 1 Task 2: LifecycleRow table spec in
        # taketurn/regression/lifecycle_spec.py. Verified read-only (no
        # assignment or index-store to these names outside their defining
        # lines); consumed read-only via regression tests. Rows stay plain
        # dicts because test_lifecycle_engine helpers assert isinstance(row, dict).
        "ERROR_CODE_OVERRIDES",
        "LIFECYCLE_ROWS",
        # Phase 9 Sprint 1 Task 8: frozen profile table in
        # taketurn/regression/profiles.py (Final + MappingProxyType, read-only).
        "AVAILABLE_PROFILES",
        # DR-005: PACKAGE_VERSION (src/taketurn/packaging.py) is a
        # single-assignment str constant derived from get_library_version();
        # never reassigned or mutated. Frozen per frozen-allowlist precedent.
        "PACKAGE_VERSION",
        # Phase 8 Sprint 1: Win32 ctypes prototype tables in
        # taketurn/window/adapters/windows_types.py. Immutable tuples of
        # (name, argtypes, restype) specs; never reassigned or mutated at
        # runtime (read-only consumers: _apply_prototypes and tests).
        "_USER32_PROTOTYPES",
        "_GDI32_PROTOTYPES",
        "_KERNEL32_PROTOTYPES",
    }
)


def _func_name(value: ast.AST) -> str | None:
    if isinstance(value, ast.Name):
        return value.id
    if isinstance(value, ast.Attribute):
        return value.attr
    return None


def _is_safe_constant(value: ast.AST) -> bool:
    if isinstance(value, ast.Constant):
        return True
    if isinstance(value, ast.Tuple | ast.List):
        return all(_is_safe_constant(e) for e in value.elts)
    if isinstance(value, ast.UnaryOp) and isinstance(value.op, (ast.UAdd, ast.USub)):
        return _is_safe_constant(value.operand)
    if isinstance(value, ast.Call):
        name = _func_name(value.func)
        return name == "frozenset"
    if isinstance(value, ast.BinOp) and isinstance(value.op, ast.Mult):
        return _is_safe_constant(value.left) and _is_safe_constant(value.right)
    return False


def _is_type_alias_value(value: ast.AST) -> bool:
    if isinstance(value, ast.Lambda):
        return True
    if isinstance(value, ast.Name):
        return value.id in ("Callable", "Awaitable")
    if isinstance(value, ast.Subscript):
        root = value.value
        root_name = root.id if isinstance(root, ast.Name) else _func_name(root)
        return root_name in _ALLOWED_SUBSCRIPT_ROOTS
    if isinstance(value, ast.Call):
        return _func_name(value.func) in _ALLOWED_CALL_NAMES
    if isinstance(value, ast.BinOp) and isinstance(value.op, ast.BitOr):
        return True
    return False


def _is_allowed_singleton(name: str, value: ast.AST) -> bool:
    if not name.startswith("_"):
        return False
    if isinstance(value, ast.Call):
        return _func_name(value.func) in _ALLOWED_SINGLETON_CALLS
    return False


def _check_assign(var_name: str, value: ast.AST, location: str) -> str | None:
    if var_name.startswith("__") and var_name.endswith("__"):
        return None
    if (
        var_name in _FROZEN_INT_CONSTANTS
        and isinstance(value, ast.Constant)
        and isinstance(value.value, int)
    ):
        return None
    if var_name == var_name.upper():
        if var_name in _FROZEN_ALLOWLIST:
            return None
        if isinstance(value, ast.List | ast.Dict | ast.Set):
            return f"Mutable collection assigned to constant '{var_name}' in {location}"
        if isinstance(value, ast.Call) and _func_name(value.func) in _ALLOWED_SINGLETON_CALLS:
            return None
        if isinstance(value, ast.Call) and _func_name(value.func) in _IMMUTABLE_CONTAINER_CALLS:
            return None
        if isinstance(value, ast.Call) and _func_name(value.func) in _CONTEXT_LOCAL_CALLS:
            return None
        if not _is_safe_constant(value):
            return f"Non-constant value for constant '{var_name}' in {location}"
        return None
    if _is_type_alias_value(value):
        return None
    if _is_allowed_singleton(var_name, value):
        return None
    if isinstance(value, ast.Constant) and isinstance(value.value, str):
        return None
    return f"Forbidden mutable module-level variable '{var_name}' in {location}"


def find_mutable_globals(tree: ast.Module, location: str) -> list[str]:
    """Return violation messages for forbidden module-level assignments."""
    violations: list[str] = []

    def check_stmt(stmt: ast.stmt) -> None:
        if isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name):
                    msg = _check_assign(target.id, stmt.value, f"{location}:{stmt.lineno}")
                    if msg is not None:
                        violations.append(msg)
        elif isinstance(stmt, ast.AnnAssign):
            if isinstance(stmt.target, ast.Name):
                if stmt.value is None:
                    return
                msg = _check_assign(stmt.target.id, stmt.value, f"{location}:{stmt.lineno}")
                if msg is not None:
                    violations.append(msg)

    for stmt in tree.body:
        if isinstance(stmt, ast.Try):
            for inner in list(stmt.body) + [s for h in stmt.handlers for s in h.body]:
                check_stmt(inner)
        else:
            check_stmt(stmt)
    return violations


def scan_file(py_file: Path, src_root: Path) -> list[str]:
    """Parse one file and return mutable-global violations."""
    source_text = py_file.read_text(encoding="utf-8")
    tree = ast.parse(source_text, filename=str(py_file))
    location = str(py_file.relative_to(src_root.parent))
    return find_mutable_globals(tree, location)


def test_no_mutable_module_level_state_in_src_taketurn() -> None:
    # Arrange
    src_root = Path("src/taketurn")
    # Act
    python_files = sorted(src_root.rglob("*.py"))
    violations: list[str] = []
    for py_file in python_files:
        violations.extend(scan_file(py_file, src_root))
    # Assert
    assert len(python_files) >= 7, f"Expected >= 7 modules, found {len(python_files)}"
    assert violations == [], "Mutable module-level state found:\n" + "\n".join(violations)


def test_ast_audit_flags_synthetic_mutable_assignment() -> None:
    # Arrange
    tree = ast.parse("forbidden_cache = {'session_1': 123}\n")
    # Act
    violations = find_mutable_globals(tree, "synthetic.py")
    # Assert
    assert len(violations) == 1
    assert "forbidden_cache" in violations[0]
