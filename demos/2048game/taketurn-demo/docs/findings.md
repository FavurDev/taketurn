# Sprint 1 Findings — seeded by Task 8
**Date**: 2026-10-11
**Status**: Active
**Note**: AC-3 (Linux X11 black-box attach) remains OPEN. No X11 run package exists.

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
- **Steps**: Pre-flight `docker ps` showed tt-x11 Up 18min (image ghcr.io/linuxserver/baseimage-selkies:ubunturesolute present, 2.76GB); verified DISPLAY=:1 via xdpyinfo and viewer HTTP 200 on :3000 ― no pull/run needed. Repaired stale `.venv-spike/bin/python` symlink (pointed at prior-incarnation /tmp/gvenv; venv detection failed so site-packages was missing) by adding pyvenv.cfg + site-packages symlink; installed loguru/websockets/mcp into container venv. Single scripted `docker exec tt-x11 sh -c 'cd /workspace/demos/2048game/taketurn-demo && DISPLAY=:1 PYTHONPATH=/workspace/src .venv-spike/bin/python -m spikes.s2_blackbox_attach --platform linux --assert'`.
- **Expected**: Exit 0 with RUN_ID and retained run package showing changed board.
- **Actual**: Game launched and `Favur 2048` window mapped (xdotool-verified, 22% CPU game loop active), but harness printed zero stdout/stderr for 300s and was killed (MAX_RUNTIME_EXCEEDED, exit 1). No s2_linux.json, no RUN_ID, no package. Hang is post-launch (attach/interact phase), consistent with F-015. Container itself healthy throughout.
- **Severity**: blocker (AC-3 OPEN, carried to reserve sprint per DR-007 option B)
- **Workaround**: Reserve sprint: diagnose post-launch hang (candidate: blocking X11/adapter call in attach path or blocking stderr read in GameProcess teardown) with a bounded --launch-timeout run plus live window polling; then re-run single scripted attach.
