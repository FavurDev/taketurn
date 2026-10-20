"""Throwaway X11 sync server for R1 (not a product utility)."""

import functools
import http.server
import threading

Handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory="scripts")
srv = http.server.ThreadingHTTPServer(("0.0.0.0", 8123), Handler)
t = threading.Timer(300.0, srv.shutdown)
t.daemon = True
t.start()
print("SERVING 8123", flush=True)
srv.serve_forever()
