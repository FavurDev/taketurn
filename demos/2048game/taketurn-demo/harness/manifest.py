"""Pure ManifestModel for rendering, parsing, and validating ``clips/MANIFEST.md``.

Stdlib only; imports only :mod:`harness.catalogue` and :mod:`harness.errors`.
Contains only frozen dataclasses, immutable constants, and pure functions.
Performs no writes, spawns no subprocesses, and reads no clock.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final, Literal

from harness.catalogue import CLIP_SPECS, ClipSpec, get_spec
from harness.errors import CatalogueError

FIELD_ORDER: Final[tuple[str, ...]] = (
    "Script",
    "Command",
    "Expected exit",
    "Run ID(s)",
    "Status",
    "Platform/backend",
    "Raw path",
    "Cut path",
    "Captions",
    "Preset",
    "Duration (s)",
    "Size (bytes)",
    "Evidence",
    "Hand edits",
    "Known limitations",
    "Watch record",
)
CUT_KEYS: Final[tuple[str, ...]] = (
    "Cut path",
    "Captions",
    "Preset",
    "Duration (s)",
    "Size (bytes)",
)
WATCH_KEY: Final[str] = "Watch record"
NONE_ALLOWED_KEYS: Final[tuple[str, ...]] = ("Hand edits", "Known limitations")
PLATFORM_BACKEND: Final[str] = "windows/win32"
# IMPLEMENTATION DECISION: SOCIAL_MAX_BYTES is pinned to 15 MiB rather than
# importing taketurn.media.get_preset("social").max_bytes. Rationale: the
# private-import AST scan restricts harness imports of taketurn to
# errors/models/instrument/window/timing/regression. Alternatives: widen the
# scan allowlist (rejected — out of scope for Task 5).
SOCIAL_MAX_BYTES: Final[int] = 15 * 1024 * 1024
NOT_PRODUCIBLE_SENTINEL: Final[str] = (
    "not producible \u2014 TT-162 run_has_no_screenshots (F-P6-01)"
)
SUMMARY_COLUMNS: Final[tuple[str, ...]] = (
    "Clip",
    "Run ID",
    "Raw",
    "Cut",
    "Size (bytes)",
    "Duration (s)",
    "Status",
)
SENTINEL_PREFIX: Final[str] = "not producible"
PASSING_STATUSES: Final[tuple[str, ...]] = ("passed", "completed")
VALID_STATUSES: Final[tuple[str, ...]] = ("passed", "failed", "pending")
DURATION_TOLERANCE_S: Final[float] = 0.05

_HEADING_RE: Final[re.Pattern[str]] = re.compile(r"^## Clip ([0-9]{2}) \u2014 (.+)$")
_SENTINEL_FORBIDDEN_KEYS: Final[tuple[str, ...]] = (
    "Captions",
    "Preset",
    "Duration (s)",
    "Size (bytes)",
    WATCH_KEY,
)
_PATH_FIELDS: Final[tuple[tuple[str, Literal["dir", "file"]], ...]] = (
    ("Raw path", "dir"),
    ("Cut path", "file"),
    ("Captions", "file"),
    ("Evidence", "file"),
    (WATCH_KEY, "file"),
)


@dataclass(frozen=True, slots=True)
class ManifestEntry:
    """One parsed ``## Clip NN — <title>`` section from a manifest document."""

    clip_id: str
    title: str
    fields: tuple[tuple[str, str], ...]

    def get(self, key: str) -> str | None:
        """Return the value for ``key`` if present, else ``None``.

        Args:
            key: Manifest field name.

        Returns:
            The stored field value, or ``None`` if the key is absent.
        """
        for field_key, value in self.fields:
            if field_key == key:
                return value
        return None

    @property
    def is_sentinel(self) -> bool:
        """Return ``True`` when ``Cut path`` begins with the sentinel prefix."""
        cut = self.get("Cut path")
        return cut is not None and cut.strip().startswith(SENTINEL_PREFIX)


@dataclass(frozen=True, slots=True)
class RawFacts:
    """Plain-data raw-stage facts for one clip."""

    clip_id: str
    run_ids: tuple[str, ...]
    package_status: tuple[tuple[str, str], ...]
    failure_label: str | None
    raw_path: str
    frame_count: int


