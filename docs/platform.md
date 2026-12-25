# Platform support

Honest support matrix for TakeTurn `1.0.0`. A verdict is `Verified` only with
evidence collected on that platform; anything else stays `Experimental`,
`ENVIRONMENT_LIMITED`, or `Limited`.

| Platform | Backend | Verdict | Notes |
|---|---|---|---|
| Windows 10/11 | Win32 / GDI client-area capture | Verified | Focus, input, capture, and sequences verified locally and in CI (`test-windows-headless`) |
| Linux X11 | X11 adapter | Verified on Xvfb only | Verified on Xvfb in `tt-x11` and CI (`test-linux-headless`, `test-linux-gui`); non-Xvfb desktop remains `ENVIRONMENT_LIMITED` |
| Linux Wayland | `selkies-wayland` adapter | Experimental | Selkies S1 Wayland backend (`"experimental": true` in `taketurn doctor --json`); general Wayland compositors remain `Limited` |
| macOS | None | Non-goal | No adapter and none planned; see [Non-goals](non-goals.md) |

## Optional System Dependencies

TakeTurn's Python extras are installed via `pip install "taketurn[<extra>]"`. Two
optional system-level dependencies are not installed by pip:

- **`ffmpeg` and `ffprobe` on `PATH`**: Required only for MP4 animation export
  (`tt.runs.export_animation(..., format="mp4")` or `taketurn runs export --format mp4`).
  When absent, MP4 export fails cleanly with `TT-161`. WebP export uses Pillow
  (`taketurn[media]`) and does not require `ffmpeg`.
- **X11 client libraries (`libX11`, `libXtst`, `libXext`)**: Loaded via `ctypes`
  by `LinuxX11Adapter` on Linux X11 hosts (for example `libx11-6`, `libxtst6`,
  `libxext6` on Debian/Ubuntu).

## Selkies Wayland Experimental Boundary

The `selkies-wayland` adapter is labeled experimental in `1.0.0`. Unsupported
capabilities (accessibility trees, recording tap, and audio) raise
`CapabilityUnavailableError` (`TT-090`) rather than degrading silently.

## Behavior and Historical Verdict Record

- On a host whose adapter cannot serve an operation, TakeTurn refuses loudly
  with `TT-090` instead of silently degrading.
- A window selector that matches nothing raises `TT-010`; input the backend
  rejects raises `TT-013`; a failed capture raises `TT-014`.
- Elevated targets on Windows are subject to UIPI restrictions; see
  [Troubleshooting](troubleshooting.md).
- Historical Phase 10 per-requirement Linux verdict record:
  [phase-10-linux-verdicts.md](platform/phase-10-linux-verdicts.md) (all 9 rows
  recorded as `ENVIRONMENT_LIMITED` per constraint C-13).

Error codes referenced here are defined in `src/taketurn/errors.py`: `TT-001`
(base `TakeTurnError`), `TT-090` (capability unavailable), `TT-010` (window
not found), `TT-013` (input rejected), `TT-014` (observation failed), and
`TT-161` (media encoder unavailable).
