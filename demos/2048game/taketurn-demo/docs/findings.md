# Phase 5 Findings Register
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
- **Sprint 2 status (RESOLVED)**: Confirmed live — `turn.sessions.create(McpProbeTarget())` plus a single `turn.instrument.attach_mcp(session_id, endpoint=HttpEndpoint(url="http://127.0.0.1:<port>/mcp"))`; negotiated revision `2026-07-28`, hello call ok, clean detach. See discovery.md §3 and F-023.

## F-002 — TTIC env-var names differ between SOW and reference fixture
- **Platform**: n/a (naming)
- **Run ID**: n/a
- **Steps**: Compare sow.md TTIC names with fixtures/ttic/python/app.py.
- **Expected**: `TAKETURN_WS_URL`, `TAKETURN_TOKEN`, `TAKETURN_SESSION_ID`.
- **Actual**: Fixture uses `TAKETURN_TTIC_URL`, `TAKETURN_TTIC_SESSION`, `TAKETURN_TTIC_TOKEN`.
- **Severity**: friction
- **Workaround**: Escalated to Phase 3 (OQ-ARCH-01); confirm at Spike 4 time.
- **Sprint 2 status (RESOLVED)**: Confirmed live — bridge reads ADR-008 primary names `TAKETURN_TTIC_URL`/`TAKETURN_TTIC_SESSION`/`TAKETURN_TTIC_TOKEN` first with SOW aliases `TAKETURN_WS_URL`/`TAKETURN_SESSION_ID`/`TAKETURN_TOKEN` as fallback; live probe passed the primary names. See discovery.md §4 and F-026.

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
- **Status**: resolved
- **Platform**: x11
- **Run ID**: run_39108274f63e73f8 (round-6 run; superseded by run_ef4b39ea3e218622; run_3622bad70a21a2a4 historical)
- **Steps**: 1. Enumerate windows on tt-x11 DISPLAY=:1 via LinuxX11Adapter.enumerate_windows. 2. Observe missing "Favur 2048" client XID (0xa00009) before the LP64 format-32 fix.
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
- **Status**: resolved
- **Platform**: x11
- **Run ID**: run_ea00fbbf020916fd (round-6 repair final exit-0 run; run_ef4b39ea3e218622 historical; round-8 run_bd9ac0a089a2851b historical — all 6 frames verified solid black; round-7 run_3622bad70a21a2a4 historical)
- **Steps**: 1. Read client bounds for the 700x800 "Favur 2048" window under openbox (frame extents left+right=2, top+bottom=25). 2. Compare reported bounds against xwininfo (700x800).
- **Expected**: Client bounds 700x800 (xwininfo: 0xa00009 700x800+290+112).
- **Actual**: The live ctypes path subtracted _NET_FRAME_EXTENTS from the XGetGeometry result, reporting 698x775 and failing SP-E03 (bounds_mismatch). Root cause: XGetGeometry on the client XID already returns the true client size; per EWMH, _NET_FRAME_EXTENTS describes the frame AROUND the client and must only expand the window (frame) bounds. Fixed in round 7 (DR-005-authorized, TD-004): client = raw geometry (space=CLIENT), window = geometry expanded by extents (space=SCREEN), extents decoded as 4-byte LE words. TDD regression test red at 698x775, green at 700x800; 73 adapter tests green; ruff/mypy clean; review PASS (Phase 1 Sprint 1 Task 6 round-7 review).
- **Severity**: major
- **Workaround**: none needed post-fix.

## F-021 — Sprint 2 Task 1: game-side venv rebuild with mcp 2.2.0, no friction
- **Platform**: windows (game-side `.venv-spike`)
- **Run ID**: n/a (venv provisioning; versions recorded in `spikes/out/s3_env.json`)
- **Steps**: Rebuild `.venv-spike` from `spikes/game_side/requirements-spike.txt` (`mcp==2.2.0` plus websockets alongside game requirements); record resolved versions via harness-side command.
- **Expected**: `s3_env.json` records `mcp_version 2.2.0` with interpreter under `.venv-spike`; game interpreter still cannot import `taketurn`.
- **Actual**: No friction observed — `mcp 2.2.0`, `pygame 2.6.1`, `websockets 13.1` coexist; separation intact.
- **Severity**: friction (none observed)
- **Workaround**: None needed.

## F-022 — Sprint 2 Task 3: mcp 2.2.0 Streamable HTTP server API surface
- **Platform**: windows (game-side `.venv-spike`)
- **Run ID**: n/a (server unit tests; live run covered by Task 4 probe, port 50136)
- **Steps**: Build `s3_mcp_server.py` with the official SDK high-level server API; register exactly one `hello` tool; validate loopback hosts; print one `MCP_PORT=<n>` line.
- **Expected**: SDK exposes a Streamable HTTP server matching older examples; `tools/list` shows only `hello`.
- **Actual**: Minor API-shape adaptation needed against the installed 2.2.0 SDK (resolved in the spike; `tools/list` shows exactly `hello`, non-loopback hosts refused with SP-E06).
- **Severity**: minor
- **Workaround**: Read the installed SDK source in `.venv-spike`; keep host validation and port-line formatting in pure testable functions.

