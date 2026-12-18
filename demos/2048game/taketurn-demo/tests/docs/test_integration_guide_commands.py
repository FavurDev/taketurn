"""Verbatim doc-command verification for docs/integration-guide.md.

Extracts fenced ``bash`` and ``powershell`` blocks from the integration guide,
executes the PowerShell blocks verbatim on Windows through the real ``pwsh``
binary without injecting environment variables, asserts structural POSIX
pairing, and compares the guide's frozen error-code table against the game-side
frozen table.

POSIX (``bash``) block execution is deferred to Sprint 3 (``tt-x11``); only
structural pairing is asserted for POSIX blocks today.
"""

from __future__ import annotations

import ast
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import psutil
import pytest

from harness.config import load_config
from harness.errors import HarnessConfigError
from harness.portline import parse_port_line

GUIDE_RELATIVE_PATH = "docs/integration-guide.md"
GUIDE_REPO_REL = Path("demos/2048game/taketurn-demo") / GUIDE_RELATIVE_PATH
FROZEN_ENV_NAMES = (
    "TAKETURN_ENABLED",
    "TAKETURN_TTIC_URL",
    "TAKETURN_TTIC_TOKEN",
    "TAKETURN_TTIC_SESSION",
    "FAVUR2048_MCP",
    "FAVUR2048_MCP_HOST",
    "FAVUR2048_MCP_PORT",
    "TAKETURN_ALLOW_NON_LOOPBACK",
)
PWSH_FLAGS = ("-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File")
HEADLESS_TIMEOUT_S = 600.0
CONTRACT_TIMEOUT_S = 900.0
CLIP_TIMEOUT_S = 600.0
READY_TIMEOUT_S = 60.0
SETTLE_S = 10.0
TERMINATE_WAIT_S = 5.0
STREAM_TAIL_CHARS = 4000
SKIP_NO_PWSH = "ENVIRONMENT_LIMITED:toolchain - pwsh (PowerShell 7) is not on PATH"
SKIP_NOT_WINDOWS = (
    "ENVIRONMENT_LIMITED:platform - PowerShell block execution is Windows-only; "
    "POSIX execution is deferred to Sprint 3 tt-x11"
)
REQUIRED_COMMAND_TOKENS = (
    "FAVUR2048_MCP",
    "TAKETURN_ENABLED",
    "test_adapter_parity.py",
    "test_enablement_config.py",
    "test_subsuite4_mcp.py",
    "tests/harness",
    "tests/harness -m gui",
    "scripts.clip_01_blackbox",
    "scripts.clip_02_ttic_setup",
    "scripts.clip_03_mcp_setup",
    "scripts.clip_04_achievement",
    "scripts.clip_05_twist",
    "scripts.clip_06_undo_gameover",
    "scripts.clip_07_package_tour",
    "scripts.clip_10_concurrency",
)


@dataclass(frozen=True)
class CodeBlock:
    """One fenced code block extracted from the integration guide."""

    language: str
    body: str
    start_line: int
    heading: str
    ordinal: int


@dataclass(frozen=True)
class BlockResult:
    """Outcome of running a terminating PowerShell guide block."""

    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool


@dataclass(frozen=True)
class LiveResult:
    """Outcome of running a long-running game-launch guide block."""

    satisfied: bool
    exit_code: int | None
    stdout_lines: list[str]
    stderr_lines: list[str]
    reason: str


def repo_root() -> Path:
    """Resolve the repository root containing the integration guide."""
    resolved = Path(__file__).resolve()
    if len(resolved.parents) > 5:
        candidate = resolved.parents[5]
        if (candidate / GUIDE_REPO_REL).is_file():
            return candidate
    for ancestor in resolved.parents:
        if (ancestor / GUIDE_REPO_REL).is_file():
            return ancestor
    raise AssertionError(f"repository root containing {GUIDE_REPO_REL} not found from {resolved}")


def guide_path() -> Path:
    """Return the absolute path to docs/integration-guide.md."""
    return repo_root() / GUIDE_REPO_REL


def pwsh_executable() -> str | None:
    """Locate PowerShell 7 on PATH, or return None if absent."""
    return shutil.which("pwsh")


