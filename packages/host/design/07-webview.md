# A window of our own

Until now a web game opens in Google Chrome. This page is about a second way: a window that belongs to TakeTurn, with the system's web view in it. It starts at once, looks the same for every game, and keeps a player's sign-ins to itself. It says what we chose and why, who may do what, and what must be true before it can be the default anywhere.

On Windows and Linux it is opt-in: `taketurn-host open` opens Chrome until a person accepts a system, as the last part says. On a Mac it is the way to play.

## What there is

```mermaid
flowchart LR
  agent["Agent or script"] --> host["taketurn-host"]
  host -- "browsers.py" --> chrome["Chrome<br/>chrome.py"]
  host -- "browsers.py" --> webview["Our window<br/>webview.py"]
  webview -- "two pipes" --> helper["The window's program<br/>native/"]
  helper --> page["The game's page"]
  page -- "TTIC, when it can dial" --> host
```

- **`browsers.py`** is all that the rest of the host knows. A browser says what it lacks, opens a game, and opens a site for signing in. What it gives back is a surface: one open window. A surface says which part of a picture is the game's, if real keys go into the game, and why nobody may play now.
- **`chrome.py`** is what we had, behind that.
- **`webview.py`** talks to a small program that has the window, and `helper.py` is the pipe to it.
- **`field.py`** keeps the rules for a game that cannot dial. How it looks into a page and types there is the browser's part. So there is one set of rules and one set of tests, and each test runs in both browsers.

## What we chose

| Choice | Why |
|---|---|
| Microsoft Edge WebView2 on Windows | It is a part of Windows 11 and of most of Windows 10, and Microsoft keeps it safe by itself. We ship no browser |
| The Chromium Embedded Framework on Linux and macOS | The web views of those systems have no way to look into a frame of another process, which a game in a sandbox needs. We then ship a browser, and have to ship its fixes: see below |
| A program of its own for the window | A window needs a loop that the host does not have. A page that crashes its browser does not take the host along, and when either one ends, so does the other |
| .NET Framework 4.8 for the Windows program | It is a part of Windows 10 (1903 and later) and 11. So the program is 80 KB, and a player installs nothing for it |
| Two pipes, and no port | Any program on the computer can use a port. The pipes belong to the host alone |
| The program checks each rule by itself | It hears of a new page before the host does. So it looks away, and refuses text, from the first moment on |
| Our own bar is a part of the window and not of the page | A page can neither read it, nor cover it, nor press it |
| The host gives no script and no command of the browser's to the program | There are two small functions in the program: is the focus here, and put this text into the field. A mistake in the host cannot turn into a script in a page where somebody is signed in |

### Which browser opens

What the command asks for goes first (`--browser`). Then what the player chose once (`taketurn-host browser webview`), which is in `settings.json` in the host's folder. Then `auto`. `auto` is Chrome on every system that is not in `QUALIFIED` in `browsers.py`, and that list is empty. A Mac is the exception: Chrome cannot be played there, so `auto` is our window.

A choice that does not work says why and how to go on. It never turns into the other browser by itself: the player's sign-in is in one of them, and a game that suddenly asks for it again looks broken.

A project's `taketurn.json` has no say in this. It comes with a game, and the browser is the player's.

### Profiles

`browsers/w1-<hash>/`, in the host's folder. The hash is over the kind of browser and the origin: scheme, name and port, in one form. So a site has one profile, from every project folder, and two sites never share one. `w1` is our first format for WebView2, and `c1` the one for CEF on Linux and macOS.

The name is short for a reason. A browser puts up to 149 more letters behind it, such as for a site's offline files, and Windows takes 259 in all. Past that WebView2 drops what a site keeps and says nothing, so a player would have to sign in each time. A folder whose path is over 110 letters is therefore refused, with how to choose a shorter one.

- `lease` is open for one window alone, from before the browser starts until all of it is gone. A second window for the same site waits a moment and then says that the first one is open.
- `profile.json` says whose folder it is. A folder that says something else is never opened, and never written over.
- `runtime` is the version that used it last. A browser may damage what a newer one wrote, so an older one does not get it.
- `d` is the browser's own.

Nothing is ever copied from Chrome, Edge or anywhere else. So a player signs in once more in this window. Chrome's profiles stay as they are, and `--browser chrome` finds them.