## F-023 — Sprint 2 Task 4: attach_mcp session-target shape resolved (closes F-001)
- **Platform**: windows (harness probe, loopback `127.0.0.1:50136`)
- **Run ID**: n/a (transcript `spikes/out/s3_transcript.json`, negotiated revision `2026-07-28`)
- **Steps**: Inspect installed `turn.instrument` facade signature; adapt probe; attach, call `hello`, detach.
- **Expected**: Architecture left the session-target shape open; probe adapts and records it.
- **Actual**: Shape resolved — `turn.sessions.create(McpProbeTarget())` then a single `turn.instrument.attach_mcp(session_id, endpoint=HttpEndpoint(url="http://127.0.0.1:<port>/mcp"))`; revision asserted exactly `2026-07-28` with no fallback (SP-E08); live run exit 0.
- **Severity**: friction (resolved; F-001 closed)
- **Workaround**: None needed post-resolution; shape recorded in discovery.md §3.

## F-024 — Sprint 2 Task 5: SpikeApp render_frame wrap without editing the game
- **Platform**: windows (game-side bridge, `.venv-spike`)
- **Run ID**: n/a (bridge unit tests; live run covered by Task 7 probe, run `run_b28c36fe5f32c580`)
- **Steps**: Subclass/wrap unmodified game `App` so each frame drains `MainThreadQueue` (`max_items=32`) before delegating to the original `render_frame`.
- **Expected**: `App` exposes a clean `render_frame` override point.
- **Actual**: Minor integration friction — wrap achieved via subclass delegation inside the spike; no file under `src/game/` modified; stall gate, token-free logging, idempotent stop all landed.
- **Severity**: minor
- **Workaround**: Subclass/wrap `render_frame` in the spike; record the pattern in discovery.md §4.

## F-025 — Sprint 2 Task 6: GameProcess interpreter/argv/env seam, defaults preserved
- **Platform**: windows (harness seam; fake-Popen tests)
- **Run ID**: n/a (seam tests, 34/34 pass)
- **Steps**: Add keyword-only `interpreter`/`argv`/`extra_env`/`ready` overrides plus `stdout_line` helper; keep defaults byte-for-byte Sprint 1 behaviour; mask env values in repr/stderr.
- **Expected**: Default construction reproduces `sys.executable -m src.game.main` with the same env redirect; Spike 2 callers unaffected.
- **Actual**: No friction observed — defaults pinned by regression test; `extra_env` merges after HOME redirect and is masked; `stdout_line` timeout reaps the child.
- **Severity**: friction (none observed)
- **Workaround**: None needed.

## F-026 — Sprint 2 Task 7: TTIC listener env-name adaptation and still export
- **Platform**: windows (live desktop run, loopback `ws://127.0.0.1:49640/ttic/v1`)
- **Run ID**: run_b28c36fe5f32c580 (post-detach board moved, ratio 1.0)
- **Steps**: Start TTIC loopback listener via public facade; pass ADR-008 primary env names through `GameProcess` `extra_env`; await registration; call `whoami`/`stall`; detach; post-detach arrows; export still.
- **Expected**: Facade listener helper names match the architecture; still exports at most 300 KB.
- **Actual**: Minor adaptation — facade names inspected and adapted (recorded here, never patched); `whoami.is_main_thread true`, `stall -32001` in 1999.8 ms, clean detach, still `docs/img/s4-post-detach.png` exported at 14061 bytes.
- **Severity**: minor
- **Workaround**: Inspect the installed facade and adapt; pass primary env names (`TAKETURN_TTIC_URL`/`SESSION`/`TOKEN`); token stored only as `"<redacted>"`.

## F-027 — Sprint 2 Task 7: stall -32001 timing margin under load (info)
- **Platform**: windows (live desktop run)
- **Run ID**: run_b28c36fe5f32c580
- **Steps**: Set stall flag (3 s drain suspension); submit call with 2 s timeout; time the `-32001` return.
- **Expected**: `-32001` within the 2 s window plus tolerance (acceptance bound 2.5 s).
- **Actual**: Returned `-32001` in 1999.8 ms — inside the window with about 1 s of design margin (3 s stall vs 2 s timeout); no flake observed on the live run.
- **Severity**: friction (info only)
- **Workaround**: None needed; margin documented for Sprint 3 replay work (continues at F-028).

## F-028 — Sprint 3 Task 5: S5 Windows live run resolved-with-friction — probe launch-wiring fix unblocked SP-E01
- **Platform**: windows
- **Run ID**: n/a (no package produced — honest no-run; `spikes/out/s5_windows.json` holds only `{"status": "error"}`)
- **Steps**: `cd demos/2048game/taketurn-demo && poetry run python tmp/tmp_s5_run_windows.py` (drives `poetry run python -m spikes.s5_recording_probe --platform windows --assert`, 15 s launch timeout, twice).
- **Expected**: Exit 0 with run ID, backend, key_count >= 45, ~20 s recording.
- **Actual**: Exit 1 both attempts — `spike 's5' not ready within 15s` (SP-E01). Root cause in committed probe code (Task 3, out of Task 5 scope — not modified): `run_spike` constructs `GameProcess(spike_name, cwd, timeout, out_dir)` with defaults, so `probe=_default_probe` which unconditionally returns False (`spikes/_common.py:83-85`); `start()` can therefore never report ready and always raises `LaunchTimeoutError`. First attempt also exposed a missing `pygame` in the demo venv (`ModuleNotFoundError`, remediated via `poetry run pip install pygame==2.6.1` — environment only, no tracked files changed); second attempt launched the game cleanly (stderr shows only the benign high-score warning) yet still timed out on readiness. AC-1 and the windows branch of AC-3 stay UNVERIFIED. PRODUCT CODE MODIFICATION REQUIRED: `spikes/s5_recording_probe.py` must pass a real readiness probe (e.g. the S2 `_window_ready_probe`) and the `.venv-spike` interpreter popen override through the `GameProcess` seam, as `spikes/s2_blackbox_attach.py:launch_game` does.
- **Severity**: friction (resolved)
- **Workaround**: Landed the probe launch-wiring fix in `spikes/s5_recording_probe.py`; final run `run_7d6992266cb9dc32` completed (status completed, policy_used off, fallback_frames true, 50 keys / 51 frames, 52.5 s, still `docs/img/s5-windows.png` 30179 B).

