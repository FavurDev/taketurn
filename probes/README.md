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

### probes/windows/enumerate_windows.py — Status: LANDED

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

### probes/windows/capture_gdi.py — Status: LANDED

- Run command: `poetry run python probes/windows/capture_gdi.py`
- Prerequisites: Active interactive Windows 11 desktop session; Tkinter
  available in the Poetry env (stdlib); no fixture window needed (the probe
  creates its own 300x200 Tk fixture titled TakeTurn_GDI_Capture_Fixture).
- Expected observable output (per-axis verdict line naming the concrete API):
  `CLIENT_AREA_CAPTURE: GetDC/GetClientRect + CreateCompatibleDC + CreateCompatibleBitmap + SelectObject + BitBlt + GetDIBits -> OK (cost: <ms> ms, content: pattern verified, modality: interactive (local console session: WinSta0), limitations: none)`
  On black/stale frames: `... -> FAIL (cost: <ms> ms, content: ObservationError: black frame detected, ...)` or `... stale or mismatched frame detected ...`.
- What it proves: M1 task 7 — client-area BitBlt capture of a known
  ForestGreen/Gold fixture pattern with per-capture ms cost, black/stale
  frame rejection (ObservationError mirror), and interactive vs detached
  execution modality recorded on every verdict.

### probes/windows/focus_and_input.py — Status: LANDED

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

### probes/windows/capture_accelerated.py — Status: LANDED

- Run command: `poetry run python probes/windows/capture_accelerated.py`
- Prerequisites: Active interactive Windows 11 desktop session; GPU with
  Direct3D9 HAL support.
- Expected observable output (verdict lines):
  `FIXTURE_ACCELERATION: Direct3D9 HAL -> OK (device=D3DDEVTYPE_HAL, adapter=<adapter>, driver=<driver>)`
  `CAPTURE_BACKEND: BitBlt -> OK (pattern verified, M1 VC5 match)` (or `BLACK_FRAME_REJECTED` / `CONTENT_MISMATCH` / `NEGATIVE_RESULT (...)` as first-class negative results)
  `CAPTURE_BACKEND: PrintWindow_PW_RENDERFULLCONTENT -> OK (pattern verified, M1 VC5 match)` (or negative result as above)
  `CAPTURE_BACKEND: Windows.Graphics.Capture -> NEGATIVE_RESULT (ENVIRONMENT_LIMITED_CTYPES_ONLY, M1 VC5 negative result recorded)`
  `WORKING_BACKEND: <backend>` (or `WORKING_BACKEND: NONE (All probed backends rejected or unsupported)`)
  `CAPTURE_LATENCY_MS: min=<min> ms, median=<median> ms, max=<max> ms (sample=<n>)` (when a working backend exists)
  `EXECUTION_MODALITY: <interactive | detached>`
  `ENVIRONMENT_CAVEAT: <caveat>`
  `VERDICT: ALL_AXES_PASSED` (or `VERDICT: NEGATIVE_RESULT_RECORDED`)
- What it proves: M1 task 8 / verification case 5 — whether Win32 capture
  backends can capture a genuinely hardware-accelerated Direct3D surface,
  with measured per-capture cost in ms and black/stale-frame rejection.

### probes/windows/elevated_target.py — Status: LANDED

- Run command: `poetry run python probes/windows/elevated_target.py`
- Prerequisites: Elevated Administrator workspace session; Windows 11 desktop
  for live runs (headless CI yields ENVIRONMENT_LIMITED verdicts).
- Expected observable output (per-axis verdict lines naming the concrete API):
  `ELEVATED_TARGET_FOCUS: ENVIRONMENT_LIMITED [API=SetForegroundWindow, RETURN=0, ERROR=1400, MODALITY=interactive]`
  `MODALITY: interactive`
  `ENVIRONMENT_CAVEAT: Elevated Administrator workspace session detected; non-elevated child probe spawned`
  `VERDICT: ALL_AXES_RECORDED`
- What it proves: M1 task 9 — UIPI/integrity-level restriction across the
  non-elevated-to-elevated boundary via token de-escalation
  (OpenProcessToken/GetTokenInformation TokenElevation, CreateRestrictedToken
  DISABLE_MAX_PRIVILEGE + medium-integrity label S-1-16-8192,
  CreateProcessAsUserW with subprocess fallback); restrictions recorded as
  capability limits, every verdict carrying execution modality and the
  elevated-workspace caveat.

## Linux Probes

### probes/linux/capture.py — Status: LANDED

