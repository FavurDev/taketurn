"""Window-package scope-guard source-scan suite (Phase 3 Sprint 1 Task 8, red phase; Phase 4 Sprint 1 Task 3 spike-surface extension)."""

from __future__ import annotations

import ast
import re
import sys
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
        # 2147483647 = 0x7FFFFFFF pid-fallback bitmask used by the X11 adapter
        # (linux_x11.py:603, 731); same exemption class as the
        # 4294967295 (0xFFFFFFFF) PNG constant per ADR-305. DR-005.
        2147483647,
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
        # Gauntlet 4a3c800c capture defect fix: minimum lit-pixel ratio for
        # _is_substantive_bgra decoded-pixel blank detection (0.5%).
        0.005,
        2048,
        8193,
        32768,
        65535,
        1000000,
        13369376,
        # FR-6 backend detection & Selkies Wayland adapter constants
        # (default HTTP/HTTPS ports, CU probe/lock timeouts, fallback screen size).
        0.002,
        0.1,
        0.5,
        24,
        30.0,
        80,
        443,
        1080,
        1920,
    }
)

# Adapter boundary rationale: stdlib roots cover enum/time/typing/collections
# needs; taketurn.models is allowed for handle types, and the fake adapter
# legitimately imports its base seam for structural conformance.
# ADR-307 mandates stdlib ctypes as the X11 adapter mechanism (lazy libX11/
# libXtst/libXcomposite bindings); shutil.which is the X-server/Xvfb
# detection seam — both are permitted adapter imports.
# Stage 1 (2026-12-21): pathlib is a stdlib path module used by the X11 adapter
# to read /proc/<pid>/comm for real process names — same stdlib class as os and
# shutil, no registry/target coupling.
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
        "pathlib",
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
        "taketurn.window.adapters.linux_x11",
        "taketurn.window.adapters.selkies_cu",
        "taketurn.window.adapters.selkies_wayland",
        "taketurn.window.adapters.windows",
        "taketurn.window.detect",
        # Stdlib modules used by selkies_cu.py and selkies_wayland.py.
        "base64",
        "contextlib",
        "fcntl",
        "ipaddress",
        "json",
        "msvcrt",
        "re",
        "struct",
        "subprocess",
        "tempfile",
        "threading",
        "urllib",
        "zlib",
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


COMMAND_VERBS = frozenset({"send_key", "send_pointer", "capture_client_area"})

COMMAND_VERB_IMPL_NAMES: frozenset[str] = frozenset(
    {"send_key_impl", "send_pointer_impl", "capture_client_area_impl"}
)

_GUARD_BRANCH_TOKENS = frozenset(
    {"startswith", "display", "session", "headless", "unsupported", "wayland", "platform"}
)

_VERDICT_LITERAL_RE = re.compile(r"VERDICT\s+.*?result=[A-Z_]+")


def _is_bare_none_return(stmt: ast.stmt) -> bool:
    # Arrange/Act helper: True for bare `return` or `return None`.
    return isinstance(stmt, ast.Return) and (
        stmt.value is None or (isinstance(stmt.value, ast.Constant) and stmt.value.value is None)
    )


def _branch_has_raise(stmts: list[ast.stmt]) -> bool:
    # Arrange/Act helper: True when any statement raises (or returns a raise call).
    for stmt in ast.walk(ast.Module(body=stmts, type_ignores=[])):
        if isinstance(stmt, ast.Raise):
            return True
    return False


def _is_unsupported_host_guard(test: ast.expr) -> bool:
    # Arrange/Act helper: guard test mentioning platform/display/session tokens.
    try:
        dumped = ast.dump(test).lower()
    except Exception:
        return False
    return any(token in dumped for token in _GUARD_BRANCH_TOKENS)


def _guard_branch_bare_success(body: list[ast.stmt]) -> bool:
    # Arrange/Act helper: bare return/pass in a guard branch with no raise.
    if _branch_has_raise(body):
        return False
    for stmt in body:
        if isinstance(stmt, ast.Pass) or _is_bare_none_return(stmt):
            return True
    return False


