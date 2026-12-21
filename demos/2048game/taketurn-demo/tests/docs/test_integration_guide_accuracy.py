"""Documentation-drift tests for docs/integration-guide.md against shipped source."""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import Path

import harness
from harness import secret_scan

GUIDE_REPO_REL = Path("demos/2048game/taketurn-demo/docs/integration-guide.md")
CONFIG_REPO_REL = Path("demos/2048game/taketurn-demo/harness/config.py")
BUILD_REPO_REL = Path("demos/2048game/taketurn-demo/harness/build.py")
DESKTOP_REPO_REL = Path("demos/2048game/taketurn-demo/harness/desktop.py")
CONFTEST_REPO_REL = Path("demos/2048game/taketurn-demo/tests/harness/conftest.py")
PYPROJECT_REPO_REL = Path("demos/2048game/taketurn-demo/pyproject.toml")

_TOC_ENTRY_RE = re.compile(r"^- \[([^\]]+)\]\(#[^)]+\)$")
_HARNESS_CALL_RE = re.compile(r"\bharness\.([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_BACKTICK_CALL_RE = re.compile(r"`([A-Za-z_][A-Za-z0-9_]*)\s*\([^`]*\)`")
_BACKTICK_IDENT_RE = re.compile(r"`([A-Za-z_][A-Za-z0-9_]*)`")
_REMOVED_FIXTURE_NAMES = frozenset({"taketurn_facade", "launched_game"})


def _repo_root() -> Path:
    """Return the repository root containing the integration guide."""
    resolved = Path(__file__).resolve()
    for ancestor in resolved.parents:
        if (ancestor / GUIDE_REPO_REL).is_file():
            return ancestor
    raise AssertionError(
        f"repository root containing {GUIDE_REPO_REL} not found from {resolved}"
    )


def _read_guide() -> str:
    """Read and return the full text of docs/integration-guide.md."""
    return (_repo_root() / GUIDE_REPO_REL).read_text(encoding="utf-8")


def _extract_section(guide_text: str, heading: str) -> str:
    """Return the body of a top-level ``## <heading>`` section.

    Args:
        guide_text: Full Markdown text of the guide.
        heading: Exact heading text without the leading ``## ``.

    Returns:
        Section body text up to the next top-level ``## `` heading.
    """
    target_h2 = f"## {heading}"
    target_h3 = f"### {heading}"
    in_section = False
    matched_level = 2
    in_fence = False
    lines: list[str] = []
    for raw in guide_text.splitlines():
        stripped = raw.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            if in_section:
                lines.append(raw)
            continue
        if not in_fence and (stripped.startswith("## ") or stripped.startswith("### ")):
            level = 3 if stripped.startswith("### ") else 2
            if in_section and level <= matched_level:
                break
            if not in_section and stripped in (target_h2, target_h3):
                in_section = True
                matched_level = level
                continue
        if in_section:
            lines.append(raw)
    assert in_section, f"section {target_h2!r} not found in {GUIDE_REPO_REL}"
    return "\n".join(lines)


def _extract_top_level_headings(guide_text: str) -> list[str]:
    """Return all top-level ``## `` headings outside fenced code blocks."""
    in_fence = False
    headings: list[str] = []
    for raw in guide_text.splitlines():
        stripped = raw.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence and stripped.startswith("## "):
            headings.append(stripped[3:].strip())
    return headings


def _extract_python_fences(guide_text: str) -> list[str]:
    """Return the source text of every ```` ```python ```` fenced block."""
    blocks: list[str] = []
    in_python = False
    current: list[str] = []
    for raw in guide_text.splitlines():
        stripped = raw.strip()
        if not in_python:
            if stripped == "```python":
                in_python = True
                current = []
            continue
        if stripped == "```":
            blocks.append("\n".join(current))
            in_python = False
            continue
        current.append(raw)
    assert not in_python, "unterminated ```python fenced block in guide"
    return blocks


def _is_pytest_fixture_decorator(decorator: ast.expr) -> bool:
    """Return True if *decorator* is ``@pytest.fixture`` or ``@pytest.fixture(...)``."""
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    if isinstance(target, ast.Attribute):
        return target.attr == "fixture"
    if isinstance(target, ast.Name):
        return target.id == "fixture"
    return False


def _discover_conftest_fixtures() -> set[str]:
    """Discover all pytest fixture names defined in tests/harness/conftest.py via AST."""
    source = (_repo_root() / CONFTEST_REPO_REL).read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(CONFTEST_REPO_REL))
    fixtures: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
            _is_pytest_fixture_decorator(dec) for dec in node.decorator_list
        ):
            fixtures.add(node.name)
    return fixtures


def test_toc_parity_with_top_level_headings() -> None:
    """Every top-level ``## `` heading appears in the Table of contents and vice versa."""
    # Arrange
    guide_text = _read_guide()
    toc_section = _extract_section(guide_text, "Table of contents")
    expected_headings = [
        heading
        for heading in _extract_top_level_headings(guide_text)
        if heading != "Table of contents"
    ]

    # Act
    toc_entries = [
        match.group(1)
        for line in toc_section.splitlines()
        if (match := _TOC_ENTRY_RE.match(line)) is not None
    ]

    # Assert
    missing = [h for h in expected_headings if h not in toc_entries]
    extra = [e for e in toc_entries if e not in expected_headings]
    assert not missing, f"top-level headings missing from ToC: {missing}"
    assert not extra, f"ToC entries without matching top-level heading: {extra}"
    assert toc_entries == expected_headings


