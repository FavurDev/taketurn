"""Headless unit tests for harness.secret_scan (Phase 4 Sprint 3 Task 3, SOW:P4.10)."""

from __future__ import annotations

import ast
import importlib
import json
from pathlib import Path
from types import ModuleType

import pytest

import harness

_HARNESS_ROOT = Path(__file__).resolve().parents[2] / "harness"
_SCANNER_EXPORTS = {
    "DEFAULT_KNOWN_SECRET_ENV",
    "DEFAULT_ROOTS",
    "EXIT_CLEAN",
    "EXIT_CONTROL_MISSED",
    "EXIT_HIT",
    "ScanHit",
    "ScanReport",
    "mask_value",
    "scan_outputs",
}


def _secret_scan() -> ModuleType:
    """Import harness.secret_scan lazily so red-phase collection counts every test."""
    return importlib.import_module("harness.secret_scan")


def _make_ttic_token() -> str:
    """Return a deterministic 43-character token from [A-Za-z0-9_-]."""
    return ("Ab3_" * 10) + "xyz"


def _write_tree(base: Path, files: dict[str, str | bytes]) -> Path:
    """Materialize a fixture directory tree under base."""
    base.mkdir(parents=True, exist_ok=True)
    for rel_path, content in files.items():
        target = base / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
    return base


# ---------------------------------------------------------------------------
# Group A — detectors and masking (AC-5, AC-10)
# ---------------------------------------------------------------------------


def test_mask_value_hides_short_values_and_shapes_long_values() -> None:
    # Arrange
    mod = _secret_scan()
    short_val = "abcdefgh"
    long_val = "abcdefghijklmnop"
    # Act
    masked_short = mod.mask_value(short_val)
    masked_long = mod.mask_value(long_val)
    # Assert
    assert masked_short == "\u2026"
    assert masked_long == "abcd\u2026mnop"


def test_known_secret_detector_flags_seeded_secret_masked(tmp_path: Path) -> None:
    # Arrange
    mod = _secret_scan()
    secret = "SUPERSECRET-0123456789"
    tree = _write_tree(tmp_path / "tree", {"a.txt": f"value={secret}\n"})
    # Act
    report = mod.scan_outputs([tree], known_secrets=[secret])
    # Assert
    assert len(report.hits) == 1
    hit = report.hits[0]
    assert hit.detector == "known_secret"
    assert hit.masked == "SUPE\u20266789"
    assert hit.line == 1
    assert report.control_detected is True


def test_ttic_token_detector_flags_seeded_token_masked(tmp_path: Path) -> None:
    # Arrange
    mod = _secret_scan()
    token = _make_ttic_token()
    tree = _write_tree(tmp_path / "tree", {"t.txt": f"token={token}\n"})
    # Act
    report = mod.scan_outputs([tree], known_secrets=[])
    # Assert
    assert len(report.hits) == 1
    hit = report.hits[0]
    assert hit.detector == "ttic_token"
    assert hit.masked == mod.mask_value(token)
    assert token not in json.dumps(report.to_dict())


def test_ttic_token_detector_rejects_42_and_44_char_runs(tmp_path: Path) -> None:
    # Arrange
    mod = _secret_scan()
    run_42 = "A" * 42
    run_44 = "B" * 44
    tree = _write_tree(tmp_path / "tree", {"r.txt": f"x={run_42}\ny={run_44}\n"})
    # Act
    report = mod.scan_outputs([tree], known_secrets=[])
    # Assert
    ttic_hits = [hit for hit in report.hits if hit.detector == "ttic_token"]
    assert ttic_hits == []


def test_auth_header_detector_flags_bearer_header_masked(tmp_path: Path) -> None:
    # Arrange
    mod = _secret_scan()
    cred = "abcdefgh12345678"
    tree = _write_tree(tmp_path / "tree", {"h.txt": f"Authorization: Bearer {cred}\n"})
    # Act
    report = mod.scan_outputs([tree], known_secrets=[])
    # Assert
    auth_hits = [hit for hit in report.hits if hit.detector == "auth_header"]
    assert len(auth_hits) == 1
    assert auth_hits[0].masked == mod.mask_value(cred)


