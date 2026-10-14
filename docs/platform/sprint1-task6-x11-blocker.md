# Sprint 1 Task 6 — X11 run blocker record

- Date: 2026-10-11
- Status: BLOCKED (honest, no fabricated evidence)
- Fix verified live: commit 821124d ctypes prototypes + 12-arg XGetWindowProperty; select_adapter returns LinuxX11Adapter on Linux; no segfault (exit 139 gone).
- Blocker: LinuxX11Adapter.enumerate_windows() returns stub WindowInfo (title=XID string, 100x100, pid=1) and never reads _NET_WM_NAME / _NET_WM_PID / geometry. attach-by-title can never match "Favur 2048".
- Harness result: s2_blackbox_attach.py --platform linux --assert in tt-x11 (DISPLAY=:1) exited 1, then hung on retry; no run package, no RUN_ID, no BoardDelta.
- AC-3: OPEN. TD-001: stays OPEN.
- Recommendation: develop remediation — implement real title/PID/geometry reads in linux_x11.py, then re-run Task 6.
- Container quirks noted: viewer on :3000 (not :3011); /workspace seeded via docker cp (no bind mount); uv Python 3.13.16 (system 3.14.4); .venv-spike symlink resolves outside /workspace breaking docker cp seed.
- Date: 2026-10-14 (DR-007 update)
- Status: FALLBACK — container re-created healthy; harness honest no-run SP-E01; AC-3 deferred to reserve sprint per DR-007 option B.
- DR-007 outcome: tt-x11 re-created per Task 3 (digest-pinned pull OK, run with PIXELFLUX_WAYLAND=false OK, DISPLAY=:1 verified, viewer :3000 HTTP 200). Single scripted exec of s2_blackbox_attach.py --platform x11 --assert exited 1 SP-E01, no RUN_ID, no package — game-side display init fails container-side (frozen code, out of platform scope); timeout path hangs on blocking stderr read.
- AC-3: OPEN (carried to reserve sprint). TD-001/TD-002: remain OPEN (no s2-x11.png evidence).
- Date: 2026-10-14 (DR-007 second attempt, platform session _agent_platform_workflow-865fb690)
- Status: FALLBACK CONFIRMED ― container healthy, game window up, harness hangs with zero output; AC-3 deferred to reserve sprint per DR-007 option B.
- DR-007 outcome: pre-flight tt-x11 Up 18min, DISPLAY=:1 verified (xdpyinfo), viewer :3000 HTTP 200 ― no pull/run needed. Repaired stale .venv-spike symlink (pyvenv.cfg + site-packages symlink), installed loguru/websockets/mcp. Single scripted exec of s2_blackbox_attach --platform linux --assert: game launched, 'Favur 2048' window mapped and game loop active, but harness emitted zero output for 300s and was killed (MAX_RUNTIME_EXCEEDED). No RUN_ID, no package, no s2_linux.json. Hang is post-launch (attach/interact), matching F-015 pattern. Findings F-017 added.
- AC-3: OPEN (carried to reserve sprint). TD-001/TD-002: remain OPEN (no s2-x11.png evidence).
