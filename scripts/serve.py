#!/usr/bin/env python3
"""
Local preview server that mimics Cloudflare Pages routing: /faq serves faq.html,
/faq.html 308-redirects to /faq, and unknown paths get 404.html with status 404.
Usage: python3 scripts/serve.py [port]   (default 8080)
"""

from __future__ import annotations

import http.server
import sys
from pathlib import Path

SITE_ROOT = Path(__file__).resolve().parent.parent


class PagesLikeHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, directory=str(SITE_ROOT), **kwargs)

    def send_head(self):  # noqa: D401
        path = self.path.split("?", 1)[0].split("#", 1)[0]
        if path.endswith(".html"):
            target = "/" if path == "/index.html" else path[: -len(".html")]
            self.send_response(308)
            self.send_header("Location", target)
            self.end_headers()
            return None
        if path != "/" and "." not in Path(path).name and (SITE_ROOT / f"{path.lstrip('/')}.html").is_file():
            self.path = f"{path}.html"
        elif path != "/" and not (SITE_ROOT / path.lstrip("/")).exists():
            body = (SITE_ROOT / "404.html").read_bytes()
            self.send_response(404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return None
        return super().send_head()


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    print(f"Serving {SITE_ROOT} at http://127.0.0.1:{port}/ (Cloudflare Pages-style routing)")
    http.server.ThreadingHTTPServer(("127.0.0.1", port), PagesLikeHandler).serve_forever()
