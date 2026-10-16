# Phase 1 Phase-Exit Evidence Record (Sprint 3 Task 9)

**Date**: 2026-10-15
**Status**: Active
**Source**: Phase 1 Sprint 3 Task 9. Every value below is quoted from the cited evidence file. No value is invented.

## AC verdicts

| AC ID | Criterion (short) | Evidence path | Run ID | Still | Verdict | Notes |
|---|---|---|---|---|---|---|
| AC-1 | Integration map exists | `docs/discovery.md` §1 | n/a | n/a | MET | GUI stack, loop, entry points, twist, 10 achievements recorded |
| AC-2 | Windows black-box attach | `spikes/out/s2_windows.json` | `run_49b24d968538679e` | `docs/img/s2-windows.png` (16891 B) | MET | assert pass, board changed, 700x800, SP-E12 frames fallback |
| AC-3 | Linux X11 black-box attach | `spikes/out/s2_x11.json` | `run_d7a5f0828a0f81f4` (historical: `run_ea00fbbf020916fd`, `run_da0ed9111ebd0f9e`) | `docs/img/s2-x11.png` (15665 B) | MET | AC-3 is MET on live evidence: exit 0, assertion suite pass, board_changed=True, run package retained with before/after screenshots, run ID + container digest recorded; turn.runs.load remains blocked by TT-144 (TakeTurn defect, Phase 2). Sprint 4 one-shot driver `python scripts/m1_x11_attach_run.py`, container 0ce44162130b, image sha256:65efeffcbee232868721de574ae0ef1bb1350b166f15301743f38250ebe4a814, final driver fix commit 477ce9f, live-run evidence commit 2deae07. See final disposition below |
| AC-4 | MCP hello-world call, revision 2026-07-28 | `spikes/out/s3_transcript.json` | n/a (transcript) | n/a | MET | revision exactly 2026-07-28, no fallback; see discovery.md §3 |
| AC-5 | TTIC bridge round-trip, 2 s timeout, clean detach | `spikes/out/s4_transcript.json` | `run_b28c36fe5f32c580` | `docs/img/s4-post-detach.png` (16064 B) | MET | whoami main-thread true, stall -32001 in 1999.8 ms, post-detach board moved ratio 1.0; see discovery.md §4 |
| AC-6 | Recording settings locked, both platforms | `spikes/out/s5_windows.json`, `spikes/out/s5_x11.json` | `run_7d6992266cb9dc32`, `run_da0ed9111ebd0f9e` | `docs/img/s5-windows.png` (30179 B), `docs/img/s5-x11.png` (16740 B) | MET | 50 keys / 51 frames per platform, SP-E12 frames fallback both; see discovery.md §5 |
| AC-7 | 1,000-move per-move run, labels monotonic, memory bounded | `spikes/out/s6_windows.json` (commit d04bc7d) | `run_14fb3047a9c74c5b`, `run_71538c74ee35a90d`, `run_1a74a464dfb22605`, `run_b3832ee477787a9c`, `run_8450e1c42c1218e5`, `run_4996cf43642ce133`, `run_5a85eaa33c126b1f`, `run_4aa3d32c33773b51`, `run_9da27abf95f825df`, `run_babd5027be5b412c` | `docs/img/s6-windows.png` (real board frame) | MET | 1000/1000 moves, frame_count 1000, frames_missing 0, labels valid, RSS bounded slope 114834.28571428571 bytes per 100 moves over 10 samples, obs `obs_d6739a1e4a730d779cd8468f7866baea`, MAC-1 composite frames 0/250/500/750/999 score 0→20912 |
| AC-8 | WebP assembly, 1000 frames, within 15 MiB | `spikes/out/s6_windows.json` assembly_report (commit d04bc7d) | same 10 chunk run IDs | n/a | MET | q90, 7182960 bytes, frame_count 1000, webp_frame_count 1000, within_cap true (15 MiB cap); decodes to 1000 frames |
| AC-9 | Game suite green, 4x4 refactor recorded | sprint-review round 7 fresh re-run | n/a | n/a | MET | Game suite re-run fresh in round 7: 407 passed / 0 failed / 0 skipped from demos/2048game, 405 passed / 0 failed / 2 skipped from repo root; MET under the operator 4x4 directive; src/game diff = the 4x4 refactor at 220a546 |
| AC-10 | No secrets in outputs | `spikes/out/secret_scan.json` | n/a | n/a | MET | Task 10 rework masked scan: 469 files, 0 hits, exit 0 (proof run 471 files, 9 hits confined to scanner self-match sources `spikes/secret_scan.py:115` + `tests/spikes/test_secret_scan.py`, all masked previews); header/isolation gates 10 passed; full suite 291 passed + 1 skipped; `docs/img/s6-windows.png` (80226 B) real board frame |

