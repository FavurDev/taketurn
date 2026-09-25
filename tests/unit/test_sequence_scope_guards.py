"""Sequence AST scope guard + frozen-substrate hash manifest (Phase 6 Sprint 1 Task 7, VC-1.10).

Structural proof that the executor dispatches only through existing services and
never forks the substrate (ADR-604). Headless, unmarked, stdlib ast + hashlib
only — no subprocess, no git, no nested pytest (C-12).

Checks:
1. Import allow-list over src/taketurn/sequence/**.
2. Forbidden constructions (asyncio.Lock/Queue/Semaphore/Condition/Event,
   time.sleep, threading.Thread, eval/exec/compile, .release() on SessionTarget
   names, private registry/runtime attribute access).
3. Dispatch closure: only dispatch.py may call execute_async, InstrumentService
   methods or clock.sleep_ms.
4. Frozen-substrate manifest: LF-normalized SHA-256 of each frozen file equals
   tests/unit/data/phase6_frozen_manifest.json (pinned at 32d7937), with the
   three pre-authorized reason entries (session.py, errors.py, service.py).
5. Examples private-access scan lives in test_examples_private_access.py (Task 3).
"""

# CHANGELOG:
# - Phase 6 Sprint 1 Task 7: Created the sequence scope guard suite and the
#   frozen-file hash manifest pinned at 32d7937 per ADR-604.

from __future__ import annotations

import ast
import hashlib
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SEQUENCE_DIR = ROOT / "src" / "taketurn" / "sequence"
MANIFEST_PATH = Path(__file__).resolve().parent / "data" / "phase6_frozen_manifest.json"

# ADR-604 allow-set: stdlib roots and project modules the sequence package may import.
STDLIB_ALLOW = frozenset(
    {
        "asyncio",
        "dataclasses",
        "typing",
        "collections.abc",
        "secrets",
        "threading",
        "datetime",
        "re",
        "copy",
        "pathlib",
        "enum",
        "types",
        "contextlib",
        "__future__",
    }
)
PROJECT_ALLOW = frozenset(
    {
        "taketurn.errors",
        "taketurn.models",
        "taketurn.timing",
        "taketurn.session",
        "taketurn.concurrency",
        "taketurn.runtime",
        "taketurn.artifacts",
        "taketurn._logging",
        "taketurn.instrument.service",
        "taketurn.instrument.models",
    }
)

FORBIDDEN_CONSTRUCTIONS = frozenset({"Lock", "Queue", "Semaphore", "Condition", "Event"})
FORBIDDEN_BUILTINS = frozenset({"eval", "exec", "compile"})
# Attribute names that must never be accessed on a non-self object (private
# registry/runtime surface, ADR-604 check 2).
FORBIDDEN_PRIVATE_ATTRS = frozenset({"_coordinated_execute", "_ledgers", "_sessions", "_runtime"})
# Names that bind a SessionTarget-like object; .release() on them is forbidden (C-11).
TARGET_LIKE_NAMES = frozenset({"target", "session_target", "sut", "window_target"})

# Effectful service/Clock methods that only dispatch.py may call (check 3).
DISPATCH_ONLY_METHODS = frozenset(
    {"execute_async", "sleep_ms", "call", "list_tools", "list_resources", "read"}
)

FROZEN_DIRS = (
    "src/taketurn/window",
    "src/taketurn/instrument/providers",
    "src/taketurn/instrument/ttic",
)
FROZEN_FILES = (
    "src/taketurn/timing.py",
    "src/taketurn/concurrency.py",
    "src/taketurn/instrument/models.py",
)


def _sequence_modules() -> dict[str, ast.Module]:
    """Parse every module under src/taketurn/sequence/** keyed by file name."""
    modules: dict[str, ast.Module] = {}
    for path in sorted(SEQUENCE_DIR.rglob("*.py")):
        key = path.relative_to(SEQUENCE_DIR).as_posix()
        modules[key] = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    assert modules, "sequence package not found"
    return modules


