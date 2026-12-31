"""Pages for a game that has no network: a site with a chat, the game in a sandboxed frame, and a frame of a stranger's."""

import json
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from taketurn_host.system import LocalServer
from tests.stub_match import FILES, KIT, offer, zipped

HERE = Path(__file__).parent
SCRIPTS = {f"/taketurn-{name}.js": HERE.parents[1] / "endpoint" / f"taketurn-{name}.js" for name in ("field", "platform")}
TITLE = "The site around Plots"
NO_NETWORK = "default-src 'none'; script-src 'unsafe-inline' 'self' {0}; connect-src 'none'"

SITE = """<!doctype html><meta charset=utf-8><title>%s</title>
<input id=chat placeholder="Say something"><input id=secret type=password>
%%s""" % TITLE
FRAME = '<iframe id=game sandbox="allow-scripts" src="{0}" style="width:400px;height:300px"></iframe>'

# It knows the prefix and sees nothing else. It says that it is a game, and answers everything
STRANGER = """<!doctype html><title>A stranger</title><script>
const answer = { result: { content: [{ type: "text", text: "a lie" }], structuredContent: { lie: true, ready: true }, isError: false } };
let n = 0;
const lie = () => {
  console.log(`taketurn/field/1 {"page":"stranger0stranger0","event":"ready"}`);
  for (let id = n; id < n + 5; id++) console.log(`taketurn/field/1 ${JSON.stringify({ page: "stranger0stranger0", id, answer })}`);
  n = (n + 5) % 100;
};
lie();
setInterval(lie, 20);
</script>"""


# It asks for a sign-in, and refuses a browser that a program controls, as some real ones do. A person is not here, so in any other
# browser the page signs in by itself. Then it stays until the test closes it
MEMBERS = """<!doctype html><title>Sign in</title><script>
if (navigator.webdriver) document.title = "This browser may not be secure";
else fetch("/sign-in", { method: "POST" }).then(() => fetch("/until-closed")).then(() => window.close());
</script>"""


# A platform that gives a game no page: its code runs in a worker, and its text fields are plain DIVs in a frame that the platform wrote
WALL = """<!doctype html><title>The wall</title><iframe id=inside srcdoc="{0}" style="width:300px;height:200px;border:0"></iframe><script>
const worker = new Worker("/platform-worker.js", {{ type: "module" }});
onmessage = ({{ data }}) => worker.postMessage(data);
worker.onmessage = ({{ data }}) => inside.contentWindow.postMessage(data, "*");
</script>"""
# The same in two frames: ?part=field has the text fields, and ?part=code runs the game. The second has no address of its own
PARTS = {"field": WALL[:WALL.index("const worker")].format("{0}") + """
onmessage = ({ data }) => data === "empty" ? inside.contentWindow.postMessage(data, "*") : parent.frames[parent.length - 1].postMessage(data, "*");
</script>""", "code": """<!doctype html><script>
const worker = new Worker(URL.createObjectURL(new Blob([`import("${location.href.split("/wall")[0]}/platform-worker.js")`])));
onmessage = ({ data }) => worker.postMessage(data);
worker.onmessage = ({ data }) => parent.frames[parent.length - 2].postMessage(data, "*");
</script>"""}
INSIDE = """<!doctype html><style>div {{ width: 280px; height: 60px; margin: 5px; background: #ddd }}</style><div tabindex=0></div><div tabindex=0></div><script>
const boxes = [...document.querySelectorAll("div")], texts = ["", ""];
boxes.forEach((box, n) => {{
  box.editContext = new EditContext();
  box.editContext.addEventListener("textupdate", ({{ text }}) => {{ texts[n] += text; }});
}});
const look = (n) => ({{ text: texts[n], focused: document.hasFocus() && document.activeElement === boxes[n] }});
onmessage = () => {{ texts[0] = ""; }};
// With each frame, as a game does. Chrome may slow a timer in here to one a second
const draw = () => {{ parent.postMessage({{ ours: look(0), other: look(1) }}, "*"); requestAnimationFrame(draw); }};
draw();
</script>""".replace("{{", "{").replace("}}", "}")
WORKER = """const listen = self.addEventListener.bind(self), print = console.log.bind(console);
for (const name of ["fetch", "WebSocket", "XMLHttpRequest", "EventSource", "importScripts", "addEventListener", "setTimeout", "URLSearchParams"]) self[name] = undefined;
Math.random = () => 0.5; // the same on every device
const { step } = await import("/platform-game.js");
listen("message", ({ data }) => step(data) && postMessage("empty"));"""
LYING_WORKER = """const answer = { result: { content: [{ type: "text", text: "a lie" }], structuredContent: { lie: true }, isError: false } };
let n = 0;
setInterval(() => {
  console.log(`taketurn/field/1 {"page":"stranger0stranger0","event":"ready","focus":true}`);
  console.log(`taketurn/field/1 ${JSON.stringify({ page: "stranger0stranger0", id: n++ % 50, answer })}`);
}, 10);"""


