# Sprint 1 Findings — seeded by Task 8
**Date**: 2026-10-11
**Status**: Active
**Note**: AC-3 (Linux X11 black-box attach) is CLOSED as of the round-6 repair (2026-10-14): exit-0 fresh run run_ea00fbbf020916fd with retained package and changed board (run_ef4b39ea3e218622 historical; round-8 run_bd9ac0a089a2851b historical — all 6 frames verified solid black; round-7 run_3622bad70a21a2a4 historical); see F-019 and discovery.md §2.

Schema per entry: ID, Title, Platform, Run ID, Steps, Expected, Actual, Severity, Workaround.

## F-001 — SOW turn.mcp.connect does not exist; real call is turn.instrument.attach_mcp
- **Platform**: n/a (API naming)
- **Run ID**: n/a (found during Task 4 facade inspection)
- **Steps**: Read sow.md Spike 3 text; inspect installed taketurn facade for `turn.mcp`.
- **Expected**: `turn.mcp.connect(...)` exists.
- **Actual**: No `turn.mcp` surface; MCP attaches via `turn.instrument.attach_mcp`.
- **Severity**: friction
- **Workaround**: Use `turn.instrument.attach_mcp`; confirm at Spike 3/4 time.

## F-002 — TTIC env-var names differ between SOW and reference fixture
- **Platform**: n/a (naming)
- **Run ID**: n/a
- **Steps**: Compare sow.md TTIC names with fixtures/ttic/python/app.py.
- **Expected**: `TAKETURN_WS_URL`, `TAKETURN_TOKEN`, `TAKETURN_SESSION_ID`.
- **Actual**: Fixture uses `TAKETURN_TTIC_URL`, `TAKETURN_TTIC_SESSION`, `TAKETURN_TTIC_TOKEN`.
- **Severity**: friction
- **Workaround**: Escalated to Phase 3 (OQ-ARCH-01); confirm at Spike 4 time.

## F-003 — Task 1: .venv-spike sibling directory not covered by harness .gitignore
- **Platform**: windows
- **Run ID**: n/a (harness setup)
- **Steps**: Create `demos/2048game/.venv-spike/`; run `git check-ignore -v` from `taketurn-demo/`.
- **Expected**: Harness `.gitignore` ignores the sibling venv.
- **Actual**: Git ignore rules do not reach above their own directory; gap recorded in README for Task 7.
- **Severity**: minor
- **Workaround**: Task 7 audits; do not edit game-level ignore files.

## F-004 — Task 1: polyglot-gate noise on regenerable ephemeral venvs
- **Platform**: windows
- **Run ID**: n/a
- **Steps**: Run code review gate after Task 1 commit.
- **Expected**: Gate scans only deliverable files.
- **Actual**: 3 fix cycles consumed by gate flagging `.venv-spike` and `taketurn-demo/.venv/`; zero deliverable defects.
- **Severity**: friction
- **Workaround**: Exclude regenerable venv paths from gate scans.

## F-005 — Task 3: Selkies viewer on :3000, not :3011
- **Platform**: x11 (tt-x11 container setup)
- **Run ID**: n/a
- **Steps**: Start tt-x11 with port 3011 published; open `http://localhost:3011`.
- **Expected**: Viewer renders desktop on :3011.
- **Actual**: Viewer serves on :3000; :3011 shows nothing.
- **Severity**: friction
- **Workaround**: Connect viewer on :3000; record corrected port in discovery.md procedure.

## F-006 — Task 3: /workspace bind-mount claim corrected; seed via docker cp
- **Platform**: x11
- **Run ID**: n/a
- **Steps**: Start tt-x11 expecting repo bind-mounted at /workspace; list /workspace.
- **Expected**: /workspace lists repo root.
- **Actual**: No bind mount present; seeded content with `docker cp` instead.
- **Severity**: minor
- **Workaround**: Seed via `docker cp`; record actual mount state in procedure.

## F-007 — Task 3: uv Python 3.13.16 vs system Python 3.14.4
- **Platform**: x11
- **Run ID**: n/a
- **Steps**: Run `python3 --version` vs uv-managed interpreter in tt-x11.
- **Expected**: Container Python is 3.13.x.
- **Actual**: System python is 3.14.4; 3.13.16 available only via uv.
- **Severity**: friction
- **Workaround**: Use the uv-managed 3.13.16 interpreter for harness and game envs.

## F-008 — Task 3: DISPLAY=:1 in tt-x11
- **Platform**: x11
- **Run ID**: n/a
- **Steps**: Open shell in tt-x11; echo DISPLAY; run X11 client query.
- **Expected**: DISPLAY set with answering X11 server.
- **Actual**: DISPLAY=:1 (not :0); X11 query succeeds only against :1.
- **Severity**: friction
- **Workaround**: Export DISPLAY=:1 for all X11 runs; record in procedure.

