# TD-GP2-2 per-file dispositions (verified 2026-12-16 at HEAD 93889a3)

## ca74e09 files — JUSTIFIED, kept tracked

`git show ca74e09 --stat` shows the commit touched 5 paths; none is an
out-of-scope dump or generated artifact:

- `.gitignore` — TakeTurn runtime storage-dir ignores (hygiene itself).
- `demos/2048game/taketurn-demo/spikes/s2_blackbox_attach.py` — in-scope
  throwaway spike source (retires with Phase 9 cleanup per TD-S3), not a
  committed artifact.
- `demos/2048game/taketurn-demo/tests/spikes/test_dr007_remediation_red.py` —
  in-scope red-phase remediation test (59-line fix round).
- `demos/2048game/taketurn-demo/tests/spikes/test_s3_server.py` — 1-line
  cleanup in an in-scope spike test.
- `demos/2048game/taketurn-demo/tests/spikes/test_secret_scan.py` — 1-line
  cleanup in an in-scope spike test.

These are landed, reviewed harness-side source edits (not `src/game`, not
`src/instrumentation`), consistent with the Sprint 4 review-gate waiver
("WAIVED, not reverted"). Reverting would discard reviewed work. KEPT.

## Tracked evidence JSON — UNTRACKED + gitignored

- `demos/2048game/tests/instrumentation/task-8-evidence.json` — stale Task 8
  env-leak-guard evidence artifact; no source references it (codebase symbol
  search for `task-8-evidence`: zero results). Disposition: `git rm --cached`
  plus a `.gitignore` entry, applied in the Write Artifacts step.
- `demos/2048game/reports/*.json` — `git ls-files demos/2048game/reports/`
  returns empty: nothing tracked, nothing to untrack. No action needed.