@dataclass(frozen=True, slots=True)
class CutFacts:
    """Plain-data cut-stage facts for one clip."""

    clip_id: str
    cut_path: str
    captions_path: str
    preset: str
    duration_ms: int
    bytes: int


@dataclass(frozen=True, slots=True)
class WatchFacts:
    """Plain-data watch-record location for one clip."""

    clip_id: str
    watch_path: str


@dataclass(frozen=True, slots=True)
class WatchRecord:
    """Parsed front-matter fields from ``clips/watch/clip-NN.md``."""

    clip: str
    cut_sha256: str
    reviewer: str = ""
    date: str = ""
    watched: str = ""
    verdict: str = ""
    defects: str = ""
    notes: str = ""


def _escape_cell(value: str) -> str:
    """Escape newlines and pipes for a single Markdown table cell."""
    normalized = value.replace("\r\n", "\n").replace("\r", "\n")
    return normalized.replace("\n", "<br>").replace("|", r"\|")


def _unescape_cell(value: str) -> str:
    """Reverse :func:`_escape_cell` for a parsed Markdown table cell."""
    return value.replace("<br>", "\n").replace(r"\|", "|")


def _split_table_row(line: str) -> list[str]:
    """Split a Markdown table row on unescaped ``|`` delimiters."""
    body = line.strip().removeprefix("|").removesuffix("|")
    cells: list[str] = []
    current: list[str] = []
    index = 0
    length = len(body)
    while index < length:
        ch = body[index]
        if ch == "|" and (index == 0 or body[index - 1] != "\\"):
            cells.append("".join(current))
            current = []
        else:
            current.append(ch)
        index += 1
    cells.append("".join(current))
    return cells


def _sidecar_path_for(cut_path: Path) -> Path | None:
    """Return the ``.export.json`` sidecar path for a ``.webp`` cut path."""
    if cut_path.name.endswith(".webp"):
        return cut_path.with_name(cut_path.name[:-5] + ".export.json")
    return None


def _is_passing(status: str) -> bool:
    """Return ``True`` if ``status`` counts as a passing source package status."""
    return status in PASSING_STATUSES


def _format_seconds(duration_ms: int) -> str:
    """Format milliseconds as decimal seconds with exactly one decimal place."""
    return f"{duration_ms / 1000:.1f}"


def _resolve_under_root(
    root: Path,
    value: str,
    kind: Literal["dir", "file"],
) -> Literal["ok", "escapes", "missing"]:
    """Check that ``value`` stays under ``root`` and exists with the given kind."""
    candidate = Path(value)
    if candidate.is_absolute() or ".." in candidate.parts:
        return "escapes"
    target = root / candidate
    resolved = target.resolve()
    if resolved != root and root not in resolved.parents:
        return "escapes"
    if not target.exists():
        return "missing"
    if kind == "dir" and not target.is_dir():
        return "missing"
    if kind == "file" and not target.is_file():
        return "missing"
    return "ok"


def _read_json(path: Path) -> object | None:
    """Read and decode a UTF-8 JSON file, returning ``None`` on any error."""
    try:
        text = path.read_bytes().decode("utf-8")
        return json.loads(text)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None