- Run command: `poetry run python probes/linux/capture.py`
- Prerequisites: Native Linux host with an active X11 (DISPLAY=:0) or Wayland (WAYLAND_DISPLAY=wayland-0) desktop session; Xvfb installed for headless runs; stdlib + ctypes only.
- Expected observable output (fixed-schema verdict lines):
  `CAPTURE_VERDICT: axis=client_area_capture session=x11 api=XGetImage verdict=<verdict> cost=<ms>ms content=<status> limitations=<msg> env=<marker>`
  `CAPTURE_VERDICT: axis=client_area_capture session=wayland api=xdg-desktop-portal verdict=<OK|BLOCKED|UNSUPPORTED> cost=<ms>ms content=<status> limitations=<msg> env=<marker>`
  `CAPTURE_VERDICT: axis=client_area_capture session=headless api=Xvfb verdict=<OK|UNSUPPORTED|ENVIRONMENT_LIMITED> cost=<ms>ms content=<status> limitations=<msg> env=<marker>`
  On non-Linux hosts: `CAPTURE_VERDICT: axis=client_area_capture session=none api=linux_capture_probe verdict=ENVIRONMENT_LIMITED cost=0.00ms content=untested limitations=non-linux platform env=re-run on Linux with X11 or Wayland` (exit 0).
  Re-run instructions: X11 via `DISPLAY=:0 python probes/linux/capture.py`, Wayland via `WAYLAND_DISPLAY=wayland-0 python probes/linux/capture.py`, headless via `xvfb-run -a python probes/linux/capture.py`.
- What it proves: M1 capture under Linux — X11 via XGetImage/XComposite, Wayland via xdg-desktop-portal ScreenCapture and wlr-screencopy (BLOCKED vs UNSUPPORTED taxonomy), headless via Xvfb presence-vs-active distinction, with ms cost and black/stale-frame rejection.

### probes/linux/focus_and_input.py — Status: LANDED

- Run command: `poetry run python probes/linux/focus_and_input.py`
- Prerequisites: Native Linux host with an active interactive desktop session
  (X11 via `DISPLAY=:0` or Wayland via `WAYLAND_DISPLAY=wayland-0`); stdlib + ctypes only.
- Expected observable output (fixed-schema verdict lines):
  `SESSION_DETECTION: type=<x11|wayland|headless> detail=<env detail>`
  `FOCUS_MANAGEMENT: session=<session> backend=XSetInputFocus verdict=<verdict> limitations=<msg> env=<marker>`
  `KEYBOARD_INJECTION: session=<session> backend=XTestFakeKeyEvent verdict=<verdict> limitations=<msg> env=<marker>`
  `POINTER_INJECTION: session=<session> backend=XTestFakeButtonEvent verdict=<verdict> limitations=<msg> env=<marker>`
  `BOUNDS_REJECTION: session=<session> backend=XGetWindowAttributes verdict=<verdict> limitations=<msg> env=<marker>`
  `HELD_INPUT_CLEANUP: session=<session> backend=XQueryKeymap verdict=<verdict> limitations=<msg> env=<marker>`
  On non-Linux/headless hosts: `ENVIRONMENT_CAVEAT`, 5 `ENVIRONMENT_LIMITED` lines,
  `RE_RUN_INSTRUCTION: Execute under native Linux with active display: DISPLAY=:0 poetry run python probes/linux/focus_and_input.py`,
  `VERDICT: ENVIRONMENT_LIMITED` (exit 0).
- What it proves: M1 verification cases 3 & 4 under Linux — held-input release
  on abrupt worker exit (RELEASED/STUCK) and pre-dispatch pointer bounds
  rejection with zero platform calls.

### probes/linux/enumerate_windows.py — Status: LANDED

- Run command: `poetry run python probes/linux/enumerate_windows.py`
- Prerequisites: Native Linux host with an active X11 (DISPLAY=:0) or Wayland (WAYLAND_DISPLAY=wayland-0) desktop session; on Windows/headless hosts the probe emits ENVIRONMENT_LIMITED with a re-run instruction.
- Expected observable output (6-field verdict lines):
  `AXIS: TOP_LEVEL_ENUMERATION | SESSION: x11 | API: libX11.so.6 / _NET_CLIENT_LIST | VERDICT: OK | LIMITATIONS: none | ENV: native_linux`
  `AXIS: IDENTITY_STABILITY | SESSION: x11 | API: libX11.so.6 / _NET_WM_PID | VERDICT: OK | LIMITATIONS: none | ENV: native_linux`
  Under Wayland: `AXIS: TOP_LEVEL_ENUMERATION | SESSION: wayland | API: wayland-client / ext-foreign-toplevel-list-v1 | VERDICT: BLOCKED | LIMITATIONS: Wayland client isolation: foreign-toplevel protocol restricted to privileged shell/compositor components | ENV: native_linux`
