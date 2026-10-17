# Integration Guide — 2048 spike harness (Phase 1, throwaway)

> Scope: this guide covers the Phase 1 spike harness under
> `demos/2048game/taketurn-demo/` only. Spike code is throwaway and is removed
> in the Phase 9 cleanup. The Phase 7 product integration guide is a separate
> deliverable (tracked by TD-004).

All commands run from `demos/2048game/taketurn-demo/`.
The s2 `--platform` flag accepts only `windows` or `linux`
(the parser declares `choices=("windows", "linux")`); X11/container runs use
`--platform linux`.

## s2 — black-box attach (`spikes/s2_blackbox_attach.py`)

```text
poetry run python spikes/s2_blackbox_attach.py --platform windows --assert
poetry run python spikes/s2_blackbox_attach.py --platform linux --assert
```

Failure next steps: on `SP-E01` (launch timeout) check the game starts via
`python -m src.game.main` from `demos/2048game/`; on `SP-E02` (attach failed)
verify the window title matches `Favur 2048`; evidence lands in
`spikes/out/s2_<platform>.json`.

## s3 — MCP loopback probe (`spikes/s3_mcp_probe.py`)

```text
poetry run python spikes/s3_mcp_probe.py --assert
```

Failure next steps: on revision mismatch confirm `mcp==2.2.0` in the
game-side spike venv; on detach failure re-run without `--assert` and inspect
`spikes/out/s3_transcript.json` fields `negotiated_revision`, `tool_names`,
`detach_outcome`.

## s4 — TTIC bridge probe (`spikes/s4_ttic_probe.py`)

```text
poetry run python spikes/s4_ttic_probe.py --assert
```

Failure next steps: on registration timeout verify the bridge env vars
(`TAKETURN_TTIC_URL`, `TAKETURN_TTIC_SESSION`, `TAKETURN_TTIC_TOKEN`) reach the
child via `GameProcess` `extra_env`; on stall assertion failure compare
`spikes/out/s4_transcript.json` field `stall` against the 2 s window.

## s5 — recording probe (`spikes/s5_recording_probe.py`)

```text
poetry run python -m spikes.s5_recording_probe --platform windows --assert
poetry run python -m spikes.s5_recording_probe --platform linux --assert
```

Failure next steps: `policy_used: off` with `fallback_frames: true` is the
accepted SP-E12 fallback, not a failure; on launch failure apply the s2
next steps above, then check `spikes/out/s5_<platform>.json`.

## s6 — per-move capture (`spikes/s6_per_move_capture.py`)

```text
poetry run python spikes/s6_per_move_capture.py --moves 1000 --assert --webp
```

Failure next steps: on missing frames inspect `spikes/out/frames.jsonl` and
`s6_metrics.csv`; on WebP cap overflow lower `--moves` or re-run without
`--webp` and assemble later; the RSS verdict in `spikes/out/s6_windows.json`
must read `bounded`.
