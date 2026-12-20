#!/usr/bin/env python3
"""
Local preview server that mimics Cloudflare Pages routing: /faq serves faq.html,
/faq.html 308-redirects to /faq, and unknown paths get 404.html with status 404.
Usage: python3 scripts/serve.py [port]   (default 8080)
"""

from __future__ import annotations

import http.server
import io
import sys
import urllib.parse
from pathlib import Path

SITE_ROOT = Path(__file__).resolve().parent.parent.resolve()


def _safe_site_path(raw_path: str) -> Path | None:
    """Resolve a URL path strictly inside SITE_ROOT, or return None on traversal."""
    decoded = urllib.parse.unquote(raw_path)
    if "\\" in decoded or "\x00" in decoded:
        return None
    parts = [part for part in decoded.split("/") if part]
    if any(part in (".", "..") for part in parts):
        return None
    candidate = SITE_ROOT.joinpath(*parts).resolve()
    try:
        candidate.relative_to(SITE_ROOT)
    except ValueError:
        return None
    return candidate


class PagesLikeHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, directory=str(SITE_ROOT), **kwargs)

    def _send_404(self) -> io.BytesIO:
        body = (SITE_ROOT / "404.html").read_bytes()
        self.send_response(404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        return io.BytesIO(body)

    def send_head(self):  # noqa: D401
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        if path != "/":
            direct = _safe_site_path(path)
            if direct is None:
                return self._send_404()
        else:
            direct = SITE_ROOT

        if path.endswith(".html"):
            target = "/" if path == "/index.html" else path[: -len(".html")]
            if parsed.query:
                target = f"{target}?{parsed.query}"
            self.send_response(308)
            self.send_header("Location", target)
            self.end_headers()
            return None

        if path != "/":
            if not path.endswith("/") and "." not in Path(path).name:
                html_candidate = _safe_site_path(f"{path}.html")
                if html_candidate is not None and html_candidate.is_file():
                    self.path = f"{path}.html" + (f"?{parsed.query}" if parsed.query else "")
                    return super().send_head()
            if not direct.exists():
                return self._send_404()

        return super().send_head()


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
    print(f"Serving {SITE_ROOT} at http://127.0.0.1:{port}/ (Cloudflare Pages-style routing)")
    http.server.ThreadingHTTPServer(("127.0.0.1", port), PagesLikeHandler).serve_forever()