def _dotted_name(node: ast.expr) -> str | None:
    """Render a Name/Attribute chain as a dotted string, or None."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted_name(node.value)
        return f"{base}.{node.attr}" if base is not None else None
    return None


def _collect_imports(tree: ast.Module) -> list[tuple[str, int, int]]:
    """Return (module, level, lineno) for every import statement in the tree."""
    found: list[tuple[str, int, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append((alias.name, 0, node.lineno))
        elif isinstance(node, ast.ImportFrom):
            found.append((node.module or "", node.level, node.lineno))
    return found


def _is_self_attr(node: ast.Attribute) -> bool:
    return isinstance(node.value, ast.Name) and node.value.id == "self"


def _lf_sha256(path: Path) -> str:
    """LF-normalized SHA-256 (TD-528 lesson: CRLF checkouts must not fail)."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _frozen_paths() -> list[Path]:
    """Every frozen-substrate file the manifest must cover (C-1..C-4)."""
    paths: list[Path] = []
    for rel in FROZEN_DIRS:
        paths.extend(sorted((ROOT / rel).rglob("*.py")))
    for rel in FROZEN_FILES:
        paths.append(ROOT / rel)
    return paths


class TestImportAllowList:
    """Check 1: every import in sequence/** resolves into the allow-set."""

    def test_sequence_imports_are_allowed(self) -> None:
        violations: list[str] = []
        for key, tree in _sequence_modules().items():
            for module, level, lineno in _collect_imports(tree):
                if level > 0:
                    continue  # intra-package relative imports are always fine
                if module == "taketurn.sequence" or module.startswith("taketurn.sequence."):
                    continue
                allowed = (
                    module in STDLIB_ALLOW
                    or module in PROJECT_ALLOW
                    or any(
                        module == allowed or module.startswith(allowed + ".")
                        for allowed in PROJECT_ALLOW
                    )
                )
                if not allowed:
                    violations.append(f"{key}:{lineno}: import {module!r}")
        assert not violations, "disallowed imports in sequence/:\n" + "\n".join(violations)


class TestForbiddenConstructions:
    """Check 2: no forbidden calls or private attribute accesses in sequence/**."""

    def test_no_asyncio_primitives_time_sleep_threads_or_eval(self) -> None:
        violations: list[str] = []
        for key, tree in _sequence_modules().items():
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = _dotted_name(node.func) or ""
                parts = name.split(".")
                head = parts[0]
                tail = parts[-1]
                if head == "asyncio" and tail in FORBIDDEN_CONSTRUCTIONS:
                    violations.append(f"{key}:{node.lineno}: asyncio.{tail}(...)")
                if head == "time" and tail == "sleep":
                    violations.append(f"{key}:{node.lineno}: time.sleep(...)")
                if head == "threading" and tail == "Thread":
                    violations.append(f"{key}:{node.lineno}: threading.Thread(...)")
                if head in FORBIDDEN_BUILTINS:
                    violations.append(f"{key}:{node.lineno}: {head}(...)")
        assert not violations, "forbidden constructions in sequence/:\n" + "\n".join(violations)

    def test_no_target_release_calls(self) -> None:
        violations: list[str] = []
        for key, tree in _sequence_modules().items():
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                func = node.func
                if (
                    isinstance(func, ast.Attribute)
                    and func.attr == "release"
                    and isinstance(func.value, ast.Name)
                    and func.value.id in TARGET_LIKE_NAMES
                ):
                    violations.append(f"{key}:{node.lineno}: {func.value.id}.release()")
        assert not violations, "SessionTarget.release() calls in sequence/:\n" + "\n".join(
            violations
        )

    def test_no_private_registry_or_runtime_attribute_access(self) -> None:
        violations: list[str] = []
        for key, tree in _sequence_modules().items():
            for node in ast.walk(tree):
                if not isinstance(node, ast.Attribute):
                    continue
                if node.attr in FORBIDDEN_PRIVATE_ATTRS and not _is_self_attr(node):
                    violations.append(f"{key}:{node.lineno}: access to .{node.attr}")
        assert not violations, "private attribute accesses in sequence/:\n" + "\n".join(violations)


