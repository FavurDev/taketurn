"""Cross-process run inspection helper (Phase 7 Sprint 2 Task 7).

Plain stdlib-only CLI script: constructs TakeTurn against a storage root,
calls tt.runs.list() and tt.runs.load(run_id) via public names only, and
prints canonical JSON to stdout. Never imports pytest.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from taketurn import TakeTurn
from taketurn.errors import TakeTurnError
from taketurn.sequence.catalog import RunSummary
from taketurn.sequence.package import RunPackage


def project_run(pkg: RunPackage, summaries: Sequence[RunSummary]) -> dict[str, Any]:
    """Project a loaded RunPackage and catalog summaries into a JSON-serializable dict.

    Args:
        pkg: Loaded run package to project.
        summaries: Catalog list projection to include.

    Returns:
        Canonical dict with status ok, run identifiers, terminal status,
        step count, timestamps, steps, and summaries.
    """
    steps_list = [
        {
            "operation_id": step.operation_id,
            "index": step.index,
            "family": step.family,
            "verb": step.verb,
            "status": step.status,
            "error_code": step.error_code,
        }
        for step in pkg.steps
    ]
    summaries_list = [
        {
            "run_id": summary.run_id,
            "interaction_id": summary.interaction_id,
            "status": summary.status,
            "started_utc": summary.started_utc,
            "package_schema_version": summary.package_schema_version,
            "source_run_id": summary.source_run_id,
            "step_count": summary.step_count,
        }
        for summary in summaries
    ]
    return {
        "status": "ok",
        "run_id": pkg.run_id,
        "interaction_id": pkg.interaction_id,
        "terminal_status": pkg.status,
        "step_count": len(pkg.steps),
        "started_utc": pkg.started_utc,
        "ended_utc": pkg.ended_utc,
        "steps": steps_list,
        "summaries": summaries_list,
    }


def format_error(exc: Exception) -> dict[str, Any]:
    """Format an exception into a canonical JSON-serializable error response.

    Args:
        exc: Exception to format.

    Returns:
        Dict with status error, error_class, error_code, and message.
    """
    return {
        "status": "error",
        "error_class": type(exc).__name__,
        "error_code": getattr(exc, "code", None),
        "message": str(exc),
    }


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint: parse args, list and load run via TakeTurn facade, print JSON.

    Args:
        argv: Optional argument list; defaults to sys.argv[1:].

    Returns:
        Exit code 0 on success, 1 on domain error, 2 on invocation error.
    """
    if argv is None:
        args = sys.argv[1:]
    else:
        args = list(argv)
    if len(args) < 2:
        usage_error = {
            "status": "error",
            "error_class": "UsageError",
            "error_code": "CLI-USAGE",
            "message": "Usage: list_load_run.py <storage_root> <run_id>",
        }
        sys.stdout.write(json.dumps(usage_error) + "\n")
        return 2
    storage_root_str = args[0]
    target_run_id = args[1]
    storage_path = Path(storage_root_str).resolve()
    try:
        tt = TakeTurn(storage_root=storage_path)
        summaries = tt.runs.list()
        pkg = tt.runs.load(target_run_id)
        output_data = project_run(pkg, summaries)
        sys.stdout.write(json.dumps(output_data, indent=2) + "\n")
        return 0
    except TakeTurnError as exc:
        error_data = format_error(exc)
        sys.stdout.write(json.dumps(error_data, indent=2) + "\n")
        return 1
    except Exception as exc:
        error_data = format_error(exc)
        sys.stdout.write(json.dumps(error_data, indent=2) + "\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
