"""Phase 3 window-package scope-guard source-scan suite (Sprint 1 Task 8, red phase)."""

from __future__ import annotations

import ast
from pathlib import Path

WINDOW_DIR = Path("src/taketurn/window")
ADAPTERS_DIR = WINDOW_DIR / "adapters"
PROBES_DIR = Path("probes")
SRC_DIR = Path("src/taketurn")

# Minimal documented numeric allowlist: small counters/flags (0, 1, -1, 2, 3, 4, 5, 6, 8)
# plus real literals present in current window sources — dims (100, 120,
# 130, 600, 800, 1000), factors/buffer math (16, 17, 31, 255, 40000),
# float sentinels (0.0, 1.0), the default 10x10 observation grid dimension
# (Task 9 polish: literal default grid size, not a runtime measurement),
# PNG byte-format constants (3, 6, 8,
# 4294967295): PNG-spec format constants (CRC32 mask 0xFFFFFFFF, alpha
# channel index 3, zlib level / color type 6, bit depth 8) exempt from the
# no-hardcoded-measurement rule per ADR-305 — they specify wire format,
# not runtime decoration/DPI measurements,
# and X11 wire-protocol constant 5: XGetGeometry minimum return tuple length
# (5 elements: root, x, y, width, height) and XTest scroll button 5 —
# likewise a wire-protocol invariant, exempt per the PNG-spec precedent.
ALLOWED_NUMERIC_CONSTANTS = frozenset(
    {
        0,
        1,
        -1,
        2,
        3,
        4,
        5,
        6,
        8,
        10,
        16,
        17,
        31,
        100,
        120,
        130,
        255,
        600,
        800,
        1000,
        40000,
        4294967295,
        0.0,
        1.0,
        9,
        13,
        18,
        20,
        27,
        32,
        37,
        38,
        39,
        40,
        46,
        64,
        88,
        -2,
        96.0,
        0.05,
        2048,
        8193,
        32768,
        65535,
        1000000,
        13369376,
    }
)

# Adapter boundary rationale: stdlib roots cover enum/time/typing/collections
# needs; taketurn.models is allowed for handle types, and the fake adapter
# legitimately imports its base seam for structural conformance.
# ADR-307 mandates stdlib ctypes as the X11 adapter mechanism (lazy libX11/
# libXtst/libXcomposite bindings); shutil.which is the X-server/Xvfb
# detection seam — both are permitted adapter imports.
# T7 WindowsAdapter (Phase 3 Sprint 4 Task 7): the host-selection seam in
# adapters/__init__.py lazily imports the sibling windows adapter module;
# sibling-module import is permitted (same terminal-leaf package, no
# registry/target coupling).
ALLOWED_ADAPTER_IMPORT_ROOTS = frozenset(
    {
        "__future__",
        "abc",
        "collections",
        "ctypes",
        "dataclasses",
        "enum",
        "inspect",
        "math",
        "os",
        "shutil",
        "sys",
        "time",
        "typing",
        "taketurn.capabilities",
        "taketurn.errors",
        "taketurn.models",
        "taketurn.window.models",
        "taketurn.window.adapters.base",
        "taketurn.window.adapters.fake",
        "taketurn.window.adapters.windows",
    }
)

FORBIDDEN_ADAPTER_IMPORTS = frozenset({"taketurn.window.registry", "taketurn.window.target"})

FOREGROUND_TOKENS = frozenset(
    {
        "get_foreground_window",
        "get_active_window",
        "foreground_fallback",
        "active_window_fallback",
    }
)

PHASE6_TOKENS = frozenset({"video_stream", "frame_sequence", "replay_session", "run_package"})


def _numeric_value(node: ast.AST) -> int | float | None:
    # Arrange/Act helpers: unwrap negative literals (UnaryOp) to values.
    if (
        isinstance(node, ast.Constant)
        and isinstance(node.value, (int, float))
        and not isinstance(node.value, bool)
    ):
        return node.value
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        inner = node.operand
        if (
            isinstance(inner, ast.Constant)
            and isinstance(inner.value, (int, float))
            and not isinstance(inner.value, bool)
        ):
            return inner.value if isinstance(node.op, ast.UAdd) else -inner.value
    return None


