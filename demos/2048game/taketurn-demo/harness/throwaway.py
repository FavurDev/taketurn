"""Throwaway patched game builds for the taketurn-demo harness (ADR-506). Stdlib only.

Copies ``demos/2048game/src/`` into an OS temp directory outside the repository,
normalises copied ``*.py`` files to LF, validates and applies one regression patch
via ``git apply``, and yields a :class:`BuildContext` whose ``config`` points at the
throwaway copy. Shipped builds yield the caller's config unchanged and create nothing.
"""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import logging
import shutil
import tempfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from harness.config import HarnessConfig
from harness.errors import HarnessError
from harness.gitcmd import GitMissingError, run_git

SHIPPED_BUILD_ID: str = "shipped"

PATCH_FILES: Mapping[str, str] = MappingProxyType(
    {
        "patch-1": "01-double-merge.diff",
        "patch-2": "02-undo-score-not-restored.diff",
        "patch-3": "03-achievement-never-fires.diff",
    }
)

_LOGGER = logging.getLogger("harness.throwaway")
_DEFAULT_REGRESSIONS_DIR: Path = Path(__file__).resolve().parent.parent / "regressions"

GitRunner = Callable[[Sequence[str], Path], tuple[int, str, str]]


class ThrowawayBuildError(HarnessError):
    """Failure preparing or patching a throwaway game build."""


@dataclass(frozen=True, kw_only=True)
class BuildContext:
    """Immutable descriptor of the game build yielded by :func:`prepare_build`."""

    build_id: str
    config: HarnessConfig
    root: Path
    patch_path: Path | None
    patch_sha256: str | None
    kept: bool


def _find_repo_root(start: Path) -> Path | None:
    """Walk up from resolved ``start`` to the first ancestor containing ``.git``."""
    candidate = start
    while True:
        if (candidate / ".git").exists():
            return candidate
        parent = candidate.parent
        if parent == candidate:
            return None
        candidate = parent


def _is_inside(path: Path, root: Path) -> bool:
    """Return True when resolved ``path`` equals ``root`` or lies beneath it."""
    return path == root or root in path.parents


def _normalise_lf(src_root: Path) -> None:
    """Convert CRLF line endings to LF in every ``*.py`` file under ``src_root``."""
    for file_path in src_root.rglob("*.py"):
        if not file_path.is_file():
            continue
        data = file_path.read_bytes()
        normalised = data.replace(b"\r\n", b"\n")
        if normalised != data:
            file_path.write_bytes(normalised)


def _discard_copy(root: Path) -> None:
    """Best-effort removal of ``root``; logs a warning on ``OSError`` and never raises."""
    try:
        shutil.rmtree(root)
    except OSError as exc:
        _LOGGER.warning("failed to remove throwaway copy %s: %s", root, exc)


def _git_runner(argv: Sequence[str], cwd: Path) -> tuple[int, str, str]:
    """Run one bounded git command with ``cwd`` as working directory."""
    completed = run_git(argv, cwd=cwd)
    return completed.returncode, completed.stdout, completed.stderr


