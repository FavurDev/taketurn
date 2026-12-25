# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Breaking Changes

- None.

### Migration Guidance

- None.

### Added

- Phase 1 Sprint 4 (taketurn, APPROVE round 3): T1 one-shot X11 attach driver `scripts/m1_x11_attach_run.py` with headless driver tests.
- Phase 1 Sprint 4: T2 live M1 AC-3 X11 run `run_d7a5f0828a0f81f4` in container `0ce44162130b` with host-retained run package, evidence JSON, and still.
- Phase 1 Sprint 4: T6 infra E402 ruff gate extension in `demos/2048game/tests` so the scoped gate and whole-tree `ruff check .` agree.
- Phase 2 Sprint 3 (instrumentation enablement, dependency guard, phase exit; re-review cycle 2 APPROVE): T1 `InstrumentationConfig` in `config/settings.py` with token masking and DNS-free loopback check; T2 `activate()` plus the single guarded `main.py` activation hunk; T3 Sub-suite 3 socket audit proving a default launch opens zero sockets; T4 zero-taketurn dependency guard for the game environment.
- Phase 2 Sprint 3: T8 phase-exit gate evidence (game suite 644 passed / 0 failed, `tests/instrumentation` 233 passed / 0 failed, dependency guard plus hardening pins 11 passed / 0 failed, Ruff and compileall exit 0, frozen diff limited to the single `main.py` hunk); Phase 2 milestones M1-M4 COMPLETE.
- Phase 2 Sprint 5 (delivery-gate remediation, cycle-4 re-review APPROVE at `885ad95`): T1 clean-copy shard runner `scripts/clean_copy_shard_run.py` (cycle-2 repair at `7990fcf`); T2 one-sprint cap decision plus the TD-P2S5-n debt schema (`d796da6`); T3 delivery-gate failure capture and classification in `docs/phase-2-delivery-gate-failures.md` (`0ab13cc`, F1 report regeneration at `885ad95`); T4/T5 stood down with no owned failures (both gate failures class E, not reproducible on a clean copy); T6 fresh shard sweep 2653 passed / 0 failed with verdict record and QAC reports under `reports/` (`46a62bd`, `61e42fa`, `a51c98c`, `977076c`). The live `verify_target_delivery(phase=2)` re-run is orchestrator-owned at the phase gate per DR-006.
- Phase 2 Sprint 5 (delivery-gate remediation, cycle-5 re-review APPROVE at `24a7dfd`): R7 restored and tracked the 2048game freeze spikes `demos/2048game/spikes/spike_slide_merge.py` and `spike_spawn_determinism.py` with a `.gitignore` un-ignore for that directory; game suite at 651 passed / 0 failed with 0 collection errors; Phase 2 delivery gate `target-platform/verification-phase-2.json` reads outcome passed at 2675/2675; clean-copy shard runner `scripts/clean_copy_shard_run.py` retained; DR-006 one-sprint cap with the TD-P2S5-n carryover schema retained.
- Phase 2 Sprint 5 (cycle-5 terminal sprint-review APPROVE): delivery gate passed 2674/2674; game suite 651/0; tests/unit 1893/0; QAC-5.1000015 and QAC-5.1000017 met.
- Phase 2 Sprint 5: sprint review (cycle 5) APPROVE at aeb9f53: game 651/0, library 2686/0/5 skipped, delivery gate passed 2676/2676.
- Phase 3 Sprint 1 (M1 COMPLETE, APPROVE at HEAD 35f931e): T1 debt fixes TD-GP2-4/5/6 resolved with ADR-314 fail-closed game_over probe (d9e91b1); T2 Phase 2 delivery evidence at HEAD and TD-GP2-2 hygiene (ff18c2f; TD-GP2-3 remains OPEN gate-blocked); T3 stdlib-only I-12 protocol mapping package `src/instrumentation/protocol/` (d451e30); T4 MCP Streamable HTTP server adapter `src/instrumentation/adapters/mcp_server/` with `mcp==2.2.0` pin in `requirements-instrumentation.txt` (ab38b9e); T5 live loopback MCP integration suite plus headless Demo Carrier (35f931e; 792/792 game tests green, 5/5 PASS code reviews).
- Phase 3 Sprint 2 (M2 COMPLETE, M3 game-side Sub-suite 2 parity COMPLETE, APPROVE at HEAD 828749e): T1 TTIC v1 bridge package `src/instrumentation/adapters/ttic_bridge/` with `websockets>=13.0,<14.0` pin in `requirements-instrumentation.txt` (6bf377c); T5 TD-GP2-7/8 hygiene & register closure (4c2f45c); T2 loopback listener double, 24-test integration suite, and TD-GP1-5 RESOLVED (2fd44bb); T4 headless TTIC bridge Demo Carrier `taketurn-demo/demos/ttic_bridge_demo.py` plus subprocess functional test (384f0ba); T3 Sub-suite 2 byte-parity and error-parity suites plus ADR-307 MCP adapter error-surfacing fix in `adapters/mcp_server/server.py` (828749e; 881/881 game tests green, 5/5 PASS code reviews).
- Phase 3 Sprint 3 (M3 & M4 COMPLETE, Phase 3 exit APPROVE at HEAD 2e474d1): T1 adapter supervisor `src/instrumentation/adapters/supervisor.py`, stdlib `adapters/_errors.py`, lazy `activate()` adapter step, lifecycle tests, and TD-GP1-9/TD-P2S3-1 RESOLVED (7e3ed8b); T2 conformance launcher `taketurn-demo/tests/conformance/_launch.py` plus 16 self-tests (17c4da3); T3 extended Sub-suite 3 zero-socket/zero-import/MCP-loopback audit, class (a) failure suite, extended dependency guard, and integration-guide adapter sections (01a3c1a); T4 Sub-suite 4 live MCP `2026-07-28` conformance suite 8/8 (327fd1a); T5 Sub-suite 4 live TTIC conformance suite 3/3 plus windowed `gui` post-detach physical-key Demo Carrier `taketurn-demo/demos/subsuite4_demo.py` (f7402f3, 3ad3383); T7 touched-file Ruff lint pass (12288a3); T6 Phase 3 exit evidence `reports/phase-3-exit/phase-exit.md` and debt/milestone reconciliation (2e474d1; 899/899 game suite, 450/450+1 skipped harness default, 6/6 PASS code reviews).
- Phase 4 Sprint 1 (M1 & M2 COMPLETE, APPROVE at HEAD ba0dfb4): T1 MCP server adapter lifecycle hardening and slow-body deadline (`d86ac37`, `TD-GP3-1`); T2 TTIC bridge lifecycle hardening, bounded sends, and off-loop dispatch (`8296cb6`, `TD-GP3-2`); T3 supervisor exit ordering, HookHandle exit composition, and headless Demo Carrier (`e2a24c5`, `TD-GP3-3`); T4 MCP 2026-07-28 and TTIC v1 wire conformance, lazy SDK imports, and PyPI-verified dependency upper bounds (`a2e9447`, `TD-GP3-5`); T5 Phase 2 gauntlet carryover verify-or-fix (`750742b`, `TD-GP2-2/4/5/6`, `TD-P3S3-3`); T6 conformance-harness lock-guarded snapshots, detach-before-reap, adapter import audit, and regression re-proof (`ba0dfb4`; 550/550 instrumentation suite, 50/50 Demo command, 12/12 Sub-suite 4 `contract_live`, 6/6 PASS code reviews).
- Phase 4 Sprint 2 (M3 & M4 COMPLETE, APPROVE): stdlib-only `taketurn-demo/harness/` package and Sub-suite 5 (M3); `harness/script.py` failure-class (e) scaffold and Windows clip scripts 01/02/03/07 with forced-failure suite (M4); rewritten `docs/integration-guide.md`, relabeled entry pages, and verbatim Windows doc-command verification suite retiring `TD-GP3-4`/`TD-P3S3-1`/`TD-P3S3-2`; `TD-P4S1-1` LOW debt triage (40 dispositions) and `demos/2048game` bounded session-finish thread guard.
- Phase 4 Sprint 3 (APPROVE at HEAD `77e16be`): shared clip helpers (`scripts/_clip_common.py`) and static `HttpEndpoint` import (`harness/instrument.py`); Clip 10 concurrency Demo Carrier (`scripts/clip_10_concurrency.py`); stdlib Phase 4 secret scanner (`harness/secret_scan.py`); Clips 04 (achievement), 05 (twist), and 06 (undo/game-over); Win32 `SendInput` hardware scancode resolution in `src/taketurn/window/adapters/windows_input.py`; extended forced-failure and verbatim Windows integration-guide coverage; `.gitignore` hygiene for regenerable `run-*` directories; and Phase 4 invariant/findings/VVG close-out (Linux X11 `tt-x11` unverified on host without Docker).
- Phase 5 Sprint 1 (M1–M3 COMPLETE, APPROVE at HEAD `90208d7`): Phase 4 debt verify-or-fix (Win32 adapter fixes in `src/taketurn/window/adapters/windows_input.py`, Linux parent-death exec shim `harness/_pdeath_shim.py` and fail-closed containment in `harness/launch.py`, context-owned facade shutdown in `harness/script.py`, bidirectional integration-guide MCP tool/resource schema tests, and `debt-dispositions.md` with 8/8 Windows clip re-runs); precise secret scanner in `harness/secret_scan.py` (identifier-shaped exclusion, mandatory dual positive controls with exit 3, `ScanReport` v2, `--phase5` target resolution, and baseline `secret-scan-report.json`); and ordered Linux X11 route probe (`scripts/linux_route_probe.py` and committed `linux-route-record.json` recording `ac7_verdict: "b"`).
- Phase 5 Sprint 2 (M4 COMPLETE, APPROVE at HEAD `0002b65`): throwaway patched builds (`harness/throwaway.py`) and three LF regression diffs (`regressions/01-double-merge.diff`, `02-undo-score-not-restored.diff`, `03-achievement-never-fires.diff`); regression scenario catalogue (`scripts/_regression_scenarios.py`), frame-free MCP recorder (`scripts/record_regression_sources.py`), Windows `regression-sources.json`, and Demo Carrier still `docs/img/phase5-s2-recording.png`; deterministic repoint (`harness/regen.py`), `scripts/generate_regressions.py`, three generated regression modules under `tests/generated/` with `raw/` and `EDITS.md`, `findings.md` F-P5-01/F-P5-02, and red-first `StepResult.value` fix in `src/taketurn/regression/emitter.py` (`ba3549f`); and Sub-suite 6 matrix driver (`scripts/subsuite6.py`) with Windows matrix evidence (`SUBSUITE6=pass`, shipped 3/3 green, patches 1–3 each caught with retained run packages, shipped `src/game` tree clean).
- Phase 5 Sprint 3 (M5 & M6 COMPLETE, Phase 5 exit APPROVE at HEAD `98e819c`): T1 replay payload checker (`harness/replaycheck.py`) and additive `RunRecord` fields (`8e69cfc`); T2 Clip 08 green-then-red double-merge regression (`scripts/clip_08_regression.py`) with Demo Carrier visual proof `docs/img/phase5-s3-clip08.png` (`7dd0fa6`); T3 Clip 09 replay pass-then-drift (`scripts/clip_09_replay_drift.py`), DR-019 `TAKETURN_RUN_SEED` propagation in `harness/launch.py` and instrumentation core, `tests/instrumentation/test_run_seed.py` (11 tests), seed-42 regression source re-record / ADR-504 regeneration, `docs/findings.md` F-P5-03, and live Windows `pass-then-drift` exit 0 (`98e819c`); T4 Phase 5 integration-guide sections (paired PowerShell/POSIX blocks) and verbatim doc-command tests with `docs/evidence/phase-5-sprint-2/subsuite6` side-effect restore (`c77b2aa`); and T5 AC-9 invariant gate (`reports/phase-5-sprint-3/phase-gate.md`, frozen `src/game` diff `main.py` +8 lines only) and final `--phase5` secret scan (`28322c0`; 0 real leaks across run roots and evidence, 41 structural false positives in tracked files accepted as disclosed limitation).
- Phase 6 Sprint 1 (M1, M2, M7 COMPLETE, APPROVE at HEAD `8ddd823`): T1 evidence restore (`80a0c50`); T2 `harness.gitcmd.run_git`, clip 08/09 durability, and `prepare_build` inside-repo no-leak (`a41d750`); T3 `compare_payloads` step-count/zero-step guards, regression-fixture teardown, `TAKETURN_RUN_SEED` refusal, `bind_instrument` timeout, and `_launch.py` containment (`c0c89a7`, `091bcb7`); T4 doc/guide repairs and ToC/tool-schema parity (`723c9ca`, `8ddd823`); T5 fresh Sub-suite 6 Windows report (`7093af8`); T6/T7 read-only copy-based `simulate_move` and `get_rules` oracle, 10-tool MCP/TTIC parity, and headless Demo Carrier `simulate_tools_demo.py` (`30d4ad5`, `b7f88f1`); and T8 `docker-repin`/`wsl2-root` Linux route probe with honest `ac9_verdict: "b"` and hermetic v1 fixture (`1cc78d6`, `98e3fa7`).
- Phase 6 Sprint 2 (M3 & M4 COMPLETE, M5 headless half COMPLETE, APPROVE at HEAD `231c978`): T1 pure stdlib 4x4 rules model and `RulesSpec` (`85fa5be`); T2 deterministic board generator, live MCP corpus recorder, committed 1,000-board `simulate_move` corpus, and Sub-suite 8 zero-mismatch match (`674a2dd`); T3 deterministic expectimax search and heuristic within the 250 ms budget (`d4337b7`; depth schedule lowered to 2–3, max 80.7 ms); T4 Pillow 12.3.0 WebP probe (item 4 contradicted / DR-021), `taketurn.media` package, and `TT-160`..`TT-164` error band (`f8742e0`); T5 `RunsFacade.export_animation`, `taketurn runs export` CLI Demo Carrier, `media` extra, and refreshed `poetry.lock` (`536458b`); T6 A-P6-1 granularity settlement (`per_move`), headless `ClosedLoopPlayer`, `GameCapture`, and `ExpectimaxPolicy` (`8437e5a`); and T7 `RandomLegalPolicy`, packages-only fair-play audit, replay assembler, and CLI wiring (`231c978`; 155 autoplayer + 68 media/CLI/facade tests passing).
- Phase 6 Sprint 3 (M5 & M6 COMPLETE with disclosed limitations, APPROVE at HEAD `1c9ae1f`): T1 `TD-P6S2-1` test-hygiene debt closure and `test_test_hygiene.py` (`e26e095`, `4e6f7cc`); T2 ADR-606 Pillow 12.3.0 `ValueError` prose correction (`phase-6-architecture.md` @ `mxvvtcbv88fj`); T3 live Windows Sub-suite 9 (4/4), Demo Carrier visuals, and seed-7 full game/API+CLI WebP exports (`7af4fda`, `bc53df3`); T4 resumable benchmark runner `autoplayer/bench.py` and `bench` CLI (`122398e`); T5 40-game 60-move-capped benchmark under the operator 120 s directive, fair-play/replay audits (`violations=0`, 40/40 replays), and Fix 1 seeded reset in `autoplayer/player.py` + `__main__.py` with regression tests and fresh-session seed-1 determinism rerun `moves_identical=true` (`1c9ae1f`; 222/222 headless autoplayer tests); and T6 clips 11 & 12, README commands, forced-failure suite (2/2), and Windows clips 01-10 re-run (`4ecea4b`, `0153512`; clips 02/05 `TT-137` logged in `TD-P6S3-1`, clips 11/12 live full-game unverified under 600 s visual cap).
- Phase 6 Sprint 4 (M8 COMPLETE, Phase 6 exit APPROVE at HEAD `283eb6d`): T1 F-P6-01 investigation recorded honestly as unresolved in `docs/findings.md` plus seed-forwarding unit tests (`e789c99`); T2 four Phase 6 integration-guide sections with ToC parity and fixed `docs/media.md` relative link, doc-command/schema/hygiene test extensions, `docs/media.md` API reference (`taketurn.media`, `taketurn runs export` CLI, `taketurn[media]` extra), `src/taketurn/errors.py` `TT-160`..`TT-164` docstring, and `autoplayer/replays/README.md` (`36b9edf`, repair `283eb6d`; 73/73 headless docs tests passing, live PowerShell blocks QAC-4.1000008 unverified under 120 s cap); and T3 Phase 6 invariants gate, AC-1 Phase 3/4 evidence blob restore, and scoped Phase 6 secret scan (`db4c2ac`; 0 real secrets, both positive controls detected, full `--phase5` scan capped at 120 s).
- Phase 7 Sprint 1 (M1 COMPLETE, M2 IN PROGRESS at 9/12 verified raws, APPROVE at HEAD `d1bfb57`): T1 `CatalogueSpec`, `CatalogueError`/`CAT_ERROR_SLUGS`, and 5 mini RunPackage v1 fixtures (`29af853`); T2 `harness/rawcopy.py` (`export_raw`, `verify_raw`, `SOURCE.json`, `bb96e21`/`050f213`); T3 `harness/captions.py` (`2fe0162`); T4 `harness/cuts.py` (`fit_pacing`, `probe_webp`, `build_cut`, `117c746`); T5 `harness/manifest.py` (`949f591`); T6 `scripts/build_clip_catalogue.py` CLI, scoped `clips/` `.gitignore` negations, raw-only `verify` with `--require-watch`, and layout-guard two-run metadata fix (`0e40340`, `196dfc7`, `d1bfb57`; 179/179 headless tests passing); and T7 Windows raw capture and verification of 9/12 clips (`01`–`09`, clips `02`/`05` green on single HEAD attempt, 18/24 frames visually reviewed, `clips/raw/` 596,749 B <= 150 MB, `e1cffa3`; clips `10`/`11`/`12` unsourced under `F-P7-01`/`F-P7-02` routed to early director re-scope).
- Phase 7 Sprint 2 (APPROVE at HEAD `474ac9f`): T1 presentation cuts for clips 01–09 with sidecars/captions, `scripts/contact_sheet.py`, composite/per-clip contact sheets, `cut-measurements.json`, and `repo-weight.json` (911,037 B <= 150 MB, `28e364a`); T2 nine sha256-bound independent watch records, generated `clips/MANIFEST.md` for clips 01–09, partial-manifest driver adaptation, and drift/consistency tests with strict xfail for clips 10–12 (`474ac9f`); T3 `findings-audit.json` (13 IDs), completed `docs/findings.md` (P7.5 accepted), and `tests/docs/test_findings_completeness.py` (`9f258e3`); and T4 `harness/scan_precision.py` (PR-1..PR-6, control-proof baseline refusal), scanner wiring, `secret_scan_baseline.json`, `legacy-hit-inventory.json` (41 legacy hits dispositioned, 0 real secrets), and 26 precision tests (`f12032e`; 134 passed / 1 expected strict xfail in Sprint 2 suites).
- Phase 7 Sprint 3 (APPROVE at HEAD `15d967b`): T1 reproducible clip documentation (`#clip-01`..`#clip-12`, self-contained `#integrate-your-own-app` walkthrough, not-executed register, two-hop hub maps, and doc tests, `d60ade9`); T2 sharded `--release` secret-scan profile, merge, and calibration (`2bd23c3`); T3 committed-raw caption loading, 99 tracked `clips/raw/clip-01..09` files, and Sprint 1/2 debt paydown (`5c8f637`); and T4 phase-end invariant evidence, 16-shard release scan report, and `scan-summary.png` (`e06f3ba`, `15d967b`).
- Phase 8 Sprint 1 (Stage 1, APPROVE at HEAD `d7b639a`): CI updated to Poetry 2.1.2 on Python 3.13 across all jobs; library defect fixes (emitted regression tests run as emitted, `run_regression` executes tests, `compare_runs` compares step values, passing run packages kept by default, `hotkey` `finally`-block key release, dynamic `taketurn_version`, MCP endpoint env redaction, X11 real process names, `WindowController` wired into `WindowFacade`, and `protocol/ttic-v1.md` and `docs/sessions.md` aligned); 2048 game/demo suite green (`favur2048.spec` tracked, `ruff` added); Clip 01 green in `tt-x11` (Linux X11 arrow-key normalization); Selkies S0 discovery in `tt-wayland` (`linux_route_probe` retired); and Clip 10 public-API `PackageRecorder`, live uncapped Windows runs for clips 10–12, and `clips/raw/clip-10` exported with integration guide update.
- Phase 8 Sprint 2 (APPROVE under Owner Directive Revision 3): Selkies S1 Wayland adapter (`fbbd240`) and FR-6 backend detection + `taketurn doctor --json` (`b755ff6`); autoplayer fair-play audit and measured benchmark summary (`2cdf9ba`); 12 clip runs on Windows (`226dcfc`) and `tt-x11` (`5946848`/`54c62bc`/`fc9deb7`); clips 11–12 raw exports with `build_clip_catalogue verify --all` exit 0 (`fdc03c5`); and CI `ffmpeg` steps plus `docs/known-limitations.md` benchmark deferral and push refusal records (`adb62ef`, `b861f06`). Open/deferred disclosures: Task 1 D4 MP4 export files remain uncommitted for release sprint D1; green GitHub CI is carried to D2 (A4 correction of record: no CI run has passed); and benchmarks and clip cuts are deferred to post-release under Revision 3 section E.
- Phase 9 Sprint 1 (M1 & M2 COMPLETE, APPROVE at HEAD `85d61d9`): D1 media commits pushed to `origin/main` with empty-side `TT-162` fix and `encode_mp4.py` mypy clean; D2 ruff format wave (22 files), `selkies_wayland.py` mypy fixes, Windows/Linux/ttic-contract CI fixes, and Phase 1 spike/dead-spike test retirement bringing all 8/8 GitHub Actions CI jobs to success in run `51734266424` (`QAC-1.1000008` `tt-x11` mypy leg disclosed unverified).

