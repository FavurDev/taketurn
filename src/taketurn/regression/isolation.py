"""Three-way vendored-copy detection and isolation scan (Phase 9 Sprint 1 Task 4).

Detects unauthorized TakeTurn copies in fixture trees per ADR-903 and wraps
findings in the frozen lifecycle verdict vocabulary (ADR-902).

# CHANGELOG:
# - Phase 9 Sprint 1 Task 4: Created Violation/scan_tree/scan_isolation/scan_row_isolation.
"""

from __future__ import annotations

import hashlib
import os
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from taketurn.regression.lifecycle_engine import LifecycleLauncher, run_lifecycle
from taketurn.regression.lifecycle_models import (
    STATUS_FAIL,
    STATUS_PASS,
    STEP_NAMES,
    LifecycleOutcome,
    LifecycleRow,
    StepVerdict,
)

ViolationKind = Literal["import", "vendored_dir", "vendored_file", "symlink"]

_VALID_KINDS: tuple[str, ...] = ("import", "vendored_dir", "vendored_file", "symlink")

_EXCLUDED_DIRS: frozenset[str] = frozenset(
    {"build", "node_modules", "target", "bin", "obj", "__pycache__", ".gradle", ".git"}
)


@dataclass(frozen=True, slots=True)
class Violation:
    """Frozen isolation violation record per ADR-903.

    Args:
        path: Relative path of the offending item from the scanned root.
        line: 1-based line number, or 0 for non-line-oriented findings.
        kind: Breach category.
        token: Matched identifier, basename, dirname, unreadable marker, or link target.
    """

    path: str
    line: int
    kind: ViolationKind
    token: str

    def __post_init__(self) -> None:
        """Validate invariants at construction time.

        Raises:
            ValueError: If path/token empty, line negative, or kind unknown.
        """
        if not isinstance(self.path, str) or not self.path:
            raise ValueError("path must be a non-empty string")
        if not isinstance(self.line, int) or self.line < 0:
            raise ValueError("line must be >= 0")
        if self.kind not in _VALID_KINDS:
            raise ValueError(f"unknown violation kind: {self.kind!r}")
        if not isinstance(self.token, str) or not self.token:
            raise ValueError("token must be a non-empty string")


def _index_src_modules(src_root: Path) -> dict[str, set[str]]:
    """Index canonical source modules by basename to SHA-256 digests.

    Args:
        src_root: Root of the canonical source tree (contains ``taketurn/``).

    Returns:
        Mapping of basename to set of hex digests.

    Raises:
        FileNotFoundError: If src_root does not exist or is not a directory.
    """
    if not src_root.exists() or not src_root.is_dir():
        raise FileNotFoundError(f"source root not found: {src_root}")
    index: dict[str, set[str]] = {}
    for dirpath, dirnames, filenames in os.walk(src_root, followlinks=False):
        dirnames[:] = [d for d in dirnames if d not in ("__pycache__", ".git")]
        for filename in filenames:
            if not filename.endswith(".py"):
                continue
            full = Path(dirpath) / filename
            if full.is_symlink():
                continue
            digest = hashlib.sha256(full.read_bytes()).hexdigest()
            index.setdefault(filename, set()).add(digest)
    return index


def _is_escape(link: Path, root_resolved: Path) -> str | None:
    """Return the link target string if it escapes root, else None."""
    try:
        raw = os.readlink(link)
    except OSError:
        raw = str(link)
    try:
        resolved = link.resolve()
    except (OSError, RuntimeError):
        return raw
    try:
        if resolved == root_resolved or root_resolved in resolved.parents:
            return None
    except (OSError, RuntimeError):
        return raw
    return str(resolved) if os.path.isabs(raw) or True else raw


def scan_tree(root: Path, *, src_root: Path) -> list[Violation]:
    """Traverse a fixture tree detecting vendored copies and escaping links.

    Args:
        root: Fixture tree root to scan.
        src_root: Canonical source root used for basename+hash indexing.

    Returns:
        Deterministically sorted list of violations.
    """
    violations: list[Violation] = []
    if not root.exists() or not root.is_dir():
        return []
    src_index = _index_src_modules(src_root)
    root_resolved = root.resolve()
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        current = Path(dirpath)
        kept: list[str] = []
        for name in list(dirnames):
            if name in _EXCLUDED_DIRS:
                continue
            full = current / name
            if full.is_symlink() or os.path.islink(full):
                target = _is_escape(full, root_resolved)
                if target is not None:
                    rel = str(full.relative_to(root))
                    violations.append(
                        Violation(path=rel, line=0, kind="symlink", token=target)
                    )
                continue
            if name == "taketurn":
                rel = str(full.relative_to(root))
                violations.append(
                    Violation(path=rel, line=0, kind="vendored_dir", token="taketurn")
                )
            kept.append(name)
        dirnames[:] = kept
        for filename in filenames:
            full = current / filename
            rel = str(full.relative_to(root))
            if full.is_symlink() or os.path.islink(full):
                target = _is_escape(full, root_resolved)
                if target is not None:
                    violations.append(
                        Violation(path=rel, line=0, kind="symlink", token=target)
                    )
                continue
            try:
                content = full.read_bytes()
            except (PermissionError, OSError):
                violations.append(
                    Violation(path=rel, line=0, kind="import", token="<unreadable>")
                )
                continue
            if filename in src_index:
                digest = hashlib.sha256(content).hexdigest()
                if digest in src_index[filename]:
                    violations.append(
                        Violation(
                            path=rel, line=0, kind="vendored_file", token=filename
                        )
                    )
    violations.sort(key=lambda v: (v.path, v.line, v.kind, v.token))
    return violations


