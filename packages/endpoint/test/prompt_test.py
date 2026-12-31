"""Does Chrome's local-network prompt show on the first /connect from a public page?

Usage (from the repo root): python packages/endpoint/test/prompt_test.py [chrome.exe] [out-folder]
Needs aiohttp and websockets: use the Python in packages/host/.venv.
It opens its own Chrome, visibly, with a throwaway profile for each part, and kills only that Chrome.
It serves GET /connect and a WebSocket on 127.0.0.1:47800. Nobody clicks Allow: CDP grants it.
"""
import asyncio, ctypes, json, pathlib, shutil, subprocess, sys, tempfile, threading, time, urllib.request
from ctypes import wintypes
from aiohttp import web
from websockets.sync.client import connect

CHROME = sys.argv[1] if len(sys.argv) > 1 else r"C:\Program Files\Google\Chrome\Application\chrome.exe"
OUT = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else None
PORT, T0 = 47800, time.time()
hits = []


class Host:
    """A stand-in host. Logs each request that really reaches this computer."""

    def __enter__(self):
        self.loop, ready = asyncio.new_event_loop(), threading.Event()

        async def handle(r):
            up = r.headers.get("Upgrade", "").lower() == "websocket"
            hits.append({"t": round(time.time() - T0, 1), "method": "WS" if up else r.method, "path": r.path})
            if up:
                ws = web.WebSocketResponse()
                await ws.prepare(r)
                async for _ in ws: pass
                return ws
            return web.json_response({"ok": True}, headers={
                "Access-Control-Allow-Origin": r.headers.get("Origin", "null"), "Access-Control-Allow-Private-Network": "true"})

        async def up():
            app = web.Application()
            app.router.add_route("*", "/{p:.*}", handle)
            self.runner = web.AppRunner(app, shutdown_timeout=0.2)
            await self.runner.setup()
            await web.TCPSite(self.runner, "127.0.0.1", PORT).start()
            ready.set()

        def run():
            asyncio.set_event_loop(self.loop)
            self.loop.create_task(up())
            self.loop.run_forever()
        threading.Thread(target=run, daemon=True).start()
        if not ready.wait(5): raise RuntimeError(f"port {PORT} is busy")
        return self

    def __exit__(self, *_):
        asyncio.run_coroutine_threadsafe(self.runner.cleanup(), self.loop).result(5)
        self.loop.call_soon_threadsafe(self.loop.stop)


class CDP:
    def __init__(self, url): self.ws, self.n = connect(url, max_size=None), 0

    def __call__(self, method, **params):
        self.n += 1
        self.ws.send(json.dumps({"id": self.n, "method": method, "params": params}))
        while True:
            m = json.loads(self.ws.recv(timeout=30))
            if m.get("id") == self.n:
                if "error" in m: raise RuntimeError(m["error"])
                return m["result"]

    def js(self, expr):
        r = self("Runtime.evaluate", expression=expr, awaitPromise=True, returnByValue=True)
        return r["result"].get("value", r.get("exceptionDetails"))


def windows_of(pid):
    """Every visible top-level window of one process: the prompt is a window of its own."""
    u, found = ctypes.windll.user32, []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(h, _):
        p = wintypes.DWORD()
        u.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid and u.IsWindowVisible(h):
            t, r = ctypes.create_unicode_buffer(300), wintypes.RECT()
            u.GetWindowTextW(h, t, 300)
            u.GetWindowRect(h, ctypes.byref(r))
            found.append({"title": t.value, "size": [r.right - r.left, r.bottom - r.top]})
        return True
    u.EnumWindows(each, 0)
    return found


PERMS = """Promise.all(['loopback-network','local-network','local-network-access'].map(n =>
  navigator.permissions.query({name:n}).then(r => [n, r.state], e => [n, 'no such name']))).then(Object.fromEntries)"""
START = """(() => { const t0 = performance.now(), done = (k) => (v) => { window[k] = {result: v, ms: Math.round(performance.now() - t0)}; };
  if (%(ws)s) { window.w = 'pending'; const s = new WebSocket('ws://127.0.0.1:%(port)d/ttic/v1'); s.onopen = () => done('w')('open'); s.onclose = (e) => window.w === 'pending' && done('w')('closed ' + e.code); }
  else { window.f = 'pending'; fetch('http://127.0.0.1:%(port)d/connect?name=t&page=p&try=%(n)s', {cache: '%(cache)s'}).then(r => r.json()).then(j => done('f')('answered ' + JSON.stringify(j)), e => done('f')('failed: ' + e.message)); } return 'started'; })()"""


