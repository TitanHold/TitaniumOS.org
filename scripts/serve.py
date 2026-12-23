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


def _has_control_chars(value: str) -> bool:
    """Return True if value contains ASCII control characters (including CR, LF, NUL)."""
    return any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value)


def _safe_redirect_location(raw_target: str) -> str | None:
    """Validate and percent-encode a root-relative .html redirect Location, or return None."""
    if _has_control_chars(raw_target) or raw_target.startswith("//"):
        return None
    parsed = urllib.parse.urlsplit(raw_target)
    if parsed.scheme or parsed.netloc:
        return None
    raw_path = parsed.path
    if not raw_path.startswith("/") or raw_path.startswith("//") or "\\" in raw_path:
        return None
    decoded_path = urllib.parse.unquote(raw_path)
    if (
        _has_control_chars(decoded_path)
        or decoded_path.startswith("//")
        or "\\" in decoded_path
        or not decoded_path.endswith(".html")
    ):
        return None
    parts = [part for part in decoded_path.split("/") if part]
    if any(part in (".", "..") for part in parts):
        return None
    if decoded_path == "/index.html":
        clean_path = "/"
    else:
        encoded_path = "/" + "/".join(urllib.parse.quote(part, safe="") for part in parts)
        clean_path = encoded_path[: -len(".html")]
    if not clean_path.startswith("/") or clean_path.startswith("//"):
        return None
    location = clean_path
    if parsed.query:
        decoded_query = urllib.parse.unquote(parsed.query)
        if _has_control_chars(decoded_query):
            return None
        safe_query = urllib.parse.quote(parsed.query, safe="=&%+-._~")
        location = f"{location}?{safe_query}"
    # Strip CR/LF explicitly as defense-in-depth against HTTP response splitting.
    location = location.replace("\r", "").replace("\n", "")
    return location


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
        if _has_control_chars(self.path) or self.path.startswith("//"):
            return self._send_404()
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.scheme or parsed.netloc or parsed.path.startswith("//"):
            return self._send_404()
        path = parsed.path
        if path != "/":
            direct = _safe_site_path(path)
            if direct is None:
                return self._send_404()
        else:
            direct = SITE_ROOT

        if path.endswith(".html"):
            target = _safe_redirect_location(self.path)
            if target is None:
                return self._send_404()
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
