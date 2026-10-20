"""E402 remediation contract tests for Phase 1 Sprint 4 Task 4.

Pins the Task 4 contract: the E402-count test passes when the tests tree
is E402-free, and the no-suppression scan passes when no E402 suppression
exists. Headless, stdlib + subprocess + pytest only, no GUI.
"""

import re
import subprocess
import sys
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
SELF_NAME = Path(__file__).name


def _repo_root() -> Path:
    # Arrange helper: repo root is three levels above tests dir.
    return TESTS_DIR.parents[2]


def test_e402_count_is_zero():
    # Arrange: tests dir resolved test-file-relative (CWD-independent).
    # Act: run ruff E402 check once over the tests tree.
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            str(TESTS_DIR),
            "--select",
            "E402",
            "--output-format",
            "concise",
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    # Assert: exit 0 with empty stdout (no E402 findings).
    assert result.returncode == 0, f"ruff E402 findings:\n{result.stdout}\n{result.stderr}"
    clean_stdout = re.sub(r"\x1b\[[0-9;]*m", "", result.stdout).strip()
    assert clean_stdout in ("", "All checks passed!"), f"unexpected ruff output:\n{result.stdout}"


def test_no_e402_suppressions():
    # Arrange: every .py under tests dir except this file, plus ruff configs.
    # Act: scan for noqa mentioning E402 and per-file-ignores mentioning E402.
    offenders: list[str] = []
    for path in sorted(TESTS_DIR.glob("*.py")):
        if path.name == SELF_NAME:
            continue
        text = path.read_text(encoding="utf-8")
        for lineno, line in enumerate(text.splitlines(), start=1):
            if "noqa" in line and "E402" in line:
                offenders.append(f"{path.name}:{lineno}: {line.strip()}")
    for candidate in (_repo_root() / "pyproject.toml", TESTS_DIR.parent / "pyproject.toml"):
        if candidate.is_file():
            text = candidate.read_text(encoding="utf-8")
            if "per-file-ignores" in text and re.search(r"E402", text):
                offenders.append(f"{candidate}: per-file-ignores mentions E402")
    # Assert: no suppressions exist.
    assert offenders == [], "E402 suppressions found:\n" + "\n".join(offenders)
