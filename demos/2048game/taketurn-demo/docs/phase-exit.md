# Phase 1 Phase-Exit Evidence Record (Sprint 3 Task 9)

**Date**: 2026-10-15
**Status**: Active
**Source**: Phase 1 Sprint 3 Task 9. Every value below is quoted from the cited evidence file. No value is invented.

## AC verdicts

| AC ID | Criterion (short) | Evidence path | Run ID | Still | Verdict | Notes |
|---|---|---|---|---|---|---|
| AC-1 | Integration map exists | `docs/discovery.md` §1 | n/a | n/a | MET | GUI stack, loop, entry points, twist, 10 achievements recorded |
| AC-2 | Windows black-box attach | `spikes/out/s2_windows.json` | `run_49b24d968538679e` | `docs/img/s2-windows.png` (16891 B) | MET | assert pass, board changed, 700x800, SP-E12 frames fallback |
| AC-3 | Linux X11 black-box attach | `spikes/out/s2_x11.json`, `spikes/out/s5_x11.json` | `run_ea00fbbf020916fd`, `run_da0ed9111ebd0f9e` | `docs/img/s2-x11.png` (15573 B), `docs/img/s5-x11.png` (16740 B) | NOT MET | Single reconciled verdict 2026-10-15: tt-x11 rerun `TakeTurn(storage_root=.taketurn).runs.load("run_ea00fbbf020916fd")` raises `[TT-144] manifest_missing` (LIST_N 3, HAS_TARGET False). See final disposition below |
| AC-4 | MCP hello-world call, revision 2026-07-28 | `spikes/out/s3_transcript.json` | n/a (transcript) | n/a | MET | revision exactly 2026-07-28, no fallback; see discovery.md §3 |
| AC-5 | TTIC bridge round-trip, 2 s timeout, clean detach | `spikes/out/s4_transcript.json` | `run_b28c36fe5f32c580` | `docs/img/s4-post-detach.png` (16064 B) | MET | whoami main-thread true, stall -32001 in 1999.8 ms, post-detach board moved ratio 1.0; see discovery.md §4 |
| AC-6 | Recording settings locked, both platforms | `spikes/out/s5_windows.json`, `spikes/out/s5_x11.json` | `run_7d6992266cb9dc32`, `run_da0ed9111ebd0f9e` | `docs/img/s5-windows.png` (30179 B), `docs/img/s5-x11.png` (16740 B) | MET | 50 keys / 51 frames per platform, SP-E12 frames fallback both; see discovery.md §5 |
| AC-7 | 1,000-move per-move run, labels monotonic, memory bounded | `spikes/out/s6_windows.json` (commit d04bc7d) | `run_14fb3047a9c74c5b`, `run_71538c74ee35a90d`, `run_1a74a464dfb22605`, `run_b3832ee477787a9c`, `run_8450e1c42c1218e5`, `run_4996cf43642ce133`, `run_5a85eaa33c126b1f`, `run_4aa3d32c33773b51`, `run_9da27abf95f825df`, `run_babd5027be5b412c` | `docs/img/s6-windows.png` (real board frame) | MET | 1000/1000 moves, frame_count 1000, frames_missing 0, labels valid, RSS bounded slope 114834.28571428571 bytes per 100 moves over 10 samples, obs `obs_d6739a1e4a730d779cd8468f7866baea`, MAC-1 composite frames 0/250/500/750/999 score 0→20912 |
| AC-8 | WebP assembly, 1000 frames, within 15 MiB | `spikes/out/s6_windows.json` assembly_report (commit d04bc7d) | same 10 chunk run IDs | n/a | MET | q90, 7182960 bytes, frame_count 1000, webp_frame_count 1000, within_cap true (15 MiB cap); decodes to 1000 frames |
| AC-9 | Game suite green, 4x4 refactor recorded | sprint-review round 7 fresh re-run | n/a | n/a | MET | Game suite re-run fresh in round 7: 407 passed / 0 failed / 0 skipped from demos/2048game, 405 passed / 0 failed / 2 skipped from repo root; MET under the operator 4x4 directive; src/game diff = the 4x4 refactor at 220a546 |
| AC-10 | No secrets in outputs | `spikes/out/secret_scan.json` | n/a | n/a | MET | Task 10 rework masked scan: 469 files, 0 hits, exit 0 (proof run 471 files, 9 hits confined to scanner self-match sources `spikes/secret_scan.py:115` + `tests/spikes/test_secret_scan.py`, all masked previews); header/isolation gates 10 passed; full suite 291 passed + 1 skipped; `docs/img/s6-windows.png` (80226 B) real board frame |

## AC-3 final disposition

**Verdict: NOT MET.**

Evidence basis (single reconciled verdict, identical in discovery.md §2, 2026-10-15):

- Retained Spike 2 X11 run `run_ea00fbbf020916fd` (`spikes/out/s2_x11.json`, `assert_result: pass`, `board_changed: true`, 700x800, `fallback_frames: true`, still `docs/img/s2-x11.png` 15573 B, analyze_image-verified real board).
- Fresh live Spike 5 tt-x11 run `run_da0ed9111ebd0f9e` (`spikes/out/s5_x11.json`, `status: completed`, 50 keys, 51 frames, 62.3 s, `fallback_frames: true`, still `docs/img/s5-x11.png` 16740 B).
- Fresh live Spike 5 Windows run `run_7d6992266cb9dc32` (`spikes/out/s5_windows.json`, `status: completed`, 50 keys, 51 frames, 52.5 s, `fallback_frames: true`, still `docs/img/s5-windows.png` 30179 B).
- tt-x11 fallback rerun 2026-10-15 (inside container tt-x11, `TakeTurn(storage_root=Path('.taketurn'))`): `runs.list()` returns 3 packages (`run_7e324403cac6c727`, `run_f707b11d74a84aab`, `run_ae4dfaf40d297f50`), `HAS_TARGET=False`, and `runs.load("run_ea00fbbf020916fd")` raises `taketurn.errors.RunPackageCorruptError: [TT-144] manifest_missing` (container package dir holds only `frames/` + `observations/`, no manifest). Load exit nonzero (exception raised).

Blocker text: `turn.runs` cannot load frames-only packages (TT-144, manifest_missing) — confirmed inside the tt-x11 container store itself, not just the host. The live X11 scenario succeeds (retained Spike 2 assert pass plus fresh Spike 5 live runs), but the persisted-run load criterion is not satisfied, so the verdict is honestly NOT MET.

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
2. Container-host store sync: tt-x11 run packages do not resolve on the host store. Owner: harness hygiene.
3. S6 still: `docs/img/s6-windows.png` committed as the real board frame for the d04bc7d run. Owner: closed.
4. Facade screenshot persistence: d04bc7d run persists 1000 frames (frames_missing 0); no open persistence gap on this run. Owner: closed.
5. AC-10 final scan completed by Task 10 (see the AC-10 row above); no pending cell remains in this record.
6. Game suite re-run owned by the sprint review (AC-9 limitation above).
