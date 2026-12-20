"""Command-line entry point for the autoplayer package.

Exposes the ``play``, ``replay``, ``audit``, and ``corpus`` subcommands.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import harness
from autoplayer import corpus
from autoplayer.audit import audit_games
from autoplayer.baseline import RandomLegalPolicy
from autoplayer.capture import GameCapture, _atomic_write_json
from autoplayer.player import ClosedLoopPlayer, PlayerError
from autoplayer.policy import ExpectimaxPolicy
from autoplayer.replay import assemble_replay

_RESULTS_DIR = Path(__file__).parent / "results"
_GAMES_DIR = Path(__file__).parent / "games"


def _configure_logging(debug: bool) -> None:
    """Configure the ``autoplayer`` stderr logger."""
    logger = logging.getLogger("autoplayer")
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stderr)
        logger.addHandler(handler)
    logger.setLevel(logging.DEBUG if debug else logging.WARNING)


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level CLI argument parser for ``python -m autoplayer``.

    Returns:
        Configured :class:`argparse.ArgumentParser` with the ``play``,
        ``replay``, ``audit``, and ``corpus`` subcommands.
    """
    parser = argparse.ArgumentParser(prog="autoplayer")
    subparsers = parser.add_subparsers(dest="command", required=True)

    play_parser = subparsers.add_parser(
        "play",
        help="Play one 2048 game via the closed-loop autoplayer",
    )
    play_parser.add_argument("--seed", type=int, required=True)
    play_parser.add_argument(
        "--policy",
        choices=["expectimax", "random"],
        default="expectimax",
    )
    play_parser.add_argument("--max-moves", type=int, default=None)
    play_parser.add_argument("--settle-ms", type=int, default=60)
    play_parser.add_argument(
        "--force-failure",
        choices=["key-drop", "rules-mismatch"],
        default=None,
    )
    play_parser.add_argument("--platform", default="windows")
    play_parser.add_argument("--debug", action="store_true")

    replay_parser = subparsers.add_parser(
        "replay",
        help="Assemble a WebP replay and poster for one completed or halted game",
    )
    replay_parser.add_argument("--game", type=Path, required=True)
    replay_parser.add_argument(
        "--preset",
        choices=["social", "github"],
        default="social",
    )
    replay_parser.add_argument("--debug", action="store_true")

    audit_parser = subparsers.add_parser(
        "audit",
        help="Run the packages-only fair-play and replay audit",
    )
    audit_parser.add_argument("--results", type=Path, nargs="+", required=True)
    audit_parser.add_argument("--debug", action="store_true")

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


def _build_turn_facade(platform: str | None = None) -> Any:
    """Construct a real ``TakeTurn`` facade configured for the demo harness."""
    import taketurn

    config = harness.load_config(platform=platform)
    return taketurn.TakeTurn(storage_root=config.storage_root)


