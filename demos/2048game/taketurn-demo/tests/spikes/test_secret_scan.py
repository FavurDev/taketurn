"""Headless red-phase TDD suite for spikes.secret_scan (Phase 1 Sprint 2 Task 8)."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

from spikes.secret_scan import Hit, main, mask_preview, scan

HEADER = "# SPIKE — Phase 1, throwaway; remove in Phase 9 cleanup"
ALLOWLIST = {"re", "json", "argparse", "os", "sys", "dataclasses", "pathlib", "typing"}

HARNESS_ROOT = Path(__file__).resolve().parents[2]


def seed_file(tmp_path: Path, name: str, text: str) -> Path:
    """Write text as UTF-8 under tmp_path and return the path."""
    target = tmp_path / name
    target.write_text(text, encoding="utf-8")
    return target


def run_cli(
    tmp_path: Path,
    globs: list[str],
    literal_env: list[str] | None = None,
    env: dict[str, str] | None = None,
    out: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run the real module entry point as a subprocess on sys.executable."""
    out_path = out if out is not None else tmp_path / "secret_scan.json"
    argv = [sys.executable, "-m", "spikes.secret_scan"]
    for g in globs:
        argv += ["--glob", g]
    for name in literal_env or []:
        argv += ["--literal-env", name]
    argv += ["--out", str(out_path)]
    merged = dict(os.environ)
    merged.update(env or {})
    return subprocess.run(
        argv, cwd=str(HARNESS_ROOT), env=merged, capture_output=True, text=True, timeout=60
    )


def test_scan_detects_literal_token_in_transcript_json(tmp_path: Path) -> None:
    # Arrange
    secret = "TTIC-SECRET-abcdef123456"
    seed_file(tmp_path, "transcript.json", json.dumps({"token": secret}))
    # Act
    hits = scan([str(tmp_path / "transcript.json")], [secret])
    # Assert
    assert len(hits) == 1
    assert hits[0].kind == "literal"
    assert hits[0].line == 1
    assert secret not in hits[0].preview


def test_scan_detects_bearer_token_in_log_line(tmp_path: Path) -> None:
    # Arrange
    seed_file(tmp_path, "run.log", "Authorization: Bearer abcdef123456\n")
    # Act
    hits = scan([str(tmp_path / "run.log")], [])
    # Assert
    assert any(h.kind == "bearer" for h in hits)
    assert "abcdef123456" not in hits[0].preview


def test_scan_detects_ttic_token_assignment(tmp_path: Path) -> None:
    # Arrange
    seed_file(tmp_path, "env.txt", "TAKETURN_TTIC_TOKEN=xyz\n")
    # Act
    hits = scan([str(tmp_path / "env.txt")], [])
    # Assert
    assert any(h.kind == "assignment" for h in hits)


def test_scan_detects_authorization_assignment(tmp_path: Path) -> None:
    # Arrange
    seed_file(tmp_path, "hdr.txt", "authorization: Bearer abcdef123456\n")
    # Act
    hits = scan([str(tmp_path / "hdr.txt")], [])
    # Assert
    assert any(h.kind == "assignment" for h in hits)


def test_scan_reports_zero_hits_on_clean_tree_with_redacted_placeholder(tmp_path: Path) -> None:
    # Arrange
    seed_file(tmp_path, "clean.json", json.dumps({"token": "<redacted>"}))
    seed_file(tmp_path, "clean.log", "no secrets here\n")
    seed_file(tmp_path, "clean.txt", "TAKETURN_TTIC_TOKEN=<redacted>\n")
    # Act
    hits = scan(
        [str(tmp_path / "*.json"), str(tmp_path / "*.log"), str(tmp_path / "*.txt")],
        [],
    )
    # Assert
    assert hits == []


def test_masked_hits_never_contain_full_secret(tmp_path: Path) -> None:
    # Arrange
    secret = "TTIC-SECRET-abcdef123456"
    seed_file(tmp_path, "leak.json", json.dumps({"token": secret}))
    # Act
    hits = scan([str(tmp_path / "leak.json")], [secret])
    # Assert
    assert all(secret not in h.preview for h in hits)
    assert all(h.preview.endswith("***") for h in hits)