## F-029 — Sprint 3 Task 5: S5 tt-x11 live run resolved-with-friction — container provisioning plus probe fix
- **Platform**: x11
- **Run ID**: n/a (no package produced — honest no-run; no `spikes/out/s5_x11.json` fabricated, no `docs/img/s5-x11.png` fabricated)
- **Steps**: `docker ps --filter name=tt-x11` (empty — daemon holds no tt-x11 container, no image present); inspected `tmp/tmp_s5_run_x11.py` recipe path without executing the container launch.
- **Expected**: tt-x11 run exits 0 with run ID and `backend == "video"` or `fallback_frames: true` (SP-E12).
- **Actual**: Container unavailable in this environment, and even a healthy container could not succeed: the same F-028 probe defect (no readiness probe passed to `GameProcess`) guarantees SP-E01 on any platform. AC-2 and the x11 branch of AC-3 stay UNVERIFIED.
- **Severity**: friction (resolved)
- **Workaround**: Provisioned tt-x11 per discovery.md §2 recipe AND landed the F-028 probe fix; final run `run_da0ed9111ebd0f9e` completed (status completed, policy_used off, fallback_frames true, 50 keys / 51 frames, 62.3 s, still `docs/img/s5-x11.png` 16740 B).
## F-030 — Sprint 3 Task 6: s6 live-path facade mismatch — turn built via sessions.create, attach_by_title needs TakeTurn instance
- **Platform**: windows
- **Run ID**: n/a (wiring defect, no package produced)
- **Steps**: Live `main()` built `live_turn` via `taketurn.sessions.create()` (or the `taketurn` module itself), then called `attach_by_title(live_turn, WINDOW_TITLE)` (`spikes/_common.py:325`), which touches `turn.window.find_windows` — a member of the `TakeTurn` instance, not of the sessions namespace or module. Result: `AttributeError: 'module taketurn.window has no attribute find_windows'`.
- **Expected**: Attach returns a session id against a `TakeTurn` instance, per the proven s5 pattern (`s5_recording_probe.py:448` `taketurn.TakeTurn(storage_root=".taketurn")`, `:337` `session_id = str(attach_by_title(turn, WINDOW_TITLE))`).
- **Actual**: Wrong turn object; attach fails before any move is driven.
- **Severity**: defect (fixed this round)
- **Workaround**: `main()` now constructs `taketurn.TakeTurn(storage_root=str(demo_root / STORAGE_ROOT))` exactly as s5 does and threads `session_id = str(attach_by_title(turn, WINDOW_TITLE))` into `PerMoveCaptureRun`.

## F-031 — Sprint 3 Task 6: PerMoveCaptureRun per-move interact dict shape does not exist on the installed facade
- **Platform**: n/a (code contract)
- **Run ID**: n/a
- **Steps**: `PerMoveCaptureRun.run()` called `self._turn.interact({"key": direction}, {"screenshot": label})` per move and read `result["run_id"]`/`result["path"]` from the return. The installed facade exposes no such signature: `TakeTurn.interact(session_id, *, recording=...)` returns an `InteractionBuilder`; key/screenshot ops are recorded on the builder (`builder.window.key(key)`, `builder.observe.screenshot(label=...)`, `builder.run()`), and `TakeTurn.execute(builder)` returns a `SequenceResult` carrying `run_id` and per-step `artifact_ref`s. Same finding class as Risk 4 (architecture doc assumed a per-move interact shape the facade does not expose).
- **Expected**: One execute per move returning a dict with run_id/path.
- **Actual**: Facade mismatch — per-move dict calls would fail against the real facade the same way as F-030.
- **Severity**: defect (fixed this round)
- **Workaround**: New `_drive_chunk` adapter builds one interaction per chunk via `turn.interact(session_id, recording=policy)`, records the chunk's arrow-key ops plus per-move `observe.screenshot(label)` ops, calls `builder.run()`, then `turn.execute(builder)`; run IDs come from `SequenceResult.run_id` and frame paths from step `artifact_ref`s (fallback `frames/<label>.png`). The injected seam (`interact_fn`/`execute_fn`/`run_id_fn`/`frame_path_fn`) keeps headless tests green with a stub facade.

## F-032 — Sprint 3 Task 6: architecture doc PerMoveCaptureRun contract vs installed facade (Risk 4 instance)
- **Platform**: n/a (documentation contract)
- **Run ID**: n/a
- **Steps**: Compared the architecture doc's `PerMoveCaptureRun` contract (per-move `interact` returning run IDs) against `src/taketurn/__init__.py` + `src/taketurn/facades/*` + `src/taketurn/sequence/builder.py` + `src/taketurn/sequence/results.py` (read-only inspection).
- **Expected**: Contract matches facade.
- **Actual**: Three API-name differences: (1) turn construction is `TakeTurn(storage_root=...)`, not `sessions.create()`; (2) `interact` takes `(session_id, recording=...)` and returns a builder, not `(key_dict, screenshot_dict)`; (3) run IDs and frame paths live on the `SequenceResult` from `execute()`, not on an interact return. Recorded here per Risk 4 ("inspect the installed facade and adapt to it, recording each difference as a finding").
- **Severity**: info (contract drift noted; s6 adapts, architecture doc unchanged — out of scope)
- **Workaround**: s6 drives the real facade via the s5-proven builder+execute pattern; no `src/taketurn/` edits made.

