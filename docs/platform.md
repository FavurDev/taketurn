# Platform support

Honest support matrix. A verdict is `Verified` only with evidence collected on
that platform; anything else stays `ENVIRONMENT_LIMITED` or `Limited`, and no
PASS verdict for Linux is claimed without a remote CI run URL (per constraint
C-13).

| Platform | Backend | Verdict | Notes |
|---|---|---|---|
| Windows 10/11 | Win32 / GDI client-area capture | Verified on this host | Focus, input, capture, and sequences exercised here |
| Linux X11 | X11 adapter | ENVIRONMENT_LIMITED | Pending remote CI evidence; no PASS verdict claimed |
| Linux Wayland | Wayland | Limited | Compositor restrictions apply to focus, input, and capture |
| macOS | None | Non-goal | No adapter and none planned; see [Non-goals](non-goals.md) |

Notes:

- On a host whose adapter cannot serve an operation, TakeTurn refuses loudly
  with `TT-090` instead of silently degrading.
- A window selector that matches nothing raises `TT-010`; input the backend
  rejects raises `TT-013`; a failed capture raises `TT-014`.
- Elevated targets on Windows are subject to UIPI restrictions; see
  [Troubleshooting](troubleshooting.md).

See the per-requirement Linux verdict record at [phase-10-linux-verdicts.md](platform/phase-10-linux-verdicts.md): all 9 Linux rows are ENVIRONMENT_LIMITED with qualified reasons and rerun commands; no PASS for Linux is claimed without a remote CI run URL (per constraint C-13).

Error codes referenced here are defined in `src/taketurn/errors.py`: `TT-001`
(base `TakeTurnError`), `TT-090` (capability unavailable), `TT-010` (window
not found), `TT-013` (input rejected), `TT-014` (observation failed).
