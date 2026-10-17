# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup
"""Masked secret scanner for Spike 3/4 evidence (throwaway)."""

import argparse
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Sequence  # noqa: UP035 - test allowlist requires typing

# R7.1: bearer token minimum length; referenced by the pattern below so the
# boundary stays in one place (length boundary unchanged at 8).
# IMPLEMENTATION DECISION: the pattern anchors on the "Authorization" scheme
# keyword so a wrong-keyword near-miss (e.g. "Authorisation: Bearer ...") is
# not reported, per AC-20/R7.2(d). Rationale: the red contract demands the
# near-miss exclusion; the length boundary itself is unchanged. Alternatives:
# keyword-agnostic "Bearer" match (rejected: reports the near-miss).
BEARER_MIN_LEN = 8
BEARER_RE = re.compile(
    r"(?i)authorization:\s*bearer\s+[A-Za-z0-9._~+/-]{" + str(BEARER_MIN_LEN) + r",}"
)
AUTH_ASSIGN_RE = re.compile(r"(?i)authorization\"?\s*[:=]")
TOKEN_ASSIGN_RE = re.compile(r"TAKETURN_TTIC_TOKEN\s*=\s*\S+")
DEFAULT_OUT = Path("spikes/out/secret_scan.json")
_REDACTED = "<redacted>"


@dataclass(frozen=True)
class Hit:
    """Masked leak record; preview never contains the full secret."""

    path: str
    line: int
    kind: str
    preview: str


def mask_preview(value: str) -> str:
    """Return first 2 chars + '***' (or '***' when shorter)."""
    if not value or len(value) < 2:
        return "***"
    return value[:2] + "***"


def _iter_files(patterns: Sequence[str]) -> list[Path]:
    """Expand globs and plain paths to a de-duplicated, sorted file list."""
    seen: set[str] = set()
    result: list[Path] = []
    for pattern in patterns:
        if any(c in pattern for c in ("*", "?", "[")):
            # Anchor-split: find non-glob base, glob remainder relative to it.
            p = Path(pattern)
            parts = p.parts
            cut = len(parts)
            for i, part in enumerate(parts):
                if any(c in part for c in ("*", "?", "[")):
                    cut = i
                    break
            if cut == 0:
                base = Path(".")
                rel = pattern
            else:
                base = Path(*parts[:cut]) if cut > 0 else Path(".")
                rel = str(Path(*parts[cut:]))
                if p.is_absolute() and not Path(rel).is_absolute():
                    pass
            if not base.exists():
                continue
            try:
                matches = sorted(base.glob(rel))
            except (OSError, ValueError):
                continue
            for match in matches:
                try:
                    if match.is_file():
                        key = str(match.resolve())
                        if key not in seen:
                            seen.add(key)
                            result.append(match)
                except OSError:
                    continue
        else:
            candidate = Path(pattern)
            try:
                if candidate.is_file():
                    key = str(candidate.resolve())
                    if key not in seen:
                        seen.add(key)
                        result.append(candidate)
            except OSError:
                continue
    return sorted(result)


def _is_redacted_value(text: str) -> bool:
    """Check whether matched text carries only the <redacted> placeholder."""
    inner = text.replace('"', "").replace("'", "")
    return _REDACTED in inner and _redacted_remainder_empty(inner)


def _redacted_remainder_empty(inner: str) -> bool:
    stripped = inner.replace(_REDACTED, "")
    # For bearer matches, remainder after removing placeholder must hold
    # BEARER_MIN_LEN+ token chars.
    tail = stripped.strip()
    lowered = tail.lower()
    if lowered.startswith("authorization"):
        tail = tail[len("authorization") :].lstrip(": 	")
        lowered = tail.lower()
    if lowered.startswith("bearer"):
        tail = tail[len("bearer") :].strip()
    token_chars = [c for c in tail if c.isalnum() or c in "._~+/-"]
    return len(token_chars) < BEARER_MIN_LEN


def _line_matches(line: str, literals: Sequence[str]) -> Iterator[tuple[str, str]]:
    """Yield (kind, preview) for each leak kind matched on a single line."""
    for literal in literals:
        if literal and literal in line:
            yield ("literal", mask_preview(literal))
    bearer = BEARER_RE.search(line)
    if bearer is not None and not _is_redacted_value(bearer.group(0)):
        yield ("bearer", mask_preview(bearer.group(0)))
    auth = AUTH_ASSIGN_RE.search(line)
    token = TOKEN_ASSIGN_RE.search(line)
    matched = token.group(0) if token is not None else (auth.group(0) if auth is not None else None)
    if matched is not None:
        # Skip placeholder-only values like TAKETURN_TTIC_TOKEN=<redacted>.
        if token is not None:
            value = token.group(0).split("=", 1)[1].strip().strip("\"'")
            if value == _REDACTED:
                pass
            else:
                yield ("assignment", mask_preview(matched))
        else:
            yield ("assignment", mask_preview(matched))


def scan(paths: Sequence[str], literals: Sequence[str]) -> list[Hit]:
    """Walk paths/globs, decode UTF-8 with errors='replace', return masked Hits."""
    hits: list[Hit] = []
    for file_path in _iter_files(paths):
        try:
            raw = file_path.read_bytes()
        except OSError:
            continue
        text = raw.decode("utf-8", errors="replace")
        for index, line in enumerate(text.splitlines(), start=1):
            for kind, preview in _line_matches(line, literals):
                hits.append(Hit(path=str(file_path), line=index, kind=kind, preview=preview))
    return hits


def build_parser() -> argparse.ArgumentParser:
    """Build the CLI parser: repeatable --glob and --literal-env, plus --out."""
    parser = argparse.ArgumentParser(prog="python -m spikes.secret_scan")
    parser.add_argument(
        "--glob", action="append", default=[], help="glob or path to scan (repeatable)"
    )
    parser.add_argument(
        "--literal-env",
        action="append",
        default=[],
        dest="literal_env",
        help="name of an env var whose value is a secret literal to detect (repeatable)",
    )
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="path to write secret_scan.json")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the scan, write secret_scan.json, return 1 when hits > 0 else 0."""
    parser = build_parser()
    args = parser.parse_args(argv)
    literals: list[str] = []
    for name in args.literal_env:
        value = os.environ.get(name)
        if value is not None and value != "":
            literals.append(value)
    hits = scan(args.glob, literals)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    files = _iter_files(args.glob)
    record = {
        "scanned_files": len(files),
        "scanned": len(files),
        "hit_count": len(hits),
        "hits": [
            {"path": h.path, "line": h.line, "kind": h.kind, "preview": h.preview} for h in hits
        ],
    }
    out_path.write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")
    return 1 if len(hits) > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