def test_python_snippets_compile_and_use_exported_harness_symbols() -> None:
    """Every Python fence compiles and only imports/calls exported ``harness`` symbols."""
    # Arrange
    guide_text = _read_guide()
    exported = set(harness.__all__)
    python_blocks = _extract_python_fences(guide_text)
    assert python_blocks, "expected at least one ```python fenced block in guide"

    # Act & Assert
    for idx, code in enumerate(python_blocks, start=1):
        filename = f"integration-guide.md:python-block-{idx}"
        tree = ast.parse(code, filename=filename)
        compile(tree, filename=filename, mode="exec")
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module == "harness":
                imported = [alias.name for alias in node.names]
                unknown = [name for name in imported if name not in exported]
                assert not unknown, (
                    f"{filename} imports non-exported harness symbol(s): {unknown}"
                )

    referenced_calls = _HARNESS_CALL_RE.findall(guide_text)
    unknown_calls = [name for name in referenced_calls if name not in exported]
    assert not unknown_calls, (
        f"guide references non-exported harness.<name>() symbol(s): {unknown_calls}"
    )


def test_public_api_section_functions_exist_in_harness_all() -> None:
    """Every harness function documented in Public harness API exists in ``harness.__all__``."""
    # Arrange
    guide_text = _read_guide()
    api_section = _extract_section(guide_text, "Public harness API and pytest fixtures")
    exported = set(harness.__all__)

    # Act
    documented_calls = _BACKTICK_CALL_RE.findall(api_section)

    # Assert
    assert documented_calls, "no documented function calls found in Public harness API section"
    unknown = [name for name in documented_calls if name not in exported]
    assert not unknown, (
        f"Public harness API section documents non-exported symbol(s): {unknown}"
    )


def test_public_api_section_fixtures_match_conftest_ast() -> None:
    """Documented pytest fixtures equal the 7 fixtures defined in tests/harness/conftest.py."""
    # Arrange
    guide_text = _read_guide()
    api_section = _extract_section(guide_text, "Public harness API and pytest fixtures")
    conftest_fixtures = _discover_conftest_fixtures()
    assert len(conftest_fixtures) == 7, (
        f"expected 7 fixtures in {CONFTEST_REPO_REL}, found {sorted(conftest_fixtures)}"
    )

    # Act
    backticked_idents = set(_BACKTICK_IDENT_RE.findall(api_section))
    stale_present = sorted(_REMOVED_FIXTURE_NAMES & backticked_idents)
    missing_fixtures = sorted(conftest_fixtures - backticked_idents)

    # Assert
    assert not stale_present, (
        f"Public harness API section lists nonexistent fixture(s): {stale_present}"
    )
    assert not missing_fixtures, (
        f"Public harness API section omits conftest.py fixture(s): {missing_fixtures}"
    )


