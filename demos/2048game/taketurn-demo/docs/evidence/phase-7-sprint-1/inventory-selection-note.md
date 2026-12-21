# Inventory Selection Note — Phase 7 Sprint 1 Task 7

Regenerated `docs/evidence/phase-7-sprint-1/run-inventory.json` via `poetry run python -m scripts.build_clip_catalogue inventory --all` (`process_results_id=python-f1df5e`, `exit_code=0`, `generated_at=2026-12-21T12:58:57.481245+00:00`) after all ten fresh clip runs completed.

Per ADR-703, `build_clip_catalogue inventory --all` selects the first candidate in lexicographical `run_id` order within tier-1 (`"tier-1 fresh passed package"`). Because multiple tier-1 fresh passed packages exist in `.taketurn/runs/` on this host, the inventory-selected `run_id` differs from the fresh HEAD run exported to `clips/raw/clip-NN/SOURCE.json` for 8 of the 9 exported clips (clip 05 matches; clip 09's second run matches). Per repair instructions, `clips/raw/` was **not** re-exported.

## Clips 01–09 Reconciliation

| Clip | Inventory-Selected `run_id` | Exported `run_id` (`clips/raw/clip-NN/SOURCE.json`) | Match | Why |
|------|-----------------------------|-----------------------------------------------------|-------|-----|
| 01 | `run_04805315591be6d8` | `run_0e3485d33fa5fdf3` | No | Both are tier-1 fresh passed packages from this session; the exported package is the fresh HEAD run (`fresh-runs.json`, `python-956723`). |
| 02 | `run_03e4f5c0b13f0917` | `run_d021cefac90d5157` | No | Both are tier-1 fresh passed packages from this session; the exported package is the single bounded fresh HEAD attempt (`fresh-runs.json`, `python-b5705e`). |
| 03 | `run_2335e9cfb65e0859` | `run_2b1fc2532d95841e` | No | Both are tier-1 fresh passed packages from this session; the exported package is the fresh HEAD run (`fresh-runs.json`, `python-2d1f10`). |
| 04 | `run_0d3c1de35a5c9c14` | `run_e5379a862ee4f1f4` | No | Both are tier-1 fresh passed packages from this session; the exported package is the fresh HEAD run (`fresh-runs.json`, `python-c90d4f`). |
| 05 | `run_1fc48652d9642641` | `run_1fc48652d9642641` | Yes | Exact match — single bounded fresh HEAD attempt (`fresh-runs.json`, `python-83941b`). |
| 06 | `run_0023f3928625762b` | `run_78e47cf68ad6da46` | No | Both are tier-1 fresh passed packages from this session; the exported package is the fresh HEAD run (`fresh-runs.json`, `python-c7917b`). |
| 07 | `run_0e54e15316916898` | `run_d9a534650e3f3dd7` | No | Both are tier-1 fresh passed packages from this session; the exported package is the fresh HEAD run (`fresh-runs.json`, `python-e50e2b`). |
| 08 | `run_09cdc7bbf1c33369`, `run_241c6e9b833b547b` | `run_fc1f834ccfae19df`, `run_4bb836c29498af62` | No | Both pairs are tier-1 fresh passed packages from this session; the exported pair is the fresh HEAD shipped + patch-1 run (`fresh-runs.json`, `python-1dae70`). |
| 09 | `run_01361a3fc815871f`, `run_050beeb8efab71d4` | `run_1cc1cb014f0a4a71`, `run_050beeb8efab71d4` | Partial (second run matches) | Both pairs are tier-1 fresh passed packages from this session; the exported pair is the fresh HEAD shipped + patch-1 run (`fresh-runs.json`, `python-55fc1a`). |

## Clips 10–12 Disclosed Gaps

Kept as reported by `inventory --all`:
- **Clip 10**: `selected: null`, `selection_reason: "tier-3 disclosed gap (no resolvable candidate)"` (see `findings-F-P7-01.md`, `F-P7-01`; live run `run_2e18e2fad7fb440f` recorded in `fresh-runs.json`).
- **Clip 11**: `selected: null`, `selection_reason: "tier-3 disclosed gap (no resolvable candidate)"` (see `findings-F-P7-01.md`, `F-P7-02`).
- **Clip 12**: `selected: null`, `selection_reason: "tier-3 disclosed gap (no resolvable candidate)"` (see `findings-F-P7-01.md`, `F-P7-02`).
