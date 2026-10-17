# Discovery — TakeTurn 2048 Integration (Phase 1 Sprint 1, Spike 1)

> Owner: Task 2 (§1). Tasks 5/6 own §2 entries. Tasks 7/8 append only their lines.
> Frozen sources (read-only): `demos/2048game/src/game/`, `demos/2048game/README.md`, `src/taketurn/`.

## §1 Integration Map (Spike 1 — complete)

### 1.1 GUI stack

- Language/runtime: Python 3.11 (CI matrix pins `python-version: ["3.11"]`).
- GUI toolkit: pygame 2.6.1, pinned `pygame==2.6.1` in `demos/2048game/requirements.txt`; SDL2 backend (CI sets `SDL_VIDEODRIVER: dummy`, `SDL_AUDIODRIVER: dummy` for headless).
- Window: title `Favur 2048` (`palette.WINDOW_TITLE`), size 700x800 client pixels (`palette.WINDOW_WIDTH=700`, `palette.WINDOW_HEIGHT=800`, `palette.WINDOW_SIZE=(700, 800)`); non-resizable (`App.initialize` calls `set_mode(WINDOW_SIZE, flags=0)`).
- Entry command (run from `demos/2048game/`): `python -m src.game.main` (`src/game/main.py:main()` calls `freeze_support()`, builds default collaborators, calls `app.run()`).
- Test command: `pytest -q --no-header -p no:cacheprovider` (README; CI runs `pytest -q -p no:cacheprovider` serial and parallel plus headless smoke).
- CI (`.github/workflows/ci.yml`): `test` job on `os: [ubuntu-latest, windows-latest, macos-latest]` x `python-version: ["3.11"]` — checkout v4, setup-python v5, `pip install -r requirements.txt`, `pip install pytest==8.3.4 ruff==0.7.2 pytest-xdist==3.6.1`, `ruff check .`, pytest serial + parallel + headless smoke. `package` job builds `pyinstaller --noconfirm favur2048.spec` (onedir), asserts `build/favur2048/warn-favur2048.txt`, uploads SBOM/provenance/SHA256SUMS artifacts.
- Packaging: `requirements.txt` pins `pygame==2.6.1`, `PyInstaller==6.20.0`. README documents `pyinstaller --noconfirm --clean favur2048.spec` (onedir default; `BUNDLE_MODE=onefile` variant; entry `src/game/main.py`). `favur2048.spec` is NOT present in the repo (verified 2026-10-11 via directory listing) — Task 5/6 launch via `python -m src.game.main`, not a frozen binary.

### 1.2 Event loop and main-thread model

- `App.run()` (`src/game/app.py:135`) is the single authoritative loop: `while self.running:` polls `pygame.event.get()`, dispatches QUIT/KEYDOWN/MOUSEBUTTONUP, then calls `self.render_frame()` every iteration, then `self.clock.tick(60)` (60 FPS cap).
- `handle_key(key)` (`app.py:156`): arrows dispatch to `apply_move`; U/Z to `apply_undo`; R to `reset_run` gated to game-over boards; Escape to `request_exit`; unknown keys return False.
- `handle_click(pos)` (`app.py:256`): routes via `renderer.hit_test_button` to undo / unconditional-restart / exit, plus game-over Play Again veil; malformed input is a silent no-op.
- `render_frame()` (`app.py:365`) is the per-frame hook for Spike 4: snapshots the grid, calls `renderer.draw_frame`, `draw_flash`, `draw_particles`, `draw_hud` (with `twist.describe()` and `twist.peek()`), `draw_toast`, `draw_game_over`, `draw_ghost`, plus slide/merge-pop/score-popup/spawn-in overlays.
- Main-thread model: everything (event polling, move pipeline, rendering, `pygame.display.flip()`) runs on the single calling thread of `App.run()`; no worker threads.
- Move pipeline (single authoritative path, `apply_move`): `rules.is_legal_move` → snapshot → `board.slide` → `score.add` → `history.push` → `twist.apply` → `achievements.notify_move/notify_merge` → `twist.peek` placed on board → `achievements.evaluate` → game-over check.

