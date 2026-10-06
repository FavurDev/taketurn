"""Phase 9 lifecycle transcript tool (Sprint 4 Task 1).

Headless driver that executes the seven TTIC lifecycle rows
plus the workflow_9 reference integration and writes
``visual-proof/phase-9/lifecycle-transcript.json`` atomically. Never imports
or spawns pytest.
"""

# CHANGELOG: Phase 9 Sprint 4 - Phase 9 lifecycle transcript capture tool (commits 52b5662/0fabad6).

from __future__ import annotations

import argparse
import io
import json
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import redirect_stdout
from pathlib import Path
from typing import Any, cast

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

SCHEMA = "taketurn.phase9.transcript/1"
GENERATED_BY = "tools/capture_phase9_transcript.py"
DEFAULT_OUTPUT = "visual-proof/phase-9/lifecycle-transcript.json"
REDACTED = "[REDACTED_TOKEN]"
LIMITED_FALLBACK_REASON = "toolchain not found"

RowRunner = Callable[[], Sequence["LifecycleOutcome | Mapping[str, Any]"]]
WorkflowRunner = Callable[[], "tuple[int, str | None]"]

from taketurn.regression.lifecycle_models import (
    STATUS_ENVIRONMENT_LIMITED,
    STATUS_FAIL,
    LifecycleOutcome,
    LifecycleRow,
)


def redact_tokens(text: str, tokens: Sequence[str]) -> str:
    """Replace every occurrence of each known token with a placeholder.

    Args:
        text: Text to sanitize.
        tokens: Token strings to redact.

    Returns:
        Sanitized text with tokens replaced by ``[REDACTED_TOKEN]``.
    """
    if not text or not tokens:
        return text
    sanitized = text
    for token in tokens:
        if token and token in sanitized:
            sanitized = sanitized.replace(token, REDACTED)
    return sanitized


def _redact_value(value: Any, tokens: Sequence[str]) -> Any:
    """Recursively redact token strings inside JSON-like structures.

    Args:
        value: JSON-like value to sanitize.
        tokens: Token strings to redact.

    Returns:
        Sanitized value with the same shape.
    """
    if isinstance(value, str):
        return redact_tokens(value, tokens)
    if isinstance(value, Mapping):
        return {key: _redact_value(item, tokens) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact_value(item, tokens) for item in value]
    return value


def atomic_write_transcript(output_path: Path, record: Mapping[str, Any]) -> None:
    """Atomically write serialized JSON to disk via a sibling temp file.

    Args:
        output_path: Destination transcript path.
        record: JSON-serializable transcript mapping.

    Raises:
        OSError: If the write or rename fails; the temp file is removed
            and any pre-existing destination is left untouched.
    """
    parent = output_path.parent
    parent.mkdir(parents=True, exist_ok=True)
    temp_path = parent / f"{output_path.name}.tmp.{os.getpid()}"
    payload = json.dumps(record, indent=2, ensure_ascii=False)
    try:
        with open(temp_path, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, output_path)
    except Exception:
        try:
            if temp_path.exists():
                temp_path.unlink()
        except OSError:
            pass
        raise


def _adapt_spec_row(raw: Mapping[str, Any]) -> LifecycleRow:
    """Adapt a raw LIFECYCLE_ROWS dict into a typed LifecycleRow.

    Args:
        raw: Raw spec-row mapping with keys ``language``,
            ``fixture_dir``, ``launch``, ``toolchain``, ``valid_tool``,
            ``valid_args`` (mapping with ``a`` and ``b``), ``invalid_tool``,
            ``invalid_args``, and ``expected_error_code``.

    Returns:
        Typed LifecycleRow with tools_expected fixed to {"echo", "add"}.
    """
    valid_args = dict(cast(dict[str, Any], raw["valid_args"]))
    total = int(valid_args["a"]) + int(valid_args["b"])
    return LifecycleRow(
        language=str(raw["language"]),
        fixture_dir=Path(str(raw["fixture_dir"])),
        launch=tuple(str(part) for part in cast(Sequence[str], raw["launch"])),
        toolchain=str(raw["toolchain"]),
        tools_expected=frozenset({"echo", "add"}),
        valid_call=(str(raw["valid_tool"]), valid_args, {"sum": total}),
        invalid_call=(
            str(raw["invalid_tool"]),
            dict(cast(dict[str, Any], raw["invalid_args"])),
        ),
        expected_error_code=int(cast(int, raw["expected_error_code"])),
    )


