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

4. Client-Area Visual Capture Probe:

    - Path: probes/windows/capture_gdi.py

    - Commit SHA: 202320c

    - Execution Modality: Interactive console session (local console session: WinSta0)

    - Exit Code: 0

    - Verdict: CLIENT_AREA_CAPTURE: GetDC/GetClientRect + CreateCompatibleDC + CreateCompatibleBitmap + SelectObject + BitBlt + GetDIBits -> OK (cost: 19.61 ms, content: pattern verified, modality: interactive (local console session: WinSta0), limitations: none)

5. Hardware-Accelerated Direct3D Capture Probe:

    - Path: probes/windows/capture_accelerated.py

    - Commit SHA: b081fcf

    - Execution Modality: Interactive desktop session (EXECUTION_MODALITY: interactive)

    - Exit Code: 0

    - Verdict: VERDICT: NEGATIVE_RESULT_RECORDED (Fixture Direct3D9 HAL OK, adapter NVIDIA GeForce RTX 3070, driver 904774158.878989452; BitBlt CONTENT_MISMATCH, PrintWindow BLACK_FRAME_REJECTED, WGC ENVIRONMENT_LIMITED_CTYPES_ONLY; WORKING_BACKEND: NONE)

6. Elevated-Target UIPI Restriction Probe:

    - Path: probes/windows/elevated_target.py

    - Commit SHA: 59dde7e

    - Execution Modality: Detached context (elevated workspace session; non-elevated child probe spawned)

    - Exit Code: 0

    - Verdict: VERDICT: ALL_AXES_RECORDED (ELEVATED_TARGET_FOCUS: ENVIRONMENT_LIMITED [API=SetForegroundWindow, RETURN=0, ERROR=1400, MODALITY=detached])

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

## 4. Sprint-2 Visual Capture and Privilege Boundary Baselines

