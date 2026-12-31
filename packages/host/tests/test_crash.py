"""The line of a crash in the game's own source. The map is made by Vite's own tool, so it is a real one."""

import base64
import json
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest

from taketurn_host.crash import _numbers, told
from taketurn_host.system import LocalServer

ROOT = Path(__file__).parents[2]  # packages/, where package.json and node_modules are
SOURCE = """interface Boss {
  name: string;
  health: number;
}

type Hit = { by: string; much: number };

export function strike(boss: Boss, hit: Hit): number {
  if (hit.much < 0) {
    throw new Error("a hit below zero");
  }
  return boss.health - hit.much;
}
"""


@pytest.fixture(scope="module")
def built():
    """What a dev server would send for SOURCE, and its map."""
    if not shutil.which("node") or not (ROOT / "node_modules" / "vite").is_dir():
        pytest.skip("needs Vite: run npm ci in packages/")
    code = ('const { transformWithEsbuild } = await import("vite"); let s = ""; for await (const c of process.stdin) s += c;'
            'const r = await transformWithEsbuild(s, "/src/boss.ts", { sourcemap: true, target: "es2022" });'
            'console.log(JSON.stringify({ code: r.code, map: r.map }));')
    done = subprocess.run(["node", "--input-type=module", "-e", code], input=SOURCE, capture_output=True, text=True,
                          cwd=ROOT, timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


@pytest.fixture
def server():
    files = {}

    class Serve(BaseHTTPRequestHandler):
        def do_GET(self):
            body = files.get(self.path.split("?")[0])
            self.send_response(200 if body is not None else 404)
            self.end_headers()
            self.wfile.write((body or "").encode())

        def log_message(self, *_):
            pass

    running = LocalServer(("127.0.0.1", 0), Serve)
    threading.Thread(target=running.serve_forever, daemon=True).start()
    yield files, f"http://127.0.0.1:{running.server_port}"
    running.shutdown()
    running.server_close()


def place(code: str) -> str:
    row, text = next((n, line) for n, line in enumerate(code.splitlines(), 1) if "throw" in line)
    return f"{row}:{text.index('new Error') + 1}"


@pytest.mark.parametrize("inline", [True, False])
def test_the_line_of_the_source(built, server, inline):
    files, origin = server
    text = json.dumps(built["map"])
    link = f"data:application/json;base64,{base64.b64encode(text.encode()).decode()}" if inline else "boss.ts.map"
    files["/src/boss.ts"], files["/src/boss.ts.map"] = f"{built['code'].split('//# source')[0]}\n//# sourceMappingURL={link}\n", text
    served = place(built["code"])
    real = place(SOURCE).split(":")[0]
    assert served.split(":")[0] != real, "the types are gone, so the line moved"
    crash = {"message": "no", "where": f"boss.ts:{served.split(':')[0]}", "at": f"{origin}/src/boss.ts?t=17:{served}", "step": 3}
    assert told(crash, origin) == {"message": "no", "where": f"boss.ts:{real}", "step": 3}


def test_a_line_we_cannot_find_stays(server):
    files, origin = server
    files["/plain.js"], files["/broken.js"] = "throw 1", "x\n//# sourceMappingURL=data:application/json;base64,e30="
    for at in (f"{origin}/plain.js:1:1", f"{origin}/broken.js:1:1", f"{origin}/none.js:1:1", "http://127.0.0.1:1/a.js:1:1", "?", None):
        assert told({"where": "a.js:1", "at": at}, origin) == {"where": "a.js:1"}
    assert told({"where": "a.js:1"}, origin) == {"where": "a.js:1"}


def test_another_server_is_never_asked(server):
    files, origin = server
    asked = f"{origin}/plain.js:1:1"
    assert told({"where": "a.js:1", "at": asked}, "http://localhost:5173") == {"where": "a.js:1"}


def test_the_numbers_of_a_map():
    assert _numbers("AAAA") == [0, 0, 0, 0] and _numbers("CADgB") == [1, 0, -1, 16]
