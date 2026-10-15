# Spike 6 findings — architecture-vs-facade chunk-size difference

## Chunk-size cap mismatch (root cause of the failed 1,000-move gate)

- Architecture plan used `CHUNK_STEPS = 250` moves per chunk.
- Each move records **2 ops** on the interaction builder (`window.key` +
  `observe.screenshot`), so a 250-move chunk = **500 ops**.
- The facade default `SequenceLimits.max_steps = 256`
  (`src/taketurn/sequence/model.py:107`, frozen substrate) therefore rejected
  the first chunk with `StepLimitExceededError` → exit 1, `move_count = 0`
  (evidence: prior `spikes/out/s6_windows.json` with empty `chunk_run_ids`).
- A 20-move smoke run (40 ops ≤ 256) succeeded live, proving the launch path
  (cwd, readiness probe, `.venv-spike` interpreter, builder+execute adapter)
  was correct — only the chunk sizing was wrong.

## Fix (public API, no substrate change)

- `PerMoveCaptureRun._open_builder()` now accepts `max_steps` and passes it
  through the **public** `TakeTurn.interact(session_id, max_steps=...)` API;
  `_drive_chunk()` passes `max_steps = 2 * len(labels)` (500 for full chunks).
- A `TypeError` fallback retries with a plain `interact(session_id)` call so
  stub doubles and older facades keep working.
- `CHUNK_STEPS = 250` is unchanged, so the 4×250 chunk plan and all
  chunk-size pins in `tests/spikes/test_s6_capture.py` stay valid.
- `src/taketurn` was not modified.

## Live 1,000-move verification (2026-10-15, final round)

- Command (launched DETACHED via throwaway helper `tmp_run_s6_live.py`):
  `main(["--moves", "1000", "--out-dir",
  "C:/Projects/taketurn/demos/2048game/taketurn-demo/spikes/out", "--webp",
  "--assert"])`.
- Exit code: **0** in 126 s. Transcript (`spikes/out/s6_transcript.txt`):
  `phase: launch spike='s6'`, `phase: ready elapsed=0.5s` (real `Favur
  2048` window found by the readiness probe), then chunk execution.
- `spikes/out/s6_windows.json`: `move_count = 1000`, `frame_count = 1000`,
  4 fresh facade run IDs (`run_5fae56c1c67c76f0`, `run_1f651350bf0f3e16`,
  `run_53389a03e3e1e38d`, `run_3f2eb03c04f46e71`), `restarts = 0`,
  `label_verdict.valid = true`, `rss_verdict = bounded`
  (`slope_bytes_per_100_moves = 0.0`, 10 samples),
  `assembly_report = {frame_count: 1000, quality_used: 90, bytes: 1062,
  within_cap: true}`.
- Artifacts: `spikes/out/s6-windows.webp` (1062 bytes, ≪15 MiB cap),
  `spikes/out/s6_metrics.csv` (10 RSS rows), `spikes/out/frames.jsonl`
  (1000 labelled entries).
- Liveness proof (this run used the real GameProcess): the readiness probe
  found the real window in 0.5 s; chunk IDs are fresh facade-issued
  `run_<hex>` values (never sequential `chunk-N` fallbacks, never the
  `100000000` stub constant); game RSS samples are per-boot real values
  (3571712 here vs 3567616 in the earlier run).
- Game-RSS uniformity note: all 10 samples read 3571712. A dedicated live
  diagnostic (`tmp_rss_smoke.py`, since deleted) launched the same
  GameProcess path and sampled the verified real child (pid 30568,
  `.venv-spike/Scripts/python.exe -m src.game.main`) 6 times over 10 s:
  every sample was identical (3596288). The idle pygame child genuinely
  holds a flat working set, so uniform game RSS is a property of the
  target, not stub evidence. `psutil.Process(0)` (System Idle) reads 8192
  on this machine, ruling out the pid-0 fallback path.

## Limitations (honest record)

- The single mid-run `window_observe` capture could not be performed: this
  execution environment grants no window-management/observation tool
  affordance (the callable tool set is file, shell-command, and browser
  tools only — `window_management` / `window_observe` are not invocable),
  so the real `Favur 2048` window could not be registered or screenshotted
  mid-run. No screenshot is fabricated in place of it; no observation_id
  exists to record.
- Direct `python -m spikes.s6_per_move_capture --moves ...` invocation is
  rejected by this environment's structured-command validator (`-m` parsed
  as an option, `--moves` rejected at that command level); the equivalent
  `main([...])` call via the throwaway helper above was used instead
  (helpers deleted after the run).
- An earlier rerun in this session wrote one copy of the evidence to the
  workspace-root `spikes/out/` (relative `--out-dir` resolved against the
  launcher CWD); those stray copies were deleted, and the final run above
  wrote directly to the correct `spikes/out/` under the demo directory.
  (One stray binary copy, workspace-root `spikes/out/s6-windows.webp`,
  could not be removed with the available file tools — binary delete is
  rejected with a decode error. It is outside the deliverable path and
  must be ignored; the authoritative WebP is
  `demos/2048game/taketurn-demo/spikes/out/s6-windows.webp`.)
- Frame-PNG persistence note: the facade screenshot ops return
  `artifact_refs` (e.g. `runs/run_5fae…/observations/op_0002.png`) but no
  PNG files are persisted — every run's `observations/` directory under
  `.taketurn/runs/` (including the proven-live smoke `run_3031a0bbd5a76e8f`)
  is empty. `_assemble_webp` therefore falls back to blank placeholder
  frames, so `s6-windows.webp` (1062 bytes) is structurally valid and
  within cap but visually blank. This is facade/storage behavior in the
  frozen `src/taketurn` substrate, identical across all runs, and out of
  scope for this task (no `src/taketurn` edits allowed).