# Phase 10 Sprint 1 — Final Default Run (AC-1 Evidence)

**Command:** `poetry run pytest` (marker-scoped addopts `-m "not gui and not linux and not interactive and not contract_live"`)
**Date:** 2026-10-08 · Windows 11 host

## Run summary

- 2370 passed, 6 skipped, 36 deselected, 0 failed, 0 errors
- Exit code 0
- Duration 206.25s (0:03:26)
- No hangs. No nested pytest invocation.

## Skip census (from `-rs`, 6 total)

| Count | Location | Reason (verbatim) | Note |
|------:|----------|-------------------|------|
| 1 | tests/contract/test_ttic_lifecycle_matrix.py:92 | `ENVIRONMENT_LIMITED:toolchain - definitely_missing_binary_xyz not found on this host` | deliberate negative-control row |
| 1 | tests/gui/_require_desktop.py:34 | `ENVIRONMENT_LIMITED:display - interactive desktop session required` | desktop gate |
| 4 | tests/test_adr609_verdict.py:22 | `ENVIRONMENT_LIMITED:platform - phase-6-architecture.md is registry-only and not present on this host` | registry-only doc |

All 6 skips conform to the ADR-007 pattern `^(ENVIRONMENT_LIMITED:(platform|display|toolchain|publish)|OPTIONAL_EXTRA:[a-z]+) - .+`.

## Deselection accounting (36 deselected)

The 36 deselected are the marker-deselected `gui` / `linux` / `interactive` / `contract_live` items.
E-1..E-7 (the interactive example workflow suites) are accounted as marker-deselected via
`tests/gate/test_skip_reason_scan.py`'s enumeration, which passed 8/8 within the run.

## Slow-suite dispositions (all ran within the default run)

The triage's `-k` exclusions applied only to triage, not to this run.

| Suite | Disposition |
|-------|-------------|
| clean_venv (`tests/integration/test_clean_venv_packaging.py`) | 8 passed |
| cross_process (`tests/integration/test_connection_persistence.py`, `test_replay_it741_cross_process.py`, `test_run_catalog_cross_process.py`) | all passed |
| catalog_cross | 6 passed within `test_run_catalog_cross_process.py` |
| toolchain (`tests/contract/toolchain_probe.py`-backed suites) | passed |
| ttic_matrix (java/rust/cpp/go/csharp rows) | passed after the java builder cwd fix and rust import-surface scan fix |
| provider_equivalence | passed |
| transcript (phase5/phase9 transcript suites) | passed |

## Nested-pytest guard

`tests/test_nested_pytest_guard.py` passed within the run (part of the 2370) — no nested pytest invocation occurred.

## Remediation history (honest)

- The first final-run attempt surfaced 6 failures: 4 stale assertions contradicting the T2/T4 honest-suite changes, 1 java builder cwd defect, 1 rust path false-positive. All 6 fixed honestly — zero reclassified, zero masked.
- Two additional non-conforming skip reasons (isolation_scan "symlinks unsupported", lifecycle/adr609 runtime skips) were converted to enumerated wire form.

## AC-1 clause-by-clause confirmation

| AC-1 clause | Verdict | Evidence |
|-------------|---------|----------|
| Headless default run exits 0 with 0 failed and 0 errors | PASS | 2370 passed, 6 skipped, 36 deselected, 0 failed, 0 errors, exit code 0 |
| No hangs | PASS | duration 206.25s (0:03:26), run completed, no hangs |
| No nested pytest / no `examples/` collection | PASS | `tests/test_nested_pytest_guard.py` passed within the 2370; marker-scoped run collects `tests/` only |
| Every skip named with an enumerated reason | PASS | all 6 skips listed verbatim above, each matching the ADR-007 pattern |

## Commit-message proposal

`test(gate): conform skip reasons and record final honest default run (AC-1)`
