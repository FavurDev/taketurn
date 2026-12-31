"""Shows the built docs at the address they will have: python docs-site/serve.py, then http://127.0.0.1:8796/taketurn/"""

import functools
import os
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SITE = Path(__file__).parent / "site"


class Docs(SimpleHTTPRequestHandler):
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".md": "text/markdown; charset=utf-8",
    }

    def translate_path(self, path: str) -> str:
        return super().translate_path(path.removeprefix("/taketurn"))


ThreadingHTTPServer(
    ("127.0.0.1", int(os.environ.get("PORT", 8796))), functools.partial(Docs, directory=str(SITE))
).serve_forever()
