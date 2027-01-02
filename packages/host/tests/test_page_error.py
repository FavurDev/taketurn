"""The page's own error, when a game does not connect. A real Chrome with no window."""

import threading
from http.server import ThreadingHTTPServer

import pytest

from taketurn_host.export import page_error
from tools.stage import Quiet


@pytest.fixture
def page():
    class One(Quiet):
        text = ""

        def do_GET(self):
            self.send_response(200 if self.path == "/" else 404)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(self.text.encode())

    server = ThreadingHTTPServer(("127.0.0.1", 0), One)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield One, f"http://127.0.0.1:{server.server_address[1]}/"
    server.shutdown()


@pytest.mark.chrome
@pytest.mark.parametrize("text, says", [
    ("<script type=module>start(); let world = {}; function start() { world.x = 1 }</script>", "before initialization"),
    ("<script type=module src=gone.js></script>", "gone.js did not load"),
    ("<script type=module>await Promise.reject(new Error('no level 3'))</script>", "no level 3"),
])
def test_the_first_error_of_a_page(page, text, says):
    page[0].text = text
    assert says in page_error(page[1])