### The bar

It says that this is a separate browser, and that a site may ask for a sign-in once more because of it. "Details" explains it and has a button that removes what this site keeps here, after a question. The browser itself removes it, so no file goes away under it. The bar takes no focus by itself. While it has the focus, or while "Details" is open, no text and no real key goes into the game: the player is reading. Actions of a game that dials go on, because they use neither. In a full screen the bar is away.

"Unmute" lets the player hear the game, and "Mute" stops that. Each window starts muted, and nothing remembers the choice: an agent opens a game often, and at any hour. A window that the page opens is as loud as the game. After a press the keyboard goes back to the game, because nobody plays while the bar has it. The page is not told: its sound goes on, and only the browser does not play it.

## Who may do what

- **Addresses.** `https`, and `http` only on this computer. An address with a name and a password in it does not open.
- **Another site.** A site may send a player to another one to sign in. The window shows it, and its title says which site it is. The host looks at nothing there, types nothing and takes no picture. The same goes for a page for signing in on the game's own site, which we know by its path.
- **A second window.** A page may open one when the player clicked. We look into none of them, and the game waits until it is closed.
- **Coming back.** That the window shows the game's site again proves nothing. The page has to say again that it is ready and what it is.
- **What a game asks from the player.** Each question for a permission stays the browser's own, with the browser's own words.
- **Passwords.** The browser does not offer to save any. The host never asks for one, and never sees one.
- **What the host hears.** The site, and never the whole address. Lines that a game prints for the host, and no others.
- **`/connect`.** While our window is open, only a page in it can be the game. The host asks the system which program made the connection.
- **Pictures.** Only of the page, only while it is the game, and not of a page that never connected.
- **Settings from outside.** The program ignores the environment variables that change its browser, and takes no words on its command line: they could open a port or use another folder.
- **A crash.** On Linux and macOS no part of the program leaves a picture of its memory on the disk. There may be a sign-in in it.

## The two pipes

Four bytes with the length, lowest first, and then one JSON object in UTF-8, 8 MB at most. A picture may have 128 MB. This is version 1, and both sides say theirs first.

| The host asks | With | Answer |
|---|---|---|
| `hello` | `version`, `root` | `version`, `helper`, `runtime` or null, `backend`, `can` |
| `open` | `url`, `origin`, `mode` (`socket`, `field` or `signin`), `profile`, `patience`, `front`, `sound` | `surface`, or `error`: `busy`, `folder`, `long`, `profile`, `older`, `runtime`, `sandbox`, `address`, `start` |
| `look` | `page` | `said`: `ok` or `gone`. Then `frames` and `page` come |
| `child` | `session`, `parent`, `kind` (`frame`, `worker` or `no`) | `said` |
| `insert`, `type` | `page`, `within` (ms), `session` and `frame`, or `frames`, `text` | `said`: `in`, `cut`, `elsewhere`, `none`, `bar`, `held`, `left`, `late` or `gone` |
| `surface` | | `game`, `inside`, `title`, `processes`, `small` |
| `raise` | | The window comes to the front |
| `gamekey` | `key`, `code`, `number`, `text`, `up` | `said`: `ok` or `held` |
| `picture` | | `wide`, `high` and `pixels` (BGRA, in base64), or `error`: `held` |
| `close` | | The window closes. The end of the pipe says the same |

| The program tells | With |
|---|---|
| `shows` | `page` (one more for each load), `how`, `origin`, `leaving`, `signs`, `popups`, `bar`, `clearing`, `error` |
| `frames`, `page` | What `field.py` needs, with the names of the DevTools |
| `ended` | `what`: `page` or `browser` |
| `cleared`, `refused`, `closing` | |
| `front`, on Linux and macOS | `on` |
| `area`, on Linux and macOS | `game`: left, top, width and height of the page in the window. `inside`: the size of the whole inside |

`text` is a request of the [field link](../../../protocol/field-link.md) and nothing else. The program checks that. Each `insert` names the page that it is for, and how late it may be. `left`, `late` and `held` mean that it surely did not go in. `gone` means that nobody knows.

The program's log is `webview.log`. It has no address, no title and no line of a page.

There is a second build for the tests, which can also run a script in a page. It is never packed, and `check_wheel.py` looks for it.

## On Linux