### Changed

- Phase 1 Sprint 4: T3 five-record AC-3 reconciliation (`discovery.md`, `findings.md`, `phase-exit.md`) with TD-001/TD-002 closures.
- Phase 1 Sprint 9 Task 2 (commit `04a6229`): extended the skip-reason AST guard in `tests/gate/test_skip_reason_scan.py` to cover 9 modules with the full `ENVIRONMENT_LIMITED` qualifier set, plus a regression test rejecting a planted bad reason.
- Phase 2 Sprint 3: T5 reconciled `discovery.md` and the README with the shipped 4x4 game and repaired the doc-index links (TD-GP1-3, TD-GP1-7); T6 completed the integration-guide enablement and main-thread sections (TD-GP1-2).

### Deprecated

- None.

### Removed

- None.

### Fixed

- Phase 1 Sprint 4: T4 R7-L1, 44 E402 import-order findings fixed in `demos/2048game/tests`.
- Phase 1 Sprint 7 Task 1 (commit `b9b2ac8`, concern `075dcb38`): changed the sow.md ART-4 Deliverable line to the bare path `demos/2048game/taketurn-demo/autoplayer/replays/README.md` and moved the annotation to a `- **Note**:` bullet directly below, so the delivery gate parses the filename.
- Phase 1 Sprint 4: T5 R7-L2, `BOARD_REGION` corrected to panel-inclusive `(72, 105, 555, 555)`.
- Phase 1 Sprint 4 repair commits: `e5178e7` (driver fix 1), `5ce3209` (reconciliation fix), `c3cf448` (docker cp destinations de-nested), `ee75ed4` (driver summaries to pytest tmp_path), `8a6eae0` (TD-002 closure citation).
- Phase 1 Sprint 8 Task 1 (commit `d89e1a5`): declared `anyio ^4.15` and `mcp 2.2.0` in the Poetry dev dependency group and regenerated `poetry.lock` (no version changes), resolving the clean-venv test collection failures (`No module named 'anyio'`).
- Phase 1 Sprint 9 Task 1 (commit `e2ddb54`): resolved the 7 clean-environment test failures using tests-only changes (6 honest ADR-007 `ENVIRONMENT_LIMITED:toolchain` skip gates for the missing rust fixture binary and missing git metadata, plus 1 `tmp_path` wheel-build fix in `test_clean_venv_packaging`).
- Phase 2 Sprint 3: T7 fixed the stale score-contract tests to match the frozen `HighScoreError` contract (TD-P2S1-2); cycle-2 remediation hardened the dependency guard and restored the dev-venv pin (commit `6533984`, TD-P2S3-5).