def test_error_reasons_and_interpreter_discovery_match_source() -> None:
    """Interpreter discovery and troubleshooting match config.py and build.py error attribution."""
    # Arrange
    root = _repo_root()
    config_source = (root / CONFIG_REPO_REL).read_text(encoding="utf-8")
    build_source = (root / BUILD_REPO_REL).read_text(encoding="utf-8")
    assert 'reason="missing_interpreter"' in config_source
    assert 'reason="missing_interpreter"' in build_source
    assert "HarnessBuildError" in build_source
    guide_text = _read_guide()
    discovery_section = _extract_section(guide_text, "Game interpreter discovery")
    troubleshooting_section = _extract_section(guide_text, "Troubleshooting")
    sentences = re.split(r"(?<=[.!?])\s+", " ".join(discovery_section.split()))
    neither_sentences = [s for s in sentences if "neither" in s.lower()]
    config_error_sentences = [s for s in sentences if "HarnessConfigError" in s]

    # Act & Assert
    assert "missing_interpreter" in discovery_section, (
        "Game interpreter discovery section must name 'missing_interpreter'"
    )
    assert "missing_interpreter" in troubleshooting_section, (
        "Troubleshooting section must name 'missing_interpreter'"
    )
    assert "missing_game_python" not in guide_text, (
        "guide must not reference nonexistent 'missing_game_python' reason"
    )
    assert ".venv/" not in discovery_section, (
        "Game interpreter discovery section must not claim a '.venv/' fallback"
    )
    assert neither_sentences, (
        "Game interpreter discovery section must describe the 'neither' fallback case"
    )
    for sentence in neither_sentences:
        assert "ensure_game_env" in sentence and "HarnessBuildError" in sentence, (
            "The 'neither' case must attribute missing_interpreter to "
            "ensure_game_env and HarnessBuildError"
        )
        assert "HarnessConfigError" not in sentence, (
            "The 'neither' case must not attribute missing_interpreter to HarnessConfigError"
        )
    assert config_error_sentences, (
        "Game interpreter discovery section must document HarnessConfigError"
    )
    for sentence in config_error_sentences:
        assert "FAVUR2048_GAME_PYTHON" in sentence, (
            "HarnessConfigError must be tied to FAVUR2048_GAME_PYTHON"
        )
        assert "neither" not in sentence.lower(), (
            "HarnessConfigError must not be attributed to the 'neither' case"
        )
    assert "HarnessConfigError" in troubleshooting_section, (
        "Troubleshooting section must name HarnessConfigError"
    )
    assert "HarnessBuildError" in troubleshooting_section, (
        "Troubleshooting section must name HarnessBuildError"
    )
    assert "ensure_game_env" in troubleshooting_section, (
        "Troubleshooting section must name ensure_game_env"
    )


def test_desktop_check_names_get_desktop_window() -> None:
    """Desktop check documentation names ``GetDesktopWindow`` per harness/desktop.py."""
    # Arrange
    root = _repo_root()
    desktop_source = (root / DESKTOP_REPO_REL).read_text(encoding="utf-8")
    assert "GetDesktopWindow" in desktop_source
    guide_text = _read_guide()

    # Act & Assert
    assert "GetDesktopWindow" in guide_text, (
        "guide must document the Windows 'GetDesktopWindow' check"
    )
    assert "UserObjectInformation" not in guide_text, (
        "guide must not claim 'UserObjectInformation' for the Windows desktop check"
    )