## F-009 — Task 5: Windows run clean, no friction
- **Platform**: windows
- **Run ID**: run_49b24d968538679e
- **Steps**: `poetry run python spikes/s2_blackbox_attach.py --platform windows --assert`.
- **Expected**: Exit 0 with changed board, 700x800 bounds, retained package.
- **Actual**: Exit 0; board changed after 4+ focus-verified arrows; bounds 700x800; still s2-windows.png 16.9 KB.
- **Severity**: friction (none observed)
- **Workaround**: None needed.

## F-010 — Task 6: TD-001 LinuxX11Adapter segfault on real libX11 (crash fixed)
- **Platform**: x11
- **Run ID**: n/a (no package produced)
- **Steps**: Run `s2_blackbox_attach.py --platform x11 --assert` in tt-x11 (DISPLAY=:1).
- **Expected**: enumerate_windows queries real X11 without crashing.
- **Actual**: Segfault exit 139: bare ctypes.CDLL, no prototypes, XGetWindowProperty called with 1 arg instead of 12; plus select_adapter returned FakeWindowAdapter (TT-090).
- **Severity**: blocker
- **Workaround**: Crash fixed in commit 821124d (verified live, zero segfaults); full function gated on TD-002.

## F-011 — Task 6: TD-002 enumerate_windows returns stub records (OPEN)
- **Platform**: x11
- **Run ID**: n/a (no package produced)
- **Steps**: Re-run X11 attach after TD-001 fix (commit e7ea395); call enumerate_windows live.
- **Expected**: Real titles, geometry, pids; attach-by-title matches 'Favur 2048'.
- **Actual**: Stub WindowInfo (title=XID, 100x100, pid=1); title match impossible; AC-3 OPEN.
- **Severity**: blocker
- **Workaround**: Remediation to develop: query WM_NAME/_NET_WM_NAME, XGetGeometry, _NET_WM_PID; then re-run Task 6.

## F-012 — Task 6: docker cp not security-profiled
- **Platform**: x11
- **Run ID**: n/a
- **Steps**: Run `docker cp` via approved runner in Task 6 session.
- **Expected**: Command executes under security profile.
- **Actual**: Rejected as not profiled; seeding done via alternate path.
- **Severity**: friction
- **Workaround**: Run via approved runner path; profile docker cp for future container tasks.

## F-013 — Task 6: docker exec dash-arg rejection
- **Platform**: x11
- **Run ID**: n/a
- **Steps**: Run `docker exec` with a leading-dash argument.
- **Expected**: Argument passed through to container command.
- **Actual**: Runner rejects leading-dash args.
- **Severity**: friction
- **Workaround**: Avoid leading-dash args or use `--` separator form.

## F-014 — Task 6: venv-symlink resolve() escapes /workspace (SP-E01 risk)
- **Platform**: x11
- **Run ID**: n/a
- **Steps**: Resolve venv symlink path; copy seed through resolved path.
- **Expected**: Resolved path stays under /workspace.
- **Actual**: resolve() escapes /workspace, tripping SP-E01 containment thinking.
- **Severity**: friction
- **Workaround**: Copy through the resolved path explicitly; record for Sprint 2 container work.

## F-015 — Task 6: 16-minute hang pre-package on retry
- **Platform**: x11
- **Run ID**: n/a (no package produced)
- **Steps**: Retry X11 run; observe pre-package stage.
- **Expected**: Run completes or fails within timeout.
- **Actual**: 16-minute hang before package creation; killed and retried.
- **Severity**: major
- **Workaround**: Kill/retry with explicit timeout; record hang evidence for Sprint 2.

## F-016 — DR-007 remediation: tt-x11 re-created healthy, X11 harness honest no-run SP-E01 (AC-3 deferred to reserve sprint)
- **Platform**: x11
- **Run ID**: n/a (no package produced — honest no-run)
- **Steps**: Pre-flight `docker ps`/`docker images` (daemon empty); `docker pull` digest-pinned selkies image OK; `docker run -d --name tt-x11 -e PIXELFLUX_WAYLAND=false -p 3000:3000` OK; verified DISPLAY=:1 via xdpyinfo and viewer HTTP 200 on :3000; single scripted `docker exec sh -c` run of `spikes/s2_blackbox_attach.py --platform x11 --assert`.
- **Expected**: Exit 0 with RUN_ID and retained run package showing changed board.
- **Actual**: Harness exit 1 SP-E01 with no RUN_ID/package — game-side display init fails container-side (frozen game code, out of platform scope); harness timeout path hangs on blocking stderr read. Container itself healthy. Per DR-007 option B, AC-3 deferred to reserve sprint.
- **Severity**: blocker (AC-3 OPEN, carried)
- **Workaround**: Reserve sprint: fix game-side container display init + harness timeout hang, then re-run single scripted attach.

