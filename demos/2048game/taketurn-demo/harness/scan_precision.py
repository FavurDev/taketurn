"""Pure stdlib-only secret-scanning precision rules (PR-1..PR-6) and baseline loader.

Implements structural classification rules, control-proof baseline validation,
and PNG/WebP text-chunk extraction with fail-closed fallback for the
``taketurn-demo`` secret scanner (ADR-710, ADR-711).
"""

from __future__ import annotations

import hashlib
import json
import re
import struct
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

RULE_IDS: tuple[str, ...] = ("PR-1", "PR-2", "PR-3", "PR-4", "PR-5", "PR-6")
BASELINE_SCHEMA = "taketurn-demo/scan-baseline/1"
FILE_KINDS: frozenset[str] = frozenset(
    ("markdown", "text", "json_report", "json", "lockfile", "png", "webp", "other")
)
ORIGIN_LINE = "line"
ORIGIN_PRINTABLE_RUN = "printable_run"
ORIGIN_CONTAINER_CHUNK = "container_chunk"
ORIGIN_FALLBACK = "fallback_printable_run"

MARKDOWN_SUFFIXES: tuple[str, ...] = (".md", ".markdown")
TEXT_SUFFIXES: tuple[str, ...] = (".txt",)
IMAGE_KINDS: frozenset[str] = frozenset(("png", "webp"))
LOCKFILE_NAMES: tuple[str, ...] = ("poetry.lock",)
LOCKFILE_SUFFIX = ".lock"

SCANNER_REPORT_NAME_PATTERN = re.compile(
    r"^(secret-scan.*\.json|shard-\d+-of-\d+\.json)$",
    re.IGNORECASE,
)
PLACEHOLDER_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^<[^>]*>$"),
    re.compile(r"^\$\{[^}]*\}$"),
    re.compile(r"^\$env:[A-Za-z_][A-Za-z0-9_]*$", re.IGNORECASE),
    re.compile(r"^%[A-Za-z_][A-Za-z0-9_]*%$"),
    re.compile(r"^[xX*]+$"),
    re.compile(r"^REDACTED$", re.IGNORECASE),
)
ELLIPSIS_CHAR = "\u2026"
MASK_SHAPE_PATTERN = re.compile(r"^.{4}\u2026.{4}$")
LOCKFILE_HASH_LINE_PATTERN = re.compile(
    r'(^\s*(?:hash|files)\s*=|\{\s*file\s*=|hash\s*=\s*"sha256:)'
)

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
WEBP_RIFF = b"RIFF"
WEBP_TAG = b"WEBP"
PNG_TEXT_CHUNK_TYPES: tuple[str, ...] = ("tEXt", "iTXt", "zTXt")
WEBP_TEXT_CHUNK_TYPES: tuple[str, ...] = ("EXIF", "XMP ")

SHA256_HEX_PATTERN = re.compile(r"^[0-9a-f]{64}$")
BASELINE_REQUIRED_KEYS: tuple[str, ...] = (
    "path",
    "detector",
    "value_sha256",
    "rule",
    "justification",
    "reviewed_in",
)

_TTIC_TOKEN_LENGTH = 43
_IDENTIFIER_CHARS: frozenset[str] = frozenset("abcdefghijklmnopqrstuvwxyz0123456789_")


@dataclass(frozen=True)
class Candidate:
    """Single unmasked candidate hit passed to ``classify``."""

    path: str
    line_no: int
    detector: str
    raw: str
    line_text: str
    file_kind: str
    origin: str = ORIGIN_LINE
    chunk_kind: str | None = None


@dataclass(frozen=True)
class RuleDecision:
    """Suppression decision returned when a precision rule matches a candidate."""

    rule_id: str
    reason: str


@dataclass(frozen=True)
class BaselineEntry:
    """Single reviewed PR-5 baseline fingerprint entry."""

    path: str
    detector: str
    value_sha256: str
    rule: str = "PR-5"
    justification: str = ""
    reviewed_in: str = ""


def is_identifier_shaped(value: str) -> bool:
    """Return True if *value* is a 43-char lowercase identifier containing ``_``.

    Implements PR-1 (moved ADR-503 identifier-shaped rule).

    Args:
        value: Candidate string matched by the TTIC token detector.

    Returns:
        ``True`` when *value* has length 43, consists solely of ``[a-z0-9_]``,
        and contains at least one underscore.
    """
    if len(value) != _TTIC_TOKEN_LENGTH:
        return False
    return "_" in value and all(ch in _IDENTIFIER_CHARS for ch in value)