def scrubbed_env() -> dict[str, str]:
    """Return host env minus the eight frozen enablement variables, adding nothing."""
    env = dict(os.environ)
    for name in FROZEN_ENV_NAMES:
        env.pop(name, None)
    return env


def extract_code_blocks(guide_text: str) -> list[CodeBlock]:
    """Extract all fenced code blocks with their nearest heading and 1-based start line."""
    blocks: list[CodeBlock] = []
    heading = ""
    inside = False
    lang = ""
    start = 0
    buf: list[str] = []
    ordinal = 0

    for index, raw in enumerate(guide_text.splitlines(), start=1):
        stripped = raw.strip()
        if not inside:
            if stripped.startswith("#"):
                heading = stripped.lstrip("#").strip()
            if stripped.startswith("```"):
                inside = True
                lang = stripped[3:].strip().lower()
                start = index
                buf = []
        else:
            if stripped == "```":
                body = "\n".join(buf).strip()
                blocks.append(CodeBlock(lang, body, start, heading, ordinal))
                ordinal += 1
                inside = False
            else:
                buf.append(raw)
    return blocks


def command_blocks(guide_text: str) -> list[CodeBlock]:
    """Return only fenced bash and powershell command blocks."""
    return [b for b in extract_code_blocks(guide_text) if b.language in ("bash", "powershell")]


def block_id(block: CodeBlock) -> str:
    """Build a stable pytest parameter ID from heading and line number."""
    slug = re.sub(r"[^a-z0-9]+", "-", block.heading.lower()).strip("-") or "guide"
    return f"{slug}-L{block.start_line}"


def _first_line(block: CodeBlock) -> str:
    for line in block.body.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return ""


def classify_block(block: CodeBlock) -> str:
    """Classify a PowerShell guide block into its execution and marker category."""
    lines = [line.strip() for line in block.body.splitlines() if line.strip()]
    if any("pip install" in line for line in lines):
        return "INSTALL"
    if any("-m contract_live" in line for line in lines):
        return "CONTRACT_LIVE"
    if any("-m gui" in line for line in lines):
        return "GUI_SUITE"
    if any("scripts.clip_" in line for line in lines):
        return "GUI_CLIP"
    if lines and lines[-1] == "python -m src.game.main":
        return "LONG_RUNNING"
    return "HEADLESS"


def normalize_block(
    block: CodeBlock,
) -> tuple[tuple[str, ...], tuple[tuple[str, str], ...], tuple[str, ...], tuple[str, ...]]:
    """Normalize a bash or powershell block into (cds, env_set, env_unset, commands)."""
    cds: list[str] = []
    env_set: list[tuple[str, str]] = []
    env_unset: list[str] = []
    commands: list[str] = []

    for raw in block.body.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("cd "):
            cds.append(line[3:].strip())
            continue
        if block.language == "bash":
            if line.startswith("unset "):
                env_unset.append(line[6:].strip())
                continue
            tokens = line.split(" ")
            leading: list[tuple[str, str]] = []
            while tokens and re.fullmatch(r"[A-Z][A-Z0-9_]*=.*", tokens[0]):
                name, _, value = tokens[0].partition("=")
                leading.append((name, value.strip("'\"")))
                tokens = tokens[1:]
            env_set.extend(leading)
            if tokens:
                commands.append(" ".join(tokens))
        else:
            assign = re.fullmatch(r"\$env:([A-Za-z_][A-Za-z0-9_]*)\s*=\s*['\"](.*)['\"]", line)
            if assign:
                env_set.append((assign.group(1), assign.group(2)))
                continue
            remove = re.fullmatch(r"Remove-Item\s+Env:([A-Za-z_][A-Za-z0-9_]*)(?:\s+.*)?", line)
            if remove:
                env_unset.append(remove.group(1))
                continue
            commands.append(line)

    normalized_commands = tuple(
        re.sub(r"--platform\s+\S+", "--platform <PLATFORM>", cmd) for cmd in commands
    )
    return (tuple(cds), tuple(sorted(env_set)), tuple(sorted(env_unset)), normalized_commands)


def posix_clip_blocks(guide_text: str) -> list[CodeBlock]:
    """Return all fenced bash clip-script blocks from the integration guide."""
    return [
        block
        for block in command_blocks(guide_text)
        if block.language == "bash" and "scripts.clip_" in block.body
    ]