## AC-3 final disposition

**Verdict: MET (Sprint 4 reconciliation, 2026-10-16).** AC-3 is MET on live evidence: exit 0, assertion suite pass, board_changed=True, run package retained with before/after screenshots, run ID + container digest recorded; turn.runs.load remains blocked by TT-144 (TakeTurn defect, Phase 2).

Evidence basis (single reconciled verdict, identical in discovery.md §2, findings.md F-033, milestones M1, technical-debt.md TD-001/TD-002):

- Sprint 4 one-shot Spike 2 X11 run `run_d7a5f0828a0f81f4` (`spikes/out/s2_x11.json`, `assert_result: pass`, `platform: linux`, `board_changed: true`, `board_delta_ratio: 1.0`, 700x800 `matches_native: true`, `fallback_frames: true`, driver `python scripts/m1_x11_attach_run.py`, single docker exec exit 0, container 0ce44162130b, image sha256:65efeffcbee232868721de574ae0ef1bb1350b166f15301743f38250ebe4a814, final driver fix commit 477ce9f, live-run evidence commit 2deae07, still `docs/img/s2-x11.png` 15665 B analyze_image-verified 4x4 board).
- Host package `.taketurn/runs/run_d7a5f0828a0f81f4` retained via driver copy-out (rc 0): `frames/` with 6 frames plus `index.json`, `observations/`; no manifest (frames-only, TT-144 recorded as a limitation, not a blocker).
- Supersession note: this run supersedes `run_da0ed9111ebd0f9e` as AC-3 evidence because it is a Spike 2 run with its own package retained on the host, whereas `run_da0ed9111ebd0f9e` was a Spike 5 run whose container store was never synced. `run_ea00fbbf020916fd` retained as historical.
- Sprint 3 basis preserved as history: the 2026-10-15 tt-x11 rerun showed `runs.load("run_ea00fbbf020916fd")` raising `[TT-144] manifest_missing`; that limitation is carried forward verbatim above.

## Locked capture settings

Summary of `spikes/out/s6_windows.json` (the locked values below are the record):

- Chunk size: 100 moves per chunk, 10 chunks for 1000 moves (commit d04bc7d)
- RSS cadence: every 100 moves, 10 samples
- Per-move policy: one labelled screenshot per move, labels `move-00001` … `move-01000`, strictly increasing, no gaps
- WebP: quality_used 90, 7182960 bytes, within_cap true, frame_count 1000, webp_frame_count 1000
- RSS verdict: bounded, slope_bytes_per_100_moves 114834.28571428571, first_ref 42655744, last 43565056
- Label verdict: valid true
- Run IDs: `run_14fb3047a9c74c5b`, `run_71538c74ee35a90d`, `run_1a74a464dfb22605`, `run_b3832ee477787a9c`, `run_8450e1c42c1218e5`, `run_4996cf43642ce133`, `run_5a85eaa33c126b1f`, `run_4aa3d32c33773b51`, `run_9da27abf95f825df`, `run_babd5027be5b412c` (per `s6_windows.json` `chunk_run_ids`)
- Frames: frame_count 1000, frames_missing 0, obs `obs_d6739a1e4a730d779cd8468f7866baea`
- Wall time: per run record, restarts 0
- Assembler constants: ladder (90, 85, 80, 75), duration_ms 40, method 4, loop 0, max_bytes 15728640
- Recorder constants: quality 80, max_dim 1280, fps 10, max_frames 1000, chunk_frames 250, max_package_bytes 10485760

Honest limitations on the S6 record (`spikes/out/s6_findings.md`):

- The S6 WebP (commit d04bc7d) decodes to 1000 frames at 7182960 B q90 within cap; MAC-1 composite of frames 0/250/500/750/999 shows score 0→20912 (real board progression).
- Live observation recorded: `window_observe_observation_id` `obs_d6739a1e4a730d779cd8468f7866baea`; frames_missing 0.
- `docs/img/s6-windows.png` is the committed real board frame for this run.

## Sprint 3 evidence index

