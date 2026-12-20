"""Command-line entry point for the autoplayer package.

Exposes the ``corpus`` subcommand for recording a live ``simulate_move``
corpus from the 2048 game over MCP.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

import harness
from autoplayer import corpus


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level CLI argument parser for ``python -m autoplayer``.

    Returns:
        Configured :class:`argparse.ArgumentParser` with the ``corpus``
        subcommand.
    """
    parser = argparse.ArgumentParser(prog="autoplayer")
    subparsers = parser.add_subparsers(dest="command", required=True)
    corpus_parser = subparsers.add_parser(
        "corpus",
        help="Record the simulate_move corpus from the live game",
    )
    corpus_parser.add_argument("--boards", type=int, default=1000)
    corpus_parser.add_argument("--seed", type=int, default=6)
    corpus_parser.add_argument("--out", type=Path, required=True)
    corpus_parser.add_argument("--platform", default=None)
    corpus_parser.add_argument("--debug", action="store_true")
    return parser


def _run_corpus(args: argparse.Namespace) -> int:
    """Launch the game in MCP mode, record the corpus, and tear down cleanly."""
    import taketurn

    config = harness.load_config(platform=args.platform)
    harness.ensure_game_env(config)
    turn = taketurn.TakeTurn(storage_root=config.storage_root)
    sessions: list[str] = []
    games: list[harness.GameProcess] = []
    try:
        with harness.launch_game(config, harness.LaunchMode.MCP, seed=args.seed) as proc:
            games.append(proc)
            session_id = harness.attach_game(turn, proc)
            sessions.append(session_id)
            binding = harness.bind_instrument(
                turn,
                session_id,
                instrument_id="mcp",
                game=proc,
            )
            count = corpus.record_corpus(
                args.boards,
                args.seed,
                args.out,
                turn=turn,
                session_id=session_id,
                instrument_id=binding.instrument_id,
            )
        print(f"CORPUS={args.out} BOARDS={count}")
        return 0
    finally:
        harness.bounded_teardown(turn, sessions, games)
        harness.bounded_teardown(turn, [], [])


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``autoplayer`` CLI and return an exit status code.

    Args:
        argv: Optional argument sequence; defaults to ``sys.argv[1:]``.

    Returns:
        ``0`` on success, ``2`` on setup or recording failure.
    """
    args = build_parser().parse_args(argv)
    logger = logging.getLogger("autoplayer")
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        logger.addHandler(handler)
    logger.setLevel(logging.DEBUG if args.debug else logging.WARNING)

    try:
        return _run_corpus(args)
    except Exception as exc:  # noqa: BLE001 — top-level CLI error boundary
        reason = getattr(exc, "reason", None)
        print(
            f"autoplayer: {type(exc).__name__}({reason}): {exc}",
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
