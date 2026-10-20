"""Fix 5 baseline comparison helper (throwaway forensics, not a product utility)."""

from __future__ import annotations

import argparse
import pathlib
import re
import subprocess
import sys
import tempfile

NO_TOUCH = (
    "demos/2048game/taketurn-demo/pyproject.toml",
    "demos/2048game/tests/test_legibility_task3.py",
    "src/taketurn/",
    "demos/2048game/taketurn-demo/",
)

_SUMMARY_RE = re.compile(r"(\d+)\s+passed|(\d+)\s+failed|(\d+)\s+skipped")


def write_failure_list(ids: list[str], out: object) -> pathlib.Path:
    """Write sorted deduplicated non-empty test ids, one per line."""
    path = pathlib.Path(str(out))
    lines = sorted({i for i in ids if i})
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return path


def classify(baseline: set[str], head: set[str]) -> list[tuple[str, str]]:
    """Classify each HEAD id: pre-existing if also in baseline, else refactor-introduced."""
    return [(i, "pre-existing" if i in baseline else "refactor-introduced") for i in sorted(head)]


def extract_failures(output: str) -> list[str]:
    """Extract FAILED test ids from pytest output."""
    ids = []
    for line in output.splitlines():
        m = re.match(r"FAILED\s+(\S+)", line.strip())
        if m:
            ids.append(m.group(1))
    return sorted(set(ids))


def lint_conftest_clean(text: str) -> bool:
    """Check import block is ruff-I001 sorted: plain import random precedes the pathlib from-import."""
    if "from pathlib import Path" not in text or "import random" not in text:
        return False
    return text.index("import random") < text.index("from pathlib import Path")


def conftest_fixtures(text: str) -> set[str]:
    """Return fixture-relevant names present in conftest text."""
    found = set()
    for name in ("seeded_rng", "load_spike"):
        if name in text:
            found.add(name)
    return found


def check_no_touch(changed: list[str]) -> bool:
    """Return True when no changed path hits the no-touch exclusion list."""
    for path in changed:
        for banned in NO_TOUCH:
            if path == banned or path.startswith(banned):
                return False
    return True


def parse_summary(summary: str) -> dict[str, int]:
    """Parse passed/failed/skipped ints from a pytest summary line."""
    counts = {"passed": 0, "failed": 0, "skipped": 0}
    for m in _SUMMARY_RE.finditer(summary):
        if m.group(0).endswith("passed"):
            counts["passed"] = int(re.search(r"\d+", m.group(0)).group(0))
        elif m.group(0).endswith("failed"):
            counts["failed"] = int(re.search(r"\d+", m.group(0)).group(0))
        elif m.group(0).endswith("skipped"):
            counts["skipped"] = int(re.search(r"\d+", m.group(0)).group(0))
    return counts


def record_counts(counts: dict[str, int], out: object) -> bool:
    """Append counts line to a decision-log file."""
    path = pathlib.Path(str(out))
    line = f"passed={counts['passed']} failed={counts['failed']} skipped={counts['skipped']}\n"
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(line)
    return True


def validate_waivers(rows: list[dict], baseline: set[str], introduced: set[str]) -> bool:
    """Validate every waiver row is complete and none covers a refactor-introduced id."""
    if not rows:
        return False
    for row in rows:
        tid = row.get("test_id", "")
        if (
            not tid
            or not row.get("reason")
            or not row.get("headless_why")
            or not row.get("evidence")
        ):
            return False
        if tid in introduced:
            return False
        if tid not in baseline:
            return False
    return True


def run_suite(cwd: pathlib.Path) -> str:
    """Run the game suite headlessly, return combined output."""
    import os

    env = dict(os.environ)
    env["SDL_VIDEODRIVER"] = "dummy"
    env["SDL_AUDIODRIVER"] = "dummy"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "demos/2048game/tests/",
            "-q",
            "--tb=no",
            "-p",
            "no:cacheprovider",
        ],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        env=env,
        timeout=600,
        check=False,
    )
    return (proc.stdout or "") + "\n" + (proc.stderr or "")


def main(argv: list[str] | None = None) -> int:
    """Run baseline comparison. Returns 0/1/2/3 per blueprint."""
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", default=None)
    parser.add_argument("--head", default=None)
    args = parser.parse_args(argv)
    # Direct list mode (used by red tests T4/T5).
    if args.baseline is not None or args.head is not None:
        bset = {i for i in (args.baseline or "").split(",") if i}
        hset = {i for i in (args.head or "").split(",") if i}
        table = classify(bset, hset)
        for tid, cls in table:
            print(f"{tid} {cls}")
        pre = len([t for t in table if t[1] == "pre-existing"])
        intro = len([t for t in table if t[1] == "refactor-introduced"])
        fixed = len(bset - hset)
        print(f"pre-existing={pre} refactor-introduced={intro} fixed={fixed}")
        return 1 if intro else 0
    # Full forensics mode.
    root = pathlib.Path(__file__).resolve().parents[1]
    rev = subprocess.run(
        ["git", "rev-parse", "220a546^"], cwd=str(root), capture_output=True, text=True, check=False
    )
    if rev.returncode != 0:
        print("error: cannot resolve revision 220a546^", file=sys.stderr)
        return 2
    baseline_rev = rev.stdout.strip()
    temp_root = pathlib.Path(tempfile.mkdtemp(prefix="fix5_"))
    wt = temp_root / "baseline"
    add = subprocess.run(
        ["git", "worktree", "add", str(wt), baseline_rev],
        cwd=str(root),
        capture_output=True,
        text=True,
        check=False,
    )
    if add.returncode != 0:
        print(add.stderr, file=sys.stderr)
        return 2
    try:
        bfail = extract_failures(run_suite(wt))
        write_failure_list(bfail, temp_root / "baseline_failures.txt")
        hfail = extract_failures(run_suite(root))
        write_failure_list(hfail, temp_root / "head_failures.txt")
        table = classify(set(bfail), set(hfail))
        lines = [f"{tid} {cls}" for tid, cls in table]
        (temp_root / "classification.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
        for line in lines:
            print(line)
        intro = len([t for t in table if t[1] == "refactor-introduced"])
        print(f"worktree: {wt}")
        print(
            f"pre-existing={[t for t in table if t[1] == 'pre-existing'] and len([t for t in table if t[1] == 'pre-existing']) or 0}"
        )
        return 1 if intro else 0
    finally:
        rm = subprocess.run(
            ["git", "worktree", "remove", "--force", str(wt)],
            cwd=str(root),
            capture_output=True,
            text=True,
            check=False,
        )
        if rm.returncode != 0:
            print(f"warning: could not remove worktree {wt}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