def file_kind_for(path: str | Path) -> str:
    """Classify a file path into the ``file_kind`` taxonomy used by PR-2/3/4/6.

    Args:
        path: File path as string or ``Path``.

    Returns:
        One of ``"lockfile"``, ``"markdown"``, ``"text"``, ``"json_report"``,
        ``"json"``, ``"png"``, ``"webp"``, or ``"other"``.
    """
    p = Path(path)
    name = p.name.lower()
    suffix = p.suffix.lower()
    if name in LOCKFILE_NAMES or suffix == LOCKFILE_SUFFIX:
        return "lockfile"
    if suffix in MARKDOWN_SUFFIXES:
        return "markdown"
    if suffix in TEXT_SUFFIXES:
        return "text"
    if suffix == ".json":
        if SCANNER_REPORT_NAME_PATTERN.match(name):
            return "json_report"
        return "json"
    if suffix == ".png":
        return "png"
    if suffix == ".webp":
        return "webp"
    return "other"


def _path_matches_baseline(candidate_path: str, entry_path: str) -> bool:
    """Compare candidate and baseline paths using POSIX separators."""
    cand_posix = candidate_path.replace("\\", "/")
    entry_posix = entry_path.replace("\\", "/")
    if cand_posix == entry_posix:
        return True
    return not entry_posix.startswith("/") and cand_posix.endswith("/" + entry_posix)


def classify(
    candidate: Candidate,
    *,
    baseline: Sequence[BaselineEntry] = (),
) -> RuleDecision | None:
    """Evaluate PR-1..PR-6 in fixed order and return the first matching decision.

    Rule order is fixed: PR-6, PR-1, PR-2, PR-3, PR-4, PR-5.

    Args:
        candidate: Unmasked candidate hit with file and origin context.
        baseline: Optional sequence of validated ``BaselineEntry`` records for PR-5.

    Returns:
        ``RuleDecision`` when the candidate is suppressed, or ``None`` when it
        must be reported as a hit.
    """
    # PR-6 — binary container pixel data
    if candidate.file_kind in IMAGE_KINDS and candidate.origin == ORIGIN_PRINTABLE_RUN:
        return RuleDecision(rule_id="PR-6", reason="container_pixel_data")

    # PR-1 — identifier-shaped 43-char TTIC candidate
    if candidate.detector == "ttic_token" and is_identifier_shaped(candidate.raw):
        return RuleDecision(rule_id="PR-1", reason="identifier_shaped")

    # PR-2 — documentation placeholder in Markdown/text only
    if candidate.file_kind in ("markdown", "text"):
        if ELLIPSIS_CHAR in candidate.raw:
            return RuleDecision(rule_id="PR-2", reason="placeholder")
        for pattern in PLACEHOLDER_PATTERNS:
            if pattern.fullmatch(candidate.raw):
                return RuleDecision(rule_id="PR-2", reason="placeholder")

    # PR-3 — masked report self-reference in scanner report JSON only
    if candidate.file_kind == "json_report":
        if candidate.raw == ELLIPSIS_CHAR or MASK_SHAPE_PATTERN.fullmatch(candidate.raw):
            return RuleDecision(rule_id="PR-3", reason="masked_report")

    # PR-4 — lockfile integrity digest entry only
    if candidate.file_kind == "lockfile":
        if LOCKFILE_HASH_LINE_PATTERN.search(candidate.line_text):
            return RuleDecision(rule_id="PR-4", reason="lockfile_hash")

    # PR-5 — reviewed fingerprint baseline (path + detector + sha256 all match)
    if baseline:
        digest = hashlib.sha256(candidate.raw.encode("utf-8")).hexdigest()
        for entry in baseline:
            if (
                _path_matches_baseline(candidate.path, entry.path)
                and entry.detector == candidate.detector
                and entry.value_sha256 == digest
            ):
                reason = entry.justification if entry.justification else "baseline_match"
                return RuleDecision(rule_id="PR-5", reason=reason)

    return None