- What it proves: M1 tasks 10 and 11 / verification case 6 — X11 top-level enumeration via libX11.so.6, PID-bound identity stability across title change, and definite Wayland BLOCKED verdict naming compositor isolation.

### probes/linux/bounds_and_scaling.py — Status: LANDED

- Run command: `poetry run python probes/linux/bounds_and_scaling.py`
- Prerequisites: Native Linux desktop session (X11 via `DISPLAY=:0` with
  optional `python-xlib` installed, or Wayland via `WAYLAND_DISPLAY=wayland-0`);
  stdlib only otherwise.
- Expected observable output (per-axis verdict lines naming the concrete API):
  `SESSION_DETECTION: EnvironmentVariables -> OK (session=<X11|WAYLAND|HEADLESS>)`
  `BOUNDS: Xlib.XGetGeometry / _NET_FRAME_EXTENTS -> OK (client=<w>x<h>, window=<ww>x<wh>, decoration delta: dx=<dx>, dy=<dy>)`
  `COORDINATE_ROUNDTRIP: Client-to-screen-to-client via TranslateCoordinates -> OK (delta 0 px, tolerance 0 px)`
  `SCALING_FACTOR: X11 Xft.dpi -> OK (DPI=<val>, scale=<factor>x)`
  `MULTI_MONITOR: X11 XRandR -> OK (monitors=<count>)`
  plus the `=== COORDINATE_CONVERSION_FINDINGS ===` block.
  On Wayland: `UNSUPPORTED` verdicts naming the compositor restriction.
  On headless/Windows: `ENVIRONMENT_LIMITED` verdicts with re-run instruction
  (`DISPLAY=:0 poetry run python probes/linux/bounds_and_scaling.py`).
- What it proves: M1 verification case 2 — client vs window bounds delta,
  scaling/DPI, and lossless coordinate-space round-trip (0 px tolerance)
  under X11, with definite Wayland/headless verdicts.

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

### probes/mcp/probe_revision_guard.py — Status: LANDED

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

### probes/mcp/probe_operations.py — Status: LANDED

- Run command: `poetry run python probes/mcp/probe_operations.py`
- Prerequisites: Poetry env with the pinned `mcp` SDK 2.2.0 installed; the
  probe launches `probes/mcp/fixture_server.py` itself as a stdio subprocess
  (`--revision 2026-07-28 --transport stdio`), no manual server start needed.
- Expected observable output:
  `OPERATION_TOOLS_LIST: PASS`
  `OPERATION_TOOLS_CALL: PASS`
  `OPERATION_RESOURCES_LIST: PASS`
  `OPERATION_RESOURCES_READ: PASS`
  `STRUCTURED_CONTENT_PRESERVATION: PASS`
  `TEXT_CONTENT_TYPE_PRESERVED: PASS`
  `OPERATIONS_VERDICT: PASS`
  `EVIDENCE_TRAIL:` (with `sdk_version=` plus raw `tools_list=`,
  `tools_call=`, `resources_list=`, `resources_read=`, and
  `structured_content=` payloads for Task 5 / Task 7 consumption)
- What it proves: M2 verification cases 3 and 5 — the four foundational MCP
  client operations succeed against the current-revision fixture, and
  `structuredContent` (`{echo, timestamp, length}`) is preserved intact with
  text content blocks left uncoerced.

### probes/mcp/probe_transports.py — Status: LANDED

- Run command: `poetry run python probes/mcp/probe_transports.py`
- Prerequisites: Poetry env with the pinned `mcp` SDK 2.2.0 installed; the
  probe launches `probes/mcp/fixture_server.py` itself as subprocesses
  (stdio child plus Streamable HTTP on a free 127.0.0.1 port), no manual
  server start needed.
- Expected observable output:
  `TRANSPORT_PARITY_STDIO: PASS`
  `TRANSPORT_PARITY_STREAMABLE_HTTP: PASS`
  `TRANSPORT_PARITY_VERDICT: PASS`
  `CAPABILITY_SURFACING_UNADVERTISED: <error class or empty result>`
  `TASKS_EXTENSION_STATUS: NOT_IMPLEMENTED`
  `AUTH_HEADER_CONFIGURATION: SUPPORTED`
  `CREDENTIAL_REDACTION_VERIFIED: PASS`
  `LEGACY_SSE_REQUIRED: FALSE`
  `TRANSPORTS_PROBE_VERDICT: PASS`
  `ENVIRONMENT_CAVEATS: platform=Windows 11 AMD64, host=127.0.0.1, mode=subprocess`
  `EVIDENCE_TRAIL:` (with `sdk_version=`, `stdio_result=`,
  `http_result=`, `parity_matched=`, `unsupported_capability=`,
  `tasks_status=`, and redacted `auth_config=` payloads for Task 7 consumption)
