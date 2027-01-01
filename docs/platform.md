# Platform support

Honest support matrix for TakeTurn `1.0.1`. A verdict is `Verified` only with
evidence collected on that platform; anything else stays `Experimental`,
`ENVIRONMENT_LIMITED`, or `Limited`.

| Platform | Backend | Verdict | Notes |
|---|---|---|---|
| Windows 10/11 | Win32 / GDI client-area capture | Verified | Focus, input, capture, and sequences verified locally and in CI (`test-windows-headless`) |
| Linux X11 | X11 adapter | Verified on Xvfb only | Verified on Xvfb and in CI (`test-linux-headless`, `test-linux-gui`); non-Xvfb desktop remains `ENVIRONMENT_LIMITED` |
| Linux Wayland | `selkies-wayland` adapter | Experimental | Selkies S1 Wayland backend (`"experimental": true` in `taketurn doctor --json`); general Wayland compositors remain `Limited` |
| macOS, web games | `taketurn-host` in [a window of its own](../packages/host/README.md#taketurns-own-window) | Verified in CI | Before each release both packages are installed on an Apple silicon Mac and an Intel Mac, and a web game is played there with real keys. The library's own headless tests pass on a Mac too (`library-mac`) |
| macOS, desktop windows | None | Non-goal | No adapter and none planned; see [Non-goals](non-goals.md) |

## Optional System Dependencies

TakeTurn's Python extras are installed via `pip install "taketurn[<extra>]"`. Two
optional system-level dependencies are not installed by pip:

- **`ffmpeg` and `ffprobe` on `PATH`**: Required only for MP4 animation export
  (`tt.runs.export_mp4(...)` or `taketurn runs export --format mp4`).
  When absent, MP4 export fails cleanly with `TT-161`. WebP export uses Pillow
  (`taketurn[media]`) and does not require `ffmpeg`.
- **X11 client libraries (`libX11`, `libXtst`, `libXext`)**: Loaded via `ctypes`
  by `LinuxX11Adapter` on Linux X11 hosts (for example `libx11-6`, `libxtst6`,
  `libxext6` on Debian/Ubuntu).

## Selkies Wayland Experimental Boundary

The `selkies-wayland` adapter is labeled experimental. Unsupported
capabilities (accessibility trees, recording tap, and audio) raise
`CapabilityUnavailableError` (`TT-090`) rather than degrading silently. The
error's `recovery_hint` says what to do instead, and the session goes on working.

The adapter runs inside a Selkies desktop container, next to the app it
controls, as the desktop's own user. It speaks to the desktop's local sockets
with Python alone and starts no helper program. If it finds a Selkies desktop
that it cannot reach, it says so. It never uses the X11 backend there instead.

It works on two kinds of desktop, and finds out by itself which one it is on:

| Images of `baseimage-selkies` | Who manages the windows | Settings that the desktop has to be started with |
|---|---|---|
| Up to `ubunturesolute-cfc0b7f3-ls61` (November 2026) | `labwc` | `PIXELFLUX_WAYLAND=true`, `PIXELFLUX_CU=5000` |
| From Selkies 2.3 on (December 2026) | Selkies itself | The same two, and `SELKIES_PELORUS=true`, `SELKIES_COMPUTER_USE_TOKEN=<your secret>`, `PASSWORD=<your password>`. To record also `PIXELFLUX_RECORD_DIR=<folder>` |

`SELKIES_PELORUS` turns on the list of windows, which the password protects. The
token opens the pointer. TakeTurn reads both from the desktop's own settings, so
you do not have to pass them on. If one is missing, `doctor` names it. Selkies 2.3
[has some limits of its own](#limits-on-selkies-23-and-later).

### What it checks

- **A session belongs to one window of one process.** The handle has the window
  id, the process id and the start time of that process. A window that is gone
  raises `TT-010`. A window id that another process has now raises `TT-011`.
- **The window has to be in front and shown at its real place and size** before
  a click or a picture. If it does not get there in two seconds, the action is
  refused and nothing is sent.
- **Input is seen arriving.** The X server is watched while it hands out each
  event. The result of the action has a `delivery` that names the process.
  `evidence` is `event_record` then. It is `server_state` when no program had
  asked for the event: the server shows the key as down while the window has the
  focus. For the wheel that says only that the pointer is over the window.
- **A picture shows the window itself.** A covered window is refused (`TT-014`).
  The order of the windows is compared before and after the picture. On Selkies 2.3
  the picture must also be equal to what the X server has for the window, because
  the list of windows there runs ahead of the screen.
- **A dialog is another window**, also when it belongs to the same program. While
  it lies on top, pictures and clicks at that place are refused. Attach a session
  to the dialog to use it. Menus and other pop-ups of the program count as part
  of its window.
- **A release may end up elsewhere**, when the press has closed the window or the
  focus was taken away. `status` is `released_elsewhere` then, and `released_to`
  names the process if it is known. An action that breaks off lets go of
  everything that it had pressed.

An input error either means that nothing was sent, or it is `TT-017`
(`InputDeliveryUncertainError`). Only then something was sent, and `status` says
what is known:

| `status` | Meaning |
|---|---|
| `misdelivered` | Another program received it. The error names the process |
| `partial` | The first steps arrived, as many as `confirmed_steps` says |
| `uncertain` | Nothing shows who received it |

### Two applications at the same time

Each session can have its own process, its own storage root and its own
application. All windows of the desktop share one keyboard and one pointer, so
sessions take turns: a sequence keeps them from its first step to its last, and
no session gets them twice while another one waits. A key that is held down keeps
them until it is let go. When a session's process ends, the system frees them at once.

The lock is in `taketurn-seat` next to the desktop's sockets. Every session of
the desktop finds the same one. A wait longer than 30 seconds raises `TT-018`,
and `TT-120` for a sequence whose time is up. Nothing was sent then.

If your program wraps the adapter, forward the methods of `SharedSeatAdapter`
too. Without them only single keys and clicks work; everything else raises
`TT-090`.

### The contract

`tt.window.capability_contract()` and `taketurn doctor --json` give the same
promises as plain JSON, under the schema `taketurn.selkies-contract/1`:

| Field | What it says |
|---|---|
| `desktop` | `labwc`, or `selkies_window_manager` from Selkies 2.3 on |
| `ownership` | What a session is bound to, and the codes for a stale (`TT-010`) and a substituted window (`TT-011`) |
| `focus` | The three sources that must agree, and the code of a refusal |
| `delivery` | `nothing_sent`: codes after which nothing was sent. `sent_but_unproven`: the one code after which something was. `unproven_statuses`, where the receipt is, and what its `status` can be. `button_held_by_a_killed_session`: who lets go of it |
| `seat` | Who shares the keyboard and pointer, for how long one session has them, and the codes when they are busy |
| `observation` | Where pixels come from, whether they are compared with the X server, and what is refused |
| `helpers` | `processes_started` is `0` |
| `launch` | Accessibility settings work at the start only. What is ended, and what never is |
| `recording` | Format, and that a lease is needed only while recording. `lease_interface` is `provisional` |
| `fallback` | `none` |
| `unsupported` | Each capability that is refused, with its code, reason and recovery |

`doctor` also reads one picture of the framebuffer, measures it and throws it
away. `probes.framebuffer` has its `width`, `height` and size in `bytes`.

### Record a sequence as H.264

The desktop's own recorder writes an MP4 file and needs no viewer. It films the
whole desktop, so another application can be in the picture. TakeTurn therefore
records only with a lease from whoever is in charge of the desktop. It takes the
lease right before the recorder starts and gives it back once the recorder says
that it is off. If the lease ends first, it stops the recorder and deletes the
film. If the recorder does not answer, it keeps the lease and tries again later.

```python
from taketurn.sequence.model import RecordingPolicy
from taketurn.window.selkies_video import SelkiesVideoBackend

tt = TakeTurn(root, video_backend=SelkiesVideoBackend(root, lease))
sequence = tt.interact(session_id, recording=RecordingPolicy(video="if_available"))
```

`lease` is your object with `acquire(timeout_s)`, `held()` and `release()`.
TakeTurn brings none, because [the lease](design/recording-lease.md) is still a
proposal and may change. The file goes into the folder of the run, readable by
its owner only. Without a lease, or when it ends too early, there is no file and
`result.video` gives the reason.

### Limits of the Selkies backend

- The live tests in CI run on the image in
  [`base.txt`](../ci/selkies/qualification/base.txt), which has Selkies 2.3.1 of
  2026-12-26. On a desktop with `labwc` CI ran them last on 2026-12-28.
- Only windows on the desktop's Xwayland. `tt.window.launch()` starts a program
  there. A window of a native Wayland program is not listed.
- A person who uses the desktop in a browser at the same moment is not kept out.
  Input that reaches another window through this is reported as `TT-017`.
- A panel or menu that the desktop itself draws over a window is not seen on a
  desktop with `labwc`.
- While a menu of another program is open, that program can catch every key and
  click. This is reported as `TT-017`. Close the menu in its own session first.
- A character that the desktop's key map does not have is refused (`TT-013`)
  before anything is typed. Write combinations as `hotkey`, not as `"ctrl+a"`.
- At most two pictures per second for each session.
- While one session waits for a window or a picture, the other sessions of the
  same `TakeTurn` object wait too. Give each its own object or its own process
  when they must not.
- If a session is killed while it records, the desktop's recorder goes on. The
  other side of the lease sees the lease end, and has to stop it.
- If a program with a session forks a copy of itself during a sequence and is
  then killed, that copy still has the keyboard and pointer until it ends.
- `launch` does not find a helper that has dropped its environment, left the
  process session and outlived its parent before `close()` looked.

### Limits on Selkies 2.3 and later

- Only the left button can be held down. The right and the middle one can click.
  To hold or drag with them raises `TT-090`, and nothing is sent.
- If a session is killed while it holds the left button, the button stays down
  until the next session of TakeTurn uses the keyboard or pointer. That one lets
  go first. Held keys are let go at once.
- A click takes longer, 0.15 to 0.35 seconds in our measurements instead of 0.02.
  The desktop does not say which windows always stay on top, so TakeTurn looks at
  the screen before it clicks where windows overlap.
- A picture takes longer when something in the window moves, up to two seconds. If
  the screen does not show in that time what the program has painted, the picture
  is refused (`TT-014`).
- A program can be raised above its own dialog there. The dialog is then below,
  and a click at its place goes to the window. Attach a session to the dialog to
  bring it to the front.
- Selkies 2.3.1 does not tell the X server when it raises a window, so a click
  could go to a window further down. TakeTurn puts the X server's order right
  before it clicks.

### Run its live tests

It needs the settings from [the table above](#selkies-wayland-experimental-boundary).
`PIXELFLUX_WAYLAND` turns on Wayland, and `PIXELFLUX_CU` the desktop's Computer Use
API on `127.0.0.1:5000`. TakeTurn records through that API.
[`compose.yaml`](../ci/selkies/dev/compose.yaml) has a desktop that is set up
for it. Start it from the root of the repo:

```sh
docker compose -f ci/selkies/dev/compose.yaml up -d --build wayland
```

The repo is at `/workspace` in the container. Poetry is not in the image, so
install it there as the user `abc`, and run `poetry install --with dev`. Then
run the live test:

```sh
docker exec -u abc tt-wayland bash -lc "cd /workspace && poetry run pytest -m selkies"
```

The same file has an X11 desktop, `x11`, for the Linux X11 adapter. Both listen
on this computer only. Change `PASSWORD` and the token in the file before you open a port to
anyone else.

The workflow [Selkies](../.github/workflows/selkies.yml) runs the same tests on
a fresh desktop, with the wheel that it has just built.

## Behavior

- On a host whose adapter cannot serve an operation, TakeTurn refuses loudly
  with `TT-090` instead of silently degrading.
- A window selector that matches nothing raises `TT-010`; input the backend
  rejects raises `TT-013`; a failed capture raises `TT-014`. Input that was sent
  without proof of its arrival raises `TT-017` on Selkies Wayland.
- Elevated targets on Windows are subject to UIPI restrictions; see
  [Troubleshooting](troubleshooting.md).

Error codes referenced here are defined in `src/taketurn/errors.py`: `TT-001`
(base `TakeTurnError`), `TT-090` (capability unavailable), `TT-010` (window
not found), `TT-011` (window of another process), `TT-013` (input rejected),
`TT-014` (observation failed), `TT-017` (delivery not proven), `TT-018` (shared
keyboard and pointer busy), `TT-120` (sequence waited too long), and
`TT-161` (media encoder unavailable).
