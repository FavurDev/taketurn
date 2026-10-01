"""Red-phase suite for the Phase 5 transcript tool (Sprint 4 Task 8, TEST 1..8)."""

from __future__ import annotations

import ast
import asyncio
import importlib.util
import sys
import threading
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest import mock

import pytest

from tests.contract.launcher import FixtureLauncher
from tests.contract.suite import MatrixRow, StepOutcome

pytestmark = [pytest.mark.contract]

TOOL_PATH = Path(__file__).resolve().parent.parent.parent / "tools" / "capture_phase5_transcript.py"
LANGUAGES = ["python", "typescript", "csharp", "cpp", "java", "go", "rust"]


def _load_tool() -> ModuleType:
    # Arrange helper: path-stable import; red phase raises FileNotFoundError.
    if not TOOL_PATH.exists():
        raise FileNotFoundError(f"Transcript tool not yet implemented: {TOOL_PATH}")
    spec = importlib.util.spec_from_file_location("capture_phase5_transcript", TOOL_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["capture_phase5_transcript"] = module
    spec.loader.exec_module(module)
    return module


def test_transcript_tool_functional_execution(tmp_path: Path) -> None:
    # Arrange
    try:
        tool = _load_tool()
    except FileNotFoundError as exc:
        pytest.fail(f"RED: tool absent: {exc}")
    target = tmp_path / "contract-transcript.md"
    # Act
    exit_code = tool.main(["--output", str(target)])
    # Assert
    assert exit_code == 0
    text = target.read_text(encoding="utf-8")
    assert "| Language | Verdict | Toolchain | Tools Listed | Call Result | Disconnect |" in text
    for lang in LANGUAGES:
        assert lang in text
    assert "echo_matched: True" in text


def test_matrix_row_environment_limited_requires_rerun_instructions() -> None:
    # Arrange
    language, toolchain = "rust", None
    verdict: MatrixRow = MatrixRow(
        language=language,
        toolchain=toolchain,
        verdict="ENVIRONMENT_LIMITED",
        rerun_instructions="Install rustc and cargo via rustup",
    )
    # Act & Assert: None rerun raises
    with pytest.raises(ValueError):
        MatrixRow(
            language=language,
            toolchain=toolchain,
            verdict="ENVIRONMENT_LIMITED",
            rerun_instructions=None,
        )
    # Act & Assert: whitespace-only rerun raises
    with pytest.raises(ValueError):
        MatrixRow(
            language=language,
            toolchain=toolchain,
            verdict="ENVIRONMENT_LIMITED",
            rerun_instructions="   ",
        )
    # Act & Assert: valid rerun succeeds
    assert verdict.verdict == "ENVIRONMENT_LIMITED"


def test_no_nested_pytest_in_transcript_tool_or_tests() -> None:
    # Arrange
    if not TOOL_PATH.exists():
        pytest.skip(f"RED: tool absent, AST audit deferred: {TOOL_PATH}")
    # Act
    tree = ast.parse(TOOL_PATH.read_text(encoding="utf-8"))
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = (
                [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
            )
            if any("pytest" in n for n in names):
                violations.append(f"pytest import at line {node.lineno}")
        if isinstance(node, ast.Call):
            func = node.func
            name = ""
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                name = func.value.id + "." + func.attr
            elif isinstance(func, ast.Name):
                name = func.id
            if name == "pytest.main":
                violations.append(f"pytest.main at line {node.lineno}")
            if name.startswith("subprocess.") or name in ("os.system", "os.popen"):
                for arg in list(node.args) + [k.value for k in node.keywords]:
                    vals: list[str] = []
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        vals = [arg.value]
                    elif isinstance(arg, (ast.List, ast.Tuple)):
                        vals = [
                            e.value
                            for e in arg.elts
                            if isinstance(e, ast.Constant) and isinstance(e.value, str)
                        ]
                    if any("pytest" in v for v in vals):
                        violations.append(f"subprocess pytest at line {node.lineno}")
    # Assert
    assert violations == [], f"Nested pytest violations: {violations}"


def test_matrix_row_honest_environment_limited_degradation() -> None:
    # Arrange
    try:
        tool = _load_tool()
    except FileNotFoundError as exc:
        pytest.fail(f"RED: tool absent: {exc}")
    # Act
    with mock.patch.object(tool, "probe_toolchain", return_value=(False, None)):
        row = tool.capture_matrix_row("csharp")
    # Assert
    assert row.verdict == "ENVIRONMENT_LIMITED"
    assert isinstance(row.rerun_instructions, str) and row.rerun_instructions.strip() != ""
    assert "dotnet" in row.rerun_instructions.lower() or "csharp" in row.rerun_instructions.lower()
    assert all(s.status == "SKIPPED" for s in row.steps)


@pytest.mark.asyncio
async def test_mcp_equivalence_capture_asserts_echo_match() -> None:
    # Arrange
    try:
        tool = _load_tool()
    except FileNotFoundError as exc:
        pytest.fail(f"RED: tool absent: {exc}")
    # Act
    outcome = await tool.capture_mcp_equivalence()
    # Assert
    assert outcome.echo_matched is True
    assert outcome.mcp_echo == outcome.ttic_echo


def test_markdown_rendering_contains_all_seven_languages(tmp_path: Path) -> None:
    # Arrange
    try:
        tool = _load_tool()
    except FileNotFoundError as exc:
        pytest.fail(f"RED: tool absent: {exc}")
    rows: list[MatrixRow] = []
    for i, lang in enumerate(LANGUAGES):
        if i % 2 == 0:
            rows.append(
                MatrixRow(
                    language=lang,
                    toolchain=f"{lang}-toolchain",
                    verdict="PASS",
                    steps=(StepOutcome(step_id="echo", status="PASS"),),
                )
            )
        else:
            rows.append(
                MatrixRow(
                    language=lang,
                    toolchain=None,
                    verdict="ENVIRONMENT_LIMITED",
                    rerun_instructions=f"Install {lang} toolchain",
                    steps=(StepOutcome(step_id="connect", status="SKIPPED"),),
                )
            )
    mcp_result = tool.McpEquivalenceResult(echo_matched=True, mcp_echo="test", ttic_echo="test")
    # Act
    text = tool.render_markdown_transcript(rows, mcp_result)
    # Assert
    for lang in LANGUAGES:
        assert lang in text
    assert "## MCP 2026-07-28 Equivalence Block" in text


def test_transcript_tool_exits_nonzero_on_fail_verdict(tmp_path: Path) -> None:
    # Arrange
    try:
        tool = _load_tool()
    except FileNotFoundError as exc:
        pytest.fail(f"RED: tool absent: {exc}")
    fail_row = MatrixRow(
        language="python",
        toolchain="py",
        verdict="FAIL",
        steps=(StepOutcome(step_id="echo", status="FAIL"),),
    )
    # Act
    with mock.patch.object(tool, "capture_all_matrix_rows", return_value=[fail_row]):
        exit_code = tool.main(["--output", str(tmp_path / "out.md")])
    # Assert
    assert exit_code == 1


@pytest.mark.asyncio
async def test_transcript_tool_bounded_teardown_on_cancelled_task() -> None:
    # Arrange: drive the real capture path with a hanging launcher + stop spy.
    try:
        tool = _load_tool()
    except FileNotFoundError as exc:
        pytest.fail(f"RED: tool absent: {exc}")
    from tests.contract import launcher as launcher_mod

    stop_calls: list[bool] = []
    # TD-604: the simulated hang must release its executor thread when the
    # test ends. A raw time.sleep(3600) keeps the asyncio.to_thread worker
    # (non-daemon `asyncio_0`) blocked for an hour, hanging interpreter
    # shutdown long after the suite summary. Block on an event the test
    # signals in `finally` instead (30s fallback keeps it bounded if the
    # signal path itself fails).
    _hang_over = threading.Event()

    def _hanging_launch(
        self: FixtureLauncher,
        fixture_dir: Path,
        env_vars: dict[str, str],
        timeout_override: float | None = None,
    ) -> Any:
        _hang_over.wait(timeout=30.0)
        raise AssertionError("unreachable: hang released by test teardown")

    class _StopSpy:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        async def start(self) -> Any:
            return await self._inner.start()

        async def stop(self) -> Any:
            stop_calls.append(True)
            return await self._inner.stop()

    import taketurn.instrument.ttic.listener as listener_mod

    real_listener_cls = listener_mod.TticListener

    def _spy_factory(*args: Any, **kwargs: Any) -> _StopSpy:
        return _StopSpy(real_listener_cls(*args, **kwargs))

    # Act: outer bound forces cancellation; real finally must reap + stop.
    with (
        mock.patch.object(launcher_mod.FixtureLauncher, "launch_and_reap", _hanging_launch),
        mock.patch.object(listener_mod, "TticListener", _spy_factory),
    ):
        try:
            with pytest.raises(asyncio.TimeoutError):
                await asyncio.wait_for(tool.capture_matrix_row_async("python"), timeout=2.0)
        finally:
            # TD-604: release the to_thread worker so no non-daemon
            # `asyncio_0` thread outlives the test and blocks exit.
            _hang_over.set()
    # Assert: listener.stop awaited and no stray tasks left behind.
    assert stop_calls, "listener.stop was not awaited during teardown"
    pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task() and not t.done()]
    assert pending == []