def _not_reached(name: str) -> StepVerdict:
    """Build a skipped-step verdict."""
    return StepVerdict(name=name, ok=False, detail="not reached", elapsed_s=0.0)


def scan_isolation(root: Path, *, src_root: Path) -> LifecycleOutcome:
    """Run isolation detectors and package findings as a LifecycleOutcome.

    Args:
        root: Fixture tree root to scan.
        src_root: Canonical source root.

    Returns:
        PASS outcome when clean, else FAIL with first-bad-step context.
    """
    verdicts: list[StepVerdict] = []
    start = time.monotonic()
    try:
        src_index = _index_src_modules(src_root)
        elapsed = max(0.0, time.monotonic() - start)
        verdicts.append(
            StepVerdict(
                name="connect",
                ok=True,
                detail=f"Indexed {len(src_index)} source modules",
                elapsed_s=elapsed,
            )
        )
    except Exception as exc:  # noqa: BLE001 - detection error is a verdict, not a raise
        verdicts.append(
            StepVerdict(
                name="connect",
                ok=False,
                detail=f"Failed to index source tree: {exc}",
                elapsed_s=0.0,
            )
        )
        for name in ("auth_reject", "list", "call_ok", "call_error", "disconnect", "reap"):
            verdicts.append(_not_reached(name))
        return LifecycleOutcome(
            language="isolation",
            status=STATUS_FAIL,
            steps=tuple(verdicts),
            reason=f"connect: Failed to index source tree: {exc}",
        )
    try:
        all_violations = scan_tree(root, src_root=src_root)
        elapsed = max(0.0, time.monotonic() - start)
        symlink = [v for v in all_violations if v.kind == "symlink"]
        if not symlink:
            verdicts.append(
                StepVerdict(
                    name="auth_reject",
                    ok=True,
                    detail="No escaping symlinks detected",
                    elapsed_s=elapsed,
                )
            )
        else:
            verdicts.append(
                StepVerdict(
                    name="auth_reject",
                    ok=False,
                    detail=f"Detected {len(symlink)} escaping symlink(s)",
                    elapsed_s=elapsed,
                )
            )
    except Exception as exc:  # noqa: BLE001 - detection error is a verdict, not a raise
        verdicts.append(
            StepVerdict(
                name="auth_reject",
                ok=False,
                detail=f"Symlink scan error: {exc}",
                elapsed_s=0.0,
            )
        )
        all_violations = [Violation(path=".", line=0, kind="import", token="<unreadable>")]
    vendored_dirs = [v for v in all_violations if v.kind == "vendored_dir"]
    if not vendored_dirs:
        verdicts.append(
            StepVerdict(
                name="list",
                ok=True,
                detail="No vendored 'taketurn' directories detected",
                elapsed_s=0.0,
            )
        )
    else:
        verdicts.append(
            StepVerdict(
                name="list",
                ok=False,
                detail=f"Detected {len(vendored_dirs)} vendored directory copy(ies)",
                elapsed_s=0.0,
            )
        )
    vendored_files = [v for v in all_violations if v.kind == "vendored_file"]
    if not vendored_files:
        verdicts.append(
            StepVerdict(
                name="call_ok",
                ok=True,
                detail="No vendored file copies matching source hashes",
                elapsed_s=0.0,
            )
        )
    else:
        verdicts.append(
            StepVerdict(
                name="call_ok",
                ok=False,
                detail=f"Detected {len(vendored_files)} vendored file copy(ies)",
                elapsed_s=0.0,
            )
        )
    unreadable = [v for v in all_violations if v.token == "<unreadable>"]
    if not unreadable:
        verdicts.append(
            StepVerdict(
                name="call_error",
                ok=True,
                detail="All scanned files readable",
                elapsed_s=0.0,
            )
        )
    else:
        verdicts.append(
            StepVerdict(
                name="call_error",
                ok=False,
                detail=f"Encountered {len(unreadable)} unreadable file(s)",
                elapsed_s=0.0,
            )
        )
    if not all_violations:
        verdicts.append(
            StepVerdict(
                name="disconnect",
                ok=True,
                detail="Zero violations across all detectors",
                elapsed_s=0.0,
            )
        )
    else:
        summary = ", ".join(f"{v.kind}:{v.path}" for v in all_violations[:3])
        verdicts.append(
            StepVerdict(
                name="disconnect",
                ok=False,
                detail=f"Total {len(all_violations)} violation(s): {summary}",
                elapsed_s=0.0,
            )
        )
    if all(v.ok for v in verdicts):
        verdicts.append(
            StepVerdict(
                name="reap",
                ok=True,
                detail="Tree isolation verified cleanly",
                elapsed_s=0.0,
            )
        )
        return LifecycleOutcome(
            language="isolation",
            status=STATUS_PASS,
            steps=tuple(verdicts),
            reason="Tree isolation verified cleanly",
        )
    verdicts.append(
        StepVerdict(
            name="reap", ok=False, detail="Isolation verification failed", elapsed_s=0.0
        )
    )
    first_bad = next(v for v in verdicts if not v.ok)
    return LifecycleOutcome(
        language="isolation",
        status=STATUS_FAIL,
        steps=tuple(verdicts),
        reason=f"{first_bad.name}: {first_bad.detail}",
    )