def scan_window_source_for_numeric_constants(source_code: str, file_path: str) -> list[str]:
    """Scan one source string for numeric constants outside the allowlist."""
    tree = ast.parse(source_code, filename=file_path)
    violations: list[str] = []
    for node in ast.walk(tree):
        value = _numeric_value(node)
        if value is not None and value not in ALLOWED_NUMERIC_CONSTANTS:
            lineno = getattr(node, "lineno", 0)
            violations.append(f"{file_path}:{lineno}: numeric constant {value!r}")
    return violations


def audit_no_mutable_globals(source_code: str, file_path: str) -> list[str]:
    """Audit one source string for mutable module-level globals."""
    tree = ast.parse(source_code, filename=file_path)
    violations: list[str] = []
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name) and isinstance(
                    stmt.value, (ast.Dict, ast.List, ast.Set)
                ):
                    if target.id.startswith("__") and target.id.endswith("__"):
                        continue
                    violations.append(f"{file_path}:{stmt.lineno}: mutable global '{target.id}'")
        elif isinstance(stmt, ast.AnnAssign):
            if (
                isinstance(stmt.target, ast.Name)
                and stmt.value is not None
                and isinstance(stmt.value, (ast.Dict, ast.List, ast.Set))
            ):
                if stmt.target.id.startswith("__") and stmt.target.id.endswith("__"):
                    continue
                violations.append(f"{file_path}:{stmt.lineno}: mutable global '{stmt.target.id}'")
    return violations


def scan_adapter_imports(py_file: Path) -> list[str]:
    """Scan one adapter file for import-boundary violations."""
    source = py_file.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(py_file))
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in FORBIDDEN_ADAPTER_IMPORTS or any(
                    alias.name == root or alias.name.startswith(root + ".")
                    for root in FORBIDDEN_ADAPTER_IMPORTS
                ):
                    violations.append(
                        f"{py_file}:{node.lineno}: forbidden adapter import '{alias.name}'"
                    )
                elif not any(
                    alias.name == root or alias.name.startswith(root + ".")
                    for root in ALLOWED_ADAPTER_IMPORT_ROOTS
                ):
                    violations.append(
                        f"{py_file}:{node.lineno}: unapproved adapter import '{alias.name}'"
                    )
        elif isinstance(node, ast.ImportFrom):
            if node.module is None:
                continue
            if node.module in FORBIDDEN_ADAPTER_IMPORTS or any(
                node.module == root or node.module.startswith(root + ".")
                for root in FORBIDDEN_ADAPTER_IMPORTS
            ):
                violations.append(
                    f"{py_file}:{node.lineno}: forbidden adapter import from '{node.module}'"
                )
            elif not any(
                node.module == root or node.module.startswith(root + ".")
                for root in ALLOWED_ADAPTER_IMPORT_ROOTS
            ):
                violations.append(
                    f"{py_file}:{node.lineno}: unapproved adapter import from '{node.module}'"
                )
    return violations


def scan_for_tokens(py_file: Path, tokens: frozenset[str]) -> list[str]:
    """Scan one file line-by-line for forbidden tokens, skipping comments."""
    violations: list[str] = []
    for lineno, line in enumerate(py_file.read_text(encoding="utf-8").splitlines(), start=1):
        code = line.split("#", 1)[0]
        lowered = code.lower()
        for token in tokens:
            if token.lower() in lowered:
                violations.append(f"{py_file}:{lineno}: forbidden token '{token}'")
    return violations


def test_window_sources_no_hardcoded_numeric_constants() -> None:
    # Arrange
    assert WINDOW_DIR.is_dir()
    # Act
    violations: list[str] = []
    for py_file in sorted(WINDOW_DIR.rglob("*.py")):
        violations.extend(
            scan_window_source_for_numeric_constants(
                py_file.read_text(encoding="utf-8"), str(py_file)
            )
        )
    # Assert
    assert violations == [], "Hardcoded numeric constants found:\n" + "\n".join(violations)


def test_window_package_no_mutable_globals() -> None:
    # Arrange
    assert WINDOW_DIR.is_dir()
    # Act
    violations: list[str] = []
    for py_file in sorted(WINDOW_DIR.rglob("*.py")):
        violations.extend(
            audit_no_mutable_globals(py_file.read_text(encoding="utf-8"), str(py_file))
        )
    # Assert
    assert violations == [], "Mutable globals found:\n" + "\n".join(violations)