The program is another one, in `native/cef`, with the same messages and the same rules. What differs, and why:

- **The browser is ours.** CEF is a library, so the program is the browser, and each of its parts is the same program once more. The profile has to be known before the browser starts. So `hello` and the checks of `open` come first.
- **The bar is a page of ours** in a view of its own, with nothing from the disk or the net in it. The game's page has another view and cannot reach it.
- **A part of the window has no number.** On Windows the page is a window inside the window, and the host takes a picture of that. On Linux the program says with `area` where the page is, and the host cuts the picture.
- **Wayland.** There a program sees no other window, takes no picture of one and presses no key in it, and the library needs all three. So the program opens as an X window whenever the desktop has XWayland, and all of it works there. The library lists no windows on such a desktop, so the window says itself what it is. Without XWayland the program can run, but the host cannot play in it, and `open` says so.
- **A page may take the focus by itself.** Chrome wants a click into a game's frame first. This browser lets the frame have the focus when the window is in front. The rule stays the same: text goes in only while the game's own field has the focus.
- **What a page asks for.** A microphone, a camera, or a name and password in the browser's own window are refused, without a question. A page with a wrong certificate does not open.

## On macOS

It is the program for Linux, built as an app: `native/cef` has one file for what differs on each system. What is different there:

- **The library knows no windows on a Mac.** So the window does that part for its own page. It takes the picture (`picture`), it gives the game a key (`gamekey`), and it says when it comes to the front and leaves it (`front`). `own.py` offers this to the host in the library's words, and the rest of the host does not know the difference.
- **No permission is needed.** Another program needs the player's yes to record the screen and to press keys. This window looks at its own page only, and a key can reach nothing but the game.
- **The rules for keys are the same.** One goes down only while the window is in front, shows the game, and its bar is closed. One comes up always.
- **It is the only way to play.** Chrome's window and a game that is a program of its own need the library, so `auto` is this window here. What opens Chrome windows does not work on a Mac: `soak`, `export` and the views beside the game.
- **Sign-ins** are kept safe by the rights of the folder, as on Linux, and not by the keychain. It would ask for the player's password after each update of a program that is not signed.

## How it gets to the player

`pip install taketurn-host` stays the one command. On PyPI the project has one more file: a wheel for Windows on x64 (`py3-none-win_amd64`) with the program in it, beside the wheel for every system that we have now. pip and uv take the one that fits best by themselves. On every other system nothing changes, and `--browser webview` says what is missing.

The programs for Linux and macOS have a whole browser in them, more than the 100 MB that PyPI takes for one file. So they are files of their own at the release on GitHub, one for each kind of computer: `linux-x64`, `macos-x64` and `macos-arm64`. The first `taketurn-host browser webview` gets the right one, once. `open` never does by itself: it says what the download is, how large, and which command gets it. `--file` takes a file that somebody brought another way.

The host knows the SHA-256 of each file from `native/downloads.json`, which the release puts into the wheel. A file with another one is never opened. The window goes into `own/`, in the host's folder, under a name made of that number. So a new version never mixes with an old one, and the old one goes when the new one is there.

`gate.yml` builds all of it. Before anything goes out it runs the tests of the window on Windows, Linux and both kinds of Mac, and then `tools/accept.py`: it installs the packages as a player does, gets the window, and plays a small game in it. A release publishes the very files that passed.

The programs are not signed yet. Windows may warn about its one. macOS asks about a program that a web browser brought, and the host is none, so it does not ask here. `native/README.md` has the step for signing.

## What has to be true for a default

A system goes into `QUALIFIED` only when a person signed for it: every check passed on real computers of that kind, with a real sign-in that lasted, with a signed program. For Linux a container with a screen in memory counts as such a computer. X11 and Wayland are two systems. A check that passes in Chrome says nothing about this window.

For speed the bar is the one that `test_field.py` has: 240 looks, 120 times a second, with an action in every fourth. More than 100 a second, half of them under 8 ms and 95 of 100 under 17 ms, beside a run in Chrome on the same computer.

To go back: `taketurn-host browser chrome` for one player, and an empty `QUALIFIED` for all. Profiles stay where they are in both cases.

The work began on December 26, 2026. Then both ways to connect worked in Chrome on Windows 11. A few tests failed there too, now and then, on a busy computer.
