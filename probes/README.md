# TakeTurn Phase 1 — Platform & Protocol Probes

This directory holds the standalone, disposable research probes for TakeTurn
Phase 1 (Sprint 1: Windows platform baselines part 1 + MCP protocol lock start).
Each probe is a single self-contained script run from the workspace root via
the Poetry environment. Probe scripts land in Waves 2–3 (Tasks 3–7); until
then every entry below is marked PENDING and must not be executed.

## ADR-013 Boundary Statement

Per ADR-013 (Phase 1 delivers reports and drafts, not library implementation):

- Probes are standalone, disposable research instruments under Phase 1.
- Probes are NEVER imported by any module under `src/taketurn/`.
- Probes are excluded from the Python package build and distribution wheels.
- Probes carry zero API-stability obligations.
- Probes have NO shared utility module; probes NEVER import each other.
- Probes import only the Python standard library and directly probed
  third-party dependencies (Win32 APIs via stdlib ctypes, the pinned `mcp` SDK).

No `__init__.py` files exist under `probes/` — probes are standalone scripts,
not importable packages. Nothing under `src/` references `probes/`.

## Global Prerequisites

- Windows 11 machine with an active interactive desktop session (required for
  Win32 window enumeration, focus, and input injection in the windows probes).
- Python 3.13 in the active Poetry virtualenv (`poetry env info`).
- Pinned `mcp` SDK dev-dependency installed once Task 2 lands
  (`poetry run python -c "import mcp"`).
- Local loopback networking enabled (127.0.0.1) for the MCP fixture server.
- A benign target fixture window (e.g. Notepad or a Tk window per ADR-012)
  open for the Windows interaction probes.
- Verify DPI scaling is active before running the DPI probe (check Windows
  Settings > System > Display > Scale to confirm the scale factor).

## Windows Probes

### probes/windows/enumerate_windows.py — Status: PENDING

- Run command: `poetry run python probes/windows/enumerate_windows.py`
- Prerequisites: Active interactive Windows 11 desktop session; a benign
  fixture window (e.g. Notepad) open.
- Expected observable output (per-axis verdict lines naming the concrete API):
  `ENUMERATION: EnumWindows -> OK (found N windows)`
  `IDENTITY_STABILITY: Process ID match across title change -> OK (PID <pid> retained)`
  `RESTART_DISTINCTION: New process after restart -> OK (old handle stale, new handle bound)`
- What it proves: M1 verification case 1 — window enumeration works and window
  identity is stably bound by process identity (PID), not volatile titles.

### probes/windows/bounds_and_dpi.py — Status: LANDED

- Run command: `poetry run python probes/windows/bounds_and_dpi.py`
- Prerequisites: Active Windows 11 desktop; benign fixture window open;
  DPI scaling active.
- Expected observable output (per-axis verdict lines naming the concrete API):
  `BOUNDS: GetClientRect / GetWindowRect -> OK (decoration delta: dx=<w>, dy=<h>)`
  `COORDINATE_ROUNDTRIP: Client-to-screen-to-client via MapWindowPoints -> OK (delta 0 px)`
  `DPI_AWARENESS: GetDpiForWindow -> OK (DPI=<val>, scale=<factor>x)`
  `MULTI_MONITOR: EnumDisplayMonitors -> OK (monitors=<count> or ENVIRONMENT_LIMITED: single monitor)`
- What it proves: M1 verification case 2 — client vs window bounds delta,
  DPI awareness, and lossless coordinate-space round-trip on DPI-scaled
  displays.

### probes/windows/focus_and_input.py — Status: PENDING

- Run command: `poetry run python probes/windows/focus_and_input.py`
- Prerequisites: Active Windows 11 desktop session; benign fixture window open.
- Expected observable output (per-axis verdict lines naming the concrete API):
  `FOCUS_MANAGEMENT: SetForegroundWindow / BringWindowToTop -> OK (retry count <N>)`
  `KEYBOARD_INJECTION: SendInput (press/down/up/text/hotkey) -> OK`
  `POINTER_INJECTION: SendInput (click/dblclick/move/drag/scroll) -> OK`
  `BOUNDS_REJECTION: Pointer coordinate outside client bounds -> REJECTED_BEFORE_DISPATCH`
  `HELD_INPUT_CLEANUP: Abrupt process exit mid-hold -> OK (no stuck keys/buttons in target)`
- What it proves: M1 verification cases 3 & 4 — focus retry policy,
  SendInput injection reliability, pre-dispatch pointer bounds checking, and
  guaranteed release of held input on abrupt termination.

## MCP Probes

### probes/mcp/fixture_server.py — Status: LANDED

Launch Mode A — current revision (2026-07-28):

- Run command: `poetry run python probes/mcp/fixture_server.py --revision 2026-07-28 --transport stdio`
  (alternate transport: `poetry run python probes/mcp/fixture_server.py --revision 2026-07-28 --transport streamable-http --port 8000`)
- Prerequisites: Poetry env with the pinned `mcp` SDK installed (Task 2).
- Expected observable output:
  `FIXTURE_SERVER: Listening on loopback (revision=2026-07-28, tools=1, resources=1)`
- What it proves: M2 task 2 — a standards-compliant MCP server exposing a
  tool with structuredContent for the protocol-lock probes.

Launch Mode B — older revision fallback:

- Run command: `poetry run python probes/mcp/fixture_server.py --revision 2024-11-05 --transport stdio`
  (alternate transport: `poetry run python probes/mcp/fixture_server.py --revision 2024-11-05 --transport streamable-http --port 8001`)
- Prerequisites: Poetry env with the pinned `mcp` SDK installed (Task 2).
- Expected observable output:
  `FIXTURE_SERVER: Listening on loopback (revision=2024-11-05, legacy initialize mode)`
- What it proves: M2 task 4 — a downgrade test target presenting a
  deliberately earlier protocol revision for protocol-lock verification.

### probes/mcp/probe_revision_guard.py — Status: PENDING

- Run command: `poetry run python probes/mcp/probe_revision_guard.py`
- Prerequisites: A running instance of fixture_server.py in both modes
  (sequentially or concurrently) on loopback.
- Expected observable output:
  `MCP_CONNECT_CURRENT: Negotiated revision 2026-07-28 -> OBSERVED (or NOT_EXPOSED)`
  `MCP_CONNECT_OLDER: Downgrade against 2024-11-05 -> DETECTED (or UNDETECTED or COULD_NOT_DETERMINE)`
  `REVISION_GUARD_VERDICT: <FEASIBLE | FEASIBLE_WITH_CAVEATS | INFEASIBLE>`
  `ESCALATION: <NONE | REQUIRED_FOR_BLOCKER_REGISTER>`
- What it proves: M2 verification cases 1 & 2 — whether the SDK exposes the
  negotiated revision and whether silent legacy fallback is detectable,
  giving the definitive verdict for ADR-006.
