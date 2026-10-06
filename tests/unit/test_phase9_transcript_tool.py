"""Green-phase unit suite for the Phase 9 transcript tool (UT-9.4.1-9.4.6 + scan).

Covers the happy path, FAIL-row and workflow_9 exit-code handling, token
redaction, atomic-write failure safety, LIMITED-row reasons, and the
no-pytest AST source scan against tools/capture_phase9_transcript.py.
"""

# CHANGELOG: Phase 9 Sprint 4 - UT-9.4.1-9.4.6 unit suite for the transcript tool (commits 52b5662/0fabad6).

from __future__ import annotations

import ast
import importlib
import json
from pathlib import Path
from typing import Any

from taketurn.regression.lifecycle_models import (
    STATUS_ENVIRONMENT_LIMITED,
    STATUS_FAIL,
    STATUS_PASS,
    STEP_NAMES,
    LifecycleOutcome,
    StepVerdict,
)


def _load_tool() -> Any:
    return importlib.import_module("tools.capture_phase9_transcript")


def _ok_steps() -> tuple[StepVerdict, ...]:
    return tuple(StepVerdict(name=n, ok=True, detail="ok", elapsed_s=0.01) for n in STEP_NAMES)


def _pass_outcome(language: str) -> LifecycleOutcome:
    return LifecycleOutcome(language=language, status=STATUS_PASS, steps=_ok_steps(), reason="ok")


def _limited_row(language: str, reason: str = "toolchain not found") -> dict[str, Any]:
    return {
        "language": language,
        "status": STATUS_ENVIRONMENT_LIMITED,
        "steps": [],
        "reason": reason,
    }


def _fail_outcome(language: str) -> LifecycleOutcome:
    steps = tuple(
        StepVerdict(
            name=n,
            ok=(n != "call_ok"),
            detail=("ok" if n != "call_ok" else "call_error mismatched code"),
        )
        for n in STEP_NAMES
    )
    return LifecycleOutcome(
        language=language, status=STATUS_FAIL, steps=steps, reason="call_error mismatched code"
    )


def _seven_ok_languages() -> list[str]:
    return ["csharp", "cpp", "python", "typescript", "java", "go", "rust"]


def test_ut_941_happy_path_writes_seven_rows_and_exits_zero(tmp_path: Path) -> None:
    # Arrange
    tool = _load_tool()
    target = tmp_path / "lifecycle-transcript.json"
    outcomes: list[Any] = [_pass_outcome(lang) for lang in _seven_ok_languages()[:6]]
    outcomes.append(_limited_row("rust", "toolchain not found"))

    def fake_runner() -> list[Any]:
        return outcomes

    def fake_workflow() -> tuple[int, str | None]:
        return (0, "run-abc")

    # Act
    exit_code = tool.main(
        ["--output", str(target)], runner=fake_runner, workflow_runner=fake_workflow
    )
    # Assert
    assert exit_code == 0
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["schema"] == "taketurn.phase9.transcript/1"
    assert data["generated_by"] == "tools/capture_phase9_transcript.py"
    assert len(data["rows"]) == 7
    assert data["workflow_9"] == {"exit_code": 0, "run_id": "run-abc"}
    limited = [r for r in data["rows"] if r["status"] == STATUS_ENVIRONMENT_LIMITED]
    assert len(limited) == 1
    assert len(str(limited[0]["reason"]).strip()) > 0


def test_ut_942_fail_row_exits_one_but_transcript_written(tmp_path: Path) -> None:
    # Arrange
    tool = _load_tool()
    target = tmp_path / "lifecycle-transcript.json"
    outcomes: list[Any] = [_pass_outcome(lang) for lang in _seven_ok_languages()[:6]]
    outcomes.append(_fail_outcome("rust"))

    def fake_runner() -> list[Any]:
        return outcomes

    def fake_workflow() -> tuple[int, str | None]:
        return (0, "run-123")

    # Act
    exit_code = tool.main(
        ["--output", str(target)], runner=fake_runner, workflow_runner=fake_workflow
    )
    # Assert
    assert exit_code == 1
    assert target.exists()
    data = json.loads(target.read_text(encoding="utf-8"))
    fails = [r for r in data["rows"] if r["status"] == STATUS_FAIL]
    assert len(fails) >= 1
    assert "call_error mismatched code" in str(fails[0].get("reason", ""))


