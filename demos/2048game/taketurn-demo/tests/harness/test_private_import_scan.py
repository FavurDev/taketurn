"""AST private-import scan and shared-parser regression (Phase 4 Sprint 2 Task 1, AC-2, AC-4).

Scans harness/, scripts/, and tests/harness/ for private taketurn imports,
non-exported taketurn submodule imports, private attribute access on
taketurn-origin bindings, and forbidden harness -> tests imports.
Limitation: dynamic getattr(obj, "_x") with a string literal is not detected.
"""

from __future__ import annotations

import ast
from pathlib import Path

DEMO_ROOT = Path(__file__).resolve().parents[2]
HARNESS_ROOT = DEMO_ROOT / "harness"
SCRIPTS_ROOT = DEMO_ROOT / "scripts"
TESTS_HARNESS_ROOT = DEMO_ROOT / "tests" / "harness"
TESTS_GENERATED_ROOT = DEMO_ROOT / "tests" / "generated"
PUBLIC_TAKETURN_MODULES = ("errors", "models", "instrument", "window", "timing", "regression")


def iter_source_files(root: Path) -> list[Path]:
    """Return all Python source files under root in sorted order."""
    if not root.exists():
        return []
    return sorted(root.rglob("*.py"))


def _root_name(expr: ast.expr) -> str | None:
    """Walk an Attribute/Subscript/Call chain down to the leftmost Name id."""
    current: ast.expr = expr
    while True:
        if isinstance(current, ast.Name):
            return current.id
        if isinstance(current, ast.Attribute):
            current = current.value
        elif isinstance(current, ast.Call):
            current = current.func
        elif isinstance(current, ast.Subscript):
            current = current.value
        else:
            return None


def _collect_taketurn_names(tree: ast.Module) -> set[str]:
    """Collect names bound to taketurn-origin modules, exports, or derived values."""
    taketurn_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "taketurn":
                    taketurn_names.add(alias.asname or "taketurn")
                elif alias.name.startswith("taketurn."):
                    taketurn_names.add(alias.asname or alias.name.split(".", 1)[0])
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if mod == "taketurn" or mod.startswith("taketurn."):
                for alias in node.names:
                    taketurn_names.add(alias.asname or alias.name)

    changed = True
    while changed:
        changed = False
        for node in ast.walk(tree):
            target_name: str | None = None
            value_expr: ast.expr | None = None
            if (
                isinstance(node, ast.Assign)
                and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)
            ):
                target_name = node.targets[0].id
                value_expr = node.value
            elif (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and node.value is not None
            ):
                target_name = node.target.id
                value_expr = node.value
            if target_name is not None and value_expr is not None:
                root = _root_name(value_expr)
                if root in taketurn_names and target_name not in taketurn_names:
                    taketurn_names.add(target_name)
                    changed = True
    return taketurn_names


def _check_module_name(
    module_name: str,
    lineno: int,
    display_path: str,
    *,
    in_harness_tree: bool,
) -> list[str]:
    """Check one imported module path against rules R1, R2, and R5."""
    found: list[str] = []
    if module_name == "taketurn" or module_name.startswith("taketurn."):
        segments = module_name.split(".")
        if len(segments) > 1 and segments[1].startswith("_"):
            found.append(f"{display_path}:{lineno}: private taketurn module import: {module_name}")
        elif len(segments) > 1 and segments[1] not in PUBLIC_TAKETURN_MODULES:
            found.append(
                f"{display_path}:{lineno}: non-exported taketurn submodule import: {module_name}"
            )
        elif len(segments) > 2 and segments[1] == "regression":
            found.append(
                f"{display_path}:{lineno}: non-exported taketurn submodule import: {module_name}"
            )
    if in_harness_tree and (module_name == "tests" or module_name.startswith("tests.")):
        found.append(f"{display_path}:{lineno}: harness must not import tests: {module_name}")
    return found


