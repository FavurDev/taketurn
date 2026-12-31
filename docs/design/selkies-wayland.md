# Two applications on one Selkies desktop

Why the `selkies-wayland` backend works the way it does.
[Platform support](../platform.md#selkies-wayland-experimental-boundary) says how to use it.

## What was missing

The backend of 1.0.0 asked `xdotool` to give a window the focus, and then sent the input to the
whole desktop through its Computer Use API. Nothing tied the two together.

| Requirement | 1.0.0 | Now |
|---|---|---|
| A window stays bound to its process | A window id, and a process id that the program states itself | Window id, process id from the X server, and start time of the process. Checked for every action and picture |
| The recipient is verified | Not known | The X server is watched while it hands out the event |
| Refused or uncertain | One kind of error | Every code but `TT-017` means that nothing was sent |
| Helpers are supervised | `xwininfo`, `xprop` and `xdotool` ran for each question | No helper program. Local sockets only. A program that `launch` starts is ended with everything it started |
| Whole sequences take turns | A lock per action, in each private root | One lock next to the desktop's sockets, held for the sequence |
| No silent fallback | X11 when the desktop did not answer | A clear refusal |

## The desktop has two compositors

`pixelflux` is the outer one. It draws the picture for the browser. `labwc` runs inside it and has
the windows, on `wayland-0`, with an Xwayland for X11 programs. TakeTurn uses four doors:

| Door | For |
|---|---|
| Xwayland, over its socket | The owner of a window (X-Resource), the focus, who received an event (RECORD) |
| `labwc.sock` | The windows in their order, with place and size as they are really shown |
| Virtual keyboard and pointer on `wayland-0` | Input |
| Screencopy on `wayland-0` | Pixels |

The Computer Use API of `pixelflux` is used for recording only.

## From Selkies 2.3 on there is one compositor

`labwc` is gone. Selkies manages the windows itself, and three of the four doors are different:

| Door | For |
|---|---|
| Xwayland, over its socket | As before |
| `/api/pelorus/desktop` over HTTP | The windows in their order. It names no X window |
| Virtual keyboard on `wayland-0`, and the Computer Use API for the pointer | Input |
| `ext-image-copy-capture` on `wayland-0` | Pixels |

**Which X window is it?** An entry and an X window belong together when title and place are the same.
Only between windows that look alike does the order decide in which they were opened. An entry that fits
no X window counts as something foreign.

**The list runs ahead of the screen.** For about a fifth of a second a new window is listed as full size
and focused while the screen still shows the one below. In a first test 62 of 587 pictures were wrong like
this. So a picture counts only if it is equal to a copy that the X server had of the window since the
picture was asked for. Selkies paints the pointer into every picture. That part gets the window's own pixels.

**The X server does not hear of a raised window.** Selkies 2.3.1 raises it on the screen only, and the X
server goes on giving clicks to the program that was opened last. So the screen itself has to show the bound
window at the point first. Then TakeTurn puts the other windows there below it in the X server's order.
It looks at the screen because the list does not say which windows always stay on top.

**An open menu may take the focus of the X server.** The window counts as focused then too, as long as
Selkies names that window and the menu belongs to its process. To bring the window to the front again would
close the menu.

**The left button outlives its session.** Keys go up when the virtual keyboard goes away, but a button that
was pressed through the API does not. So a note lies next to the lock while it is down. The next session
finds the note and lets go first.

## The path of one action

1. Take the lock, or be under the one of the running sequence.
2. Is it still the same window, process and start time?
3. Bring it to the front. `labwc`, the window manager's note on the X server and the X server
   itself must agree that it has the focus.
4. For a click: is it shown at its real place and size, and does nothing lie on that point? Move the
   pointer there, and look again.
5. Start to watch the X server, for this action only. Keys of other moments are never read.
6. Send it. Wait until the server has handed it to the owner of the window.

Up to step 5 a failure is a refusal. After it, everything short of a seen delivery is `TT-017`.

**Why the real place and size matter.** A new window is made as large as the desktop. For about a
fifth of a second the X server says 1920×1080 while `labwc` still shows 1280×720 in the middle. The
edges belong to the window below, and a click there went to that other program. The first live test
with three windows showed it.

**When a program did not ask for an event.** The server hands out nothing then, so nothing can be
seen. If the server itself holds the key down while the window has the focus, the receipt says
`server_state` instead of `event_record`.

**A release.** It has to happen in any case, or the key would stay down for everyone. So the window is
brought to the front first. If that fails, the key is let go all the same, and the receipt says
`released_elsewhere`.

## The lock

Two files, `turn.lock` and `seat.lock`. A session takes its turn, waits for the seat and gives the
turn away. A session that has just let go has to queue again, so two busy sessions alternate. The
system frees the lock when a process ends in any way, unless it has forked a copy that lives on. The virtual keyboard goes away with it, and
the desktop lets go of every key.

The directory belongs to the desktop's user, and a directory that others can change is refused.
This keeps sessions of one user apart. It is no protection against a hostile program of that user,
which can use the desktop's sockets itself.

## A focus that was given only halfway

On a busy desktop a new window can get the focus before the X server is ready for it. The desktop then
says that the window has the keyboard, and the X server gives the keys to nobody. It stays like that. So
TakeTurn tells the X server what the desktop has already decided. It does that only when no window at all
has the focus there, and never for a window that takes the focus by itself.

## A dialog is not its parent

A session is bound to a window, not to a program. With `labwc` a dialog stays above its parent even while
the parent has the focus. On Selkies 2.3 either can be on top. So the process id alone does not say which of the two is in the picture or
under the pointer. The number of the window does.

## What proves it

`tests/linux/test_selkies_live.py` runs on a real desktop of 1920×1080 and is the only proof for it.
`tests/unit/test_selkies_adapter.py` and `test_shared_seat.py` use a model of the desktop. They check
the rules on every system, and prove nothing about a real desktop.