def _function_raises_somewhere(func_def: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    # Arrange/Act helper: True when the function body contains a raise.
    for node in ast.walk(func_def):
        if isinstance(node, ast.Raise):
            return True
    return False


def _is_documented_noop(func_def: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Return True if the function docstring explicitly documents a no-op return."""
    docstring = ast.get_docstring(func_def)
    if not docstring:
        return False
    docstring_lower = docstring.lower()
    if "no-op" in docstring_lower:
        return True
    if "returns none on non-" in docstring_lower:
        return True
    return False


def _audit_function_node(
    func_def: ast.FunctionDef | ast.AsyncFunctionDef,
    py_file: Path,
    scope_label: str,
) -> list[str]:
    """Audit one candidate function/method AST node for AC-6 violations."""
    violations: list[str] = []
    function_has_raise = _function_raises_somewhere(func_def)
    is_documented_noop = _is_documented_noop(func_def)
    for node in ast.walk(func_def):
        if isinstance(node, ast.If):
            if _is_unsupported_host_guard(node.test):
                if not is_documented_noop:
                    body_bare_success = _guard_branch_bare_success(node.body)
                    orelse_bare_success = _guard_branch_bare_success(node.orelse)
                    if body_bare_success or orelse_bare_success:
                        violations.append(
                            f"{py_file}:{node.lineno}: AC-6 violation: {scope_label} "
                            f"'{func_def.name}' returns bare success in guard branch"
                        )
    if not function_has_raise and not is_documented_noop:
        for stmt in func_def.body:
            if isinstance(stmt, ast.Pass):
                violations.append(
                    f"{py_file}:{stmt.lineno}: AC-6 violation: {scope_label} "
                    f"'{func_def.name}' contains bare pass"
                )
            elif _is_bare_none_return(stmt):
                violations.append(
                    f"{py_file}:{stmt.lineno}: AC-6 violation: {scope_label} "
                    f"'{func_def.name}' returns bare None"
                )
    return violations


def scan_src_for_probes_dependency(py_file: Path) -> list[str]:
    """Scan one src file for ADR-013 directional violations (src imports probes)."""
    source = py_file.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(py_file))
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "probes" or alias.name.startswith("probes."):
                    violations.append(
                        f"{py_file}:{node.lineno}: ADR-013 directional violation: "
                        f"src imports probe '{alias.name}'"
                    )
        elif isinstance(node, ast.ImportFrom):
            if node.module is not None and (
                node.module == "probes" or node.module.startswith("probes.")
            ):
                imported = ", ".join(a.name for a in node.names)
                violations.append(
                    f"{py_file}:{node.lineno}: ADR-013 directional violation: "
                    f"src imports probe '{node.module}' (names: {imported})"
                )
            elif node.level > 0:  # pragma: no cover - defensive relative-import evasion check
                # IMPLEMENTATION DECISION: resolve relative import against file
                # location; flag only when it escapes into a probes tree.
                # Rationale: catches `from .. import probes` evasion shapes.
                # Alternatives: skip relative imports (weaker guard).
                base = py_file.parent
                for _ in range(node.level - 1):
                    base = base.parent
                target = base if node.module is None else base / Path(*node.module.split("."))
                try:
                    target_resolved = target.resolve()
                    probes_resolved = (Path.cwd() / "probes").resolve()
                    if (
                        target_resolved == probes_resolved
                        or probes_resolved in target_resolved.parents
                    ):
                        violations.append(
                            f"{py_file}:{node.lineno}: ADR-013 directional violation: "
                            "relative import resolves to probes"
                        )
                except OSError:
                    continue
    return violations


def audit_adapter_command_verbs_no_bare_success(py_file: Path) -> list[str]:
    """Audit adapter command verbs (methods and module-level functions) for AC-6 bare-success exits."""
    source = py_file.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(py_file))
    violations: list[str] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            for func_def in node.body:
                if (
                    isinstance(func_def, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and func_def.name in COMMAND_VERBS
                ):
                    # IMPLEMENTATION DECISION: delegate guard-branch (TD-401)
                    # inspection to _audit_function_node so bare-success guard
                    # branches are flagged even when the verb raises elsewhere;
                    # documented no-op guards (shipped linux_x11.py) pass.
                    # Alternatives: blanket skip on any raise (TD-401 gap).
                    violations.extend(_audit_function_node(func_def, py_file, "command verb"))
    for func_def in tree.body:
        if isinstance(func_def, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
            func_def.name in COMMAND_VERBS or func_def.name in COMMAND_VERB_IMPL_NAMES
        ):
            violations.extend(_audit_function_node(func_def, py_file, "module command verb"))
    return violations


def scan_spikes_surface(py_file: Path) -> list[str]:
    """Scan one spikes harness file for ADR-401/402 surface violations."""
    source = py_file.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(py_file))
    violations: list[str] = []
    is_contract = py_file.name == "_contract.py"
    # Collect docstring line ranges to exclude from the verdict-literal scan.
    docstring_lines: set[int] = set()
    if ast.get_docstring(tree) is not None and tree.body:
        first = tree.body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
            docstring_lines.update(range(first.lineno, first.end_lineno or first.lineno + 1))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            doc = ast.get_docstring(node)
            if doc is not None:
                for child in node.body:
                    if isinstance(child, ast.Expr) and isinstance(child.value, ast.Constant):
                        docstring_lines.update(
                            range(child.lineno, child.end_lineno or child.lineno + 1)
                        )
                        break
        if isinstance(node, ast.ClassDef):
            if ast.get_docstring(node) is not None:
                for child in node.body:
                    if isinstance(child, ast.Expr) and isinstance(child.value, ast.Constant):
                        docstring_lines.update(
                            range(child.lineno, child.end_lineno or child.lineno + 1)
                        )
                        break
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "pytest" or alias.name.startswith("pytest."):
                    violations.append(
                        f"{py_file}:{node.lineno}: spike imports pytest (ADR-401 forbidden)"
                    )
                elif is_contract:
                    root = alias.name.split(".")[0]
                    if (
                        alias.name not in sys.stdlib_module_names
                        and root not in sys.stdlib_module_names
                        and alias.name != "__future__"
                    ):
                        violations.append(
                            f"{py_file}:{node.lineno}: _contract.py imports "
                            f"non-stdlib module '{alias.name}'"
                        )
        elif isinstance(node, ast.ImportFrom):
            if node.module is not None and (
                node.module == "pytest" or node.module.startswith("pytest.")
            ):
                violations.append(
                    f"{py_file}:{node.lineno}: spike imports pytest (ADR-401 forbidden)"
                )
            elif is_contract and node.module is not None:
                root = node.module.split(".")[0]
                if (
                    root not in sys.stdlib_module_names
                    and node.module != "__future__"
                    and not (node.level > 0 and root == "_contract")
                ):
                    violations.append(
                        f"{py_file}:{node.lineno}: _contract.py imports "
                        f"non-stdlib module '{node.module}'"
                    )
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name.startswith("test_"):
                violations.append(
                    f"{py_file}:{node.lineno}: spike defines test function "
                    f"'{node.name}' (ADR-401 forbidden)"
                )
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            lineno = getattr(node, "lineno", 0)
            if lineno in docstring_lines:
                continue
            if _VERDICT_LITERAL_RE.search(node.value):
                violations.append(
                    f"{py_file}:{lineno}: hardcoded verdict literal "
                    f"'{node.value}' found (ADR-402 forbidden)"
                )
    return violations


def test_probes_isolation() -> None:
    # Arrange
    assert PROBES_DIR.is_dir()
    assert SRC_DIR.is_dir()
    # Act
    violations: list[str] = []
    spikes_dir = PROBES_DIR / "spikes"
    legacy_files = [
        f
        for f in sorted(PROBES_DIR.rglob("*.py"))
        if not (spikes_dir.exists() and f.is_relative_to(spikes_dir))
    ]
    for py_file in legacy_files:
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "taketurn" or alias.name.startswith("taketurn."):
                        violations.append(
                            f"{py_file}:{node.lineno}: legacy probe imports src '{alias.name}'"
                        )
            elif isinstance(node, ast.ImportFrom):
                if node.module == "taketurn" or (
                    node.module is not None and node.module.startswith("taketurn.")
                ):
                    violations.append(
                        f"{py_file}:{node.lineno}: legacy probe imports src '{node.module}'"
                    )
    if spikes_dir.exists() and spikes_dir.is_dir():
        for py_file in sorted(spikes_dir.rglob("*.py")):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.startswith("taketurn._") or alias.name.startswith(
                            "taketurn.window.adapters."
                        ):
                            violations.append(
                                f"{py_file}:{node.lineno}: spike imports private "
                                f"taketurn internal '{alias.name}'"
                            )
                elif isinstance(node, ast.ImportFrom):
                    if node.module is not None and (
                        node.module.startswith("taketurn._")
                        or node.module.startswith("taketurn.window.adapters.")
                    ):
                        violations.append(
                            f"{py_file}:{node.lineno}: spike imports private "
                            f"taketurn internal '{node.module}'"
                        )
    for py_file in sorted(SRC_DIR.rglob("*.py")):
        violations.extend(scan_src_for_probes_dependency(py_file))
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


def test_src_to_probes_isolation() -> None:
    # Arrange
    assert SRC_DIR.is_dir()
    # Act
    violations: list[str] = []
    for py_file in sorted(SRC_DIR.rglob("*.py")):
        violations.extend(scan_src_for_probes_dependency(py_file))
    # Assert
    assert violations == [], "ADR-013 directional violations found in src/taketurn:\n" + "\n".join(
        violations
    )


def test_src_to_probes_isolation_mutation(tmp_path: Path) -> None:
    # Arrange
    scratch_src = tmp_path / "violated_src.py"
    scratch_src.write_text(
        "import probes.linux.capture\nfrom probes.spikes import _contract\n", encoding="utf-8"
    )
    # Act
    violations = scan_src_for_probes_dependency(scratch_src)
    # Assert
    assert len(violations) == 2
    assert "violated_src.py:1" in violations[0]
    assert "ADR-013" in violations[0]
    assert "probes.linux.capture" in violations[0]
    assert "violated_src.py:2" in violations[1]
    assert "ADR-013" in violations[1]
    assert "_contract" in violations[1]


def test_adapter_no_bare_success_audit() -> None:
    # Arrange
    assert ADAPTERS_DIR.is_dir()
    # Act
    violations: list[str] = []
    for py_file in sorted(ADAPTERS_DIR.glob("*.py")):
        if py_file.name in ("base.py", "fake.py"):
            continue
        violations.extend(audit_adapter_command_verbs_no_bare_success(py_file))
    # Assert
    assert violations == [], "AC-6 bare success violations in adapter command verbs:\n" + "\n".join(
        violations
    )


def test_adapter_no_bare_success_audit_mutation(tmp_path: Path) -> None:
    # Arrange
    scratch_adapter = tmp_path / "violated_adapter.py"
    scratch_adapter.write_text(
        "class BadAdapter(WindowPlatformAdapter):\n"
        "    def send_key(self, handle, key, action):\n"
        "        return None\n"
        "    def send_pointer(self, handle, point, action):\n"
        "        pass\n"
        "    def focus_once(self, handle):\n"
        "        return False\n"
        "    def is_alive(self, handle):\n"
        "        return False\n",
        encoding="utf-8",
    )
    # Act
    violations = audit_adapter_command_verbs_no_bare_success(scratch_adapter)
    # Assert
    assert len(violations) == 2
    assert "send_key" in violations[0] and "bare None" in violations[0] and "AC-6" in violations[0]
    assert (
        "send_pointer" in violations[1] and "bare pass" in violations[1] and "AC-6" in violations[1]
    )
    assert "focus_once" not in str(violations)
    assert "is_alive" not in str(violations)


def test_adapter_no_bare_success_audit_td401_mutation(tmp_path: Path) -> None:
    # Arrange
    scratch_adapter = tmp_path / "td401_violated_adapter.py"
    scratch_adapter.write_text(
        "import sys\n"
        "class TD401Adapter:\n"
        "    def send_key(self, handle, key, action):\n"
        "        if not handle:\n"
        "            raise ValueError('empty handle')\n"
        "        if sys.platform != 'linux':\n"
        "            return None\n"
        "        return 'dispatched'\n",
        encoding="utf-8",
    )
    # Act
    violations = audit_adapter_command_verbs_no_bare_success(scratch_adapter)
    # Assert
    assert len(violations) >= 1
    assert any(
        "send_key" in v and "bare success in guard branch" in v and "AC-6" in v for v in violations
    )


def test_adapter_no_bare_success_audit_td402_mutation(tmp_path: Path) -> None:
    # Arrange
    scratch_module = tmp_path / "td402_violated_module.py"
    scratch_module.write_text(
        "import sys\n"
        "def send_key_impl(handle, key, action):\n"
        "    return None\n"
        "def send_pointer_impl(handle, point, action):\n"
        "    pass\n"
        "def capture_client_area_impl(handle, region):\n"
        "    if sys.platform != 'win32':\n"
        "        return None\n"
        "    raise RuntimeError('err')\n",
        encoding="utf-8",
    )
    # Act
    violations = audit_adapter_command_verbs_no_bare_success(scratch_module)
    # Assert
    assert len(violations) >= 3
    assert any("send_key_impl" in v and "bare None" in v for v in violations)
    assert any("send_pointer_impl" in v and "bare pass" in v for v in violations)
    assert any("capture_client_area_impl" in v and "guard branch" in v for v in violations)


def test_adapter_no_bare_success_conforming_module_function(tmp_path: Path) -> None:
    # Arrange
    scratch_module = tmp_path / "conforming_module.py"
    scratch_module.write_text(
        "def send_key_impl(handle, key, action):\n"
        "    if not handle:\n"
        "        raise ValueError('bad handle')\n"
        "    _send_input(key)\n"
        "    return None\n",
        encoding="utf-8",
    )
    # Act
    violations = audit_adapter_command_verbs_no_bare_success(scratch_module)
    # Assert
    assert violations == []


def test_spikes_surface_guards() -> None:
    # Arrange
    spikes_dir = PROBES_DIR / "spikes"
    if not spikes_dir.exists() or not spikes_dir.is_dir():
        return
    # Act
    violations: list[str] = []
    for py_file in sorted(spikes_dir.rglob("*.py")):
        violations.extend(scan_spikes_surface(py_file))
    # Assert
    assert violations == [], "Spikes surface violations:\n" + "\n".join(violations)


def test_spikes_surface_guards_mutation(tmp_path: Path) -> None:
    # Arrange
    scratch_spike = tmp_path / "violated_spike.py"
    scratch_spike.write_text(
        "import pytest\n"
        "def test_simulated():\n"
        "    v = 'VERDICT spike=A question=A1 result=CONFIRMED'\n",
        encoding="utf-8",
    )
    scratch_contract = tmp_path / "_contract.py"
    scratch_contract.write_text("import taketurn\n", encoding="utf-8")
    # Act
    violations = scan_spikes_surface(scratch_spike)
    contract_violations = scan_spikes_surface(scratch_contract)
    # Assert
    assert len(violations) >= 3
    assert any("imports pytest" in v for v in violations)
    assert any("test_simulated" in v for v in violations)
    assert any("hardcoded verdict" in v for v in violations)
    assert len(contract_violations) >= 1
    assert "_contract.py imports non-stdlib" in contract_violations[0]


def test_adapter_no_bare_success_audit_passes_on_real_tree_ut_3_29() -> None:
    # Arrange
    import taketurn.window.adapters.linux_x11  # noqa: F401
    import taketurn.window.adapters.windows_input  # noqa: F401

    # Act
    violations: list[str] = []
    for name in ("linux_x11.py", "windows.py", "windows_input.py", "fake.py", "base.py"):
        candidate = ADAPTERS_DIR / name
        if candidate.exists():
            violations.extend(audit_adapter_command_verbs_no_bare_success(candidate))
    # Assert
    assert violations == [], f"bare-success verbs remain: {violations}"


def test_adapter_no_bare_success_audit_fails_on_injected_verb_ut_3_30(tmp_path: Path) -> None:
    # Arrange
    injected = tmp_path / "injected_adapter.py"
    injected.write_text(
        "class InjectedAdapter:\n    def send_key(self, handle: str) -> None:\n        return None\n",
        encoding="utf-8",
    )
    # Act
    violations = audit_adapter_command_verbs_no_bare_success(injected)
    # Assert
    assert len(violations) == 1
    assert "injected_adapter.py" in violations[0]
    assert "send_key" in violations[0]


def test_adapter_no_bare_success_audit_excludes_query_verbs_ut_3_31(tmp_path: Path) -> None:
    # Arrange
    queries = tmp_path / "query_adapter.py"
    queries.write_text(
        "class QueryAdapter:\n"
        "    def is_alive(self, handle: str) -> bool:\n"
        "        return False\n"
        "    def enumerate_windows(self) -> list:\n"
        "        return []\n",
        encoding="utf-8",
    )
    # Act
    violations = audit_adapter_command_verbs_no_bare_success(queries)
    # Assert
    assert violations == []
