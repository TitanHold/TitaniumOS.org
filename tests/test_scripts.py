#!/usr/bin/env python3
"""Unit and regression tests for TitaniumOS.org verification, preview server, and IndexNow scripts."""

from __future__ import annotations

import http.client
import http.server
import importlib.util
import shutil
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_module(name: str, rel_path: str):
    spec = importlib.util.spec_from_file_location(name, REPO_ROOT / rel_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


verify_site = _load_module("verify_site", "scripts/verify-site.py")
serve_mod = _load_module("serve_mod", "scripts/serve.py")
indexnow_mod = _load_module("indexnow_mod", "scripts/submit_indexnow.py")


class _QuietPagesHandler(serve_mod.PagesLikeHandler):
    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return


class TestVerifySite(unittest.TestCase):
    def _make_minimal_site(self, tmpdir: Path) -> Path:
        shutil.copy2(REPO_ROOT / "_headers", tmpdir / "_headers")
        shutil.copy2(REPO_ROOT / "README.md", tmpdir / "README.md")
        for req in ("CNAME", "robots.txt", "sitemap.xml", "llms.txt", "llms-full.txt", "LICENSE"):
            shutil.copy2(REPO_ROOT / req, tmpdir / req)
        (tmpdir / ".well-known").mkdir(parents=True)
        shutil.copy2(REPO_ROOT / ".well-known/security.txt", tmpdir / ".well-known/security.txt")
        shutil.copy2(REPO_ROOT / ".well-known/mta-sts.txt", tmpdir / ".well-known/mta-sts.txt")
        (tmpdir / "assets/img").mkdir(parents=True)
        shutil.copy2(REPO_ROOT / "assets/img/og-card.png", tmpdir / "assets/img/og-card.png")
        shutil.copy2(
            REPO_ROOT / "assets/img/apple-touch-icon.png",
            tmpdir / "assets/img/apple-touch-icon.png",
        )
        key_files = [p for p in REPO_ROOT.glob("*.txt") if len(p.stem) == 32]
        self.assertEqual(len(key_files), 1)
        shutil.copy2(key_files[0], tmpdir / key_files[0].name)
        (tmpdir / ".github/workflows").mkdir(parents=True)
        shutil.copy2(
            REPO_ROOT / ".github/workflows/deploy.yml",
            tmpdir / ".github/workflows/deploy.yml",
        )
        return tmpdir

    def test_live_repo_headers_and_metadata_pass(self) -> None:
        errors: list[str] = []
        verify_site.audit_headers_and_metadata(errors)
        self.assertEqual(errors, [])

    def test_readme_csp_drift_is_detected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = self._make_minimal_site(Path(td))
            readme = root / "README.md"
            readme.write_text(
                readme.read_text(encoding="utf-8").replace(
                    "upgrade-insecure-requests", "default-src 'self'"
                ),
                encoding="utf-8",
            )
            errors: list[str] = []
            with mock.patch.object(verify_site, "SITE_ROOT", root):
                verify_site.audit_headers_and_metadata(errors)
            self.assertTrue(
                any("does not match Strict CSP documented in README.md" in e for e in errors),
                f"Expected README CSP mismatch error, got: {errors}",
            )

    def test_readme_missing_csp_line_is_detected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = self._make_minimal_site(Path(td))
            (root / "README.md").write_text("# TitaniumOS.org\n", encoding="utf-8")
            errors: list[str] = []
            with mock.patch.object(verify_site, "SITE_ROOT", root):
                verify_site.audit_headers_and_metadata(errors)
            self.assertTrue(
                any("missing parseable Strict CSP" in e for e in errors),
                f"Expected missing README CSP error, got: {errors}",
            )

    def test_invalid_mta_sts_is_detected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = self._make_minimal_site(Path(td))
            (root / ".well-known/mta-sts.txt").write_text(
                "version: STSv0\nmode: broken\nmax_age: 0\n",
                encoding="utf-8",
            )
            errors: list[str] = []
            with mock.patch.object(verify_site, "SITE_ROOT", root):
                verify_site.audit_headers_and_metadata(errors)
            self.assertTrue(any("version: STSv1" in e for e in errors), errors)
            self.assertTrue(any("mode:" in e for e in errors), errors)
            self.assertTrue(any("mx:" in e for e in errors), errors)
            self.assertTrue(any("max_age:" in e for e in errors), errors)

    def test_indexnow_key_content_mismatch_is_detected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = self._make_minimal_site(Path(td))
            key_file = next(p for p in root.glob("*.txt") if len(p.stem) == 32)
            key_file.write_text("0" * 32, encoding="utf-8")
            errors: list[str] = []
            with mock.patch.object(verify_site, "SITE_ROOT", root):
                verify_site.audit_headers_and_metadata(errors)
            self.assertTrue(
                any("does not match filename stem" in e for e in errors),
                f"Expected IndexNow key mismatch error, got: {errors}",
            )

    def test_inline_event_handler_and_traversal_rejected(self) -> None:
        auditor = verify_site.PageAuditor()
        auditor.feed('<button onclick="alert(1)">Go</button>')
        auditor.close()
        self.assertEqual(len(auditor.inline_event_attrs), 1)
        self.assertEqual(auditor.inline_event_attrs[0][2], "onclick")
        self.assertIsNone(verify_site.resolve_internal_path("/../README.md"))
        self.assertIsNone(verify_site.resolve_internal_path("/%2e%2e/index"))

    def test_audit_css_requires_code_overflow_wrap(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            css_dir = root / "assets" / "css"
            css_dir.mkdir(parents=True)
            (css_dir / "titanium.css").write_text("code { font-size: 0.9em; }\n", encoding="utf-8")
            errors: list[str] = []
            with mock.patch.object(verify_site, "SITE_ROOT", root):
                verify_site.audit_css(errors)
            self.assertTrue(
                any("overflow-wrap: anywhere" in e for e in errors),
                f"Expected missing overflow-wrap error, got: {errors}",
            )


class TestServePreview(unittest.TestCase):
    server: http.server.ThreadingHTTPServer
    thread: threading.Thread
    port: int

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _QuietPagesHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def _request(self, method: str, path: str) -> tuple[int, dict[str, str], bytes]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path)
            resp = conn.getresponse()
            body = resp.read()
            headers = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, headers, body
        finally:
            conn.close()

    def test_extensionless_and_well_known_routes(self) -> None:
        status, _, body = self._request("GET", "/faq")
        self.assertEqual(status, 200)
        self.assertIn(b"Frequently Asked Questions", body)

        status, _, body = self._request("GET", "/.well-known/mta-sts.txt")
        self.assertEqual(status, 200)
        self.assertIn(b"version: STSv1", body)

    def test_html_redirects_preserve_query_string(self) -> None:
        status, headers, _ = self._request("GET", "/faq.html")
        self.assertEqual(status, 308)
        self.assertEqual(headers.get("location"), "/faq")

        status, headers, _ = self._request("GET", "/faq.html?section=pqc")
        self.assertEqual(status, 308)
        self.assertEqual(headers.get("location"), "/faq?section=pqc")

        status, headers, _ = self._request("GET", "/index.html?v=1")
        self.assertEqual(status, 308)
        self.assertEqual(headers.get("location"), "/?v=1")

    def test_get_404_returns_custom_page(self) -> None:
        status, headers, body = self._request("GET", "/no-such-page")
        self.assertEqual(status, 404)
        self.assertIn("text/html", headers.get("content-type", ""))
        self.assertIn(b"Page not found.", body)

    def test_head_404_sends_zero_body_bytes_on_wire(self) -> None:
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as sock:
            sock.sendall(
                b"HEAD /no-such-page HTTP/1.1\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n"
            )
            chunks: list[bytes] = []
            while True:
                data = sock.recv(4096)
                if not data:
                    break
                chunks.append(data)
        raw = b"".join(chunks)
        header_block, sep, body = raw.partition(b"\r\n\r\n")
        self.assertEqual(sep, b"\r\n\r\n")
        self.assertIn(b"404 Not Found", header_block)
        self.assertEqual(len(body), 0, f"HEAD 404 must not transmit body bytes, got {len(body)}")

    def test_path_traversal_returns_404(self) -> None:
        for bad_path in ("/../README.md", "/%2e%2e/index", "/..%5cindex", "/../faq.html"):
            status, _, _ = self._request("GET", bad_path)
            self.assertEqual(status, 404, f"Expected 404 for {bad_path}, got {status}")

    def test_redirect_rejects_crlf_header_injection_and_open_redirects(self) -> None:
        bad_targets = (
            "/faq.html\r\nX-Injected: evil",
            "/faq.html\nSet-Cookie: a=1",
            "/faq.html?a=1\r\nX-Injected: evil",
            "/faq.html%0d%0aX-Injected:evil",
            "/faq.html?a=1%0d%0aX-Injected:evil",
            "//evil.example/faq.html",
            "///evil.example/faq.html",
            "/%2f/evil.example/faq.html",
            "/\\evil.example/faq.html",
            "/%5cevil.example/faq.html",
            "https://evil.example/faq.html",
        )
        for bad in bad_targets:
            self.assertIsNone(
                serve_mod._safe_redirect_location(bad),
                f"Expected _safe_redirect_location to reject {bad!r}",
            )

        # Verify live HTTP server rejects encoded-slash, backslash, and encoded-CRLF targets with 404.
        for wire_path in (
            "/%2f/evil.example/faq.html",
            "/%5cevil.example/faq.html",
            "/faq.html%0d%0aX-Injected:evil",
            "/faq.html?a=1%0d%0aX-Injected:evil",
        ):
            status, headers, _ = self._request("GET", wire_path)
            self.assertEqual(status, 404, f"Expected 404 for {wire_path!r}, got {status}")
            self.assertNotIn("location", headers)
            self.assertNotIn("x-injected", headers)

        # Protocol-relative request targets must never emit a protocol-relative Location header.
        for proto_rel in ("//evil.example/faq.html", "///evil.example/faq.html"):
            status, headers, _ = self._request("GET", proto_rel)
            self.assertIn(status, (308, 404))
            loc = headers.get("location", "")
            self.assertFalse(
                loc.startswith("//"),
                f"Protocol-relative Location emitted for {proto_rel!r}: {loc!r}",
            )

        # Valid .html targets still produce properly encoded root-relative Location values.
        self.assertEqual(serve_mod._safe_redirect_location("/faq.html"), "/faq")
        self.assertEqual(serve_mod._safe_redirect_location("/index.html?v=1"), "/?v=1")
        self.assertEqual(
            serve_mod._safe_redirect_location("/faq.html?section=pqc"),
            "/faq?section=pqc",
        )


class TestSubmitIndexNow(unittest.TestCase):
    def test_load_key_valid_and_invalid(self) -> None:
        key_file = next(p for p in REPO_ROOT.glob("*.txt") if len(p.stem) == 32)
        self.assertEqual(indexnow_mod.load_key(key_file), key_file.stem)

        with tempfile.TemporaryDirectory() as td:
            bad_name = Path(td) / "wrongname.txt"
            bad_name.write_text("a" * 32, encoding="utf-8")
            with self.assertRaises(ValueError):
                indexnow_mod.load_key(bad_name)

            bad_hex = Path(td) / ("g" * 32 + ".txt")
            bad_hex.write_text("g" * 32, encoding="utf-8")
            with self.assertRaises(ValueError):
                indexnow_mod.load_key(bad_hex)

    def test_load_sitemap_urls_and_exclusions(self) -> None:
        urls = indexnow_mod.load_sitemap_urls(REPO_ROOT / "sitemap.xml", "titaniumos.org", [])
        self.assertEqual(len(urls), 7)
        self.assertIn("https://titaniumos.org/faq", urls)

        filtered = indexnow_mod.load_sitemap_urls(
            REPO_ROOT / "sitemap.xml", "titaniumos.org", ["/faq"]
        )
        self.assertEqual(len(filtered), 6)
        self.assertNotIn("https://titaniumos.org/faq", filtered)

    def test_submit_with_retries_backoff_and_non_retryable(self) -> None:
        calls: list[int] = []

        def fake_submit_recover(endpoint, payload, timeout):
            calls.append(1)
            return (429, "rate limited") if len(calls) == 1 else (200, "ok")

        with mock.patch.object(indexnow_mod, "submit", side_effect=fake_submit_recover), mock.patch.object(
            indexnow_mod.time, "sleep"
        ) as mock_sleep:
            status, text = indexnow_mod.submit_with_retries(
                "https://example.invalid", {}, 5.0, retries=2, retry_delay=1.0
            )
        self.assertEqual((status, text), (200, "ok"))
        self.assertEqual(len(calls), 2)
        mock_sleep.assert_called_once_with(1.0)

        calls.clear()

        def fake_submit_bad_request(endpoint, payload, timeout):
            calls.append(1)
            return (400, "bad payload")

        with mock.patch.object(indexnow_mod, "submit", side_effect=fake_submit_bad_request), mock.patch.object(
            indexnow_mod.time, "sleep"
        ) as mock_sleep:
            status, _ = indexnow_mod.submit_with_retries(
                "https://example.invalid", {}, 5.0, retries=2, retry_delay=1.0
            )
        self.assertEqual(status, 400)
        self.assertEqual(len(calls), 1)
        mock_sleep.assert_not_called()

    def test_endpoint_validation_no_redirect_and_closes_http_error(self) -> None:
        import io
        import urllib.error

        for bad in (
            "http://api.indexnow.org/indexnow",
            "file:///etc/passwd",
            "https://evil.example/indexnow",
            "https://user:pass@api.indexnow.org/indexnow",
        ):
            with self.assertRaises(ValueError, msg=bad):
                indexnow_mod.validate_endpoint(bad)
        self.assertIsNone(
            indexnow_mod._NoRedirectHandler().redirect_request(None, None, 307, "Temp", {}, "https://evil.example/")
        )
        closed = {"flag": False}

        class TrackingHTTPError(urllib.error.HTTPError):
            def close(self) -> None:
                closed["flag"] = True
                super().close()

        err = TrackingHTTPError("https://api.indexnow.org/indexnow", 503, "Busy", hdrs=None, fp=io.BytesIO(b"busy"))
        fake_opener = mock.Mock()
        fake_opener.open.side_effect = err
        with mock.patch.object(indexnow_mod, "_build_opener", return_value=fake_opener):
            status, body = indexnow_mod.submit("https://api.indexnow.org/indexnow", {"host": "titaniumos.org"}, 5.0)
        self.assertEqual((status, body), (503, "busy"))
        self.assertTrue(closed["flag"])


if __name__ == "__main__":
    unittest.main()
