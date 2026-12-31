"""A site where players have accounts, with a game that dials the host. Two sites, when it is asked under its two names."""

import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from taketurn_host.system import LocalServer

ENDPOINT = Path(__file__).parents[2] / "endpoint" / "taketurn-endpoint.js"

# It knows who plays, what it saved in the browser, and where the keyboard goes. Its foot is red, so a picture shows where the page ends
GAME = """<!doctype html><title>Coins</title><style>html, body { height: 100%; margin: 0; background: #123456 }
footer { position: fixed; bottom: 0; height: 40px; width: 100%; background: #f00 }</style><footer></footer><script type="module">
import { connectTakeTurn } from "/taketurn-endpoint.js";
const who = WHO, game = { coins: Number(localStorage.coins ?? 0), keys: [], sent: 0 };
addEventListener("keydown", (one) => game.keys.push(one.key));
window.game = game;
connectTakeTurn({
  name: "Coins", version: "1",
  state: () => ({ who, coins: game.coins, keys: [...game.keys], sent: game.sent, over: false }),
  actions: {
    take: { about: "Take a coin. The browser keeps it", run: () => { localStorage.coins = ++game.coins; return { coins: game.coins }; } },
    count: { about: "Count one", run: () => ({ sent: ++game.sent }) },
  },
  tools: { reset: { about: "Start again", run: () => { game.sent = 0; } } },
});
</script>"""
PLAIN = "<!doctype html><title>{0}</title><body>{0}"


class Home:
    """Its address is .url, and .other is the same site by another name, and so another one for a browser. Paths:
    /game: play, as a guest or as who signed in. /login: a page for signing in. /in?for=60: signed in for that many seconds, or for
    this session alone without it, and back to the game. /out: signed out. /away: to the other site, and it sends back to /in."""

    def __init__(self):
        home = self

        class Pages(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def do_GET(self):
                parts = urlsplit(self.path)
                given = {key: one[0] for key, one in parse_qs(parts.query).items()}
                home.asked.append(parts.path)
                status, body, more = home.page(parts.path, given, self.headers)
                data = body.encode()
                self.send_response(status)
                for name, value in {"Content-Type": "text/html; charset=utf-8", "Content-Length": str(len(data)), "Cache-Control": "no-store", **more}.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(data)

        self.asked: list[str] = []
        self.agents: set[str] = set()
        self.valid = {"me"}  # the accounts whose sign-in still counts
        class Server(LocalServer):
            def handle_error(self, *_):
                pass  # a browser that closes drops its connections

        self.server = Server(("127.0.0.1", 0), Pages)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        self.other = f"http://localhost:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def page(self, path: str, given: dict, headers) -> tuple[int, str, dict]:
        back = {"Location": f"{self.url}/game?taketurn=1&taketurn_port={given.get('port', '')}"}
        if path == "/taketurn-endpoint.js":
            return 200, ENDPOINT.read_text(encoding="utf-8"), {"Content-Type": "text/javascript"}
        if path in ("/game", "/another/game", "/lost"):
            self.agents.add(headers.get("User-Agent", ""))
            who = headers.get("Cookie", "").partition("player=")[2].partition(";")[0]
            return 404 if path == "/lost" else 200, GAME.replace("WHO", f'"{who}"' if who in self.valid else "null"), {}
        if path == "/in":
            lasts = f"; Max-Age={given['for']}" if "for" in given else ""
            return 302, "", {**back, "Set-Cookie": f"player=me; Path=/; HttpOnly; SameSite=Lax{lasts}"}
        if path == "/out":
            return 302, "", {**back, "Set-Cookie": "player=; Path=/; Max-Age=0"}
        if path == "/away":
            return 302, "", {"Location": f"{self.other}/provider?port={given.get('port', '')}"}
        if path in ("/login", "/provider", "/plain"):
            return 200, PLAIN.format(path[1:]), {}
        return 404, PLAIN.format("nothing here"), {}

    def close(self):
        self.server.shutdown()
        self.server.server_close()
