# Integration Guide — 2048 spike harness (Phase 2 Sprint 1)

> Scope: this guide covers the Phase 1 spike harness under
> `demos/2048game/taketurn-demo/` only. Spike code is throwaway and is removed
> in the Phase 9 cleanup. The Phase 7 product integration guide is a separate
> deliverable (tracked by TD-004).

All commands run from `demos/2048game/taketurn-demo/` using the
`python -m spikes.<module>` form. The s2/s5 `--platform` flag accepts only
`windows` or `linux` (parser choices); X11/container runs use
`--platform linux`. Never pass `--platform x11`.

## Prerequisites

- Harness environment: the taketurn-demo Poetry env (`poetry install` from
  `demos/2048game/taketurn-demo`). All commands below run from
  `demos/2048game/taketurn-demo/`.
- Game environment: separate CPython 3.13 interpreter with pygame installed,
  under `demos/2048game/.venv-spike`. The game side never imports taketurn.
- Python versions: harness Python 3.11 or newer; game interpreter CPython 3.13.
- Display: Windows host needs an interactive desktop; Linux runs target X11
  (use `--platform linux`, with Xvfb or a real X server when headless).

## s2 — black-box attach (`spikes.s2_blackbox_attach`)

```console
python -m spikes.s2_blackbox_attach --platform windows --assert
```

Evidence: `spikes/out/s2_windows.json` (`s2_linux.json` with
`--platform linux`). Phase 1 reference: `s2_windows.json` / `s2_linux.json`
retained under `spikes/out/`.

Failure guidance: SP-E01 launch timeout is the most likely failure — remedy:
confirm the game starts via `python -m src.game.main` from `demos/2048game/`
and raise `--launch-timeout`. SP-E04 focus refused — remedy: verify the window
title matches `Favur 2048` and the desktop is unlocked.

## s3 — MCP loopback probe (`spikes.s3_mcp_probe`)

```console
python -m spikes.s3_mcp_probe --assert
```

Evidence: `spikes/out/s3_transcript.json`. Phase 1 reference fields:
`negotiated_revision`, `tool_names`, `detach_outcome`.

Failure guidance: SP-E07 revision mismatch is the most likely failure —
remedy: confirm `mcp==2.2.0` in the game-side spike venv. SP-E08 detach
failure — remedy: re-run without `--assert` and inspect `detach_outcome` in
`s3_transcript.json`.

## s4 — TTIC bridge probe (`spikes.s4_ttic_probe`)

```console
python -m spikes.s4_ttic_probe --assert
```

Evidence: `spikes/out/s4_transcript.json`. Phase 1 reference field: `stall`
checked against the 2 s window.

Failure guidance: SP-E11 bridge registration timeout is the most likely
failure — remedy: verify `TAKETURN_TTIC_URL` / `TAKETURN_TTIC_SESSION` /
`TAKETURN_TTIC_TOKEN` reach the child via `GameProcess` `extra_env`. SP-E04
focus refused — remedy: same desktop/title check as s2.

## s5 — recording probe (`spikes.s5_recording_probe`)

```console
python -m spikes.s5_recording_probe --platform windows --assert
```

Evidence: `spikes/out/s5_windows.json` (`s5_linux.json` with
`--platform linux`). `policy_used: off` with `fallback_frames: true` is the
accepted SP-E12 fallback, not a failure.

Failure guidance: SP-E12 video-unavailable fallback is the most likely outcome
— remedy: accept the frames fallback and check `fallback_frames` in the
evidence. On launch failure apply the s2 SP-E01 steps first.

## s6 — per-move capture (`spikes.s6_per_move_capture`)

```console
python -m spikes.s6_per_move_capture --moves 100 --assert --webp
```

Evidence: `spikes/out/s6_windows.json` plus `spikes/out/frames.jsonl` and
`s6_metrics.csv`.

Failure guidance: missing frames (`frames.jsonl` shortfall) is the most likely
failure — remedy: lower `--moves` or re-run without `--webp` and assemble
later; the RSS verdict in `s6_windows.json` reads `bounded`.

## Instrumentation Enablement

Completed in Phase 2 Sprint 3 (plan Task 4.3).

## Main-Thread Model

Completed in Phase 2 Sprint 3 (plan Task 4.3).
