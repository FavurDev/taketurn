"""Resumable headless benchmark runner for the 2048 autoplayer.

Executes ``ExpectimaxPolicy`` and ``RandomLegalPolicy`` across a seed sequence,
persisting results atomically after every game under schema
``taketurn-demo/autoplayer-bench/1``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import platform
import subprocess
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from autoplayer.capture import _atomic_write_json
from autoplayer.player import GameOutcome, PlayerError
from autoplayer.policy import ExpectimaxPolicy
from autoplayer.replay import ReplayRecord, assemble_replay
from harness.errors import HarnessError

BENCH_SCHEMA_ID = "taketurn-demo/autoplayer-bench/1"
TERMINAL_STATUSES: frozenset[str] = frozenset({"completed", "halted", "error"})
MEASURED_STATUSES: frozenset[str] = frozenset({"completed", "halted"})
SHARE_THRESHOLDS: tuple[int, ...] = (2048, 4096, 8192)
TARGET_2048 = 0.9
TARGET_4096 = 0.5

DEMO_ROOT = Path(__file__).resolve().parent.parent
GAME_ROOT = DEMO_ROOT.parent
CORPUS_PATH = DEMO_ROOT / "tests" / "autoplayer" / "corpus" / "simulate-corpus-v1.jsonl"

logger = logging.getLogger("autoplayer.bench")


class BenchError(HarnessError):
    """Typed error raised for benchmark setup or resume-compatibility refusals.

    Args:
        message: Human-readable diagnostic message.
        reason: Machine-readable reason code (e.g. ``"resume_mismatch"`` or
            ``"results_unreadable"``).
    """

    def __init__(self, message: str, *, reason: str) -> None:
        super().__init__(message, reason=reason)


def parse_seed_range(text: str) -> list[int]:
    """Parse a seed specification string into an ordered list of positive integers.

    Accepts single integers (``"7"``), inclusive ranges (``"1-20"``), and
    comma-separated combinations (``"1-3,9"``).

    Args:
        text: Seed range specification string.

    Returns:
        Ordered list of positive integer seeds.

    Raises:
        ValueError: If ``text`` is empty, malformed, contains non-positive seeds,
            or has a reversed range.
    """
    if text is None or not text.strip():
        raise ValueError("empty seed range")

    result: list[int] = []
    for raw_part in text.split(","):
        part = raw_part.strip()
        if not part:
            raise ValueError("empty seed item")
        if "-" in part:
            left_text, right_text = part.split("-", 1)
            try:
                left = int(left_text.strip(), 10)
                right = int(right_text.strip(), 10)
            except ValueError as exc:
                raise ValueError(f"invalid seed range: {part!r}") from exc
            if left < 1 or right < left:
                raise ValueError(f"invalid seed range: {part!r}")
            result.extend(range(left, right + 1))
        else:
            try:
                value = int(part, 10)
            except ValueError as exc:
                raise ValueError(f"invalid seed value: {part!r}") from exc
            if value < 1:
                raise ValueError(f"seed must be positive: {value}")
            result.append(value)
    return result


def _sha256_file(path: Path) -> str | None:
    """Return the SHA-256 hex digest of ``path``, or ``None`` if absent."""
    if not path.exists():
        logger.warning("corpus file absent at %s; recording corpus_sha256=null", path)
        return None
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_run_ids(run_ids: Sequence[str]) -> str:
    """Return the SHA-256 hex digest of the compact JSON encoding of ``run_ids``."""
    payload = json.dumps([str(r) for r in run_ids], separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _git_head(repo: Path) -> str | None:
    """Return the ``HEAD`` commit SHA for ``repo``, or ``None`` on failure."""
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    return completed.stdout.strip() or None


def _taketurn_version() -> str:
    """Lazily resolve the installed ``taketurn`` package version, or ``'unknown'``."""
    try:
        from taketurn import packaging

        version = getattr(packaging, "__version__", None) or getattr(packaging, "VERSION", None)
        if isinstance(version, str) and version.strip():
            return version.strip()
        get_ver = getattr(packaging, "get_version", None)
        if callable(get_ver):
            resolved = get_ver()
            if isinstance(resolved, str) and resolved.strip():
                return resolved.strip()
    except Exception:  # noqa: BLE001 — optional lazy version lookup
        return "unknown"
    return "unknown"


def _host_block(
    unattended: bool,
    *,
    max_moves: int | None = None,
    settle_ms: int | None = None,
) -> dict[str, Any]:
    """Build the ``host`` metadata block for a benchmark results file."""
    return {
        "os": platform.platform(),
        "python": platform.python_version(),
        "cpu": platform.processor() or f"{os.cpu_count()} cores",
        "no_sleep_no_lock": bool(unattended),
        "max_moves": max_moves,
        "settle_ms": settle_ms,
    }


def _versions_block(
    *,
    engine_settings_hash: str,
    corpus_sha256: str | None,
    taketurn_version: str,
    game_commit: str | None,
    harness_commit: str | None,
) -> dict[str, Any]:
    """Build the ``versions`` metadata block for a benchmark results file."""
    return {
        "taketurn": taketurn_version,
        "game_commit": game_commit,
        "harness_commit": harness_commit,
        "engine_settings_hash": engine_settings_hash,
        "corpus_sha256": corpus_sha256,
    }


def _read_game_index(game_path: Path) -> dict[str, Any] | None:
    """Read and parse a per-game ``game.json`` index, returning ``None`` on error."""
    try:
        data = json.loads(Path(game_path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _load_results(out_path: Path) -> dict[str, Any]:
    """Load and validate an existing benchmark results file for resume.

    Raises:
        BenchError: With ``reason="results_unreadable"`` if the file cannot be
            parsed or does not match :data:`BENCH_SCHEMA_ID`.
    """
    try:
        payload = json.loads(out_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BenchError(
            f"unreadable results file {out_path}: {exc}",
            reason="results_unreadable",
        ) from exc
    if not isinstance(payload, dict) or payload.get("schema") != BENCH_SCHEMA_ID:
        raise BenchError(
            f"unexpected results schema in {out_path}",
            reason="results_unreadable",
        )
    return payload


def _check_resume_compatible(
    existing: dict[str, Any],
    current_versions: dict[str, Any],
    *,
    max_moves: int | None = None,
    settle_ms: int | None = None,
) -> None:
    """Verify that an existing results file matches current hashes and run parameters.

    Raises:
        BenchError: With ``reason="resume_mismatch"`` if ``engine_settings_hash``,
            ``corpus_sha256``, ``max_moves``, or ``settle_ms`` differs.
    """
    old_versions = existing.get("versions") or {}
    for key in ("engine_settings_hash", "corpus_sha256"):
        if old_versions.get(key) != current_versions.get(key):
            raise BenchError(
                f"resume mismatch on {key}: file={old_versions.get(key)!r} "
                f"current={current_versions.get(key)!r}",
                reason="resume_mismatch",
            )
    old_host = existing.get("host") or {}
    if old_host.get("max_moves") != max_moves:
        raise BenchError(
            f"resume mismatch on max_moves: file={old_host.get('max_moves')!r} "
            f"current={max_moves!r}",
            reason="resume_mismatch",
        )
    old_settle = old_host.get("settle_ms", 60)
    if settle_ms is not None and old_settle != settle_ms:
        raise BenchError(
            f"resume mismatch on settle_ms: file={old_settle!r} current={settle_ms!r}",
            reason="resume_mismatch",
        )


def _terminal_pairs(games: Sequence[dict[str, Any]]) -> set[tuple[int, str]]:
    """Return the set of ``(seed, policy)`` pairs that already have a terminal status."""
    pairs: set[tuple[int, str]] = set()
    for entry in games:
        if entry.get("status") in TERMINAL_STATUSES:
            pairs.add((int(entry["seed"]), str(entry["policy"])))
    return pairs


def _game_entry_from_outcome(
    seed: int,
    policy_name: str,
    outcome: GameOutcome,
) -> dict[str, Any]:
    """Convert a :class:`GameOutcome` into a benchmark results game entry."""
    game_path = (
        Path(outcome.game_json)
        if outcome.game_json
        else (Path(outcome.terminal_path) if outcome.terminal_path else None)
    )
    index = _read_game_index(game_path) if game_path is not None else None
    game_id = game_path.parent.name if game_path is not None else f"seed-{seed}-{policy_name}"
    decisions = index.get("decisions") if isinstance(index, dict) else None
    median_ms = float(decisions.get("median_ms", 0.0)) if isinstance(decisions, dict) else 0.0
    max_ms = float(decisions.get("max_ms", 0.0)) if isinstance(decisions, dict) else 0.0
    run_ids = list(outcome.run_ids or ())
    return {
        "seed": seed,
        "policy": policy_name,
        "game_id": game_id,
        "status": outcome.status,
        "stop_reason": outcome.stop_reason,
        "score": int(outcome.final_score),
        "max_tile": int(outcome.max_tile),
        "moves": int(outcome.moves),
        "achievements": [],
        "median_decision_ms": median_ms,
        "max_decision_ms": max_ms,
        "run_ids_sha256": _sha256_run_ids(run_ids),
        "game_json": (
            outcome.game_json
            if getattr(outcome, "game_json", None)
            else (str(game_path) if game_path is not None else None)
        ),
        "replay": None,
    }


def _error_game_entry(
    seed: int,
    policy_name: str,
    exc: BaseException,
) -> dict[str, Any]:
    """Build a ``status='error'`` game entry for a setup failure."""
    reason = getattr(exc, "reason", None) or type(exc).__name__
    return {
        "seed": seed,
        "policy": policy_name,
        "game_id": f"seed-{seed}-{policy_name}",
        "status": "error",
        "stop_reason": reason,
        "score": 0,
        "max_tile": 0,
        "moves": 0,
        "achievements": [],
        "median_decision_ms": 0.0,
        "max_decision_ms": 0.0,
        "run_ids_sha256": _sha256_run_ids([]),
        "game_json": None,
        "replay": None,
    }


def _attach_replay(
    entry: dict[str, Any],
    outcome: GameOutcome,
    replay_fn: Callable[[Path], ReplayRecord] | None,
    turn: Any | None,
) -> dict[str, Any]:
    """Invoke the replay assembler for a completed/halted game and record its result."""
    game_path = (
        Path(outcome.game_json)
        if outcome.game_json
        else (Path(outcome.terminal_path) if outcome.terminal_path else None)
    )
    if game_path is None or not game_path.exists():
        entry["replay"] = {"error": "no_game_index"}
        return entry
    try:
        if replay_fn is not None:
            record = replay_fn(game_path)
        elif turn is not None:
            record = assemble_replay(game_path, turn=turn)
        else:
            entry["replay"] = {"error": "replay_unavailable"}
            return entry
    except Exception as exc:  # noqa: BLE001 — replay failures are recorded, never hidden
        reason = getattr(exc, "reason", None) or type(exc).__name__
        logger.warning("replay failed game=%s error=%s", entry.get("game_id"), reason)
        entry["replay"] = {"error": reason}
        return entry
    entry["replay"] = {
        "webp": str(record.webp),
        "poster": str(record.poster),
        "bytes": int(record.bytes),
        "frames": int(record.frames),
        "width": int(getattr(record, "width", 0)),
        "height": int(getattr(record, "height", 0)),
    }
    return entry


def _compute_summary(
    seeds: Sequence[int],
    games: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """Compute per-seed comparisons, tile shares, targets, and baseline comparison."""
    measured_auto = [
        g
        for g in games
        if g.get("policy") == "expectimax" and g.get("status") in MEASURED_STATUSES
    ]
    count = len(measured_auto)

    shares: dict[str, float] = {}
    for threshold in SHARE_THRESHOLDS:
        hits = sum(1 for g in measured_auto if int(g.get("max_tile", 0)) >= threshold)
        shares[str(threshold)] = (hits / count) if count > 0 else 0.0

    targets: dict[str, dict[str, Any]] = {
        "2048": {
            "target": TARGET_2048,
            "measured": shares["2048"],
            "met": shares["2048"] >= TARGET_2048,
        },
        "4096": {
            "target": TARGET_4096,
            "measured": shares["4096"],
            "met": shares["4096"] >= TARGET_4096,
        },
    }

    per_seed: list[dict[str, Any]] = []
    for seed in seeds:
        auto = next(
            (g for g in games if g.get("seed") == seed and g.get("policy") == "expectimax"),
            None,
        )
        base = next(
            (g for g in games if g.get("seed") == seed and g.get("policy") == "baseline"),
            None,
        )
        auto_score = (
            int(auto["score"])
            if auto is not None and auto.get("status") in MEASURED_STATUSES
            else None
        )
        base_score = (
            int(base["score"])
            if base is not None and base.get("status") in MEASURED_STATUSES
            else None
        )
        beats = auto_score is not None and base_score is not None and auto_score > base_score
        per_seed.append(
            {
                "seed": seed,
                "auto_score": auto_score,
                "base_score": base_score,
                "beats_baseline": beats,
            }
        )

    all_beat = len(per_seed) > 0 and all(item["beats_baseline"] for item in per_seed)
    return {
        "per_seed": per_seed,
        "shares": shares,
        "targets": targets,
        "all_seeds_beat_baseline": all_beat,
    }


def _build_results(
    seeds: Sequence[int],
    games: Sequence[dict[str, Any]],
    versions: dict[str, Any],
    unattended: bool,
    *,
    max_moves: int | None = None,
    settle_ms: int | None = None,
) -> dict[str, Any]:
    """Assemble the complete ``taketurn-demo/autoplayer-bench/1`` results payload."""
    return {
        "schema": BENCH_SCHEMA_ID,
        "date": datetime.now(UTC).strftime("%Y-%m-%d"),
        "host": _host_block(unattended, max_moves=max_moves, settle_ms=settle_ms),
        "versions": versions,
        "seeds": list(seeds),
        "games": list(games),
        "summary": _compute_summary(seeds, games),
    }


def _write_results(out_path: Path, results: dict[str, Any]) -> None:
    """Atomically write ``results`` to ``out_path``."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    _atomic_write_json(out_path, results)