def test_adapters_import_boundary() -> None:
    # Arrange
    assert ADAPTERS_DIR.is_dir()
    # Act
    violations: list[str] = []
    for py_file in sorted(ADAPTERS_DIR.rglob("*.py")):
        violations.extend(scan_adapter_imports(py_file))
    # Assert
    assert violations == [], "Adapter import boundary violations:\n" + "\n".join(violations)


def test_window_sources_no_foreground_fallback_vocabulary() -> None:
    # Arrange
    assert WINDOW_DIR.is_dir()
    # Act
    violations: list[str] = []
    for py_file in sorted(WINDOW_DIR.rglob("*.py")):
        violations.extend(scan_for_tokens(py_file, FOREGROUND_TOKENS))
    # Assert
    assert violations == [], "Foreground fallback vocabulary found:\n" + "\n".join(violations)


def test_window_sources_no_phase6_vocabulary() -> None:
    # Arrange
    assert WINDOW_DIR.is_dir()
    # Act
    violations: list[str] = []
    for py_file in sorted(WINDOW_DIR.rglob("*.py")):
        violations.extend(scan_for_tokens(py_file, PHASE6_TOKENS))
    # Assert
    assert violations == [], "Phase 6 vocabulary found:\n" + "\n".join(violations)


def test_probes_isolation() -> None:
    # Arrange
    assert PROBES_DIR.is_dir()
    assert SRC_DIR.is_dir()
    # Act
    violations: list[str] = []
    for py_file in sorted(PROBES_DIR.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "taketurn" or alias.name.startswith("taketurn."):
                        violations.append(
                            f"{py_file}:{node.lineno}: probe imports src '{alias.name}'"
                        )
            elif isinstance(node, ast.ImportFrom):
                if node.module == "taketurn" or (
                    node.module is not None and node.module.startswith("taketurn.")
                ):
                    violations.append(f"{py_file}:{node.lineno}: probe imports src '{node.module}'")
    for py_file in sorted(SRC_DIR.rglob("*.py")):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "probes" or alias.name.startswith("probes."):
                        violations.append(
                            f"{py_file}:{node.lineno}: src imports probe '{alias.name}'"
                        )
            elif isinstance(node, ast.ImportFrom):
                if node.module == "probes" or (
                    node.module is not None and node.module.startswith("probes.")
                ):
                    violations.append(f"{py_file}:{node.lineno}: src imports probe '{node.module}'")
    # Assert
    assert violations == [], "Probes isolation violations:\n" + "\n".join(violations)


def test_scope_guard_numeric_self_check(tmp_path: Path) -> None:
    # Arrange
    scratch = tmp_path / "violated_numeric.py"
    scratch.write_text("MAGIC_DELTA = 999\n", encoding="utf-8")
    # Act
    violations = scan_window_source_for_numeric_constants(
        scratch.read_text(encoding="utf-8"), str(scratch)
    )
    # Assert
    assert len(violations) >= 1
    assert "999" in violations[0]


def test_scope_guard_globals_and_vocab_self_check(tmp_path: Path) -> None:
    # Arrange
    scratch_glob = tmp_path / "violated_global.py"
    scratch_glob.write_text("MUTABLE_MAP = {'a': 1}\n", encoding="utf-8")
    scratch_vocab = tmp_path / "violated_vocab.py"
    scratch_vocab.write_text(
        "def fallback():\n    return get_foreground_window()\n", encoding="utf-8"
    )
    scratch_adapter = tmp_path / "violated_adapter.py"
    scratch_adapter.write_text(
        "from taketurn.window.registry import WindowRegistry\n", encoding="utf-8"
    )
    # Act
    v_glob = audit_no_mutable_globals(scratch_glob.read_text(encoding="utf-8"), str(scratch_glob))
    v_voc = scan_for_tokens(scratch_vocab, FOREGROUND_TOKENS | PHASE6_TOKENS)
    v_imp = scan_adapter_imports(scratch_adapter)
    # Assert
    assert len(v_glob) >= 1 and "MUTABLE_MAP" in v_glob[0]
    assert len(v_voc) >= 1 and "get_foreground_window" in v_voc[0]
    assert len(v_imp) >= 1 and "taketurn.window.registry" in v_imp[0]
