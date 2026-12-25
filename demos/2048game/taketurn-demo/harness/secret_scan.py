"""Phase 4/5 secret scanner with in-run positive controls (ADR-414, ADR-503). Stdlib only.

TTIC tokens are 43-character URL-safe base64 strings: the generator is
``secrets.token_urlsafe(32)`` in ``InstrumentService.ttic_endpoint`` at
``src/taketurn/instrument/service.py:504`` (A-P5-6).

Under ADR-503, 43-character candidates matching ``^[a-z0-9_]{43}$`` with at
least one ``_`` are excluded as lowercase identifier-shaped strings and counted
in ``ScanReport.excluded_identifier_shaped``. Every invocation requires two
mandatory in-run positive controls (``ttic_token`` and ``mcp_bearer``) and
exits 3 if either control is missed.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

if __name__ == "__main__":
    _demo_root = str(Path(__file__).resolve().parents[1])
    if _demo_root not in sys.path:
        sys.path.insert(0, _demo_root)

from harness.gitcmd import GitMissingError, GitTimeoutError, run_git  # noqa: E402
from harness.scan_precision import (
    ORIGIN_CONTAINER_CHUNK,
    ORIGIN_FALLBACK,
    ORIGIN_LINE,
    ORIGIN_PRINTABLE_RUN,
    BaselineEntry,
    Candidate,
    RuleDecision,
    build_png_with_text_chunk,
    classify,
    extract_container_text,
    file_kind_for,
    is_identifier_shaped,
    load_baseline,
)

TTIC_TOKEN_LENGTH = 43
TTIC_TOKEN_ALPHABET = "A-Za-z0-9_-"
TTIC_TOKEN_PATTERN = re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])")
IDENTIFIER_SHAPED_PATTERN = re.compile(r"^[a-z0-9_]{43}$")
BEARER_PATTERN = re.compile(r"\bbearer\s+([A-Za-z0-9._~+/-]{8,})", re.IGNORECASE)
AUTH_HEADER_PATTERN = re.compile(
    r"""authorization\s*[:=]\s*(?:bearer\s+)?["']?([^\s,;"']{8,})["']?""",
    re.IGNORECASE,
)
MCP_SESSION_ID_PATTERN = re.compile(
    r"""mcp-session-id\s*[:=]\s*["']?([A-Za-z0-9._~+/=-]{8,})["']?""",
    re.IGNORECASE,
)
CREDENTIAL_KEYWORDS = (
    "authorization",
    "bearer",
    "token",
    "api_key",
    "apikey",
    "secret",
    "credential",
    "password",
)
CREDENTIAL_ADJACENCY_WINDOW = 80
PRINTABLE_RUN_MIN_LEN = 8
MASK_MIN_LEN = 9
# Built by concatenation so --phase5 scanning of this source file does not self-hit.
CONTROL_TOKEN = "TTSCANCONTROL0123456789" + "abcdefghijklmnopqrst"
CONTROL_BEARER = "TTSCANBEARERCONTROL0123456789abcdef"
DEFAULT_ROOTS = (
    ".taketurn/runs",
    ".taketurn/harness-records",
    ".taketurn/clip10-*",
    "docs/evidence/phase-4-*",
    "docs/img",
)
PHASE5_RUN_ROOTS = (
    ".taketurn*",
    "demos/2048game/taketurn-demo/.taketurn*",
)
PHASE5_EVIDENCE_ROOTS = (
    "demos/2048game/taketurn-demo/docs/evidence/phase-4-*",
    "demos/2048game/taketurn-demo/docs/evidence/phase-5-*",
    "demos/2048game/taketurn-demo/docs/img",
    "docs/evidence/phase-4-*",
    "docs/evidence/phase-5-*",
    "docs/img",
)
DEFAULT_KNOWN_SECRET_ENV = "TAKETURN_SCAN_SECRET"
DEFAULT_REPORT_PATH = "docs/evidence/phase-4-sprint-3/secret-scan-report.json"
DEFAULT_PHASE5_REPORT_PATH = "docs/evidence/phase-5-sprint-1/secret-scan-report.json"
EXIT_CLEAN = 0
EXIT_HIT = 1
EXIT_CONTROL_MISSED = 3

_ELLIPSIS = "\u2026"
_GLOB_CHARS = ("*", "?", "[")
_IDENTIFIER_CHARS = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")


@dataclass(frozen=True)
class ScanHit:
    """Single masked secret hit discovered during a scan."""

    path: str
    line: int
    detector: str
    masked: str

    def to_dict(self) -> dict[str, object]:
        """Serialize the hit to a JSON-compatible dictionary."""
        return {
            "path": self.path,
            "line": self.line,
            "detector": self.detector,
            "masked": self.masked,
        }