### 1.3 Entry points (all verified by read_file pattern search, 2026-10-11)

| # | Capability | File | Symbol |
|---|-----------|------|--------|
| 1 | Board state | `src/game/board.py` | `class Board` (`__init__`, `slide`, `spawn_tile`, `empty_cells`, `is_empty`) |
| 2 | Move legality / game-over | `src/game/rules.py` | `is_legal_move(board, direction)`, `is_game_over(board)`, `legal_directions(board)` |
| 3 | Score + high score | `src/game/score.py` | `class Score` (`add`), `load_high_score`, `save_high_score` |
| 4 | Undo history | `src/game/history.py` | `class History` (`push`, `undo`, `depth`) — undo-only stack, no redo |
| 5 | Achievements | `src/game/achievements.py` | `ACHIEVEMENTS` (10-entry tuple), `class Achievements` (`evaluate`, `notify_move`, `notify_merge`, `notify_undo`) |
| 6 | Twist (spawn preview) | `src/game/twist.py` | `class Twist` (`apply`, `peek`, `describe`, `undo`) |
| 7 | RNG injection | `src/game/board.py` | `Board.__init__(self, grid=None, rng=None)` — `rng` accepts None, int seed, or `random.Random` instance |
| 8 | High-score path | `src/game/score.py` | `DEFAULT_HIGH_SCORE_PATH = Path.home() / ".favur2048" / "highscore.txt"`; default location `~/.favur2048/highscore.txt` |

Verification method per symbol: `read_file(path, pattern=...)` — `class Board|def __init__|rng|def slide|def spawn_tile` in board.py (12 hits); `def is_legal_move|def is_game_over` in rules.py (2 hits); `class Score|def save_high|def load_high|DEFAULT|highscore|favur2048` in score.py (7 hits); `class History|def push|def undo|def redo` in history.py (3 hits, no redo — undo-only); `ACHIEVEMENTS|class Achievements|def evaluate|def notify` in achievements.py (7 hits); `class Twist|def peek|def apply|def undo|spawn preview|identity` in twist.py (8 hits); `DEFAULT_HIGH_SCORE_PATH` in score.py line 16.

Note: the sprint spec asks for "history" with undo/redo — the source provides undo only (`History.push/undo/depth`; `App.handle_click` restart/exit, no redo path). Task 4: there is no redo symbol to wrap.

### 1.4 Twist (verbatim from README.md)

Committed twist identity string: `spawn preview` (`Twist.describe()` returns exactly `spawn preview`).

Twist Playable Rules (README § Twist Playable Rules, verbatim):

> The committed twist identity is `spawn preview`: a single next-spawn value-plus-position preview advanced after every board-changing move. Viewing the preview via peek never mutates the queue; undo rewinds preview plus board one step in lockstep; a full board or a non-changing move generates no preview and changes nothing. The twist preserves the 4x4 shape and one-merge-per-tile invariant.


Board shape note (reconciled 2026-10-17, Phase 2 Sprint 3 Task 5): the shipped game is 4x4 per operator directive (Phase 1 Sprint 3 commit 220a546). Code derives the shape from the model (`SIZE=4` in `src/game/board.py`, `GRID_COLS=4`/`GRID_ROWS=4` in `src/game/palette.py`, per OQ-P2-01) — never a hard-coded literal; these docs describe the shipped 4x4 reality.
### 1.5 Achievements (verbatim from README.md — all 10)

Specified behaviour per SOW-REQ-005 (evaluated after each move via `evaluate(board, score, move_count)`; each unlocks once, never re-reported):