def render_manifest(
    specs: Sequence[ClipSpec],
    raws: Mapping[str, RawFacts],
    cuts: Mapping[str, CutFacts],
    watches: Mapping[str, WatchFacts],
) -> str:
    """Render the complete ``clips/MANIFEST.md`` document deterministically.

    Args:
        specs: Ordered sequence of clip specifications to render.
        raws: Mapping from two-digit ``clip_id`` to :class:`RawFacts`.
        cuts: Mapping from two-digit ``clip_id`` to :class:`CutFacts` (optional per clip).
        watches: Mapping from two-digit ``clip_id`` to :class:`WatchFacts` (optional per clip).

    Returns:
        LF-terminated Markdown text with a summary table and one section per clip.

    Raises:
        CatalogueError: With ``reason="source_unreadable"`` if any spec lacks
            an entry in ``raws``.
    """
    summary_rows: list[list[str]] = []
    sections: list[list[str]] = []

    for spec in specs:
        raw = raws.get(spec.clip_id)
        if raw is None:
            raise CatalogueError(
                f"missing raw facts for clip {spec.clip_id}",
                reason="source_unreadable",
                clip_id=spec.clip_id,
            )
        cut = cuts.get(spec.clip_id)
        watch = watches.get(spec.clip_id)

        source_failed = any(not _is_passing(status) for _, status in raw.package_status)
        sentinel = (
            cut is None
            and source_failed
            and raw.frame_count == 0
            and raw.failure_label == "F-P6-01"
        )

        if cut is not None:
            status = "failed" if source_failed else "passed"
        elif source_failed:
            status = "failed"
        else:
            status = "pending"

        limitations = ", ".join(spec.known_limitations) if spec.known_limitations else "none"
        field_values: dict[str, str | None] = {
            "Script": spec.script_module,
            "Command": spec.command,
            "Expected exit": str(spec.expected_exit),
            "Run ID(s)": ", ".join(raw.run_ids),
            "Status": status,
            "Platform/backend": PLATFORM_BACKEND,
            "Raw path": raw.raw_path,
            "Cut path": (
                cut.cut_path
                if cut is not None
                else (NOT_PRODUCIBLE_SENTINEL if sentinel else None)
            ),
            "Captions": cut.captions_path if cut is not None else None,
            "Preset": cut.preset if cut is not None else None,
            "Duration (s)": _format_seconds(cut.duration_ms) if cut is not None else None,
            "Size (bytes)": str(cut.bytes) if cut is not None else None,
            "Evidence": f"{raw.raw_path}/SOURCE.json",
            "Hand edits": spec.hand_edits,
            "Known limitations": limitations,
            WATCH_KEY: watch.watch_path if (cut is not None and watch is not None) else None,
        }

        summary_cut = (
            cut.cut_path
            if cut is not None
            else ("not producible" if sentinel else "pending")
        )
        summary_rows.append(
            [
                spec.clip_id,
                ", ".join(raw.run_ids),
                raw.raw_path,
                summary_cut,
                str(cut.bytes) if cut is not None else "pending",
                _format_seconds(cut.duration_ms) if cut is not None else "pending",
                status,
            ]
        )

        section: list[str] = [
            f"## Clip {spec.clip_id} \u2014 {spec.title}",
            "",
            "| Field | Value |",
            "| --- | --- |",
        ]
        for key in FIELD_ORDER:
            value = field_values.get(key)
            if value is None:
                continue
            section.append(f"| {_escape_cell(key)} | {_escape_cell(value)} |")
        sections.append(section)

    header = "| " + " | ".join(SUMMARY_COLUMNS) + " |"
    separator = "| " + " | ".join("---" for _ in SUMMARY_COLUMNS) + " |"
    lines: list[str] = [
        "# Clip Manifest",
        "",
        "Generated by harness/manifest.py. Do not edit by hand.",
        "",
        "## Summary",
        "",
        header,
        separator,
    ]
    for row in summary_rows:
        lines.append("| " + " | ".join(_escape_cell(cell) for cell in row) + " |")
    for section in sections:
        lines.append("")
        lines.extend(section)
    return "\n".join(lines) + "\n"


def parse_manifest(text: str) -> list[ManifestEntry]:
    """Parse rendered manifest Markdown into ordered :class:`ManifestEntry` values.

    Args:
        text: Manifest Markdown content (LF or CRLF).

    Returns:
        List of :class:`ManifestEntry` records in document order.
    """
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    entries: list[ManifestEntry] = []
    current_id: str | None = None
    current_title: str = ""
    current_pairs: list[tuple[str, str]] = []
    seen_keys: set[str] = set()

    for line in normalized.split("\n"):
        if line.startswith("## "):
            if current_id is not None:
                entries.append(
                    ManifestEntry(
                        clip_id=current_id,
                        title=current_title,
                        fields=tuple(current_pairs),
                    )
                )
            current_id = None
            current_title = ""
            current_pairs = []
            seen_keys = set()
            match = _HEADING_RE.match(line)
            if match is not None:
                current_id = match.group(1)
                current_title = match.group(2).strip()
            continue

        if current_id is None:
            continue
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = _split_table_row(stripped)
        if len(cells) != 2:
            continue
        key = _unescape_cell(cells[0]).strip()
        value = _unescape_cell(cells[1]).strip()
        if key == "Field" and value == "Value":
            continue
        if key and all(ch == "-" for ch in key):
            continue
        if key in seen_keys:
            continue
        seen_keys.add(key)
        current_pairs.append((key, value))

    if current_id is not None:
        entries.append(
            ManifestEntry(
                clip_id=current_id,
                title=current_title,
                fields=tuple(current_pairs),
            )
        )
    return entries