def load_baseline(
    path: str | Path,
    control_values: Sequence[str],
) -> tuple[BaselineEntry, ...]:
    """Load and validate a schema-v1 baseline file, refusing control fingerprints.

    Schema validation runs before the control-fingerprint check.

    Args:
        path: Path to the JSON baseline file.
        control_values: Active positive-control raw values that must never be baselined.

    Returns:
        Tuple of validated ``BaselineEntry`` records.

    Raises:
        ValueError: With ``"baseline_schema"`` on any I/O, JSON, or schema defect,
            or ``"baseline_contains_control"`` if any entry fingerprints a control value.
    """
    try:
        raw_text = Path(path).read_text(encoding="utf-8")
        parsed = json.loads(raw_text)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("baseline_schema") from exc

    if not isinstance(parsed, dict):
        raise ValueError("baseline_schema")
    if parsed.get("schema") != BASELINE_SCHEMA:
        raise ValueError("baseline_schema")
    raw_entries = parsed.get("entries")
    if not isinstance(raw_entries, list):
        raise ValueError("baseline_schema")

    entries: list[BaselineEntry] = []
    for item in raw_entries:
        if not isinstance(item, dict):
            raise ValueError("baseline_schema")
        for key in BASELINE_REQUIRED_KEYS:
            if key not in item or not isinstance(item[key], str):
                raise ValueError("baseline_schema")
        if (
            not item["path"]
            or not item["detector"]
            or not item["justification"]
            or not item["reviewed_in"]
        ):
            raise ValueError("baseline_schema")
        if item["rule"] != "PR-5":
            raise ValueError("baseline_schema")
        if not SHA256_HEX_PATTERN.fullmatch(item["value_sha256"]):
            raise ValueError("baseline_schema")
        entries.append(
            BaselineEntry(
                path=item["path"],
                detector=item["detector"],
                value_sha256=item["value_sha256"],
                rule=item["rule"],
                justification=item["justification"],
                reviewed_in=item["reviewed_in"],
            )
        )

    control_digests = frozenset(
        hashlib.sha256(val.encode("utf-8")).hexdigest() for val in control_values if val
    )
    for entry in entries:
        if entry.value_sha256 in control_digests:
            raise ValueError("baseline_contains_control")

    return tuple(entries)


def extract_png_text_chunks(raw: bytes) -> list[tuple[str, str]] | None:
    """Extract ``tEXt``, ``zTXt``, and ``iTXt`` metadata chunks from PNG bytes.

    Verifies the PNG signature, chunk bounds, CRC-32 checksums, and ``IEND``
    termination. Returns ``None`` on any structural or decompression failure so
    the caller can fall back to printable-run scanning (fail closed).

    Args:
        raw: Raw file bytes.

    Returns:
        List of ``(chunk_type, decoded_text)`` tuples, or ``None`` on parse failure.
    """
    if not raw.startswith(PNG_SIGNATURE):
        return None
    offset = 8
    raw_len = len(raw)
    chunks: list[tuple[str, str]] = []
    saw_iend = False

    while offset < raw_len:
        if offset + 8 > raw_len:
            return None
        (length,) = struct.unpack(">I", raw[offset : offset + 4])
        type_bytes = raw[offset + 4 : offset + 8]
        data_start = offset + 8
        data_end = data_start + length
        if data_end + 4 > raw_len:
            return None
        data = raw[data_start:data_end]
        (stored_crc,) = struct.unpack(">I", raw[data_end : data_end + 4])
        computed_crc = zlib.crc32(type_bytes + data) & 0xFFFFFFFF
        if computed_crc != stored_crc:
            return None
        try:
            chunk_type = type_bytes.decode("ascii")
        except UnicodeDecodeError:
            return None

        if chunk_type == "tEXt":
            nul_idx = data.find(b"\x00")
            if nul_idx < 0:
                return None
            text = data[nul_idx + 1 :].decode("latin-1")
            chunks.append((chunk_type, text))
        elif chunk_type == "zTXt":
            nul_idx = data.find(b"\x00")
            if nul_idx < 0:
                return None
            rest = data[nul_idx + 1 :]
            if len(rest) < 1:
                return None
            try:
                decompressed = zlib.decompress(rest[1:])
            except zlib.error:
                return None
            chunks.append((chunk_type, decompressed.decode("latin-1")))
        elif chunk_type == "iTXt":
            nul_idx = data.find(b"\x00")
            if nul_idx < 0:
                return None
            rest = data[nul_idx + 1 :]
            if len(rest) < 2:
                return None
            comp_flag = rest[0]
            after_flag = rest[2:]
            lang_nul = after_flag.find(b"\x00")
            if lang_nul < 0:
                return None
            rest2 = after_flag[lang_nul + 1 :]
            trans_nul = rest2.find(b"\x00")
            if trans_nul < 0:
                return None
            text_bytes = rest2[trans_nul + 1 :]
            if comp_flag == 1:
                try:
                    text_bytes = zlib.decompress(text_bytes)
                except zlib.error:
                    return None
            chunks.append((chunk_type, text_bytes.decode("utf-8", errors="replace")))

        if chunk_type == "IEND":
            saw_iend = True
            break
        offset = data_end + 4

    if not saw_iend:
        return None
    return chunks