def test_secret_scanner_section_matches_source() -> None:
    """Secret scanner section documents all CLI flags, exit code 3, and constants from source."""
    # Arrange
    parser = secret_scan.build_parser()
    cli_flags = {
        option
        for action in parser._actions
        for option in action.option_strings
        if option.startswith("--")
    }
    expected_flags = ("--phase4", "--root", "--known-secret-env", "--out")
    for flag in expected_flags:
        assert flag in cli_flags, f"expected {flag!r} in harness.secret_scan.build_parser()"
    assert secret_scan.EXIT_CONTROL_MISSED == 3
    assert secret_scan.DEFAULT_KNOWN_SECRET_ENV == "TAKETURN_SCAN_SECRET"
    assert secret_scan.DEFAULT_ROOTS
    assert secret_scan.DEFAULT_REPORT_PATH

    guide_text = _read_guide()
    scanner_section = _extract_section(guide_text, "Secret scanning")

    # Act
    required_tokens = [
        *expected_flags,
        "DEFAULT_ROOTS",
        "DEFAULT_REPORT_PATH",
        secret_scan.DEFAULT_KNOWN_SECRET_ENV,
    ]
    missing_tokens = [token for token in required_tokens if token not in scanner_section]
    has_exit_code_3 = re.search(r"\b3\b", scanner_section) is not None

    # Assert
    assert not missing_tokens, (
        f"Secret scanner section missing required source token(s): {missing_tokens}"
    )
    assert has_exit_code_3, (
        "Secret scanner section must document exit code 3 (EXIT_CONTROL_MISSED)"
    )


def test_platform_scope_documents_addopts_and_linux_x11_unverified() -> None:
    """Guide documents the pyproject.toml ``addopts`` filter and Linux X11 UNVERIFIED boundary."""
    # Arrange
    root = _repo_root()
    pyproject = tomllib.loads((root / PYPROJECT_REPO_REL).read_text(encoding="utf-8"))
    addopts = pyproject["tool"]["pytest"]["ini_options"]["addopts"]
    assert "not gui" in addopts and "not contract_live" in addopts
    guide_text = _read_guide()

    # Act
    has_addopts = "addopts" in guide_text
    has_deselected_markers = "gui" in guide_text and "contract_live" in guide_text
    has_linux_x11_unverified = any(
        "linux" in para.lower() and "x11" in para.lower() and "unverified" in para.lower()
        for para in guide_text.split("\n\n")
    )

    # Assert
    assert has_addopts and has_deselected_markers, (
        "guide must state the pyproject.toml 'addopts' default filter "
        "deselecting 'gui' and 'contract_live'"
    )
    assert has_linux_x11_unverified, (
        "guide must state the Linux X11 UNVERIFIED platform boundary"
    )


def _extract_shell_fences(guide_text: str) -> list[tuple[str, str]]:
    """Return ``(lang, body)`` for every fenced bash/sh/zsh/shell code block."""
    blocks: list[tuple[str, str]] = []
    in_fence = False
    lang = ""
    current: list[str] = []
    for raw in guide_text.splitlines():
        stripped = raw.strip()
        if not in_fence:
            if stripped.startswith("```"):
                lang = stripped[3:].strip().lower()
                in_fence = True
                current = []
            continue
        if stripped == "```":
            if lang in {"bash", "sh", "zsh", "shell"}:
                blocks.append((lang, "\n".join(current)))
            in_fence = False
            lang = ""
            continue
        current.append(raw)
    assert not in_fence, "unterminated fenced block in guide"
    return blocks


def test_posix_autoplayer_play_and_bench_blocks_use_platform_linux() -> None:
    """GR-ace8aea2.2.3 (T18): POSIX autoplayer play/bench snippets pass --platform linux."""
    # Arrange
    guide_text = _read_guide()
    shell_blocks = _extract_shell_fences(guide_text)

    # Act
    offending: list[str] = []
    for _lang, body in shell_blocks:
        # Join backslash-continued lines for logical command inspection.
        logical = re.sub(r"\\\n\s*", " ", body)
        for line in logical.splitlines():
            if re.search(r"python3?\s+-m\s+autoplayer\s+(play|bench)\b", line):
                if "--platform linux" not in line and "--platform=linux" not in line:
                    offending.append(line.strip())

    # Assert
    assert offending == [], (
        f"POSIX autoplayer play/bench commands missing '--platform linux': {offending}"
    )