def parse_watch_record(text: str) -> WatchRecord | None:
    """Parse the YAML-style front-matter block of a watch record file.

    Args:
        text: Full text of ``clips/watch/clip-NN.md``.

    Returns:
        Parsed :class:`WatchRecord`, or ``None`` if front matter is malformed or
        missing required ``clip`` / ``cut_sha256`` keys.
    """
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    if not lines or lines[0].strip() != "---":
        return None

    pairs: dict[str, str] = {}
    index = 1
    while index < len(lines) and lines[index].strip() != "---":
        line = lines[index]
        if not line.strip():
            index += 1
            continue
        if ":" not in line:
            return None
        key, raw_value = line.split(":", 1)
        value = raw_value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        pairs[key.strip()] = value
        index += 1

    if index >= len(lines):
        return None
    clip = pairs.get("clip")
    cut_sha256 = pairs.get("cut_sha256")
    if clip is None or cut_sha256 is None:
        return None
    return WatchRecord(
        clip=clip,
        cut_sha256=cut_sha256,
        reviewer=pairs.get("reviewer", ""),
        date=pairs.get("date", ""),
        watched=pairs.get("watched", ""),
        verdict=pairs.get("verdict", ""),
        defects=pairs.get("defects", ""),
        notes=pairs.get("notes", ""),
    )


def disclosed_gaps(entries: Sequence[ManifestEntry]) -> tuple[str, ...]:
    """Return summary lines for accepted F-P6-01 sentinel entries.

    Args:
        entries: Parsed manifest entries.

    Returns:
        Tuple of disclosed-gap lines; invalid sentinel entries are omitted.
    """
    gaps: list[str] = []
    for entry in entries:
        cut_value = entry.get("Cut path")
        if cut_value is None or not cut_value.strip().startswith(SENTINEL_PREFIX):
            continue
        if entry.get("Status") != "failed":
            continue
        if "F-P6-01" not in (entry.get("Known limitations") or ""):
            continue
        gaps.append(f"clip {entry.clip_id}: disclosed gap \u2014 {cut_value}")
    return tuple(gaps)


def _check_source_agreement(
    entry: ManifestEntry,
    root: Path,
    status: str,
    prefix: str,
    violations: list[str],
) -> None:
    """Validate that an entry's status and limitations agree with ``SOURCE.json``."""
    raw_value = entry.get("Raw path")
    if raw_value is None or not raw_value.strip() or raw_value == "none":
        return
    source = _read_json(root / raw_value / "SOURCE.json")
    if not isinstance(source, dict) or not isinstance(source.get("package_status"), dict):
        violations.append(f"{prefix}SOURCE.json unreadable")
        return

    raw_statuses = source["package_status"]
    statuses = [str(s) for s in raw_statuses.values()]
    any_failed = any(not _is_passing(s) for s in statuses)

    if status == "passed" and any_failed:
        violations.append(
            f"{prefix}status passed contradicts SOURCE.json ({', '.join(statuses)})"
        )
    if status == "failed":
        if not any_failed:
            violations.append(f"{prefix}status failed contradicts SOURCE.json (all passed)")
        label = source.get("failure_label")
        limitations = entry.get("Known limitations") or ""
        if isinstance(label, str) and label:
            if label not in limitations:
                violations.append(
                    f"{prefix}failed status requires failure_label {label} in Known limitations"
                )
        elif limitations.strip() in ("", "none"):
            violations.append(
                f"{prefix}failed status requires a limitation ID in Known limitations"
            )
    if status == "pending" and any_failed:
        violations.append(f"{prefix}status pending contradicts SOURCE.json (failed package)")


