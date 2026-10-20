"""Throwaway localhost probe for R1 (not a product utility)."""

import urllib.request

for url in ["http://127.0.0.1:8123/x11_sync.tar", "http://localhost:8123/"]:
    try:
        with urllib.request.urlopen(url, timeout=5) as r:
            print(url, "->", r.status, r.headers.get("Content-Length"))
    except Exception as e:
        print(url, "FAIL:", type(e).__name__, e)
