"""Throwaway Task 6 helper: serve repo root over loopback briefly (not a product utility)."""

import http.server
import threading

Handler = http.server.SimpleHTTPRequestHandler
srv = http.server.HTTPServer(("127.0.0.1", 8123), Handler)
t = threading.Timer(150.0, srv.shutdown)
t.daemon = True
t.start()
print("SERVING 8123", flush=True)
srv.serve_forever()