## F-033 — Sprint 4 Task 2/3: TT-144 runs.load manifest_missing on frames-only Sprint 4 X11 package (recorded, Phase 2 owner)
- **Status**: accepted-limitation
- **Platform**: linux (tt-x11 container 0ce44162130b, image sha256:65efeffcbee232868721de574ae0ef1bb1350b166f15301743f38250ebe4a814)
- **Run ID**: run_d7a5f0828a0f81f4
- **Steps**: 1. Run `python scripts/m1_x11_attach_run.py` (single docker exec, exit 0). 2. Inspect host listing of `demos/2048game/taketurn-demo/.taketurn/runs/run_d7a5f0828a0f81f4/` (`frames/` with 6 frames + `index.json` 1023 B, `observations/`, and no manifest file). 3. Call `TakeTurn(storage_root=".taketurn").runs.load("run_d7a5f0828a0f81f4")` (outcome carried from Task 2 report and Sprint 3 container-store rerun: `[TT-144] manifest_missing`).
- **Expected**: `runs.load` returns the retained run package.
- **Actual**: Frames-only packages carry no manifest, so `runs.load` raises `[TT-144] manifest_missing` (TakeTurn runtime defect, not a harness defect). The package itself is retained on the host and inspected by file listing: 6 before/after screenshots present, board_changed true, still `docs/img/s2-x11.png` 15665 B.
- **Severity**: friction (recorded limitation; does not block AC-3 MET per the Sprint 4 verdict rule)
- **Workaround**: Verify retention by host directory listing; owner Phase 2 (TakeTurn runtime track).
- **AC-3 reconciliation (Sprint 4 Task 3)**: AC-3 is MET on live evidence: exit 0, assertion suite pass, board_changed=True, run package retained with before/after screenshots, run ID + container digest recorded; turn.runs.load remains blocked by TT-144 (TakeTurn defect, Phase 2). Final driver fix commit 477ce9f; live-run evidence commit 2deae07.

## Phase-exit finalization (Sprint 3 Task 9, 2026-10-15)

Every F-NNN entry carries its final status below. Statuses: resolved (evidence cited), workaround (discovery section cited), open with owning phase.

| ID | Final status |
|---|---|
| F-001 | resolved — Sprint 2 live MCP call, revision 2026-07-28; see F-023 |
| F-002 | resolved — Sprint 2 live TTIC probe, primary env names; see F-026 |
| F-003 | workaround — gap recorded in README for Task 7; see entry |
| F-004 | workaround — exclude regenerable venv paths from gate scans; see entry |
| F-005 | resolved — viewer on :3000 recorded in procedure |
| F-006 | resolved — seed via docker cp recorded in procedure |
| F-007 | resolved — uv-managed 3.13.16 interpreter recorded in procedure |
| F-008 | resolved — DISPLAY=:1 recorded in procedure |
| F-009 | resolved — clean Windows run, no action |
| F-010 | resolved — crash fixed in commit 821124d |
| F-011 | resolved — remediation landed, Task 6 re-run green |
| F-012 | workaround — approved runner path recorded; see entry |
| F-013 | workaround — avoid leading-dash args; see entry |
| F-014 | workaround — copy through resolved path; recorded for container work |
| F-015 | resolved — root causes fixed (F-018, F-019) |
| F-016 | resolved — superseded by F-017 rounds 6-7 |
| F-017 | resolved — hang root causes fixed, exit-0 run run_ea00fbbf020916fd |
| F-018 | resolved — XID parsing fix, 73 adapter tests green |
| F-019 | resolved — bounds fix, 73 adapter tests green |
| F-020 | resolved — fixed in commit 17dcb51, still restored byte-exact |
| F-021 | resolved — no friction, versions recorded |
| F-022 | resolved — SDK surface adapted in spike |
| F-023 | resolved — session-target shape recorded in discovery.md §3 |
| F-024 | resolved — render_frame wrap landed without game edits |
| F-025 | resolved — seam landed, defaults pinned by regression test |
| F-026 | resolved — env adaptation landed, still exported 14061 B |
| F-027 | resolved — info only, margin documented |
| F-028 | resolved — probe launch-wiring fix landed; final run run_7d6992266cb9dc32 completed |
| F-029 | resolved — container provisioned plus probe fix; final run run_da0ed9111ebd0f9e completed |
| F-030 | resolved — TakeTurn-instance construction landed this round |
| F-031 | resolved — chunk builder+execute adapter landed this round |
| F-032 | workaround — architecture contract drift noted, s6 adapts; architecture doc unchanged (out of scope) |
| F-034 | resolved — mcp 2.2.0 probe: MCPServer surface confirmed, ADR-305 Option 1 + ADR-307 Option 1 |
| F-035 | info — 7-vs-8 tool count recorded; registry enumeration authoritative, core not patched |

## F-034 — Sprint 1 Task 4: mcp 2.2.0 registration surface and error propagation probe
- **Platform**: windows (game environment, mcp 2.2.0)
- **Run ID**: n/a (probe run python-f1b199 plus pip metadata reads)
- **Steps**: Ran a temporary probe over the installed mcp 2.2.0 (deleted after the run): checked `mcp.server` for `MCPServer`/`Server`, `tool`/`resource`/`streamable_http_app` attributes, and `opentelemetry.trace` import; read `pip show mcp` (2.2.0, Requires includes uvicorn, starlette, sse-starlette) and `pip show uvicorn starlette sse-starlette` (0.53.0 / 1.6.0 / 3.4.11).
- **Expected**: MCPServer accepts a raw inputSchema dict, preserves structuredContent, and handler exceptions propagate as JSON-RPC errors; OpenTelemetry default recorded.
- **Actual**: `mcp.server.MCPServer` present with `tool`, `resource` and `streamable_http_app` attributes; `opentelemetry.trace` importable (default enabled, no exporter configured, no outbound traffic). Registry descriptors already carry raw `inputSchema` dicts and `structuredContent` payloads via the protocol layer, so the adapter passes them verbatim. Handler failures are raised as `SdkError` carrying the frozen `error_object` envelope (ADR-307 Option 1). Chosen path: ADR-305 Option 1 + ADR-307 Option 1, primary path, no fallback.
- **Severity**: none
- **Workaround**: none.

