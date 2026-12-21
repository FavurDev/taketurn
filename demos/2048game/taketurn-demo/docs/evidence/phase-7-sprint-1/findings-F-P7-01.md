# Phase 7 Sprint 1 — Demo Carrier Findings (`F-P7-01` .. `F-P7-02`)

Recorded during Phase 7 Sprint 1 Task 7 live Demo Carrier execution on Windows 11 desktop.
No product code, tests, or tool descriptors were modified.

---

## F-P7-01 — Clip 10 (`scripts.clip_10_concurrency`) passes live but produces no TakeTurn RunPackage for `raw --clip 10`

- **Command**:
  - Live clip: `poetry run python -m scripts.clip_10_concurrency --platform windows` (executed via `python tmp/p7_run.py tmp/p7_clip_10.json`, `process_results_id=python-4c3fd7`)
  - Export: `poetry run python -m scripts.build_clip_catalogue raw --clip 10 --run-id run_2e18e2fad7fb440f` (executed via `python tmp/p7_export_all.py`, `process_results_id=python-4ce14d`)
- **Observed output**:
  - Live clip exited `0` in `11.82s` and printed:
    - `CLIP10_WINDOWS a=Bounds(x=0, y=0, width=700, height=800, space=<CoordinateSpace.CLIENT: 'client'>) b=Bounds(x=0, y=0, width=700, height=800, space=<CoordinateSpace.CLIENT: 'client'>) overlap=true`
    - `RUN_ID=run_2e18e2fad7fb440f`
    - `RUN_STATUS=passed`
  - However, `inventory --all` reported `selected: null` (`"tier-3 disclosed gap (no resolvable candidate)"`) for clip 10, and `raw --clip 10 --run-id run_2e18e2fad7fb440f` exited `2` with:
    - `CATALOGUE=10 STEP=raw STATUS=error REASON=run_not_found RUN_ID=run_2e18e2fad7fb440f ELAPSED_S=0.0`
  - `verify --all` reported `CATALOGUE=10 STEP=verify STATUS=violations REASON=violations ELAPSED_S=0.0` (`clip 10: raw directory missing`).
- **Impact**: `clips/raw/clip-10/` cannot be exported by `RawExporter` because `clip_10_concurrency` does not persist a TakeTurn `RunPackage` loadable by `turn.runs.load(run_id)` under `.taketurn/runs/` (its `RUN_ID` is only a harness `RunRecord`).

---

## F-P7-02 — Clips 11 and 12 have no retained Phase 6 TakeTurn RunPackages on this host (director re-scope trigger)

- **Command**:
  - `poetry run python -m scripts.build_clip_catalogue inventory --all`
  - `poetry run python -m scripts.build_clip_catalogue raw --clip 11`
  - `poetry run python -m scripts.build_clip_catalogue raw --clip 12`
  - (Executed via `python tmp/p7_export_all.py`, `process_results_id=python-4ce14d`)
- **Observed output**:
  - `inventory --all` reported `selected: null` (`"tier-3 disclosed gap (no resolvable candidate)"`) for both clips 11 and 12.
  - Phase 6 Sprint 3 evidence (`docs/evidence/phase-6-sprint-3/clips-01-12-windows.json`, lines 397-437) confirms both clips 11 and 12 timed out at Favur's 600s hard visual runtime budget (`F-P6-02`) and produced `run_ids: []`.
  - Per task instructions (Item E: do not run clips 11/12; stop for those clips if retained packages are unresolvable and report as director re-scope trigger):
    - `raw --clip 11` exited `2`: `CATALOGUE=11 STEP=raw STATUS=error REASON=run_not_found ELAPSED_S=0.0`
    - `raw --clip 12` exited `2`: `CATALOGUE=12 STEP=raw STATUS=error REASON=run_not_found ELAPSED_S=0.0`
    - `verify --all` exited `1` with `clip 11: raw directory missing` and `clip 12: raw directory missing`.
- **Impact**: `clips/raw/clip-11/` and `clips/raw/clip-12/` cannot be exported from retained Phase 6 packages because none exist on this host. Director re-scope is required (e.g., running bounded 60-move-cap autoplayer captures or amending the Sprint 1 scope for clips 10-12).

---

## Fresh attempts

All ten live clip scripts (`01`, `03`, `04`, `06`, `07`, `08`, `09`, `10`, `02`, `05`) were executed once each at HEAD on the Windows 11 desktop; full per-clip commands, exit codes, elapsed times, run IDs, attempt counts, and `process_results_id` handles are retained in `docs/evidence/phase-7-sprint-1/fresh-runs.json`.

- **Clip 02 (`scripts.clip_02_ttic_setup`)**: exactly `1` bounded attempt at HEAD, passed (`exit_code=0`, `elapsed_s=49.58`, `RUN_ID=run_d021cefac90d5157`, `process_results_id=python-b5705e`).
- **Clip 05 (`scripts.clip_05_twist`)**: exactly `1` bounded attempt at HEAD, passed (`exit_code=0`, `elapsed_s=9.72`, `RUN_ID=run_1fc48652d9642641`, `process_results_id=python-83941b`).