def scan_source(source_text: str, display_path: str, *, in_harness_tree: bool) -> list[str]:
    """Scan Python source text and return sorted violation strings."""
    try:
        tree = ast.parse(source_text, filename=display_path)
    except SyntaxError as exc:
        return [f"{display_path}:1: syntax error: {exc.msg}"]

    taketurn_names = _collect_taketurn_names(tree)
    violations: list[tuple[int, str]] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                for msg in _check_module_name(
                    alias.name, node.lineno, display_path, in_harness_tree=in_harness_tree
                ):
                    violations.append((node.lineno, msg))
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            for msg in _check_module_name(
                mod, node.lineno, display_path, in_harness_tree=in_harness_tree
            ):
                violations.append((node.lineno, msg))
            if mod == "taketurn":
                for alias in node.names:
                    if alias.name.startswith("_"):
                        violations.append(
                            (
                                node.lineno,
                                f"{display_path}:{node.lineno}: private taketurn name import: {alias.name}",
                            )
                        )
        elif isinstance(node, ast.Attribute):
            attr = node.attr
            is_dunder = attr.startswith("__") and attr.endswith("__")
            if attr.startswith("_") and not is_dunder:
                root = _root_name(node.value)
                if root in taketurn_names:
                    violations.append(
                        (
                            node.lineno,
                            f"{display_path}:{node.lineno}: private attribute access on taketurn object: {attr}",
                        )
                    )

    violations.sort(key=lambda item: item[0])
    return [msg for _, msg in violations]


def scan_tree(root: Path, *, in_harness_tree: bool) -> list[str]:
    """Scan every Python file under root and return flattened violations."""
    all_violations: list[str] = []
    for path in iter_source_files(root):
        try:
            display = str(path.relative_to(DEMO_ROOT))
        except ValueError:
            display = str(path)
        try:
            source = path.read_text(encoding="utf-8")
        except OSError as exc:
            all_violations.append(f"{display}:1: unreadable file: {exc}")
            continue
        all_violations.extend(scan_source(source, display, in_harness_tree=in_harness_tree))
    return all_violations


def test_scan_passes_on_harness_tree() -> None:
    # Arrange / Act
    scanned = iter_source_files(HARNESS_ROOT)
    violations = scan_tree(HARNESS_ROOT, in_harness_tree=True)
    # Assert
    assert len(scanned) >= 5
    assert violations == []


def test_scan_passes_on_scripts_tree() -> None:
    # Arrange / Act
    violations = scan_tree(SCRIPTS_ROOT, in_harness_tree=False)
    # Assert
    assert violations == []


def test_scan_passes_on_tests_harness_tree() -> None:
    # Arrange / Act
    scanned = iter_source_files(TESTS_HARNESS_ROOT)
    violations = scan_tree(TESTS_HARNESS_ROOT, in_harness_tree=False)
    # Assert
    assert len(scanned) >= 5
    assert violations == []


def test_scan_fails_on_seeded_private_module_import(tmp_path: Path) -> None:
    # Arrange
    fixture = tmp_path / "seeded.py"
    fixture.write_text("from taketurn._logging import get_logger\n", encoding="utf-8")
    # Act
    violations = scan_source(
        fixture.read_text(encoding="utf-8"), str(fixture), in_harness_tree=False
    )
    # Assert
    assert len(violations) == 1
    assert str(fixture) in violations[0]
    assert "taketurn._logging" in violations[0]
    assert ":1:" in violations[0]


def test_scan_fails_on_seeded_non_exported_submodule_import(tmp_path: Path) -> None:
    # Arrange
    fixture = tmp_path / "seeded_sub.py"
    fixture.write_text("from taketurn.session import SessionRegistry\n", encoding="utf-8")
    # Act
    violations = scan_source(
        fixture.read_text(encoding="utf-8"), str(fixture), in_harness_tree=False
    )
    # Assert
    assert len(violations) == 1
    assert str(fixture) in violations[0]
    assert "taketurn.session" in violations[0]


def test_scan_fails_on_seeded_private_from_import(tmp_path: Path) -> None:
    # Arrange
    fixture = tmp_path / "seeded_from.py"
    fixture.write_text("from taketurn import _logging\n", encoding="utf-8")
    # Act
    violations = scan_source(
        fixture.read_text(encoding="utf-8"), str(fixture), in_harness_tree=False
    )
    # Assert
    assert len(violations) == 1
    assert "_logging" in violations[0]


def test_scan_fails_on_seeded_private_attribute_access(tmp_path: Path) -> None:
    # Arrange
    fixture = tmp_path / "seeded_attr.py"
    fixture.write_text(
        'import taketurn\nturn = taketurn.TakeTurn(storage_root="x")\n_ = turn._session\n',
        encoding="utf-8",
    )
    # Act
    violations = scan_source(
        fixture.read_text(encoding="utf-8"), str(fixture), in_harness_tree=False
    )
    # Assert
    assert len(violations) == 1
    assert "_session" in violations[0]
    assert ":3:" in violations[0]