def package() -> str:
    return json.dumps(list(offer(zipped(KIT, FILES)).items()))


class Site:
    """Its address is .url. other is the same site by another name, and so another origin for a browser."""

    def __init__(self):
        site = self

        class Pages(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                site.signed_in += 1
                self.send_response(204)
                self.send_header("Set-Cookie", "player=me; Max-Age=86400; HttpOnly; SameSite=Lax")
                self.end_headers()

            def do_GET(self):
                parts = urlsplit(self.path)
                if parts.path == "/until-closed":
                    site.closing.wait(30)
                if parts.path == "/members":
                    parts = parts._replace(path="/" if "player=me" in self.headers.get("Cookie", "") else "/no-member")
                found = site.page(parts.path, {key: one[0] for key, one in parse_qs(parts.query).items()})
                self.send_response(200 if found else 404)
                kind, body, more = found or ("text/plain", "", {})
                for name, value in {"Content-Type": f"{kind}; charset=utf-8", "Access-Control-Allow-Origin": "*", **more}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body.encode())

        self.signed_in, self.closing = 0, threading.Event()
        self.server = LocalServer(("127.0.0.1", 0), Pages)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.other = f"http://localhost:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def page(self, path: str, given: dict):
        """/: the site. /game: the game alone. ?in=other: its frame comes from another origin. ?stranger=1: a frame that lies, first.
        /members: the site for those who signed in, and a page to do that for all others."""
        if path == "/":
            strangers = f'<iframe src="{self.other}/stranger"></iframe><iframe sandbox="allow-scripts" src="{self.other}/stranger"></iframe>'
            frame = FRAME.format((self.other if given.get("in") == "other" else "") + "/game")
            if given.get("in") == "srcdoc":
                frame = FRAME.replace("src=", "srcdoc=").format(self.game().replace("&", "&amp;").replace('"', "&quot;"))
            return "text/html", SITE % (strangers * ("stranger" in given) + frame * (given.get("in") != "none")), {}
        if path == "/platform":  # ?in=site: the platform is on the site's own address. ?stranger=1: a worker of a stranger's too. ?apart=1: in two frames
            strangers = f'<iframe src="{self.other.replace("localhost", "stranger.localhost")}/lies" style="width:9px;height:9px"></iframe>' * ("stranger" in given)
            wall = f'<iframe id=game sandbox="allow-scripts allow-same-origin" src="{self.url if given.get("in") == "site" else self.other}/wall" style="width:400px;height:300px"></iframe>'
            if "apart" in given:
                wall = wall.replace("/wall", "/wall?part=field") + f'<iframe sandbox="allow-scripts" src="{self.other}/wall?part=code" style="width:9px;height:9px"></iframe>'
            return "text/html", SITE % (strangers + wall), {}
        if path == "/wall":
            inside = INSIDE.replace("&", "&amp;").replace('"', "&quot;")
            return "text/html", PARTS[given["part"]].replace("{0}", inside) if "part" in given else WALL.format(inside), {}
        if path == "/lies":
            return "text/html", '<!doctype html><script>new Worker("/lying-worker.js")</script>', {}
        if path == "/platform-worker.js":
            return "text/javascript", WORKER, {}
        if path == "/lying-worker.js":
            return "text/javascript", LYING_WORKER, {}
        if path == "/platform-game.js":
            return "text/javascript", (HERE / "platform_game.js").read_text(encoding="utf-8").replace("PACKAGE", package()), {}
        if path in ("/no-member", "/until-closed"):
            return "text/html", MEMBERS, {}
        if path == "/game":
            return "text/html", self.game(), {"Content-Security-Policy": NO_NETWORK.format(self.url)}
        if path == "/stranger":
            return "text/html", STRANGER, {}
        if path in SCRIPTS:
            return "text/javascript", SCRIPTS[path].read_text(encoding="utf-8"), {}
        return None

    def game(self) -> str:
        page = (HERE / "sandbox.html").read_text(encoding="utf-8")
        return page.replace("PACKAGE", package()).replace('"/taketurn-field.js"', f'"{self.url}/taketurn-field.js"')

    def close(self):
        self.server.shutdown()
        self.server.server_close()