def run_benchmark(
    seeds: Sequence[int],
    out: Path | str,
    *,
    resume: bool,
    player_factory: Callable[[int, str], GameOutcome],
    replay_fn: Callable[[Path], ReplayRecord] | None = None,
    turn: Any | None = None,
    unattended: bool = False,
    on_game: Callable[[dict[str, Any]], None] | None = None,
    max_moves: int | None = None,
    settle_ms: int = 60,
) -> dict[str, Any]:
    """Run the expectimax-vs-baseline benchmark across ``seeds`` and persist results atomically.

    Args:
        seeds: Ordered sequence of positive integer seeds to benchmark.
        out: Destination path for the ``taketurn-demo/autoplayer-bench/1`` JSON file.
        resume: When ``True`` and ``out`` exists, verify version compatibility and skip
            already-terminal ``(seed, policy)`` pairs.
        player_factory: Callable ``(seed, policy_name) -> GameOutcome`` that executes one
            game in a fresh session. Raising :class:`PlayerError` or :class:`HarnessError`
            records ``status="error"`` and continues.
        replay_fn: Optional replay assembler override ``(game_path) -> ReplayRecord``.
        turn: Optional ``TakeTurn`` facade used by :func:`assemble_replay` when
            ``replay_fn`` is not provided.
        unattended: Whether the host no-sleep/no-lock precondition flag is set.
        on_game: Optional callback invoked with each newly recorded game entry after
            the results file has been atomically written.
        max_moves: Optional move cap per game (must be >= 1 when set).
        settle_ms: Post-key settle time in milliseconds recorded in host metadata.

    Returns:
        The final ``taketurn-demo/autoplayer-bench/1`` results dictionary.

    Raises:
        BenchError: With ``reason="invalid_max_moves"`` if ``max_moves < 1``,
            ``reason="results_unreadable"`` if an existing resume file is corrupt or
            has an unexpected schema, or ``reason="resume_mismatch"`` if hashes or
            run parameters differ.
    """
    if max_moves is not None and max_moves < 1:
        raise BenchError(f"max_moves must be >= 1, got {max_moves}", reason="invalid_max_moves")

    out_path = Path(out)
    seeds_list = [int(s) for s in seeds]

    current_versions = _versions_block(
        engine_settings_hash=ExpectimaxPolicy().settings.settings_hash,
        corpus_sha256=_sha256_file(CORPUS_PATH),
        taketurn_version=_taketurn_version(),
        game_commit=_git_head(GAME_ROOT),
        harness_commit=_git_head(DEMO_ROOT),
    )

    existing_games: list[dict[str, Any]] = []
    if resume and out_path.exists():
        existing = _load_results(out_path)
        _check_resume_compatible(
            existing,
            current_versions,
            max_moves=max_moves,
            settle_ms=settle_ms,
        )
        existing_games = list(existing.get("games", []))

    games: list[dict[str, Any]] = existing_games
    done_pairs = _terminal_pairs(games)
    executed = 0

    for seed in seeds_list:
        for policy_name in ("expectimax", "baseline"):
            if (seed, policy_name) in done_pairs:
                logger.debug("skip seed=%d policy=%s (already terminal)", seed, policy_name)
                continue
            try:
                outcome = player_factory(seed, policy_name)
            except (PlayerError, HarnessError) as exc:
                reason = getattr(exc, "reason", None) or type(exc).__name__
                logger.warning(
                    "autoplayer: game seed=%d policy=%s error: %s(%s)",
                    seed,
                    policy_name,
                    type(exc).__name__,
                    reason,
                )
                entry = _error_game_entry(seed, policy_name, exc)
            else:
                entry = _game_entry_from_outcome(seed, policy_name, outcome)
                entry = _attach_replay(entry, outcome, replay_fn, turn)

            games.append(entry)
            done_pairs.add((seed, policy_name))
            executed += 1
            results = _build_results(
                seeds_list,
                games,
                current_versions,
                unattended,
                max_moves=max_moves,
                settle_ms=settle_ms,
            )
            _write_results(out_path, results)
            if on_game is not None:
                on_game(entry)

    results = _build_results(
        seeds_list,
        games,
        current_versions,
        unattended,
        max_moves=max_moves,
        settle_ms=settle_ms,
    )
    if executed == 0 and not out_path.exists():
        _write_results(out_path, results)
    return results
