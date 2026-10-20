"""Throwaway Task 5 helper: sha256 over the retained Phase 2 exit evidence lines.

Not a product utility. Run once via the project toolchain; the digest links
the acceptance_criteria_results evidence to registry://docs/phase-2-exit-report.md.
"""

import hashlib
from pathlib import Path

EVIDENCE_LINES = [
    "commit=9d35ca1b54ed4eb67ba18692dfbf409014e4f565",
    "step1=651 passed in 15.07s exit 0",
    "step1-instrumentation=240 passed in 6.03s exit 0",
    "step2-harness=53 passed exit 0",
    "mutation-dr005=2 failed, 1 passed, 43 deselected exit 1 then reverted",
    "mutation-flag=1 failed, 6 passed exit 1 then reverted",
    "status-after-revert=empty",
    "step4-frozen-diff=single guarded main.py hunk only",
    "out-of-scope-files=unstaged",
    "failed-gates=none",
]

if __name__ == "__main__":
    digest = hashlib.sha256("\n".join(EVIDENCE_LINES).encode("utf-8")).hexdigest()
    print(digest)
    obs = Path(__file__).with_name("phase2_exit_observations.json").read_bytes()
    print(hashlib.sha256(obs).hexdigest())
