# Sprint 1 Task 6 — X11 run blocker record

- Date: 2026-10-11
- Status: BLOCKED (honest, no fabricated evidence)
- Fix verified live: commit 821124d ctypes prototypes + 12-arg XGetWindowProperty; select_adapter returns LinuxX11Adapter on Linux; no segfault (exit 139 gone).
- Blocker: LinuxX11Adapter.enumerate_windows() returns stub WindowInfo (title=XID string, 100x100, pid=1) and never reads _NET_WM_NAME / _NET_WM_PID / geometry. attach-by-title can never match "Favur 2048".
- Harness result: s2_blackbox_attach.py --platform linux --assert in tt-x11 (DISPLAY=:1) exited 1, then hung on retry; no run package, no RUN_ID, no BoardDelta.
- AC-3: OPEN. TD-001: stays OPEN.
- Recommendation: develop remediation — implement real title/PID/geometry reads in linux_x11.py, then re-run Task 6.
- Container quirks noted: viewer on :3000 (not :3011); /workspace seeded via docker cp (no bind mount); uv Python 3.13.16 (system 3.14.4); .venv-spike symlink resolves outside /workspace breaking docker cp seed.