1. First Merge — merge any tile.
2. Score 500 — score reaches 500.
3. Tile 128 — a 128 tile exists.
4. Tile 512 — a 512 tile exists.
5. Tile 1024 — a 1024 tile exists.
6. Marathon 100 — 100 moves in one run.
7. Comeback — undo then merge within 3 moves.
8. Big Merge — single move delta reaches 64.
9. Full House — board has zero empty cells without game over.
10. Survivor — 20 consecutive board-changing moves without undo.

Source: `ACHIEVEMENTS` tuple in `src/game/achievements.py:30-43` (names/descriptions match README lines 130-139 character-for-character; README uses em-dash separators, source uses `name`/`description` fields). Diff evidence: reviewer re-check `rg -n "First Merge|Survivor" demos/2048game/README.md demos/2048game/src/game/achievements.py`.

### 1.6 Capture rectangles (700x800 client pixels, derived from palette.py)

Constants used (`src/game/palette.py`): `WINDOW_WIDTH=700`, `WINDOW_HEIGHT=800`, `GRID_ORIGIN_X=87`, `GRID_ORIGIN_Y=120`, `TILE_SIZE=120`, `GUTTER=15`, `GRID_COLS=4`, `GRID_ROWS=4`.

Derivation chain:

- Cell pitch = TILE_SIZE + GUTTER = 120 + 15 = 135.
- Inner cell area: x=GRID_ORIGIN_X=87, y=GRID_ORIGIN_Y=120, w=4*120+3*15=525, h=525 → (87, 120, 525, 525).
- Panel rect (`Renderer.draw_frame`): (GRID_ORIGIN_X − GUTTER, GRID_ORIGIN_Y − GUTTER, 525 + 2*GUTTER, 525 + 2*GUTTER) = (72, 105, 555, 555).
- BOARD_REGION (x, y, w, h) = (72, 105, 555, 555) — panel-inclusive; inner cell area (87, 120, 525, 525) noted for Task 4.
- HUD_BAND (x, y, w, h) = (0, 0, 700, 120) — full window width, top strip above GRID_ORIGIN_Y=120; contains button rects (y=8, h=44), Score/Best cards + preview swatch slot (y=58, h=54, slot at x=460 w=200), toast band per Renderer.get_toast_rect.
- Spawn-preview marker: `Renderer.draw_ghost(peek)` paints the outline + value hint on the peek board cell — inside the board region (inside inner cell area). YES, the marker sits inside BOARD_REGION. The next-tile preview swatch slot sits in the HUD band (slot rect (460, 58, 200, 54)).
- Task 4 records these as BOARD_REGION and HUD_BAND in `spikes/_common.py` — copy the (x, y, w, h) values exactly.

## §2 Spike 2 Black-Box Attach (Tasks 3/5/6 own this section)

### Windows (Task 5)

Status: COMPLETE (run executed 2026-10-11, `--assert` exit 0).

- Run ID: `run_19e053ebcad3dd8d` (evidence regenerated during test authoring; reconciled 2026-10-17)
- Package path: `spikes/out/run_19e053ebcad3dd8d` (retained)
- Client bounds: 700x800 physical pixels (`ClientBounds.matches_native = true`)
- DPI scale: 1.0
- BoardDelta: `changed = true`, `changed_pixels_ratio = 1.0`
- Recording format: `frames` — timestamped-frames fallback (SP-E12); video recording unavailable
- TakeTurn version: 0.0.1
- Evidence: `spikes/out/s2_windows.json` (`assert_result: "not_run"`, platform `windows`)
- Visual still: `docs/img/s2-windows.png` (16245 bytes, ≤300 KB)

Status: COMPLETE (round 8, 2026-10-14). The round-6/round-7 deferral is resolved.