def test_ut_943_workflow_exit_2_records_exit_code(tmp_path: Path) -> None:
    # Arrange
    tool = _load_tool()
    target = tmp_path / "lifecycle-transcript.json"

    def fake_runner() -> list[Any]:
        return [_pass_outcome(lang) for lang in _seven_ok_languages()]

    def fake_workflow() -> tuple[int, str | None]:
        return (2, None)

    # Act
    exit_code = tool.main(
        ["--output", str(target)], runner=fake_runner, workflow_runner=fake_workflow
    )
    # Assert
    assert exit_code == 1
    assert target.exists()
    data = json.loads(target.read_text(encoding="utf-8"))
    assert data["workflow_9"]["exit_code"] == 2
    assert data["workflow_9"]["run_id"] is None


def test_ut_944_token_redaction_enforced(tmp_path: Path) -> None:
    # Arrange
    tool = _load_tool()
    target = tmp_path / "lifecycle-transcript.json"
    token = "secret_token_xyz_987654321"
    steps = tuple(
        StepVerdict(
            name=n, ok=True, detail=(f"Connection with {token} refused" if n == "connect" else "ok")
        )
        for n in STEP_NAMES
    )
    outcomes: list[Any] = [_pass_outcome(lang) for lang in _seven_ok_languages()[:6]]
    outcomes.append(LifecycleOutcome(language="rust", status=STATUS_PASS, steps=steps, reason="ok"))

    def fake_runner() -> list[Any]:
        return outcomes

    def fake_workflow() -> tuple[int, str | None]:
        return (0, "run-clean")

    # Act
    tool.main(
        ["--output", str(target)],
        runner=fake_runner,
        workflow_runner=fake_workflow,
        known_tokens=[token],
    )
    # Assert
    raw = target.read_text(encoding="utf-8")
    assert token not in raw
    assert "[REDACTED_TOKEN]" in raw


def test_ut_945_atomic_write_preserves_prior_file(tmp_path: Path, monkeypatch: Any) -> None:
    # Arrange
    tool = _load_tool()
    target = tmp_path / "lifecycle-transcript.json"
    prior = b'{"original": "data"}'
    target.write_bytes(prior)
    import json as json_module

    real_dumps = json_module.dumps

    def boom(*args: Any, **kwargs: Any) -> str:
        raise OSError("Disk write simulated fault")

    monkeypatch.setattr(json_module, "dumps", boom)

    def fake_runner() -> list[Any]:
        return [_pass_outcome(lang) for lang in _seven_ok_languages()]

    def fake_workflow() -> tuple[int, str | None]:
        return (0, "run-abc")

    # Act
    raised = False
    try:
        tool.main(["--output", str(target)], runner=fake_runner, workflow_runner=fake_workflow)
    except OSError:
        raised = True
    finally:
        monkeypatch.setattr(json_module, "dumps", real_dumps)
    # Assert
    assert raised is True
    assert target.read_bytes() == prior
    leftovers = [p for p in tmp_path.iterdir() if ".tmp." in p.name]
    assert leftovers == []


def test_ut_946_limited_rows_carry_non_empty_reason(tmp_path: Path) -> None:
    # Arrange
    tool = _load_tool()
    target = tmp_path / "lifecycle-transcript.json"

    def fake_runner() -> list[Any]:
        return [
            _limited_row("go", "toolchain go not found"),
            _limited_row("rust", "toolchain cargo not found"),
        ]

    def fake_workflow() -> tuple[int, str | None]:
        return (0, "run-abc")

    # Act
    tool.main(["--output", str(target)], runner=fake_runner, workflow_runner=fake_workflow)
    # Assert
    data = json.loads(target.read_text(encoding="utf-8"))
    limited = [r for r in data["rows"] if r["status"] == STATUS_ENVIRONMENT_LIMITED]
    assert len(limited) == 2
    for row in limited:
        assert len(str(row.get("reason", "")).strip()) > 0


