"""Seeded uniform-random legal-move baseline policy for 2048 autoplayer."""

from __future__ import annotations

import logging
import random

from autoplayer.engine import NoLegalMove, RulesSpec, legal_moves

logger = logging.getLogger("autoplayer.baseline")


class RandomLegalPolicy:
    """Seeded uniform-random policy over ``autoplayer.engine.legal_moves``.

    Satisfies the ``autoplayer.policy.Policy`` structural protocol using a
    private ``random.Random`` instance so module-level RNG state is never
    touched.
    """

    def __init__(self, seed: int) -> None:
        """Initialise the baseline policy with a deterministic RNG stream.

        Args:
            seed: Integer seed used to derive ``random.Random(f"baseline-{seed}")``.
        """
        self.seed = seed
        self._rng = random.Random(f"baseline-{seed}")

    def choose(self, state: tuple[int, ...], spec: RulesSpec) -> str:
        """Select a legal move uniformly at random from ``legal_moves(state)``.

        Args:
            state: 16-tuple board representation from ``model.from_board``.
            spec: Canonical ``RulesSpec`` for the active game.

        Returns:
            Selected direction string (``"up"``, ``"down"``, ``"left"``, or ``"right"``).

        Raises:
            NoLegalMove: When ``state`` has no legal moves.
        """
        _ = spec
        legal = legal_moves(state)
        if not legal:
            raise NoLegalMove("No legal moves available")
        direction = legal[self._rng.randrange(len(legal))]
        logger.debug(
            "baseline choice seed=%s direction=%s legal=%d",
            self.seed,
            direction,
            len(legal),
        )
        return direction