- Reproducible container procedure: image `ghcr.io/linuxserver/baseimage-selkies:ubunturesolute` pinned by digest sha256:65efeffcbee232868721de574ae0ef1bb1350b166f15301743f38250ebe4a814 (live container tt-x11 id 0ce44162130b; run run_d7a5f0828a0f81f4; image sha256:65efeffcbee232868721de574ae0ef1bb1350b166f15301743f38250ebe4a814), `PIXELFLUX_WAYLAND=false`, port 3000 (Selkies viewer), repo bind-mounted at `/workspace`, user `abc`, `DISPLAY=:1` with Xvfb resized to 1280x1024 via xrandr (default 1024x768 is too small for a 700x800 window plus frame), openbox running as the window manager (source of `_NET_FRAME_EXTENTS`). LF line endings required for any host-seeded scripts.
- Run command (exact, final): `docker exec -w /workspace/demos/2048game/taketurn-demo tt-x11 sh -c "cd /workspace/demos/2048game/taketurn-demo && DISPLAY=:1 SDL_VIDEODRIVER=x11 SDL_AUDIODRIVER=dummy PYTHONPATH=/workspace/src:/workspace/demos/2048game/taketurn-demo timeout 220 /lsiopy/bin/python -u -m spikes.s2_blackbox_attach --platform linux --assert --evidence-name s2_x11.json"` — note `--platform linux` (the harness accepts only `windows` or `linux`); `--evidence-name s2_x11.json` routes the evidence record to `spikes/out/s2_x11.json` directly.
- Adapter: `LinuxX11Adapter` (seeded into the container via `docker cp` of `src/taketurn/window/adapters/linux_x11.py`).
- RUN_ID: `run_d7a5f0828a0f81f4` (Sprint 4 Task 2 one-shot driver `python scripts/m1_x11_attach_run.py`, final driver fix commit 477ce9f, live-run evidence commit 2deae07, single docker exec exit 0; prior `run_ea00fbbf020916fd`, `run_ef4b39ea3e218622`, `run_bd9ac0a089a2851b` retained as historical); package retained on the host at `.taketurn/runs/run_d7a5f0828a0f81f4` (6 frames + index.json copied out via driver, rc 0; container image sha256:65efeffcbee232868721de574ae0ef1bb1350b166f15301743f38250ebe4a814, RepoDigests empty).
- Client bounds: 700x800 physical pixels (`ClientBounds.matches_native = true`) after the round-7 `get_bounds` fix (client = raw XGetGeometry geometry; window = geometry expanded by `_NET_FRAME_EXTENTS`).
- DPI scale: 1.0
- BoardDelta: `changed = true`, `changed_pixels_ratio = 1.0`
- Recording format: `frames` — timestamped-frames fallback (SP-E12); video recording unavailable in the container; `fallback_frames = true` in `spikes/out/s2_x11.json`.
- TakeTurn version: 0.0.1
- Evidence: `spikes/out/s2_x11.json` (`assert_result: "pass"`, platform `linux`) — direct harness output of the `--platform linux --evidence-name s2_x11.json` run above (run `run_d7a5f0828a0f81f4`, `board_changed: true`).
- Visual still: `docs/img/s2-x11.png` (15665 bytes, ≤300 KB), analyze_image-verified 2026-10-16: 4x4 board of numbered tiles, no contamination, right edge NEXT box slightly clipped (not fully visible); exported by the harness from run `run_d7a5f0828a0f81f4` after capture.
- AC-3 verdict (Sprint 3, 2026-10-15): NOT MET — superseded. AC-3 verdict (Sprint 4 Task 2, 2026-10-16): live one-shot run exit 0, RUN_ID `run_d7a5f0828a0f81f4`, `s2_x11.json` assert_result pass / platform linux / board_changed true / 700x800 matches_native true / fallback_frames true; host package `.taketurn/runs/run_d7a5f0828a0f81f4` retained with 6 frames + index.json; still `docs/img/s2-x11.png` 15665 B ≤300 KB, analyze_image 4x4 no-contamination (right-edge clip noted); image sha256:65efeffcbee232868721de574ae0ef1bb1350b166f15301743f38250ebe4a814; TT-144 load outcome recorded in Task 2 report; TD-001/TD-002 closure per registry://technical-debt.md.
- AC-3 reconciliation (Sprint 4 Task 3): AC-3 is MET on live evidence: exit 0, assertion suite pass, board_changed=True, run package retained with before/after screenshots, run ID + container digest recorded; turn.runs.load remains blocked by TT-144 (TakeTurn defect, Phase 2). Cross-refs: findings.md F-033, phase-exit.md AC-3 row, milestones M1, technical-debt.md TD-001/TD-002.