class Browser:
    def __init__(self, url):
        self.prof = tempfile.mkdtemp(prefix="tt-prompt-")
        self.proc = subprocess.Popen([CHROME, f"--user-data-dir={self.prof}", "--remote-debugging-port=0", "--no-first-run", "--force-renderer-accessibility",
            "--no-default-browser-check", "--window-size=900,700", "--window-position=60,60", url])
        pf, end = pathlib.Path(self.prof) / "DevToolsActivePort", time.time() + 20
        while not (pf.exists() and pf.read_text().strip()):
            if time.time() > end: raise RuntimeError("Chrome did not start")
            time.sleep(.1)
        self.port = pf.read_text().split()[0]
        self.version = self.api("/json/version")["Browser"]
        self.br = CDP(self.api("/json/version")["webSocketDebuggerUrl"])
        while not (t := [x for x in self.api("/json") if x["type"] == "page" and x["url"].startswith(url)]): time.sleep(.1)
        self.page = CDP(t[0]["webSocketDebuggerUrl"])
        time.sleep(1.5)

    def api(self, p): return json.load(urllib.request.urlopen(f"http://127.0.0.1:{self.port}{p}"))

    def ask(self, ws, wait=6, n="1", cache="no-store"):
        """Start one request, wait, and say what the page, the permission, the windows and the server show."""
        seen = len(hits)
        self.page.js(START % {"ws": "true" if ws else "false", "port": PORT, "n": n, "cache": cache})
        time.sleep(wait)
        return {"asked_with": "WebSocket" if ws else "fetch /connect", "after_s": wait, "page_saw": self.page.js("window.w" if ws else "window.f"),
                "permissions": self.page.js(PERMS), "requests_that_arrived": hits[seen:], "chrome_windows": windows_of(self.proc.pid)}

    def grant(self, origin): self.br("Browser.grantPermissions", origin=origin, permissions=["loopbackNetwork"])

    def close(self):
        subprocess.run(["taskkill", "/PID", str(self.proc.pid), "/T", "/F"], capture_output=True)
        time.sleep(1)
        shutil.rmtree(self.prof, ignore_errors=True)


def part(name, url, steps):
    b = Browser(url)
    try:
        report["chrome"] = b.version
        r = {"origin": b.page.js("location.origin"), "permissions_before": b.page.js(PERMS)}
        steps(b, r)
        report[name] = r
    finally: b.close()


PUBLIC = "https://example.com/"
report = {"date": time.strftime("%Y-%m-%d")}


def prompt_words(pid):
    """Read the words on the prompt through Windows UI Automation. Nothing is pressed."""
    ps = f"""Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$r=[Windows.Automation.AutomationElement]::RootElement; $c=New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::ProcessIdProperty,{pid})
foreach($e in $r.FindAll('Subtree',$c)){{ if($e.Current.Name){{ $e.Current.ControlType.ProgrammaticName+': '+$e.Current.Name }} }}"""
    out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, encoding="utf-8", errors="replace").stdout
    names = list(dict.fromkeys(line.strip() for line in out.splitlines() if line.strip()))
    start = next((n for n, name in enumerate(names) if "wants to" in name), None)
    return [] if start is None else names[start:start + 8]


def no_host(b, r):
    r["windows_before_any_ask"] = windows_of(b.proc.pid)
    r["1_no_host_running"] = b.ask(False, 5)
    r["2_no_host_ask_again"] = b.ask(False, 3, "2")
    with Host():
        r["3_host_starts_ask_again"] = b.ask(False, 4, "3")
        b.grant("https://example.com")
        r["4_allowed_new_ask_no_reload"] = b.ask(False, 2, "4")


def first(ws):
    def steps(b, r):
        r["1_first_ask"] = b.ask(ws)
        r["words_on_the_prompt"] = prompt_words(b.proc.pid)
        r["2_same_ask_after_20_s"] = (time.sleep(12), b.page.js("window.w" if ws else "window.f"))[1]
        b.grant("https://example.com")
        time.sleep(2)
        r["3_the_waiting_ask_2_s_after_allow"] = b.page.js("window.w" if ws else "window.f")
        r["4_permissions_after_allow"] = b.page.js(PERMS)
        r["5_new_ask_no_reload"] = b.ask(ws, 2, "2")
        r["6_the_other_kind_no_reload"] = b.ask(not ws, 2)
        b.page("Page.reload")
        time.sleep(2)
        r["7_after_reload"] = b.ask(ws, 2)
    return steps


def local(b, r): r["fetch"], r["socket"] = b.ask(False, 2), b.ask(True, 2)


part("public_page_no_host", PUBLIC, no_host)
with Host():
    part("public_page_fetch_first", PUBLIC, first(False))
    part("public_page_socket_first", PUBLIC, first(True))
    part("page_on_this_computer", f"http://127.0.0.1:{PORT}/page", local)
text = json.dumps(report, indent=1)
if OUT:
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "prompt-test.json").write_text(text)
print(text)