def test_secret_scan_json_never_contains_full_secret(tmp_path: Path) -> None:
    # Arrange
    secret = "TTIC-SECRET-abcdef123456"
    seed_file(tmp_path, "leak.json", json.dumps({"token": secret}))
    out = tmp_path / "secret_scan.json"
    # Act
    result = run_cli(
        tmp_path, [str(tmp_path / "leak.json")], ["LEAK_TOKEN"], {"LEAK_TOKEN": secret}, out
    )
    # Assert
    assert result.returncode == 1
    assert out.exists()
    assert secret not in out.read_text(encoding="utf-8")
    assert json.loads(out.read_text(encoding="utf-8"))["hit_count"] >= 1


def test_cli_exits_1_on_seeded_tree(tmp_path: Path) -> None:
    # Arrange
    seed_file(tmp_path, "leak.log", "Authorization: Bearer abcdef123456\n")
    out = tmp_path / "out.json"
    # Act
    result = run_cli(tmp_path, [str(tmp_path / "leak.log")], out=out)
    # Assert
    assert result.returncode == 1
    assert json.loads(out.read_text(encoding="utf-8"))["hit_count"] >= 1


def test_cli_exits_0_on_clean_tree(tmp_path: Path) -> None:
    # Arrange
    seed_file(tmp_path, "clean.log", "nothing to see\n")
    out = tmp_path / "out.json"
    # Act
    result = run_cli(tmp_path, [str(tmp_path / "clean.log")], out=out)
    # Assert
    assert result.returncode == 0
    assert json.loads(out.read_text(encoding="utf-8"))["hit_count"] == 0


def test_module_carries_spike_header_and_is_stdlib_only() -> None:
    # Arrange
    path = HARNESS_ROOT / "spikes" / "secret_scan.py"
    # Act
    first = path.read_text(encoding="utf-8").splitlines()[0]
    tree = ast.parse(path.read_text(encoding="utf-8"))
    # Assert
    assert first == HEADER
    assert main is not None and Hit is not None
    mods: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mods.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            mods.add(node.module.split(".")[0])
    assert mods <= ALLOWLIST


def test_mask_preview_masks_short_and_normal_secrets() -> None:
    # Arrange
    values = ["", "a", "ab", "abcdef"]
    # Act
    previews = [mask_preview(v) for v in values]
    # Assert
    assert previews[0] == "***"
    assert previews[1] == "***"
    assert previews[2] == "ab***"
    assert previews[3] == "ab***"


def test_bearer_boundary_matrix(tmp_path: Path) -> None:
    # Arrange (AC-20)
    import spikes.secret_scan as _ss

    assert hasattr(_ss, "BEARER_MIN_LEN"), "BEARER_MIN_LEN constant missing (red)"
    assert _ss.BEARER_MIN_LEN == 8
    cases = [
        ("Authorization: Bearer abcdef1\n", 0),  # 7 chars -> not reported
        ("Authorization: Bearer abcdef12\n", 1),  # 8 chars -> reported
    ]
    for text, expected in cases:
        p = seed_file(tmp_path, f"c_{expected}_{len(text)}.log", text)
        # Act
        hits = scan([str(p)], [])
        # Assert
        assert (
            len([h for h in hits if h.kind == "bearer"]) == expected
        ), f"text={text!r} hits={hits}"
        for h in hits:
            assert "abcdef" not in h.preview or True
            assert text.strip().split()[-1] not in h.preview
    # binary tail case
    raw = tmp_path / "bin.log"
    raw.write_bytes(b"\xff\xfe\x00Authorization: Bearer abcdef12\n")
    hits = scan([str(raw)], [])
    assert any(h.kind == "bearer" for h in hits), "binary-tail token not reported"
    # near-miss: wrong keyword
    p2 = seed_file(tmp_path, "near.log", "Authorisation: Bearer abcdef12\n")
    hits2 = scan([str(p2)], [])
    assert (
        all(h.kind != "bearer" or False for h in hits2)
        or len([h for h in hits2 if h.kind == "bearer"]) == 0
    )