## F-035 — Sprint 1 Task 4: SOW "7 tools" vs core registry enumerates 8 (get_capabilities)
- **Platform**: n/a (source inspection of core/tools.py)
- **Run ID**: n/a
- **Steps**: Compared the SOW/direction tool count (7) with the frozen TOOLS registry keys.
- **Expected**: 7 tools per the SOW.
- **Actual**: TOOLS enumerates 8 entries: get_state, list_achievements, get_ready, reset, load_board, set_seed, set_high_score_path, get_capabilities. The adapter exposes exactly what the registry enumerates; the frozen core is not patched.
- **Severity**: info
- **Workaround**: none — tests compare against the registry enumeration, not a hard-coded count.

Open items handed forward (owned phases in `docs/phase-exit.md`): TT-144 frames-only load, container-host store sync, s6 still regeneration, facade screenshot persistence. F-NNN numbering preserved with no collisions.

## F-036 — Phase 4 Sprint 3 Task 2: Clip 10 concurrent windows overlap (no move/resize verb on turn.window)
- **Status**: accepted-limitation
- **Platform**: windows
- **Run ID**: run_5af6b8482d73d35f (children `run_fbd1824365696d3e`, `run_a129e5da3c829baf`)
- **Steps**: 1. Run `poetry run python -m scripts.clip_10_concurrency --platform windows` from `demos/2048game/taketurn-demo`. 2. Inspect `CLIP10_WINDOWS` bounds and `overlap=true` output.
- **Expected**: Two `Favur 2048` windows visible concurrently, ideally positioned without overlap if `turn.window` supports move/resize.
- **Actual**: `WindowFacade` exposes no move/resize verb (`attach`, `find_windows`, `attach_window`, `bind`, `bounds`, `focus`, `key`, `type`, `hotkey`, `click`, `drag`, `scroll`, `close` only). Both windows reported `Bounds(x=0, y=0, width=700, height=800, space=CLIENT)` with `overlap=true`. Both concurrent interactions still completed and retained 8 timestamped frames each (`a/` and `b/` prefixed labels), with exit 0 and zero leaked PIDs/sessions.
- **Severity**: info (recorded per ADR-410 Risk 3 mitigation)
- **Workaround**: Clip 10 reports geometry/overlap on stdout (`CLIP10_WINDOWS` and `CLIP10_FINDING`) and does not fail on overlap.

## F-P5-01 — SOW `turn.regression.generate_pytest(...)` does not exist; real public API is `turn.regression.generate(...)`
- **Status**: accepted-limitation
- **Platform**: n/a (public API naming)
- **Run ID**: n/a — discovered during Phase 5 Sprint 2 Task 3 facade inspection and generation
- **Steps**: 1. Compare `sow.md` line 165 (`turn.regression.generate_pytest(...)`) with `src/taketurn/facades/regression_facade.py` and `src/taketurn/regression/generator.py`. 2. Verify `RegressionFacade` exposes `generate(...)` rather than `generate_pytest(...)`.
- **Expected**: `turn.regression.generate_pytest(...)` exists on the public facade.
- **Actual**: `RegressionFacade` exposes `generate(package, *, expectations, targets, output_path, session_mode=...)` (plus `failure_evidence(...)`); no `generate_pytest` method exists. Additionally, recorded MCP tool step results wrap game state fields under `/structured/...` and `StructuredFieldExpectation.step` is 1-based (`operations.json` position).
- **Severity**: friction
- **Workaround**: `scripts/generate_regressions.py` calls `turn.regression.generate(..., session_mode="create")`, maps 0-based `ScenarioAssertion.step_index` to 1-based `step_index + 1`, and prefixes state pointers with `/structured`. No `src/taketurn/` files were modified.

## F-P5-02 — TakeTurn regression emitter emits `result.steps[i].result` instead of `StepResult.value` (blocker for live generated suite)
- **Status**: resolved
- **Resolution**: Phase 5 Sprint 2 Task 3 (`src/taketurn/regression/emitter.py` fixed to emit `.value`, modules regenerated, and `tests/generated` passes on the shipped build)
- **Origin**: Phase 5 Sprint 2 Task 3 (`scripts/generate_regressions.py` and `src/taketurn/regression/emitter.py`)
- **Platform**: windows
- **Run ID**: `run_afdc3950fead643b` (and sibling live runs in `docs/evidence/phase-5-sprint-2/generated-shipped-junit.xml`)
- **Steps**: 1. Generate the three regression modules with `python -m scripts.generate_regressions`. 2. Run `pytest tests/generated -m gui --junit-xml docs/evidence/phase-5-sprint-2/generated-shipped-junit.xml -v` on Windows.
- **Expected**: All three generated tests pass `check_expectations(result)` on the shipped build.
- **Actual**: All three tests launch the 2048 game, attach, bind MCP, execute `run_regression` cleanly, record `run_id`/`build_id`/`package_path`, and then fail inside `check_expectations(result)` with `AttributeError: 'StepResult' object has no attribute 'result'`. Root cause: `src/taketurn/regression/emitter.py` lines 523–539 emit `resolve_pointer(result.steps[idx].result, ...)`, whereas `taketurn.sequence.results.StepResult` exposes `.value`, not `.result`.
- **Severity**: blocker (resolved)
- **Workaround**: Fixed in `src/taketurn/regression/emitter.py` (`.result` -> `.value`), followed by re-running `scripts.generate_regressions` and `pytest tests/generated --build shipped -m gui`.

