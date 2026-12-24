"""RawExporter for the Phase 7 clip-catalogue pipeline (ADR-702, ADR-703).

Copies screenshot frames and package manifests byte-identically from TakeTurn
storage into an atomically published raw directory with a
``taketurn-demo/raw-source/1`` SHA-256 ledger (``SOURCE.json``), and validates
raw directories offline or against live storage via :func:`verify_raw`.

Stdlib only plus :mod:`harness.errors` (and :mod:`harness.catalogue` for type
checking). No ``taketurn`` modules are imported and no private attributes on
TakeTurn objects are accessed.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import shutil
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from harness.errors import CatalogueError

if TYPE_CHECKING:
    from harness.catalogue import ClipSpec

RAW_SOURCE_SCHEMA: Final[str] = "taketurn-demo/raw-source/1"
PLATFORM: Final[str] = "windows"
BACKEND: Final[str] = "win32"
SOURCE_FILE_NAME: Final[str] = "SOURCE.json"
PACKAGE_COPY_NAME: Final[str] = "package.json"
FRAMES_DIR_NAME: Final[str] = "frames"
CAPTION_PART_NAMES: Final[tuple[str, ...]] = (
    "operations",
    "steps",
    "diagnostics",
    "timeline",
    "instrumentation",
)
REQUIRED_CAPTION_PARTS: Final[tuple[str, ...]] = ("operations", "steps")

_CHUNK_SIZE: Final[int] = 65536
_SAFE_LABEL_CHARS: Final[frozenset[str]] = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._-"
)
_TMP_COUNTER = itertools.count()

_TT_LOAD_ERRORS: Final[tuple[tuple[str, str, str], ...]] = (
    ("RunNotFoundError", "TT-145", "not found"),
    ("RunPackageCorruptError", "TT-144", "package corrupt"),
    ("SequenceVersionError", "TT-140", "package schema unsupported"),
)


def _tt_load_error(error_name: str) -> tuple[str, str] | None:
    """Look up the ``(tt_code, description)`` pair for a TakeTurn load exception name."""
    for name, code, desc in _TT_LOAD_ERRORS:
        if name == error_name:
            return (code, desc)
    return None


@dataclass(frozen=True)
class RawFileEntry:
    """One file recorded in a ``taketurn-demo/raw-source/1`` ledger."""

    path: str
    source_ref: str
    sha256: str
    bytes: int

    def to_dict(self) -> dict[str, object]:
        """Return the JSON-serializable dictionary representation of this entry."""
        return {
            "path": self.path,
            "source_ref": self.source_ref,
            "sha256": self.sha256,
            "bytes": self.bytes,
        }


@dataclass(frozen=True)
class RawSource:
    """In-memory representation of a published raw clip directory and its ledger."""

    schema: str
    clip_id: str
    run_ids: tuple[str, ...]
    package_status: Mapping[str, str]
    failure_label: str | None
    source_commit: str | None
    platform: str
    backend: str
    files: tuple[RawFileEntry, ...]
    frame_count: int
    copied_at: str
    raw_dir: Path

    def to_dict(self) -> dict[str, object]:
        """Return the ``SOURCE.json`` ledger payload in canonical key order."""
        return {
            "schema": self.schema,
            "clip_id": self.clip_id,
            "run_ids": list(self.run_ids),
            "package_status": dict(self.package_status),
            "failure_label": self.failure_label,
            "source_commit": self.source_commit,
            "platform": self.platform,
            "backend": self.backend,
            "files": [entry.to_dict() for entry in self.files],
            "frame_count": self.frame_count,
            "copied_at": self.copied_at,
        }

    @classmethod
    def from_dict(cls, payload: Mapping[str, object], *, raw_dir: Path) -> RawSource:
        """Construct a :class:`RawSource` from a parsed ``SOURCE.json`` mapping.

        Args:
            payload: Parsed JSON object conforming to ``taketurn-demo/raw-source/1``.
            raw_dir: Filesystem path to the raw clip directory.

        Returns:
            Populated :class:`RawSource` instance.
        """
        raw_run_ids = payload["run_ids"]
        assert isinstance(raw_run_ids, list)
        run_ids = tuple(str(item) for item in raw_run_ids)

        raw_status = payload["package_status"]
        assert isinstance(raw_status, Mapping)
        package_status = {str(k): str(v) for k, v in raw_status.items()}

        raw_files = payload["files"]
        assert isinstance(raw_files, list)
        files = tuple(
            RawFileEntry(
                path=str(entry["path"]),
                source_ref=str(entry["source_ref"]),
                sha256=str(entry["sha256"]),
                bytes=int(entry["bytes"]),
            )
            for entry in raw_files
        )

        failure_label_val = payload["failure_label"]
        source_commit_val = payload["source_commit"]
        frame_count_val = payload["frame_count"]
        assert isinstance(frame_count_val, int)

        return cls(
            schema=str(payload["schema"]),
            clip_id=str(payload["clip_id"]),
            run_ids=run_ids,
            package_status=package_status,
            failure_label=None if failure_label_val is None else str(failure_label_val),
            source_commit=None if source_commit_val is None else str(source_commit_val),
            platform=str(payload["platform"]),
            backend=str(payload["backend"]),
            files=files,
            frame_count=frame_count_val,
            copied_at=str(payload["copied_at"]),
            raw_dir=Path(raw_dir),
        )


@dataclass(frozen=True)
class FramePlan:
    """Ordered screenshot frame derived from a loaded TakeTurn run package."""

    run_id: str
    index: int
    source_ref: str
    label: str


def sha256_file(path: Path) -> str:
    """Compute the lowercase hex SHA-256 digest of ``path`` in 64 KiB chunks.

    Args:
        path: Path to the file to hash.

    Returns:
        Hexadecimal SHA-256 digest string.
    """
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        while True:
            chunk = handle.read(_CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _serialize_json_lf(payload: object) -> bytes:
    """Serialize ``payload`` as deterministic UTF-8 JSON bytes with LF line endings."""
    return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def write_json_lf(path: Path, payload: object) -> None:
    """Serialize ``payload`` as UTF-8 JSON with LF line endings.

    Args:
        path: Destination file path.
        payload: JSON-serializable object.
    """
    with Path(path).open("wb") as handle:
        handle.write(_serialize_json_lf(payload))


def copy_file(source: Path, destination: Path) -> None:
    """Copy ``source`` to ``destination`` byte-for-byte via :func:`shutil.copyfile`.

    Args:
        source: Existing source file path.
        destination: Destination file path.
    """
    shutil.copyfile(source, destination)


def sanitize_label(label: str) -> str:
    """Sanitise a frame label to Windows-safe filename characters.

    Characters outside ``A-Za-z0-9._-`` are replaced with ``_``. An empty
    input becomes ``"frame"``.

    Args:
        label: Raw operation or frame label.

    Returns:
        Non-empty sanitised label string.
    """
    text = str(label)
    cleaned = "".join(ch if ch in _SAFE_LABEL_CHARS else "_" for ch in text)
    return cleaned if cleaned else "frame"


def try_read_json(path: Path) -> object | None:
    """Read and parse JSON from ``path``, returning ``None`` on any I/O or parse error.

    Args:
        path: File path to read.

    Returns:
        Parsed JSON value, or ``None`` if unreadable or malformed.
    """
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None


def source_ref_for(resolved_path: Path, raw_ref: str, canonical_root: Path) -> str:
    """Return the storage-relative POSIX form of a source reference.

    Args:
        resolved_path: Resolved path already verified to lie inside ``canonical_root``.
        raw_ref: Original artifact reference string from the run package.
        canonical_root: Resolved canonical storage root path.

    Returns:
        Storage-relative POSIX path string.
    """
    if Path(raw_ref).is_absolute():
        return resolved_path.relative_to(canonical_root).as_posix()
    return Path(raw_ref).as_posix()


def resolve_contained(
    storage_root: Path,
    ref: str,
    *,
    clip_id: str,
    run_id: str | None,
) -> Path:
    """Resolve ``ref`` under ``storage_root`` and reject any path escaping it.

    Args:
        storage_root: Root directory of TakeTurn storage.
        ref: Relative or absolute artifact reference.
        clip_id: Two-digit clip identifier for error context.
        run_id: Optional run identifier for error context.

    Returns:
        Canonical resolved :class:`Path` inside ``storage_root``.

    Raises:
        CatalogueError: With ``reason="containment_escape"`` if the resolved
            path lies outside ``storage_root``.
    """
    root = Path(storage_root)
    candidate = Path(ref)
    target = candidate if candidate.is_absolute() else root / candidate
    resolved = target.resolve(strict=False)
    canonical_root = root.resolve(strict=False)
    if not resolved.is_relative_to(canonical_root):
        raise CatalogueError(
            f"artifact path escapes storage root: {ref}",
            reason="containment_escape",
            clip_id=clip_id,
            run_id=run_id,
        )
    return resolved


def derive_frames(package: Any) -> tuple[FramePlan, ...]:
    """Derive ordered screenshot frames from a loaded ``RunPackage``.

    Mirrors ``RunsFacade._extract_frames`` using only public ``RunPackage``,
    ``PackagedOperation``, and ``StepResult`` attributes.

    Args:
        package: Loaded TakeTurn ``RunPackage`` instance.

    Returns:
        Tuple of :class:`FramePlan` entries in ascending operation position order.
    """
    step_by_op = {step.operation_id: step for step in package.steps}
    ordered_ops = sorted(package.operations, key=lambda op: op.position)
    out: list[FramePlan] = []
    for op in ordered_ops:
        if op.family != "observe" or op.verb != "screenshot":
            continue
        step = step_by_op.get(op.operation_id)
        ref = step.artifact_ref if step is not None else None
        if ref is None:
            ref = f"runs/{package.run_id}/observations/{op.operation_id}.png"
        label = op.label
        if not label and op.args:
            label = op.args.get("label")
        if not label:
            label = op.operation_id
        out.append(
            FramePlan(
                run_id=str(package.run_id),
                index=len(out),
                source_ref=str(ref),
                label=str(label),
            )
        )
    return tuple(out)


def part_file_name(part: str, run_id: str, *, first: bool) -> str:
    """Return the deterministic raw-directory filename for a package part.

    Args:
        part: Package part stem (e.g. ``"operations"``, ``"steps"``).
        run_id: TakeTurn run identifier.
        first: Whether ``run_id`` is the clip's first (primary) run.

    Returns:
        ``"<part>.json"`` for the first run, or ``"<part>-<run_id>.json"`` for
        subsequent runs.
    """
    if first:
        return f"{part}.json"
    return f"{part}-{run_id}.json"


def _caption_part_sources(
    storage_path: Path,
    run_id: str,
    clip_id: str,
) -> list[tuple[str, str, Path]]:
    """Resolve and validate caption-relevant package parts for one run.

    Required parts (``operations``, ``steps``) must exist under ``storage_path``;
    optional parts are included only when present on disk.

    Args:
        storage_path: Root directory of TakeTurn storage.
        run_id: TakeTurn run identifier.
        clip_id: Two-digit clip identifier for error context.

    Returns:
        Ordered list of ``(part, source_ref, resolved_path)`` tuples.

    Raises:
        CatalogueError: With ``reason="containment_escape"`` if a part escapes
            ``storage_path``, or ``reason="run_not_found"`` (``tt_code="TT-144"``)
            if a required part is missing.
    """
    sources: list[tuple[str, str, Path]] = []
    for part in CAPTION_PART_NAMES:
        source_ref = f"runs/{run_id}/{part}.json"
        path = resolve_contained(
            storage_path,
            source_ref,
            clip_id=clip_id,
            run_id=run_id,
        )
        if path.is_file():
            sources.append((part, source_ref, path))
        elif part in REQUIRED_CAPTION_PARTS:
            raise CatalogueError(
                f"package part missing: {source_ref}",
                reason="run_not_found",
                clip_id=clip_id,
                run_id=run_id,
                tt_code="TT-144",
            )
    return sources


def load_caption_package(
    raw_dir: Path,
    run_id: str | None = None,
) -> Mapping[str, Any]:
    """Assemble the six-part RunPackage mapping from a raw clip directory only.

    Reads ``SOURCE.json``, the run's manifest copy, and any caption parts
    present inside ``raw_dir``. Never consults a TakeTurn storage root.

    Args:
        raw_dir: Path to the committed ``clips/raw/clip-NN`` directory.
        run_id: Optional run identifier recorded in ``SOURCE.json``; defaults to
            the first (primary) run ID.

    Returns:
        Mapping containing ``"manifest"`` and any present caption part documents
        (``"operations"``, ``"steps"``, ``"diagnostics"``, ``"timeline"``,
        ``"instrumentation"``).

    Raises:
        CatalogueError: With ``reason="source_unreadable"`` if ``SOURCE.json``
            or the manifest copy is missing/invalid, or ``reason="run_not_found"``
            if ``run_id`` is not recorded in ``SOURCE.json``.
    """
    raw_path = Path(raw_dir)
    payload = try_read_json(raw_path / SOURCE_FILE_NAME)
    if not isinstance(payload, Mapping):
        raise CatalogueError(
            f"SOURCE.json missing or invalid in {raw_path.name}",
            reason="source_unreadable",
        )
    run_ids = payload.get("run_ids")
    if not isinstance(run_ids, list) or not run_ids:
        raise CatalogueError(
            f"SOURCE.json has no run_ids in {raw_path.name}",
            reason="source_unreadable",
        )
    run_id_strs = [str(item) for item in run_ids]
    chosen = run_id if run_id is not None else run_id_strs[0]
    if chosen not in run_id_strs:
        raise CatalogueError(
            f"run id {chosen} not recorded in SOURCE.json",
            reason="run_not_found",
            run_id=chosen,
        )
    first = chosen == run_id_strs[0]

    manifest_name = PACKAGE_COPY_NAME if first else f"package-{chosen}.json"
    manifest = try_read_json(raw_path / manifest_name)
    if not isinstance(manifest, Mapping):
        raise CatalogueError(
            f"package manifest missing or invalid: {manifest_name}",
            reason="source_unreadable",
        )
    if "manifest" in manifest:
        return manifest

    assembled: dict[str, Any] = {"manifest": manifest}
    for part in CAPTION_PART_NAMES:
        part_data = try_read_json(raw_path / part_file_name(part, chosen, first=first))
        if part_data is not None:
            assembled[part] = part_data
    return assembled


def _load_package(turn: Any, run_id: str, *, clip_id: str) -> Any:
    """Load ``run_id`` through ``turn.runs.load`` and wrap TT load errors."""
    try:
        return turn.runs.load(run_id)
    except Exception as exc:
        exc_name = type(exc).__name__
        mapped = _tt_load_error(exc_name)
        if mapped is None:
            exc_code = getattr(exc, "code", None)
            if exc_code == "TT-145":
                mapped = ("TT-145", "not found")
            elif exc_code == "TT-144":
                mapped = ("TT-144", "package corrupt")
            elif exc_code == "TT-140":
                mapped = ("TT-140", "package schema unsupported")
        if mapped is not None:
            tt_code, desc = mapped
            raise CatalogueError(
                f"run {run_id} {desc} ({tt_code}): {exc}",
                reason="run_not_found",
                clip_id=clip_id,
                run_id=run_id,
                tt_code=tt_code,
            ) from exc
        raise


def export_raw(
    turn: Any,
    spec: ClipSpec,
    run_ids: Sequence[str],
    *,
    storage_root: Path,
    dest_root: Path,
    failure_label: str | None = None,
    turns: Mapping[str, Any] | None = None,
    storage_roots: Mapping[str, Path] | None = None,
    progress_callback: Callable[[str], None] | None = None,
) -> RawSource:
    """Copy screenshot frames and package manifests byte-identically into a raw clip dir.

    Validates all packages, status labelling, containment, frame existence, and
    any existing destination before creating a staging directory. Copies files
    into a hidden staging directory under ``dest_root``, re-hashes source and
    destination, writes ``SOURCE.json`` with LF line endings, and publishes via
    :func:`os.replace`. Removes staging on any failure.

    Args:
        turn: Active TakeTurn facade providing ``turn.runs.load(run_id)``.
        spec: Clip specification from :mod:`harness.catalogue`.
        run_ids: Ordered sequence of TakeTurn run IDs contributing to the clip.
        storage_root: Root directory of TakeTurn storage.
        dest_root: Parent directory under which ``clip-<clip_id>`` is published.
        failure_label: Optional explicit failure label required when exporting a
            non-passed (``status != "completed"``) package (ADR-703).
        turns: Optional mapping of run ID to a per-run TakeTurn facade used to
            load that run's package. When ``None`` (the default) or when a run
            ID is absent, the single ``turn`` facade is used for that run.
        storage_roots: Optional mapping of run ID to that run's storage root
            directory. When ``None`` (the default) or when a run ID is absent,
            the single ``storage_root`` is used for that run.

    Returns:
        :class:`RawSource` describing the published raw directory.

    Raises:
        CatalogueError: With reason in ``run_not_found``,
            ``run_not_passed_unlabelled``, ``containment_escape``,
            ``frame_missing``, ``raw_exists``, or ``hash_mismatch``.
    """
    clip_id = spec.clip_id
    ordered_ids = list(run_ids)
    if not ordered_ids:
        raise CatalogueError(
            "run_ids must contain at least one run id",
            reason="run_not_found",
            clip_id=clip_id,
        )

    storage_path = Path(storage_root)
    dest_root_path = Path(dest_root)
    run_storage_map: dict[str, Path] = {
        rid: Path(storage_roots[rid])
        if (storage_roots is not None and rid in storage_roots)
        else storage_path
        for rid in ordered_ids
    }
    run_canonical_map: dict[str, Path] = {
        rid: path.resolve(strict=False) for rid, path in run_storage_map.items()
    }
    dest = dest_root_path / f"clip-{clip_id}"

    def _report(message: str) -> None:
        if progress_callback is not None:
            progress_callback(message)

    # Step 2: load and validate every package before touching disk.
    total_runs = len(ordered_ids)
    _report(f"[raw clip-{clip_id}] loading {total_runs} run package(s)...")
    packages: list[tuple[str, Any]] = []
    package_status: dict[str, str] = {}
    for idx, run_id in enumerate(ordered_ids, start=1):
        run_turn = turns[run_id] if (turns is not None and run_id in turns) else turn
        package = _load_package(run_turn, run_id, clip_id=clip_id)
        package_status[run_id] = str(package.status)
        packages.append((run_id, package))
        if idx % 500 == 0 or idx == total_runs:
            _report(f"[raw clip-{clip_id}] loaded {idx}/{total_runs} packages")

    for run_id, package in packages:
        if package.status != "completed" and failure_label is None:
            raise CatalogueError(
                f"run {run_id} has status {package.status!r}; pass failure_label to export it",
                reason="run_not_passed_unlabelled",
                clip_id=clip_id,
                run_id=run_id,
            )

    # Step 3: derive frame plans in operation order across runs.
    plans: list[FramePlan] = []
    next_index = 0
    for run_id, package in packages:
        for frame in derive_frames(package):
            plans.append(
                FramePlan(
                    run_id=run_id,
                    index=next_index,
                    source_ref=frame.source_ref,
                    label=frame.label,
                )
            )
            next_index += 1
    frame_count = next_index

    # Step 4: resolve and validate every source path before touching disk.
    resolved_frames: list[tuple[FramePlan, Path]] = []
    for plan in plans:
        source_path = resolve_contained(
            run_storage_map[plan.run_id],
            plan.source_ref,
            clip_id=clip_id,
            run_id=plan.run_id,
        )
        if not source_path.is_file():
            raise CatalogueError(
                f"frame artifact missing: {plan.source_ref}",
                reason="frame_missing",
                clip_id=clip_id,
                run_id=plan.run_id,
            )
        resolved_frames.append((plan, source_path))

    manifest_sources: list[tuple[str, str, Path]] = []
    for run_id, _package in packages:
        manifest_ref = f"runs/{run_id}/manifest.json"
        manifest_path = resolve_contained(
            run_storage_map[run_id],
            manifest_ref,
            clip_id=clip_id,
            run_id=run_id,
        )
        if not manifest_path.is_file():
            raise CatalogueError(
                f"package manifest missing: {manifest_ref}",
                reason="run_not_found",
                clip_id=clip_id,
                run_id=run_id,
                tt_code="TT-144",
            )
        manifest_sources.append((run_id, manifest_ref, manifest_path))

    part_sources: list[tuple[str, str, str, Path, bool]] = []
    for position, run_id in enumerate(ordered_ids):
        for part, source_ref, part_path in _caption_part_sources(
            run_storage_map[run_id],
            run_id,
            clip_id,
        ):
            part_sources.append((run_id, part, source_ref, part_path, position == 0))

    # Step 5: compute expected ledger entries in frames-then-package order.
    _report(
        f"[raw clip-{clip_id}] hashing {len(resolved_frames)} frames and {len(part_sources)} caption parts..."
    )
    expected_files: list[RawFileEntry] = []
    frame_targets: list[tuple[FramePlan, Path, str]] = []
    total_frames = len(resolved_frames)
    for idx, (plan, source_path) in enumerate(resolved_frames, start=1):
        name = f"{plan.index:04d}-{sanitize_label(plan.label)}.png"
        rel = f"{FRAMES_DIR_NAME}/{name}"
        expected_files.append(
            RawFileEntry(
                path=rel,
                source_ref=source_ref_for(
                    source_path, plan.source_ref, run_canonical_map[plan.run_id]
                ),
                sha256=sha256_file(source_path),
                bytes=source_path.stat().st_size,
            )
        )
        frame_targets.append((plan, source_path, rel))
        if idx % 500 == 0 or idx == total_frames:
            _report(f"[raw clip-{clip_id}] hashed {idx}/{total_frames} frames")

    package_targets: list[tuple[str, Path, str]] = []
    for position, (run_id, manifest_ref, manifest_path) in enumerate(manifest_sources):
        rel = PACKAGE_COPY_NAME if position == 0 else f"package-{run_id}.json"
        expected_files.append(
            RawFileEntry(
                path=rel,
                source_ref=Path(manifest_ref).as_posix(),
                sha256=sha256_file(manifest_path),
                bytes=manifest_path.stat().st_size,
            )
        )
        package_targets.append((run_id, manifest_path, rel))

    part_targets: list[tuple[str, object, str]] = []
    for run_id, part, source_ref, part_path, first in part_sources:
        rel = part_file_name(part, run_id, first=first)
        parsed_part = try_read_json(part_path)
        if parsed_part is None:
            raise CatalogueError(
                f"caption part unreadable: {source_ref}",
                reason="source_unreadable",
                clip_id=clip_id,
                run_id=run_id,
            )
        serialized = _serialize_json_lf(parsed_part)
        expected_files.append(
            RawFileEntry(
                path=rel,
                source_ref=Path(source_ref).as_posix(),
                sha256=hashlib.sha256(serialized).hexdigest(),
                bytes=len(serialized),
            )
        )
        part_targets.append((run_id, parsed_part, rel))

    expected_by_path = {entry.path: entry for entry in expected_files}
    expected_file_dicts = [entry.to_dict() for entry in expected_files]

    # Step 6: existing destination — idempotent return or raw_exists.
    if dest.exists():
        existing = try_read_json(dest / SOURCE_FILE_NAME)
        if (
            isinstance(existing, Mapping)
            and existing.get("schema") == RAW_SOURCE_SCHEMA
            and existing.get("clip_id") == clip_id
            and existing.get("run_ids") == ordered_ids
            and existing.get("package_status") == package_status
            and existing.get("failure_label") == failure_label
            and existing.get("frame_count") == frame_count
            and existing.get("files") == expected_file_dicts
        ):
            return RawSource.from_dict(existing, raw_dir=dest)
        raise CatalogueError(
            f"destination clip-{clip_id} exists and differs; refresh needs --replace",
            reason="raw_exists",
            clip_id=clip_id,
        )

    # Step 7: stage, copy, re-hash, write ledger, publish atomically.
    dest_root_path.mkdir(parents=True, exist_ok=True)
    stage = dest_root_path / f".clip-{clip_id}.staging-{os.getpid()}-{next(_TMP_COUNTER)}"
    try:
        (stage / FRAMES_DIR_NAME).mkdir(parents=True, exist_ok=False)
        for idx, (plan, source_path, rel) in enumerate(frame_targets, start=1):
            target = stage / rel
            copy_file(source_path, target)
            src_hash = sha256_file(source_path)
            dst_hash = sha256_file(target)
            if not (src_hash == dst_hash == expected_by_path[rel].sha256):
                raise CatalogueError(
                    f"hash mismatch for {rel}",
                    reason="hash_mismatch",
                    clip_id=clip_id,
                    run_id=plan.run_id,
                )
            if idx % 500 == 0 or idx == len(frame_targets):
                _report(f"[raw clip-{clip_id}] copied {idx}/{len(frame_targets)} frames")

        for idx, (run_id, manifest_path, rel) in enumerate(package_targets, start=1):
            target = stage / rel
            copy_file(manifest_path, target)
            src_hash = sha256_file(manifest_path)
            dst_hash = sha256_file(target)
            if not (src_hash == dst_hash == expected_by_path[rel].sha256):
                raise CatalogueError(
                    f"hash mismatch for {rel}",
                    reason="hash_mismatch",
                    clip_id=clip_id,
                    run_id=run_id,
                )
            if idx % 500 == 0 or idx == len(package_targets):
                _report(f"[raw clip-{clip_id}] copied {idx}/{len(package_targets)} manifests")

        for idx, (run_id, parsed_part, rel) in enumerate(part_targets, start=1):
            target = stage / rel
            write_json_lf(target, parsed_part)
            dst_hash = sha256_file(target)
            if dst_hash != expected_by_path[rel].sha256:
                raise CatalogueError(
                    f"hash mismatch for {rel}",
                    reason="hash_mismatch",
                    clip_id=clip_id,
                    run_id=run_id,
                )
            if idx % 2000 == 0 or idx == len(part_targets):
                _report(f"[raw clip-{clip_id}] wrote {idx}/{len(part_targets)} caption parts")

        payload: dict[str, object] = {
            "schema": RAW_SOURCE_SCHEMA,
            "clip_id": clip_id,
            "run_ids": ordered_ids,
            "package_status": package_status,
            "failure_label": failure_label,
            "source_commit": None,
            "platform": PLATFORM,
            "backend": BACKEND,
            "files": expected_file_dicts,
            "frame_count": frame_count,
            "copied_at": datetime.now(UTC).isoformat(),
        }
        write_json_lf(stage / SOURCE_FILE_NAME, payload)
        os.replace(stage, dest)
    except Exception:
        shutil.rmtree(stage, ignore_errors=True)
        raise

    return RawSource.from_dict(payload, raw_dir=dest)


def _run_id_from_source_ref(source_ref: str) -> str | None:
    """Extract the run ID from a ``runs/<run_id>/...`` relative source reference."""
    parts = source_ref.replace("\\", "/").split("/")
    if len(parts) >= 2 and parts[0] == "runs" and parts[1]:
        return parts[1]
    return None


def verify_raw(
    raw_dir: Path,
    storage_root: Path | None = None,
    *,
    storage_roots: Mapping[str, Path] | None = None,
) -> list[str]:
    """Validate a raw clip directory against its ``SOURCE.json`` ledger.

    Checks schema, file existence, raw-dir containment, SHA-256 hashes, byte
    sizes, and ``frame_count``. When ``storage_root`` or ``storage_roots`` is
    supplied, also checks live source containment, existence, SHA-256 hashes,
    and run manifest resolvability.

    Args:
        raw_dir: Path to the raw clip directory containing ``SOURCE.json``.
        storage_root: Optional default TakeTurn storage root for live
            re-hashing and manifest resolvability checks.
        storage_roots: Optional mapping of run ID to that run's storage root
            directory. When provided, each ``runs/<run_id>/...`` entry and run
            manifest is resolved against ``storage_roots[run_id]``, falling
            back to ``storage_root`` when the run ID is absent.

    Returns:
        List of human-readable violation strings; empty list means valid.

    Raises:
        CatalogueError: With ``reason="source_unreadable"`` only when
            ``SOURCE.json`` is missing, unreadable, invalid JSON, or not a
            JSON object.
    """
    raw_path = Path(raw_dir)
    try:
        text = (raw_path / SOURCE_FILE_NAME).read_text(encoding="utf-8")
        payload = json.loads(text)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CatalogueError(
            f"SOURCE.json unreadable in {raw_path.name}: {exc}",
            reason="source_unreadable",
        ) from exc
    if not isinstance(payload, Mapping):
        raise CatalogueError(
            "SOURCE.json is not a JSON object",
            reason="source_unreadable",
        )

    violations: list[str] = []
    if payload.get("schema") != RAW_SOURCE_SCHEMA:
        violations.append(f"schema: expected {RAW_SOURCE_SCHEMA}, found {payload.get('schema')!r}")

    files = payload.get("files")
    if not isinstance(files, list):
        violations.append("files: missing or not a list")
        files = []

    well_formed: list[Mapping[str, Any]] = []
    for entry in files:
        if (
            not isinstance(entry, Mapping)
            or not isinstance(entry.get("path"), str)
            or not isinstance(entry.get("source_ref"), str)
            or not isinstance(entry.get("sha256"), str)
            or not isinstance(entry.get("bytes"), int)
            or isinstance(entry.get("bytes"), bool)
        ):
            violations.append(f"files: malformed entry {entry!r}")
            continue
        well_formed.append(entry)

    canonical_raw = raw_path.resolve(strict=False)
    for entry in well_formed:
        rel: str = entry["path"]
        candidate = Path(rel)
        if candidate.is_absolute() or ".." in candidate.parts:
            violations.append(f"{rel}: path is not relative to the raw dir")
            continue
        target = (raw_path / rel).resolve(strict=False)
        if not target.is_relative_to(canonical_raw):
            violations.append(f"{rel}: path escapes the raw dir")
            continue
        if not target.is_file():
            violations.append(f"{rel}: missing")
            continue
        actual_sha = sha256_file(target)
        if actual_sha != entry["sha256"]:
            violations.append(
                f"{rel}: sha256 mismatch (recorded {entry['sha256'][:12]}..., "
                f"actual {actual_sha[:12]}...)"
            )
        actual_bytes = target.stat().st_size
        if actual_bytes != entry["bytes"]:
            violations.append(
                f"{rel}: size mismatch (recorded {entry['bytes']}, actual {actual_bytes})"
            )

    recorded_count = payload.get("frame_count")
    actual_frames = sum(
        1
        for entry in well_formed
        if entry["path"].startswith(f"{FRAMES_DIR_NAME}/") and entry["path"].endswith(".png")
    )
    if recorded_count != actual_frames:
        violations.append(
            f"frame_count: recorded {recorded_count}, found {actual_frames} frame files"
        )

    if storage_root is not None or storage_roots:
        default_root = Path(storage_root) if storage_root is not None else None
        per_run_map: dict[str, Path] = (
            {str(rid): Path(rpath) for rid, rpath in storage_roots.items()} if storage_roots else {}
        )
        clip_id_str = str(payload.get("clip_id"))
        for entry in well_formed:
            entry_run_id = _run_id_from_source_ref(entry["source_ref"])
            entry_root = (
                per_run_map[entry_run_id]
                if (entry_run_id is not None and entry_run_id in per_run_map)
                else default_root
            )
            if entry_root is None:
                violations.append(f"{entry['path']}: source missing at {entry['source_ref']}")
                continue
            try:
                source = resolve_contained(
                    entry_root,
                    entry["source_ref"],
                    clip_id=clip_id_str,
                    run_id=entry_run_id,
                )
            except CatalogueError:
                violations.append(f"{entry['path']}: source_ref escapes storage root")
                continue
            if not source.is_file():
                violations.append(f"{entry['path']}: source missing at {entry['source_ref']}")
                continue
            entry_path: str = entry["path"]
            is_caption_part = entry_path.endswith(".json") and any(
                entry_path == f"{part}.json" or entry_path.startswith(f"{part}-")
                for part in CAPTION_PART_NAMES
            )
            if is_caption_part:
                parsed_source = try_read_json(source)
                if parsed_source is None:
                    violations.append(f"{entry_path}: source caption part unreadable")
                    continue
                live_sha = hashlib.sha256(_serialize_json_lf(parsed_source)).hexdigest()
            else:
                live_sha = sha256_file(source)
            if live_sha != entry["sha256"]:
                violations.append(f"{entry_path}: source sha256 differs from ledger")

        run_ids = payload.get("run_ids")
        if isinstance(run_ids, list):
            for run_id in run_ids:
                run_root = per_run_map.get(str(run_id), default_root)
                if run_root is None:
                    violations.append(f"run {run_id}: manifest missing under storage root")
                    continue
                manifest = run_root.resolve(strict=False) / "runs" / str(run_id) / "manifest.json"
                if not manifest.is_file():
                    violations.append(f"run {run_id}: manifest missing under storage root")
                    continue
                try:
                    manifest_payload = json.loads(manifest.read_text(encoding="utf-8"))
                except (OSError, UnicodeDecodeError, json.JSONDecodeError):
                    violations.append(f"run {run_id}: manifest unreadable")
                    continue
                if (
                    not isinstance(manifest_payload, Mapping)
                    or manifest_payload.get("run_id") != run_id
                ):
                    violations.append(f"run {run_id}: manifest run_id mismatch")

    return violations
