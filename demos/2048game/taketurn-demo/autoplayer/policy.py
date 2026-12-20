"""Move-selection policy protocol and ExpectimaxPolicy adapter over the 2048 engine.

Stdlib plus ``autoplayer.engine`` only; never imports ``taketurn``.
"""

from __future__ import annotations

from typing import Protocol

from autoplayer.engine import EngineSettings, RulesSpec, choose_move


class Policy(Protocol):
    """Structural protocol for 2048 move-selection policies."""

    def choose(self, state: tuple[int, ...], spec: RulesSpec) -> str:
        """Select a move direction for ``state`` under ``spec``.

        Args:
            state: 16-tuple board representation from ``model.from_board``.
            spec: Canonical ``RulesSpec`` for the active game.

        Returns:
            One of ``"up"``, ``"down"``, ``"left"``, or ``"right"``.
        """
        ...


class ExpectimaxPolicy:
    """Expectimax move-selection policy delegating to ``autoplayer.engine.choose_move``."""

    def __init__(self, settings: EngineSettings | None = None) -> None:
        """Initialise the policy with optional engine search settings.

        Args:
            settings: Search settings; defaults to ``EngineSettings()`` when ``None``.
        """
        self._settings = settings if settings is not None else EngineSettings()

    @property
    def settings(self) -> EngineSettings:
        """Return the active ``EngineSettings`` instance."""
        return self._settings

    def choose(self, state: tuple[int, ...], spec: RulesSpec) -> str:
        """Choose the best direction for ``state`` using expectimax search.

        Args:
            state: 16-tuple board representation from ``model.from_board``.
            spec: Canonical ``RulesSpec`` for the active game.

        Returns:
            Selected direction string (``"up"``, ``"down"``, ``"left"``, or ``"right"``).

        Raises:
            NoLegalMove: Propagated unchanged when no legal move exists.
            RulesSpecMismatch: Propagated unchanged if ``spec`` is non-canonical.
        """
        decision = choose_move(state, spec, self._settings)
        return decision.direction


__all__ = ["ExpectimaxPolicy", "Policy"]