def test_mcp_session_id_detector_flags_adjacent_value_masked(tmp_path: Path) -> None:
    # Arrange
    mod = _secret_scan()
    sess_id = "sess-0123456789abcdef"
    line = f"Authorization: Bearer abcdefgh1234 MCP-Session-Id: {sess_id}\n"
    tree = _write_tree(tmp_path / "tree", {"s.txt": line})
    # Act
    report = mod.scan_outputs([tree], known_secrets=[])
    # Assert
    mcp_hits = [hit for hit in report.hits if hit.detector == "mcp_session_id"]
    assert len(mcp_hits) == 1
    assert mcp_hits[0].masked == mod.mask_value(sess_id)


def test_mcp_session_id_detector_ignores_bare_header(tmp_path: Path) -> None:
    # Arrange
    mod = _secret_scan()
    tree = _write_tree(
        tmp_path / "tree",
        {"b.txt": "MCP-Session-Id: sess-0123456789abcdef\n"},
    )
    # Act
    report = mod.scan_outputs([tree], known_secrets=[])
    # Assert
    mcp_hits = [hit for hit in report.hits if hit.detector == "mcp_session_id"]
    assert mcp_hits == []


def test_binary_png_like_file_with_token_in_printable_run_is_detected(
    tmp_path: Path,
) -> None:
    # Arrange
    mod = _secret_scan()
    token = _make_ttic_token()
    payload = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00" + b"token=" + token.encode("ascii") + b"\x00\xff"
    tree = _write_tree(tmp_path / "tree", {"img.png": payload})
    # Act
    report = mod.scan_outputs([tree], known_secrets=[])
    # Assert
    assert report.files_scanned == 1
    assert len(report.hits) == 1
    assert report.hits[0].detector == "ttic_token"
    assert report.hits[0].masked == mod.mask_value(token)


# ---------------------------------------------------------------------------
# Group B — exit codes and positive control (AC-1, AC-2, AC-3, AC-6)
# ---------------------------------------------------------------------------


def test_clean_tree_exits_0_with_control_detected_true(tmp_path: Path) -> None:
    # Arrange
    mod = _secret_scan()
    tree = _write_tree(tmp_path / "tree", {"clean.txt": "nothing secret here\n"})
    # Act
    report = mod.scan_outputs([tree], known_secrets=[])
    code = mod.exit_code_for(report)
    # Assert
    assert report.hits == ()
    assert report.control_detected is True
    assert report.files_scanned == 1
    assert code == 0


def test_seeded_ttic_token_tree_exits_1_and_reports_only_masked(tmp_path: Path) -> None:
    # Arrange
    mod = _secret_scan()
    token = _make_ttic_token()
    tree = _write_tree(tmp_path / "tree", {"t.txt": f"token={token}\n"})
    # Act
    report = mod.scan_outputs([tree], known_secrets=[])
    code = mod.exit_code_for(report)
    # Assert
    assert code == 1
    assert report.control_detected is True
    assert len(report.hits) == 1
    assert report.hits[0].masked == mod.mask_value(token)
    assert token not in json.dumps(report.to_dict())


def test_forced_missed_control_exits_3_and_is_not_reported_clean(tmp_path: Path) -> None:
    # Arrange
    mod = _secret_scan()
    tree = _write_tree(tmp_path / "tree", {"clean.txt": "nothing secret here\n"})
    # Act
    report = mod.scan_outputs([tree], known_secrets=[], control_token="short")
    code = mod.exit_code_for(report)
    # Assert
    assert report.control_detected is False
    assert code == 3


def test_missed_control_takes_precedence_over_hits(tmp_path: Path) -> None:
    # Arrange
    mod = _secret_scan()
    token = _make_ttic_token()
    tree = _write_tree(tmp_path / "tree", {"t.txt": f"token={token}\n"})
    # Act
    report = mod.scan_outputs([tree], known_secrets=[], control_token="short")
    code = mod.exit_code_for(report)
    # Assert
    assert code == 3