@contextlib.contextmanager
def prepare_build(
    config: HarnessConfig,
    build_id: str,
    *,
    keep: bool = False,
    regressions_dir: Path | None = None,
    _run: GitRunner | None = None,
) -> Iterator[BuildContext]:
    """Prepare either the shipped game build or a patched throwaway copy.

    Args:
        config: Base harness configuration pointing at the shipped game root.
        build_id: ``"shipped"`` or a patch identifier in :data:`PATCH_FILES`.
        keep: When True, retain the throwaway copy after the context exits.
        regressions_dir: Optional directory containing the regression ``.diff`` files.
            Defaults to ``demos/2048game/taketurn-demo/regressions``.
        _run: Optional injectable git runner ``(argv, cwd) -> (returncode, stdout, stderr)``.

    Yields:
        :class:`BuildContext` with ``config.game_root`` pointing at the active build root.

    Raises:
        ThrowawayBuildError: With reason ``unknown_build``, ``patch_missing``,
            ``inside_repo``, ``copy_failed``, ``git_missing``, ``apply_check_failed``,
            or ``apply_failed``.
    """
    if build_id == SHIPPED_BUILD_ID:
        yield BuildContext(
            build_id=SHIPPED_BUILD_ID,
            config=config,
            root=config.game_root,
            patch_path=None,
            patch_sha256=None,
            kept=False,
        )
        return

    patch_filename = PATCH_FILES.get(build_id)
    if patch_filename is None:
        raise ThrowawayBuildError(
            f"unknown build id: {build_id}",
            reason="unknown_build",
        )

    patch_dir = regressions_dir if regressions_dir is not None else _DEFAULT_REGRESSIONS_DIR
    patch_path = (Path(patch_dir) / patch_filename).resolve()

    if not patch_path.is_file():
        raise ThrowawayBuildError(
            f'patch file not found: "{patch_path}"',
            reason="patch_missing",
        )

    try:
        patch_bytes = patch_path.read_bytes()
    except OSError as exc:
        raise ThrowawayBuildError(
            f'patch file unreadable: "{patch_path}": {exc}',
            reason="patch_missing",
        ) from exc
    patch_sha256 = hashlib.sha256(patch_bytes).hexdigest()

    repo_root = _find_repo_root(config.game_root.resolve())
    temp_parent = Path(tempfile.gettempdir()).resolve()
    if repo_root is not None and _is_inside(temp_parent, repo_root):
        raise ThrowawayBuildError(
            f'throwaway temp root resolves inside the repository: "{temp_parent}"',
            reason="inside_repo",
        )

    copy_root = Path(tempfile.mkdtemp(prefix="tt-build-")).resolve()
    if repo_root is not None and _is_inside(copy_root, repo_root):
        _discard_copy(copy_root)
        raise ThrowawayBuildError(
            f'throwaway copy resolves inside the repository: "{copy_root}"',
            reason="inside_repo",
        )

    try:
        shutil.copytree(
            config.game_root / "src",
            copy_root / "src",
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        _normalise_lf(copy_root / "src")
    except OSError as exc:
        _discard_copy(copy_root)
        raise ThrowawayBuildError(
            f'failed to copy game source: "{exc}"',
            reason="copy_failed",
        ) from exc

    runner = _run if _run is not None else _git_runner

    check_argv = ["git", "apply", "--check", str(patch_path)]
    try:
        check_code, check_out, check_err = runner(check_argv, copy_root)
    except (GitMissingError, OSError) as exc:
        _discard_copy(copy_root)
        raise ThrowawayBuildError(
            f'git executable not available: "{exc}"',
            reason="git_missing",
        ) from exc
    if check_code != 0:
        _discard_copy(copy_root)
        detail = check_err.strip() if check_err.strip() else check_out.strip()
        raise ThrowawayBuildError(
            f'git apply --check failed: "{detail}"',
            reason="apply_check_failed",
        )

    apply_argv = ["git", "apply", str(patch_path)]
    try:
        apply_code, apply_out, apply_err = runner(apply_argv, copy_root)
    except (GitMissingError, OSError) as exc:
        _discard_copy(copy_root)
        raise ThrowawayBuildError(
            f'git executable not available: "{exc}"',
            reason="git_missing",
        ) from exc
    if apply_code != 0:
        _discard_copy(copy_root)
        detail = apply_err.strip() if apply_err.strip() else apply_out.strip()
        raise ThrowawayBuildError(
            f'git apply failed: "{detail}"',
            reason="apply_failed",
        )

    build_config = dataclasses.replace(config, game_root=copy_root)
    context = BuildContext(
        build_id=build_id,
        config=build_config,
        root=copy_root,
        patch_path=patch_path,
        patch_sha256=patch_sha256,
        kept=keep,
    )

    try:
        yield context
    finally:
        if not keep:
            _discard_copy(copy_root)
