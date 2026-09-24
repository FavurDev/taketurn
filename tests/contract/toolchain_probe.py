"""Six-toolchain probe (Phase 5 Sprint 3 Task 6). Headless, stdlib-only."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

_TOOLCHAINS: tuple[tuple[str, list[str]], ...] = (
    ("node", ["--version"]),
    ("dotnet", ["--version"]),
    ("cmake", ["--version"]),
    ("javac", ["-version"]),
    ("go", ["version"]),
    ("cargo", ["--version"]),
)


def probe_toolchain(name: str, version_args: list[str]) -> dict[str, object]:
    """Probe one toolchain binary via shutil.which plus a version invocation."""
    path = shutil.which(name)
    if path is None:
        return {
            "status": "absent",
            "verdict": "ENVIRONMENT_LIMITED",
            "path": None,
            "version": None,
            "rerun_instructions": (
                "Install %s on the host and re-run "
                "pytest tests/contract/test_ttic_matrix.py::"
                "test_toolchain_probe_covers_all_six." % name
            ),
        }
    try:
        proc = subprocess.run(
            [path, *version_args],
            capture_output=True,
            text=True,
            timeout=15,
        )
        output = (proc.stdout or "") + (proc.stderr or "")
        version = output.strip().splitlines()[0] if output.strip() else "unknown"
        if proc.returncode != 0:
            return {
                "status": "error",
                "verdict": "ENVIRONMENT_LIMITED",
                "path": path,
                "version": version,
                "rerun_instructions": (
                    "The %s binary at %s exited %d; reinstall it and re-run "
                    "the toolchain probe test." % (name, path, proc.returncode)
                ),
            }
        return {
            "status": "present",
            "verdict": "PASS",
            "path": path,
            "version": version,
            "rerun_instructions": "",
        }
    except Exception as exc:
        return {
            "status": "error",
            "verdict": "ENVIRONMENT_LIMITED",
            "path": path,
            "version": None,
            "rerun_instructions": "Probing %s failed (%s); fix the host and re-run." % (name, exc),
        }


def run_probe(out_path: Path | str | None = None) -> dict[str, object]:
    """Probe all six toolchains and write an ADR-402-consistent report."""
    toolchains: dict[str, dict[str, object]] = {}
    for name, version_args in _TOOLCHAINS:
        toolchains[name] = probe_toolchain(name, version_args)
    report: dict[str, object] = {"total_count": 6, "toolchains": toolchains}
    resolved = Path(out_path) if out_path is not None else Path("reports/toolchain_probe.json")
    resolved.parent.mkdir(parents=True, exist_ok=True)
    resolved.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    return report


if __name__ == "__main__":
    import sys

    _out = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("reports/toolchain_probe.json")
    run_probe(_out)
    print(str(_out))
