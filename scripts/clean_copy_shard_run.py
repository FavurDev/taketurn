# Throwaway evidence helper (Phase 2 Sprint 5) — not a product utility
"""Bounded clean-copy shard runner for the SOW clean_test stage.

Reproduces `poetry run pytest tests/` on a clean copy (tracked files only
via `git ls-files`) in per-shard slices, each finishing under the 120s
command cap. Stdlib only. Not a product utility.

Usage (each a separate bounded invocation):
  poetry run python scripts/clean_copy_shard_run.py --setup
  poetry run python scripts/clean_copy_shard_run.py --list-shards
  poetry run python scripts/clean_copy_shard_run.py --shard tests/unit/test_config.py

Shard JSON: tmp/clean-shards/<slug>.json with keys shard, exit_code, passed,
failed, skipped, failed_nodeids, failure_lines, duration_s.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SHARD_DIR = REPO_ROOT / "tmp" / "clean-shards"
STATE_FILE = SHARD_DIR / "copy_root.txt"
DEFAULT_COPY_ROOT = Path(tempfile.gettempdir()) / "favur-clean-shards"
SHARD_TIMEOUT_S = 100
SETUP_TIMEOUT_S = 110
COUNT_RE = re.compile(r"(\d+)\s+(passed|failed|skipped|error|deselected|xfailed|xpassed)")
FAILED_RE = re.compile(r"^FAILED\s+(\S+)\s*-\s*(.*)$")


def run(cmd: list[str], cwd: Path, timeout: int) -> tuple:
    """Run a subprocess command with a timeout.

    Args:
        cmd: Command and arguments to execute.
        cwd: Working directory for the subprocess.
        timeout: Seconds before the run is killed and reported as timed out.

    Returns:
        Tuple of (returncode, stdout, stderr, duration_s, timed_out).
    """
    print(f"[shard] $ {' '.join(str(c) for c in cmd)} (cwd={cwd})", flush=True)
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            list(cmd), cwd=str(cwd), capture_output=True, text=True, timeout=timeout
        )
        return proc.returncode, proc.stdout, proc.stderr, time.monotonic() - t0, False
    except subprocess.TimeoutExpired as exc:
        dur = time.monotonic() - t0
        out = exc.stdout if isinstance(exc.stdout, str) else ""
        err = exc.stderr if isinstance(exc.stderr, str) else ""
        return 124, out or "", (err or "") + "\n[TIMEOUT]", dur, True


def get_copy_root() -> Path:
    """Return the staged clean-copy root directory.

    Returns:
        Path recorded in the state file when valid, else the default root.
    """
    if STATE_FILE.is_file():
        p = Path(STATE_FILE.read_text(encoding="utf-8").strip())
        if p.is_dir():
            return p
    return DEFAULT_COPY_ROOT


def do_setup(copy_root: Path) -> int:
    """Stage tracked files into a clean copy and run poetry install.

    Args:
        copy_root: Destination directory for the clean copy.

    Returns:
        Exit code of the poetry install step, or 1 when staging fails.
    """
    SHARD_DIR.mkdir(parents=True, exist_ok=True)
    if copy_root.exists():
        shutil.rmtree(copy_root)
    copy_root.mkdir(parents=True)
    rc, out, err, _, _ = run(["git", "ls-files", "-z"], REPO_ROOT, SETUP_TIMEOUT_S)
    if rc != 0:
        print(f"[shard] git ls-files failed: {err[-2000:]}", flush=True)
        return 1
    files = [f for f in out.split(chr(0)) if f]
    n = 0
    for rel in files:
        src = REPO_ROOT / rel
        if src.is_dir() or not src.is_file():
            continue
        dst = copy_root / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        n += 1
    STATE_FILE.write_text(str(copy_root), encoding="utf-8")
    print(f"[shard] copied {n} tracked files to {copy_root}", flush=True)
    rc2, out2, err2, dur, _ = run(["poetry", "install"], copy_root, SETUP_TIMEOUT_S)
    print(f"[shard] poetry install exit={rc2} in {dur:.1f}s", flush=True)
    tail = (out2 + err2)[-2000:]
    if tail.strip():
        print(f"[shard] install-tail: {tail}", flush=True)
    return rc2


def list_shards() -> list:
    """List available pytest shard paths.

    Returns:
        Sorted shard paths for test directories and top-level test files.
    """
    tests = REPO_ROOT / "tests"
    shards = sorted(
        p.relative_to(REPO_ROOT).as_posix()
        for p in tests.iterdir()
        if p.is_dir() and not p.name.startswith("__")
    )
    files = sorted(p.relative_to(REPO_ROOT).as_posix() for p in tests.glob("test_*.py"))
    return shards + files


def slug(s: str) -> str:
    """Convert a shard path to a filename-safe slug.

    Args:
        s: Shard path to sanitize.

    Returns:
        Sanitized slug with non-alphanumerics replaced by dashes.
    """
    return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-")


def parse_output(
    shard: str, rc: int, stdout: str, stderr: str, duration_s: float, timed_out: bool
) -> dict:
    """Parse pytest output into the shard JSON schema.

    Args:
        shard: Shard path that was executed.
        rc: Pytest process exit code.
        stdout: Captured standard output.
        stderr: Captured standard error.
        duration_s: Wall-clock duration in seconds.
        timed_out: Whether the shard hit the timeout.

    Returns:
        Dict with shard, exit_code, passed, failed, skipped,
        failed_nodeids, failure_lines, duration_s, and timed_out.
    """
    text = stdout + "\n" + stderr
    passed = failed = skipped = 0
    last = ""
    for line in text.splitlines():
        mm = COUNT_RE.findall(line)
        if mm and ("passed" in line or "failed" in line or "error" in line):
            last = line
    if last:
        for num, kind in COUNT_RE.findall(last):
            if kind == "passed":
                passed = int(num)
            elif kind == "failed":
                failed = int(num)
            elif kind == "skipped":
                skipped = int(num)
    nodeids: list = []
    flines: list = []
    for line in text.splitlines():
        fm = FAILED_RE.match(line.strip())
        if fm:
            nodeids.append(fm.group(1))
            flines.append(line.strip())
    if timed_out:
        flines.append(f"TIMEOUT after {SHARD_TIMEOUT_S}s")
    return {
        "shard": shard,
        "exit_code": rc,
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "failed_nodeids": nodeids,
        "failure_lines": flines,
        "duration_s": round(duration_s, 1),
        "timed_out": timed_out,
    }


def do_shard(shard: str) -> int:
    """Run one pytest shard in the clean copy and write its JSON result.

    Args:
        shard: Shard path to run with pytest.

    Returns:
        0 on completion (result in JSON), 2 when the clean copy is missing.
    """
    copy_root = get_copy_root()
    if not copy_root.is_dir():
        print(f"[shard] clean copy missing at {copy_root}; run --setup first", flush=True)
        return 2
    SHARD_DIR.mkdir(parents=True, exist_ok=True)
    rc, out, err, dur, timed_out = run(
        ["poetry", "run", "pytest", shard, "-q", "-rf", "-p", "no:cacheprovider"],
        copy_root,
        SHARD_TIMEOUT_S,
    )
    summary = parse_output(shard, rc, out, err, dur, timed_out)
    dest = SHARD_DIR / (slug(shard) + ".json")
    dest.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(
        f"[shard] {shard}: exit={rc} passed={summary['passed']} "
        f"failed={summary['failed']} skipped={summary['skipped']} "
        f"in {dur:.1f}s -> {dest}",
        flush=True,
    )
    for fl in summary["failure_lines"][:20]:
        print(f"[shard]   {fl}", flush=True)
    return 0


def main(argv: list | None = None) -> int:
    """Parse CLI flags and dispatch setup, listing, or shard runs.

    Args:
        argv: Argument list, or None to use sys.argv.

    Returns:
        Process exit code for the requested action.
    """
    ap = argparse.ArgumentParser(description="Throwaway clean-copy shard runner.")
    ap.add_argument("--setup", action="store_true")
    ap.add_argument("--list-shards", action="store_true")
    ap.add_argument("--shard", default=None)
    ap.add_argument("--copy-root", default=str(DEFAULT_COPY_ROOT))
    args = ap.parse_args(argv)
    if args.list_shards:
        for s in list_shards():
            print(s, flush=True)
        return 0
    if args.setup:
        return do_setup(Path(args.copy_root))
    if args.shard:
        return do_shard(args.shard)
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