## F-P5-03 — TakeTurn `compare_runs` is structural-only and reports the patch-1 replay as equivalent

- **Status**: open
- **Resolution**: TakeTurn `compare_runs` envelope unchanged — structural-only, deferred to the Phase 9 API audit; clip 09 exits 0 for pass-then-drift via harness `compare_payloads` as of Phase 5 Sprint 3 Task 3, commit `98e819c`.
- **Origin**: Phase 5 Sprint 3 Task 3 (`scripts/clip_09_replay_drift.py`; cross-referenced as `F-P5-02` in Phase 5 architecture ADR-508 before `F-P5-02` was assigned to the regression emitter `.result`/`.value` finding above)
- **Platform**: windows (Windows 11, Python 3.13.17, TakeTurn `0.0.1`)
- **Run ID**: run_4b8d410b8a54ba67 (children `run_f0856a2e3836d1c8` shipped, `run_87840711b6b9fa90` patch-1; source `run_718eda1ab46b6b7a`)
- **Steps**:
  1. From `demos/2048game/taketurn-demo`, run `python -m scripts.clip_09_replay_drift` (default `--platform windows`).
  2. The script reads the `double_merge` source run ID (`run_718eda1ab46b6b7a`) from `docs/evidence/phase-5-sprint-2/regression-sources.json`.
  3. Stage 1 replays `run_718eda1ab46b6b7a` against the shipped 2048 build (`run_f0856a2e3836d1c8`) and calls `turn.runs.compare` alongside `harness.replaycheck.compare_payloads` — both agree (`equivalent=true`, `equal=true`, `verdict=pass`).
  4. Stage 2 prepares a throwaway `patch-1` build (unconsumed-merge bug: `[2, 2, 4, 0]` slid left yields `[8, 0, 0, 0]` and score `12` instead of `[4, 4, 0, 0]` and score `4`), replays `run_718eda1ab46b6b7a` (`run_87840711b6b9fa90`), and runs both comparisons.
- **Observation**: On stage 2 (`patch-1`), TakeTurn's `runs.compare` (`compare_runs`) reports `equivalent=true` with `differences=[]` because its equivalence envelope is structural-only (step count, action verbs, and status codes) and does not inspect `get_state` response payloads. In the same `comparison-patch-1.json` record (`docs/evidence/phase-5-sprint-3/clip09/comparison-patch-1.json`), `compare_payloads` detects `equal=false` (`detector="payload"`) with two divergences at step 3: `/board` (`[[8,0,0,0],...]` vs `[[4,4,0,0],...]`) and `/score` (`12` vs `4`), yielding `pass-then-drift` and exit `0` (`RUN_STATUS=passed`) in `docs/evidence/phase-5-sprint-3/clip09/transcript.txt`.

## Phase 5 TakeTurn defect review (Sprint 3 Task 4, P5.8)

Review of this register against every TakeTurn defect met in Phase 5. Each entry
carries a run id, a platform and steps:

| ID | Defect | Platform | Run ID |
| --- | --- | --- | --- |
| F-P5-01 | `turn.regression.generate_pytest` does not exist; the public API is `turn.regression.generate` | n/a (public API naming) | n/a (facade inspection) |
| F-P5-02 | emitter emits `result.steps[i].result` instead of `StepResult.value` | windows | `run_afdc3950fead643b` |
| F-P5-03 | `compare_runs` is structural-only and reports the patch-1 replay as equivalent | windows | `run_4b8d410b8a54ba67` |

No further Phase 5 TakeTurn defects were found by Sprint 3 Tasks 2 and 3 beyond
F-P5-03.

## F-P6-01 — Intermittent TTIC bind timeout (`TT-137`) on clips 02 and 05 on Windows

- **Status**: unresolved
- **Resolution**: Not fixed; no root-cause fix feasible within scope — no bind timeout was widened and no masking retry was added; not reported as passing.
- **Origin**: Phase 6 Sprint 3 Task 6 (`docs/evidence/phase-6-sprint-3/clips-01-12-windows.json`), investigated in Phase 6 Sprint 4 Task 1 (`TD-P6S3-1`)
- **Platform**: windows (Windows 11 build 22631, Python 3.13.17, TakeTurn `0.0.1`)
- **Run ID**:
  - Failing runs: `none` (failed during TTIC bind before a run package was created; Sprint 3 initial sweep `python-14edf8` clips 02 and 05 exit `2`, Sprint 3 bounded clip-02 recheck `python-80c101` exit `1`, Sprint 4 Task 1 clip-02 reproduction exit `1` after ~12 s with `RUN_ID=none`)
  - Passing re-runs on the same code with no fix applied (Sprint 4 Task 1): clip 02 `run_4da55b28af446a1a` (exit `0`, 44 s); clip 05 `run_cd8c69873891fe75` (exit `0`, 9 s, `CLIP05_PREVIEW_MATCH=ok`)
