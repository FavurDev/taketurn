"""CatalogueDriver CLI and composition root for the Phase 7 clip-catalogue pipeline.

Exposes the ``inventory``, ``raw``, ``cut``, ``manifest``, and ``verify`` subcommands
over the committed Phase 7 harness modules. Builds at most one :class:`taketurn.TakeTurn`
facade per invocation, closes it in a ``finally`` block via
:func:`harness.teardown.bounded_teardown`, emits one machine-parsable ``CATALOGUE=``
record per clip with masked values, and maps typed failures to exit codes 0/1/2/64.
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
import time
import traceback
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, NoReturn, TextIO

from taketurn import TakeTurn

from harness.captions import derive_captions, derive_stop_reason
from harness.catalogue import CLIP_SPECS, RETAINED_CANDIDATES, ClipSpec, get_spec
from harness.config import load_config
from harness.cuts import build_cut, probe_webp
from harness.errors import CatalogueError, HarnessConfigError, HarnessError
from harness.manifest import (
    CutFacts,
    ManifestEntry,
    RawFacts,
    WatchFacts,
    parse_manifest,
    render_manifest,
    validate_manifest,
)
from harness.rawcopy import (
    RawSource,
    derive_frames,
    export_raw,
    load_caption_package,
    try_read_json,
    verify_raw,
    write_json_lf,
)
from harness.runrecord import RunRecord
from harness.secret_scan import mask_value
from harness.teardown import bounded_teardown

EXIT_OK: Final[int] = 0
EXIT_VIOLATIONS: Final[int] = 1
EXIT_ERROR: Final[int] = 2
EXIT_USAGE: Final[int] = 64

INVENTORY_SCHEMA: Final[str] = "taketurn-demo/run-inventory/1"
INVENTORY_REL_PATH: Final[str] = "docs/evidence/phase-7-sprint-1/run-inventory.json"
RAW_REL_ROOT: Final[str] = "clips/raw"
CUTS_REL_ROOT: Final[str] = "clips/cuts"
MANIFEST_REL_PATH: Final[str] = "clips/MANIFEST.md"
WATCH_REL_ROOT: Final[str] = "clips/watch"

STEP_NAMES: Final[tuple[str, ...]] = ("inventory", "raw", "cut", "manifest", "verify")
PASSING_STATUSES: Final[tuple[str, ...]] = ("completed", "passed")
TIER_FRESH: Final[str] = "fresh"
TIER_RETAINED: Final[str] = "retained"

REASON_STORAGE_UNAVAILABLE: Final[str] = "storage_unavailable"
REASON_UNKNOWN_CLIP: Final[str] = "unknown_clip"
REASON_INTERNAL: Final[str] = "internal_error"
REASON_MANIFEST: Final[str] = "manifest"
_PENDING_HINT: Final[str] = (
    "pending: cut/watch validation deferred (cut stage not reached); "
    "pass --require-watch to enforce strict manifest validation"
)

_CLIP_ID_RE: Final[re.Pattern[str]] = re.compile(r"^[0-9]{2}$")
_MANIFEST_CLIP_RE: Final[re.Pattern[str]] = re.compile(r"\bclip\s+([0-9]{2})\b")
_MAX_HINTS_PER_CLIP: Final[int] = 5


class _UsageError(Exception):
    """Internal exception raised for CLI usage errors mapped to exit 64."""


class _CatalogueArgumentParser(argparse.ArgumentParser):
    """ArgumentParser subclass that raises :class:`_UsageError` instead of exiting 2."""

    def error(self, message: str) -> NoReturn:
        """Raise :class:`_UsageError` with ``message``."""
        raise _UsageError(message)


def _resolve_demo_root() -> Path:
    """Return the ``demos/2048game/taketurn-demo`` directory derived from this script."""
    return Path(__file__).resolve().parent.parent


def _repo_relative(path: Path, demo_root: Path) -> str:
    """Format ``path`` relative to ``demo_root`` when possible, using POSIX slashes."""
    try:
        return path.resolve().relative_to(demo_root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _sanitize_message(message: str, demo_root: Path) -> str:
    """Strip any absolute ``demo_root`` prefix from ``message`` so paths stay repo-relative."""
    resolved_root = demo_root.resolve()
    variants = (
        f"{resolved_root}\\",
        f"{resolved_root}/",
        str(resolved_root),
        f"{resolved_root.as_posix()}/",
        resolved_root.as_posix(),
    )
    sanitized = message
    for prefix in variants:
        if prefix in sanitized:
            sanitized = sanitized.replace(prefix, "")
    return sanitized


def _mask_if_secret(value: str) -> str:
    """Mask secret-shaped values (32+ chars) while preserving short slugs and run IDs."""
    if len(value) >= 32:
        return mask_value(value)
    return value


def _emit(
    step: str,
    clip: str,
    status: str,
    *,
    reason: str | None = None,
    run_id: str | None = None,
    elapsed_s: float | None = None,
    stream: TextIO | None = None,
) -> None:
    """Write one machine-parsable ``CATALOGUE=`` line with masked values to ``stream``."""
    out = sys.stdout if stream is None else stream
    segments: list[str] = [
        f"CATALOGUE={clip}",
        f"STEP={step}",
        f"STATUS={status}",
    ]
    if reason is not None:
        segments.append(f"REASON={_mask_if_secret(reason)}")
    if run_id is not None:
        segments.append(f"RUN_ID={_mask_if_secret(run_id)}")
    if elapsed_s is not None:
        segments.append(f"ELAPSED_S={elapsed_s:.1f}")
    out.write(" ".join(segments) + "\n")
    out.flush()


def _hint(
    message: str,
    *,
    stream: TextIO | None = None,
    demo_root: Path | None = None,
) -> None:
    """Write a single-line human-readable hint with repo-relative paths to ``stream``."""
    err = sys.stderr if stream is None else stream
    root = _resolve_demo_root() if demo_root is None else demo_root
    single_line = " ".join(_sanitize_message(message, root).splitlines())
    err.write(single_line + "\n")
    err.flush()


def _add_shared_options(parser: argparse.ArgumentParser) -> None:
    """Attach the shared CatalogueDriver CLI options to ``parser``."""
    parser.add_argument("--clip", dest="clip", default=None, help="Two-digit clip ID (01..12).")
    parser.add_argument("--all", action="store_true", default=False, help="Process all 12 clips.")
    parser.add_argument(
        "--run-id",
        action="append",
        default=None,
        help="Explicit run ID (repeatable, order preserved).",
    )
    parser.add_argument(
        "--run-ids-file",
        default=None,
        help="Path to a newline-delimited run-ID file (mutually exclusive with --run-id).",
    )
    parser.add_argument(
        "--failure-label",
        default=None,
        help="Failure label for tier-3 failed packages.",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        default=False,
        help="Replace an existing clip raw directory before re-exporting.",
    )
    parser.add_argument(
        "--storage-root",
        action="append",
        default=None,
        help="Override the TakeTurn storage root directory (repeatable on raw, paired with --run-id).",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        default=False,
        help="Emit full tracebacks to stderr on failure.",
    )


def _build_parser() -> argparse.ArgumentParser:
    """Build the argparse parser for the five CatalogueDriver subcommands."""
    shared = _CatalogueArgumentParser(add_help=False)
    _add_shared_options(shared)

    parser = _CatalogueArgumentParser(
        prog="build_clip_catalogue",
        description="Phase 7 clip-catalogue driver.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name in STEP_NAMES:
        sub = subparsers.add_parser(name, parents=[shared])
        if name == "verify":
            sub.add_argument(
                "--require-watch",
                action="store_true",
                default=False,
                help="Strict manifest validation: missing MANIFEST.md and watch records are violations.",
            )
    return parser


def _validate_selector(args: argparse.Namespace) -> None:
    """Validate ``--clip`` and ``--all`` mutual exclusion and shape."""
    if args.clip is not None and args.all:
        raise _UsageError("--clip and --all are mutually exclusive")
    if args.clip is not None and not _CLIP_ID_RE.match(args.clip):
        raise _UsageError(f"--clip must be a two-digit id (01..12), got {args.clip!r}")
    if args.clip is None and not args.all:
        raise _UsageError("one of --clip NN or --all is required")


def _target_specs(args: argparse.Namespace) -> tuple[ClipSpec, ...]:
    """Return the ordered :class:`ClipSpec` tuple selected by ``--clip`` or ``--all``."""
    _validate_selector(args)
    if args.all:
        return CLIP_SPECS
    return (get_spec(args.clip),)


def _resolve_storage_root(storage_root_arg: str | None, demo_root: Path) -> Path:
    """Resolve and verify the storage root directory via :func:`harness.config.load_config`."""
    config = load_config(storage_root=storage_root_arg)
    resolved = Path(config.storage_root)
    if not resolved.is_dir():
        raise CatalogueError(
            f"storage root is unavailable: {_repo_relative(resolved, demo_root)}",
            reason=REASON_STORAGE_UNAVAILABLE,
        )
    return resolved


def _load_harness_records(
    storage_root: Path,
) -> tuple[tuple[RunRecord, ...], tuple[tuple[str, str], ...]]:
    """Read harness run records under ``<storage_root>/harness-records/*.json``.

    Never raises on corrupt or unparseable records; every defect is returned in
    the second tuple as ``(relative_path, error_text)``.
    """
    records: list[RunRecord] = []
    unreadable: list[tuple[str, str]] = []
    records_dir = storage_root / "harness-records"
    if not records_dir.is_dir():
        return ((), ())

    for path in sorted(records_dir.glob("*.json")):
        rel_path = path.relative_to(storage_root).as_posix()
        payload = try_read_json(path)
        if not isinstance(payload, Mapping):
            unreadable.append((rel_path, "unreadable record"))
            continue
        try:
            record = RunRecord.from_dict(dict(payload))
        except (HarnessError, ValueError, KeyError, TypeError) as exc:
            unreadable.append((rel_path, str(exc)))
            continue
        records.append(record)
    return (tuple(records), tuple(unreadable))


def _probe_candidate(
    turn: Any,
    run_id: str,
    *,
    tier: str,
    default_status: str,
    extra_turns: Sequence[Any] = (),
) -> dict[str, object]:
    """Resolve ``run_id`` through ``turn.runs.load`` into an inventory candidate dict."""
    resolvable = False
    frame_count = 0
    status = default_status
    for candidate_turn in (turn, *extra_turns):
        try:
            package = candidate_turn.runs.load(run_id)
            resolvable = True
            frame_count = len(derive_frames(package))
            status = str(package.status)
            break
        except Exception:
            resolvable = False
    return {
        "run_id": run_id,
        "tier": tier,
        "status": status,
        "frame_count": frame_count,
        "resolvable": resolvable,
        "source_commit": None,
    }


def _candidates_for_clip(
    turn: Any,
    spec: ClipSpec,
    records: Sequence[RunRecord],
    unreadable: Sequence[tuple[str, str]],
    *,
    extra_turns: Sequence[Any] = (),
    demo_root: Path | None = None,
) -> list[dict[str, object]]:
    """Build the ordered ADR-703 candidate list for ``spec``."""
    del unreadable  # Document-level unreadable records cannot be attributed to a clip.
    candidates: list[dict[str, object]] = []
    seen_ids: set[str] = set()
    for record in records:
        if record.clip == spec.clip_id and record.run_id not in seen_ids:
            seen_ids.add(record.run_id)
            candidates.append(
                _probe_candidate(
                    turn,
                    record.run_id,
                    tier=TIER_FRESH,
                    default_status=record.status,
                    extra_turns=extra_turns,
                )
            )
    if demo_root is not None:
        source_json = demo_root / RAW_REL_ROOT / f"clip-{spec.clip_id}" / "SOURCE.json"
        source_payload = try_read_json(source_json) if source_json.is_file() else None
        if isinstance(source_payload, Mapping):
            raw_run_ids = source_payload.get("run_ids")
            if isinstance(raw_run_ids, list):
                for raw_rid in raw_run_ids:
                    rid = str(raw_rid)
                    if rid not in seen_ids:
                        seen_ids.add(rid)
                        candidates.append(
                            _probe_candidate(
                                turn,
                                rid,
                                tier=TIER_FRESH,
                                default_status="unknown",
                                extra_turns=extra_turns,
                            )
                        )
    for clip_id, run_id in RETAINED_CANDIDATES:
        if clip_id == spec.clip_id and run_id not in seen_ids:
            seen_ids.add(run_id)
            candidates.append(
                _probe_candidate(
                    turn,
                    run_id,
                    tier=TIER_RETAINED,
                    default_status="unknown",
                    extra_turns=extra_turns,
                )
            )
    return candidates


def _select_for_clip(
    spec: ClipSpec,
    candidates: Sequence[Mapping[str, object]],
) -> tuple[tuple[str, ...] | None, str]:
    """Apply ADR-703 tier precedence and return ``(selected_run_ids, selection_reason)``."""
    fresh = [
        str(c["run_id"])
        for c in candidates
        if c.get("tier") == TIER_FRESH
        and bool(c.get("resolvable"))
        and str(c.get("status")) in PASSING_STATUSES
    ]
    if fresh:
        return (tuple(fresh[: spec.run_count]), "tier-1 fresh passed package")

    retained = [
        str(c["run_id"])
        for c in candidates
        if c.get("tier") == TIER_RETAINED
        and bool(c.get("resolvable"))
        and str(c.get("status")) in PASSING_STATUSES
    ]
    if retained:
        return (tuple(retained[: spec.run_count]), "tier-2 retained passed package")

    failed = [
        c for c in candidates if bool(c.get("resolvable")) and str(c.get("status")) == "failed"
    ]
    if failed:
        return (None, "tier-3 labelled failed package (requires --failure-label)")

    return (None, "tier-3 disclosed gap (no resolvable candidate)")


def _build_inventory(
    turn: Any,
    storage_root: Path,
    *,
    extra_roots: Sequence[Path] = (),
    extra_turns: Sequence[Any] = (),
    demo_root: Path | None = None,
) -> dict[str, object]:
    """Build the read-only ``taketurn-demo/run-inventory/1`` document for all 12 clips."""
    all_records: list[RunRecord] = []
    all_unreadable: list[tuple[str, str]] = []
    for root in (storage_root, *extra_roots):
        root_records, root_unreadable = _load_harness_records(root)
        all_records.extend(root_records)
        all_unreadable.extend(root_unreadable)
    records = tuple(all_records)
    unreadable = tuple(all_unreadable)
    rows: list[dict[str, object]] = []
    for spec in CLIP_SPECS:
        candidates = _candidates_for_clip(
            turn,
            spec,
            records,
            unreadable,
            extra_turns=extra_turns,
            demo_root=demo_root,
        )
        selected, reason = _select_for_clip(spec, candidates)
        rows.append(
            {
                "clip_id": spec.clip_id,
                "candidates": candidates,
                "selected": None if selected is None else list(selected),
                "selection_reason": reason,
            }
        )
    return {
        "schema": INVENTORY_SCHEMA,
        "generated_at": datetime.now(UTC).isoformat(),
        "clips": rows,
        "unreadable": [{"path": path, "error": error} for path, error in unreadable],
    }


def _run_inventory(
    args: argparse.Namespace,
    turn: Any,
    storage_root: Path,
    demo_root: Path,
    *,
    extra_roots: Sequence[Path] = (),
    extra_turns: Sequence[Any] = (),
) -> int:
    """Execute the ``inventory`` subcommand and write ``run-inventory.json``."""
    target_specs = _target_specs(args)
    target_ids = frozenset(spec.clip_id for spec in target_specs)
    start = time.monotonic()
    payload = _build_inventory(
        turn,
        storage_root,
        extra_roots=extra_roots,
        extra_turns=extra_turns,
        demo_root=demo_root,
    )
    out_path = demo_root / INVENTORY_REL_PATH
    out_path.parent.mkdir(parents=True, exist_ok=True)
    write_json_lf(out_path, payload)
    elapsed = time.monotonic() - start
    clips_rows = payload["clips"]
    if isinstance(clips_rows, list):
        for row in clips_rows:
            if isinstance(row, Mapping):
                clip_id = str(row["clip_id"])
                if clip_id in target_ids:
                    _emit("inventory", clip_id, "ok", elapsed_s=elapsed)
    return EXIT_OK


def _selected_run_ids(turn: Any, storage_root: Path, spec: ClipSpec) -> tuple[str, ...]:
    """Resolve run IDs for ``spec`` from the in-memory ADR-703 selection."""
    records, unreadable = _load_harness_records(storage_root)
    candidates = _candidates_for_clip(turn, spec, records, unreadable)
    selected, _reason = _select_for_clip(spec, candidates)
    return () if selected is None else selected


def _resolve_explicit_run_ids(
    args: argparse.Namespace,
    demo_root: Path,
) -> tuple[str, ...] | None:
    """Resolve explicit run IDs from ``--run-id`` or ``--run-ids-file``."""
    run_id_args: list[str] | None = getattr(args, "run_id", None)
    run_ids_file: str | None = getattr(args, "run_ids_file", None)
    if run_id_args and run_ids_file:
        raise _UsageError("--run-id and --run-ids-file are mutually exclusive")
    if run_id_args:
        return tuple(run_id_args)
    if run_ids_file is None:
        return None
    file_path = Path(run_ids_file)
    if not file_path.is_absolute() and not file_path.is_file():
        file_path = demo_root / file_path
    if not file_path.is_file():
        raise _UsageError(f"--run-ids-file not found: {run_ids_file}")
    ids = tuple(
        line.strip() for line in file_path.read_text(encoding="utf-8").splitlines() if line.strip()
    )
    if not ids:
        raise _UsageError(f"--run-ids-file is empty: {run_ids_file}")
    return ids


def _resolve_raw_storage_roots(
    args: argparse.Namespace,
    demo_root: Path,
) -> tuple[Path, dict[str, Path] | None]:
    """Resolve one or per-run storage roots for the ``raw`` subcommand."""
    raw_roots: list[str] | None = args.storage_root
    if not raw_roots:
        return _resolve_storage_root(None, demo_root), None
    if len(raw_roots) == 1:
        return _resolve_storage_root(raw_roots[0], demo_root), None
    explicit_ids = _resolve_explicit_run_ids(args, demo_root)
    if not explicit_ids or len(raw_roots) != len(explicit_ids):
        raise _UsageError("--storage-root count must match --run-id count when repeated")
    resolved_roots = [_resolve_storage_root(root_arg, demo_root) for root_arg in raw_roots]
    per_run_roots = dict(zip(explicit_ids, resolved_roots, strict=True))
    return resolved_roots[0], per_run_roots


def _run_raw(
    args: argparse.Namespace,
    turn: Any,
    storage_root: Path,
    demo_root: Path,
    *,
    per_run_turns: Mapping[str, Any] | None = None,
    per_run_roots: Mapping[str, Path] | None = None,
) -> int:
    """Execute the ``raw`` subcommand for the selected clip(s)."""
    specs = _target_specs(args)
    dest_root = demo_root / RAW_REL_ROOT
    for spec in specs:
        start = time.monotonic()
        explicit_ids = _resolve_explicit_run_ids(args, demo_root)
        run_ids = (
            explicit_ids
            if explicit_ids is not None
            else _selected_run_ids(turn, storage_root, spec)
        )
        if not run_ids:
            raise CatalogueError(
                f"no run id selected for clip {spec.clip_id}",
                reason="run_not_found",
                clip_id=spec.clip_id,
            )
        clip_dir = dest_root / f"clip-{spec.clip_id}"
        if args.replace and clip_dir.exists():
            shutil.rmtree(clip_dir)
        elif clip_dir.exists():
            try:
                existing_violations = verify_raw(
                    clip_dir,
                    storage_root=None if per_run_roots is not None else storage_root,
                )
            except CatalogueError:
                existing_violations = ["existing raw directory is unreadable"]
            if existing_violations:
                raise CatalogueError(
                    f"destination clip-{spec.clip_id} exists and differs; refresh needs --replace",
                    reason="raw_exists",
                    clip_id=spec.clip_id,
                )
        progress_cb = (
            (lambda msg: (sys.stderr.write(msg + "\n"), sys.stderr.flush(), None)[2])
            if len(run_ids) > 10
            else None
        )
        raw = export_raw(
            turn,
            spec,
            run_ids,
            storage_root=storage_root,
            dest_root=dest_root,
            failure_label=args.failure_label,
            turns=per_run_turns,
            storage_roots=per_run_roots,
            progress_callback=progress_cb,
        )
        _emit(
            "raw",
            spec.clip_id,
            "ok",
            run_id=raw.run_ids[0],
            elapsed_s=time.monotonic() - start,
        )
    return EXIT_OK


def _run_cut(
    args: argparse.Namespace,
    turn: Any,
    demo_root: Path,
) -> int:
    """Execute the ``cut`` subcommand for the selected clip(s)."""
    specs = _target_specs(args)
    cuts_root = demo_root / CUTS_REL_ROOT
    for spec in specs:
        start = time.monotonic()
        raw_dir = demo_root / RAW_REL_ROOT / f"clip-{spec.clip_id}"
        source_payload = try_read_json(raw_dir / "SOURCE.json")
        if not isinstance(source_payload, Mapping):
            raise CatalogueError(
                f"SOURCE.json missing or invalid for clip {spec.clip_id}",
                reason="source_unreadable",
                clip_id=spec.clip_id,
            )
        raw = RawSource.from_dict(source_payload, raw_dir=raw_dir)
        package = load_caption_package(raw_dir, raw.run_ids[0])
        captions = derive_captions(package, spec)
        stop_reason = derive_stop_reason(package, spec)
        build_cut(
            turn,
            spec,
            raw,
            captions,
            stop_reason,
            dest_root=cuts_root,
        )
        _emit(
            "cut",
            spec.clip_id,
            "ok",
            run_id=raw.run_ids[0],
            elapsed_s=time.monotonic() - start,
        )
    return EXIT_OK


def _collect_manifest_facts(
    demo_root: Path,
) -> tuple[dict[str, RawFacts], dict[str, CutFacts], dict[str, WatchFacts]]:
    """Collect raw, cut, and watch facts from ``demo_root/clips`` for manifest rendering."""
    raws: dict[str, RawFacts] = {}
    cuts: dict[str, CutFacts] = {}
    watches: dict[str, WatchFacts] = {}
    for spec in CLIP_SPECS:
        clip_id = spec.clip_id
        raw_dir = demo_root / RAW_REL_ROOT / f"clip-{clip_id}"
        payload = try_read_json(raw_dir / "SOURCE.json")
        if not isinstance(payload, Mapping):
            # IMPLEMENTATION DECISION: Skip unsourced clips (e.g. clips 10-12, F-P7-01/F-P7-02)
            # instead of raising so partial manifests can be rendered without weakening
            # validate_manifest's 12-entry rule. Present-but-malformed mappings still raise
            # via RawSource.from_dict. Alternatives: relax render_manifest or validate_manifest.
            continue
        raw = RawSource.from_dict(payload, raw_dir=raw_dir)
        raws[clip_id] = RawFacts(
            clip_id=clip_id,
            run_ids=raw.run_ids,
            package_status=tuple(sorted(raw.package_status.items())),
            failure_label=raw.failure_label,
            raw_path=f"{RAW_REL_ROOT}/clip-{clip_id}",
            frame_count=raw.frame_count,
        )
        webp_path = demo_root / CUTS_REL_ROOT / f"clip-{clip_id}.webp"
        if webp_path.exists():
            probe = probe_webp(webp_path)
            cuts[clip_id] = CutFacts(
                clip_id=clip_id,
                cut_path=f"{CUTS_REL_ROOT}/clip-{clip_id}.webp",
                captions_path=f"{CUTS_REL_ROOT}/clip-{clip_id}.captions.json",
                preset=spec.preset,
                duration_ms=probe.duration_ms,
                bytes=probe.bytes,
            )
        watch_path = demo_root / WATCH_REL_ROOT / f"clip-{clip_id}.md"
        if watch_path.exists():
            watches[clip_id] = WatchFacts(
                clip_id=clip_id,
                watch_path=f"{WATCH_REL_ROOT}/clip-{clip_id}.md",
            )
    return (raws, cuts, watches)


def _manifest_specs_to_render(
    requested_specs: Sequence[ClipSpec],
    raws: Mapping[str, RawFacts],
    cuts: Mapping[str, CutFacts],
) -> tuple[ClipSpec, ...]:
    """Return specs eligible for ``clips/MANIFEST.md``.

    Once cuts exist (``cuts`` is non-empty), only clips with both a raw export
    (``SOURCE.json``) and a built cut are rendered so raw-only clips do not
    emit pending placeholders alongside built cuts. During the raw-only stage
    (``cuts`` empty), all clips with ``SOURCE.json`` are rendered as pending.

    Args:
        requested_specs: Ordered clip specifications requested for manifest rendering.
        raws: Mapping of two-digit ``clip_id`` to collected :class:`RawFacts`.
        cuts: Mapping of two-digit ``clip_id`` to collected :class:`CutFacts`.

    Returns:
        Tuple of specs to render into ``clips/MANIFEST.md``.
    """
    if cuts:
        return tuple(
            spec
            for spec in requested_specs
            if spec.clip_id in raws and spec.clip_id in cuts
        )
    return tuple(spec for spec in requested_specs if spec.clip_id in raws)


def _run_manifest(args: argparse.Namespace, demo_root: Path) -> int:
    """Execute the ``manifest`` subcommand: render, write LF-terminated, and validate."""
    requested_specs = _target_specs(args)
    start = time.monotonic()
    raws, cuts, watches = _collect_manifest_facts(demo_root)
    sourced_specs = _manifest_specs_to_render(requested_specs, raws, cuts)
    rendered_ids = {spec.clip_id for spec in sourced_specs}
    skipped_specs = tuple(spec for spec in requested_specs if spec.clip_id not in rendered_ids)
    if not sourced_specs:
        raise CatalogueError(
            "no sourced clips with cuts to render",
            reason="source_unreadable",
        )
    text = render_manifest(sourced_specs, raws, cuts, watches)
    manifest_path = demo_root / MANIFEST_REL_PATH
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    with manifest_path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    entries = parse_manifest(text)
    violations = validate_manifest(entries, demo_root, require_watch=False)
    status = "ok" if not violations else "violations"
    reason = None if not violations else REASON_MANIFEST
    elapsed = time.monotonic() - start
    for spec in sourced_specs:
        _emit("manifest", spec.clip_id, status, reason=reason, elapsed_s=elapsed)
    for spec in skipped_specs:
        missing = "no SOURCE.json" if spec.clip_id not in raws else "no built cut"
        _hint(
            f"clip {spec.clip_id}: {missing} — not rendered "
            "(incomplete clip, gap reported by validate_manifest)",
            demo_root=demo_root,
        )
    for violation in violations[:_MAX_HINTS_PER_CLIP]:
        _hint(violation, demo_root=demo_root)
    return EXIT_OK if not violations else EXIT_VIOLATIONS


def _cut_stage_pending(demo_root: Path, clip_ids: Sequence[str]) -> bool:
    """Return ``True`` when the cut/watch stage has not been reached for ``clip_ids``."""
    manifest_path = demo_root / MANIFEST_REL_PATH
    if not manifest_path.is_file():
        return True
    try:
        text = manifest_path.read_text(encoding="utf-8")
        entries = parse_manifest(text)
    except (OSError, UnicodeDecodeError):
        return True
    if len(entries) < len(CLIP_SPECS):
        return True

    by_clip: dict[str, ManifestEntry] = {}
    for entry in entries:
        by_clip.setdefault(entry.clip_id, entry)

    for clip_id in clip_ids:
        clip_entry = by_clip.get(clip_id)
        if clip_entry is None:
            return True
        status = clip_entry.get("Status")
        if status is None or status.strip() in ("", "pending"):
            return True
        cut_path = demo_root / CUTS_REL_ROOT / f"clip-{clip_id}.webp"
        if not cut_path.is_file():
            return True
        watch_path = demo_root / WATCH_REL_ROOT / f"clip-{clip_id}.md"
        if not watch_path.is_file():
            return True

    return False


def _per_run_roots_for_raw(
    raw_dir: Path,
    storage_roots: Sequence[Path],
) -> dict[str, Path] | None:
    """Map each ledger ``run_id`` in ``raw_dir/SOURCE.json`` to its matching root."""
    if len(storage_roots) <= 1:
        return None
    payload = try_read_json(raw_dir / "SOURCE.json")
    if not isinstance(payload, Mapping):
        return None
    raw_run_ids = payload.get("run_ids")
    if not isinstance(raw_run_ids, list):
        return None
    mapping: dict[str, Path] = {}
    for raw_rid in raw_run_ids:
        rid = str(raw_rid)
        for root in storage_roots:
            if (root / "runs" / rid / "manifest.json").is_file():
                mapping[rid] = root
                break
    return mapping or None


def _run_verify(
    args: argparse.Namespace,
    storage_root: Path,
    demo_root: Path,
    *,
    storage_roots: Sequence[Path] | None = None,
) -> int:
    """Execute the ``verify`` subcommand with staged raw and optional strict manifest gating."""
    specs = _target_specs(args)
    require_watch = bool(getattr(args, "require_watch", False))
    if require_watch and not args.all:
        raise _UsageError("--require-watch requires --all")

    candidate_roots: tuple[Path, ...] = tuple(storage_roots) if storage_roots else (storage_root,)
    any_violation = False
    for spec in specs:
        start = time.monotonic()
        raw_dir = demo_root / RAW_REL_ROOT / f"clip-{spec.clip_id}"
        if not raw_dir.is_dir():
            violations = [f"clip {spec.clip_id}: raw directory missing"]
        else:
            per_run_roots = _per_run_roots_for_raw(raw_dir, candidate_roots)
            try:
                violations = verify_raw(
                    raw_dir,
                    storage_root=storage_root,
                    storage_roots=per_run_roots,
                )
            except CatalogueError as exc:
                if exc.reason == "source_unreadable":
                    violations = [f"clip {spec.clip_id}: {exc}"]
                else:
                    raise
        elapsed = time.monotonic() - start
        if violations:
            any_violation = True
            _emit("verify", spec.clip_id, "violations", reason="violations", elapsed_s=elapsed)
            for violation in violations[:_MAX_HINTS_PER_CLIP]:
                _hint(violation, demo_root=demo_root)
        else:
            _emit("verify", spec.clip_id, "ok", elapsed_s=elapsed)

    if args.all and require_watch:
        manifest_path = demo_root / MANIFEST_REL_PATH
        if manifest_path.is_file():
            entries = parse_manifest(manifest_path.read_text(encoding="utf-8"))
            manifest_violations = validate_manifest(entries, demo_root, require_watch=True)
            for violation in manifest_violations[:_MAX_HINTS_PER_CLIP]:
                match = _MANIFEST_CLIP_RE.search(violation)
                clip_id = match.group(1) if match is not None else "ALL"
                _emit("verify", clip_id, "violations", reason=REASON_MANIFEST)
                _hint(violation, demo_root=demo_root)
            if manifest_violations:
                any_violation = True
        else:
            _emit("verify", "ALL", "violations", reason=REASON_MANIFEST)
            _hint("clips/MANIFEST.md missing", demo_root=demo_root)
            any_violation = True

    if not require_watch and not any_violation:
        clip_ids = tuple(spec.clip_id for spec in specs)
        if _cut_stage_pending(demo_root, clip_ids):
            _hint(_PENDING_HINT, demo_root=demo_root)

    return EXIT_VIOLATIONS if any_violation else EXIT_OK


def main(
    argv: Sequence[str] | None = None,
    *,
    demo_root: Path | None = None,
) -> int:
    """Run the CatalogueDriver CLI and return an exit code in ``{0, 1, 2, 64}``.

    Args:
        argv: Optional argument sequence; defaults to ``sys.argv[1:]`` when ``None``.
        demo_root: Optional override for ``demos/2048game/taketurn-demo`` (used by tests).

    Returns:
        Exit status code: 0 (ok), 1 (validation violations), 2 (typed failure),
        or 64 (usage error / unknown clip).
    """
    resolved_demo_root = _resolve_demo_root() if demo_root is None else demo_root
    parser = _build_parser()
    try:
        args = parser.parse_args(argv)
    except _UsageError as exc:
        _hint(str(exc), demo_root=resolved_demo_root)
        _hint(
            "usage: build_clip_catalogue {inventory|raw|cut|manifest|verify} "
            "[--clip NN | --all] [--storage-root PATH]",
            demo_root=resolved_demo_root,
        )
        return EXIT_USAGE

    turns_to_close: list[Any] = []
    start = time.monotonic()
    clip_or_dash = args.clip if args.clip is not None else "--"
    try:
        if args.command == "manifest":
            return _run_manifest(args, resolved_demo_root)
        _validate_selector(args)
        if args.command == "raw":
            storage_root, per_run_roots = _resolve_raw_storage_roots(args, resolved_demo_root)
            turn = TakeTurn(storage_root=storage_root)
            turns_to_close.append(turn)
            per_run_turns: dict[str, Any] | None = None
            if per_run_roots is not None:
                turn_by_root: dict[Path, Any] = {storage_root: turn}
                for root in per_run_roots.values():
                    if root not in turn_by_root:
                        extra_turn = TakeTurn(storage_root=root)
                        turns_to_close.append(extra_turn)
                        turn_by_root[root] = extra_turn
                per_run_turns = {rid: turn_by_root[root] for rid, root in per_run_roots.items()}
            return _run_raw(
                args,
                turn,
                storage_root,
                resolved_demo_root,
                per_run_turns=per_run_turns,
                per_run_roots=per_run_roots,
            )
        if args.command in ("verify", "inventory"):
            raw_root_args = args.storage_root or [None]
            resolved_roots = [
                _resolve_storage_root(root_arg, resolved_demo_root) for root_arg in raw_root_args
            ]
            storage_root = resolved_roots[0]
            if args.command == "verify":
                return _run_verify(
                    args,
                    storage_root,
                    resolved_demo_root,
                    storage_roots=resolved_roots,
                )
            turn = TakeTurn(storage_root=storage_root)
            turns_to_close.append(turn)
            extra_roots: list[Path] = []
            extra_turns: list[Any] = []
            seen_roots: set[Path] = {storage_root}
            for root in resolved_roots[1:]:
                if root not in seen_roots:
                    seen_roots.add(root)
                    extra_turn = TakeTurn(storage_root=root)
                    turns_to_close.append(extra_turn)
                    extra_roots.append(root)
                    extra_turns.append(extra_turn)
            return _run_inventory(
                args,
                turn,
                storage_root,
                resolved_demo_root,
                extra_roots=extra_roots,
                extra_turns=extra_turns,
            )
        if args.storage_root and len(args.storage_root) > 1:
            raise _UsageError("--storage-root may only be repeated with raw, verify, or inventory")
        storage_root_arg = args.storage_root[0] if args.storage_root else None
        storage_root = _resolve_storage_root(storage_root_arg, resolved_demo_root)
        turn = TakeTurn(storage_root=storage_root)
        turns_to_close.append(turn)
        if args.command == "cut":
            return _run_cut(args, turn, resolved_demo_root)
        raise _UsageError(f"unknown command: {args.command}")
    except CatalogueError as exc:
        clip = exc.clip_id if exc.clip_id is not None else clip_or_dash
        _emit(
            args.command,
            clip,
            "error",
            reason=exc.reason,
            run_id=exc.run_id,
            elapsed_s=time.monotonic() - start,
        )
        _hint(
            f"{exc} -- see docs/phase-7 architecture CAT table for remediation",
            demo_root=resolved_demo_root,
        )
        if args.debug:
            traceback.print_exc(file=sys.stderr)
        return EXIT_USAGE if exc.reason == REASON_UNKNOWN_CLIP else EXIT_ERROR
    except (HarnessConfigError, HarnessError) as exc:
        _emit(
            args.command,
            clip_or_dash,
            "error",
            reason=exc.reason,
            elapsed_s=time.monotonic() - start,
        )
        _hint(str(exc), demo_root=resolved_demo_root)
        if args.debug:
            traceback.print_exc(file=sys.stderr)
        return EXIT_ERROR
    except _UsageError as exc:
        _hint(str(exc), demo_root=resolved_demo_root)
        return EXIT_USAGE
    except Exception as exc:
        _emit(
            args.command,
            clip_or_dash,
            "error",
            reason=REASON_INTERNAL,
            elapsed_s=time.monotonic() - start,
        )
        _hint(f"{type(exc).__name__}: {exc}", demo_root=resolved_demo_root)
        if args.debug:
            traceback.print_exc(file=sys.stderr)
        return EXIT_ERROR
    finally:
        for active_turn in turns_to_close:
            bounded_teardown(active_turn, (), ())


if __name__ == "__main__":
    raise SystemExit(main())
