# The window's program

`taketurn-host` shows a web game in Google Chrome, or in a window of TakeTurn's own. This folder has the program for that window. Why it is made this way, and every message between it and the host, is in [design/07-webview.md](../design/07-webview.md).

`windows/` is the one for Windows 10 (1903 and later) and 11, on x64, with Microsoft Edge WebView2. `cef/` is the one for Linux on x64 and for macOS, with the Chromium Embedded Framework (CEF): see [the last part](#the-one-for-linux-and-macos).

## Build it

You need the .NET SDK 8 or later, on Windows. In `packages/host/native/windows`:

```
dotnet build -c Release
dotnet build -c Release -p:Trial=true
```

The first one is what we ship, in `out/release`. A host in a checkout finds it there. The second one is for the tests, in `out/trial`. It can also run a script in a page, so it is never packed. Without it, the tests of this window are skipped and say so.

`nuget.config` names one source, and `packages.lock.json` pins what comes from it. Two builds of the same commit give the same program, byte for byte.

## What is in it

| File | What it does |
|---|---|
| `Program.cs` | Starts, and ends with the host. A job of Windows ties the browser to it |
| `Channel.cs`, `Json.cs` | The two pipes to the host |
| `Shell.cs` | The window: which addresses it opens, second windows, full screen, errors and the end |
| `Bar.cs` | The bar under the game |
| `Profile.cs` | The saved browser of a site |
| `Address.cs` | What a site is, what may open, and a title without secrets |
| `Look.cs` | The way into a game that cannot dial |

## What it brings along

| Part | Version | License | In the wheel |
|---|---|---|---|
| Microsoft.Web.WebView2: `Core`, `WinForms` and the loader | 1.0.4443.33 | BSD style, in the package as `LICENSE.txt` | yes, with its license and notice |
| Microsoft.NETFramework.ReferenceAssemblies | 1.0.3 | MIT | no, only to build |
| Microsoft Edge WebView2 Runtime | the one on the player's PC | Microsoft's | no. Windows has it and updates it |

## Sign it

The program is not signed yet. To sign, a person needs a certificate for code. Then, before the wheel is packed:

```
signtool sign /fd SHA256 /tr http://timestamp.acs.microsoft.com /td SHA256 <certificate> out\release\TakeTurnWindow.exe
signtool verify /pa /all out\release\TakeTurnWindow.exe
```

The three WebView2 files have Microsoft's signature already. Leave them as they are.

## Pack it

The release does this by itself. By hand, in `packages/host` on Windows (PowerShell):

```
uv build --out-dir dist
$env:TAKETURN_WINDOW = "$PWD/native/windows/out/release"
uv build --wheel --out-dir dist
python tools/check_wheel.py dist --windows
```

Now `dist` has a wheel for every system and one for Windows. `check_wheel.py` fails when the two differ in anything but the program, or when the program is the build for tests.

## Take it back

When something is wrong with the window after a release:

1. A player types `taketurn-host browser chrome`. Games open in Chrome again, with the sign-ins that Chrome had. The window's own sign-ins stay where they are, for later.
2. If a system was in `QUALIFIED` in `browsers.py`, take it out and release a new version. `auto` is then Chrome again for everybody.
3. To ship none at all, build the wheels without `window` and `downloads` in `window.yml`. `--browser webview` then says that it is not there, and names Chrome. On a Mac the host then plays nothing.

Never delete a player's `browsers` folder for this.

## Update it

- **The browser itself** updates by itself on the player's PC. When a fix for it is urgent, there is nothing to do here.
- **The WebView2 package:** change the version in `TakeTurnWindow.csproj`, run `dotnet restore --force-evaluate`, read the changes in the lock file, build both, and run `tests/test_webview.py` and `tests/test_field.py`. Look for a new version once a month, and at once when Microsoft names a hole in it.
- **A change to the messages:** raise `VERSION` in `Channel.cs` and `helper.py` together. The two always come in one wheel, so they need no way to talk to an older one.

## The one for Linux and macOS

### Build it

| | Linux on x64 | macOS, on Apple silicon or Intel |
|---|---|---|
| You need | A C++20 compiler, CMake 3.21 or later, Make, and `libx11-dev` | Xcode's command line tools, and CMake 3.21 or later |
| It was built with | Ubuntu 24.04 and GCC 13 | Apple silicon: macOS 26 and Apple Clang 21. Intel: macOS 15 and Apple Clang 17 |

`cef/cef.lock` names the build of CEF for each, where it comes from, and its SHA-256. In `packages/host`:

```
python tools/get_cef.py ~/cef
cmake -S native/cef -B native/cef/out -DCMAKE_BUILD_TYPE=Release -DCEF_ROOT=$HOME/cef
cmake --build native/cef/out -j4
```

This makes both builds, `out/release` and `out/trial`. A host in the checkout finds the first one, and the tests take the second one.

### What a Linux computer needs

| What | Why |
|---|---|
| X11, or a Wayland desktop with XWayland | The host finds windows, takes pictures and presses keys through X. On a desktop without it, `open` says so |
| `libnss3 libnspr4 libatk1.0-0t64 libatk-bridge2.0-0t64 libcups2t64 libdrm2 libgbm1 libasound2t64 libxkbcommon0 libxcomposite1 libxdamage1 libxrandr2 libxfixes3 libpango-1.0-0 libcairo2` (names of Ubuntu 24.04 and later) | CEF loads them. A PC with Chrome has them |
| A sandbox for the pages | See below |
| A graphics card with a driver, for WebGL and WebGPU | Without one a page gets neither |

**The sandbox.** A page runs locked in, or the window does not open. Most systems let any program make such a room. Ubuntu 23.10 and later do so only for programs that they know, and then `open` prints the command that gives `chrome-sandbox` beside the program to root, with the mode 4755. An AppArmor profile that allows `userns` for the program does it too. We never start a browser without its sandbox.

### What is in it

`main.cc` starts and ends it, `channel` and `json` are the pipes, `shell` is the window, `bar` and `bar.html` the bar, `profile` the saved browser of a site, `address` what may open, and `look` the way into a game that cannot dial. They do what the files of the same name do on Windows. `system_linux.cc` and `system_mac.mm` have what differs between the two systems. `mac.cmake` makes `TakeTurn.app`, with `helper_mac.cc` for the browser's parts.

### What it brings along

| Part | Version | License |
|---|---|---|
| Chromium Embedded Framework, with Chromium in it | 156.0.35, with Chromium 156.0.8078.149 | BSD style, in `LICENSE.txt` of its archive. The licenses of all of Chromium's parts are in `CREDITS.html` there. Both go along with the program |

### Pack it

The release does this by itself. By hand, once on each kind of computer, and then once for all:

```
python tools/pack_window.py linux-x64 native/cef/out/release ~/cef packed
python tools/pack_window.py list packed
```

The first one makes `taketurn-window-<version>-<kind>.tar.xz` and a small file with its SHA-256. It refuses the build for tests. The second one makes `downloads.json` of all three. With `TAKETURN_DOWNLOADS=<that file>`, `uv build` puts it into the wheel, and the host of that wheel gets those files and no others.

### Sign it

The bundle for macOS has a signature that names nobody, which Apple silicon wants from every program. It runs as it is, because the host downloads it and not a web browser. To sign it with a name, a person needs an Apple Developer ID. Then sign each part from the inside out with `codesign --options runtime`, and have it checked with `xcrun notarytool`, before it is packed.

### Keep it safe

Nobody but us updates this browser. A player has it until the next release of `taketurn-host`, and opens any site in it.

**Which line.** CEF builds several lines of Chromium side by side. We follow the one that Chrome keeps for eight weeks, its channel "Extended": 156, and then 160. The lines between are given up after two or three weeks, and then have no more fixes, though their number is higher. `python -m tools.newest browser`, in the root of the repository, takes the newest build of the right line for all three systems, checks each file against CEF's own list, and writes the version, the names and the checksums into `cef.lock`.

**When.** In the fall of 2026 our line had a new build about once a week, each about five days after Chrome's own fix.

| | What happens |
|---|---|
| Every second Monday | The update has the newest browser, and goes out with the regular release |
| The Monday between | An issue says that there is a newer one |
| Any day | When the list of holes in use of the American agency CISA has a new one in Chromium, and CEF has a newer build, the pull request with that browser is opened at once |

We do not release each week for the browser alone. Most fixes are for holes that nobody was seen to use, the pages here run in the browser's sandbox, and a player gets a new window only by updating the package, so more releases do not mean more players who have them. A hole in use is different: then an hour counts, and [the short path](../../../docs/releasing.md#a-release-between-two-mondays) is for that.

A new line, from 156 to 160, can ask for changes in `cef/`. The full run then does not build, and a person has to do it. Do not leave that for later: the old line ends a few weeks after.
