"""Command-line entry point for the autoplayer package.

Exposes the ``play``, ``replay``, ``audit``, ``corpus``, and ``bench`` subcommands.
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
from autoplayer.bench import BenchError, parse_seed_range, run_benchmark
from autoplayer.capture import GAME_NAME, GameCapture, _atomic_write_json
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
    audit_parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Write the audit report to this exact file path (default: autoplayer/results/<YYYY-MM-DD>-audit.json)",
    )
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

    bench_parser = subparsers.add_parser(
        "bench",
        help="Run the 20-seed benchmark against the random baseline",
    )
    bench_parser.add_argument("--seeds", default="1-20")
    bench_parser.add_argument("--resume", action="store_true")
    bench_parser.add_argument("--out", type=Path, default=None)
    bench_parser.add_argument("--platform", default="windows")
    bench_parser.add_argument("--settle-ms", type=int, default=60)
    bench_parser.add_argument(
        "--budget-ms",
        type=int,
        default=250,
        help="Per-move expectimax decision budget in milliseconds (default: 250)",
    )
    bench_parser.add_argument(
        "--max-moves",
        type=int,
        default=None,
        help="Maximum moves per game (optional move cap for bounded runs)",
    )
    bench_parser.add_argument("--unattended", action="store_true")
    bench_parser.add_argument("--debug", action="store_true")
    return parser


def _build_turn_facade(platform: str | None = None) -> Any:
    """Construct a real ``TakeTurn`` facade configured for the demo harness."""
    import taketurn

    config = harness.load_config(platform=platform)
    return taketurn.TakeTurn(storage_root=config.storage_root)


def _format_game_line(game_json_path: str | Path, outcome: Any) -> str:
    """Render the single ``GAME=`` summary line printed by ``autoplayer play``."""
    if hasattr(outcome, "final_score"):
        score = outcome.final_score
    else:
        score = getattr(outcome, "score", 0)
    return (
        f"GAME={game_json_path} STATUS={outcome.status} SCORE={score} "
        f"MAX_TILE={outcome.max_tile} MOVES={outcome.moves}"
    )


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
        game_path = getattr(outcome, "game_json", "") or ""
        if not game_path:
            capture = getattr(player, "capture", None) or getattr(player, "_capture", None)
            capture_dir = getattr(capture, "game_dir", None)
            if capture_dir is not None:
                game_path = str(Path(capture_dir) / GAME_NAME)
        print(_format_game_line(game_path, outcome))
        return int(outcome.exit_code)

    import taketurn

    policy = ExpectimaxPolicy() if args.policy == "expectimax" else RandomLegalPolicy(args.seed)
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
                seed=args.seed,
            )
            outcome = player.play()
        game_path = game_dir / GAME_NAME
        print(_format_game_line(game_path, outcome))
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
    """Audit run packages for fair play and write the audit report atomically.

    Args:
        args: Parsed CLI namespace. ``args.results`` is the list of run
            package paths to audit; ``args.out``, when set, overrides the
            default report path ``_RESULTS_DIR/<YYYY-MM-DD>-audit.json``.
        turn: Optional pre-built TakeTurn facade. When provided it is used
            as-is and not shut down; when ``None`` a facade is built and
            shut down after the audit.

    Returns:
        Exit status: 0 when no violations are found, 1 when violations are
        found, or 2 on a setup error.
    """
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

    out_arg = getattr(args, "out", None)
    if out_arg is None:
        report_path = _RESULTS_DIR / f"{datetime.now(UTC).strftime('%Y-%m-%d')}-audit.json"
    else:
        report_path = Path(out_arg)

    report_path.parent.mkdir(parents=True, exist_ok=True)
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


def _run_bench(
    args: argparse.Namespace,
    *,
    player_factory: Callable[[int, str], Any] | None = None,
    turn: Any | None = None,
) -> int:
    """Run the expectimax-vs-baseline benchmark and write results atomically.

    Reads the ``--budget-ms`` option (default 250) and forwards it as the per-move
    decision budget, and prints per-game progress lines as games run.
    """
    _configure_logging(bool(getattr(args, "debug", False)))

    try:
        seeds = parse_seed_range(args.seeds)
    except ValueError as exc:
        print(f"autoplayer: invalid --seeds: {exc}", file=sys.stderr)
        return 2

    max_moves = getattr(args, "max_moves", None)
    if max_moves is not None and max_moves < 1:
        print(f"autoplayer: invalid --max-moves: {max_moves} (must be >= 1)", file=sys.stderr)
        return 2

    settle_ms = int(getattr(args, "settle_ms", 60))
    budget_ms = int(getattr(args, "budget_ms", 250))
    out_arg = getattr(args, "out", None)
    out_path = (
        Path(out_arg)
        if out_arg is not None
        else _RESULTS_DIR / f"{datetime.now(UTC).strftime('%Y-%m-%d')}.json"
    )

    owns_turn = False
    if player_factory is not None:
        factory = player_factory
        active_turn = turn
    else:
        try:
            config = harness.load_config(platform=args.platform)
            harness.ensure_game_env(config)
            active_turn = _build_turn_facade(args.platform)
            owns_turn = True
        except Exception as exc:  # noqa: BLE001 — setup failure maps to exit 2
            print(f"autoplayer: setup error: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 2

        def factory(seed: int, policy_name: str) -> Any:
            policy = ExpectimaxPolicy() if policy_name == "expectimax" else RandomLegalPolicy(seed)
            stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            game_dir = _GAMES_DIR / f"seed-{seed}-{policy_name}-{stamp}"
            capture = GameCapture(
                game_dir,
                policy_name=policy_name,
                settle_ms=args.settle_ms,
                seed=seed,
            )
            sessions: list[str] = []
            games: list[harness.GameProcess] = []
            try:
                with harness.launch_game(config, harness.LaunchMode.MCP, seed=seed) as proc:
                    games.append(proc)
                    session_id = harness.attach_game(active_turn, proc)
                    sessions.append(session_id)
                    harness.bind_instrument(
                        active_turn,
                        session_id,
                        instrument_id="mcp",
                        game=proc,
                    )
                    player = ClosedLoopPlayer(
                        active_turn,
                        session_id,
                        policy,
                        capture=capture,
                        settle_ms=settle_ms,
                        max_moves=max_moves,
                        seed=seed,
                        progress=lambda m, s=seed, p=policy_name: print(
                            f"  PROGRESS seed={s} policy={p} moves={m}",
                            flush=True,
                        ),
                    )
                    outcome = player.play()
                return outcome
            finally:
                harness.bounded_teardown(active_turn, sessions, games, shutdown=False)

    def _print_game(entry: dict[str, Any]) -> None:
        print(
            f"GAME={entry['game_id']} SEED={entry['seed']} POLICY={entry['policy']} "
            f"STATUS={entry['status']} SCORE={entry['score']} "
            f"MAX_TILE={entry['max_tile']} MOVES={entry['moves']}",
            flush=True,
        )

    try:
        run_benchmark(
            seeds,
            out_path,
            resume=bool(getattr(args, "resume", False)),
            player_factory=factory,
            turn=active_turn,
            unattended=bool(getattr(args, "unattended", False)),
            on_game=_print_game,
            max_moves=max_moves,
            settle_ms=settle_ms,
            decision_budget_ms=budget_ms,
        )
    except KeyboardInterrupt:
        print("INTERRUPTED=1")
        return 130
    except BenchError as exc:
        print(f"autoplayer: BenchError({exc.reason}): {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 — setup failure maps to exit 2
        print(f"autoplayer: setup error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    finally:
        if owns_turn and active_turn is not None and hasattr(active_turn, "shutdown"):
            active_turn.shutdown()

    print(f"RESULTS={out_path}")
    return 0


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
        if args.command == "bench":
            return _run_bench(args)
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