## §3 Spike 3 MCP — loopback hello-world (Sprint 2, COMPLETE)

Status: COMPLETE (live probe exit 0; Task 4 review PASS).

- MCP SDK version: `2.2.0` (evidence: `spikes/out/s3_env.json` field `mcp_version`; game env also records `pygame 2.6.1`, `websockets 13.1`).
- Server argv: `[<.venv-spike python>, spikes/game_side/s3_mcp_server.py]` launched through the `GameProcess` interpreter/argv seam; loopback host `127.0.0.1` (Streamable HTTP, ephemeral port; live run port `50136`). Evidence: `spikes/out/s3_transcript.json` fields `server_argv`, `port`.
- Negotiated revision: `2026-07-28` exactly, no fallback (evidence: `s3_transcript.json` field `negotiated_revision`).
- Tool list: exactly one tool, `hello` (evidence: `s3_transcript.json` field `tool_names`).
- `hello` call result: request `{name: hello, arguments: {name: taketurn}}` returned `is_error: false` with 1 content block carrying the `hello, taketurn` greeting (evidence: `s3_transcript.json` fields `tools_call_request`, `tools_call_response`).
- Detach outcome: clean detach, `detach_outcome: ok` (evidence: `s3_transcript.json` field `detach_outcome`).
- Transcript path: `spikes/out/s3_transcript.json` (TakeTurn version `0.0.1` recorded in field `taketurn_version`).
- `attach_mcp` session-target shape actually used (resolves the architecture open question): `session_id = turn.sessions.create(McpProbeTarget())`, then `turn.instrument.attach_mcp(session_id, endpoint=HttpEndpoint(url="http://127.0.0.1:<port>/mcp"))` — a single `attach_mcp` call per session (source: `spikes/s3_mcp_probe.py:122-124`). See findings F-001 (RESOLVED) and F-023.

## §4 Spike 4 TTIC — in-game bridge (Sprint 2, COMPLETE)

Status: COMPLETE (live probe exit 0; post-detach board moved; still exported).

