# Phase 6 Sprint 1 Task 4 Review — CI Workflow plus Packaging Spec

**Version**: 1.0
**Date**: 2026-10-10
**Status**: Active
**Verdict**: CONDITIONAL PASS (files satisfy contracts; T3 guard RED filed as Sprint 2 blocker)

## Decisions

### Review Verdict
**Value**: CONDITIONAL_PASS
**Type**: enum
**Usage**: Task 4 acceptance — files pass, Sprint 2 bundles blocked until T3 RED resolved

### Blocking Defect
**Value**: T3_GUARD_RED_375_PLUS_12
**Type**: string
**Usage**: Sprint 2 bundle work blocked per RegressionContract until guard green

## CIContract Trace (ci.yml)

- Trigger push: `.github/workflows/ci.yml` L4
- Trigger pull_request: `.github/workflows/ci.yml` L5
- OS matrix ubuntu/windows/macos-latest: `.github/workflows/ci.yml` L13
- Python 3.11: `.github/workflows/ci.yml` L14
- Dummy SDL drivers: `.github/workflows/ci.yml` L16-L17
- Ruff check: `.github/workflows/ci.yml` L37-L38
- Pytest serial: `.github/workflows/ci.yml` L40-L41
- Pytest parallel: `.github/workflows/ci.yml` L43-L44
- Headless smoke plus regression re-run TD-GP1-2: `.github/workflows/ci.yml` L46-L47

## SpecContract Trace (favur2048.spec)

- Entry src/game/main.py: `favur2048.spec` L32
- Datas recorded (empty, zero-asset justified): `favur2048.spec` L35
- Hiddenimports 10 entries incl pygame: `favur2048.spec` L36-L48
- BUNDLE_MODE default onedir: `favur2048.spec` L58
- Onefile branch: `favur2048.spec` L63-L82
- Onedir EXE plus COLLECT: `favur2048.spec` L83-L109

## M1 5-Test Coverage Mapping

1. T1 functional-1 triggers plus matrix — evidenced by ci.yml L3-L14 — PASS
2. T1 functional-2 steps pytest plus ruff plus smoke — evidenced by ci.yml L37-L47 — PASS
3. T2 functional-1 spec entry plus datas plus hiddenimports — evidenced by spec L31-L48 — PASS
4. T2 regression-1 onedir plus onefile reproduce — evidenced by spec L58-L109 — PASS
5. T3 regression-1 suite green plus scans — T3 output RED 375+12 — FAIL, filed as Sprint 2 blocker