- What it proves: M2 verification cases 4 and 6 — the same tools/call over
  stdio and Streamable HTTP produces equivalent results, unadvertised
  capability surfacing is recorded definitively, Tasks extension absence is
  confirmed, bearer credentials never leak, and legacy SSE is not required.

## TTIC Probes

### probes/ttic/listener_sketch.py — Status: LANDED

- Run command: `poetry run python probes/ttic/listener_sketch.py`
- Prerequisites: Poetry env with the `websockets` library installed; loopback
  networking on 127.0.0.1; no fixture window needed (in-process dispatch core
  is headless; the runner binds a random free port).
- Expected observable output (transcript verdict lines):
  `TRANSCRIPT: case=REGISTER_SUCCESS method=taketurn/register response=<payload> verdict=PASS`
  `TRANSCRIPT: case=INVALID_TOKEN method=taketurn/register response=<payload> verdict=PASS`
  `TRANSCRIPT: case=VERSION_REJECTION method=taketurn/register response=<payload> verdict=PASS`
  `TRANSCRIPT: case=OVERSIZED_MESSAGE method=UNKNOWN response=<payload> verdict=PASS`
  plus the startup banner `TTIC_LISTENER: Listening on ws://127.0.0.1:<port> (session=sess-123)`.
- What it proves: M3 verification cases 2-5 backing — token/session/version
  rejection codes (-32000/-32001/-32600), 1 MiB bound (-32002), parse
  resilience (-32700), hybrid error model (protocol error envelope vs
  isError:true result envelope), and 5 s call-timeout enforcement.

### probes/ttic/client_sketch.py — Status: LANDED

- Run command: `poetry run python probes/ttic/client_sketch.py --host 127.0.0.1 --port 8765`
  (failure modes: `poetry run python probes/ttic/client_sketch.py --mode invalid_token`)
- Client run modes (`--mode` choices): `happy_path`, `invalid_token`, `wrong_session`, `unsupported_version`, `malformed_json`, `unknown_request_id`, `duplicate_response`, `oversized_message`
- Prerequisites: Poetry env with the `websockets` library installed; the
  listener sketch (`probes/ttic/listener_sketch.py`) running on loopback
  127.0.0.1; no fixture window needed (unit tests run headless with an
  injected mock transport, no live sockets).
- Expected observable output (fixed-schema verdict lines):
  `VERDICT: case=<case> method=<method> observed=<response_summary> status=<PASS|FAIL>`
  e.g. `VERDICT: case=happy_path_register method=taketurn/register observed=SUCCESS status=PASS`.
  Note: `TRANSCRIPT:` lines are emitted exclusively by listener_sketch.py, not by client_sketch.py.
- What it proves: M3 task 11 client sketch backing verification cases 2-6 —
  outbound registration handshake, tools/list and tools/call with
  structuredContent, hybrid error model (protocol error envelope vs
  isError:true result), and the 7 failure-mode payloads with fail-fast
  CLI validation (exit code 2) before any connection attempt.
## TTIC Probes & M3 Verification Cases

Re-run each M3 verification case via the listener + client sketches, or via the pytest suite (test_ttic_v1_verification_cases).

Listener (run in one terminal):

- `poetry run python probes/ttic/listener_sketch.py --token SECRET --session-id sess-123`

Client re-run commands per M3 verification case (run against the listener above):

- Listener with explicit host/port: `poetry run python probes/ttic/listener_sketch.py --host 127.0.0.1 --port 8765 --token SECRET --session-id sess-123`
- Client with explicit host/port: `poetry run python probes/ttic/client_sketch.py --host 127.0.0.1 --port 8765 --mode happy_path`
- Expected output: `VERDICT: case=happy_path_register method=taketurn/register observed=SUCCESS status=PASS`
- happy_path: `poetry run python probes/ttic/client_sketch.py --mode happy_path`
- invalid_token: `poetry run python probes/ttic/client_sketch.py --mode invalid_token`
- wrong_session: `poetry run python probes/ttic/client_sketch.py --mode wrong_session`
- unsupported_version: `poetry run python probes/ttic/client_sketch.py --mode unsupported_version`
- malformed_json: `poetry run python probes/ttic/client_sketch.py --mode malformed_json`
- unknown_request_id: `poetry run python probes/ttic/client_sketch.py --mode unknown_request_id`
- duplicate_response: `poetry run python probes/ttic/client_sketch.py --mode duplicate_response`
- oversized_message: `poetry run python probes/ttic/client_sketch.py --mode oversized_message`

Full verification suite:

- `poetry run pytest tests/test_ttic_v1_verification_cases.py -v`
- `pytest tests/test_ttic_v1_verification_cases.py`