def test_cli_main_returns_0_on_clean_tree_and_writes_report_json(tmp_path: Path) -> None:
    # Arrange
    mod = _secret_scan()
    tree = _write_tree(tmp_path / "tree", {"clean.txt": "nothing secret here\n"})
    out = tmp_path / "report.json"
    # Act
    code = mod.main(["--root", str(tree), "--out", str(out)])
    data = json.loads(out.read_text(encoding="utf-8"))
    # Assert
    assert code == 0
    assert data["files_scanned"] == 1
    assert data["hits"] == []
    assert data["control_detected"] is True


def test_cli_main_returns_1_on_seeded_token_tree(tmp_path: Path) -> None:
    # Arrange
    mod = _secret_scan()
    token = _make_ttic_token()
    tree = _write_tree(tmp_path / "tree", {"t.txt": f"token={token}\n"})
    out = tmp_path / "report.json"
    # Act
    code = mod.main(["--root", str(tree), "--out", str(out)])
    data = json.loads(out.read_text(encoding="utf-8"))
    # Assert
    assert code == 1
    assert len(data["hits"]) == 1
    assert data["hits"][0]["masked"] == mod.mask_value(token)


def test_cli_main_returns_3_when_control_forced_missed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Arrange
    mod = _secret_scan()
    tree = _write_tree(tmp_path / "tree", {"clean.txt": "nothing secret here\n"})
    out = tmp_path / "report.json"
    # Act
    code = mod.main(["--root", str(tree), "--out", str(out)], control_token="short")
    captured = capsys.readouterr()
    data = json.loads(out.read_text(encoding="utf-8"))
    # Assert
    assert code == 3
    assert data["control_detected"] is False
    assert "clean" not in captured.out.lower()


# ---------------------------------------------------------------------------
# Group C — no raw secret in output (AC-4)
# ---------------------------------------------------------------------------