def test_scan_allows_public_imports(tmp_path: Path) -> None:
    # Arrange
    fixture = tmp_path / "public_only.py"
    fixture.write_text(
        "from taketurn import TakeTurn\n"
        "from taketurn.errors import TakeTurnError\n"
        "from taketurn.instrument.models import HttpEndpoint\n"
        'turn = TakeTurn(storage_root="x")\n'
        'turn.window.find_windows(title_contains="Favur 2048")\n',
        encoding="utf-8",
    )
    # Act
    violations = scan_source(
        fixture.read_text(encoding="utf-8"), str(fixture), in_harness_tree=False
    )
    # Assert
    assert violations == []


def test_scan_flags_harness_importing_tests(tmp_path: Path) -> None:
    # Arrange
    fixture = tmp_path / "harness_bad.py"
    fixture.write_text("from tests.conformance._launch import launch_game\n", encoding="utf-8")
    source = fixture.read_text(encoding="utf-8")
    # Act
    in_harness = scan_source(source, str(fixture), in_harness_tree=True)
    outside_harness = scan_source(source, str(fixture), in_harness_tree=False)
    # Assert
    assert len(in_harness) == 1
    assert "tests.conformance._launch" in in_harness[0]
    assert outside_harness == []


def test_scan_ignores_string_literals(tmp_path: Path) -> None:
    # Arrange
    fixture = tmp_path / "strings.py"
    fixture.write_text('text = "from taketurn._logging import get_logger"\n', encoding="utf-8")
    # Act
    violations = scan_source(
        fixture.read_text(encoding="utf-8"), str(fixture), in_harness_tree=False
    )
    # Assert
    assert violations == []


def test_conformance_launcher_uses_shared_parser() -> None:
    # Arrange
    launch_path = DEMO_ROOT / "tests" / "conformance" / "_launch.py"
    source = launch_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(launch_path))
    # Act
    has_shared_import = any(
        isinstance(node, ast.ImportFrom)
        and node.module == "harness.portline"
        and any(alias.name == "parse_port_line" for alias in node.names)
        for node in ast.walk(tree)
    )
    assigned_names = {
        target.id
        for node in tree.body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    function_names = {node.name for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)}
    # Assert
    assert has_shared_import is True, "_launch.py must import parse_port_line from harness.portline"
    assert (
        "PORT_LINE_PATTERN" not in assigned_names
    ), "PORT_LINE_PATTERN must be removed from _launch.py"
    assert "re.compile(" not in source, "_launch.py must not compile a duplicate port regex"
    assert "parse_port_line" not in function_names
    assert "_parse_port_line" not in function_names


def test_scan_passes_on_tests_generated_tree() -> None:
    """T11: tests/generated/ contains conftest + three generated modules and has zero private imports."""
    # Arrange / Act
    scanned = iter_source_files(TESTS_GENERATED_ROOT)
    names = {path.name for path in scanned}
    violations = scan_tree(TESTS_GENERATED_ROOT, in_harness_tree=False)
    # Assert
    assert "conftest.py" in names
    assert "test_regress_double_merge.py" in names
    assert "test_regress_undo_score.py" in names
    assert "test_regress_achievement.py" in names
    assert violations == []


def test_scan_fails_on_seeded_private_import_in_generated(tmp_path: Path) -> None:
    """T12: seeded private taketurn import in a generated module is flagged."""
    # Arrange
    fixture = tmp_path / "seeded_generated.py"
    fixture.write_text("from taketurn._logging import get_logger\n", encoding="utf-8")
    # Act
    violations = scan_source(
        fixture.read_text(encoding="utf-8"), str(fixture), in_harness_tree=False
    )
    # Assert
    assert len(violations) == 1
    assert "taketurn._logging" in violations[0]


def test_scan_flags_non_exported_regression_submodule() -> None:
    """T13: non-exported taketurn.regression.emitter submodule is flagged."""
    # Arrange
    source = "from taketurn.regression.emitter import GENERATOR_VERSION\n"
    # Act
    violations = scan_source(source, "seeded_emitter.py", in_harness_tree=False)
    # Assert
    assert len(violations) == 1
    assert "taketurn.regression.emitter" in violations[0]