def _parse_int(value: str | None) -> int | None:
    """Parse a base-10 integer string, returning ``None`` on failure."""
    if value is None:
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _parse_float(value: str | None) -> float | None:
    """Parse a floating-point string, returning ``None`` on failure."""
    if value is None:
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _validate_cut_stage(
    entry: ManifestEntry,
    spec: ClipSpec,
    cut_file: Path,
    prefix: str,
    violations: list[str],
) -> None:
    """Validate cut-stage keys, sidecar agreement, duration window, and size budget."""
    for key in CUT_KEYS:
        if entry.get(key) is None:
            violations.append(f"{prefix}missing key {key}")

    size_text = entry.get("Size (bytes)")
    duration_text = entry.get("Duration (s)")
    preset_text = entry.get("Preset")
    declared_size = _parse_int(size_text)
    declared_duration = _parse_float(duration_text)

    sidecar_path = _sidecar_path_for(cut_file)
    sidecar = _read_json(sidecar_path) if sidecar_path is not None else None
    if not isinstance(sidecar, dict):
        violations.append(f"{prefix}cut sidecar unreadable")
    else:
        sidecar_bytes = sidecar.get("bytes")
        if declared_size is not None and sidecar_bytes != declared_size:
            violations.append(f"{prefix}size does not match sidecar")
        durations_ms = sidecar.get("durations_ms")
        if (
            declared_duration is not None
            and isinstance(durations_ms, list)
            and all(isinstance(d, (int, float)) for d in durations_ms)
        ):
            expected_s = sum(durations_ms) / 1000.0
            if abs(declared_duration - expected_s) > DURATION_TOLERANCE_S:
                violations.append(f"{prefix}duration does not match sidecar")
        if sidecar.get("preset") != preset_text:
            violations.append(f"{prefix}preset does not match sidecar")

    if cut_file.is_file() and declared_size is not None and cut_file.stat().st_size != declared_size:
        violations.append(f"{prefix}size does not match cut file")

    if duration_text is not None and declared_duration is None:
        violations.append(f"{prefix}invalid duration value {duration_text}")
    elif declared_duration is not None and not (
        spec.min_seconds <= declared_duration <= spec.max_seconds
    ):
        violations.append(
            f"{prefix}duration {duration_text} outside window "
            f"[{spec.min_seconds}, {spec.max_seconds}]"
        )

    if size_text is not None and declared_size is None:
        violations.append(f"{prefix}invalid size value {size_text}")
    elif declared_size is not None and declared_size > SOCIAL_MAX_BYTES:
        violations.append(
            f"{prefix}size {declared_size} exceeds preset budget {SOCIAL_MAX_BYTES}"
        )

    if preset_text is not None and preset_text != spec.preset:
        violations.append(
            f"{prefix}preset {preset_text} does not match spec preset {spec.preset}"
        )


def _validate_watch_record(
    entry: ManifestEntry,
    root: Path,
    cut_file: Path,
    prefix: str,
    violations: list[str],
) -> None:
    """Validate watch record presence, clip id, and cut SHA-256 digest."""
    watch_value = entry.get(WATCH_KEY)
    if watch_value is None or not watch_value.strip():
        violations.append(f"{prefix}missing watch record")
        return
    watch_file = root / watch_value
    if not watch_file.is_file():
        violations.append(f"{prefix}missing watch record")
        return
    try:
        watch_text = watch_file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        violations.append(f"{prefix}watch record unreadable")
        return
    record = parse_watch_record(watch_text)
    if record is None:
        violations.append(f"{prefix}watch record unreadable")
        return
    if record.clip != entry.clip_id:
        violations.append(f"{prefix}watch record clip mismatch")
    if cut_file.is_file():
        actual_sha = hashlib.sha256(cut_file.read_bytes()).hexdigest()
        if record.cut_sha256 != actual_sha:
            violations.append(f"{prefix}watch cut_sha256 mismatch")


