"""Frozen pytest fixture interface for the taketurn-demo harness (Phase 4, ADR-406).

Exports the seven frozen fixtures (``harness_config``, ``game_env``, ``game``,
``turn``, ``attached``, ``instrumented``, ``launch_game_fixture``) re-exported
from ``tests/conftest.py`` for Phase 5 and Phase 6 consumers.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, ExitStack, contextmanager
from pathlib import Path
from typing import Any

import pytest
import taketurn

from harness import (
    GameEnv,
    GameProcess,
    HarnessConfig,
    InstrumentBinding,
    LaunchMode,
    TticPrep,
    attach_game,
    bind_instrument,
    bounded_teardown,
    ensure_game_env,
    launch_game,
    load_config,
    require_interactive_desktop,
    ttic_prepare,
)


class _TticSessionTarget:
    """Minimal public SessionTarget for creating a TTIC-bound session."""

    def __init__(self, target_key: str = "harness-ttic") -> None:
        self._target_key = target_key

    def target_key(self) -> str:
        return self._target_key

    def required_capabilities(self) -> frozenset[str]:
        return frozenset()

    async def execute(self, op: str, payload: Any = None) -> dict[str, Any]:
        return {}

    async def release(self) -> None:
        return None


def _extract_seed(request: pytest.FixtureRequest) -> int | None:
    """Read an optional integer seed from ``@pytest.mark.game_seed(n)``."""
    marker = request.node.get_closest_marker("game_seed")
    if marker is None or not marker.args:
        return None
    return int(marker.args[0])


def _normalize_mode_name(value: LaunchMode | str) -> LaunchMode:
    """Normalize a fixture parameter into a :class:`LaunchMode` member."""
    if isinstance(value, LaunchMode):
        return value
    return LaunchMode(str(value).lower())


@pytest.fixture(scope="session")
def harness_config() -> HarnessConfig:
    """Load and validate the session-wide :class:`HarnessConfig`."""
    return load_config()


@pytest.fixture(scope="session")
def game_env(harness_config: HarnessConfig) -> GameEnv:
    """Verify the game environment once per session; build errors fail the test."""
    return ensure_game_env(harness_config)


@pytest.fixture
def turn(tmp_path: Path) -> Iterator[taketurn.TakeTurn]:
    """Yield a fresh :class:`taketurn.TakeTurn` rooted under ``tmp_path``."""
    facade = taketurn.TakeTurn(storage_root=tmp_path / ".taketurn")
    try:
        yield facade
    finally:
        facade.shutdown(timeout_s=5.0)


@pytest.fixture
def game(
    request: pytest.FixtureRequest,
    harness_config: HarnessConfig,
    game_env: GameEnv,
    tmp_path: Path,
) -> Iterator[GameProcess]:
    """Launch the 2048 game subprocess in ``plain``, ``mcp``, or ``ttic`` mode."""
    require_interactive_desktop()
    _ = game_env
    mode = _normalize_mode_name(getattr(request, "param", LaunchMode.PLAIN))
    seed = _extract_seed(request)

    ttic_turn: taketurn.TakeTurn | None = None
    prep: TticPrep | None = None
    try:
        if mode is LaunchMode.TTIC:
            ttic_turn = taketurn.TakeTurn(storage_root=tmp_path / ".taketurn-game-ttic")
            sid = str(ttic_turn.sessions.create(_TticSessionTarget()))
            prep = ttic_prepare(ttic_turn, session_id=sid)

        with launch_game(harness_config, mode, seed=seed, ttic=prep) as proc:
            yield proc
    finally:
        if ttic_turn is not None:
            ttic_turn.shutdown(timeout_s=5.0)


@pytest.fixture
def attached(
    turn: taketurn.TakeTurn,
    game: GameProcess,
) -> Iterator[str]:
    """Attach ``turn`` to the ``Favur 2048`` window of ``game`` and tear down boundedly."""
    require_interactive_desktop()
    session_id = attach_game(turn, game)
    try:
        yield session_id
    finally:
        bounded_teardown(turn, [session_id], [game])


@pytest.fixture
def instrumented(
    request: pytest.FixtureRequest,
    harness_config: HarnessConfig,
    game_env: GameEnv,
    turn: taketurn.TakeTurn,
) -> Iterator[tuple[str, InstrumentBinding]]:
    """Yield ``(session_id, InstrumentBinding)`` for ``mcp`` or ``ttic`` mode."""
    require_interactive_desktop()
    _ = game_env
    seed = _extract_seed(request)

    has_param = hasattr(request, "param")
    if has_param:
        mode = _normalize_mode_name(request.param)
    else:
        existing_game: GameProcess = request.getfixturevalue("game")
        mode = existing_game.mode

    if mode not in (LaunchMode.MCP, LaunchMode.TTIC):
        raise ValueError(f"instrumented fixture requires mcp or ttic mode, got {mode!r}")

    with ExitStack() as stack:
        if mode is LaunchMode.MCP:
            if has_param:
                proc = stack.enter_context(launch_game(harness_config, LaunchMode.MCP, seed=seed))
            else:
                proc = existing_game
            session_id = attach_game(turn, proc)
            binding = bind_instrument(turn, session_id, instrument_id="mcp", game=proc)
        else:
            session_id = str(turn.sessions.create(_TticSessionTarget()))
            prep = ttic_prepare(turn, session_id=session_id)
            proc = stack.enter_context(
                launch_game(harness_config, LaunchMode.TTIC, seed=seed, ttic=prep)
            )
            binding = bind_instrument(
                turn, session_id, instrument_id="ttic", game=proc, prep=prep
            )

        try:
            yield (session_id, binding)
        finally:
            bounded_teardown(turn, [session_id], [proc])


@pytest.fixture
def launch_game_fixture(
    harness_config: HarnessConfig,
    game_env: GameEnv,
) -> Iterator[Callable[..., AbstractContextManager[GameProcess]]]:
    """Yield a factory returning :func:`launch_game` contexts; reaps all children on exit."""
    require_interactive_desktop()
    _ = game_env
    launched: list[GameProcess] = []

    @contextmanager
    def _factory(
        mode: LaunchMode | str = LaunchMode.PLAIN,
        *,
        seed: int | None = None,
        ttic: TticPrep | None = None,
    ) -> Iterator[GameProcess]:
        with launch_game(harness_config, mode, seed=seed, ttic=ttic) as proc:
            launched.append(proc)
            yield proc

    try:
        yield _factory
    finally:
        for proc in launched:
            proc.reap()
