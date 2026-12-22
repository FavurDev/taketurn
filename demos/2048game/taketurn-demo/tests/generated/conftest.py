"""Pytest options and fixtures for generated TakeTurn regression modules (ADR-504, ADR-507).

Provides:
- ``--build {shipped,patch-1,patch-2,patch-3}`` and ``--keep-build`` CLI options
- Session-scoped ``regression_build`` over :func:`harness.prepare_build`
- Function-scoped ``regression_target`` composing the frozen ``turn`` fixture
  with ``launch_game(MCP, seed=...)``, ``attach_game``, ``bind_instrument``,
  window focus, and ``bounded_teardown``.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest
import taketurn

from harness import (
    BuildContext,
    GameEnv,
    GameProcess,
    HarnessConfig,
    InstrumentBinding,
    LaunchMode,
    attach_game,
    bind_instrument,
    bounded_teardown,
    launch_game,
    prepare_build,
    require_interactive_desktop,
)


@dataclass(frozen=True, slots=True)
class RegressionTarget:
    """Live session and build context handed to generated regression tests."""

    turn: taketurn.TakeTurn
    session_id: str
    build: BuildContext
    game: GameProcess
    binding: InstrumentBinding
    storage_root: Path

    def package_path_for(self, run_id: str) -> Path:
        """Return the expected persisted RunPackage directory for ``run_id``."""
        return self.storage_root / "runs" / run_id


def _extract_seed(request: pytest.FixtureRequest) -> int | None:
    """Read an optional integer seed from ``@pytest.mark.game_seed(n)``."""
    marker = request.node.get_closest_marker("game_seed")
    if marker is None or not marker.args:
        return None
    return int(marker.args[0])


def pytest_addoption(parser: pytest.Parser) -> None:
    """Register ``--build`` and ``--keep-build`` CLI options for generated regressions."""
    group = parser.getgroup("taketurn-regression")
    group.addoption(
        "--build",
        action="store",
        default="shipped",
        choices=("shipped", "patch-1", "patch-2", "patch-3"),
        help="Target 2048 build to run generated regressions against (default: shipped).",
    )
    group.addoption(
        "--keep-build",
        action="store_true",
        default=False,
        help="Retain the throwaway build directory on session exit for debugging.",
    )


@pytest.fixture(scope="session")
def regression_build(
    request: pytest.FixtureRequest,
    harness_config: HarnessConfig,
    game_env: GameEnv,
) -> Iterator[BuildContext]:
    """Prepare the requested 2048 build once per pytest session."""
    _ = game_env
    build_id = str(request.config.getoption("--build"))
    keep = bool(request.config.getoption("--keep-build"))
    with prepare_build(harness_config, build_id, keep=keep) as build_ctx:
        yield build_ctx


@pytest.fixture
def regression_target(
    request: pytest.FixtureRequest,
    regression_build: BuildContext,
    turn: taketurn.TakeTurn,
    tmp_path: Path,
) -> Iterator[RegressionTarget]:
    """Launch, attach, bind MCP, and focus the target build for one generated test."""
    require_interactive_desktop()
    seed = _extract_seed(request)
    storage_root = tmp_path / ".taketurn"

    with launch_game(regression_build.config, LaunchMode.MCP, seed=seed) as proc:
        session_id: str | None = None
        try:
            session_id = attach_game(turn, proc)
            binding = bind_instrument(turn, session_id, instrument_id="mcp", game=proc)
            turn.window.focus(session_id)
            yield RegressionTarget(
                turn=turn,
                session_id=session_id,
                build=regression_build,
                game=proc,
                binding=binding,
                storage_root=storage_root,
            )
        finally:
            sessions = [session_id] if session_id is not None else []
            bounded_teardown(turn, sessions, [proc])
