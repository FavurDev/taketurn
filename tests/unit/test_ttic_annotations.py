"""Red-phase AST audit for TD-005 probe sketch annotations.

Verifies every function/method in probes/ttic/client_sketch.py and
probes/ttic/listener_sketch.py carries complete parameter and return
type annotations. Headless, deterministic, Arrange-Act-Assert; AST only.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLIENT_SKETCH = ROOT / "probes" / "ttic" / "client_sketch.py"
LISTENER_SKETCH = ROOT / "probes" / "ttic" / "listener_sketch.py"

BARE_GENERICS = {"dict", "list", "set", "tuple"}


def _is_bare_generic(node: ast.AST | None) -> bool:
    # Arrange/Act: inspect the annotation node.
    # Assert: True only for bare `dict`/`list`/`set`/`tuple` names.
    return isinstance(node, ast.Name) and node.id in BARE_GENERICS


def verify_node_annotations(
    func_node: ast.FunctionDef | ast.AsyncFunctionDef, file_name: str
) -> list[str]:
    """Collect annotation violations for one function node."""
    violations: list[str] = []
    # Arrange: node under check.
    # Act: inspect returns and each argument annotation.
    if func_node.returns is None:
        violations.append(f"Missing return annotation on function {func_node.name} in {file_name}")
    for arg in (
        list(func_node.args.posonlyargs)
        + list(func_node.args.args)
        + list(func_node.args.kwonlyargs)
    ):
        if arg.arg in ("self", "cls"):
            continue
        if arg.annotation is None:
            violations.append(
                f"Missing type annotation on param {arg.arg} of function {func_node.name} in {file_name}"
            )
        elif _is_bare_generic(arg.annotation):
            violations.append(
                f"Bare generic annotation on param {arg.arg} of function {func_node.name} in {file_name}"
            )
    if func_node.args.vararg is not None and func_node.args.vararg.annotation is None:
        violations.append(
            f"Missing type annotation on *{func_node.args.vararg.arg} in {func_node.name}"
        )
    if func_node.args.kwarg is not None and func_node.args.kwarg.annotation is None:
        violations.append(
            f"Missing type annotation on **{func_node.args.kwarg.arg} in {func_node.name}"
        )
    if func_node.returns is not None and _is_bare_generic(func_node.returns):
        violations.append(
            f"Bare generic return annotation on function {func_node.name} in {file_name}"
        )
    return violations


def _audit_file(path: Path) -> list[str]:
    # Arrange: read and parse the sketch source.
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    # Act: walk all function nodes including nested functions and methods.
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            violations.extend(verify_node_annotations(node, path.name))
    # Assert: caller asserts on the returned list.
    return violations


def test_client_sketch_ast_annotations_complete() -> None:
    # Arrange: parse probes/ttic/client_sketch.py via ast.parse.
    # Act: extract all FunctionDef/AsyncFunctionDef nodes and check annotations.
    violations = _audit_file(CLIENT_SKETCH)
    # Assert: zero violations; key helpers fully annotated.
    assert violations == [], "Annotation violations:\n" + "\n".join(violations)


def test_listener_sketch_ast_annotations_complete() -> None:
    # Arrange: parse probes/ttic/listener_sketch.py via ast.parse.
    # Act: extract all FunctionDef/AsyncFunctionDef nodes and check annotations.
    violations = _audit_file(LISTENER_SKETCH)
    # Assert: zero violations; key helpers fully annotated.
    assert violations == [], "Annotation violations:\n" + "\n".join(violations)


def test_ast_checker_rejects_unannotated_dummy_function() -> None:
    # Arrange: synthetic AST of a function missing param and return annotations.
    tree = ast.parse("def dummy(a, b: int):\n    pass\n")
    func_node = tree.body[0]
    assert isinstance(func_node, ast.FunctionDef)
    # Act: run the checker on the synthetic node.
    violations = verify_node_annotations(func_node, "dummy.py")
    # Assert: violations identify the missing param and return annotations.
    assert any("param a" in v for v in violations)
    assert any("return annotation" in v for v in violations)
