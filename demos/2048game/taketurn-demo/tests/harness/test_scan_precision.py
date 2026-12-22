"""Headless TDD red-phase unit and integration tests for harness.scan_precision (PR-1..PR-6)."""

from __future__ import annotations

import ast
import hashlib
import importlib
import json
from pathlib import Path
from types import ModuleType

import pytest

from tests.harness.fixtures.scan_precision_fixture import (
    PNG_TEXT_CHUNK_TOKEN,
    build_png_text_chunk,
    build_png_without_text_chunks,
    build_webp_xmp_chunk,
)

_HARNESS_ROOT = Path(__file__).resolve().parents[2] / "harness"
_ELLIPSIS = "\u2026"


def _scan_precision() -> ModuleType:
    """Import harness.scan_precision lazily so red-phase collection counts every test."""
    return importlib.import_module("harness.scan_precision")


def _secret_scan() -> ModuleType:
    """Import harness.secret_scan lazily so red-phase collection counts every test."""
    return importlib.import_module("harness.secret_scan")


def _write_tree(base: Path, files: dict[str, str | bytes]) -> Path:
    """Materialize a fixture directory tree under *base*."""
    base.mkdir(parents=True, exist_ok=True)
    for rel_path, content in files.items():
        target = base / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
    return base


def _sha256_hex(value: str) -> str:
    """Return the lowercase hex SHA-256 digest of *value* encoded as UTF-8."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _make_synthetic_token() -> str:
    """Build a 43-character URL-safe token by concatenation so this file never self-hits."""
    return ("Ab3_" * 10) + "xyz"


# ---------------------------------------------------------------------------
# Pure classify tests — one suppression + one negative per rule (AC-1)
# ---------------------------------------------------------------------------


def test_pr1_identifier_shaped_candidate_is_suppressed_as_pr1() -> None:
    """PR-1 suppresses a 43-char lowercase identifier-shaped TTIC candidate."""
    # Arrange
    sp = _scan_precision()
    raw = ("a" * 21) + "_" + ("a" * 21)
    candidate = sp.Candidate(
        path="docs/x.md",
        line_no=1,
        detector="ttic_token",
        raw=raw,
        line_text=raw,
        file_kind="text",
    )

    # Act
    decision = sp.classify(candidate)

    # Assert
    assert decision is not None
    assert decision.rule_id == "PR-1"


def test_pr1_real_shaped_token_outside_identifier_shape_is_reported() -> None:
    """PR-1 does not suppress uppercase or underscore-free 43-char TTIC tokens."""
    # Arrange
    sp = _scan_precision()
    raw_upper = "A" * 43
    raw_no_underscore = "a" * 43
    cand_upper = sp.Candidate(
        path="docs/x.md",
        line_no=1,
        detector="ttic_token",
        raw=raw_upper,
        line_text=raw_upper,
        file_kind="text",
    )
    cand_no_underscore = sp.Candidate(
        path="docs/x.md",
        line_no=1,
        detector="ttic_token",
        raw=raw_no_underscore,
        line_text=raw_no_underscore,
        file_kind="text",
    )

    # Act
    decision_upper = sp.classify(cand_upper)
    decision_no_underscore = sp.classify(cand_no_underscore)

    # Assert
    assert decision_upper is None
    assert decision_no_underscore is None


def test_pr2_placeholder_in_markdown_is_suppressed_as_pr2() -> None:
    """PR-2 suppresses documentation placeholders in Markdown files."""
    # Arrange
    sp = _scan_precision()
    placeholders = (
        "<your-token>",
        "${TOKEN}",
        "$env:MY_TOKEN",
        "%MY_TOKEN%",
        "xxxxxxxx",
        "REDACTED",
        f"abcd{_ELLIPSIS}mnop",
    )

    # Act
    decisions = [
        sp.classify(
            sp.Candidate(
                path="docs/guide.md",
                line_no=1,
                detector="auth_header",
                raw=raw,
                line_text=raw,
                file_kind="markdown",
            )
        )
        for raw in placeholders
    ]

    # Assert
    assert all(d is not None and d.rule_id == "PR-2" for d in decisions)


def test_pr2_placeholder_in_python_file_is_reported() -> None:
    """PR-2 does not suppress a placeholder string inside a Python source file."""
    # Arrange
    sp = _scan_precision()
    candidate = sp.Candidate(
        path="src/app.py",
        line_no=1,
        detector="auth_header",
        raw="<your-token>",
        line_text='TOKEN = "<your-token>"',
        file_kind="other",
    )

    # Act
    decision = sp.classify(candidate)

    # Assert
    assert decision is None


def test_pr3_masked_value_in_scanner_report_json_is_suppressed_as_pr3() -> None:
    """PR-3 suppresses masked report values inside scanner report JSON files."""
    # Arrange
    sp = _scan_precision()
    raw = f"abcd{_ELLIPSIS}mnop"
    candidate = sp.Candidate(
        path="docs/evidence/phase-5-sprint-1/secret-scan-report.json",
        line_no=10,
        detector="ttic_token",
        raw=raw,
        line_text=f'"masked": "{raw}"',
        file_kind="json_report",
    )

    # Act
    decision = sp.classify(candidate)

    # Assert
    assert decision is not None
    assert decision.rule_id == "PR-3"


def test_pr3_masked_value_in_non_report_json_is_reported() -> None:
    """PR-3 does not suppress a masked value inside an ordinary JSON file."""
    # Arrange
    sp = _scan_precision()
    raw = f"abcd{_ELLIPSIS}mnop"
    candidate = sp.Candidate(
        path="data.json",
        line_no=2,
        detector="ttic_token",
        raw=raw,
        line_text=f'"value": "{raw}"',
        file_kind="json",
    )

    # Act
    decision = sp.classify(candidate)

    # Assert
    assert decision is None


def test_pr4_lockfile_hash_entry_is_suppressed_as_pr4() -> None:
    """PR-4 suppresses integrity digest entries in lockfiles."""
    # Arrange
    sp = _scan_precision()
    raw = "sha256:" + ("a" * 64)
    line_text = '{file = "x.whl", hash = "' + raw + '"}'
    candidate = sp.Candidate(
        path="poetry.lock",
        line_no=42,
        detector="ttic_token",
        raw=raw,
        line_text=line_text,
        file_kind="lockfile",
    )

    # Act
    decision = sp.classify(candidate)

    # Assert
    assert decision is not None
    assert decision.rule_id == "PR-4"


def test_pr4_token_outside_lockfile_hash_entry_is_reported() -> None:
    """PR-4 does not suppress tokens outside a lockfile hash/files line or outside lockfiles."""
    # Arrange
    sp = _scan_precision()
    raw = "sha256:" + ("a" * 64)
    non_hash_line = 'name = "' + raw + '"'
    cand_non_hash_lock = sp.Candidate(
        path="poetry.lock",
        line_no=5,
        detector="ttic_token",
        raw=raw,
        line_text=non_hash_line,
        file_kind="lockfile",
    )
    cand_other_file = sp.Candidate(
        path="src/config.py",
        line_no=5,
        detector="ttic_token",
        raw=raw,
        line_text=non_hash_line,
        file_kind="other",
    )

    # Act
    decision_lock = sp.classify(cand_non_hash_lock)
    decision_other = sp.classify(cand_other_file)

    # Assert
    assert decision_lock is None
    assert decision_other is None


def test_pr5_baseline_entry_matching_path_detector_and_sha_is_suppressed_as_pr5() -> None:
    """PR-5 suppresses a candidate when path, detector, and sha256 all match a baseline entry."""
    # Arrange
    sp = _scan_precision()
    raw = _make_synthetic_token()
    entry = sp.BaselineEntry(
        path="docs/x.txt",
        detector="ttic_token",
        value_sha256=_sha256_hex(raw),
        rule="PR-5",
        justification="reviewed",
        reviewed_in="phase-7-sprint-2",
    )
    candidate = sp.Candidate(
        path="docs/x.txt",
        line_no=1,
        detector="ttic_token",
        raw=raw,
        line_text=raw,
        file_kind="text",
    )

    # Act
    decision = sp.classify(candidate, baseline=(entry,))

    # Assert
    assert decision is not None
    assert decision.rule_id == "PR-5"


def test_pr5_baseline_entry_with_mismatched_path_or_detector_or_sha_is_reported() -> None:
    """PR-5 does not suppress when any of path, detector, or value_sha256 differs."""
    # Arrange
    sp = _scan_precision()
    raw = _make_synthetic_token()
    digest = _sha256_hex(raw)
    candidate = sp.Candidate(
        path="docs/x.txt",
        line_no=1,
        detector="ttic_token",
        raw=raw,
        line_text=raw,
        file_kind="text",
    )
    mismatched_entries = (
        sp.BaselineEntry(
            path="docs/other.txt",
            detector="ttic_token",
            value_sha256=digest,
            rule="PR-5",
            justification="reviewed",
            reviewed_in="phase-7-sprint-2",
        ),
        sp.BaselineEntry(
            path="docs/x.txt",
            detector="auth_header",
            value_sha256=digest,
            rule="PR-5",
            justification="reviewed",
            reviewed_in="phase-7-sprint-2",
        ),
        sp.BaselineEntry(
            path="docs/x.txt",
            detector="ttic_token",
            value_sha256="0" * 64,
            rule="PR-5",
            justification="reviewed",
            reviewed_in="phase-7-sprint-2",
        ),
    )

    # Act
    decisions = [sp.classify(candidate, baseline=(entry,)) for entry in mismatched_entries]

    # Assert
    assert all(decision is None for decision in decisions)


def test_pr6_printable_run_from_parsed_image_container_is_suppressed_as_pr6() -> None:
    """PR-6 suppresses printable runs originating from parsed PNG/WebP pixel data."""
    # Arrange
    sp = _scan_precision()
    token = _make_synthetic_token()
    candidate = sp.Candidate(
        path="img.png",
        line_no=1,
        detector="ttic_token",
        raw=token,
        line_text=token,
        file_kind="png",
        origin="printable_run",
    )

    # Act
    decision = sp.classify(candidate)

    # Assert
    assert decision is not None
    assert decision.rule_id == "PR-6"


def test_pr6_token_in_png_text_chunk_or_fallback_run_is_reported() -> None:
    """PR-6 does not suppress tokens from PNG metadata chunks or parse-failure fallbacks."""
    # Arrange
    sp = _scan_precision()
    token = _make_synthetic_token()
    cand_chunk = sp.Candidate(
        path="img.png",
        line_no=1,
        detector="ttic_token",
        raw=token,
        line_text=token,
        file_kind="png",
        origin="container_chunk",
        chunk_kind="tEXt",
    )
    cand_fallback = sp.Candidate(
        path="img.png",
        line_no=1,
        detector="ttic_token",
        raw=token,
        line_text=token,
        file_kind="png",
        origin="fallback_printable_run",
    )

    # Act
    decision_chunk = sp.classify(cand_chunk)
    decision_fallback = sp.classify(cand_fallback)

    # Assert
    assert decision_chunk is None
    assert decision_fallback is None


# ---------------------------------------------------------------------------
# Container parser and control tests (AC-4)
# ---------------------------------------------------------------------------


def test_png_text_chunk_token_is_reported_by_precision_scan(tmp_path: Path) -> None:
    """Precision scan reports a real-shaped token inside a PNG tEXt chunk and detects control."""
    # Arrange
    mod = _secret_scan()
    token = PNG_TEXT_CHUNK_TOKEN
    tree = _write_tree(tmp_path / "tree", {"img.png": build_png_text_chunk(token)})

    # Act
    report = mod.scan_outputs([tree], known_secrets=[], precision=True)
    code = mod.exit_code_for(report)

    # Assert
    assert len(report.hits) == 1
    assert report.hits[0].detector == "ttic_token"
    assert report.hits[0].masked == mod.mask_value(token)
    assert report.controls["png_text_chunk"] is True
    assert report.control_detected is True
    assert code == 1


def test_valid_png_without_text_chunks_yields_no_hits_in_precision_mode(tmp_path: Path) -> None:
    """A valid PNG with no text metadata chunks yields zero hits in precision mode."""
    # Arrange
    mod = _secret_scan()
    tree = _write_tree(tmp_path / "tree", {"img.png": build_png_without_text_chunks()})

    # Act
    report = mod.scan_outputs([tree], known_secrets=[], precision=True)
    code = mod.exit_code_for(report)

    # Assert
    assert report.hits == ()
    assert report.control_detected is True
    assert code == 0


def test_png_parse_failure_falls_back_to_printable_run_and_reports(tmp_path: Path) -> None:
    """Malformed PNG falls back to printable-run extraction and reports tokens (fail closed)."""
    # Arrange
    mod = _secret_scan()
    token = _make_synthetic_token()
    payload = (
        b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00" + b"token=" + token.encode("ascii") + b"\x00\xff"
    )
    tree = _write_tree(tmp_path / "tree", {"img.png": payload})

    # Act
    report = mod.scan_outputs([tree], known_secrets=[], precision=True)

    # Assert
    assert len(report.hits) == 1
    assert report.hits[0].detector == "ttic_token"


def test_webp_xmp_chunk_token_is_reported_in_precision_mode(tmp_path: Path) -> None:
    """Precision scan reports a real-shaped token inside a WebP XMP metadata chunk."""
    # Arrange
    mod = _secret_scan()
    token = PNG_TEXT_CHUNK_TOKEN
    tree = _write_tree(tmp_path / "tree", {"img.webp": build_webp_xmp_chunk(token)})

    # Act
    report = mod.scan_outputs([tree], known_secrets=[], precision=True)

    # Assert
    assert len(report.hits) == 1
    assert report.hits[0].detector == "ttic_token"
    assert report.hits[0].masked == mod.mask_value(token)


def test_run_png_text_chunk_control_detects_control_token() -> None:
    """The png_text_chunk positive control detects CONTROL_TOKEN in a PNG tEXt chunk."""
    # Arrange
    mod = _secret_scan()

    # Act
    result = mod.run_png_text_chunk_control(mod.CONTROL_TOKEN, ())

    # Assert
    assert result is True


# ---------------------------------------------------------------------------
# Scanner wiring and default-profile preservation tests (AC-1, AC-2)
# ---------------------------------------------------------------------------


def test_precision_scan_suppresses_benign_hits_with_rule_ids_and_masked_values(
    tmp_path: Path,
) -> None:
    """Precision scan suppresses benign hits, recording rule IDs and masked values, exit 0."""
    # Arrange
    mod = _secret_scan()
    header_prefix = "Authorization: " + "Bearer "
    ident_token = ("a" * 21) + "_" + ("a" * 21)
    tree = _write_tree(
        tmp_path / "tree",
        {
            "notes.md": header_prefix + "<your-token>\n",
            "src.py": "token=" + ident_token + "\n",
        },
    )

    # Act
    report = mod.scan_outputs([tree], known_secrets=[], precision=True)
    code = mod.exit_code_for(report)

    # Assert
    assert report.hits == ()
    rules = {item.rule for item in report.suppressed}
    assert "PR-2" in rules
    assert "PR-1" in rules
    masked_by_rule = {item.rule: item.masked for item in report.suppressed}
    assert masked_by_rule["PR-2"] == mod.mask_value("<your-token>")
    assert masked_by_rule["PR-1"] == mod.mask_value(ident_token)
    assert code == 0


def test_default_profile_still_reports_benign_placeholder_hits(tmp_path: Path) -> None:
    """Default profile (precision=False) preserves existing hit reporting and 2-control keys."""
    # Arrange
    mod = _secret_scan()
    header_prefix = "Authorization: " + "Bearer "
    tree = _write_tree(
        tmp_path / "tree",
        {
            "notes.md": header_prefix + "<your-token>\n" + header_prefix + "${TOKEN}\n",
        },
    )

    # Act
    report = mod.scan_outputs([tree], known_secrets=[])

    # Assert
    assert len(report.hits) == 2
    assert report.suppressed == ()
    assert set(report.to_dict()["controls"]) == {"ttic_token", "mcp_bearer"}


def test_load_baseline_refuses_control_fingerprint(tmp_path: Path) -> None:
    """load_baseline raises ValueError('baseline_contains_control') on a control digest."""
    # Arrange
    sp = _scan_precision()
    mod = _secret_scan()
    baseline_path = tmp_path / "baseline.json"
    payload = {
        "schema": "taketurn-demo/scan-baseline/1",
        "entries": [
            {
                "path": "docs/example.txt",
                "detector": "ttic_token",
                "value_sha256": _sha256_hex(mod.CONTROL_TOKEN),
                "rule": "PR-5",
                "justification": "attempt to baseline control",
                "reviewed_in": "phase-7-sprint-2",
            }
        ],
    }
    baseline_path.write_text(json.dumps(payload), encoding="utf-8")

    # Act / Assert
    with pytest.raises(ValueError, match="baseline_contains_control"):
        sp.load_baseline(baseline_path, control_values=(mod.CONTROL_TOKEN, mod.CONTROL_BEARER))


def test_load_baseline_refuses_schema_invalid_files(tmp_path: Path) -> None:
    """load_baseline raises ValueError('baseline_schema') for structural or schema defects."""
    # Arrange
    sp = _scan_precision()
    valid_entry = {
        "path": "docs/x.txt",
        "detector": "ttic_token",
        "value_sha256": "a" * 64,
        "rule": "PR-5",
        "justification": "reviewed",
        "reviewed_in": "phase-7-sprint-2",
    }
    invalid_payloads: list[str] = [
        json.dumps({"schema": "wrong/schema/1", "entries": []}),
        json.dumps({"schema": "taketurn-demo/scan-baseline/1"}),
        json.dumps(
            {
                "schema": "taketurn-demo/scan-baseline/1",
                "entries": [{k: v for k, v in valid_entry.items() if k != "justification"}],
            }
        ),
        json.dumps(
            {
                "schema": "taketurn-demo/scan-baseline/1",
                "entries": [{**valid_entry, "value_sha256": "not-64-hex"}],
            }
        ),
        json.dumps(
            {
                "schema": "taketurn-demo/scan-baseline/1",
                "entries": [{**valid_entry, "rule": "PR-1"}],
            }
        ),
        "{not valid json",
    ]

    # Act / Assert
    for idx, text in enumerate(invalid_payloads):
        bad_path = tmp_path / f"bad_{idx}.json"
        bad_path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError, match="baseline_schema"):
            sp.load_baseline(bad_path, control_values=())

    missing_path = tmp_path / "does_not_exist.json"
    with pytest.raises(ValueError, match="baseline_schema"):
        sp.load_baseline(missing_path, control_values=())


def test_load_baseline_accepts_valid_empty_and_populated_files(tmp_path: Path) -> None:
    """load_baseline accepts valid empty and populated schema v1 baseline files."""
    # Arrange
    sp = _scan_precision()
    empty_path = tmp_path / "empty.json"
    empty_path.write_text(
        json.dumps({"schema": "taketurn-demo/scan-baseline/1", "entries": []}),
        encoding="utf-8",
    )
    populated_path = tmp_path / "populated.json"
    populated_path.write_text(
        json.dumps(
            {
                "schema": "taketurn-demo/scan-baseline/1",
                "entries": [
                    {
                        "path": "docs/x.txt",
                        "detector": "ttic_token",
                        "value_sha256": "b" * 64,
                        "rule": "PR-5",
                        "justification": "reviewed benign fixture",
                        "reviewed_in": "phase-7-sprint-2",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    # Act
    empty_entries = sp.load_baseline(empty_path, control_values=())
    populated_entries = sp.load_baseline(populated_path, control_values=())

    # Assert
    assert empty_entries == ()
    assert len(populated_entries) == 1
    assert populated_entries[0].path == "docs/x.txt"
    assert populated_entries[0].rule == "PR-5"


def test_scanner_exits_3_when_baseline_contains_control_fingerprint(tmp_path: Path) -> None:
    """CLI main exits 3 and writes baseline_ok=false when baseline contains a control digest."""
    # Arrange
    mod = _secret_scan()
    tree = _write_tree(tmp_path / "tree", {"clean.txt": "nothing secret here\n"})
    bad = tmp_path / "bad_baseline.json"
    bad.write_text(
        json.dumps(
            {
                "schema": "taketurn-demo/scan-baseline/1",
                "entries": [
                    {
                        "path": "docs/x.txt",
                        "detector": "ttic_token",
                        "value_sha256": _sha256_hex(mod.CONTROL_TOKEN),
                        "rule": "PR-5",
                        "justification": "control fingerprint",
                        "reviewed_in": "phase-7-sprint-2",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "report.json"

    # Act
    code = mod.main(["--root", str(tree), "--precision", "--baseline", str(bad), "--out", str(out)])
    data = json.loads(out.read_text(encoding="utf-8"))

    # Assert
    assert code == 3
    assert data["baseline_ok"] is False


def test_scan_outputs_marks_baseline_ok_false_and_exit_code_3(tmp_path: Path) -> None:
    """scan_outputs sets baseline_ok=False and exit_code_for returns 3 on invalid baseline."""
    # Arrange
    mod = _secret_scan()
    tree = _write_tree(tmp_path / "tree", {"clean.txt": "nothing secret here\n"})
    bad = tmp_path / "missing_baseline.json"

    # Act
    report = mod.scan_outputs([tree], known_secrets=[], precision=True, baseline_path=bad)
    code = mod.exit_code_for(report)

    # Assert
    assert report.baseline_ok is False
    assert code == 3


# ---------------------------------------------------------------------------
# Hygiene tests (AC-1)
# ---------------------------------------------------------------------------


def test_scan_precision_module_has_no_module_level_mutable_containers() -> None:
    """harness/scan_precision.py holds no module-level list, dict, or set containers."""
    # Arrange
    source = (_HARNESS_ROOT / "scan_precision.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    mutable_node_types = (ast.List, ast.Dict, ast.Set, ast.ListComp, ast.DictComp, ast.SetComp)
    mutable_call_names = {"list", "dict", "set"}

    # Act
    violations: list[int] = []
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign):
            value_node: ast.expr | None = stmt.value
        elif isinstance(stmt, ast.AnnAssign):
            value_node = stmt.value
        else:
            continue
        if value_node is None:
            continue
        for node in ast.walk(value_node):
            is_mutable_call = (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id in mutable_call_names
            )
            if isinstance(node, mutable_node_types) or is_mutable_call:
                violations.append(stmt.lineno)

    # Assert
    assert violations == []


def test_scan_precision_module_imports_only_stdlib() -> None:
    """harness/scan_precision.py imports only stdlib modules (no project-local imports)."""
    # Arrange
    source = (_HARNESS_ROOT / "scan_precision.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    forbidden_prefixes = ("harness", "taketurn", "spikes", "scripts")

    # Act
    imported_roots: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_roots.append(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_roots.append(node.module.split(".")[0])

    # Assert
    forbidden = [name for name in imported_roots if name in forbidden_prefixes]
    assert forbidden == []
