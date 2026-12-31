"""Every state of the window at its narrowest, at 200% zoom: is anything cut off, and can keys reach it all?

    uv run python -m tools.window_check --out <folder>

Prints what sticks out of the window or of its own box, the order the Tab key takes, and exits 1 when something is wrong.
"""

import argparse
import asyncio
import base64
import subprocess
import sys
import tempfile
from pathlib import Path

import aiohttp

from taketurn_host import system
from taketurn_host.cli import DEMOS
from taketurn_host.project import Waits
from tools.stage import Running

# 420 is the narrowest window. 280 is a window of 560 at 200% zoom
SIZES = {"420": (420, 900), "zoom-200": (280, 450)}
# Text that is cut with no dots, or sticks out of the page. A box that scrolls may hold more than it shows
CUT = """[...document.querySelectorAll("#host *")].filter((one) => {
  const style = getComputedStyle(one), box = one.getBoundingClientRect();
  if (!box.width || !box.height || style.visibility === "hidden" || one.closest(".unseen, #demo, [hidden]")) return false;
  const own = [...one.childNodes].some((node) => node.nodeType === 3 && node.data.trim());
  if (!own) return false;
  const holder = one.closest("code, .values span, .log div, #game"), room = (holder ?? one).getBoundingClientRect();
  return box.right > Math.min(innerWidth, room.right) + 1 || box.left < Math.max(0, room.left) - 1
    || box.bottom > (one.closest("#host > :not(.rules)")?.getBoundingClientRect().bottom ?? Infinity) + 1;
}).map((one) => `${one.tagName.toLowerCase()}.${one.className}: ${one.textContent.trim().slice(0, 40)}`)"""
ORDER = """(() => { const one = document.activeElement; const style = getComputedStyle(one);
  return [one === document.body ? "BODY" : one.closest(".rule") ? "card" : one.textContent.trim().slice(0, 12) || one.tagName, style.outlineStyle !== "none" && parseFloat(style.outlineWidth) >= 2]; })()"""


async def look(port: int, address: str, out: Path) -> int:
    bad = 0
    async with aiohttp.ClientSession() as web:
        while True:
            try:
                async with web.get(f"http://127.0.0.1:{port}/json") as answer:
                    page = next(one for one in await answer.json() if one["type"] == "page")
                break
            except (aiohttp.ClientError, StopIteration):
                await asyncio.sleep(0.1)
        async with web.ws_connect(page["webSocketDebuggerUrl"], max_msg_size=0) as tab:
            count = 0

            async def ask(method, **params):
                nonlocal count
                count += 1
                me = count
                await tab.send_json({"id": me, "method": method, "params": params})
                while True:
                    said = await tab.receive_json()
                    if said.get("id") == me:
                        assert "error" not in said, said
                        return said["result"]

            async def value(text):
                return (await ask("Runtime.evaluate", expression=text, returnByValue=True, awaitPromise=True))["result"].get("value")

            for size, (wide, high) in SIZES.items():
                await ask("Emulation.setDeviceMetricsOverride", width=wide, height=high, deviceScaleFactor=2, mobile=False)
                for state in DEMOS:
                    await ask("Page.navigate", url=f"{address}?demo={state}&fonts=web")
                    await asyncio.sleep(0.45)
                    cut = await value(CUT)
                    more = await value("document.documentElement.scrollWidth > innerWidth + 1")
                    if cut or more:
                        bad += 1
                        print(f"FAIL  {size}, {state}: {cut}{' and the page scrolls sideways' if more else ''}")
                    shot = await ask("Page.captureScreenshot", format="png")
                    (out / f"host-{size}-{state}.png").write_bytes(base64.b64decode(shot["data"]))
                print(f"seen  {size}: {len(DEMOS)} states")
            await ask("Emulation.setDeviceMetricsOverride", width=560, height=900, deviceScaleFactor=2, mobile=False)
            await ask("Page.navigate", url=f"{address}?demo=running&fonts=web")
            await asyncio.sleep(0.6)
            order, seen = [], True
            for _ in range(12):
                for kind in ("rawKeyDown", "keyUp"):
                    await ask("Input.dispatchKeyEvent", type=kind, key="Tab", code="Tab", windowsVirtualKeyCode=9)
                name, ring = await value(ORDER)
                order.append(name)
                seen = seen and (ring or name == "BODY")
            print(f"keys  Tab goes: {', '.join(order)}. Each shows its outline: {seen}")
            bad += not seen
    return bad


def main() -> int:
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("--out", type=Path, required=True)
    out = ask.parse_args().out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    port = system.free_port() if hasattr(system, "free_port") else 47890
    with tempfile.TemporaryDirectory(prefix="look-", ignore_cleanup_errors=True) as home:
        host = Running(Path(home), Path(home), Waits())
        chrome = subprocess.Popen([system.find_chrome(), "--headless=new", f"--user-data-dir={Path(home) / 'chrome'}", "--hide-scrollbars",
                                   f"--remote-debugging-port={port}", "about:blank"], stderr=subprocess.DEVNULL)
        try:
            bad = asyncio.run(asyncio.wait_for(look(port, f"http://127.0.0.1:{host.host.port}/", out), 110))
        finally:
            chrome.terminate()
            chrome.wait()
            host.stop()
    print("exit", int(bad > 0))
    return int(bad > 0)


if __name__ == "__main__":
    sys.exit(main())