class TestDispatchClosure:
    """Check 3: only dispatch.py may call execute_async, InstrumentService methods or clock.sleep_ms."""

    def test_effectful_calls_only_in_dispatch_py(self) -> None:
        violations: list[str] = []
        for key, tree in _sequence_modules().items():
            if key == "dispatch.py":
                continue
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = _dotted_name(node.func) or ""
                tail = name.split(".")[-1]
                # self.<attr> accesses are intra-object; the forbidden names are
                # private seams and never legitimate method names here.
                if tail in DISPATCH_ONLY_METHODS and not name.startswith("self."):
                    violations.append(f"{key}:{node.lineno}: call {name}(...)")
        assert not violations, "effectful calls outside dispatch.py:\n" + "\n".join(violations)

    def test_dispatch_py_references_only_public_services(self) -> None:
        """dispatch.py must reach services only through its own stored handles.

        self._sessions / self._instrument / self._clock are the dispatcher's own
        handles (set in __init__ from injected services); the forbidden pattern
        is reaching a *foreign* object's private seams. self.<attr> is therefore
        exempt, mirroring the check-2 exemption.
        """
        tree = _sequence_modules()["dispatch.py"]
        violations: list[str] = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Attribute):
                continue
            if node.attr in FORBIDDEN_PRIVATE_ATTRS and not _is_self_attr(node):
                violations.append(f"dispatch.py:{node.lineno}: .{node.attr}")
        assert not violations, "private seams in dispatch.py:\n" + "\n".join(violations)


class TestFrozenSubstrateManifest:
    """Check 4: LF-normalized SHA-256 of each frozen file equals the manifest."""

    @staticmethod
    def _load_manifest() -> tuple[str, list[dict[str, str]]]:
        data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        assert isinstance(data, dict)
        pinned_at = data["pinned_at"]
        files = data["files"]
        assert isinstance(files, list)
        assert all(isinstance(e, dict) for e in files)
        return pinned_at, files  # type: ignore[no-any-return]

    def test_manifest_exists_and_is_pinned(self) -> None:
        pinned_at, files = self._load_manifest()
        assert pinned_at == "32d7937"
        assert len(files) >= 30

    def test_frozen_files_match_manifest(self) -> None:
        _, files = self._load_manifest()
        by_path = {e["path"]: e for e in files}
        for path in _frozen_paths():
            rel = path.relative_to(ROOT).as_posix()
            assert rel in by_path, f"frozen file missing from manifest: {rel}"
            assert _lf_sha256(path) == by_path[rel]["sha256"], f"frozen file changed: {rel}"

    def test_manifest_covers_exactly_the_frozen_set(self) -> None:
        """No stale or extra entries: manifest paths == frozen paths + 3 authorized."""
        _, files = self._load_manifest()
        manifest_paths = {e["path"] for e in files}
        frozen = {p.relative_to(ROOT).as_posix() for p in _frozen_paths()}
        authorized = {
            "src/taketurn/session.py",
            "src/taketurn/errors.py",
            "src/taketurn/instrument/service.py",
        }
        assert manifest_paths == frozen | authorized, (
            f"manifest drift: extra={sorted(manifest_paths - frozen - authorized)} "
            f"missing={sorted(frozen | authorized - manifest_paths)}"
        )

    def test_preauthorized_entries_carry_reasons(self) -> None:
        _, files = self._load_manifest()
        with_reason = {e["path"]: e.get("reason", "") for e in files if e.get("reason")}
        assert set(with_reason) == {
            "src/taketurn/session.py",
            "src/taketurn/errors.py",
            "src/taketurn/instrument/service.py",
        }, f"unexpected reason entries: {sorted(with_reason)}"
        assert "ADR-604" in with_reason["src/taketurn/session.py"]
        assert "ADR-603" in with_reason["src/taketurn/errors.py"]
        assert "ADR-610" in with_reason["src/taketurn/instrument/service.py"]

    def test_manifest_paths_are_unique(self) -> None:
        _, files = self._load_manifest()
        paths = [e["path"] for e in files]
        assert len(paths) == len(set(paths)), "duplicate paths in manifest"


class TestGuardSuiteIsHeadless:
    """This guard suite spawns no subprocess, git or pytest (C-12)."""

    def test_guard_source_imports_only_ast_hashlib_stdlib(self) -> None:
        source = Path(__file__).read_text(encoding="utf-8")
        tree = ast.parse(source)
        imported: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add(node.module or "")
        forbidden = {"subprocess", "os", "sys", "pytest.main"}
        assert not (imported & forbidden), f"forbidden imports: {imported & forbidden}"


@pytest.mark.parametrize("module_key", sorted(_sequence_modules()))
def test_module_parses_cleanly(module_key: str) -> None:
    """Every sequence module parses under ast (sanity for the scans above)."""
    assert _sequence_modules()[module_key] is not None