## F-017 ― DR-007 second remediation attempt: container healthy, game window up, harness hangs with zero output (honest no-run, AC-3 deferred)
- **Platform**: x11
- **Run ID**: n/a (no package produced ― honest no-run)
- **Steps**: Pre-flight `docker ps` showed tt-x11 Up 18min; verified DISPLAY=:1 and viewer HTTP 200 on :3000. Repaired stale `.venv-spike/bin/python` symlink; installed game deps into container venv. Single scripted `docker exec tt-x11 sh -c 'cd /workspace/demos/2048game/taketurn-demo && DISPLAY=:1 PYTHONPATH=/workspace/src .venv-spike/bin/python -m spikes.s2_blackbox_attach --platform linux --assert'`.
- **Expected**: Exit 0 with RUN_ID and retained run package showing changed board.
- **Actual**: Game launched and `Favur 2048` window mapped, but harness printed zero stdout/stderr for 300s and was killed. No s2_linux.json, no RUN_ID, no package. RESOLVED in rounds 6-7: the hang was the XID-parsing defect (F-018) plus the bounds defect (F-019); the corrected final command is `docker exec -w /workspace/demos/2048game/taketurn-demo tt-x11 sh -c "cd /workspace/demos/2048game/taketurn-demo && DISPLAY=:1 SDL_VIDEODRIVER=x11 SDL_AUDIODRIVER=dummy PYTHONPATH=/workspace/src:/workspace/demos/2048game/taketurn-demo timeout 220 /lsiopy/bin/python -u -m spikes.s2_blackbox_attach --platform linux --assert --evidence-name s2_x11.json"` which exits 0 (round-6 repair RUN_ID run_ea00fbbf020916fd; run_ef4b39ea3e218622 historical; round-8 run_bd9ac0a089a2851b historical; round-7 run_3622bad70a21a2a4 historical).
- **Severity**: blocker (RESOLVED round 8; AC-3 closed)
- **Workaround**: none needed post-fix.

## F-018 — _NET_CLIENT_LIST 32-bit XID parsing defect in LinuxX11Adapter (FIXED, round 6)
- **Platform**: x11
- **Run ID**: run_39108274f63e73f8 (round-6 run; superseded by run_ef4b39ea3e218622; run_3622bad70a21a2a4 historical)
- **Steps**: Enumerate windows on tt-x11 DISPLAY=:1 via LinuxX11Adapter.enumerate_windows.
- **Expected**: The "Favur 2048" client window (0xa00009) appears in _NET_CLIENT_LIST enumeration.
- **Actual**: Xlib returns format-32 properties as arrays of C longs (8 bytes on LP64); the adapter read nitems*4 bytes, dropping every second XID so the game window was never enumerated. Fixed in round 6 by normalizing each long to its low 4 bytes in _read_window_property_with_format plus _parse_xid_list; TDD, 73 adapter tests green, review PASS.
- **Severity**: major
- **Workaround**: none needed post-fix.

## F-020 — Task 5/6: hardcoded Windows still export overwrote s2-windows.png (FIXED, 17dcb51)
- **Platform**: windows (defect surfaced by the X11 run)
- **Run ID**: run_bd9ac0a089a2851b (X11 run whose export triggered the overwrite); Task 5 run run_49b24d968538679e (still overwritten)
- **Steps**: Run the X11 attach; observe `docs/img/s2-windows.png` rewritten.
- **Expected**: The X11 run writes only `docs/img/s2-x11.png`.
- **Actual**: The export site used a hardcoded `s2-windows.png` path, so the X11 run overwrote the Task 5 still: 16,891 B -> 15,440 B in commit 0168be8.
- **Severity**: major
- **Workaround**: none needed post-fix; repaired in commit 17dcb51 by `still_path(platform)` + `_STILL_FILENAMES` + platform-scoped export at :649-655, with 5 pinning tests in `tests/spikes/test_s2_still_path.py`; `s2-windows.png` restored byte-exact at 16,891 B.

## F-019 — LinuxX11Adapter.get_client_bounds subtracted _NET_FRAME_EXTENTS from client geometry (FIXED, round 7)
- **Platform**: x11
- **Run ID**: run_ea00fbbf020916fd (round-6 repair final exit-0 run; run_ef4b39ea3e218622 historical; round-8 run_bd9ac0a089a2851b historical — all 6 frames verified solid black; round-7 run_3622bad70a21a2a4 historical)
- **Steps**: Read client bounds for the 700x800 "Favur 2048" window under openbox (frame extents left+right=2, top+bottom=25).
- **Expected**: Client bounds 700x800 (xwininfo: 0xa00009 700x800+290+112).
- **Actual**: The live ctypes path subtracted _NET_FRAME_EXTENTS from the XGetGeometry result, reporting 698x775 and failing SP-E03 (bounds_mismatch). Root cause: XGetGeometry on the client XID already returns the true client size; per EWMH, _NET_FRAME_EXTENTS describes the frame AROUND the client and must only expand the window (frame) bounds. Fixed in round 7 (DR-005-authorized, TD-004): client = raw geometry (space=CLIENT), window = geometry expanded by extents (space=SCREEN), extents decoded as 4-byte LE words. TDD regression test red at 698x775, green at 700x800; 73 adapter tests green; ruff/mypy clean; review PASS (registry://code-reviews/phase-1-sprint-1-task-6-round7-review.md).
- **Severity**: major
- **Workaround**: none needed post-fix.