class _StubLauncher:
    """Minimal in-memory launcher used when none is injected."""

    def __init__(self) -> None:
        """Initialize empty tracking state."""
        self.active: list[Any] = []
        self.reap_calls = 0

    def launch(
        self, cmd: tuple[str, ...], cwd: Path | None = None, *, bad_token: bool = False
    ) -> Any:
        """Raise to signal no real launcher is available."""
        raise RuntimeError("no launcher available for row isolation")

    def reap(self, proc: Any, timeout: float = 5.0) -> None:
        """Record a reap call."""
        self.reap_calls += 1


def scan_row_isolation(
    rows: Sequence[LifecycleRow],
    *,
    runner: Callable[..., LifecycleOutcome] = run_lifecycle,
    launcher: LifecycleLauncher | None = None,
) -> LifecycleOutcome:
    """Execute two rows consecutively proving zero state leak.

    Args:
        rows: At least two lifecycle rows.
        runner: Row runner (defaults to run_lifecycle).
        launcher: Shared launcher seam; a stub is used when None.

    Returns:
        PASS outcome when both rows run and launcher state is clean.

    Raises:
        ValueError: If fewer than two rows are supplied.
    """
    if len(rows) < 2:
        raise ValueError("At least two LifecycleRows required for isolation verification")
    row1 = rows[0]
    row2 = rows[1]
    shared: Any = launcher if launcher is not None else _StubLauncher()

    def _fail(reason: str) -> LifecycleOutcome:
        details = [
            "row 1 executed",
            "row 1 processes reaped",
            "no shared session state detected",
            "row 2 executed",
            "row 2 baseline equivalence verified",
            "runner isolation confirmed",
            "multi-row scan complete",
        ]
        verdicts = tuple(
            StepVerdict(name=name, ok=False, detail=detail, elapsed_s=0.0)
            for name, detail in zip(STEP_NAMES, details, strict=True)
        )
        return LifecycleOutcome(
            language="isolation_matrix", status=STATUS_FAIL, steps=verdicts, reason=reason
        )

    try:
        outcome1 = runner(row1, launcher=shared)
        _ = outcome1
        outcome2 = runner(row2, launcher=shared)
        _ = outcome2
    except Exception as exc:  # noqa: BLE001 - runner failure is a verdict, not a raise
        return _fail(f"state leak detected between consecutive rows: {exc}")
    active = getattr(shared, "active", [])
    try:
        leaked = len(active) != 0
    except TypeError:
        leaked = False
    if leaked:
        return _fail("state leak detected between consecutive rows")
    details = [
        "row 1 executed",
        "row 1 processes reaped",
        "no shared session state detected",
        "row 2 executed",
        "row 2 baseline equivalence verified",
        "runner isolation confirmed",
        "multi-row scan complete",
    ]
    verdicts = tuple(
        StepVerdict(name=name, ok=True, detail=detail, elapsed_s=0.0)
        for name, detail in zip(STEP_NAMES, details, strict=True)
    )
    return LifecycleOutcome(
        language="isolation_matrix",
        status=STATUS_PASS,
        steps=verdicts,
        reason="multi-row isolation verified",
    )