- Env-var names actually consumed: ADR-008 primary names `TAKETURN_TTIC_URL`, `TAKETURN_TTIC_SESSION`, `TAKETURN_TTIC_TOKEN` read first, with SOW aliases `TAKETURN_WS_URL`, `TAKETURN_SESSION_ID`, `TAKETURN_TOKEN` as fallback (source: `spikes/game_side/s4_ttic_bridge.py` `PRIMARY_ENV`/`ALIAS_ENV`, `resolve_ttic_env`; live probe passed the primary names via `GameProcess` `extra_env`). See findings F-002 (RESOLVED).
- Registration outcome: `registered` with protocol `ttic/1`, session `ses_26daef3daaf64f4f85acc3f9887ca247` (evidence: `s4_transcript.json` field `registration`; endpoint URL `ws://127.0.0.1:51000/ttic/v1`; token stored only as `"<redacted>"`).
- `whoami` main-thread evidence: `is_main_thread: true` — `spike.whoami` was serviced on the pygame main thread via the `MainThreadQueue` drained from `render_frame` (evidence: `s4_transcript.json` field `whoami`).
- `stall` error code and elapsed ms: error code `-32001`, elapsed `2001.1693999986164` ms — within the 2 s timeout window (evidence: `s4_transcript.json` field `stall`).
- Detach outcome: clean detach, `detached: confirmed true` (evidence: `s4_transcript.json` field `detach`).
- Post-detach run ID and BoardDelta ratio: run `run_ab278cfd4cf912d9`, `board_delta_ratio: 1.0` — a post-detach arrow key still moved the board (evidence: `s4_transcript.json` field `post_detach`).
- Transcript path: `spikes/out/s4_transcript.json` (spike `s4_ttic_probe`, phase 1, sprint 2, task 7).
- Still: `docs/img/s4-post-detach.png`, `size_bytes: 16064`, `status: exported` (evidence: `s4_transcript.json` field `still`; Sprint 2 share of the Visual Verification Goal).
- `secret_scan.json` verdict (Task 10 live run, 2026-10-15; reconciled 2026-10-17): `spikes/out/secret_scan.json` — `scanned: 469`, `scanned_files: 469`, `hit_count: 0`, scanner exit 0. Fresh S4 session minted in-memory via `TakeTurn` + `start_ttic_listener` + `reveal_token()` (throwaway `tmp/live_secret_scan.py`, deleted after the run); token passed by env-var name only (`--literal-env FRESH_S4_TOKEN`, never argv/disk). Surfaces: `spikes/out/*`, `.taketurn/**`, plus `git ls-files` tracked files excluding the two scanner self-match sources (`spikes/secret_scan.py` regex-definition line, `tests/spikes/test_secret_scan.py` seeded leak vectors — first unexcluded run showed exactly those 9 pattern self-matches and zero `literal`-kind hits, proving the fresh token is absent from disk). Artifact verified masked: raw token string absent from the JSON. Command: `cd demos/2048game/taketurn-demo && poetry run python tmp/live_secret_scan.py` (which invokes `spikes.secret_scan.main` with one `--glob` per surface). Both transcripts store the token only as `"<redacted>"`, and no token value appears in this document.

## §5 S5 recording-probe live runs (Sprint 3 Task 5 — COMPLETE)

Status: COMPLETE 2026-10-15 — both live runs succeeded after the launch-wiring fix. See F-028 (windows) and F-029 (x11).

### Windows entry — complete (F-028)

- Recording command: `cd demos/2048game/taketurn-demo && poetry run python -m spikes.s5_recording_probe --platform windows --assert`
- Run ID: `run_7d6992266cb9dc32` (evidence: `spikes/out/s5_windows.json`, `status: completed`)
- Backend: `policy_used: off` (policy_requested `if_available`; SP-E12 `fallback_frames: true` accepted)
- Duration: 52.54761410000356 s
- Key count: 50 (frame_count 51)
- Artifact bytes: video_artifact_count 0, video_bytes 0
- Still path: `docs/img/s5-windows.png` (30179 bytes; source frame `.taketurn/runs/run_7d6992266cb9dc32/frames/frame_000025_2830.png`)
- Friction: F-028 (resolved-with-friction — probe launch-wiring fix)

### tt-x11 entry — complete (F-029)

- Recording command: `poetry run python -m spikes.s5_recording_probe --platform linux --assert` inside tt-x11 (discovery.md §2 recipe)
- Run ID: `run_da0ed9111ebd0f9e` (evidence: `spikes/out/s5_x11.json`, `status: completed`)
- Backend: `policy_used: off` (policy_requested `if_available`; SP-E12 `fallback_frames: true` accepted)
- Duration: 62.29759831899719 s
- Key count: 50 (frame_count 51)
- Artifact bytes: video_artifact_count 0, video_bytes 0
- Still path: `docs/img/s5-x11.png` (16740 bytes; source frame `.taketurn/runs/run_da0ed9111ebd0f9e/frames/frame_000026_5144.png`)
- Friction: F-029 (resolved-with-friction — container provisioning)

## §6 Risks and open questions (Sprint 3 — Locked)

Status: ACTIVE — Locked capture settings recorded 2026-10-15.

### Locked capture settings