def powershell_clip_blocks(guide_text: str) -> list[CodeBlock]:
    """Return all fenced powershell clip-script blocks from the integration guide."""
    return [
        block
        for block in command_blocks(guide_text)
        if block.language == "powershell" and "scripts.clip_" in block.body
    ]


def expected_signal(block: CodeBlock) -> str:
    """Derive the documented readiness signal for a long-running launch block."""
    _, env_set, _, _ = normalize_block(block)
    if ("FAVUR2048_MCP", "1") in env_set:
        return "MCP_PORT_LINE"
    if ("TAKETURN_ENABLED", "1") in env_set:
        return "TTIC_UNAVAILABLE"
    return "NO_ADAPTER"


def find_unpaired_blocks(guide_text: str) -> list[str]:
    """Return violation messages for any bash/powershell block lacking a structural pair."""
    violations: list[str] = []
    blocks = command_blocks(guide_text)
    for pos, block in enumerate(blocks):
        if block.language == "powershell":
            prev = blocks[pos - 1] if pos > 0 else None
            if prev is None or prev.language != "bash":
                violations.append(
                    f"powershell block without a POSIX counterpart: {block_id(block)} "
                    f"(heading {block.heading!r}, first line {_first_line(block)!r}, "
                    f"body {block.body!r})"
                )
            elif normalize_block(prev) != normalize_block(block):
                violations.append(
                    "powershell block not structurally paired with the preceding bash block: "
                    f"{block_id(block)} (heading {block.heading!r})"
                )
        else:
            nxt = blocks[pos + 1] if pos + 1 < len(blocks) else None
            if nxt is None or nxt.language != "powershell":
                violations.append(
                    f"bash block without a PowerShell counterpart: {block_id(block)} "
                    f"(heading {block.heading!r})"
                )
            elif normalize_block(block) != normalize_block(nxt):
                violations.append(
                    "bash block not structurally paired with the following powershell block: "
                    f"{block_id(block)} (heading {block.heading!r})"
                )
    return violations


def build_pwsh_argv(pwsh: str, script: Path) -> list[str]:
    """Build the verbatim pwsh invocation argv for a temporary .ps1 script."""
    return [pwsh, *PWSH_FLAGS, str(script)]