def test_m001_stdout_workflow_run_id_redacted(tmp_path: Path, capsys: Any) -> None:
    # Arrange
    tool = _load_tool()
    target = tmp_path / "lifecycle-transcript.json"
    secret_token = "secret_token_workflow_run_id_9999"
    raw_run_id = "run-" + secret_token

    def fake_runner() -> list[Any]:
        return [_pass_outcome(lang) for lang in _seven_ok_languages()]

    def fake_workflow() -> tuple[int, str | None]:
        return (0, raw_run_id)

    # Act
    exit_code = tool.main(
        ["--output", str(target)],
        runner=fake_runner,
        workflow_runner=fake_workflow,
        known_tokens=[secret_token],
    )
    # Assert
    assert exit_code == 0
    stdout_text = capsys.readouterr().out
    assert secret_token not in stdout_text
    assert "[REDACTED_TOKEN]" in stdout_text
    assert "workflow_9: exit_code=0, run_id=run-[REDACTED_TOKEN]" in stdout_text
    file_content = target.read_text(encoding="utf-8")
    assert secret_token not in file_content
    assert "[REDACTED_TOKEN]" in file_content


def test_m002_atomic_write_unlinks_temp_on_os_replace_failure(
    tmp_path: Path, monkeypatch: Any
) -> None:
    # Arrange
    tool = _load_tool()
    target = tmp_path / "lifecycle-transcript.json"
    prior = b'{"untouched": true}'
    target.write_bytes(prior)

    def fault_injection_replace(source_path: Any, target_path: Any) -> None:
        assert Path(str(source_path)).exists()
        raise OSError("Simulated atomic replace failure on disk")

    monkeypatch.setattr(tool.os, "replace", fault_injection_replace)

    def fake_runner() -> list[Any]:
        return [_pass_outcome(lang) for lang in _seven_ok_languages()]

    def fake_workflow() -> tuple[int, str | None]:
        return (0, "run-safe")

    # Act
    error_raised = False
    try:
        tool.main(["--output", str(target)], runner=fake_runner, workflow_runner=fake_workflow)
    except OSError:
        error_raised = True
    # Assert
    assert error_raised is True
    assert target.read_bytes() == prior
    leftover_temps = [p for p in tmp_path.iterdir() if ".tmp." in p.name]
    assert leftover_temps == []


def test_no_pytest_invocation_in_tool_source() -> None:
    # Arrange
    path = Path(__file__).resolve().parent.parent.parent / "tools" / "capture_phase9_transcript.py"
    # Act
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    violations: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "pytest" or alias.name.startswith("pytest."):
                    violations.append(f"pytest import at line {node.lineno}")
        if isinstance(node, ast.ImportFrom) and (
            node.module == "pytest"
            or (node.module is not None and node.module.startswith("pytest."))
        ):
            violations.append(f"pytest from-import at line {node.lineno}")
        if isinstance(node, ast.Call):
            func = node.func
            name = ""
            if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
                name = func.value.id + "." + func.attr
            elif isinstance(func, ast.Name):
                name = func.id
            if name in (
                "subprocess.run",
                "subprocess.Popen",
                "subprocess.call",
                "subprocess.check_call",
                "subprocess.check_output",
                "os.system",
                "os.popen",
            ):
                for arg in node.args:
                    texts: list[str] = []
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        texts.append(arg.value)
                    if isinstance(arg, ast.List | ast.Tuple):
                        for elt in arg.elts:
                            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                                texts.append(elt.value)
                    for text in texts:
                        if "pytest" in text:
                            violations.append(f"pytest subprocess at line {node.lineno}")
    # Assert
    assert violations == []