@dataclass(frozen=True)
class SuppressedHit:
    """Single masked hit suppressed by a precision rule (PR-1..PR-6)."""

    path: str
    line: int
    detector: str
    masked: str
    rule: str

    def to_dict(self) -> dict[str, object]:
        """Serialize the suppressed hit to a JSON-compatible dictionary."""
        return {
            "path": self.path,
            "line": self.line,
            "detector": self.detector,
            "masked": self.masked,
            "rule": self.rule,
        }


def _default_controls() -> dict[str, bool]:
    """Return the default v2 controls mapping."""
    return {"ttic_token": False, "mcp_bearer": False}


def _default_targets() -> dict[str, object]:
    """Return the default v2 targets summary mapping."""
    return {
        "tracked_files": 0,
        "run_roots": 0,
        "evidence_roots": 0,
        "tracked_files_source": "none",
    }


def _as_int(value: object, default: int = 0) -> int:
    """Coerce an untyped JSON-like mapping value to ``int``."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        return int(value)
    return default


@dataclass(frozen=True)
class ScanReport:
    """Summary of a completed secret scan, including positive-control status."""

    files_scanned: int
    hits: tuple[ScanHit, ...] = ()
    control_detected: bool = False
    profile: str = "phase4"
    controls: dict[str, bool] = field(default_factory=_default_controls)
    excluded_identifier_shaped: int = 0
    targets: dict[str, object] = field(default_factory=_default_targets)
    suppressed: tuple[SuppressedHit, ...] = ()
    baseline_ok: bool = True

    def to_dict(self) -> dict[str, object]:
        """Serialize the report to a JSON-compatible dictionary."""
        controls_dict: dict[str, bool] = {
            "ttic_token": bool(self.controls.get("ttic_token", False)),
            "mcp_bearer": bool(self.controls.get("mcp_bearer", False)),
        }
        if "png_text_chunk" in self.controls:
            controls_dict["png_text_chunk"] = bool(self.controls.get("png_text_chunk", False))
        return {
            "files_scanned": self.files_scanned,
            "hits": [hit.to_dict() for hit in self.hits],
            "control_detected": self.control_detected,
            "profile": self.profile,
            "controls": controls_dict,
            "excluded_identifier_shaped": int(self.excluded_identifier_shaped),
            "targets": {
                "tracked_files": _as_int(self.targets.get("tracked_files", 0)),
                "run_roots": _as_int(self.targets.get("run_roots", 0)),
                "evidence_roots": _as_int(self.targets.get("evidence_roots", 0)),
                "tracked_files_source": str(self.targets.get("tracked_files_source", "none")),
            },
            "suppressed": [item.to_dict() for item in self.suppressed],
            "baseline_ok": bool(self.baseline_ok),
        }


def mask_value(value: str | None) -> str:
    """Return the masked representation of a secret value.

    Values of length >= ``MASK_MIN_LEN`` (9) are rendered as ``abcd…wxyz``
    using U+2026 ellipsis; shorter or ``None`` values collapse to ``…`` so no
    characters are revealed.

    Args:
        value: Raw secret string to mask, or ``None``.

    Returns:
        Masked string safe for reports and logs.
    """
    if value is None or len(value) < MASK_MIN_LEN:
        return _ELLIPSIS
    return f"{value[:4]}{_ELLIPSIS}{value[-4:]}"


def _is_identifier_shaped(value: str) -> bool:
    """Return True if *value* is a 43-char lowercase identifier containing ``_``.

    Delegates to ``harness.scan_precision.is_identifier_shaped`` (PR-1 / ADR-503).

    Args:
        value: Candidate matched by ``TTIC_TOKEN_PATTERN``.

    Returns:
        ``True`` when *value* has length 43, consists solely of ``[a-z0-9_]``,
        and contains at least one ``_``.
    """
    return is_identifier_shaped(value)


def detect_line_with_exclusions(
    line: str,
    known_secrets: Sequence[str],
    *,
    include_identifier_shaped: bool = False,
) -> tuple[list[tuple[str, str]], int]:
    """Run all four detectors over one line and count identifier-shaped exclusions.

    Detector order is fixed: ``known_secret``, ``ttic_token``, ``auth_header``,
    ``mcp_session_id``. Raw values are returned only to ``scan_file_with_exclusions``,
    which masks them immediately.

    Args:
        line: Single text line or printable ASCII run.
        known_secrets: Known secret strings to match literally.
        include_identifier_shaped: When ``True``, emit identifier-shaped 43-char
            candidates instead of silently excluding them (used in precision mode
            so PR-1 records them as suppressed hits).

    Returns:
        Tuple of ``(emitted_pairs, excluded_count)`` where ``emitted_pairs`` is
        de-duplicated per line and ``excluded_count`` counts identifier-shaped
        43-character candidates skipped on this line.
    """
    candidates: list[tuple[str, str]] = []
    excluded = 0

    for secret in known_secrets:
        if secret and secret in line:
            candidates.append(("known_secret", secret))

    for match in TTIC_TOKEN_PATTERN.finditer(line):
        candidate = match.group(0)
        if _is_identifier_shaped(candidate):
            if include_identifier_shaped:
                candidates.append(("ttic_token", candidate))
            else:
                excluded += 1
            continue
        candidates.append(("ttic_token", candidate))

    for match in BEARER_PATTERN.finditer(line):
        candidates.append(("auth_header", match.group(1)))
    for match in AUTH_HEADER_PATTERN.finditer(line):
        candidates.append(("auth_header", match.group(1)))

    lowered = line.lower()
    line_len = len(line)
    for match in MCP_SESSION_ID_PATTERN.finditer(line):
        window_start = max(0, match.start() - CREDENTIAL_ADJACENCY_WINDOW)
        window_end = min(line_len, match.end() + CREDENTIAL_ADJACENCY_WINDOW)
        window = lowered[window_start:window_end]
        if any(keyword in window for keyword in CREDENTIAL_KEYWORDS):
            candidates.append(("mcp_session_id", match.group(1)))

    emitted: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for pair in candidates:
        if pair not in seen:
            seen.add(pair)
            emitted.append(pair)
    return (emitted, excluded)


def detect_line(line: str, known_secrets: Sequence[str]) -> list[tuple[str, str]]:
    """Run all four detectors over one line and return de-duplicated raw pairs.

    Args:
        line: Single text line or printable ASCII run.
        known_secrets: Known secret strings to match literally.

    Returns:
        List of ``(detector_name, raw_value)`` tuples, de-duplicated per line.
    """
    emitted, _excluded = detect_line_with_exclusions(line, known_secrets)
    return emitted


def _split_glob_root(root_text: str) -> tuple[Path, str]:
    """Split a glob path into its non-glob base directory and relative pattern."""
    parts = Path(root_text).parts
    first_glob = len(parts)
    for idx, part in enumerate(parts):
        if any(ch in part for ch in _GLOB_CHARS):
            first_glob = idx
            break
    base_parts = parts[:first_glob]
    pattern_parts = parts[first_glob:]
    base = Path(*base_parts) if base_parts else Path(".")
    pattern = str(Path(*pattern_parts)) if pattern_parts else "*"
    return base, pattern


def iter_scan_files(roots: Iterable[str | Path]) -> list[Path]:
    """Expand files, directories, and glob roots into a de-duplicated sorted list.

    Missing roots and unreadable directories are skipped without raising.
    A glob that matches a directory is walked recursively.

    Args:
        roots: Iterable of file paths, directory paths, or glob patterns.

    Returns:
        Sorted list of unique file ``Path`` objects.
    """
    seen: set[str] = set()
    result: list[Path] = []

    def _add_file(candidate: Path) -> None:
        try:
            key = str(candidate.resolve())
        except OSError:
            return
        if key not in seen:
            seen.add(key)
            result.append(candidate)

    def _walk_dir(directory: Path) -> None:
        try:
            candidates = sorted(directory.rglob("*"))
        except OSError:
            return
        for candidate in candidates:
            if candidate.is_file():
                _add_file(candidate)

    for root in roots:
        root_text = str(root)
        if any(ch in root_text for ch in _GLOB_CHARS):
            base, pattern = _split_glob_root(root_text)
            if not base.exists():
                continue
            try:
                matches = sorted(base.glob(pattern))
            except (OSError, ValueError):
                continue
            for match in matches:
                if match.is_file():
                    _add_file(match)
                elif match.is_dir():
                    _walk_dir(match)
        else:
            path = Path(root_text)
            if path.is_dir():
                _walk_dir(path)
            elif path.is_file():
                _add_file(path)

    result.sort(key=str)
    return result


def scan_file_with_exclusions(
    path: Path,
    known_secrets: Sequence[str],
    *,
    classifier: Callable[[Candidate], RuleDecision | None] | None = None,
    suppressed_out: list[SuppressedHit] | None = None,
) -> tuple[list[ScanHit], bool, int]:
    """Scan a single text or binary file and return hits, counted flag, and exclusions.

    Binary files (containing a NUL byte or failing strict UTF-8 decoding) are
    scanned by extracting printable ASCII runs (0x20..0x7E) of length >= 8.
    When *classifier* is provided, PNG/WebP files are parsed for text metadata
    chunks (PR-6) with fail-closed fallback to printable-run scanning, and
    suppressed candidates are appended to *suppressed_out*.

    Args:
        path: File path to scan.
        known_secrets: Known secret strings to match literally.
        classifier: Optional pure precision-rule classifier callable.
        suppressed_out: Optional list collecting ``SuppressedHit`` records.

    Returns:
        Tuple of ``(hits, counted, excluded_count)`` where ``counted`` is
        ``False`` if the file could not be read.
    """
    try:
        raw = path.read_bytes()
    except OSError:
        return ([], False, 0)

    hits: list[ScanHit] = []
    excluded_total = 0
    path_str = str(path)
    precision = classifier is not None
    file_kind = file_kind_for(path) if precision else "other"

    def _emit(
        detector: str,
        raw_value: str,
        line_no: int,
        line_text: str,
        origin: str,
        chunk_kind: str | None,
    ) -> None:
        if classifier is not None:
            candidate = Candidate(
                path=path_str,
                line_no=line_no,
                detector=detector,
                raw=raw_value,
                line_text=line_text,
                file_kind=file_kind,
                origin=origin,
                chunk_kind=chunk_kind,
            )
            decision = classifier(candidate)
            if decision is not None:
                if suppressed_out is not None:
                    suppressed_out.append(
                        SuppressedHit(
                            path=path_str,
                            line=line_no,
                            detector=detector,
                            masked=mask_value(raw_value),
                            rule=decision.rule_id,
                        )
                    )
                return
        hits.append(
            ScanHit(
                path=path_str,
                line=line_no,
                detector=detector,
                masked=mask_value(raw_value),
            )
        )

    if precision and file_kind in ("png", "webp"):
        chunks, parsed_ok = extract_container_text(raw)
        if parsed_ok:
            for chunk_kind, chunk_text in chunks:
                pairs, excluded = detect_line_with_exclusions(
                    chunk_text,
                    known_secrets,
                    include_identifier_shaped=True,
                )
                excluded_total += excluded
                for detector, raw_value in pairs:
                    _emit(detector, raw_value, 1, chunk_text, ORIGIN_CONTAINER_CHUNK, chunk_kind)
            return (hits, True, excluded_total)

    text: str | None = None
    if b"\x00" not in raw:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = None

    if text is None:
        offset = 0
        raw_len = len(raw)
        run_origin = (
            ORIGIN_FALLBACK
            if (precision and file_kind in ("png", "webp"))
            else ORIGIN_PRINTABLE_RUN
        )
        while offset < raw_len:
            if 0x20 <= raw[offset] <= 0x7E:
                run_start = offset
                while offset < raw_len and 0x20 <= raw[offset] <= 0x7E:
                    offset += 1
                run_bytes = raw[run_start:offset]
                if len(run_bytes) >= PRINTABLE_RUN_MIN_LEN:
                    run_text = run_bytes.decode("ascii")
                    line_no = raw.count(b"\n", 0, run_start) + 1
                    pairs, excluded = detect_line_with_exclusions(
                        run_text,
                        known_secrets,
                        include_identifier_shaped=precision,
                    )
                    excluded_total += excluded
                    for detector, raw_value in pairs:
                        _emit(detector, raw_value, line_no, run_text, run_origin, None)
            else:
                offset += 1
    else:
        for index, line in enumerate(text.splitlines(), start=1):
            pairs, excluded = detect_line_with_exclusions(
                line,
                known_secrets,
                include_identifier_shaped=precision,
            )
            excluded_total += excluded
            for detector, raw_value in pairs:
                _emit(detector, raw_value, index, line, ORIGIN_LINE, None)

    return (hits, True, excluded_total)


def scan_file(path: Path, known_secrets: Sequence[str]) -> tuple[list[ScanHit], bool]:
    """Scan a single text or binary file and return masked hits and counted flag.

    Args:
        path: File path to scan.
        known_secrets: Known secret strings to match literally.

    Returns:
        Tuple of ``(hits, counted)`` where ``counted`` is ``False`` if the file
        could not be read.
    """
    hits, counted, _excluded = scan_file_with_exclusions(path, known_secrets)
    return (hits, counted)


def run_positive_control(control_token: str, known_secrets: Sequence[str]) -> bool:
    """Write the synthetic control token to a temp file and verify detection.

    The temp directory lives outside all scan roots so control hits never enter
    the scan report.

    Args:
        control_token: Synthetic token string to write and detect.
        known_secrets: Known secrets passed through to ``scan_file``.

    Returns:
        ``True`` if the ``ttic_token`` detector matched the masked control token.
    """
    expected_masked = mask_value(control_token)
    with tempfile.TemporaryDirectory() as temp_dir:
        try:
            control_path = Path(temp_dir) / "control_probe.txt"
            control_path.write_text(f"token={control_token}\n", encoding="utf-8")
            hits, _counted = scan_file(control_path, known_secrets)
        except OSError:
            return False
        return any(hit.detector == "ttic_token" and hit.masked == expected_masked for hit in hits)


def run_bearer_control(control_bearer: str, known_secrets: Sequence[str]) -> bool:
    """Write a synthetic bearer authorization line to a temp file and verify detection.

    The temp directory lives outside all scan roots so control hits never enter
    the scan report.

    Args:
        control_bearer: Synthetic bearer credential to write and detect.
        known_secrets: Known secrets passed through to ``scan_file_with_exclusions``.

    Returns:
        ``True`` if the ``auth_header`` detector matched the masked bearer value.
    """
    expected_masked = mask_value(control_bearer)
    header_prefix = "Authorization: " + "Bearer "
    with tempfile.TemporaryDirectory() as temp_dir:
        try:
            control_path = Path(temp_dir) / "bearer_control_probe.txt"
            control_path.write_text(f"{header_prefix}{control_bearer}\n", encoding="utf-8")
            hits, _counted, _excluded = scan_file_with_exclusions(control_path, known_secrets)
        except OSError:
            return False
        return any(hit.detector == "auth_header" and hit.masked == expected_masked for hit in hits)


def run_png_text_chunk_control(control_token: str, known_secrets: Sequence[str]) -> bool:
    """Write a minimal PNG with a ``tEXt`` chunk carrying *control_token* and verify detection.

    The temp directory lives outside all scan roots so control hits never enter
    the scan report.

    Args:
        control_token: Synthetic token string to embed and detect.
        known_secrets: Known secrets passed through to ``scan_file_with_exclusions``.

    Returns:
        ``True`` if the ``ttic_token`` detector matched the masked control token
        under the precision classifier.
    """
    expected_masked = mask_value(control_token)
    with tempfile.TemporaryDirectory() as temp_dir:
        try:
            payload = build_png_with_text_chunk("Comment", "token=" + control_token)
            control_path = Path(temp_dir) / "png_control_probe.png"
            control_path.write_bytes(payload)
            suppressed: list[SuppressedHit] = []
            hits, _counted, _excluded = scan_file_with_exclusions(
                control_path,
                known_secrets,
                classifier=lambda candidate: classify(candidate, baseline=()),
                suppressed_out=suppressed,
            )
        except OSError:
            return False
        return any(hit.detector == "ttic_token" and hit.masked == expected_masked for hit in hits)


def scan_outputs(
    paths: Iterable[str | Path],
    *,
    known_secrets: Iterable[str] = (),
    control_token: str | None = None,
    control_bearer: str | None = None,
    profile: str = "phase4",
    targets: Mapping[str, object] | None = None,
    precision: bool = False,
    baseline_path: str | Path | None = None,
    baseline: Sequence[BaselineEntry] | None = None,
) -> ScanReport:
    """Scan the given paths and run all required in-invocation positive controls.

    Args:
        paths: Files, directories, or glob patterns to scan.
        known_secrets: Optional iterable of known secret values to match literally.
        control_token: Optional override for the synthetic TTIC control token.
        control_bearer: Optional override for the synthetic bearer control value.
        profile: Scan profile label (``"phase4"``, ``"phase5"``, or ``"tracked"``).
        targets: Optional target-count summary dictionary for ``ScanReport.targets``.
        precision: When ``True``, enable PR-1..PR-6 classification and the
            ``png_text_chunk`` positive control.
        baseline_path: Optional path to a schema-v1 baseline JSON file.
        baseline: Optional pre-loaded ``BaselineEntry`` sequence.

    Returns:
        Frozen ``ScanReport`` with masked hits, suppressed hits, excluded count,
        baseline status, and control status.
    """
    secrets = tuple(secret for secret in known_secrets if secret)
    files = iter_scan_files(paths)
    token = CONTROL_TOKEN if control_token is None else control_token
    bearer = CONTROL_BEARER if control_bearer is None else control_bearer

    baseline_entries: tuple[BaselineEntry, ...] = ()
    baseline_ok = True
    if baseline is not None:
        baseline_entries = tuple(baseline)
    elif baseline_path is not None:
        try:
            baseline_entries = load_baseline(
                baseline_path,
                control_values=(CONTROL_TOKEN, CONTROL_BEARER, token),
            )
        except ValueError:
            baseline_entries = ()
            baseline_ok = False

    classifier: Callable[[Candidate], RuleDecision | None] | None = None
    if precision:
        classifier = lambda candidate: classify(candidate, baseline=baseline_entries)  # noqa: E731

    hits: list[ScanHit] = []
    suppressed: list[SuppressedHit] = []
    files_scanned = 0
    excluded_total = 0

    for file_path in files:
        if classifier is not None:
            file_hits, counted, excluded = scan_file_with_exclusions(
                file_path,
                secrets,
                classifier=classifier,
                suppressed_out=suppressed,
            )
        else:
            file_hits, counted, excluded = scan_file_with_exclusions(file_path, secrets)
        if counted:
            files_scanned += 1
        hits.extend(file_hits)
        excluded_total += excluded

    ttic_ok = run_positive_control(token, secrets)
    bearer_ok = run_bearer_control(bearer, secrets)
    if precision:
        png_ok = run_png_text_chunk_control(token, secrets)
        controls = {"ttic_token": ttic_ok, "mcp_bearer": bearer_ok, "png_text_chunk": png_ok}
        control_detected = ttic_ok and bearer_ok and png_ok
    else:
        controls = {"ttic_token": ttic_ok, "mcp_bearer": bearer_ok}
        control_detected = ttic_ok and bearer_ok

    hits.sort(key=lambda hit: (hit.path, hit.line, hit.detector))
    suppressed.sort(key=lambda item: (item.path, item.line, item.detector, item.rule))
    if targets is None:
        targets_map = _default_targets()
    else:
        targets_map = {
            "tracked_files": _as_int(targets.get("tracked_files", 0)),
            "run_roots": _as_int(targets.get("run_roots", 0)),
            "evidence_roots": _as_int(targets.get("evidence_roots", 0)),
            "tracked_files_source": str(targets.get("tracked_files_source", "none")),
        }
    return ScanReport(
        files_scanned=files_scanned,
        hits=tuple(hits),
        control_detected=control_detected,
        profile=profile,
        controls=controls,
        excluded_identifier_shaped=excluded_total,
        targets=targets_map,
        suppressed=tuple(suppressed),
        baseline_ok=baseline_ok,
    )


def exit_code_for(report: ScanReport) -> int:
    """Map a ``ScanReport`` to its exit code with missed-control precedence.

    Args:
        report: Completed ``ScanReport``.

    Returns:
        ``EXIT_CONTROL_MISSED`` (3) if a control was missed or baseline loading
        failed, ``EXIT_HIT`` (1) if any hit was found, otherwise ``EXIT_CLEAN`` (0).
    """
    if not report.control_detected or not report.baseline_ok:
        return EXIT_CONTROL_MISSED
    if report.hits:
        return EXIT_HIT
    return EXIT_CLEAN


@dataclass(frozen=True)
class Phase5Targets:
    """Resolved Phase 5 scan target paths and per-group file counts."""

    paths: tuple[str, ...]
    tracked_files: int
    run_roots: int
    evidence_roots: int
    tracked_files_source: str

    def targets_dict(self) -> dict[str, object]:
        """Return the JSON-compatible targets summary mapping."""
        return {
            "tracked_files": self.tracked_files,
            "run_roots": self.run_roots,
            "evidence_roots": self.evidence_roots,
            "tracked_files_source": self.tracked_files_source,
        }


def _default_git_runner(argv: list[str]) -> tuple[int, bytes]:
    """Run a bounded git subprocess without a shell and return ``(returncode, stdout)``."""
    completed = run_git(argv, cwd=Path.cwd())
    return (completed.returncode, completed.stdout.encode("utf-8", errors="surrogateescape"))


def _discover_repo_root() -> Path:
    """Discover the repository root via git or upward ``.git`` traversal."""
    try:
        completed = run_git(["git", "rev-parse", "--show-toplevel"], cwd=Path.cwd())
        if completed.returncode == 0 and completed.stdout.strip():
            return Path(completed.stdout.strip())
    except (GitMissingError, GitTimeoutError, OSError):
        pass
    start = Path.cwd().resolve()
    for candidate in (start, *start.parents):
        if (candidate / ".git").exists():
            return candidate
    return start


def _tracked_files(
    repo_root: Path,
    git_runner: Callable[[list[str]], tuple[int, bytes]] | None = None,
) -> tuple[list[Path], str]:
    """List repository files via ``git ls-files -z`` or a filesystem walk fallback."""
    runner = git_runner if git_runner is not None else _default_git_runner
    try:
        code, out = runner(["git", "-C", str(repo_root), "ls-files", "-z"])
    except (GitMissingError, OSError):
        code, out = (1, b"")
    if code == 0:
        entries = [
            entry for entry in out.decode("utf-8", errors="surrogateescape").split("\x00") if entry
        ]
        return ([repo_root / entry for entry in entries], "git")
    walked: list[Path] = []
    for candidate in sorted(repo_root.rglob("*")):
        if candidate.is_file() and ".git" not in candidate.relative_to(repo_root).parts:
            walked.append(candidate)
    return (walked, "walk")


def resolve_phase5_targets(
    repo_root: Path | None = None,
    *,
    git_runner: Callable[[list[str]], tuple[int, bytes]] | None = None,
) -> Phase5Targets:
    """Resolve the ``--phase5`` target set and per-group file counts.

    Args:
        repo_root: Optional repository root; auto-discovered when omitted.
        git_runner: Optional injectable callable ``(argv) -> (returncode, stdout)``.

    Returns:
        Frozen ``Phase5Targets`` with de-duplicated sorted paths and counts.
    """
    root = repo_root if repo_root is not None else _discover_repo_root()
    tracked, source = _tracked_files(root, git_runner=git_runner)
    run_files = iter_scan_files([root / pattern for pattern in PHASE5_RUN_ROOTS])
    evidence_files = iter_scan_files([root / pattern for pattern in PHASE5_EVIDENCE_ROOTS])

    seen: set[str] = set()
    merged: list[Path] = []
    for candidate in (*tracked, *run_files, *evidence_files):
        try:
            key = str(candidate.resolve())
        except OSError:
            continue
        if key not in seen:
            seen.add(key)
            merged.append(candidate)
    merged.sort(key=str)
    return Phase5Targets(
        paths=tuple(str(path) for path in merged),
        tracked_files=len(tracked),
        run_roots=len(run_files),
        evidence_roots=len(evidence_files),
        tracked_files_source=source,
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for ``python -m harness.secret_scan``."""
    parser = argparse.ArgumentParser(prog="python -m harness.secret_scan")
    parser.add_argument(
        "--phase4",
        action="store_true",
        help="scan the default Phase 4 roots",
    )
    parser.add_argument(
        "--phase5",
        action="store_true",
        help="scan the Phase 5 target set",
    )
    parser.add_argument(
        "--root",
        action="append",
        default=[],
        help="path, directory, or glob to scan (repeatable)",
    )
    parser.add_argument(
        "--known-secret-env",
        default=DEFAULT_KNOWN_SECRET_ENV,
        help="env var name holding the known secret",
    )
    parser.add_argument(
        "--out",
        default=None,
        help="path to write the JSON ScanReport; defaults by profile",
    )
    parser.add_argument(
        "--precision",
        action="store_true",
        help="apply PR-1..PR-6 precision rules and record suppressed hits",
    )
    parser.add_argument(
        "--baseline",
        default=None,
        help="path to reviewed fingerprint baseline JSON",
    )
    parser.add_argument(
        "--tracked-only",
        action="store_true",
        help="scan only git-tracked files",
    )
    parser.add_argument(
        "--release",
        action="store_true",
        help="run the sharded Phase 7 release scan profile (requires --shard or --release-merge)",
    )
    parser.add_argument(
        "--shard",
        default=None,
        help="1-based shard specification K/N for --release",
    )
    parser.add_argument(
        "--release-merge",
        default=None,
        help="directory of shard JSON reports to validate and merge",
    )
    parser.add_argument(
        "--artifacts",
        default=None,
        help="directory of extracted release artifacts to scan uncapped (D8 archive-dir mode)",
    )
    parser.add_argument(
        "--history",
        action="store_true",
        help="scan all git history blobs and map findings to commit and path (D8 history mode)",
    )
    parser.add_argument(
        "--privacy",
        action="store_true",
        help="enable privacy rules for host username and absolute host paths (D8)",
    )
    parser.add_argument(
        "--allowlist",
        default=None,
        help="path to D8 exact-fingerprint allowlist JSON file",
    )
    parser.add_argument(
        "--extract-archive",
        action="append",
        default=None,
        metavar="PATH",
        help="archive (.whl, .zip, .tar.gz, .tgz) to extract safely into --extract-dir (repeatable, D8)",
    )
    parser.add_argument(
        "--extract-dir",
        default=None,
        metavar="DIR",
        help="destination directory for --extract-archive (D8)",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    control_token: str | None = None,
    control_bearer: str | None = None,
    git_runner: Callable[[list[str]], tuple[int, bytes]] | None = None,
    clock: Callable[[], float] | None = None,
) -> int:
    """CLI entry point for the Phase 4/5/7 secret scanner.

    Scans before writing the JSON report so the output file cannot self-hit.
    Never prints raw secret values to stdout, stderr, or the report.

    Args:
        argv: Optional argument list; defaults to ``sys.argv[1:]``.
        control_token: Optional override for the synthetic TTIC control token.
        control_bearer: Optional override for the synthetic bearer control value.
        git_runner: Optional injectable git runner for ``--release`` target resolution.
        clock: Optional monotonic clock callable for ``--release`` shard timing.

    Returns:
        Exit code: 0 (no hits with controls detected), 1 (hits found), 3
        (positive control missed), or 4 (release shard/merge incomplete).
    """
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.extract_archive is not None:
        if args.extract_dir is None:
            parser.error("--extract-archive requires --extract-dir")
        if (
            args.artifacts is not None
            or args.history
            or args.release
            or args.release_merge is not None
            or args.shard is not None
            or args.phase4
            or args.phase5
            or args.tracked_only
        ):
            parser.error("--extract-archive cannot be combined with scan profile flags")
        from harness.release_scan import run_d8_extract_cli

        return run_d8_extract_cli(args)

    if args.artifacts is not None or args.history:
        if args.artifacts is not None and args.history:
            parser.error("--artifacts and --history are mutually exclusive")
        if (
            args.release
            or args.release_merge is not None
            or args.shard is not None
            or args.phase4
            or args.phase5
            or args.tracked_only
        ):
            parser.error("--artifacts/--history cannot be combined with other scan profile flags")
        from harness.release_scan import run_d8_cli

        return run_d8_cli(
            args,
            control_token=control_token,
            control_bearer=control_bearer,
            clock=clock,
        )

    if args.release or args.release_merge is not None or args.shard is not None:
        if args.phase4 or args.phase5 or args.tracked_only:
            parser.error("--release cannot be combined with --phase4, --phase5, or --tracked-only")
        if args.shard is not None and args.release_merge is not None:
            parser.error("--shard and --release-merge are mutually exclusive")
        if args.shard is None and args.release_merge is None:
            parser.error("--release requires --shard K/N or --release-merge DIR")
        from harness.release_scan import run_release_cli

        return run_release_cli(
            args,
            control_token=control_token,
            control_bearer=control_bearer,
            git_runner=git_runner,
            clock=clock,
        )

    roots = list(args.root)
    phase5_targets: Phase5Targets | None = None
    if args.phase5:
        phase5_targets = resolve_phase5_targets()
        roots.extend(phase5_targets.paths)
    if args.tracked_only:
        tracked_paths, _source = _tracked_files(_discover_repo_root())
        roots.extend(str(p) for p in tracked_paths)
    if args.phase4:
        roots.extend(DEFAULT_ROOTS)
    if not roots:
        parser.error("--phase4, --phase5, --tracked-only or at least one --root is required")

    profile = "phase5" if args.phase5 else ("tracked" if args.tracked_only else "phase4")
    targets = phase5_targets.targets_dict() if phase5_targets is not None else None

    env_value = os.environ.get(args.known_secret_env) or ""
    secrets: tuple[str, ...] = (env_value,) if env_value else ()
    report = scan_outputs(
        roots,
        known_secrets=secrets,
        control_token=control_token,
        control_bearer=control_bearer,
        profile=profile,
        targets=targets,
        precision=args.precision,
        baseline_path=args.baseline,
    )

    if args.out is not None:
        out_path = Path(args.out)
    else:
        out_path = Path(DEFAULT_PHASE5_REPORT_PATH if profile == "phase5" else DEFAULT_REPORT_PATH)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(report.to_dict(), indent=2, sort_keys=True),
        encoding="utf-8",
    )

    code = exit_code_for(report)
    ttic_text = "true" if report.controls.get("ttic_token") else "false"
    bearer_text = "true" if report.controls.get("mcp_bearer") else "false"
    control_text = "true" if report.control_detected else "false"
    baseline_text = "true" if report.baseline_ok else "false"
    print(
        f"SECRET_SCAN profile={report.profile} "
        f"files_scanned={report.files_scanned} "
        f"hits={len(report.hits)} "
        f"excluded_identifier_shaped={report.excluded_identifier_shaped} "
        f"controls_ttic_token={ttic_text} "
        f"controls_mcp_bearer={bearer_text} "
        f"control_detected={control_text} "
        f"suppressed={len(report.suppressed)} "
        f"baseline_ok={baseline_text} "
        f"exit_code={code} "
        f"report={out_path}"
    )
    return code


if __name__ == "__main__":
    raise SystemExit(main())
