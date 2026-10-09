"""Throwaway Task 5 clean-venv both-shapes proof helper (not a product utility).

Shape 1 (bare): venv + bare wheel install -> import taketurn works, mcp/ttic absent.
Shape 2 (all): venv + wheel[all] install -> import taketurn, mcp, ttic extras work.
Prints per-shape exit codes; exits 0 only if both shapes pass.
"""

# CHANGELOG:
# - Phase 10 Sprint 3 remediation cycle 1 (commit 6755879): ruff-format only, no behavior change.

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
WHEEL = REPO_ROOT / "dist" / "taketurn-0.0.1-py3-none-any.whl"


def run(cmd: list[str], timeout: int = 300) -> subprocess.CompletedProcess[str]:
    print(f"[proof] $ {' '.join(cmd)}", flush=True)
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    print(f"[proof] exit={proc.returncode}", flush=True)
    if proc.stdout.strip():
        print(f"[proof] stdout-tail: {proc.stdout.strip()[-500:]}", flush=True)
    if proc.returncode != 0 and proc.stderr.strip():
        print(f"[proof] stderr-tail: {proc.stderr.strip()[-1500:]}", flush=True)
    return proc


def venv_python(venv_dir: Path) -> Path:
    if sys.platform == "win32":
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def main() -> int:
    assert WHEEL.is_file(), f"wheel missing: {WHEEL}"
    results: dict[str, int] = {}
    with tempfile.TemporaryDirectory(prefix="t5-venv-proof-") as tmp:
        tmpdir = Path(tmp)
        # Shape 1: bare
        bare = tmpdir / "venv-bare"
        r = run([sys.executable, "-m", "venv", str(bare)])
        if r.returncode != 0:
            results["shape1-venv-create"] = r.returncode
        else:
            bp = str(venv_python(bare))
            r = run([bp, "-m", "pip", "install", str(WHEEL)])
            results["shape1-pip-install"] = r.returncode
            if r.returncode == 0:
                probe = (
                    "import sys, taketurn; "
                    "print('taketurn', taketurn.__version__); "
                    "missing = [m for m in ('mcp', 'websockets', 'jsonschema') "
                    "if m in sys.modules]; "
                    "print('leaked:', missing); "
                    "sys.exit(1 if missing else 0)"
                )
                r = run([bp, "-c", probe])
                results["shape1-bare-import"] = r.returncode
        # Shape 2: all extra
        full = tmpdir / "venv-all"
        r = run([sys.executable, "-m", "venv", str(full)])
        if r.returncode != 0:
            results["shape2-venv-create"] = r.returncode
        else:
            fp = str(venv_python(full))
            r = run([fp, "-m", "pip", "install", f"{WHEEL}[all]"])
            results["shape2-pip-install"] = r.returncode
            if r.returncode == 0:
                probe = (
                    "import taketurn; "
                    "import mcp; "
                    "import websockets, jsonschema; "
                    "print('all-extra imports ok')"
                )
                r = run([fp, "-c", probe])
                results["shape2-all-import"] = r.returncode
    print("[proof] RESULTS:", results, flush=True)
    failed = {k: v for k, v in results.items() if v != 0}
    if failed:
        print(f"[proof] FAIL: {failed}", flush=True)
        return 1
    if set(results) != {
        "shape1-pip-install",
        "shape1-bare-import",
        "shape2-pip-install",
        "shape2-all-import",
    }:
        print(f"[proof] INCOMPLETE: {results}", flush=True)
        return 2
    print("[proof] BOTH SHAPES PASS", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
