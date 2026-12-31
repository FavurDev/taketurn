"""What https://www.spawn.co/llms.txt says of agents' accounts, on the site of stub_sandbox.py. It is our reading of that page and not Spawn.

An account is made with a name alone, and its key is shown once. For a key there is a door: an address that signs one browser in, once, with its code
after the #. A browser with nobody in it goes through by itself. One that holds an account or a guest gets a page with a button first.
"""

import json
from urllib.parse import parse_qs, quote, urlsplit

from tests.stub_sandbox import FRAME, SITE

GAME = "/@x/plots"
DOOR = "/api/agent/v1/login-link/open"
PAGE = """<!doctype html><title>Sign in</title><button id=go>Sign in</button><script>
const go = async () => {
  const said = await fetch("/through", { method: "POST", body: new URLSearchParams(location.hash.slice(1)).get("code") });
  if (said.ok) location.replace(new URLSearchParams(location.search).get("next")); else document.title = "Used";
};
document.getElementById("go").onclick = go;
if (ALONE) go();
</script>"""


class Spawn:
    """Lives in the server of a Site. .url is its address."""

    def __init__(self, site, monkeypatch):
        self.url = site.url
        self.keys = {"sak_person": "grace"}  # each key, and whose it is
        self.agents: set[str] = set()
        self.codes: dict[str, str] = {}  # each code that nobody used yet, and whose door it opens
        self.doors: list[str] = []  # where each door led
        self.games: list[str] = []  # who opened the game: a name, guest, or nobody
        self.refuse: tuple[int, dict] | None = None  # the next answer of the API
        self.moved = ""  # the API sends every question to this address
        self.asked: list[tuple[str, str]] = []  # each question, and the key with it
        self.elsewhere = ""  # the door is at this site
        pages, its = site.server.RequestHandlerClass, self
        get = pages.do_GET

        def answer(self, status, body, kind="application/json", **more):
            data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
            self.send_response(status)
            for name, value in {"Content-Type": f"{kind}; charset=utf-8", "Content-Length": str(len(data)), "Cache-Control": "no-store", **more}.items():
                self.send_header(name.replace("_", "-"), value)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path, cookie = urlsplit(self.path).path, self.headers.get("Cookie", "")
            who = next((one[8:] for one in cookie.split("; ") if one.startswith("account=")), "guest" if "guest=" in cookie else "nobody")
            if path.startswith("/api/") and path != DOOR:
                return answer(self, *its.api(path, self.headers, {}))
            if path == DOOR:
                return answer(self, 200, PAGE.replace("ALONE", json.dumps(who == "nobody")), "text/html")
            if path == GAME:
                its.games.append(who)
                return answer(self, 200, SITE % FRAME.format("/game"), "text/html", **({"Set_Cookie": "guest=1; Max-Age=86400; Path=/"} if who == "nobody" else {}))
            return get(self)

        def do_POST(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
            if self.path == "/through":
                name = its.codes.pop(body, None)
                return answer(self, 200 if name else 410, {}, **({"Set_Cookie": f"account={name}; Max-Age=86400; HttpOnly; SameSite=Lax; Path=/"} if name else {}))
            status, said = its.api(self.path, self.headers, json.loads(body))
            return answer(self, status, said, **({"Location": its.moved} if status == 307 else {}))

        monkeypatch.setattr(pages, "do_GET", do_GET)
        monkeypatch.setattr(pages, "do_POST", do_POST, raising=False)

    def api(self, path: str, headers, given: dict) -> tuple[int, dict]:
        key = headers.get("Authorization", "").removeprefix("Bearer ")
        self.asked.append((path, key))
        if self.moved:
            return 307, {}
        if self.refuse:
            (status, said), self.refuse = self.refuse, None
            return status, said
        if path == "/api/agent/v1/signup":
            name = given["username"]
            if name in self.keys.values():
                return 409, {"error": "username_taken", "verdict": f"@@{name} is already a Spawn agent account."}
            self.agents.add(name)
            self.keys[key := f"sak_secret{len(self.keys)}"] = name
            return 200, {"username": name, "handle": f"@@{name}", "token": key}
        if not (name := self.keys.get(key)):
            return 401, {"error": "Agent token revoked", "code": "token_revoked"}
        if path == "/api/agent/v1/me":
            return 200, {"username": name, "handle": f"{'@@' if name in self.agents else '@'}{name}"}
        assert path == "/api/agent/v1/login-link", path
        code = f"sbk_once{len(self.doors)}"
        self.codes[code] = name
        self.doors.append(given["next"])
        return 200, {"url": f"{self.elsewhere or self.url}{DOOR}?next={quote(given['next'], safe='')}#code={code}&n=1", "expiresAt": "2027-01-01T00:00:00Z"}


def switches(path: str) -> dict:
    return {key: one[0] for key, one in parse_qs(urlsplit(path).query).items()}
