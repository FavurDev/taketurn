# Known limitations

What TakeTurn `1.0.1` does not do yet, and where. [Platform support](platform.md)
has the full table.

- **Linux X11**: verified on Xvfb. Other X11 desktops are not verified yet.
- **Linux Wayland**: experimental, through the `selkies-wayland` adapter.
  Accessibility trees, the recording tap and audio raise
  `CapabilityUnavailableError` (`TT-090`). Windows of native Wayland programs are
  not supported, only those on the desktop's Xwayland. A person who types in the
  browser at the same moment is not kept out.
  [More about its limits](platform.md#limits-of-the-selkies-backend).
- **macOS**: no adapter for desktop windows. `taketurn-host` plays web games there
  in a window of its own.
- **Hardware-accelerated capture**: not available. Windows capture reads the
  client area through GDI.
- **Elevated windows**: Windows blocks input from a normal process to a window
  that runs as administrator. Run both at the same level.
- **Locked or headless desktops**: focus and input need an interactive desktop.
- **Contract tests**: `tests/contract` starts an example app in each language, so
  it needs that language's tools installed. CI installs all of them.
- **2048 demo on Linux**: the clip scripts were run on Windows only.