def extract_webp_text_chunks(raw: bytes) -> list[tuple[str, str]] | None:
    """Extract ``EXIF`` and ``XMP `` metadata chunks from RIFF/WebP bytes.

    Returns ``None`` on any structural or bounds failure so the caller can fall
    back to printable-run scanning (fail closed).

    Args:
        raw: Raw file bytes.

    Returns:
        List of ``(fourcc, decoded_text)`` tuples, or ``None`` on parse failure.
    """
    raw_len = len(raw)
    if raw_len < 12 or raw[0:4] != WEBP_RIFF or raw[8:12] != WEBP_TAG:
        return None
    (riff_size,) = struct.unpack("<I", raw[4:8])
    end = min(8 + riff_size, raw_len)
    offset = 12
    chunks: list[tuple[str, str]] = []

    while offset < end:
        if offset + 8 > end:
            return None
        fourcc = raw[offset : offset + 4].decode("latin-1")
        (size,) = struct.unpack("<I", raw[offset + 4 : offset + 8])
        data_start = offset + 8
        data_end = data_start + size
        if data_end > end:
            return None
        if fourcc in WEBP_TEXT_CHUNK_TYPES:
            chunks.append((fourcc, raw[data_start:data_end].decode("utf-8", errors="replace")))
        offset = data_end + (size % 2)

    return chunks


def extract_container_text(raw: bytes) -> tuple[list[tuple[str, str]], bool]:
    """Dispatch PNG or WebP metadata extraction with a boolean parse-success flag.

    Args:
        raw: Raw image file bytes.

    Returns:
        Tuple ``(chunks, parsed_ok)`` where ``parsed_ok`` is ``False`` on any
        parse failure or unrecognized container signature.
    """
    if raw.startswith(PNG_SIGNATURE):
        chunks = extract_png_text_chunks(raw)
        if chunks is None:
            return ([], False)
        return (chunks, True)
    if len(raw) >= 12 and raw[0:4] == WEBP_RIFF and raw[8:12] == WEBP_TAG:
        chunks = extract_webp_text_chunks(raw)
        if chunks is None:
            return ([], False)
        return (chunks, True)
    return ([], False)


def _encode_png_chunk(chunk_type: bytes, data: bytes) -> bytes:
    """Encode a single PNG chunk with length, type, data, and CRC-32."""
    crc = zlib.crc32(chunk_type + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + chunk_type + data + struct.pack(">I", crc)


def build_png_with_text_chunk(keyword: str, text: str) -> bytes:
    """Build a minimal valid 1x1 RGB PNG carrying a ``tEXt`` metadata chunk.

    Args:
        keyword: Latin-1 PNG ``tEXt`` keyword (e.g. ``"Comment"``).
        text: Latin-1 text payload stored in the ``tEXt`` chunk.

    Returns:
        Valid PNG bytes containing IHDR, tEXt, IDAT, and IEND chunks.
    """
    ihdr_data = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    text_data = keyword.encode("latin-1") + b"\x00" + text.encode("latin-1")
    idat_data = zlib.compress(b"\x00\x00\x00\x00")
    return (
        PNG_SIGNATURE
        + _encode_png_chunk(b"IHDR", ihdr_data)
        + _encode_png_chunk(b"tEXt", text_data)
        + _encode_png_chunk(b"IDAT", idat_data)
        + _encode_png_chunk(b"IEND", b"")
    )


def build_webp_with_xmp_chunk(text: str) -> bytes:
    """Build a minimal valid RIFF/WebP container carrying an ``XMP `` metadata chunk.

    Args:
        text: UTF-8 text payload stored in the ``XMP `` chunk.

    Returns:
        Valid RIFF/WebP bytes with even-byte chunk padding.
    """
    payload = text.encode("utf-8")
    pad = b"\x00" if len(payload) % 2 == 1 else b""
    body = WEBP_TAG + b"XMP " + struct.pack("<I", len(payload)) + payload + pad
    return WEBP_RIFF + struct.pack("<I", len(body)) + body
