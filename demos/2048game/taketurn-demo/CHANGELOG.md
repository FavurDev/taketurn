# Changelog — taketurn-demo

All notable changes to the `taketurn-demo` spike harness are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

- None.

## [Phase 1 Sprint 1 — Inventory and Black-Box Attach (M1)] - 2026-10-14

Sprint review round 8 verdict: APPROVE. Code review round 8: PASS with
0 findings. Build: `poetry check`, ruff, and compileall all exit 0.
Default suite: 67 passed, 0 failed, 4 deselected. Live tier (`-m linux`):
4 passed.

### Added

- Taketurn-demo Poetry harness skeleton with environment separation: the
  harness interpreter imports `taketurn` while the game-side interpreter
  cannot, proven by `tests/spikes/test_env_separation.py` and the
  `tests/spikes/test_spike_isolation.py` AST scan.
- `docs/discovery.md` §1 integration map of the unmodified 2048 game
  (GUI stack, loop and main-thread model, entry/test/CI/packaging,
  board, rules, score, history, achievements, twist, RNG injection,
  high-score path, board-region and HUD-band rectangles).
- `tt-x11` Linux X11 container host provisioning (digest-pinned Selkies
  image, X11 `DISPLAY`, repo bind-mounted at `/workspace`, Python 3.13).
- `spikes/_common.py` helpers: `GameProcess` launcher, attach-by-title
  helper, `BoardDelta` and `ClientBounds` checkers, atomic evidence
  writer, each with headless tests.
- S2 Windows black-box attach run `run_49b24d968538679e` with still
  `docs/img/s2-windows.png`.
- S2 X11 black-box attach run `run_ea00fbbf020916fd` with still
  `docs/img/s2-x11.png`.
- Harness hygiene: SPIKE headers on every spike file, pytest markers
  registered, ruff clean.
- `docs/findings.md` register seed holding F-001 through F-020.

### Fixed

- Round-5 through round-7 repairs (commits `17dcb51`, `c1334dc`,
  `e02df8e`): `tests/spikes/test_evidence_provenance.py` made hermetic
  with the live pin moved to linux-marked
  `tests/spikes/test_evidence_provenance_live.py`; `s2_x11.json`
  `package_path` corrected to the real host path
  `.taketurn/runs/run_ea00fbbf020916fd` with `discovery.md:104`
  reworded; `discovery.md:111` corrected to tiles 4/2/8, SCORE 16,
  BEST 16.