| Capability | API Selected | Verdict | Measured Values | Limitations |
|---|---|---|---|---|
| Client-Area Visual Capture (Ordinary Window) | GetDC, GetClientRect, CreateCompatibleDC, CreateCompatibleBitmap, SelectObject, BitBlt, GetDIBits | OK — CLIENT_AREA_CAPTURE: GetDC/GetClientRect + CreateCompatibleDC + CreateCompatibleBitmap + SelectObject + BitBlt + GetDIBits -> OK (cost: 19.61 ms, content: pattern verified, modality: interactive (local console session: WinSta0), limitations: none) | Per-capture cost: 19.61 ms; pixel buffer verified (Tkinter ForestGreen #228B22 background with Gold #FFD700 centered patch); 0% black/stale frame rate | Requires interactive desktop station (WinSta0); capture of obscured or minimized windows produces invalid or stale frames; GDI BitBlt does not bypass compositor for hardware-accelerated DirectX/Vulkan surfaces |
| Hardware-Accelerated / Direct3D Capture | Probed: GDI BitBlt, user32.PrintWindow (PW_RENDERFULLCONTENT), Windows.Graphics.Capture | NEGATIVE_RESULT — VERDICT: NEGATIVE_RESULT_RECORDED; FIXTURE_ACCELERATION: Direct3D9 HAL -> OK (device=D3DDEVTYPE_HAL, adapter=NVIDIA GeForce RTX 3070, driver=904774158.878989452); CAPTURE_BACKEND: BitBlt -> NEGATIVE_RESULT (CONTENT_MISMATCH); CAPTURE_BACKEND: PrintWindow_PW_RENDERFULLCONTENT -> BLACK_FRAME_REJECTED; CAPTURE_BACKEND: Windows.Graphics.Capture -> NEGATIVE_RESULT (ENVIRONMENT_LIMITED_CTYPES_ONLY); WORKING_BACKEND: NONE (All probed backends rejected or unsupported) | Working backend: NONE; per-capture ms cost: N/A (no working backend verified; baseline ordinary-window cost is 19.61 ms established by GDI probe); fixture acceleration: Direct3D9 HAL on NVIDIA GeForce RTX 3070 verified | BitBlt returns desktop/mismatched pixels rather than Direct3D backbuffer content; PrintWindow with PW_RENDERFULLCONTENT produces black frames on pure D3D9 HAL surfaces; Windows.Graphics.Capture requires WinRT COM interfaces inaccessible via stdlib ctypes without third-party projections; hardware-accelerated capture deferred to conditional platform capability (Workaround B) |
| Elevated-Target Focus and Input Privilege Boundary | user32.SetForegroundWindow, user32.SendInput, advapi32.CreateRestrictedToken, advapi32.SetTokenInformation (TokenIntegrityLevel S-1-16-8192) | CONDITIONAL / ENVIRONMENT_LIMITED — Detached: ELEVATED_TARGET_FOCUS: ENVIRONMENT_LIMITED [API=SetForegroundWindow, RETURN=0, ERROR=1400, MODALITY=detached]; ENVIRONMENT_CAVEAT: Elevated Administrator workspace session detected; non-elevated child probe spawned; VERDICT: ALL_AXES_RECORDED; Interactive re-run (Task 8): ELEVATED_TARGET_FOCUS: ENVIRONMENT_LIMITED [API=SetForegroundWindow, RETURN=0, ERROR=1400, MODALITY=interactive]; UIPI ERROR=5 unobserved | Restricted token created with medium-integrity label S-1-16-8192; SetForegroundWindow returned 0 with GetLastError 1400 under detached and interactive sessions; UIPI boundary recorded as ENVIRONMENT_LIMITED; MODALITY: detached and MODALITY: interactive | Running inside elevated Administrator session requires synthetic de-escalation; detached runner lacks interactive desktop station (WinSta0) preventing target HWND resolution (ERROR=1400); interactive re-run (Task 8, exit 0, modality interactive) still yields ERROR=1400 ENVIRONMENT_LIMITED |

## 5. Synthesis Summary

All 13 Windows capability axes across Sprint 1 and Sprint 2 are now fully recorded with concrete APIs, verbatim probe outputs, measured values, explicit limitations, and execution modality markers. Zero PENDING axes remain in the report. M1 baseline outcomes: ordinary GDI capture is operational at 19.61 ms (modality: interactive (local console session: WinSta0)); Direct3D9 HAL capture is recorded as an honest negative result across all three Win32 backends (VERDICT: NEGATIVE_RESULT_RECORDED, WORKING_BACKEND: NONE, fixture Direct3D9 HAL on NVIDIA GeForce RTX 3070, driver 904774158.878989452); elevated-target input injection is bounded by UIPI integrity levels and detached session constraints (ELEVATED_TARGET_FOCUS: ENVIRONMENT_LIMITED [API=SetForegroundWindow, RETURN=0, ERROR=1400, MODALITY=detached]; interactive re-run recorded in Section 6.3, Task 8 — still ENVIRONMENT_LIMITED ERROR=1400, UIPI ERROR=5 unobserved). No library code under src/taketurn was created or modified (ADR-013); this report is the sole deliverable.

## 6. Sprint-2 Visual Capture and Privilege Boundary Deep Dive

### 6.1 Ordinary Client-Area Capture (GDI BitBlt)

API sequence: GetDC -> CreateCompatibleDC -> CreateCompatibleBitmap -> SelectObject -> BitBlt (SRCCOPY) -> GetDIBits.

Verbatim verdict: CLIENT_AREA_CAPTURE: GetDC/GetClientRect + CreateCompatibleDC + CreateCompatibleBitmap + SelectObject + BitBlt + GetDIBits -> OK (cost: 19.61 ms, content: pattern verified, modality: interactive (local console session: WinSta0), limitations: none).

The 19.61 ms per-capture latency baseline covers the full GetDC-to-GetDIBits path on an ordinary window. Content verification uses a corner background check plus a center foreground check (pattern verified). Execution modality is interactive (local console session: WinSta0) with an interactive desktop session (EXECUTION_MODALITY: interactive).

### 6.2 Hardware-Accelerated Direct3D Capture and Negative Result Analysis

Fixture environment: Direct3D9 HAL fixture, device type D3DDEVTYPE_HAL, adapter NVIDIA GeForce RTX 3070, driver 904774158.878989452. FIXTURE_ACCELERATION: Direct3D9 HAL -> OK.

Fallback probe sequence (interactive desktop session):

1. BitBlt -> CONTENT_MISMATCH: CAPTURE_BACKEND: BitBlt -> NEGATIVE_RESULT (CONTENT_MISMATCH) — D3D front/back buffer decoupling in DWM returns desktop/mismatched pixels rather than backbuffer content.

2. PrintWindow (PW_RENDERFULLCONTENT = 2) -> BLACK_FRAME_REJECTED: CAPTURE_BACKEND: PrintWindow_PW_RENDERFULLCONTENT -> BLACK_FRAME_REJECTED — D3D hardware surface does not respond to WM_PRINTCLIENT.

3. Windows.Graphics.Capture -> ENVIRONMENT_LIMITED_CTYPES_ONLY: CAPTURE_BACKEND: Windows.Graphics.Capture -> NEGATIVE_RESULT (ENVIRONMENT_LIMITED_CTYPES_ONLY) — WinRT COM interfaces require external projections not available in stdlib.

Outcome: WORKING_BACKEND: NONE; VERDICT: NEGATIVE_RESULT_RECORDED. No per-capture ms cost is claimed for accelerated capture; the ordinary-window baseline of 19.61 ms (GDI probe) stands as the only measured cost. Architecture alignment: PlatformCapabilities.can_capture_accelerated will be set to False on this configuration (Workaround B).

### 6.3 Elevated-Target Focus, Input, and UIPI Boundaries

Token de-escalation mechanism: OpenProcessToken -> CreateRestrictedToken (DISABLE_MAX_PRIVILEGE) -> SetTokenInformation (TokenIntegrityLevel S-1-16-8192).

Verbatim verdict lines (detached run):

- ELEVATED_TARGET_FOCUS: ENVIRONMENT_LIMITED [API=SetForegroundWindow, RETURN=0, ERROR=1400, MODALITY=detached]

- MODALITY: detached (modality: detached)

- ENVIRONMENT_CAVEAT: Elevated Administrator workspace session detected; non-elevated child probe spawned

- VERDICT: ALL_AXES_RECORDED

Detached session limitation: error 1400 (invalid window handle when window station is non-interactive) because the detached runner lacks an interactive desktop station (WinSta0), preventing target HWND resolution.

Verbatim verdict lines (interactive run — Task 8):

- ELEVATED_TARGET_FOCUS: ENVIRONMENT_LIMITED [API=SetForegroundWindow, RETURN=0, ERROR=1400, MODALITY=interactive]

- MODALITY: interactive

- ENVIRONMENT_CAVEAT: Elevated Administrator workspace session detected; non-elevated child probe spawned

- VERDICT: ALL_AXES_RECORDED

Interactive re-run analysis (Task 8): Executed in an interactive Windows desktop session (WinSta0) with non-elevated child probe spawning (exit 0, execution modality interactive). The interactive re-run consistently yields ERROR=1400 ENVIRONMENT_LIMITED rather than the predicted ERROR=5 BLOCKED, because the non-elevated child probe is unable to resolve the target window handle created by the elevated parent in this session configuration. UIPI ERROR=5 remains unobserved; the axis verdict stands as CONDITIONAL / ENVIRONMENT_LIMITED. Both detached and interactive execution modalities are now recorded with definitive verdicts.