def _default_runner() -> list[LifecycleOutcome]:
    """Run all LIFECYCLE_ROWS through the real lifecycle matrix harness."""
    from pathlib import Path as _Path

    from taketurn.regression.lifecycle_spec import LIFECYCLE_ROWS
    from tests.contract.lifecycle_harness import LifecycleHarnessLauncher, adapt_spec_row, run_row
    from tools.run_lifecycle_matrix import LiveTticEnvironment, probe_toolchain

    workspace_root = _Path(__file__).resolve().parents[1]
    outcomes: list[LifecycleOutcome] = []
    with LiveTticEnvironment() as (service, listener_url, loop):
        launcher = LifecycleHarnessLauncher(
            service=service,
            listener_url=listener_url,
            loop=loop,
            workspace_root=workspace_root,
        )
        for raw_row in LIFECYCLE_ROWS:
            outcomes.append(run_row(adapt_spec_row(raw_row), launcher, probe_toolchain))
    return outcomes


def _default_workflow_runner() -> tuple[int, str | None]:
    """Run the workflow_9 reference integration, capturing its run_id."""
    from examples.workflow_9_ttic_reference import main as workflow_main

    buffer = io.StringIO()
    with redirect_stdout(buffer):
        exit_code = workflow_main([])
    run_id: str | None = None
    for line in buffer.getvalue().splitlines():
        if "run_id=" in line:
            run_id = line.split("run_id=", 1)[1].strip() or None
    return (exit_code, run_id)


def _outcome_to_dict(outcome: LifecycleOutcome | Mapping[str, Any]) -> dict[str, Any]:
    """Convert an outcome record to a plain dictionary."""
    if isinstance(outcome, LifecycleOutcome):
        data = outcome.to_dict()
    elif isinstance(outcome, Mapping):
        data = {
            "language": outcome.get("language", ""),
            "status": outcome.get("status", ""),
            "steps": list(outcome.get("steps", [])),
            "reason": outcome.get("reason", ""),
        }
    else:
        raise TypeError(f"unsupported outcome type: {type(outcome).__name__}")
    steps: list[dict[str, Any]] = []
    for step in data.get("steps", []):
        to_dict = getattr(step, "to_dict", None)
        if callable(to_dict):
            steps.append(cast(dict[str, Any], to_dict()))
        elif isinstance(step, Mapping):
            steps.append(dict(step))
        else:
            steps.append({"name": str(step), "ok": False, "detail": "", "elapsed_s": 0.0})
    data["steps"] = steps
    return data


def main(
    argv: list[str] | None = None,
    *,
    runner: RowRunner | None = None,
    workflow_runner: WorkflowRunner | None = None,
    known_tokens: Sequence[str] | None = None,
) -> int:
    """Orchestrate matrix execution, workflow_9, redaction, and persistence.

    Args:
        argv: CLI args (supports --output override).
        runner: Injectable lifecycle row runner; defaults to all
            LIFECYCLE_ROWS through the real lifecycle matrix harness.
        workflow_runner: Injectable workflow_9 runner; defaults to the
            real workflow_9 reference main.
        known_tokens: Extra token strings to redact from the transcript.

    Returns:
        Exit code 0 iff no FAIL rows and workflow_9 exit code is 0, else 1.
    """
    parser = argparse.ArgumentParser(description="Capture Phase 9 lifecycle transcript.")
    parser.add_argument(
        "--output",
        default=DEFAULT_OUTPUT,
        help="Output JSON path.",
    )
    args = parser.parse_args(argv)
    active_runner = runner if runner is not None else _default_runner
    active_workflow = workflow_runner if workflow_runner is not None else _default_workflow_runner

    outcomes = list(active_runner())
    wf_exit_code, wf_run_id = active_workflow()

    tokens: list[str] = []
    env_token = os.environ.get("TAKETURN_TTIC_TOKEN", "")
    if env_token:
        tokens.append(env_token)
    if known_tokens:
        tokens.extend(t for t in known_tokens if t)

    rows: list[dict[str, Any]] = []
    for outcome in outcomes:
        data = _outcome_to_dict(outcome)
        if (
            data.get("status") == STATUS_ENVIRONMENT_LIMITED
            and not str(data.get("reason", "")).strip()
        ):
            data["reason"] = LIMITED_FALLBACK_REASON
        rows.append(_redact_value(data, tokens))

    transcript: dict[str, Any] = {
        "schema": SCHEMA,
        "generated_by": GENERATED_BY,
        "rows": rows,
        "workflow_9": {
            "exit_code": wf_exit_code,
            "run_id": _redact_value(wf_run_id, tokens),
        },
    }

    atomic_write_transcript(Path(args.output), transcript)

    for row in rows:
        reason = str(row.get("reason", "")).strip() or "ok"
        print(f"{row.get('language')}: {row.get('status')} - {reason}")
    print(f"workflow_9: exit_code={wf_exit_code}, run_id={transcript['workflow_9']['run_id']}")

    if any(row.get("status") == STATUS_FAIL for row in rows) or wf_exit_code != 0:
        return 1
    if any(row.get("status") == STATUS_ENVIRONMENT_LIMITED for row in rows):
        print("note: ENVIRONMENT_LIMITED rows do not fail this tool")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