| Task | Commit | Run IDs | Artifact paths |
|---|---|---|---|
| T1 WebpAssembler | 5cbecec | n/a (headless) | `spikes/webp_assembler.py`, `tests/spikes/test_webp_assembler.py` |
| T2 _metrics | 6328bdc | n/a (headless) | `spikes/_metrics.py`, `tests/spikes/test_metrics.py` |
| T3 s5_recording_probe | 6328bdc | n/a (headless) | `spikes/s5_recording_probe.py`, `tests/spikes/test_s5_probe.py` |
| T4 s6_per_move_capture | 66da4e8 | n/a (headless) | `spikes/s6_per_move_capture.py`, `tests/spikes/test_s6_capture.py` |
| T7 AC-3 reconcile | 59fc526 | `run_ea00fbbf020916fd` (retained, host-unverifiable) | `spikes/out/s2_x11.json`, `docs/img/s2-x11.png`, discovery.md §2 verdict line |
| T8 discovery §6 fix | dd1f7b1 | n/a (docs) | discovery.md §6 retention paragraph |
| T5 Spike 5 live runs | 43a2fa8 | `run_7d6992266cb9dc32` (Windows), `run_da0ed9111ebd0f9e` (tt-x11) | `spikes/out/s5_windows.json`, `spikes/out/s5_x11.json`, `docs/img/s5-windows.png`, `docs/img/s5-x11.png`, discovery.md §5 |
| T6 Spike 6 live 1000-move run | d04bc7d | `run_14fb3047a9c74c5b`, `run_71538c74ee35a90d`, `run_1a74a464dfb22605`, `run_b3832ee477787a9c`, `run_8450e1c42c1218e5`, `run_4996cf43642ce133`, `run_5a85eaa33c126b1f`, `run_4aa3d32c33773b51`, `run_9da27abf95f825df`, `run_babd5027be5b412c` | `spikes/out/s6_windows.json`, `spikes/out/s6_metrics.csv`, `spikes/out/frames.jsonl`, `spikes/out/s6-windows.webp`, `spikes/out/s6_findings.md` |
| T9 phase exit (this record) | this commit | n/a (docs) | `docs/phase-exit.md`, `docs/findings.md` finalization |

## Open items handed to Phase 2

1. TT-144: `turn.runs` cannot load frames-only packages (manifest_missing). Owner: TakeTurn runtime track.
2. Container-host store sync: resolved-by-copy-out 2026-10-16 — Sprint 4 run `run_d7a5f0828a0f81f4` package copied to host `.taketurn/runs/run_d7a5f0828a0f81f4` via the one-shot driver (all 3 copy-outs rc 0). Owner: closed.
3. S6 still: `docs/img/s6-windows.png` committed as the real board frame for the d04bc7d run. Owner: closed.
4. Facade screenshot persistence: d04bc7d run persists 1000 frames (frames_missing 0); no open persistence gap on this run. Owner: closed.
5. AC-10 final scan completed by Task 10 (see the AC-10 row above); no pending cell remains in this record.
6. Game suite re-run owned by the sprint review (AC-9 limitation above).

## Phase 1 completion readiness (Sprint 5 Wave 2)

**Date**: 2026-10-16
**Status**: Ready for phase completion gate

- Milestones: M1 COMPLETE, M2 COMPLETE, M3 COMPLETE (registry://docs/phase-1-milestones.md rev 01a14576).
- DoD reconciliation tallies (rev 01a14576): M1 DoD VERIFIED 5, OPEN 1; M2 DoD VERIFIED 7, OPEN 0; M3 DoD VERIFIED 5, SUPERSEDED 1 (authorized 4x4 refactor 220a546), OPEN 1; top-level AC VERIFIED 11, OPEN 0; per-case unit-test boxes OPEN 28 (suite totals only, recorded evidence gap).
- Delivery-gate artifacts present as clearly-marked later-phase placeholders (commit 801b3e5): `clips/MANIFEST.md` (Phase 6), `docs/integration-guide.md` (Phase 7), `autoplayer/replays/` placeholder (Phase 5B: `.gitkeep` for directory tracking plus `README.md` carrying the PLACEHOLDER banner; the `.gitkeep` itself carries no banner). The two file placeholders each carry a STUB NOTICE banner tracked by TD-004 and all three contain no real deliverable content; real content is deferred to Phases 5B, 6, and 7.
- Sprint 4 round-3 review: APPROVE. Fresh build compileall exit 0, E402 0 findings. Fresh tests 1,155 passed / 3 skipped / 0 failed.
- AC-3 live evidence: run_d7a5f0828a0f81f4 retained with before/after screenshots.
- Limitation: the fresh verify_target_delivery record is minted by the orchestrator at the phase completion gate; this tool is orchestrator-side. This section records readiness from Wave 1 evidence and invents no gate PASS values.
- Existing AC-1..AC-10 rows and evidence index above are unchanged.

## Open items handed to Phase 2 (addition)

7. Later-phase artifact content (clip manifest Phase 6, integration guide Phase 7, autoplayer replays Phase 5B) — placeholders only; TD-004.
