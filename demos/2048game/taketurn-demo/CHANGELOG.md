# Changelog — taketurn-demo

All notable changes to the `taketurn-demo` spike harness are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Phase 1 Sprint 3 — round-7 APPROVE

- Sprint review round 7 verdict: APPROVE. Both repair code reviews: PASS.
- Spike 5/6 capture settings locked (50 keys / 51 frames per platform;
  1000-move per-move run, labels monotonic, WebP within 15 MiB cap).
- Operator 4x4 refactor landed at `220a546` (recorded here; implemented
  outside this doc-only change).
- Round-6 repairs: `5fa6fbe` (test paths made test-file-relative, obsolete
  pins retired, ruff gate re-scoped); `2f1d588` (discovery.md 1.6 4x4
  geometry, RuntimeError purity guard in rules.py).
- Game suite zero-failure re-run: 407 passed / 0 failed / 0 skipped from
  demos/2048game; 405 passed / 0 failed / 2 skipped from the repo root.
  Spike suite: 319 passed / 0 failed / 1 skipped. Build: compileall exit 0
  on both trees; spike ruff exit 0.

## [Phase 1 Sprint 2 — Instrumentation Providers Proven (M2)] - 2026-10-15

Sprint review re-review verdict: APPROVE (HEAD `2802d55`; Tasks 1-9 landed in
`a0b1809`, `9ba4a69`, `7d5e9c5`, `b177cb8`; Task 10 repair in `2802d55`).
Build (ruff + compileall) exit 0. Tests: 187 passed / 0 failed, exit 0.
Hygiene share: 11.1% (4.0 h of 36 h).

### Added

- T1: game-side venv pinned to `mcp==2.2.0` (`spikes/game_side/requirements-spike.txt`).
- T2: `MainThreadQueue` (`spikes/game_side/_mtq.py`).
- T3: loopback hello-world MCP server (`spikes/game_side/s3_mcp_server.py`).
- T4: harness MCP probe (`spikes/s3_mcp_probe.py`) with `s3_transcript.json`.
- T5: TTIC bridge (`spikes/game_side/s4_ttic_bridge.py`).
- T6: `GameProcess` interpreter/argv/env seam (`spikes/_common.py`).
- T7: Demo Carrier TTIC probe (`spikes/s4_ttic_probe.py`) with
  `s4_transcript.json` and still `docs/img/s4-post-detach.png`.
- T8: masked secret scanner (`spikes/secret_scan.py`).
- T9: `discovery.md` §3/§4 findings.
- T10: hygiene gates — provenance pins (`tests/spikes/test_spike_pins.py`),
  dynamic-import isolation (`tests/spikes/test_spike_isolation.py`),
  Leave-It-Green audit, and live secret scan `spikes/out/secret_scan.json`
  (218 scanned / 0 hits).

### Fixed

- LOW observation: the `discovery.md` §6 git-tracking audit line stating
  nothing under `spikes/out/` is tracked is stale — `spikes/out/secret_scan.json`
  is intentionally tracked.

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