def validate_manifest(
    entries: Sequence[ManifestEntry],
    demo_root: Path,
    *,
    require_watch: bool,
) -> list[str]:
    """Validate parsed manifest entries against specs, ``SOURCE.json``, sidecars, and watches.

    Args:
        entries: Parsed :class:`ManifestEntry` sequence.
        demo_root: Root directory of ``taketurn-demo`` for resolving relative paths.
        require_watch: When ``True``, non-sentinel clips must have a valid watch record.

    Returns:
        Deterministic list of violation strings; empty when the manifest is valid.
    """
    violations: list[str] = []
    expected_ids = tuple(spec.clip_id for spec in CLIP_SPECS)
    root = demo_root.resolve()

    if len(entries) != len(expected_ids):
        violations.append(
            f"manifest: expected {len(expected_ids)} entries, found {len(entries)}"
        )

    seen: list[str] = []
    for entry in entries:
        if entry.clip_id in seen:
            violations.append(f"manifest: duplicate clip {entry.clip_id}")
        else:
            seen.append(entry.clip_id)
        if entry.clip_id not in expected_ids:
            violations.append(f"manifest: unknown clip id {entry.clip_id}")

    present_order = [cid for cid in seen if cid in expected_ids]
    expected_order = [cid for cid in expected_ids if cid in present_order]
    if present_order != expected_order:
        violations.append("manifest: entries are not in catalogue order 01..12")

    for entry in entries:
        if entry.clip_id not in expected_ids:
            continue
        spec = get_spec(entry.clip_id)
        prefix = f"clip {entry.clip_id}: "

        for key in FIELD_ORDER:
            value = entry.get(key)
            if value is None:
                if key in CUT_KEYS or key == WATCH_KEY:
                    continue
                violations.append(f"{prefix}missing key {key}")
            elif not value.strip():
                violations.append(f"{prefix}empty value for {key}")
            elif value == "none" and key not in NONE_ALLOWED_KEYS:
                violations.append(f"{prefix}invalid value 'none' for {key}")

        status = entry.get("Status")
        if status is None or not status.strip():
            continue
        if status not in VALID_STATUSES:
            violations.append(f"{prefix}unknown status {status}")
            continue

        cut_path_value = entry.get("Cut path")
        sentinel = cut_path_value is not None and cut_path_value.strip().startswith(
            SENTINEL_PREFIX
        )

        for key, kind in _PATH_FIELDS:
            value = entry.get(key)
            if value is None or not value.strip() or value == "none":
                continue
            if key == "Cut path" and sentinel:
                continue
            outcome = _resolve_under_root(root, value, kind)
            if outcome == "escapes":
                violations.append(f"{prefix}path escapes demo root: {key}={value}")
            elif outcome == "missing":
                violations.append(f"{prefix}path does not resolve: {key}={value}")

        if sentinel:
            if cut_path_value != NOT_PRODUCIBLE_SENTINEL:
                violations.append(f"{prefix}sentinel text malformed")
            if status != "failed":
                violations.append(f"{prefix}sentinel requires Status failed")
            if "F-P6-01" not in (entry.get("Known limitations") or ""):
                violations.append(f"{prefix}sentinel requires an F-P6-01 limitation")
            for key in _SENTINEL_FORBIDDEN_KEYS:
                if entry.get(key) is not None:
                    violations.append(f"{prefix}sentinel entry must omit {key}")
            _check_source_agreement(entry, root, status, prefix, violations)
            continue

        _check_source_agreement(entry, root, status, prefix, violations)

        if status == "pending":
            for key in (*CUT_KEYS, WATCH_KEY):
                if entry.get(key) is not None:
                    violations.append(f"{prefix}pending entry must omit {key}")
            if require_watch:
                violations.append(f"{prefix}missing watch record")
            continue

        if status == "passed" and cut_path_value is None:
            violations.append(f"{prefix}passed status requires cut fields")
            continue

        if cut_path_value is None:
            continue

        cut_file = root / cut_path_value
        _validate_cut_stage(entry, spec, cut_file, prefix, violations)

        if require_watch:
            _validate_watch_record(entry, root, cut_file, prefix, violations)

    return violations