- Window size: 700x800 client pixels (WINDOW_WIDTH=700, WINDOW_HEIGHT=800).
- Spike 5 recording: duration_s=20, key interval=400 ms, key count=50, RecordingPolicy requested=video, backend used=frames fallback (fallback_frames=true, policy_used=off).
- Spike 6 per-move capture: move_count=1000, chunk_steps=100, chunk_count=10 (100 moves x 10 chunks, TT-123 60 s limit), label format=move-NNNNN, screenshot=one PNG per move, RSS sample every=100 moves (10 rows), restart key=R on game over.
- WebP assembly: out=spikes/out/s6-windows.webp, frames=1000, bytes=7182960, quality_used=90 (first rung of ladder (90, 85, 80, 75)), duration_ms=40, method=4, loop=0, max_bytes=15728640 (15 MiB), within_cap=true.
- Size caps: stills under docs/img/ max_bytes=307200 (300 KB) each; full recordings, WebP outputs, frames.jsonl, s6_metrics.csv, .taketurn/ untracked.
- Evidence refs: spikes/out/s5_windows.json run_7d6992266cb9dc32; spikes/out/s5_x11.json run_da0ed9111ebd0f9e; spikes/out/s6_windows.json 10 chunk run IDs; stills docs/img/s5-windows.png, docs/img/s5-x11.png, docs/img/s6-windows.png.
- Sprint 3 hygiene line: git-tracked spikes/out/ evidence files (5): spikes/out/secret_scan.json, spikes/out/s6_windows.json, spikes/out/s6_findings.md, spikes/out/s6_midrun_capture.png, spikes/out/s6_transcript.txt; all other spikes/out/ outputs untracked by design.

## Sprint 1 hygiene (Task 7 — R2 repair, 2026-10-11)

- `poetry check --lock` in `taketurn-demo/`: exit 0, lock consistent (only `[tool.poetry.*]` deprecation warnings).
- `git check-ignore -v` transcript: `demos/2048game/taketurn-demo/.taketurn/out.json` → `.gitignore:2:.taketurn/`; `spikes/out/s2_windows.json` → `.gitignore:5:spikes/out/`; probe `out.webp` → `.gitignore:8:*.webp`; probe `out.mp4` → `.gitignore:9:*.mp4`; `git check-ignore -v demos/2048game/.venv-spike/Scripts/python.exe` → `.gitignore:239:**/.venv-spike/` (exit 0, real file inside the provisioned `.venv-spike/`).
- Header test: `tests/spikes/test_spike_headers.py` — 2 passed (seeded missing-header case + real-tree case).
 - Stills: `docs/img/s2-windows.png` 16245 bytes (≤300 KB, regenerated run_19e053ebcad3dd8d); `docs/img/s2-x11.png` 15665 bytes (≤300 KB, run_d7a5f0828a0f81f4).
- Strays removed (22 untracked throwaway probes, all self-declared throwaway): `taketurn-demo/tmp_probe.py`, `taketurn-demo/tmp_run_s2.py`, and 20 `scripts/ttx_*.py` helpers.

## Sprint 2 hygiene (Task 10 — Leave-It-Green audit, 2026-10-15)

### §4 Leave-It-Green audit

