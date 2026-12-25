"""Release integrity CLI (architecture I-8).

Thin stdlib-only wrapper over the T4 seam
``tools.release_integrity.check_release_integrity``. All check logic
lives in ``tools/release_integrity.py``; this script only parses
arguments, invokes the seam, prints the verdict JSON, and exits with the
verdict exit code (0 = agree, 1 = mismatch, 2 = unreadable input).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Check release integrity: tag, pyproject, module, "
        "CHANGELOG, dist artifacts and needs-chain agreement.",
    )
    parser.add_argument("--tag", default=None, help="Release tag (e.g. v0.0.1).")
    parser.add_argument(
        "--chain",
        default=None,
        help="Comma-separated needs-chain stages (e.g. build,integrity-check,tag,dry-run-publish).",
    )
    parser.add_argument(
        "--repo-root",
        default=None,
        help="Repository root under review (default: auto-resolve).",
    )
    parser.add_argument(
        "--require-artifacts",
        action="store_true",
        help="Fail when dist/ artifacts are absent instead of reporting ENVIRONMENT_LIMITED.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    repo_root = Path(args.repo_root).resolve() if args.repo_root else None
    chain = (
        [stage.strip() for stage in args.chain.split(",") if stage.strip()] if args.chain else None
    )
    repo_root_path = Path(__file__).resolve().parents[1]
    for path_entry in (str(repo_root_path), str(repo_root_path / "src")):
        if path_entry not in sys.path:
            sys.path.insert(0, path_entry)
    from tools.release_integrity import check_release_integrity

    verdict = check_release_integrity(
        repo_root=repo_root,
        tag=args.tag,
        chain=chain,
        require_artifacts=args.require_artifacts,
    )
    payload = {
        "tag": verdict.tag,
        "pyproject_version": verdict.pyproject_version,
        "module_version": verdict.module_version,
        "changelog_version": verdict.changelog_version,
        "agree": verdict.agree,
        "exit_code": verdict.exit_code,
        "status": verdict.status.value,
        "checks": {
            name: {
                "status": check.status.value,
                "detail": check.detail,
                "evidence": dict(check.evidence),
            }
            for name, check in verdict.checks.items()
        },
        "mismatches": list(verdict.mismatches),
    }
    print(json.dumps(payload, indent=2))
    return verdict.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
