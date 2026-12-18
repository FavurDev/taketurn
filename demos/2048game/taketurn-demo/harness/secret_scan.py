"""Phase 4 secret scanner with in-run positive control (ADR-414). Stdlib only."""

from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

TTIC_TOKEN_LENGTH = 43
TTIC_TOKEN_ALPHABET = "A-Za-z0-9_-"
TTIC_TOKEN_PATTERN = re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])")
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
CONTROL_TOKEN = "TTSCANCONTROL0123456789abcdefghijklmnopqrst"
DEFAULT_ROOTS = (
    ".taketurn/runs",
    ".taketurn/harness-records",
    ".taketurn/clip10-*",
    "docs/evidence/phase-4-*",
    "docs/img",
)
DEFAULT_KNOWN_SECRET_ENV = "TAKETURN_SCAN_SECRET"
DEFAULT_REPORT_PATH = "docs/evidence/phase-4-sprint-3/secret-scan-report.json"
EXIT_CLEAN = 0
EXIT_HIT = 1
EXIT_CONTROL_MISSED = 3

_ELLIPSIS = "\u2026"
_GLOB_CHARS = ("*", "?", "[")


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
class ScanReport:
    """Summary of a completed secret scan, including positive-control status."""

    files_scanned: int
    hits: tuple[ScanHit, ...] = ()
    control_detected: bool = False

    def to_dict(self) -> dict[str, object]:
        """Serialize the report to a JSON-compatible dictionary."""
        return {
            "files_scanned": self.files_scanned,
            "hits": [hit.to_dict() for hit in self.hits],
            "control_detected": self.control_detected,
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


def _is_ttic_token_candidate(value: str) -> bool:
    """Return True if *value* is a 43-char base64url token with digit and uppercase.

    URL-safe base64 tokens of 32 random bytes contain both ASCII digits and
    uppercase letters, whereas lowercase ``snake_case`` identifiers (such as
    43-character pytest node names) do not.

    Args:
        value: Candidate matched by ``TTIC_TOKEN_PATTERN``.

    Returns:
        ``True`` when *value* has length 43 and contains at least one ASCII
        digit and at least one ASCII uppercase letter.
    """
    if len(value) != TTIC_TOKEN_LENGTH:
        return False
    has_digit = any("0" <= ch <= "9" for ch in value)
    has_upper = any("A" <= ch <= "Z" for ch in value)
    return has_digit and has_upper


def detect_line(line: str, known_secrets: Sequence[str]) -> list[tuple[str, str]]:
    """Run all four detectors over one line and return de-duplicated raw pairs.

    Detector order is fixed: ``known_secret``, ``ttic_token``, ``auth_header``,
    ``mcp_session_id``. Raw values are returned only to ``scan_file``, which
    masks them immediately.

    Args:
        line: Single text line or printable ASCII run.
        known_secrets: Known secret strings to match literally.

    Returns:
        List of ``(detector_name, raw_value)`` tuples, de-duplicated per line.
    """
    candidates: list[tuple[str, str]] = []

    for secret in known_secrets:
        if secret and secret in line:
            candidates.append(("known_secret", secret))

    for match in TTIC_TOKEN_PATTERN.finditer(line):
        candidate = match.group(0)
        if _is_ttic_token_candidate(candidate):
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


def scan_file(path: Path, known_secrets: Sequence[str]) -> tuple[list[ScanHit], bool]:
    """Scan a single text or binary file and return masked hits and counted flag.

    Binary files (containing a NUL byte or failing strict UTF-8 decoding) are
    scanned by extracting printable ASCII runs (0x20..0x7E) of length >= 8.

    Args:
        path: File path to scan.
        known_secrets: Known secret strings to match literally.

    Returns:
        Tuple of ``(hits, counted)`` where ``counted`` is ``False`` if the file
        could not be read.
    """
    try:
        raw = path.read_bytes()
    except OSError:
        return ([], False)

    hits: list[ScanHit] = []
    path_str = str(path)

    text: str | None = None
    if b"\x00" not in raw:
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = None

    if text is None:
        offset = 0
        raw_len = len(raw)
        while offset < raw_len:
            if 0x20 <= raw[offset] <= 0x7E:
                run_start = offset
                while offset < raw_len and 0x20 <= raw[offset] <= 0x7E:
                    offset += 1
                run_bytes = raw[run_start:offset]
                if len(run_bytes) >= PRINTABLE_RUN_MIN_LEN:
                    run_text = run_bytes.decode("ascii")
                    line_no = raw.count(b"\n", 0, run_start) + 1
                    for detector, raw_value in detect_line(run_text, known_secrets):
                        hits.append(
                            ScanHit(
                                path=path_str,
                                line=line_no,
                                detector=detector,
                                masked=mask_value(raw_value),
                            )
                        )
            else:
                offset += 1
    else:
        for index, line in enumerate(text.splitlines(), start=1):
            for detector, raw_value in detect_line(line, known_secrets):
                hits.append(
                    ScanHit(
                        path=path_str,
                        line=index,
                        detector=detector,
                        masked=mask_value(raw_value),
                    )
                )

    return (hits, True)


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


def scan_outputs(
    paths: Iterable[str | Path],
    *,
    known_secrets: Iterable[str] = (),
    control_token: str | None = None,
) -> ScanReport:
    """Scan the given paths and run the in-invocation positive control.

    Args:
        paths: Files, directories, or glob patterns to scan.
        known_secrets: Optional iterable of known secret values to match literally.
        control_token: Optional override for the synthetic control token.

    Returns:
        Frozen ``ScanReport`` with masked hits and ``control_detected`` status.
    """
    secrets = tuple(secret for secret in known_secrets if secret)
    files = iter_scan_files(paths)
    hits: list[ScanHit] = []
    files_scanned = 0

    for file_path in files:
        file_hits, counted = scan_file(file_path, secrets)
        if counted:
            files_scanned += 1
        hits.extend(file_hits)

    token = CONTROL_TOKEN if control_token is None else control_token
    control_detected = run_positive_control(token, secrets)
    hits.sort(key=lambda hit: (hit.path, hit.line, hit.detector))
    return ScanReport(
        files_scanned=files_scanned,
        hits=tuple(hits),
        control_detected=control_detected,
    )


def exit_code_for(report: ScanReport) -> int:
    """Map a ``ScanReport`` to its exit code with missed-control precedence.

    Args:
        report: Completed ``ScanReport``.

    Returns:
        ``EXIT_CONTROL_MISSED`` (3) if the control was missed, ``EXIT_HIT`` (1)
        if any hit was found, otherwise ``EXIT_CLEAN`` (0).
    """
    if not report.control_detected:
        return EXIT_CONTROL_MISSED
    if report.hits:
        return EXIT_HIT
    return EXIT_CLEAN


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI argument parser for ``python -m harness.secret_scan``."""
    parser = argparse.ArgumentParser(prog="python -m harness.secret_scan")
    parser.add_argument(
        "--phase4",
        action="store_true",
        help="scan the default Phase 4 roots",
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
        default=DEFAULT_REPORT_PATH,
        help="path to write the JSON ScanReport",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    control_token: str | None = None,
) -> int:
    """CLI entry point for the Phase 4 secret scanner.

    Scans before writing the JSON report so the output file cannot self-hit.
    Never prints raw secret values to stdout, stderr, or the report.

    Args:
        argv: Optional argument list; defaults to ``sys.argv[1:]``.
        control_token: Optional override for the synthetic control token.

    Returns:
        Exit code: 0 (clean with control detected), 1 (hits found), or 3
        (positive control missed).
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    roots = list(args.root)
    if args.phase4:
        roots.extend(DEFAULT_ROOTS)
    if not roots:
        parser.error("--phase4 or at least one --root is required")

    env_value = os.environ.get(args.known_secret_env) or ""
    secrets: tuple[str, ...] = (env_value,) if env_value else ()
    report = scan_outputs(roots, known_secrets=secrets, control_token=control_token)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(report.to_dict(), indent=2, sort_keys=True),
        encoding="utf-8",
    )

    code = exit_code_for(report)
    control_text = "true" if report.control_detected else "false"
    print(
        f"SECRET_SCAN files_scanned={report.files_scanned} "
        f"hits={len(report.hits)} "
        f"control_detected={control_text} "
        f"exit_code={code} "
        f"report={out_path}"
    )
    return code


if __name__ == "__main__":
    raise SystemExit(main())
