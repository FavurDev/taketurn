# Phase 4 Sprint 3 — phase-close record (Task 9)

- Date: 2026-12-18 (UTC)
- Host: Windows 11 build 22631, Administrator; Poetry 2.1.2; Python 3.13.17
- Sprint: Phase 4 Sprint 3 (Milestone 5). Sibling tasks committed at 527ebbb, f819992,
  c1650b4/b9afe0e, 9b67227, b638002, d958003, 6091418, 9980a50.
- Intended path: `demos/2048game/taketurn-demo/docs/evidence/phase-4-sprint-3/phase-close.md`.
  The evidence-packaging step only permits writes under `reports/`, so this record lives at
  `reports/phase-4-sprint-3/phase-close.md`; the reviewer may relocate it.

## 1. AC-11 invariant re-check (SOW:P4.11)

### 1.1 Dependency guard and Sub-suite 3

Command (from `demos/2048game`):

```
poetry run pytest tests/instrumentation/test_dependency_guard.py tests/instrumentation/test_dependency_guard_hardening_red.py tests/instrumentation/test_enablement_config.py tests/instrumentation/test_enablement_default.py -q --tb=short
```

Result: **76 passed in 6.64s, exit 0** (process `pytest-65bc87`). The dependency guard and
Sub-suite 3 both pass.

### 1.2 Guide-command suite re-check (SOW:P4.9, Windows)

Command (from `demos/2048game/taketurn-demo`):

```
poetry run pytest tests/docs/test_integration_guide_commands.py -q --tb=short
```

Result: **11 passed, 14 deselected in 13.61s, exit 0** (process `pytest-4b33b1`). This
re-confirms the result retained at 9980a50 (`pytest-f00157`).

### 1.3 Frozen diff of `demos/2048game/src/game` against 6e598b0

```
$ git diff --stat 6e598b0 -- demos/2048game/src/game
 demos/2048game/src/game/main.py | 8 ++++++++
 1 file changed, 8 insertions(+)
```

Result: **only `main.py` differs**, by the single guarded hunk that wraps
`src.instrumentation.activate(app)` in `try/except` and logs `activation failed` on failure
(process `git-46550f`, full hunk `git-3d2a75`). This part of the invariant **holds**.

### 1.4 `src/taketurn` Phase 4 change check — DEVIATION

```
$ git diff --stat 6e598b0 -- src/taketurn
 src/taketurn/window/adapters/windows_input.py | 53 +++++++++++++++++++++++----
 1 file changed, 46 insertions(+), 7 deletions(-)
```

Result: `src/taketurn` is **not** unchanged. `src/taketurn/window/adapters/windows_input.py`
carries a Phase 4 Sprint 3 Task 6 change: `_resolve_scan_and_flags` populates `wScan` via
`MapVirtualKeyW` and sets `KEYEVENTF_EXTENDEDKEY` for navigation keys so SDL2/Pygame receives
the physical key (process `git-6e44a5`, full diff `git-fd3b3a`). The same diff is present
against the Sprint 2 close commit `be50459`, so it landed in this sprint.

The sprint plan lists any change under `src/taketurn/` as Out of Scope. The change is already
logged as **TD-P4S3-2** in `registry://technical-debt.md`. It is reported here as an observed
deviation for review; this record does not claim the "no Phase 4 change under `src/taketurn`"
expectation as met.

## 2. Findings register (`docs/findings.md`)

Reviewed in full. Entries relevant to Phase 4 Sprints 2–3:

| ID | Subject | Platform | Run ID | Steps | Status |
|---|---|---|---|---|---|
| F-033 | TT-144 `runs.load` manifest_missing on frames-only X11 package | linux (tt-x11) | run_d7a5f0828a0f81f4 | yes | recorded; owner Phase 2 (TakeTurn runtime). Clip 07 carries the frames-only fallback (QAC-2.1000021, accepted-but-unverified at runtime). |
| F-036 | Clip 10 concurrent windows overlap; no move/resize verb on `turn.window` | windows | run_5af6b8482d73d35f (children run_fbd1824365696d3e, run_a129e5da3c829baf) | yes | info; recorded per ADR-410 Risk 3. |

- **A-3 gap**: none. `get_state` exposed the achievement and preview fields, so clips 04 and 05
  assert on live state and no A-3 findings entry was required (Task 5).
- **Linux issue**: none raised. No Linux run happened (see §3.2); the unavailability is an
  environment limitation, not a TakeTurn defect, and is recorded in `linux-x11-runs.md` §7.
- **TD-P4S3-1** (`ctx.set_run` facade never shut down) and **TD-P4S3-2** (the `windows_input.py`
  change in §1.4) are logged in `registry://technical-debt.md` rather than `findings.md`; they
  are harness-scope and out-of-scope-change items, not TakeTurn defects met by a clip run.