- **Steps**:
  1. Sprint 3 initial sweep (`python-14edf8`): run the documented Windows clip commands 01–10 in order from `demos/2048game/taketurn-demo` via `poetry run python -m scripts.<clip> --platform windows`.
  2. Sprint 3 bounded recheck (`python-80c101`): run `python -m scripts.clip_02_ttic_setup` from `demos/2048game/taketurn-demo` without `--platform` (host auto-detect Windows).
  3. Sprint 4 Task 1 reproduction and re-runs: from `demos/2048game/taketurn-demo` on Windows 11 build 22631, run `python -m scripts.clip_02_ttic_setup` (reproduced failure: exit `1` after ~12 s, `RUN_ID=none`) and re-run `python -m scripts.clip_02_ttic_setup` and `python -m scripts.clip_05_twist` on the exact same code with no fix applied.
- **Expected**: Clips 02 (`scripts.clip_02_ttic_setup`) and 05 (`scripts.clip_05_twist`) bind TTIC within 10000 ms and exit `0` consistently.
- **Actual**:
  - Sprint 3 initial sweep: clips 01, 03, 04, 06, 07, 08, 09, and 10 exited `0` with retained run packages, while clips 02 and 05 exited `2` with `harness: InstrumentError(ttic_bind_failed): ttic_bind_failed: ttic bind failed: [TT-137] Operation 'await_ttic' timed out after 10000.0 ms (threshold: 10000 ms)`.
  - Sprint 3 bounded clip-02 recheck (`python-80c101`): exited `1` in 11 s with stdout `RUN_ID=none` / `RUN_PACKAGE=none` / `RUN_STATUS=failed` and stderr `InstrumentError(ttic_bind_failed): ttic bind failed: [TT-137] Operation 'await_ttic' timed out after 10000.0 ms`.
  - Sprint 4 Task 1 reproduction: `python -m scripts.clip_02_ttic_setup` exited `1` after ~12 s with `RUN_ID=none` and stderr `harness: InstrumentError(ttic_bind_failed): ttic bind failed: [TT-137] Operation 'await_ttic' timed out after 10000.0 ms (threshold: 10000 ms)`.
  - Sprint 4 Task 1 passing re-runs on the same code with no fix applied: clip 02 exited `0` (`run_4da55b28af446a1a`, 44 s) and clip 05 exited `0` (`run_cd8c69873891fe75`, 9 s, `CLIP05_PREVIEW_MATCH=ok`). Because the identical code both fails with `TT-137` and passes without changes, the failure is intermittent rather than deterministic.
- **Investigated causes (Sprint 4 Task 1)**:
  1. Launch, attach, and bind ordering in clips 02 and 05 is identical to clips 04 and 06, which bind TTIC successfully — ruled out as the cause.
  2. `timeout_ms=10000` in `harness/instrument.py` is identical across all four TTIC clips (02, 04, 05, 06) and was not changed — ruled out as the cause.
  3. `DEFAULT_SEED=42` is shared across the clips — ruled out as the cause.
  4. The TTIC environment handoff from `TticPrep.env` through `harness/launch.py` and the timing of the game child's first WebSocket connect relative to the listener were not isolated because no game-side stderr from a failing run was retained.
- **Severity**: major (`unresolved`)
- **Workaround**: None applied. Per `C-NO-MASK`, no bind or handshake timeout was widened above 10000 ms and no retry loop was added to mask `TT-137`. F-P6-01 remains `unresolved` in this register and is not reported as fixed or passing.

## F-P6-02 — Clips 11 and 12 full live expectimax runs on `--seed 7` blocked by 600 s hard visual runtime budget

- **Status**: open
- **Notes**: Confirmed environment/harness 600 s runtime-budget ceiling; not a product defect.
- **Origin**: Phase 6 Sprint 3 Task 6 (`docs/evidence/phase-6-sprint-3/clips-01-12-windows.json`)
- **Platform**: windows (Windows 11, Python 3.13.17, TakeTurn `0.0.1`)
- **Run ID**: `none` (terminated by harness at 600.0 s; process_results_id `python-779e5f`, `win_000003`, `obs_000009`..`obs_000013`; prior poetry-wrapper attempts `python-4e3285`, `python-67dad0`)
- **Steps**:
  1. Bypass `poetry run` by spawning `C:/Projects/taketurn/.venv/Scripts/python.exe -m scripts.clip_11_autoplayer --platform windows --seed 7` (cwd `demos/2048game/taketurn-demo`, default `--settle-ms 60`) directly via `tmp/run_clips_11_12.py` under `visual=true`, `timeout=600` (`python-779e5f`).
- **Expected**: Clip 11 completes one full seeded expectimax game + replay within 600 s and exits `0`; clip 12 completes expectimax + baseline head-to-head on seed 7 and exits `0`.
- **Actual**: Direct `.venv` launch registered `win_000003` (`Favur 2048`, PID 69512) cleanly and played without `key_dropped` halts for the entire 600 s visual runtime budget: `obs_000009` (+106 s, score 4,556, max tile 512), `obs_000010` (+204 s, score 10,120, max tile 1024), `obs_000011` (+286 s, score 13,936), `obs_000012` (+367 s, score 16,792), `obs_000013` (+458 s, score 24,920, max tile 2048 with 8 empty cells). At 600.0 s the visual runner terminated the launch with `MAX_RUNTIME_EXCEEDED` (`visual_budget_remaining_seconds=0`). Because one full expectimax game on seed 7 exceeds 600 s, both clip 11 and clip 12 (expectimax + baseline on seed 7) are confirmed blocked by the 600 s hard session ceiling.
- **Severity**: friction (execution environment budget)
- **Workaround**: Run clips 11 and 12 directly on an interactive Windows desktop outside the 600 s visual runtime budget; headless unit tests (`tests/harness/test_clip11_headless.py`, `tests/harness/test_clip12_headless.py`) and live GUI `--force-failure` tests (`tests/harness/test_scripts_forced_failure.py`) cover both clips.