def test_replay_example_uses_seed_policy_stamp_path() -> None:
    """GR-ace8aea2.2.3 (T19): replay example uses seed-<seed>-<policy>-<UTC stamp>, not runs/game-01."""
    # Arrange
    guide_text = _read_guide()

    # Act
    has_stale_path = "runs/game-01" in guide_text
    has_canonical_pattern = "seed-<seed>-<policy>-" in guide_text

    # Assert
    assert not has_stale_path, "Guide must not use stale 'runs/game-01' path example"
    assert has_canonical_pattern, (
        "Guide must document the canonical 'seed-<seed>-<policy>-<UTC stamp>' game directory path"
    )


def test_guide_documents_force_failure_debug_and_rules_spec_changed() -> None:
    """GR-ace8aea2.2.3 (T20): guide documents --force-failure, --debug, rules_spec_changed, and defaults."""
    # Arrange
    guide_text = _read_guide()

    # Act
    required_tokens = [
        "--force-failure",
        "--debug",
        "rules_spec_changed",
        "--policy",
        "--max-moves",
        "--settle-ms",
    ]
    missing = [tok for tok in required_tokens if tok not in guide_text]

    # Assert
    assert not missing, f"Guide missing required autoplayer CLI/halt tokens: {missing}"


def test_clips_11_12_section_lists_flags_stdout_and_exit_codes() -> None:
    """GR-ace8aea2.2.3 (T21): guide documents Clips 11 and 12 flags, exact stdout tokens, and exit codes."""
    # Arrange
    guide_text = _read_guide()

    # Act
    required_tokens = [
        "clip_11_autoplayer.py",
        "clip_12_head_to_head.py",
        "GAME=",
        "EXPORT=",
        "STAGE=",
        "VERDICT=",
        "RUN_ID=",
        "RUN_PACKAGE=",
        "RUN_STATUS=",
    ]
    missing = [tok for tok in required_tokens if tok not in guide_text]

    # Assert
    assert not missing, f"Guide missing Clips 11-12 documentation tokens: {missing}"


def test_simulate_tools_demo_snippet_has_expected_stdout() -> None:
    """GR-ace8aea2.2.3 (T22): simulate_tools_demo.py snippet documents expected stdout tokens."""
    # Arrange
    guide_text = _read_guide()

    # Act
    required_tokens = [
        "simulate_tools_demo.py",
        "TOOLS_MCP=",
        "TOOLS_TTIC=",
        "PARITY=identical",
        "SIMULATE_MOVE",
    ]
    missing = [tok for tok in required_tokens if tok not in guide_text]

    # Assert
    assert not missing, f"Guide missing simulate_tools_demo.py stdout tokens: {missing}"


def test_troubleshooting_documents_tt137_bind_timeout() -> None:
    """GR-ace8aea2.2.3 (T23): Troubleshooting section documents TT-137 / ttic_bind_failed."""
    # Arrange
    guide_text = _read_guide()
    section = _extract_section(guide_text, "Troubleshooting")

    # Act
    has_tt137 = "TT-137" in section or "ttic_bind_failed" in section

    # Assert
    assert has_tt137, (
        "Troubleshooting section must document TT-137 / ttic_bind_failed symptom and remediation"
    )


def test_guide_explains_live_cap_and_not_executed_markers() -> None:
    """GR-ace8aea2.2.3 (T24): guide explains the --max-moves live cap and [not executed] marker."""
    # Arrange
    guide_text = _read_guide()

    # Act
    has_not_executed = "not executed" in guide_text.lower()
    has_max_moves_cap = "--max-moves" in guide_text and "cap" in guide_text.lower()

    # Assert
    assert has_not_executed, "Guide must explain the '[not executed]' marker convention"
    assert has_max_moves_cap, "Guide must explain the '--max-moves' live-run cap"
