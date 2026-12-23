"""Formal no-TakeTurn-import scan suite (Phase 5 Sprint 4 Task 6).

Reusable case-sensitive scan engine plus six contract tests.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import pytest

pytestmark = [pytest.mark.contract]


@dataclass
class ScanFinding:
    """Illegal TakeTurn reference finding.

    Attributes:
        file_path: File containing the offending line.
        line_number: 1-based line number of the finding.
        line_text: Offending line text stripped of trailing whitespace.
        token: Forbidden token that matched the line.
    """

    file_path: Path
    line_number: int
    line_text: str
    token: str


def is_citation_comment(line: str) -> bool:
    """Determine if a line is a contract-doc citation comment.

    Args:
        line: Raw source line to inspect.

    Returns:
        True when the line is a comment citing the TTIC contract doc.
    """
    stripped_line = line.lstrip()
    if not stripped_line:
        return False
    comment_prefixes = ("//", "#", "--", ";", "/*", "*")
    if not stripped_line.startswith(comment_prefixes):
        return False
    citation_markers = (
        "protocol/ttic-v1.md",
        "protocol/ttic-v1",
        "docs/ttic/",
        "docs/ttic",
    )
    return any(marker in stripped_line for marker in citation_markers)


def scan_file(path: Path) -> list[ScanFinding]:
    """Scan a single file for forbidden tokens.

    Args:
        path: File to scan line by line.

    Returns:
        Findings list, at most one per line.
    """
    findings: list[ScanFinding] = []
    forbidden_tokens = ("taketurn", "import taketurn", "from taketurn", "python -m taketurn")
    try:
        content = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return findings
    if "\x00" in content:
        return findings
    for line_number, line_text in enumerate(content.splitlines(), start=1):
        if is_citation_comment(line_text):
            continue
        for token in forbidden_tokens:
            if token in line_text:
                findings.append(
                    ScanFinding(
                        file_path=path,
                        line_number=line_number,
                        line_text=line_text.rstrip(),
                        token=token,
                    )
                )
                break
    return findings


def scan_directory(root: Path) -> list[ScanFinding]:
    """Recursively scan a directory tree.

    Args:
        root: Directory root to scan.

    Returns:
        All findings in deterministic sorted order.
    """
    all_findings: list[ScanFinding] = []
    if not root.exists() or not root.is_dir():
        return all_findings
    # Generated compiler output embeds host absolute paths; the scan audits
    # fixture source and build-definition files only, so prune build-output dirs.
    pruned = {"build", "target", "node_modules", "bin", "obj"}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in pruned and not d.startswith("build-") and not d.startswith(".")
        )
        for name in sorted(filenames):
            item = Path(dirpath) / name
            if item.is_file():
                all_findings.extend(scan_file(item))
    return all_findings


def enumerate_fixture_directories(fixtures_root: Path) -> list[Path]:
    """Discover fixture subdirectories dynamically.

    Args:
        fixtures_root: Root under which fixture directories live.

    Returns:
        Non-dot subdirectories sorted alphabetically by name.
    """
    if not fixtures_root.exists() or not fixtures_root.is_dir():
        return []
    fixture_dirs = [e for e in fixtures_root.iterdir() if e.is_dir() and not e.name.startswith(".")]
    fixture_dirs.sort(key=lambda p: p.name)
    return fixture_dirs


def test_scan_flags_planted_taketurn_reference(tmp_path: Path) -> None:
    # Arrange
    fixture_copy = tmp_path / "fixture_copy"
    (fixture_copy / "config").mkdir(parents=True)
    app = fixture_copy / "app.py"
    app.write_text(
        "import os\nimport json\n\nx = 1\nimport taketurn\ny = 2\n",
        encoding="utf-8",
    )
    (fixture_copy / "config" / "config.json").write_text(
        '{"run": "python -m taketurn"}', encoding="utf-8"
    )
    # Act
    findings = scan_directory(fixture_copy)
    # Assert
    assert len(findings) == 2
    assert any(
        f.file_path.name == "app.py"
        and f.line_number == 5
        and f.token in ("taketurn", "import taketurn")
        for f in findings
    )
    assert any(
        f.file_path.name == "config.json" and f.token in ("taketurn", "python -m taketurn")
        for f in findings
    )


def test_citation_comment_exemption(tmp_path: Path) -> None:
    # Arrange
    fixture_dir = tmp_path / "fixture_dir"
    fixture_dir.mkdir()
    (fixture_dir / "client.cpp").write_text(
        "// Reference implementation of taketurn TTIC contract: protocol/ttic-v1.md\n"
        "/* See docs/ttic/ for taketurn wire specs */\n"
        "// Wire method is registered according to protocol/ttic-v1\n"
        'std::string method = "custom/register";\n',
        encoding="utf-8",
    )
    # Act
    findings = scan_directory(fixture_dir)
    # Assert
    assert len(findings) == 0


def test_real_fixtures_no_taketurn_import() -> None:
    # Arrange
    fixtures_root = Path("fixtures/ttic")
    assert fixtures_root.is_dir()
    # Act
    findings = scan_directory(fixtures_root)
    # Assert
    formatted = [f"{f.file_path}:{f.line_number} -> {f.token} in '{f.line_text}'" for f in findings]
    assert len(findings) == 0, formatted


def test_scan_dynamic_directory_enumeration(tmp_path: Path) -> None:
    # Arrange
    root = tmp_path / "fixtures" / "ttic"
    for name in ("csharp", "cpp", "java", "go", "rust", "python", "typescript", ".git"):
        d = root / name
        d.mkdir(parents=True)
        (d / "run.json").write_text("{}", encoding="utf-8")
    # Act
    dirs = enumerate_fixture_directories(root)
    # Assert
    assert len(dirs) == 7
    assert [d.name for d in dirs] == ["cpp", "csharp", "go", "java", "python", "rust", "typescript"]
    assert all(d.name != ".git" for d in dirs)


def test_case_sensitivity_uppercase_env_vars_allowed(tmp_path: Path) -> None:
    # Arrange
    fixture_dir = tmp_path / "fixture_dir"
    fixture_dir.mkdir()
    target = fixture_dir / "env_test.py"
    target.write_text(
        'import os\nurl = os.environ.get("TAKETURN_TTIC_URL")\n'
        'sess = os.environ.get("TAKETURN_TTIC_SESSION")\n'
        'tok = os.environ.get("TAKETURN_TTIC_TOKEN")\n# All uppercase env vars\n',
        encoding="utf-8",
    )
    # Act
    findings = scan_directory(fixture_dir)
    # Assert
    assert len(findings) == 0
    with target.open("a", encoding="utf-8") as handle:
        handle.write('bad_var = "taketurn_local"\n')
    findings_after = scan_directory(fixture_dir)
    assert len(findings_after) == 1
    assert findings_after[0].token == "taketurn"


def test_generated_build_artifacts_excluded(tmp_path: Path) -> None:
    # Arrange
    tree = tmp_path / "tree"
    (tree / "build").mkdir(parents=True)
    (tree / "build-linux" / "CMakeFiles").mkdir(parents=True)
    (tree / "app.py").write_text("import taketurn\n", encoding="utf-8")
    (tree / "build" / "artifact.txt").write_text("C:/Projects/taketurn/fixture\n", encoding="utf-8")
    (tree / "build-linux" / "CMakeFiles" / "CMakeConfigureLog.yaml").write_text(
        "/home/abc/.cache/pypoetry/virtualenvs/taketurn-xS3fZVNL-py3.13/bin/python\n",
        encoding="utf-8",
    )
    # Act
    findings = scan_directory(tree)
    # Assert
    assert len(findings) == 1
    assert findings[0].file_path.name == "app.py"
    assert all(
        not (part == "build" or part.startswith("build-"))
        for f in findings
        for part in f.file_path.parts
    )