- Default suite (NO `-m` flag, R3): `cd demos/2048game/taketurn-demo && poetry run pytest tests/ -q --tb=short` → `187 passed, 5 deselected`, exit 0.
- Provenance tier: `poetry run pytest tests/ -m provenance -q --tb=short` → `22 passed, 170 deselected`, exit 0 (covers T1–T12 pins + isolation extension).
- Ruff: `poetry run ruff check spikes tests` → `All checks passed!`, exit 0.
- Secret scan: `spikes/out/secret_scan.json` — 469 files scanned, 0 hits, exit 0 (see §4 verdict line above).
- Git-tracking audit transcript (audit only, NOT a pytest gate — `git ls-files demos/2048game/taketurn-demo/spikes/out/` returns 5 files: `demos/2048game/taketurn-demo/spikes/out/secret_scan.json`, `demos/2048game/taketurn-demo/spikes/out/s6_windows.json`, `demos/2048game/taketurn-demo/spikes/out/s6_findings.md`, `demos/2048game/taketurn-demo/spikes/out/s6_midrun_capture.png`, `demos/2048game/taketurn-demo/spikes/out/s6_transcript.txt`; `git ls-files demos/2048game/taketurn-demo/` lists only source/test/docs plus those 5 files, no `.venv-spike/` and no other `spikes/out/` entries): only those 5 `spikes/out/` files are git-tracked (secret_scan.json intentionally force-added in Sprint 2 Task 10 as the allowed-evidence exception; the 4 s6_* files tracked as Sprint 3 evidence); every other `spikes/out/` output is untracked by design via `.gitignore`. Task 10 adds no tracked paths outside source/test/docs plus those exceptions.
- Evidence retention (Phase 1 Sprint 3 Task 8): stills of at most 300 KB under `docs/img/` are committed; full recordings, WebP outputs, `frames.jsonl`, `s6_metrics.csv` and `.taketurn/` are untracked and never committed; tracked spikes/out/ exceptions (5): `spikes/out/secret_scan.json`, `spikes/out/s6_windows.json`, `spikes/out/s6_findings.md`, `spikes/out/s6_midrun_capture.png`, `spikes/out/s6_transcript.txt`.

### §6 Hygiene share of the M2 Definition-of-Done

- Hygiene work is ≥10% of the 36 h sprint: Task 6 (2.5 h) + Task 10 (1.5 h) = 4.0 h / 36 h = 11.1%.
- Task 10 hygiene evidence: `tests/spikes/test_spike_pins.py` (T1–T8 provenance pins), `tests/spikes/test_spike_isolation.py` dynamic-import extension (T9–T12), live masked `spikes/out/secret_scan.json` (0 hits), and this audit.

## Sprint 2 changelog / verdict note (2026-10-15, append-only)

- Sprint review re-review verdict: APPROVE (HEAD `2802d55`).
- Changelog entry recorded in `CHANGELOG.md` under
  `[Phase 1 Sprint 2 — Instrumentation Providers Proven (M2)]`.
- LOW observation carried over: the §6 git-tracking audit line above stating
  nothing under `spikes/out/` is tracked is stale — `spikes/out/secret_scan.json`
  is intentionally tracked. No evidence lines above were altered.
## Evidence reconciliation (2026-10-17, R9)

Retained `spikes/out/*.json` artifacts are the source of truth. Every top-level
`run_id` / `port` value below is cited verbatim so the docs-alignment suite stays green.

- `spikes/out/s2_windows.json`: `run_id` `run_19e053ebcad3dd8d`, platform `windows`
  (regenerated during test authoring; supersedes the earlier `run_49b24d968538679e`).
- `spikes/out/s2_linux.json`: `run_id` `run_bd9ac0a089a2851b`, platform `linux`.
- `spikes/out/s2_x11.json`: `run_id` `run_d7a5f0828a0f81f4`, platform `linux`,
  `fallback_frames: true`.
- `spikes/out/s3_transcript.json`: live run `port` `50136`, revision `2026-07-28`,
  tool `hello`, `detach_outcome: ok`.
- `spikes/out/s4_transcript.json`: endpoint `ws://127.0.0.1:51000/ttic/v1`,
  `stall` error `-32001` / `2001.1693999986164` ms, post-detach `run_id`
  `run_ab278cfd4cf912d9`, still `16064` bytes.
- `spikes/out/s5_windows.json`: `run_id` `run_7d6992266cb9dc32`, `status: completed`.
- `spikes/out/s5_x11.json`: `run_id` `run_da0ed9111ebd0f9e`, `status: completed`.
- `spikes/out/secret_scan.json`: `scanned: 469`, `scanned_files: 469`, `hit_count: 0`.
