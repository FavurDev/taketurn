# Windows Platform Discovery Report — Sprint 1 Capability Baselines

Phase: 1 | Sprint: 1 | Authoring Date: 2026-09-18
Task Reference: Task 8 (registry://sprints/phase-1-sprint-1.md)
Architecture Reference: ADR-008 (PlatformAdapter), ADR-013 (No library code in Phase 1)

## 1. Evidence Sources

Document Evidence Sources:

1. Window Enumeration and Stable Identity Probe:
   - Path: probes/windows/enumerate_windows.py
   - Commit SHA: 5f73641
   - Execution Modality: Interactive console session / automated fixture run
   - Exit Code: 0
2. Bounds, Coordinates, DPI, and Multi-Monitor Probe:
   - Path: probes/windows/bounds_and_dpi.py
   - Commit SHA: fd21c2b
   - Execution Modality: Interactive desktop session with tkinter fixture
   - Exit Code: 0
3. Focus Management, Input Injection, and Held-Input Cleanup Probe:
   - Path: probes/windows/focus_and_input.py
   - Commit SHA: c35d3d3
   - Primary Baseline Run: Interactive session (commit c35d3d3, Exit 0)
   - Divergent Re-run: Detached / non-interactive agent runner (Exit 0)

## 2. Environment Caveats and Execution Context

1. Elevated Administrator Session and UIPI bypass:
   - The desktop environment runs with Administrator privileges
     (shell32.IsUserAnAdmin() == True).
   - User Interface Privilege Isolation (UIPI) is bypassed, allowing
     cross-integrity messaging.
   - Limitation: Standard-user desktop sessions may enforce strict UIPI
     message filtering.
2. Windows 11 Modern Notepad PID-Sharing:
   - Notepad.exe fixture instances are hosted within a single multi-tab
     container process (e.g. PID 40292); single-instance Notepad host PID
     sharing applies.
   - New subprocess launches delegate to the pre-existing host PID.
   - Limitation: Restart distinction must be verified by HWND invalidation
     (IsWindow == False) and distinct HWND binding rather than PID change alone.
3. Mandatory Focus Retry Policy:
   - Windows desktop focus stealing restrictions prevent instantaneous
     SetForegroundWindow success; mandatory focus retry policy applies.
   - Mandatory retry policy: max_retries=5 with 100ms interval
     (FocusManager pattern).
   - Limitation: Keyboard injection must verify
     GetForegroundWindow == target_hwnd before dispatch.
4. Detached-Context Execution Divergence:
   - When probes run in a headless/detached background agent context without
     an active interactive desktop:
     - SetForegroundWindow/BringWindowToTop cannot steal focus ->
       FOCUS_RETRY_EXHAUSTED.
     - Keyboard injection aborts pre-dispatch -> BLOCKED.
     - Worker subprocess held-input cleanup polling detects stuck state -> STUCK.
   - Pointer injection and pre-dispatch bounds rejection remain operational
     (OK / REJECTED_BEFORE_DISPATCH).
   - Limitation: Windows interactive input automation requires an unlocked
     interactive desktop session.

## 3. Sprint-1 Windows Capability Table

| Capability | API Selected | Verdict | Measured Values | Limitations |
|---|---|---|---|---|
| Window Enumeration | user32.EnumWindows, user32.IsWindowVisible, user32.GetWindowTextW, user32.GetClassNameW, user32.GetWindowThreadProcessId, kernel32.QueryFullProcessImageNameW | OK — ENUMERATION: EnumWindows -> OK (found 58 windows); ENUMERATION: EnumWindows -> OK (found 59 windows) | 58-59 visible top-level windows enumerated; PID and process executable names resolved | Must filter invisible/tool windows via IsWindowVisible; process name resolution requires PROCESS_QUERY_LIMITED_INFORMATION (0x1000) |
| Window Identity Stability | user32.SetWindowTextW, user32.GetWindowThreadProcessId, user32.IsWindow | OK — IDENTITY_STABILITY: Process ID match across title change -> OK (PID 40292 retained); RESTART_DISTINCTION: New process after restart -> OK (old handle stale, new handle bound); ENVIRONMENT_CAVEAT: Single-instance Notepad host shared across fixtures (host PID 40292); restart distinguished by window handle. | PID 40292 retained across title mutation; old HWND stale (IsWindow returned False), new HWND resolved | Title matching is unstable as primary key; Win11 single-instance hosting shares PID across instances |
| Client and Window Bounds | user32.GetClientRect, user32.GetWindowRect | OK — BOUNDS: GetClientRect / GetWindowRect -> OK (decoration delta: dx=22, dy=56) | Client Rect: (0, 0, 400, 300); Window Rect: (1720, 930, 2142, 1286); Window extent: 422x356; Decoration delta: dx=22, dy=56 (border_x=11, titlebar_y=45) | GetClientRect returns (0, 0, width, height) origin; does not provide absolute screen position |
| Coordinate Conversion | user32.ClientToScreen, user32.ScreenToClient, user32.MapWindowPoints | OK — COORDINATE_ROUNDTRIP: Client-to-screen-to-client via MapWindowPoints -> OK (delta 0 px, tolerance 0 px) | Test client point (50, 50) -> Screen point (1731, 986) -> Recovered client point (50, 50); Max delta: 0 px; Tolerance: 0 px | Screen coordinates are brittle under window movement; mapping rule must resolve client origin offsets dynamically |
| DPI Scaling and Awareness | user32.SetProcessDpiAwarenessContext, user32.GetDpiForWindow, user32.GetDpiForSystem, shcore.SetProcessDpiAwareness | OK — DPI_AWARENESS: GetDpiForWindow -> OK (DPI=144, scale=1.50x) | DPI: 144; Scale Factor: 1.50x; Awareness Context: Per-Monitor v2 (-4) | Fallback to System DPI or 96 DPI required if Per-Monitor v2 is unavailable on legacy Windows |
| Multi-Monitor Topology | user32.EnumDisplayMonitors, user32.GetMonitorInfoW | OK — MULTI_MONITOR: EnumDisplayMonitors -> OK (monitors=3) | 3 monitors enumerated; virtual desktop span geometry captured | Single-monitor environments trigger ENVIRONMENT_LIMITED status; coordinate spaces span negative virtual screen coordinates for secondary monitors placed left/top of primary |
| Foreground and Focus Management | user32.SetForegroundWindow, user32.BringWindowToTop, user32.GetForegroundWindow | CONDITIONAL — Interactive: FOCUS_MANAGEMENT: SetForegroundWindow / BringWindowToTop -> OK (retry count 1); Detached Re-run: FOCUS_MANAGEMENT: SetForegroundWindow / BringWindowToTop -> FOCUS_RETRY_EXHAUSTED (focus-steal restriction recorded) | Interactive acquisition succeeded within retry 1; detached re-run exhausted 5 retries @ 100ms | OS focus-stealing prevention blocks foreground activation from background/non-interactive sessions; mandatory polling retry required |
| Keyboard Input Injection | user32.SendInput (INPUT_KEYBOARD, KEYEVENTF_KEYUP, KEYEVENTF_UNICODE) | CONDITIONAL — Interactive: KEYBOARD_INJECTION: SendInput (press/down/up/text/hotkey) -> OK; Detached Re-run: KEYBOARD_INJECTION: SendInput (press/down/up/text/hotkey) -> BLOCKED (focus verification failed before keyboard dispatch: FOCUS_RETRY_EXHAUSTED) | Injected virtual keys (VK 0x41), Unicode strings ("Hello"), and hotkey combinations (Ctrl+A); 0 events dispatched when focus verification fails | Focus verification is a hard pre-condition before keyboard dispatch; unverified dispatch leaks input to arbitrary desktop applications |
| Pointer Input Injection | user32.SendInput (INPUT_MOUSE, MOUSEEVENTF_MOVE, MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP, MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_WHEEL) | OK — POINTER_INJECTION: SendInput (click/dblclick/move/drag/scroll) -> OK; BOUNDS_REJECTION: Pointer coordinate outside client bounds -> REJECTED_BEFORE_DISPATCH | Client coordinates mapped to 0-65535 normalized absolute desktop space; Out-of-bounds coordinates (-10, 50), (500, 200), (50, -5), (100, 450) rejected with zero SendInput calls | Pointer movements require absolute desktop coordinate translation; coordinates outside client bounds must be rejected pre-dispatch |
| Held-Input Cleanup | Subprocess termination mid-hold, user32.GetAsyncKeyState, user32.GetKeyState | CONDITIONAL — Interactive: HELD_INPUT_CLEANUP: Abrupt process exit mid-hold -> OK (no stuck keys/buttons in target); Detached Re-run: HELD_INPUT_CLEANUP: Abrupt process exit mid-hold -> STUCK | Dual polling of GetAsyncKeyState and GetKeyState for VK_SHIFT (0x10) and VK_LBUTTON (0x01) after worker os._exit(0); settle delay: 50ms | OS automatically cleans up physical synthetic input on process termination in interactive sessions; in detached background sessions synthetic holds remain latched in target message queues |

## 4. Sprint-2 Pending Capture Axes

1. Client-area visual capture — PENDING SPRINT 2
   - Target APIs to probe: user32.PrintWindow (PW_RENDERFULLCONTENT), GDI
     BitBlt, Windows Graphics Capture (WGC / GraphicsCaptureItem).
   - Rationale: Sprint 1 focused on window management and input; visual capture
     spike allocated to Sprint 2.
2. Hardware-accelerated / Direct3D capture — PENDING SPRINT 2
   - Target APIs to probe: Desktop Duplication API (DXGI), Windows Graphics
     Capture (WGC), D3D11 staging textures.
   - Rationale: High-frequency frame acquisition for game/hardware-accelerated
     windows requires dedicated latency benchmarking.
3. Elevated-target interaction and privilege boundaries — PENDING SPRINT 2
   - Target APIs to probe: UIPI message passing from standard user to elevated
     windows, manifest uiAccess=true requirements.
   - Rationale: Systematic evaluation of standard-user vs elevated-target
     permission barriers scheduled for Sprint 2.

## 5. Synthesis Summary

All ten Sprint-1 axes recorded with concrete APIs, verbatim probe verdict
lines, measured values, and explicit limitations. Conditional axes (focus,
keyboard, held-input) record both the interactive baseline and the
detached-context divergence as first-class findings. Capture axes are deferred
to Sprint 2. No library code under src/taketurn was created or modified
(ADR-013); this report is the sole deliverable.
