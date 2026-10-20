"""Throwaway R1 seed server: serves the workspace root over HTTP for container fetch."""

from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

srv = ThreadingHTTPServer(("0.0.0.0", 8765), SimpleHTTPRequestHandler)
print("SERVING 8765", flush=True)
srv.serve_forever()