def _run_play(
    args: argparse.Namespace,
    *,
    player_factory: Callable[[argparse.Namespace], Any] | None = None,
) -> int:
    """Run one 2048 game and map its outcome to a CLI exit code."""
    _configure_logging(bool(getattr(args, "debug", False)))

    if player_factory is not None:
        try:
            player = player_factory(args)
            outcome = player.play()
        except PlayerError as exc:
            print(
                f"autoplayer: PlayerError({exc.reason}): {exc}",
                file=sys.stderr,
            )
            return 2
        game_index = getattr(outcome, "game_json", "")
        score = getattr(outcome, "final_score", getattr(outcome, "score", 0))
        print(
            f"GAME={game_index} STATUS={outcome.status} SCORE={score} "
            f"MAX_TILE={outcome.max_tile} MOVES={outcome.moves}"
        )
        return int(outcome.exit_code)

    import taketurn

    policy = (
        ExpectimaxPolicy()
        if args.policy == "expectimax"
        else RandomLegalPolicy(args.seed)
    )
    config = harness.load_config(platform=args.platform)
    harness.ensure_game_env(config)
    turn = taketurn.TakeTurn(storage_root=config.storage_root)
    sessions: list[str] = []
    games: list[harness.GameProcess] = []
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    game_dir = _GAMES_DIR / f"seed-{args.seed}-{args.policy}-{stamp}"
    capture = GameCapture(
        game_dir,
        policy_name=args.policy,
        settle_ms=args.settle_ms,
        seed=args.seed,
        force_failure=args.force_failure,
    )
    try:
        with harness.launch_game(config, harness.LaunchMode.MCP, seed=args.seed) as proc:
            games.append(proc)
            session_id = harness.attach_game(turn, proc)
            sessions.append(session_id)
            harness.bind_instrument(turn, session_id, instrument_id="mcp", game=proc)
            player = ClosedLoopPlayer(
                turn,
                session_id,
                policy,
                capture=capture,
                settle_ms=args.settle_ms,
                force_failure=args.force_failure,
                max_moves=args.max_moves,
            )
            outcome = player.play()
        print(
            f"GAME={game_dir / 'game.json'} STATUS={outcome.status} "
            f"SCORE={outcome.final_score} MAX_TILE={outcome.max_tile} MOVES={outcome.moves}"
        )
        return int(outcome.exit_code)
    except PlayerError as exc:
        print(
            f"autoplayer: PlayerError({exc.reason}): {exc}",
            file=sys.stderr,
        )
        return 2
    finally:
        harness.bounded_teardown(turn, sessions, games)


def _run_replay(args: argparse.Namespace, *, turn: Any | None = None) -> int:
    """Assemble a replay WebP and poster for one game."""
    from taketurn.errors import (
        AnimationInputError,
        AnimationOutputError,
        AnimationSizeBudgetError,
        MediaDependencyMissingError,
    )

    _configure_logging(bool(getattr(args, "debug", False)))
    owns_turn = turn is None
    active_turn = _build_turn_facade() if owns_turn else turn
    try:
        record = assemble_replay(args.game, turn=active_turn, preset=args.preset)
    except (
        MediaDependencyMissingError,
        AnimationInputError,
        AnimationSizeBudgetError,
        AnimationOutputError,
    ) as exc:
        print(f"taketurn: TT-16x {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    except PlayerError as exc:
        print(f"autoplayer: PlayerError({exc.reason}): {exc}", file=sys.stderr)
        return 2
    finally:
        if owns_turn and hasattr(active_turn, "shutdown"):
            active_turn.shutdown()

    print(f"EXPORT={record.webp}")
    return 0


def _run_audit(args: argparse.Namespace, *, turn: Any | None = None) -> int:
    """Audit run packages for fair play and write the audit report atomically."""
    _configure_logging(bool(getattr(args, "debug", False)))
    owns_turn = turn is None
    active_turn = _build_turn_facade() if owns_turn else turn
    try:
        report = audit_games(args.results, turn=active_turn)
    except (OSError, ValueError) as exc:
        print(f"autoplayer: setup error: {exc}", file=sys.stderr)
        return 2
    finally:
        if owns_turn and hasattr(active_turn, "shutdown"):
            active_turn.shutdown()

    _RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    report_path = _RESULTS_DIR / f"{datetime.now(UTC).strftime('%Y-%m-%d')}-audit.json"
    _atomic_write_json(report_path, report.to_dict())
    print(f"AUDIT={report_path} VIOLATIONS={report.violations}")
    return 1 if report.violations > 0 else 0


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
        ``0`` on success, ``1`` on game halt/violation/export failure,
        ``2`` on setup or CLI usage failure.
    """
    args = build_parser().parse_args(argv)
    _configure_logging(bool(getattr(args, "debug", False)))

    try:
        if args.command == "play":
            return _run_play(args)
        if args.command == "replay":
            return _run_replay(args)
        if args.command == "audit":
            return _run_audit(args)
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