def test_no_raw_known_secret_in_stdout_stderr_or_json_report(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Arrange
    mod = _secret_scan()
    secret = "SUPERSECRET-0123456789"
    monkeypatch.setenv("TAKETURN_SCAN_SECRET", secret)
    tree = _write_tree(tmp_path / "tree", {"leak.txt": f"secret={secret}\n"})
    out = tmp_path / "report.json"
    # Act
    code = mod.main(["--root", str(tree), "--out", str(out)])
    captured = capsys.readouterr()
    report_text = out.read_text(encoding="utf-8")
    # Assert
    assert code == 1
    assert secret not in captured.out
    assert secret not in captured.err
    assert secret not in report_text


def test_no_raw_known_secret_in_output_on_clean_tree(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Arrange
    mod = _secret_scan()
    secret = "SUPERSECRET-0123456789"
    monkeypatch.setenv("TAKETURN_SCAN_SECRET", secret)
    tree = _write_tree(tmp_path / "tree", {"clean.txt": "nothing secret here\n"})
    out = tmp_path / "report.json"
    # Act
    code = mod.main(["--root", str(tree), "--out", str(out)])
    captured = capsys.readouterr()
    report_text = out.read_text(encoding="utf-8")
    # Assert
    assert code == 0
    assert secret not in captured.out
    assert secret not in captured.err
    assert secret not in report_text


def test_no_raw_ttic_token_in_report_json_or_summary_line(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # Arrange
    mod = _secret_scan()
    token = _make_ttic_token()
    tree = _write_tree(tmp_path / "tree", {"t.txt": f"token={token}\n"})
    out = tmp_path / "report.json"
    # Act
    code = mod.main(["--root", str(tree), "--out", str(out)])
    captured = capsys.readouterr()
    report_text = out.read_text(encoding="utf-8")
    # Assert
    assert code == 1
    assert token not in report_text
    assert token not in captured.out
    assert token not in captured.err


# ---------------------------------------------------------------------------
# Group D — CLI roots and defaults (AC-7)
# ---------------------------------------------------------------------------


def test_repeated_root_scans_both_roots(tmp_path: Path) -> None:
    # Arrange
    mod = _secret_scan()
    token = _make_ttic_token()
    root_a = _write_tree(tmp_path / "root_a", {"a.txt": f"token={token}\n"})
    root_b = _write_tree(tmp_path / "root_b", {"b.txt": "clean line\n"})
    # Act
    report = mod.scan_outputs([root_a, root_b], known_secrets=[])
    # Assert
    assert report.files_scanned == 2
    assert len(report.hits) == 1
    assert report.hits[0].path.endswith("a.txt")


def test_phase4_scans_default_roots(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    mod = _secret_scan()
    token = _make_ttic_token()
    monkeypatch.chdir(tmp_path)
    _write_tree(
        tmp_path,
        {
            ".taketurn/runs/r.txt": f"token={token}\n",
            ".taketurn/harness-records/h.json": '{"ok": true}\n',
            "docs/img/i.txt": "clean image note\n",
        },
    )
    out = tmp_path / "report.json"
    # Act
    code = mod.main(["--phase4", "--out", str(out)])
    data = json.loads(out.read_text(encoding="utf-8"))
    # Assert
    assert code == 1
    assert data["files_scanned"] == 3
    assert len(data["hits"]) == 1
    assert data["hits"][0]["path"].endswith("r.txt")


def test_missing_root_is_skipped_without_error(tmp_path: Path) -> None:
    # Arrange
    mod = _secret_scan()
    tree = _write_tree(tmp_path / "tree", {"clean.txt": "clean\n"})
    missing = tmp_path / "does-not-exist"
    # Act
    report = mod.scan_outputs([missing, tree], known_secrets=[])
    # Assert
    assert report.files_scanned == 1
    assert report.control_detected is True


# ---------------------------------------------------------------------------
# Group E — module hygiene and exports (AC-9)
# ---------------------------------------------------------------------------


def test_secret_scan_module_does_not_import_spikes_or_taketurn() -> None:
    # Arrange
    target = _HARNESS_ROOT / "secret_scan.py"
    source = target.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(target))
    # Act
    imported_modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_modules.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported_modules.append(node.module)
    forbidden = [
        name
        for name in imported_modules
        if name in {"spikes", "taketurn"} or name.startswith(("spikes.", "taketurn."))
    ]
    # Assert
    assert forbidden == []


def test_harness_package_exports_scanner_names() -> None:
    # Arrange
    exported = set(harness.__all__)
    # Act / Assert
    assert _SCANNER_EXPORTS.issubset(exported)
    for name in harness.__all__:
        assert hasattr(harness, name), f"harness.__all__ lists missing attribute {name}"


# ---------------------------------------------------------------------------
# Group F — edge cases
# ---------------------------------------------------------------------------


def test_empty_known_secret_and_empty_env_var_produce_no_known_secret_hits(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    mod = _secret_scan()
    monkeypatch.setenv("TAKETURN_SCAN_SECRET", "")
    tree = _write_tree(tmp_path / "tree", {"clean.txt": "nothing secret here\n"})
    out = tmp_path / "report.json"
    # Act
    report = mod.scan_outputs([tree], known_secrets=[""])
    code = mod.main(["--root", str(tree), "--out", str(out)])
    # Assert
    assert report.hits == ()
    assert code == 0


def test_duplicate_detector_hit_on_same_line_collapses_to_one(tmp_path: Path) -> None:
    # Arrange
    mod = _secret_scan()
    token = _make_ttic_token()
    tree = _write_tree(tmp_path / "tree", {"dup.txt": f"a={token} b={token}\n"})
    # Act
    report = mod.scan_outputs([tree], known_secrets=[])
    # Assert
    ttic_hits = [hit for hit in report.hits if hit.detector == "ttic_token"]
    assert len(ttic_hits) == 1


def test_binary_file_without_printable_run_yields_zero_hits_and_is_counted(
    tmp_path: Path,
) -> None:
    # Arrange
    mod = _secret_scan()
    tree = _write_tree(
        tmp_path / "tree",
        {"opaque.bin": b"\x00\x01\x02\x03abc\x00\xff\xfe\xfd"},
    )
    # Act
    report = mod.scan_outputs([tree], known_secrets=[])
    # Assert
    assert report.files_scanned == 1
    assert report.hits == ()


def test_cli_main_without_phase4_or_root_exits_2() -> None:
    # Arrange
    mod = _secret_scan()
    # Act / Assert
    with pytest.raises(SystemExit) as excinfo:
        mod.main([])
    assert excinfo.value.code == 2