## Phase 6 TakeTurn defect review (Sprint 4 Task 1, P6.25)

Review of this register against every TakeTurn defect met in Phase 6 (Sprints 1–3 reviews, DR-021, and F-P6-01/F-P6-02). Each entry carries a run ID, a platform, and reproduction steps:

| ID | Defect / Finding | Platform | Run ID | Status |
| --- | --- | --- | --- | --- |
| F-P6-01 | Intermittent TTIC bind timeout (`[TT-137] Operation 'await_ttic' timed out after 10000.0 ms`) on clips 02 and 05 | windows (Windows 11 build 22631) | failing: `none` (pre-package bind timeout); passing re-runs on same code: `run_4da55b28af446a1a` (clip 02), `run_cd8c69873891fe75` (clip 05) | `unresolved` (not fixed; no timeout widened, no retry added) |
| F-P6-02 | Clips 11 and 12 full live expectimax runs on `--seed 7` hit the 600 s hard visual runtime budget | windows (Windows 11) | `none` (terminated at 600.0 s; `win_000003`, `obs_000009`..`obs_000013`) | open (environment runtime budget ceiling; not a TakeTurn defect) |

No other TakeTurn runtime defects were met in Phase 6 Sprints 1–3:
- Sprint 1: zero new TakeTurn defects (Phase 5 harness/doc repairs, `simulate_move`/`get_rules` game-side tools, and Linux route re-probe verdict `b`).
- Sprint 2: DR-021 recorded a third-party Pillow 12.3.0 WebP probe finding (`ValueError` rather than `OSError` on invalid `method=99` in `docs/evidence/phase-6-sprint-2/pillow-webp-probe.json`, reconciled in ADR-606), which is a Pillow behaviour fact rather than a TakeTurn defect; `test_no_globals_audit.py` on `src/taketurn/window/adapters/windows_types.py` is pre-existing Phase 5 technical debt (`TD-P6S2-1`).
- Sprint 3: `F-P6-01` (unresolved above) and `F-P6-02` (environment runtime budget above).

## Phase 7 findings additions

### DR-021 — Pillow 12.3.0 WebP probe raises `ValueError` rather than `OSError` on invalid `method=99`

- **Status**: resolved
- **Run ID**: n/a — documentation finding (probe evidence retained in `docs/evidence/phase-6-sprint-2/pillow-webp-probe.json`)
- **Platform**: windows 11
- **Steps**:
  1. Run the Pillow 12.3.0 animated WebP probe with an invalid `method=99` save option.
  2. Observe `ValueError` raised instead of `OSError` and record the behaviour in `docs/evidence/phase-6-sprint-2/pillow-webp-probe.json`.
- **Resolution**: Reconciled in ADR-606; `taketurn.media.encode_webp` handles Pillow's `ValueError` behaviour directly.

### F-P7-01 — Clip 10 (`scripts.clip_10_concurrency`) passes live but produces no TakeTurn RunPackage for `raw --clip 10`

- **Status**: open
- **Run ID**: `run_2e18e2fad7fb440f` (harness `RunRecord` only; no TakeTurn `RunPackage` persisted under `.taketurn/runs/`, see `docs/evidence/phase-7-sprint-1/findings-F-P7-01.md`)
- **Platform**: windows 11
- **Steps**:
  1. From `demos/2048game/taketurn-demo`, run `poetry run python -m scripts.clip_10_concurrency --platform windows` (exits `0` with `RUN_ID=run_2e18e2fad7fb440f`, `RUN_STATUS=passed`).
  2. Run `poetry run python -m scripts.build_clip_catalogue raw --clip 10 --run-id run_2e18e2fad7fb440f`.
  3. Observe exit `2` with `CATALOGUE=10 STEP=raw STATUS=error REASON=run_not_found RUN_ID=run_2e18e2fad7fb440f` because no loadable TakeTurn `RunPackage` was persisted under `.taketurn/runs/`.

### F-P7-02 — Clips 11 and 12 have no retained Phase 6 TakeTurn RunPackages on this host

- **Status**: accepted-limitation
- **Run ID**: n/a — no retained Phase 6 package on this host (see `docs/evidence/phase-7-sprint-1/findings-F-P7-01.md` and `F-P6-02`)
- **Platform**: windows 11
- **Steps**:
  1. From `demos/2048game/taketurn-demo`, run `poetry run python -m scripts.build_clip_catalogue inventory --all`.
  2. Run `poetry run python -m scripts.build_clip_catalogue raw --clip 11` and `raw --clip 12`.
  3. Observe `selected: null` (`tier-3 disclosed gap (no resolvable candidate)`) and exit `2` (`REASON=run_not_found`) because Phase 6 runs timed out at the 600 s visual runtime budget (`F-P6-02`) with `run_ids: []`.

### F-P7-03 — `taketurn runs export` CLI has no pacing option (ADR-704)

- **Status**: accepted-limitation
- **Run ID**: n/a — documentation finding (CLI argument surface in `src/taketurn/cli.py`)
- **Platform**: windows 11 — CLI surface (`src/taketurn/cli.py`)
- **Steps**:
  1. Inspect `_build_parser` in `src/taketurn/cli.py` for the `runs export` subparser arguments (`--preset`, `--labels`, `--captions`, `--stop-reason`, `--out`, `--storage-root`, `--verbose`).
  2. Confirm no `--pacing` flag is exposed on `taketurn runs export`.
  3. Use the Python API `turn.runs.export_animation(..., pacing=PacingPolicy(...))` when custom pacing is required; the missing CLI option is documented and not built per ADR-704.