def start_pwsh(script: Path, cwd: Path, env: dict[str, str]) -> subprocess.Popen[str]:
    """Spawn pwsh executing the temporary script file."""
    pwsh = pwsh_executable()
    if pwsh is None:
        raise FileNotFoundError("pwsh executable not found on PATH")
    return subprocess.Popen(
        build_pwsh_argv(pwsh, script),
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def kill_tree(proc: subprocess.Popen[str]) -> None:
    """Terminate and reap a subprocess and all its descendants without raising."""
    if proc.poll() is not None:
        return
    try:
        parent = psutil.Process(proc.pid)
        children = parent.children(recursive=True)
        for child in children:
            try:
                child.terminate()
            except psutil.Error:
                pass
        try:
            parent.terminate()
        except psutil.Error:
            pass
        _, alive = psutil.wait_procs([*children, parent], timeout=TERMINATE_WAIT_S)
        for survivor in alive:
            try:
                survivor.kill()
            except psutil.Error:
                pass
    except psutil.Error:
        pass
    try:
        proc.wait(timeout=TERMINATE_WAIT_S)
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
        except OSError:
            pass


def run_pwsh_block(
    block: CodeBlock,
    *,
    cwd: Path,
    timeout_s: float,
    tmp_dir: Path,
) -> BlockResult:
    """Write a block verbatim to a temp .ps1 file and run it through pwsh."""
    script = tmp_dir / f"guide-block-{block.ordinal}.ps1"
    script.write_text(block.body + "\n", encoding="utf-8", newline="\n")
    proc = start_pwsh(script, cwd, scrubbed_env())
    try:
        stdout, stderr = proc.communicate(timeout=timeout_s)
        return BlockResult(proc.returncode, stdout, stderr, timed_out=False)
    except subprocess.TimeoutExpired:
        kill_tree(proc)
        try:
            stdout, stderr = proc.communicate(timeout=TERMINATE_WAIT_S)
        except subprocess.TimeoutExpired:
            stdout, stderr = "", ""
        return BlockResult(None, stdout, stderr, timed_out=True)


def run_long_running_block(block: CodeBlock, *, cwd: Path, tmp_dir: Path) -> LiveResult:
    """Run a long-running game launch block verbatim until its documented signal, then reap."""
    script = tmp_dir / f"guide-block-{block.ordinal}.ps1"
    script.write_text(block.body + "\n", encoding="utf-8", newline="\n")
    proc = start_pwsh(script, cwd, scrubbed_env())
    stdout_lines: list[str] = []
    stderr_lines: list[str] = []
    lock = threading.Lock()

    def _drain(stream: object, target: list[str]) -> None:
        if stream is None:
            return
        for raw_line in stream:  # type: ignore[attr-defined]
            with lock:
                target.append(raw_line.rstrip("\r\n"))

    t_out = threading.Thread(target=_drain, args=(proc.stdout, stdout_lines), daemon=True)
    t_err = threading.Thread(target=_drain, args=(proc.stderr, stderr_lines), daemon=True)
    t_out.start()
    t_err.start()

    signal = expected_signal(block)
    start = time.monotonic()
    deadline = start + READY_TIMEOUT_S
    settle_deadline = start + SETTLE_S
    satisfied = False
    reason = ""

    try:
        while True:
            with lock:
                out_snap = list(stdout_lines)
                err_snap = list(stderr_lines)
            if signal == "MCP_PORT_LINE":
                if any(parse_port_line(line) is not None for line in out_snap):
                    satisfied = True
                    reason = "MCP_PORT line observed"
                    break
            elif signal == "TTIC_UNAVAILABLE":
                if any("favur2048: instrumentation ttic unavailable:" in line for line in err_snap):
                    satisfied = True
                    reason = "documented class (a) ttic start-failure line observed"
                    break
            elif signal == "NO_ADAPTER":
                if time.monotonic() >= settle_deadline and proc.poll() is None:
                    satisfied = True
                    reason = "game stayed alive with no adapter line"
                    break

            if proc.poll() is not None:
                reason = f"process exited early with code {proc.returncode}"
                break
            if time.monotonic() >= deadline:
                reason = f"no documented signal within {READY_TIMEOUT_S}s"
                break
            time.sleep(0.1)
    finally:
        kill_tree(proc)
        t_out.join(timeout=TERMINATE_WAIT_S)
        t_err.join(timeout=TERMINATE_WAIT_S)

    with lock:
        final_out = list(stdout_lines)
        final_err = list(stderr_lines)
    return LiveResult(satisfied, proc.poll(), final_out, final_err, reason)


def parse_guide_error_table(guide_text: str) -> list[tuple[str, int, str | None]]:
    """Parse the '## Frozen error codes' markdown table into (name, code, tt_code) rows."""
    rows: list[tuple[str, int, str | None]] = []
    in_section = False
    section_level: int | None = None

    for line in guide_text.splitlines():
        if line.startswith("#"):
            level = len(line) - len(line.lstrip("#"))
            title = line.lstrip("#").strip()
            if not in_section and title == "Frozen error codes":
                in_section = True
                section_level = level
                continue
            if in_section and section_level is not None and level <= section_level:
                break
        if in_section and line.strip().startswith("|"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if len(cells) < 3:
                continue
            if set(cells[0]) <= set("-: "):
                continue
            if cells[0].lower() == "name":
                continue
            name = cells[0].strip("`")
            code = int(cells[1].strip("`"))
            tt_cell = cells[2].strip("`").strip()
            tt = None if tt_cell in ("", "-", "\u2014", "\u2013") else tt_cell
            rows.append((name, code, tt))
    return rows


def expected_error_rows() -> list[tuple[str, int, str | None]]:
    """Load the frozen game-side ErrorCode table via the public CoreError/to_envelope API."""
    errors_path = repo_root() / "demos/2048game/src/instrumentation/core/errors.py"
    spec = importlib.util.spec_from_file_location("_guide_frozen_errors", errors_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    rows: list[tuple[str, int, str | None]] = []
    for member in module.ErrorCode:
        envelope = module.to_envelope(module.CoreError(code=member, message=""))
        rows.append((member.name, member.value, envelope["tt_code"]))
    return rows


def _blocks_by_class(kind: str) -> list[CodeBlock]:
    text = guide_path().read_text(encoding="utf-8")
    return [
        block
        for block in command_blocks(text)
        if block.language == "powershell" and classify_block(block) == kind
    ]


def _require_windows_pwsh() -> None:
    if os.name != "nt":
        pytest.skip(SKIP_NOT_WINDOWS)
    if pwsh_executable() is None:
        pytest.skip(SKIP_NO_PWSH)


def _format_tails(block: CodeBlock, stdout: str, stderr: str) -> str:
    return (
        f"block={block_id(block)} heading={block.heading!r}\n"
        f"--- stdout tail ---\n{stdout[-STREAM_TAIL_CHARS:]}\n"
        f"--- stderr tail ---\n{stderr[-STREAM_TAIL_CHARS:]}"
    )


def test_every_powershell_block_has_a_posix_counterpart() -> None:
    """T1 (AC-2): every PowerShell block in the real guide has a paired POSIX block."""
    # Arrange
    text = guide_path().read_text(encoding="utf-8")
    ps_blocks = [b for b in command_blocks(text) if b.language == "powershell"]
    # Act
    violations = find_unpaired_blocks(text)
    joined_bodies = "\n".join(b.body for b in ps_blocks)
    missing_tokens = [tok for tok in REQUIRED_COMMAND_TOKENS if tok not in joined_bodies]
    # Assert
    assert ps_blocks, "no powershell command blocks extracted from guide"
    assert violations == [], "unpaired guide blocks:\n" + "\n".join(violations)
    assert missing_tokens == [], f"guide powershell blocks missing required tokens: {missing_tokens}"


def test_pairing_fails_on_seeded_fragment() -> None:
    """T2 (AC-2): pairing check fails naming the block on seeded unpaired/mismatched fragments."""
    # Arrange
    unpaired_fragment = (
        "### Seeded\n\n"
        "```powershell\n"
        "cd demos/2048game\n"
        "python -m pytest tests/harness\n"
        "```\n"
    )
    mismatched_fragment = (
        "### Mismatched\n\n"
        "```bash\n"
        "cd demos/2048game\n"
        "python -m pytest tests/harness\n"
        "```\n\n"
        "```powershell\n"
        "cd demos/2048game\n"
        "python -m pytest tests/other\n"
        "```\n"
    )
    # Act
    unpaired_violations = find_unpaired_blocks(unpaired_fragment)
    mismatch_violations = find_unpaired_blocks(mismatched_fragment)
    # Assert
    assert unpaired_violations, "expected violation for unpaired powershell block"
    assert any(
        "powershell block without a POSIX counterpart" in v
        and "Seeded" in v
        and "cd demos/2048game" in v
        for v in unpaired_violations
    ), f"unexpected unpaired violations: {unpaired_violations}"
    assert any(
        "not structurally paired" in v and "mismatched-L" in v for v in mismatch_violations
    ), f"unexpected mismatch violations: {mismatch_violations}"


def test_pairing_fails_on_seeded_new_clip_fragment() -> None:
    """T-DOC-3 (AC-4): missing or mismatched POSIX counterpart for a new clip block fails naming it."""
    # Arrange
    unpaired_fragment = (
        "### Clip 04 \u2014 achievement unlock\n\n"
        "```powershell\n"
        "cd demos/2048game/taketurn-demo\n"
        "poetry run python -m scripts.clip_04_achievement --platform windows\n"
        "```\n"
    )
    mismatched_fragment = (
        "### Clip 05 \u2014 twist in action\n\n"
        "```bash\n"
        "cd demos/2048game/taketurn-demo\n"
        "poetry run python -m scripts.clip_10_concurrency --platform windows\n"
        "```\n\n"
        "```powershell\n"
        "cd demos/2048game/taketurn-demo\n"
        "poetry run python -m scripts.clip_05_twist --platform windows\n"
        "```\n"
    )
    # Act
    unpaired_violations = find_unpaired_blocks(unpaired_fragment)
    mismatch_violations = find_unpaired_blocks(mismatched_fragment)
    mismatched_ps = [
        b for b in command_blocks(mismatched_fragment) if b.language == "powershell"
    ][0]
    # Assert
    assert unpaired_violations, "expected violation for unpaired new-clip powershell block"
    assert any(
        "powershell block without a POSIX counterpart" in v
        and "clip-04" in v
        and "scripts.clip_04_achievement" in v
        for v in unpaired_violations
    ), f"unexpected new-clip unpaired violations: {unpaired_violations}"
    assert any(
        "not structurally paired" in v and block_id(mismatched_ps) in v
        for v in mismatch_violations
    ), f"unexpected new-clip mismatch violations: {mismatch_violations}"


def test_guide_error_table_matches_frozen_table() -> None:
    """T3 (AC-1): guide error-code table matches the game-side frozen ErrorCode table."""
    # Arrange
    text = guide_path().read_text(encoding="utf-8")
    # Act
    actual = parse_guide_error_table(text)
    expected = expected_error_rows()
    diff = sorted(set(actual) ^ set(expected))
    # Assert
    assert sorted(actual) == sorted(expected), f"error table drift: {diff}"


def test_guide_error_table_detects_drift() -> None:
    """T4 (AC-1): error-table comparison detects a seeded code drift."""
    # Arrange
    text = guide_path().read_text(encoding="utf-8")
    seeded = text.replace("`-32602`", "`-32099`", 1)
    # Act
    actual = parse_guide_error_table(seeded)
    expected = expected_error_rows()
    diff_names = {row[0] for row in set(actual) ^ set(expected)}
    # Assert
    assert sorted(actual) != sorted(expected)
    assert "INVALID_PARAMS" in diff_names


@pytest.mark.parametrize("block", _blocks_by_class("HEADLESS"), ids=block_id)
def test_headless_powershell_blocks_execute_verbatim(block: CodeBlock, tmp_path: Path) -> None:
    """T5 (AC-1): headless PowerShell blocks execute verbatim via pwsh and exit 0."""
    # Arrange
    _require_windows_pwsh()
    # Act
    result = run_pwsh_block(block, cwd=repo_root(), timeout_s=HEADLESS_TIMEOUT_S, tmp_dir=tmp_path)
    # Assert
    details = _format_tails(block, result.stdout, result.stderr)
    assert result.timed_out is False, f"timed out after {HEADLESS_TIMEOUT_S}s\n{details}"
    assert result.exit_code == 0, f"exit_code={result.exit_code}\n{details}"


@pytest.mark.contract_live
@pytest.mark.parametrize("block", _blocks_by_class("CONTRACT_LIVE"), ids=block_id)
def test_contract_live_powershell_block_executes_verbatim(
    block: CodeBlock,
    tmp_path: Path,
) -> None:
    """T6 (AC-1): Sub-suite 4 contract_live PowerShell block executes verbatim and exits 0."""
    # Arrange
    _require_windows_pwsh()
    # Act
    result = run_pwsh_block(block, cwd=repo_root(), timeout_s=CONTRACT_TIMEOUT_S, tmp_dir=tmp_path)
    # Assert
    details = _format_tails(block, result.stdout, result.stderr)
    assert result.timed_out is False, f"timed out after {CONTRACT_TIMEOUT_S}s\n{details}"
    assert result.exit_code == 0, f"exit_code={result.exit_code}\n{details}"


@pytest.mark.gui
@pytest.mark.parametrize("block", _blocks_by_class("GUI_SUITE"), ids=block_id)
def test_gui_suite_powershell_blocks_execute_verbatim(block: CodeBlock, tmp_path: Path) -> None:
    """Live gui-marked pytest suite blocks execute verbatim via pwsh and exit 0."""
    # Arrange
    _require_windows_pwsh()
    # Act
    result = run_pwsh_block(block, cwd=repo_root(), timeout_s=CLIP_TIMEOUT_S, tmp_dir=tmp_path)
    # Assert
    details = _format_tails(block, result.stdout, result.stderr)
    assert result.timed_out is False, f"timed out after {CLIP_TIMEOUT_S}s\n{details}"
    assert result.exit_code == 0, f"exit_code={result.exit_code}\n{details}"


@pytest.mark.gui
@pytest.mark.parametrize("block", _blocks_by_class("GUI_CLIP"), ids=block_id)
def test_gui_powershell_blocks_execute_verbatim(block: CodeBlock, tmp_path: Path) -> None:
    """T7 (AC-1): clip 01/02/03/04/05/06/07/10 PowerShell blocks execute verbatim and print RUN_* lines."""
    # Arrange
    _require_windows_pwsh()
    # Act
    result = run_pwsh_block(block, cwd=repo_root(), timeout_s=CLIP_TIMEOUT_S, tmp_dir=tmp_path)
    # Assert
    details = _format_tails(block, result.stdout, result.stderr)
    assert result.timed_out is False, f"timed out after {CLIP_TIMEOUT_S}s\n{details}"
    assert result.exit_code == 0, f"exit_code={result.exit_code}\n{details}"
    out_lines = result.stdout.splitlines()
    assert "RUN_STATUS=passed" in result.stdout, f"missing RUN_STATUS=passed\n{details}"
    assert any(line.startswith("RUN_ID=") for line in out_lines), f"missing RUN_ID=\n{details}"
    assert any(
        line.startswith("RUN_PACKAGE=") for line in out_lines
    ), f"missing RUN_PACKAGE=\n{details}"


@pytest.mark.gui
@pytest.mark.parametrize("block", _blocks_by_class("LONG_RUNNING"), ids=block_id)
def test_gui_long_running_blocks_reach_documented_signal(block: CodeBlock, tmp_path: Path) -> None:
    """T8 (AC-1): adapter launch/disable blocks reach their documented signal and are reaped."""
    # Arrange
    _require_windows_pwsh()
    # Act
    result = run_long_running_block(block, cwd=repo_root(), tmp_dir=tmp_path)
    stdout_text = "\n".join(result.stdout_lines)
    stderr_text = "\n".join(result.stderr_lines)
    details = _format_tails(block, stdout_text, stderr_text)
    sig = expected_signal(block)
    # Assert
    assert result.satisfied is True, f"reason={result.reason}\n{details}"
    if sig == "TTIC_UNAVAILABLE":
        assert "dev-token" not in stdout_text, f"token leaked to stdout\n{details}"
        assert "dev-token" not in stderr_text, f"token leaked to stderr\n{details}"
    elif sig == "NO_ADAPTER":
        assert not any(
            parse_port_line(line) is not None for line in result.stdout_lines
        ), f"unexpected MCP_PORT line\n{details}"
        assert not any(
            "unavailable" in line for line in result.stderr_lines
        ), f"unexpected unavailable line\n{details}"


def test_install_block_is_paired_and_not_executed() -> None:
    """T9 (AC-2): the pip install block is paired and documented, never executed."""
    # Arrange
    text = guide_path().read_text(encoding="utf-8")
    all_cmd = command_blocks(text)
    install_blocks = [
        b for b in all_cmd if b.language == "powershell" and classify_block(b) == "INSTALL"
    ]
    # Act + Assert
    assert len(install_blocks) == 1, f"expected 1 install block, found {len(install_blocks)}"
    install = install_blocks[0]
    assert "pip install -r requirements-instrumentation.txt" in install.body
    idx = all_cmd.index(install)
    assert idx > 0 and all_cmd[idx - 1].language == "bash"
    assert normalize_block(all_cmd[idx - 1]) == normalize_block(install)
    assert find_unpaired_blocks(text) == []


def test_no_executed_block_targets_the_doc_command_suite() -> None:
    """T10 (AC-1): no executed guide block can re-collect tests/docs (TD-604 intent)."""
    # Arrange
    text = guide_path().read_text(encoding="utf-8")
    executed = [
        b
        for b in command_blocks(text)
        if b.language == "powershell" and classify_block(b) != "INSTALL"
    ]
    # Act
    targets: list[str] = []
    for block in executed:
        for line in block.body.splitlines():
            if "pytest" in line:
                for tok in line.split():
                    if "/" in tok or tok.endswith(".py"):
                        targets.append(tok)
    # Assert
    assert not any(
        "tests/docs" in tok or "test_integration_guide" in tok for tok in targets
    ), f"guide block targets doc-command suite: {targets}"


def test_module_imports_are_at_top() -> None:
    """T11 (AC-3): all top-level imports appear before the first non-import statement (no E402)."""
    # Arrange
    source = Path(__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    # Act
    first_code_idx: int | None = None
    late_imports: list[int] = []
    for idx, node in enumerate(tree.body):
        is_docstring = (
            idx == 0
            and isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        )
        is_import = isinstance(node, (ast.Import, ast.ImportFrom))
        if is_docstring:
            continue
        if first_code_idx is None:
            if not is_import:
                first_code_idx = idx
        elif is_import:
            late_imports.append(node.lineno)
    # Assert
    assert late_imports == [], f"late top-level imports at lines: {late_imports}"


# ---------------------------------------------------------------------------
# Gauntlet 166eeb33.1.3 — platform-aware pairing, clip order, dependency prose
# ---------------------------------------------------------------------------


def test_posix_clip_blocks_use_platform_linux() -> None:
    # Arrange
    text = guide_path().read_text(encoding="utf-8")
    # Act
    blocks = posix_clip_blocks(text)
    # Assert
    assert len(blocks) == 8
    for block in blocks:
        assert "--platform linux" in block.body, f"missing --platform linux in {block.heading!r}"
        assert "--platform windows" not in block.body, (
            f"unexpected --platform windows in POSIX block {block.heading!r}"
        )


def test_powershell_clip_blocks_use_platform_windows() -> None:
    # Arrange
    text = guide_path().read_text(encoding="utf-8")
    # Act
    blocks = powershell_clip_blocks(text)
    # Assert
    assert len(blocks) == 8
    for block in blocks:
        assert "--platform windows" in block.body, f"missing --platform windows in {block.heading!r}"


def test_clip_blocks_are_ordered_01_to_07_then_10() -> None:
    # Arrange
    text = guide_path().read_text(encoding="utf-8")
    expected = [
        "clip_01_blackbox",
        "clip_02_ttic_setup",
        "clip_03_mcp_setup",
        "clip_04_achievement",
        "clip_05_twist",
        "clip_06_undo_gameover",
        "clip_07_package_tour",
        "clip_10_concurrency",
    ]
    # Act
    modules: list[str] = []
    for block in posix_clip_blocks(text):
        match = re.search(r"scripts\.(clip_[0-9a-z_]+)", block.body)
        assert match is not None, f"no clip module in block {block.heading!r}"
        modules.append(match.group(1))
    # Assert
    assert modules == expected


def test_pairing_accepts_platform_token_difference() -> None:
    # Arrange
    fragment = (
        "## Clip 01\n\n"
        "```bash\n"
        "cd demos/2048game/taketurn-demo\n"
        "poetry run python -m scripts.clip_01_blackbox --platform linux\n"
        "```\n\n"
        "```powershell\n"
        "cd demos/2048game/taketurn-demo\n"
        "poetry run python -m scripts.clip_01_blackbox --platform windows\n"
        "```\n"
    )
    # Act
    violations = find_unpaired_blocks(fragment)
    # Assert
    assert violations == []


def test_linux_platform_request_on_windows_raises_platform_mismatch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    monkeypatch.setattr(sys, "platform", "win32")
    # Act / Assert
    with pytest.raises(HarnessConfigError) as excinfo:
        load_config(platform="linux")
    assert excinfo.value.reason == "platform_mismatch"


def test_guide_has_no_completion_judgment_section() -> None:
    # Arrange
    text = guide_path().read_text(encoding="utf-8")
    # Act
    headings = [
        line.lstrip("#").strip() for line in text.splitlines() if line.lstrip().startswith("#")
    ]
    # Assert
    assert "Completion Judgment" not in headings


def test_guide_dependency_prose_matches_requirements_instrumentation() -> None:
    # Arrange
    text = guide_path().read_text(encoding="utf-8")
    manifest = (repo_root() / "demos/2048game/requirements-instrumentation.txt").read_text(
        encoding="utf-8"
    )
    # Act
    specifiers = [
        line.split(";", 1)[0].strip()
        for line in manifest.splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    # Assert
    assert specifiers
    for spec in specifiers:
        assert spec in text, f"missing manifest specifier {spec!r} in integration-guide.md"
    assert "requirements-spike.txt" not in text
    assert "pins `mcp==2.2.0`" not in text