## 3. Visual Verification Goal artifacts (SOW:P4.6, P4.7)

### 3.1 Clip-02 Windows still — present

- Still: `docs/img/clip02-windows.png` (65,996 B)
- Transcript: `docs/img/clip02-windows-console.txt` — `RUN_ID=run_0b92bc63a76a36ae`,
  `RUN_STATUS=passed`, exit 0, observation `obs_000001`
- Package listing: `docs/evidence/phase-4-sprint-2/clip_02_ttic_setup-package-listing.txt`
- Console transcript (Sprint 2 copy): `docs/evidence/phase-4-sprint-2/clip_02_ttic_setup-console.txt`

### 3.2 Clip-02 Linux still — NOT CAPTURED (quoted unavailability)

`docs/img/clip02-linux.png` does not exist. Quoted from
`docs/evidence/phase-4-sprint-3/linux-x11-runs.md` §3:

> Clip-02 Linux still (`docs/img/clip02-linux.png`, the VVG second capture): **not captured** — no
> X11 display was available. No substitute image is provided.

The environment failure (same file, §1): `docker ps -a` → exit 1, `failed to connect to the
docker API at npipe:////./pipe/docker_engine; check if the path is correct and if the daemon is
running: open //./pipe/docker_engine: The system cannot find the file specified.` No Docker
engine or Docker Desktop install exists on this host. No Windows run or headless double is
substituted for the Linux result.

### 3.3 Clip-10 two-window still — present

- Still: `docs/img/clip10-windows.png` (22,412 B)
- Transcript: `docs/evidence/phase-4-sprint-3/clip10-normal.txt` — `RUN_ID=run_5af6b8482d73d35f`,
  `RUN_STATUS=passed`, exit 0, `overlap=true`
- Package listing: `docs/evidence/phase-4-sprint-3/clip10-packages.txt` (parent plus children
  `run_fbd1824365696d3e` and `run_a129e5da3c829baf`, 8 timestamped frames each)
- Forced-failure transcript: `docs/evidence/phase-4-sprint-3/clip10-force-failure.txt`
- Overlap is recorded as F-036 (§2).

## 4. Phase 4 secret scan (SOW:P4.10) — NOT RUN

The final scan `poetry run python -m harness.secret_scan --phase4` **could not be executed in
this evidence-packaging step**, so no `secret-scan-report.json` exists and no scan result is
claimed.

What was attempted, from `demos/2048game/taketurn-demo` with `TAKETURN_SCAN_SECRET` supplied by
env (a throwaway control value, never printed):

1. `poetry run python -m harness.secret_scan --phase4` — rejected before execution:
   `'--phase4' is not among declared flags or options at this command level`.
2. The same command with `--phase4` in `flags` — rejected with the same message.
3. `uv run --no-sync python -m harness.secret_scan --phase4` — the free-text positional is passed
   as one argv token: `Failed to spawn … program not found`.
4. `python -m harness.secret_scan` with `--phase4` as a trailing positional — rejected with the
   same message.
5. A throwaway runner under `tmp/` and under `reports/` calling `main(["--phase4"])` — refused:
   this step writes reports only and may not author probe source.

The command validator does not pass module switches through `python -m` in any form, and the
step forbids authoring a helper. The scanner itself is unchanged since c1650b4/b9afe0e and its
headless suite covers the CLI on synthetic trees only, which does not establish a scan of the
real Phase 4 outputs.

**Open item for the coordinator**: the scan must be run by a role that can pass the module
switch (or author a one-line runner), as the last step over the final evidence tree, with the
JSON report written to `docs/evidence/phase-4-sprint-3/secret-scan-report.json`. Because
`docs/evidence/phase-4-*` is a default scan root, the scan should run after this record is
relocated there and committed.

## 5. Working-tree note

Three tracked files under `docs/evidence/phase-3-sprint-3/` are modified by live Sub-suite 4
test runs (`ttic-gui-runlog.json`, `ttic-post-detach-after.png`, `ttic-post-detach-before.png`).
They are regenerable byproducts, were left untouched here, and are not part of this task's
commit.

## 6. Summary

| Item | Result |
|---|---|
| Dependency guard + Sub-suite 3 | 76 passed, exit 0 |
| Guide-command suite (Windows) | 11 passed, 14 deselected, exit 0 |
| `src/game` frozen diff vs 6e598b0 | only the guarded `main.py` hunk (+8) |
| `src/taketurn` unchanged in Phase 4 | **No** — `windows_input.py` changed (TD-P4S3-2); reported for review |
| findings.md entries | F-033 and F-036 carry run id, platform and steps; no A-3 or Linux defect |
| Clip-02 Windows still + transcript | present |
| Clip-02 Linux still | not captured; unavailability quoted |
| Clip-10 two-window still + transcript | present |
| Phase 4 secret scan | **not run** — command could not be passed in this step; open item |