### Security

- None.

## [0.0.1] - 2026-10-05

### Added

- Window input runtime via `tt.window`: discovery, attach, focus, and physical input injection.
- Window observation runtime via `tt.observe`: screenshots, cropped regions, and grid mapping.
- MCP instrumentation provider via `tt.instrument` (optional extra `taketurn[mcp]`).
- TTIC instrumentation provider via `tt.instrument` with session-bound endpoints (optional extra `taketurn[ttic]`).
- Optional bundled extra `taketurn[all]` providing both MCP and TTIC capabilities.
- Typed interaction recording and ordered execution via `tt.runs`.
- Run package v1 persist, load, and list via `tt.runs`.
- Deterministic replay with run comparison via `tt.runs`.
- Regression test generation via `tt.regression`.
- Session lifecycle engine via `tt.sessions`.
- Guidance docs with `examples/workflow_1..7` through the public facade.

### Changed

- Canonical action verb registry centralized in `sequence/verbs.py`.
- Facade implementations decomposed into `taketurn/facades/` modules.
- Session subsystem split into protocol, ledger, and registry modules.

### Fixed

- Version fallback aligned to `0.0.1` for source checkouts.
- Clean-venv packaging installs declared runtime dependencies.
- Regression emitter binds recorded target snapshots for attachment.

### Deprecated

- None.

### Removed

- None.

### Security

- None.

[Unreleased]: https://github.com/FavurDev/taketurn/compare/v0.0.1...HEAD
[0.0.1]: https://github.com/FavurDev/taketurn/releases/tag/v0.0.1