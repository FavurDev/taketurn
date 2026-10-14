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

## Round 7 resolution (2026-10-14) — BLOCKER RESOLVED

- Root causes fixed across rounds 6-7 (DR-005-authorized LinuxX11Adapter defect family, TD-001/TD-002/TD-004): F-018 (_NET_CLIENT_LIST 32-bit XID parsing), F-019 (get_client_bounds subtracting _NET_FRAME_EXTENTS from client geometry, reporting 698x775 vs true 700x800). The round-6 `--platform x11` mismatch is also corrected: the harness accepts only `windows` or `linux`.
- Exact final command (exit 0, round-8 RUN_ID run_bd9ac0a089a2851b; round-7 run_3622bad70a21a2a4 historical): `docker exec -w /workspace/demos/2048game/taketurn-demo tt-x11 sh -c "cd /workspace/demos/2048game/taketurn-demo && DISPLAY=:1 SDL_VIDEODRIVER=x11 SDL_AUDIODRIVER=dummy PYTHONPATH=/workspace/src:/workspace/demos/2048game/taketurn-demo timeout 220 /lsiopy/bin/python -u -m spikes.s2_blackbox_attach --platform linux --assert"`.
- Preconditions re-established each session: tt-x11 healthy, DISPLAY=:1, Xvfb resized to 1280x1024 via xrandr (default 1024x768 too small), openbox running; fixed adapter seeded via `docker cp src/taketurn/window/adapters/linux_x11.py tt-x11:/workspace/src/taketurn/window/adapters/`.
- Result: exit 0, board_changed=true (ratio 1.0), client bounds 700x800 matches_native=true, frames fallback (fallback_frames=true), package retained at .taketurn/runs/run_bd9ac0a089a2851b and docker-cp'd to spikes/out/run_bd9ac0a089a2851b. Evidence: spikes/out/s2_x11.json; visual still docs/img/s2-x11.png (15,454 bytes, analyze_image-verified 5x5 board post-move).