"""Game environment verification for the taketurn-demo harness.

Verifies once per process that the configured game interpreter exists, can
import ``src.game.main`` from ``game_root``, and can resolve the
instrumentation dependencies (``mcp`` and ``websockets``) without installing
anything.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from harness.config import HarnessConfig
from harness.errors import HarnessBuildError

PROBE_TIMEOUT_S: float = 30.0
ENTRY_MODULE: str = "src.game.main"
DEPS: tuple[str, ...] = ("mcp", "websockets")

ProbeRunner = Callable[[list[str], Path, float], tuple[int, str, str]]

_ENV_CACHE: dict[tuple[str, str], GameEnv] = {}


@dataclass(frozen=True)
class GameEnv:
    """Verified game interpreter environment metadata."""

    python: Path
    game_root: Path
    verified: bool
    mcp_importable: bool
    websockets_importable: bool


def _run_probe(argv: list[str], cwd: Path, timeout_s: float) -> tuple[int, str, str]:
    """Run a single environment probe subprocess and return ``(code, stdout, stderr)``."""
    completed = subprocess.run(
        argv,
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout_s,
        check=False,
    )
    return (completed.returncode, completed.stdout or "", completed.stderr or "")


def ensure_game_env(
    config: HarnessConfig,
    *,
    runner: ProbeRunner | None = None,
) -> GameEnv:
    """Verify the game interpreter, entry import, and instrumentation deps.

    Results are cached per process by ``(str(config.game_python), str(config.game_root))``.
    Failed verifications are never cached.

    Args:
        config: Harness configuration providing ``game_python`` and ``game_root``.
        runner: Optional probe runner seam ``(argv, cwd, timeout_s) -> (code, out, err)``.

    Returns:
        Frozen :class:`GameEnv` describing the verified interpreter environment.

    Raises:
        HarnessBuildError: With reason ``missing_interpreter``, ``import_failed``,
            or ``deps_missing``.
    """
    key = (str(config.game_python), str(config.game_root))
    cached = _ENV_CACHE.get(key)
    if cached is not None:
        return cached

    run = runner if runner is not None else _run_probe

    if not config.game_python.is_file():
        raise HarnessBuildError(
            f"game interpreter not found: {config.game_python}",
            reason="missing_interpreter",
        )
    if not config.game_root.is_dir():
        raise HarnessBuildError(
            f"game root not found: {config.game_root}",
            reason="missing_interpreter",
        )

    entry_argv = [str(config.game_python), "-c", f"import {ENTRY_MODULE}"]
    try:
        code, _out, err = run(entry_argv, config.game_root, PROBE_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise HarnessBuildError(
            f"entry import probe failed: {exc}",
            reason="import_failed",
        ) from exc
    if code != 0:
        err_tail = err[-400:]
        raise HarnessBuildError(
            f"import {ENTRY_MODULE} failed (exit {code}): {err_tail}",
            reason="import_failed",
        )

    dep_results: dict[str, bool] = {}
    for dep in DEPS:
        dep_argv = [str(config.game_python), "-c", f"import {dep}"]
        try:
            dep_code, _out, _err = run(dep_argv, config.game_root, PROBE_TIMEOUT_S)
            dep_results[dep] = dep_code == 0
        except (OSError, subprocess.TimeoutExpired):
            dep_results[dep] = False

    missing = [dep for dep in DEPS if not dep_results[dep]]
    if missing:
        raise HarnessBuildError(
            f"instrumentation deps not importable: {', '.join(missing)}",
            reason="deps_missing",
        )

    env = GameEnv(
        python=config.game_python,
        game_root=config.game_root,
        verified=True,
        mcp_importable=dep_results["mcp"],
        websockets_importable=dep_results["websockets"],
    )
    _ENV_CACHE[key] = env
    return env
