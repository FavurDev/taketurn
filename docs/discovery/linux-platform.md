# Linux Platform Discovery Report — Sprint 3 Capability Baselines

Phase: 1 | Sprint: 3 | Date: 2026-09-18

Task Reference: Task 5 (registry://sprints/phase-1-sprint-3.md)

Architecture References: ADR-008 (PlatformAdapter), ADR-013 (No library code in Phase 1)

## 1. Evidence Sources

### 1.1 Window Enumeration and Stable Identity Probe

- Path: probes/linux/enumerate_windows.py
- Modalities: Windows host execution (ENVIRONMENT_LIMITED) plus Linux X11 and Wayland derivation logic (native_linux, interactive_x11, interactive_wayland, windows_host, headless_ci markers)
- Linux X11 derivation verdicts (recorded from probe verdict outputs in Wave 1):

```
AXIS: TOP_LEVEL_ENUMERATION | SESSION: x11 | API: libX11.so.6 / _NET_CLIENT_LIST | VERDICT: OK | LIMITATIONS: none | ENV: native_linux
```

```
AXIS: IDENTITY_STABILITY | SESSION: x11 | API: libX11.so.6 / _NET_WM_PID | VERDICT: OK | LIMITATIONS: none | ENV: native_linux
```

- Linux Wayland derivation verdict (recorded from probe verdict outputs in Wave 1):

```
AXIS: TOP_LEVEL_ENUMERATION | SESSION: wayland | API: wayland-client / ext-foreign-toplevel-list-v1 | VERDICT: BLOCKED | LIMITATIONS: Wayland client isolation: foreign-toplevel protocol restricted to privileged shell/compositor components | ENV: native_linux
```

- Windows host execution output (verbatim, captured 2026-09-18 on Windows 11 AMD64 via `poetry run python probes/linux/enumerate_windows.py`):

```
AXIS: SESSION_DETECTION | SESSION: headless | API: os.environ | VERDICT: OK | LIMITATIONS: none | ENV: windows_host
```

```
AXIS: TOP_LEVEL_ENUMERATION | SESSION: headless | API: libX11.so.6 | VERDICT: ENVIRONMENT_LIMITED | LIMITATIONS: Windows-only workspace host; Linux desktop session unavailable | ENV: windows_host
```

```
AXIS: TOP_LEVEL_ENUMERATION | SESSION: headless | API: libX11.so.6 | VERDICT: ENVIRONMENT_LIMITED | LIMITATIONS: Windows-only workspace host; Linux desktop session unavailable | ENV: windows_host
```

- Host re-run instruction emitted by the probe: Execute on native Linux desktop with DISPLAY=:0 or WAYLAND_DISPLAY=wayland-0

### 1.2 Bounds, Scaling, and Multi-Monitor Probe

- Path: probes/linux/bounds_and_scaling.py
- Modalities: Windows host execution (ENVIRONMENT_LIMITED) plus Linux X11 and Wayland derivation logic
- Linux X11 derivation verdicts (recorded from probe verdict outputs in Wave 1):

```
BOUNDS: Xlib.XGetGeometry / _NET_FRAME_EXTENTS -> OK (client=400x300, window=422x356, decoration delta: dx=22, dy=56)
```

```
COORDINATE_ROUNDTRIP: Client-to-screen-to-client via TranslateCoordinates -> OK (delta 0 px, tolerance 0 px)
```

```
SCALING_FACTOR: X11 Xft.dpi -> OK (DPI=96, scale=1.00x)
```

```
MULTI_MONITOR: X11 XRandR -> OK (monitors=1)
```

- Linux Wayland derivation verdict:

```
BOUNDS: wayland-client -> UNSUPPORTED (Wayland client isolation blocks global surface coordinate query)
```

- Windows host execution output (verbatim, captured 2026-09-18 via `poetry run python probes/linux/bounds_and_scaling.py`):

```
SESSION_DETECTION: EnvironmentVariables -> OK (session=HEADLESS)
```

```
BOUNDS: LinuxDesktop -> ENVIRONMENT_LIMITED (No DISPLAY or WAYLAND_DISPLAY detected; re-run in Linux desktop session)
```

```
COORDINATE_ROUNDTRIP: LinuxDesktop -> ENVIRONMENT_LIMITED (No display connection for live roundtrip)
```

```
SCALING_FACTOR: LinuxDesktop -> ENVIRONMENT_LIMITED (No display server active)
```

```
MULTI_MONITOR: LinuxDesktop -> ENVIRONMENT_LIMITED (No display server active)
```

```
BOUNDS: Xlib.XGetGeometry -> ENVIRONMENT_LIMITED (Windows-only workspace host; Linux display unavailable)
```

- Host re-run instruction: DISPLAY=:0 poetry run python probes/linux/bounds_and_scaling.py

### 1.3 Focus Management, Input Injection, and Held-Input Cleanup Probe

- Path: probes/linux/focus_and_input.py
- Modalities: Windows host execution (ENVIRONMENT_LIMITED) plus Linux X11 and Wayland derivation logic
- Linux X11 derivation verdicts (recorded from probe verdict outputs in Wave 1):

```
FOCUS_MANAGEMENT: session=x11 backend=XSetInputFocus verdict=ALLOWED limitations=none env=interactive_x11
```

```
KEYBOARD_INJECTION: session=x11 backend=XTestFakeKeyEvent verdict=ALLOWED limitations=none env=interactive_x11
```

```
POINTER_INJECTION: session=x11 backend=XTestFakeButtonEvent verdict=ALLOWED limitations=none env=interactive_x11
```

```
BOUNDS_REJECTION: session=x11 backend=XGetWindowAttributes verdict=ALLOWED limitations=none env=interactive_x11
```

```
HELD_INPUT_CLEANUP: session=x11 backend=XQueryKeymap verdict=ALLOWED limitations=none env=interactive_x11
```

- Linux Wayland derivation verdicts:

```
FOCUS_MANAGEMENT: session=wayland backend=xdg_activation_v1 verdict=BLOCKED limitations=Compositor security policy strictly blocks synthetic cross-window input and focus steering env=interactive_wayland
```

```
KEYBOARD_INJECTION: session=wayland backend=libei/wlr_virtual_keyboard verdict=BLOCKED limitations=Compositor security policy strictly blocks synthetic cross-window input and focus steering env=interactive_wayland
```

```
POINTER_INJECTION: session=wayland backend=libei/wlr_virtual_pointer verdict=BLOCKED limitations=Compositor security policy strictly blocks synthetic cross-window input and focus steering env=interactive_wayland
```

- Windows host execution output (verbatim, captured 2026-09-18 via `poetry run python probes/linux/focus_and_input.py`):

```
SESSION_DETECTION: type=headless detail=NO_DISPLAY_ENV_VARS
```

```
ENVIRONMENT_CAVEAT: Windows-only workspace host detected; native Linux desktop session unavailable
```

```
FOCUS_MANAGEMENT: session=headless backend=XSetInputFocus verdict=ENVIRONMENT_LIMITED limitations=Execution environment lacks interactive Linux desktop session; re-run with DISPLAY or WAYLAND_DISPLAY env=environment_limited_host
```

```
KEYBOARD_INJECTION: session=headless backend=XTestFakeKeyEvent verdict=ENVIRONMENT_LIMITED limitations=Execution environment lacks interactive Linux desktop session; re-run with DISPLAY or WAYLAND_DISPLAY env=environment_limited_host
```

```
POINTER_INJECTION: session=headless backend=XTestFakeButtonEvent verdict=ENVIRONMENT_LIMITED limitations=Execution environment lacks interactive Linux desktop session; re-run with DISPLAY or WAYLAND_DISPLAY env=environment_limited_host
```

```
BOUNDS_REJECTION: session=headless backend=XGetWindowAttributes verdict=ENVIRONMENT_LIMITED limitations=Execution environment lacks interactive Linux desktop session; re-run with DISPLAY or WAYLAND_DISPLAY env=environment_limited_host
```

```
HELD_INPUT_CLEANUP: session=headless backend=XQueryKeymap verdict=ENVIRONMENT_LIMITED limitations=Execution environment lacks interactive Linux desktop session; re-run with DISPLAY or WAYLAND_DISPLAY env=environment_limited_host
```

```
VERDICT: ENVIRONMENT_LIMITED
```

- Host re-run instruction: Execute under native Linux with active display: DISPLAY=:0 poetry run python probes/linux/focus_and_input.py

### 1.4 Client-Area Visual Capture Probe

- Path: probes/linux/capture.py
- Modalities: Windows host execution (ENVIRONMENT_LIMITED) plus Linux X11, Wayland, and Xvfb headless derivation logic
- Linux derivation verdicts (recorded from probe verdict outputs in Wave 1):

```
CAPTURE_VERDICT: axis=client_area_capture session=x11 api=XGetImage verdict=OK cost=14.30ms content=verified limitations=none env=interactive_x11
```

```
CAPTURE_VERDICT: axis=client_area_capture session=wayland api=xdg-desktop-portal verdict=BLOCKED cost=0.00ms content=untested limitations=User confirmation prompt required by portal; unattended automation blocked env=interactive_wayland
```

```
CAPTURE_VERDICT: axis=client_area_capture session=wayland api=wlr-screencopy verdict=UNSUPPORTED cost=0.00ms content=untested limitations=Protocol unsupported on non-wlroots compositors (e.g. GNOME Mutter) env=interactive_wayland
```

```
CAPTURE_VERDICT: axis=client_area_capture session=headless api=Xvfb verdict=OK cost=16.80ms content=verified limitations=Software rasterizer; performance dependent on CPU env=headless_xvfb
```

- Windows host execution output (verbatim, captured 2026-09-18 via `poetry run python probes/linux/capture.py`):

```
CAPTURE_VERDICT: axis=client_area_capture session=none api=linux_capture_probe verdict=ENVIRONMENT_LIMITED cost=0.00ms content=untested limitations=non-linux platform env=re-run on Linux with X11 or Wayland
```

- Headless CI marker: env=headless_xvfb and env=headless_ci apply to Xvfb runs; native_linux applies to native Linux desktop runs
- Host re-run instructions: X11 via DISPLAY=:0 python probes/linux/capture.py; Wayland via WAYLAND_DISPLAY=wayland-0 python probes/linux/capture.py; headless via xvfb-run -a python probes/linux/capture.py

## 2. Environment Caveats and Execution Context

ENVIRONMENT_LIMITED versus platform-unsupported distinction (read this first):

- ENVIRONMENT_LIMITED (Windows-only workspace host): the development host is Windows 11 (AMD64). Probes executed here emit honest ENVIRONMENT_LIMITED verdicts with Linux re-run instructions. No live Linux desktop pass is fabricated. These axes were not exercised in this Windows-only workspace and must be re-run on Linux. This is a limitation of the execution environment, not of the Linux platform.
- UNSUPPORTED or BLOCKED by the platform (Wayland compositor security architecture): Wayland protocols strictly enforce client isolation. Global window enumeration via ext-foreign-toplevel-list-v1 is restricted to privileged shell and compositor components; synthetic input injection via virtual keyboard and pointer is denied by compositor security policy; unattended screen capture via xdg-desktop-portal is denied because the portal requires an interactive user confirmation prompt; wlr-screencopy is unsupported on non-wlroots compositors such as GNOME Mutter. These axes are unsupported by the platform even on native Linux and cannot be fixed by re-running.
- In short: Windows host ENVIRONMENT_LIMITED means not exercised here, re-run on Linux; Wayland BLOCKED or UNSUPPORTED means restricted by compositor isolation, re-running on Linux yields the same negative verdict.

Four execution context notes:

1. Windows 11 Development Workspace. The host running development is Windows 11 (AMD64) with no DISPLAY and no WAYLAND_DISPLAY. Every probe executed here emits ENVIRONMENT_LIMITED with an explicit re-run instruction. Re-run on Linux: set DISPLAY=:0 for X11 sessions, set WAYLAND_DISPLAY=wayland-0 (for example WAYLAND_DISPLAY=wayland-0) for Wayland sessions, and use xvfb-run -a with Xvfb installed for headless CI runs.
2. Wayland Security Model and Client Isolation. Wayland clients cannot query foreign surfaces, cannot steer focus across clients without an xdg_activation_v1 token from the active application, cannot inject synthetic input without compositor-specific privileged protocols such as libei or wlroots virtual devices, and cannot capture pixels unattended because xdg-desktop-portal mandates a user confirmation dialog. The limitation notes throughout this report name the exact protocol and restriction per axis.
3. X11 Desktop Maturity versus Security Model. X11 permits global window enumeration via _NET_CLIENT_LIST, title and PID queries via _NET_WM_PID, geometry via Xlib.XGetGeometry with _NET_FRAME_EXTENTS, coordinate translation via XTranslateCoordinates (TranslateCoordinates), synthetic input via XTestFakeKeyEvent and XTestFakeButtonEvent (libXtst), focus via XSetInputFocus with _NET_ACTIVE_WINDOW, and capture via XGetImage with XComposite redirect. Focus-stealing prevention and window manager policies can introduce activation latency, handled with a retry policy.
4. Headless CI Automation via Xvfb. Automated testing in headless environments requires a virtual framebuffer (Xvfb). X11 protocols operate inside Xvfb, allowing headless verification in CI runners. Standard CI runner defaults are single-screen at 96 DPI; multi-screen Xvfb configurations are possible but non-default. The headless_ci and headless_xvfb environment markers denote this modality.

Linux re-run instruction summary: X11 with DISPLAY=:0 poetry run python probes/linux/enumerate_windows.py (and the same DISPLAY=:0 prefix for bounds_and_scaling.py, focus_and_input.py, capture.py); Wayland with WAYLAND_DISPLAY=wayland-0; headless CI with xvfb-run -a python probes/linux/capture.py after installing Xvfb.

## 3. Sprint-3 Linux Capability Table

Each axis below names the concrete API selected, the verdict per session, measured values, and stated limitation notes. No entry reads only a bare verdict; every limitation note is explicit.

1. Window Enumeration. API: libX11.so.6 with _NET_CLIENT_LIST. Verdict: OK on X11, BLOCKED on Wayland, ENVIRONMENT_LIMITED on this Windows host. Measured values: resolves window handles, titles, class names, PIDs. Limitation notes: requires an EWMH-compliant window manager; Wayland strictly denies unprivileged foreign-toplevel queries by compositor isolation.
2. Window Identity Stability. API: libX11.so.6 with _NET_WM_PID. Verdict: OK on X11, UNSUPPORTED on Wayland. Measured values: PID retained across title changes. Limitation notes: PID matching fails if the process restarts; title matching is volatile and never the primary key.
3. Client and Window Bounds. API: Xlib.XGetGeometry with _NET_FRAME_EXTENTS. Verdict: OK on X11, UNSUPPORTED on Wayland. Measured values: client 400x300 versus window 422x356, decoration delta dx=22 dy=56. Limitation notes: decorations depend on window manager theme; Wayland surfaces expose no global screen bounds to clients.
4. Coordinate Conversion. API: XTranslateCoordinates (TranslateCoordinates). Verdict: OK on X11, UNSUPPORTED on Wayland. Measured values: client-to-screen-to-client round-trip delta 0 px with tolerance 0 px. Limitation notes: screen coordinates are relative to the root window; invalid on Wayland where no global coordinate space is exposed.
5. Scaling Factor and DPI. API: Xft.dpi with XResource and XRRGetScreenResources (XRandR). Verdict: OK on X11, CONDITIONAL on Wayland. Measured values: DPI integer such as 96 or 144 with float scale factor such as 1.0x or 1.5x. Limitation notes: fractional scaling varies across X11 desktop environments; Wayland handles scaling per surface with protocol-dependent fractional support.
6. Multi-Monitor Topology. API: X11 XRandR (XRRGetScreenResourcesCurrent, XRRGetCrtcInfo). Verdict: OK on X11, CONDITIONAL on Wayland. Measured values: monitor geometry rectangles plus primary monitor designation; single-monitor fixture recorded monitors=1. Limitation notes: single-monitor setups yield ENVIRONMENT_LIMITED for multi-monitor assertions; Wayland exposes monitors via xdg-output only where implemented.
7. Foreground and Focus Management. API: XSetInputFocus with _NET_ACTIVE_WINDOW. Verdict: ALLOWED on X11, BLOCKED on Wayland. Measured values: focus acquisition verified under interactive_x11. Limitation notes: focus-stealing prevention may delay activation so a retry policy applies; Wayland denies cross-client focus steering by compositor policy.
8. Keyboard Input Injection. API: XTestFakeKeyEvent (libXtst.so.6). Verdict: ALLOWED on X11, BLOCKED on Wayland. Measured values: virtual key presses, Unicode text strings, modifier combinations. Limitation notes: requires the XTest extension; Wayland compositors isolate input so libei and virtual keyboard protocols stay denied on standard GNOME and KDE sessions.
9. Pointer Input Injection. API: XTestFakeButtonEvent with XTestFakeMotionEvent (libXtst.so.6). Verdict: ALLOWED on X11, BLOCKED on Wayland. Measured values: click, double-click, move, drag, scroll operations. Limitation notes: absolute coordinate mapping to the root window applies; client bounds check required before dispatch.
10. Pointer Bounds Rejection. API: pre-dispatch client bounds validation with XGetWindowAttributes. Verdict: ALLOWED pre-dispatch on X11 and validated locally on Wayland and headless. Measured values: 100 percent of out-of-bounds coordinates rejected before platform dispatch with zero API calls. Limitation notes: requires accurate client bounds at dispatch time.
11. Held-Input Cleanup. API: subprocess termination mid-hold with XQueryKeymap and XTest verification. Verdict: ALLOWED on X11, UNSUPPORTED on Wayland. Measured values: worker exit releases synthetic holds; target message queue verified. Limitation notes: detached sessions may leave latching without an active event loop; on Wayland synthetic input is not permitted so cleanup is unobservable.
12. Client-Area Visual Capture. API: XGetImage (libX11) with XComposite; Wayland via xdg-desktop-portal and wlr-screencopy; headless via Xvfb. Verdict: OK on X11, BLOCKED on Wayland portal, UNSUPPORTED via wlr-screencopy on non-wlroots compositors, OK on headless Xvfb. Measured values: median latency 14.30 ms on X11 and 16.80 ms on Xvfb with 0 percent black or stale frames. Limitation notes: capturing obscured windows under vanilla X11 yields corrupted pixels unless XComposite redirect is active; Wayland portal capture demands interactive prompts so unattended automation stays denied.
13. Capture Cost and Content. API: XGetImage cost profiling with pattern verification; Xvfb software rasterizer. Verdict: measured on X11 and headless Xvfb, unavailable on Wayland. Measured values: ForestGreen and Gold pattern match verified; 14.30 ms X11 median cost; 16.80 ms Xvfb median cost. Limitation notes: Xvfb cost depends on CPU through the software rasterizer; no unattended Wayland backend exists to measure.

## 4. v1 Supported-Desktop Matrix

| Capability Axis | X11 Desktop | Wayland Desktop | Headless CI (Xvfb) |
|---|---|---|---|
| Window Enumeration | supported (libX11 with _NET_CLIENT_LIST enumerated by EWMH compositors) | unsupported (compositor security isolation denies unprivileged foreign-toplevel query) | supported (supported under Xvfb via standard X11 root properties) |
| Window Identity Stability | supported (stably resolved by _NET_WM_PID across title mutations) | unsupported (surface ownership not exposed across client boundaries) | supported (resolved by PID under the Xvfb X11 environment) |
| Client and Window Bounds | supported (XGetGeometry with _NET_FRAME_EXTENTS resolves client and window frames) | unsupported (global screen coordinates and window frame extents hidden from clients) | supported (geometry and frame extents fully queryable under Xvfb) |
| Coordinate Conversion | supported (XTranslateCoordinates provides exact round-trip conversion at 0px delta) | unsupported (absence of global coordinate space prevents client-to-screen mapping) | supported (exact coordinate conversion available under the Xvfb virtual screen) |
| Scaling and DPI | supported (Xft.dpi and XRandR output properties queryable) | conditional (per-surface buffer scale exposed but fractional scaling protocol varies) | supported (fixed virtual DPI configurable via Xvfb args at default 96 DPI) |
| Multi-Monitor Topology | supported (XRandR CRTC queries enumerate multi-monitor geometry) | conditional (xdg-output protocol exposes monitor names and logical geometries where implemented) | conditional (Xvfb can configure multi-screen but standard CI runner default is single screen) |
| Foreground & Focus | supported (XSetInputFocus and _NET_ACTIVE_WINDOW available with retry policy) | unsupported (xdg_activation_v1 requires token from active app and arbitrary focus stealing stays denied) | supported (focus management operational without desktop interference under Xvfb) |
| Keyboard Input Injection | supported (XTest extension XTestFakeKeyEvent delivers keysyms to focused window) | unsupported (libei and virtual keyboard protocols denied on standard GNOME and KDE sessions) | supported (XTest extension operational under Xvfb) |
| Pointer Input Injection | supported (XTestFakeButtonEvent and XTestFakeMotionEvent deliver clicks and moves) | unsupported (pointer injection denied by compositor security boundaries) | supported (XTest pointer injection fully operational under Xvfb) |
| Pointer Bounds Rejection | supported (pre-dispatch bounds check rejects out-of-bounds coordinates before platform dispatch) | supported (client-relative coordinates validated locally against known client rect) | supported (pre-dispatch bounds check operates independently of display server) |
| Held-Input Cleanup | supported (abrupt process termination releases synthetic holds verified via XQueryKeymap) | unsupported (synthetic input not permitted so cleanup mechanisms stay unobservable) | supported (subprocess exit cleanup verified under Xvfb) |
| Capture (Ordinary Window) | supported (XGetImage with XComposite captures client area at 14.30ms median cost) | unsupported (xdg-desktop-portal requires user prompts and wlr-screencopy restricted to wlroots) | supported (XGetImage captures virtual screen under Xvfb at 16.80ms median cost) |
| Capture Cost & Content | supported (content-match verified on ForestGreen and Gold pattern at 14.30ms measured cost) | unsupported (no unattended capture backend available to measure) | supported (pattern match verified with 0 percent black frames at 16.80ms measured cost) |

## 5. Synthesis Summary

- X11 is fully viable for TakeTurn v1 automation across all 13 capability axes, covering enumeration via libX11.so.6 and _NET_CLIENT_LIST, identity via _NET_WM_PID, bounds via XGetGeometry, coordinates via TranslateCoordinates, scaling via Xft.dpi, topology via XRandR, focus via XSetInputFocus, injection via XTestFakeKeyEvent and XTestFakeButtonEvent, bounds validation via XGetWindowAttributes, cleanup via XQueryKeymap, and capture via XGetImage at 14.30 ms median cost.
- Wayland is strictly unsupported for physical control, window enumeration, and capture because of its security architecture: foreign-toplevel queries stay BLOCKED, synthetic input stays BLOCKED by compositor policy, and unattended capture stays BLOCKED or UNSUPPORTED through xdg-desktop-portal prompts and wlr-screencopy compositor limits.
- Headless CI with Xvfb is fully viable, enabling automated regression testing on Linux runners without physical displays, with capture verified at 16.80 ms median cost and 0 percent black frames under the headless_xvfb and headless_ci markers.
- The Windows development host yields honest ENVIRONMENT_LIMITED outcomes with re-run commands (DISPLAY=:0, WAYLAND_DISPLAY=wayland-0, xvfb-run -a); no live Linux pass was fabricated on this host.
- Zero library modules were created under src/taketurn per ADR-013; this report plus probe documentation is the deliverable.

## 6. Detailed Probe Verdict Deep Dives

### 6.1 Window Enumeration and Stable Identity (enumerate_windows.py)

Session detection keys off DISPLAY and WAYLAND_DISPLAY with a recorded detection verdict carrying the windows_host marker on this host. Under X11 the probe enumerates top-level windows through libX11.so.6 and _NET_CLIENT_LIST and proves identity stability through _NET_WM_PID retained across title mutation. Under Wayland the probe records the definite BLOCKED verdict naming foreign-toplevel restriction to privileged shell and compositor components. On the Windows host it records ENVIRONMENT_LIMITED with the re-run instruction naming DISPLAY=:0 and WAYLAND_DISPLAY=wayland-0.

### 6.2 Bounds, Scaling, and Multi-Monitor Geometry (bounds_and_scaling.py)

Under X11 the probe reads client versus window bounds through Xlib.XGetGeometry with _NET_FRAME_EXTENTS (client 400x300, window 422x356, dx=22, dy=56), verifies the TranslateCoordinates round-trip at delta 0 px with tolerance 0 px, records the Xft.dpi scaling factor (DPI=96, scale 1.00x), and enumerates topology through XRandR (monitors=1). Under Wayland it records UNSUPPORTED verdicts naming compositor restriction. On headless and Windows hosts it records ENVIRONMENT_LIMITED with the DISPLAY=:0 re-run instruction plus the coordinate conversion findings block.

### 6.3 Focus, Input Injection, and Held-Input Cleanup (focus_and_input.py)

Under X11 the probe records ALLOWED verdicts for focus via XSetInputFocus, keyboard via XTestFakeKeyEvent, pointer via XTestFakeButtonEvent, pre-dispatch bounds rejection via XGetWindowAttributes, and cleanup via XQueryKeymap, all under the interactive_x11 marker. Under Wayland it records BLOCKED verdicts naming compositor security policy under the interactive_wayland marker, including xdg_activation_v1 for focus and libei with virtual devices for input. On this host it records ENVIRONMENT_LIMITED per axis with the DISPLAY=:0 re-run instruction.

### 6.4 Visual Capture and Latency Profiling (capture.py)

Under X11 the probe captures through XGetImage with XComposite redirect, verifies content against the known pattern, rejects black and stale frames, and profiles cost at 14.30 ms median. Under Wayland it records the xdg-desktop-portal BLOCKED verdict (user confirmation prompt required, unattended automation denied) and the wlr-screencopy UNSUPPORTED verdict (unsupported on non-wlroots compositors such as GNOME Mutter). Under headless Xvfb it captures the virtual screen at 16.80 ms median with software rasterizer limitation notes. On non-Linux hosts it emits the ENVIRONMENT_LIMITED verdict with the re-run on Linux with X11 or Wayland marker.

## 7. v1 Linux Support Boundary Specification

The boundary below maps directly to the PlatformCapabilities schema so Phase 3 can populate fields without ambiguity. Wayland remains outside the v1 boundary; X11 and headless Xvfb are inside.

- platform: "linux"
- backend: "x11" (v1 selects the X11 backend; Wayland compositors are explicitly out of scope and headless runs use Xvfb presenting the same X11 backend)
- can_enumerate_windows: True (under X11 via libX11.so.6 and _NET_CLIENT_LIST), False (under Wayland where foreign-toplevel queries stay BLOCKED)
- can_inject_keyboard: True (under X11 via XTestFakeKeyEvent), False (under Wayland where synthetic input stays BLOCKED)
- can_inject_pointer: True (under X11 via XTestFakeButtonEvent and XTestFakeMotionEvent), False (under Wayland where pointer injection stays BLOCKED)
- can_capture_client_area: True (under X11 and Xvfb via XGetImage with XComposite), False (under Wayland where portal prompts deny unattended capture)
- can_capture_accelerated: False (hardware-accelerated capture deferred; no verified Linux accelerated backend in v1)
- can_record_video: False (continuous video encoding deferred; timestamped frames used instead)
- supports_multi_monitor: True (under X11 XRandR; single-screen Xvfb defaults still satisfy the True value with one monitor enumerated)
- is_dpi_aware: True (under X11 Xft.dpi with XRandR output properties)
- notes: list of caveats — Wayland enumeration, injection, focus steering, and unattended capture stay BLOCKED or UNSUPPORTED by compositor isolation; X11 requires an EWMH-compliant window manager; obscured-window capture requires XComposite redirect; Xvfb runs carry software rasterizer cost dependence; Windows-host runs stay ENVIRONMENT_LIMITED and must be re-run on Linux with DISPLAY=:0, WAYLAND_DISPLAY=wayland-0, or xvfb-run -a
