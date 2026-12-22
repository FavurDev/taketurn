# Selkies S0 Discovery — `tt-wayland` Container (Stage 1)

- **Task**: Phase 8 Sprint 1 Task 11 (`registry://sprints/phase-8-sprint-1.md`)
- **Date**: 2026-12-22
- **Target Container**: `tt-wayland` (`selkies-wayland`, `labwc`, Computer Use API on `127.0.0.1:5000` inside container)
- **Overall Status**: **PROBED (partial)** — see [Not Probed / Limitations](#not-probed--limitations) (all probes executed live inside `tt-wayland` via `docker exec -u abc tt-wayland bash -lc "cd /workspace && ..."`)

## Binding Constraints

Per **OWNER DIRECTIVE 2026-12-21 REVISION 2**:

- **Section A (Honesty)**: Record only what really ran. A refused or unexecuted probe is recorded as `NOT PROBED`, never as a result.
- **Section B (Linux and Host Safety)**:
  - Run everything in `tt-wayland` ONLY as `docker exec -u abc tt-wayland bash -lc COMMAND` (login shell required).
  - Never remove, recreate, rename, or replace the containers or their volumes.
  - Never start another Selkies container.
  - Never change anything in WSL or on the Windows host outside the repository and its virtualenvs.
  - Never edit `ci/selkies/dev/compose.yaml` to bypass a policy refusal.

## Executed Probes (Process Result IDs)

| Process Result ID | Command / Probe Scope (`docker exec -u abc tt-wayland bash -lc ...`) | Exit Code | Scope |
| --- | --- | --- | --- |
| `docker-c35b72` | `cd /workspace && env` | `0` | Default login-shell environment for user `abc` (`uid=911`) |
| `docker-b2b6f7` | `cd /workspace && python3 tmp/s0_discover.py` | `0` | Runtime sockets, running processes, `labwc` `/proc/<pid>/environ`, installed CLI tools, `ss -tlnp`, HTTP `GET` probes on `127.0.0.1:5000` |
| `docker-f88569` | `cd /workspace && python3 tmp/s0_discover_2.py` | `0` | `/config/.XDG` sockets, `/tmp/pixelflux_record`, `xrandr` on `:0` vs `:1`, `xwininfo`/`xdotool` on `:0`, Computer Use API `POST` JSON probes (`screenshot`, `cursor_position`, `mouse_move`) |
| `docker-91909d` | `labwc` PID 436 fd ownership, `foot` PID 441 environ, `wlr-randr --json` on `wayland-0` vs `wayland-1` | `0` | Confirmed `labwc` holds `/config/.XDG/wayland-0.lock` (fd 20), `wlr-randr` works on `wayland-0` and fails on `wayland-1`, `foot` runs on `wayland-0` + `DISPLAY=:0` |
| `docker-41d947` | `wlr-randr --json` on `wayland-1` and `labwc.sock` `"list-windows"` probe | `0` | Confirmed `wayland-1` lacks `wlr-output-management-unstable-v1`; `labwc.sock` returned `{"error":"unknown command"}` |
| `docker-244382` | `labwc.sock` 15-command enumeration sweep | `0` | Probed 15 enumeration-style commands on `/config/.XDG/labwc.sock`; all returned `{"error":"unknown command"}` |
| `docker-b7b662` | `foot` PID 441 environ and Python/Wayland CLI package inventory | `0` | Confirmed `pywayland`, `wayland-info`, `python-xlib`, `wlrctl`, `lswt`, `swaymsg` absent |
| `docker-22a333` | `/tmp/selkies_*.sock` interposer socket inventory | `0` | Confirmed `/tmp/selkies_js0..3.sock` and `/tmp/selkies_event1000..1003.sock` exist |
| `docker-bb9682` | CU API server implementation & listening ports inspection | `0` | Confirmed CU API server is `tiny-http` (Rust) inside `selkies`; ports `3000`/`3001` also listening |
| `docker-292842` | Inspect `/lsiopy/lib/python3.14/site-packages/src/rest.py` | `0` | Extracted CU API action vocabulary (lines 605–616) and response fields (lines 88–91) |
| `docker-8bc513` | Verify `rest.py` action vocabulary and schema | `0` | Confirmed 17 CU API actions and response field names (`data`, `text`, `error`, `position`) |
| `docker-b62c23` | CU API live `cursor_position`, `mouse_move`, `key`, `screenshot` + CLI check | `0` | Exercised `mouse_move [100,200]`, `cursor_position`, `key "shift"`, `screenshot` (saved 1920x1080 PNG); confirmed `grim`/`wlrctl`/`lswt`/`swaymsg` absent |
| `docker-aaf61f` | CU API live `wait` and `zoom` probes | `0` | Exercised `wait` (`duration: 0.1` -> `{"result":"ok"}`) and `zoom` (`region: [0,0,64,64]` -> 64x64 PNG) |
| `docker-296b19` | CU API unknown action probe (`"bogus"`) | `0` | Confirmed `{"error":"Unknown action: bogus"}` |

*(Temporary probe scripts `tmp/s0_discover.py` and `tmp/s0_discover_2.py` were deleted after capture.)*

## Probed Capabilities

| Capability | Probe & Process ID | Status | Observed Result |
| --- | --- | --- | --- |
| **Display (`DISPLAY` / `WAYLAND_DISPLAY` / `XDG_RUNTIME_DIR`)** | `env`, `/proc/436/fd`, `/proc/441/environ`, `/config/.XDG`, `/tmp/.X11-unix`, `xrandr --query`, `wlr-randr --json` (`docker-c35b72`, `docker-b2b6f7`, `docker-f88569`, `docker-91909d`, `docker-41d947`, `docker-b7b662`) | **EXPOSED (`DISPLAY=:0`, `WAYLAND_DISPLAY=wayland-0`)** | Login shell inherits `DISPLAY=:1` with `WAYLAND_DISPLAY` and `XDG_RUNTIME_DIR` unset, but `DISPLAY=:1` is **not** live (`xrandr --query` returns `rc=1: Can't open display :1`). Live Xwayland socket is `/tmp/.X11-unix/X0` (`DISPLAY=:0`), where `xrandr --query` succeeds (`rc=0`, `Screen 0: current 1920 x 1080`, `WL-1 connected 1920x1080+0+0` at `59.96 Hz`). Under `XDG_RUNTIME_DIR=/config/.XDG`, sockets `wayland-0`, `wayland-1` (both created Dec 21 14:17), and `labwc.sock` exist. **The live client Wayland session is `wayland-0`**: `labwc` PID `436` holds fd `20` -> `/config/.XDG/wayland-0.lock` (`docker-91909d`); `XDG_RUNTIME_DIR=/config/.XDG WAYLAND_DISPLAY=wayland-0 wlr-randr --json` succeeds (output `WL-1`, `1920x1080`, current), whereas on `wayland-1` it fails with `"compositor doesn't support wlr-output-management-unstable-v1"` (`docker-91909d`, `docker-41d947`). `foot` PID `441` runs with `WAYLAND_DISPLAY=wayland-0`, `XDG_RUNTIME_DIR=/config/.XDG`, `DISPLAY=:0` (`docker-91909d`, `docker-b7b662`). `labwc`'s own `/proc/436/environ` says `WAYLAND_DISPLAY=wayland-1`, which is **not** the socket clients should use. |
| **Compositor (`labwc`) & Selkies Stack** | `ps -eo pid,user,comm,args`, `/proc/436/fd`, `/proc/436/environ`, `ss -tlnp` (`docker-b2b6f7`, `docker-f88569`, `docker-91909d`, `docker-bb9682`) | **RUNNING** | `labwc` (PID `436`, `/usr/bin/labwc`) is the compositor on `wayland-0` (holds fd `20` -> `/config/.XDG/wayland-0.lock`; its own `/proc/436/environ` lists `WAYLAND_DISPLAY=wayland-1`, `XDG_RUNTIME_DIR=/config/.XDG`, `DISPLAY=:1`, which is not the client socket). `selkies` (PID `295`, `/lsiopy/bin/python3 /lsiopy/bin/selkies --addr=localhost`, supervised by `s6-supervise svc-selkies` PID `45`) embeds the `tiny-http` (Rust) Computer Use API server and listens on `127.0.0.1:5000`, `[::1]:5000`, `127.0.0.1:8082`, and `[::1]:8082`; ports `3000` and `3001` are also listening (`docker-bb9682`). `PIXELFLUX_WAYLAND=true`, `PIXELFLUX_CU=5000`, `SELKIES_MANUAL_WIDTH=1920`, `SELKIES_MANUAL_HEIGHT=1080`. Configured `PIXELFLUX_RECORDING_SOCKET=/tmp/pixelflux_record` does **not** exist on disk (`recording_socket_exists: false`). |
| **labwc IPC (`/config/.XDG/labwc.sock`)** | Newline-terminated JSON IPC probes (`docker-41d947`, `docker-244382`) | **EXPOSED; NO WINDOW-LIST COMMAND FOUND** | `/config/.XDG/labwc.sock` (`srwxr-xr-x abc abc`) accepts a newline-terminated command line and returns JSON. `"list-windows"` returns `{"error":"unknown command"}` (`docker-41d947`). Fifteen additional enumeration-style commands also returned `{"error":"unknown command"}` (`docker-244382`): `windows`, `window-list`, `get-windows`, `list`, `list-clients`, `clients`, `help`, `version`, `commands`, `"window list"`, `"get tree"`, `get-workspaces`, `get-inputs`, `get-seats`, `get-outputs`. No window-list command was found. |
| **Selkies Interposer Sockets** | `/tmp/selkies_*.sock` listing (`docker-22a333`) | **EXPOSED (ON DISK)** | `/tmp/selkies_js0..3.sock` and `/tmp/selkies_event1000..1003.sock` exist on disk (`docker-22a333`). |
| **Computer Use API (`http://127.0.0.1:5000/`)** | HTTP `GET` & `POST` JSON probes, `rest.py` inspection (`docker-b2b6f7`, `docker-f88569`, `docker-bb9682`, `docker-292842`, `docker-8bc513`, `docker-b62c23`, `docker-aaf61f`, `docker-296b19`) | **EXPOSED (JSON POST, `tiny-http`)** | Served by `tiny-http` (Rust) inside `selkies` (PID `295`) on `127.0.0.1:5000` and `[::1]:5000` (`docker-bb9682`). All `GET` requests return HTTP `400` `{"error":"Invalid JSON: EOF while parsing a value at line 1 column 0"}`. `POST /` with `{}` returns HTTP `400` `{"error":"Invalid JSON: missing field \`action\` at line 1 column 2"}`. Unknown actions return HTTP `200` `{"error":"Unknown action: __probe_invalid__"}` (`docker-f88569`) / `{"error":"Unknown action: bogus"}` (`docker-296b19`). See the [Computer Use API Action Matrix](#computer-use-api-action-matrix) below for all 17 actions. |
| **Window Enumeration** | `xwininfo -root -tree`, `xdotool search --name ""` on `DISPLAY=:0`, CLI inventory (`docker-b2b6f7`, `docker-f88569`, `docker-b7b662`, `docker-b62c23`) | **EXPOSED ON XWAYLAND (`DISPLAY=:0`); NO NATIVE WAYLAND CLI** | On `DISPLAY=:0`, `xwininfo -root -tree` (`rc=0`) enumerates root `0x240` and 4 child windows (`0x200004 "wlroots wm"` plus 3 unnamed Xwayland windows); `xdotool search --name ""` (`rc=0`) returns window IDs `576`, `2097153..2097156`. Native Wayland window-enumeration tools (`wlrctl`, `lswt`, `swaymsg`, `wmctrl`) are **not installed** (`docker-b2b6f7`, `docker-b7b662`, `docker-b62c23`), and `labwc.sock` has no discovered window-list command. Protocol-level Wayland toplevel enumeration was **not performed** (see [Not Probed / Limitations](#not-probed--limitations)). |
| **Screen / Window Capture** | `POST http://127.0.0.1:5000/` (`screenshot`, `zoom`) + PNG inspection (`docker-f88569`, `docker-b62c23`, `docker-aaf61f`) | **EXPOSED (CU API PNG 1920x1080 & `zoom`)** | `POST {"action":"screenshot"}` returns HTTP `200` `application/json` with `{"data":"<base64>"}` (`b64_len=60572`, decoded `45427` bytes). Decoded bytes begin with valid PNG signature `89504e470d0a1a0a` and IHDR dimensions **1920x1080**; saved to `docs/evidence/stage-1/selkies-s0/screenshot-1920x1080.png` (`docker-b62c23`), which shows the `foot` terminal on the desktop. `POST {"action":"zoom","region":[0,0,64,64]}` returns a 64x64 PNG (`docker-aaf61f`). Standalone capture CLIs (`grim`, `slurp`, `wf-recorder`, `scrot`, `import`) are **not installed** (`docker-b2b6f7`, `docker-b62c23`); `ffmpeg` (`/usr/bin/ffmpeg`) is installed. |
| **Input Injection** | `POST http://127.0.0.1:5000/` (`cursor_position`, `mouse_move`, `key`, `wait`) + CLI inventory (`docker-b2b6f7`, `docker-f88569`, `docker-b62c23`, `docker-aaf61f`) | **EXPOSED (CU API + `wtype`/`xdotool`)** | Exercised CU API actions: `cursor_position` -> `{"text":"X=100,Y=200"}`; `mouse_move` `[100,200]` -> `{"result":"ok"}` followed by `cursor_position` `X=100,Y=200`; `key` `"shift"` -> `{"result":"ok"}` (`docker-b62c23`); `wait` duration `0.1` -> `{"result":"ok"}` (`docker-aaf61f`). Remaining CU API input actions (`type`, `left_click`, `right_click`, `double_click`, `middle_click`, `triple_click`, `left_click_drag`, `left_mouse_down`, `left_mouse_up`, `scroll`, `hold_key`) were not exercised (see [Computer Use API Action Matrix](#computer-use-api-action-matrix)). Installed CLI input tools: `wtype` (`/usr/bin/wtype`) for Wayland keyboard injection, `xdotool` (`/usr/bin/xdotool`) for Xwayland (`DISPLAY=:0`), and `wl-copy` (`/usr/bin/wl-copy`). `ydotool` and `dotool` are **not installed**. |

## Computer Use API Action Matrix

Action vocabulary extracted from `/lsiopy/lib/python3.14/site-packages/src/rest.py` lines `605–616` (`docker-292842`, `docker-8bc513`). Response fields defined in `rest.py` lines `88–91`: `data` (base64 PNG), `text`, `error`, `position`.

| Action | Status | Observed Result / Response Shape | Process ID |
| --- | --- | --- | --- |
| `screenshot` | **EXERCISED** | HTTP `200` `{"data":"<base64>"}` -> decoded `45427` bytes, `1920x1080` PNG (shows `foot` terminal on desktop), saved to `docs/evidence/stage-1/selkies-s0/screenshot-1920x1080.png` | `docker-f88569`, `docker-b62c23` |
| `zoom` | **EXERCISED** | Region `[0,0,64,64]` -> `64x64` PNG | `docker-aaf61f` |
| `cursor_position` | **EXERCISED** | HTTP `200` `{"text":"X=100,Y=200"}` | `docker-f88569`, `docker-b62c23` |
| `mouse_move` | **EXERCISED** | `[100,200]` -> HTTP `200` `{"result":"ok"}`; subsequent `cursor_position` returned `X=100,Y=200` | `docker-f88569`, `docker-b62c23` |
| `key` | **EXERCISED** | `"shift"` -> HTTP `200` `{"result":"ok"}` | `docker-b62c23` |
| `wait` | **EXERCISED** | Duration `0.1` -> HTTP `200` `{"result":"ok"}` | `docker-aaf61f` |
| `type` | **NOT PROBED** | Not exercised in S0 | — |
| `left_click` | **NOT PROBED** | Not exercised in S0 | — |
| `right_click` | **NOT PROBED** | Not exercised in S0 | — |
| `double_click` | **NOT PROBED** | Not exercised in S0 | — |
| `middle_click` | **NOT PROBED** | Not exercised in S0 | — |
| `triple_click` | **NOT PROBED** | Not exercised in S0 | — |
| `left_click_drag` | **NOT PROBED** | Not exercised in S0 | — |
| `left_mouse_down` | **NOT PROBED** | Not exercised in S0 | — |
| `left_mouse_up` | **NOT PROBED** | Not exercised in S0 | — |
| `scroll` | **NOT PROBED** | Not exercised in S0 | — |
| `hold_key` | **NOT PROBED** | Not exercised in S0 | — |
| *(unknown action)* | **EXERCISED** | `"bogus"` -> HTTP `200` `{"error":"Unknown action: bogus"}`; `"__probe_invalid__"` -> `{"error":"Unknown action: __probe_invalid__"}` | `docker-296b19`, `docker-f88569` |

## Not Probed / Limitations

1. **Protocol-level Wayland toplevel enumeration (`NOT PROBED`)**: `pywayland`, `wayland-info`, and `python-xlib` are absent; `wlrctl`, `lswt`, and `swaymsg` are also absent (`docker-b7b662`, `docker-b62c23`). Direct Wayland protocol enumeration of toplevels was not performed.
2. **Standalone Wayland capture CLI (`grim`)**: `grim` is absent (`docker-b62c23`); capture relies on the Computer Use API (`screenshot` / `zoom`).
3. **`xdotool`-vs-CU-API cursor coordinate identity (`NOT PROBED`)**: `xdotool getmouselocation` was not run to cross-check Xwayland cursor coordinates against CU API `cursor_position`.
4. **Unexercised Computer Use API actions (`NOT PROBED`)**: `type`, `left_click`, `right_click`, `double_click`, `middle_click`, `triple_click`, `left_click_drag`, `left_mouse_down`, `left_mouse_up`, `scroll`, and `hold_key` were identified in `rest.py` but not exercised live in S0.
5. **Recording socket absent**: `/tmp/pixelflux_record` does not exist on disk (`docker-f88569`), consistent with Directive Section D1 (recording tap moves to 1.1 and raises a typed capability error).

## Key Findings for Stage 2 (Selkies S1 Implementation)

1. **Target `http://127.0.0.1:5000/` (`tiny-http` inside `selkies`) with `POST` JSON `{"action": ...}`** using the 17-action vocabulary from `rest.py` (`screenshot`, `zoom`, `cursor_position`, `mouse_move`, `key`, `wait`, `type`, `left_click`, `right_click`, `double_click`, `middle_click`, `triple_click`, `left_click_drag`, `left_mouse_down`, `left_mouse_up`, `scroll`, `hold_key`).
2. **Do not rely on the login shell's default `DISPLAY=:1` or `labwc`'s `/proc/436/environ` (`WAYLAND_DISPLAY=wayland-1`)**: in `tt-wayland`, Xwayland listens on `DISPLAY=:0` (`/tmp/.X11-unix/X0`), and Wayland clients must use `XDG_RUNTIME_DIR=/config/.XDG` and `WAYLAND_DISPLAY=wayland-0` (owned by `labwc` PID 436 via `/config/.XDG/wayland-0.lock`; verified with `wlr-randr --json` and `foot` PID 441).
3. **Toolchain in `tt-wayland`**: `python3` (`/lsiopy/bin/python3`), `uv` (`/config/.local/bin/uv`), `poetry` (`/config/.local/bin/poetry`), `curl` (`/usr/bin/curl`), and `ffmpeg` (`/usr/bin/ffmpeg`) are all available on `PATH` for user `abc`.
4. **Recording socket absent**: `/tmp/pixelflux_record` is not present (consistent with Directive Section D1: recording tap moves to 1.1 and raises a typed capability error).
