#!/usr/bin/env python3
"""Static site, CSP compliance, zero-third-party-asset, and link verifier for TitaniumOS.org."""

from __future__ import annotations

import re
import sys
from html.parser import HTMLParser
from pathlib import Path

SITE_ROOT = Path(__file__).resolve().parent.parent


class PageAuditor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.h1_count = 0
        self.in_title = False
        self.title_parts: list[str] = []
        self.meta_description = ""
        self.in_script = False
        self.inline_script_chars = 0
        self.inline_style_attrs = 0
        self.ids: set[str] = set()
        self.external_asset_refs: list[str] = []
        self.internal_refs: list[tuple[str, str]] = []
        self.missing_alt_imgs: int = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if "id" in attr_map and attr_map["id"]:
            self.ids.add(attr_map["id"])
        if "style" in attr_map:
            self.inline_style_attrs += 1

        if tag == "h1":
            self.h1_count += 1
        elif tag == "title":
            self.in_title = True
        elif tag == "meta":
            if (attr_map.get("name") or "").lower() == "description":
                self.meta_description = (attr_map.get("content") or "").strip()
        elif tag == "script":
            src = (attr_map.get("src") or "").strip()
            if src:
                if src.startswith(("http://", "https://", "//")):
                    self.external_asset_refs.append(f"<script src={src!r}>")
                else:
                    self.internal_refs.append(("script", src))
            else:
                self.in_script = True
        elif tag == "link":
            rel = (attr_map.get("rel") or "").lower()
            href = (attr_map.get("href") or "").strip()
            if href and any(r in rel for r in ("stylesheet", "icon")):
                if href.startswith(("http://", "https://", "//")):
                    self.external_asset_refs.append(f"<link rel={rel!r} href={href!r}>")
                else:
                    self.internal_refs.append(("link", href))
        elif tag == "img":
            src = (attr_map.get("src") or "").strip()
            alt = (attr_map.get("alt") or "").strip()
            if not alt:
                self.missing_alt_imgs += 1
            if src:
                if src.startswith(("http://", "https://", "//")):
                    self.external_asset_refs.append(f"<img src={src!r}>")
                else:
                    self.internal_refs.append(("img", src))
        elif tag == "a":
            href = (attr_map.get("href") or "").strip()
            if href and not href.startswith(("http://", "https://", "mailto:", "tel:")):
                self.internal_refs.append(("a", href))

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False
        elif tag == "script":
            self.in_script = False

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)
        if self.in_script and data.strip():
            self.inline_script_chars += len(data.strip())


def audit_html_and_links(errors: list[str]) -> None:
    html_files = sorted(SITE_ROOT.glob("*.html"))
    expected_pages = {
        "index.html",
        "features.html",
        "offutt.html",
        "rot.html",
        "install.html",
        "build.html",
        "faq.html",
    }
    found_names = {p.name for p in html_files}
    for missing in sorted(expected_pages - found_names):
        errors.append(f"Missing expected HTML page: {missing}")

    audits: dict[Path, PageAuditor] = {}
    for html_path in html_files:
        auditor = PageAuditor()
        auditor.feed(html_path.read_text(encoding="utf-8"))
        audits[html_path] = auditor

        rel = html_path.name
        title = "".join(auditor.title_parts).strip()
        if not title:
            errors.append(f"{rel}: empty <title>")
        if not auditor.meta_description:
            errors.append(f"{rel}: missing or empty <meta name='description'>")
        if auditor.h1_count != 1:
            errors.append(f"{rel}: expected exactly 1 <h1>, found {auditor.h1_count}")
        if auditor.inline_script_chars > 0:
            errors.append(f"{rel}: inline <script> content violates strict CSP")
        if auditor.inline_style_attrs > 0:
            errors.append(f"{rel}: {auditor.inline_style_attrs} inline style= attribute(s) violate strict CSP")
        if auditor.missing_alt_imgs > 0:
            errors.append(f"{rel}: {auditor.missing_alt_imgs} <img> element(s) missing non-empty alt attribute")
        for ext in auditor.external_asset_refs:
            errors.append(f"{rel}: third-party asset reference prohibited: {ext}")

    for html_path, auditor in audits.items():
        rel = html_path.name
        for tag, ref in auditor.internal_refs:
            target_part, _, fragment = ref.partition("#")
            if target_part == "":
                target_file = html_path
            else:
                target_file = (SITE_ROOT / target_part).resolve()
                if not target_file.exists():
                    errors.append(f"{rel}: broken {tag} target '{ref}'")
                    continue

            if fragment and target_file in audits:
                if fragment not in audits[target_file].ids:
                    errors.append(
                        f"{rel}: broken fragment '#{fragment}' in '{target_file.name}'"
                    )

    forbidden_stale_claims = (
        "offutt.titaniumos.org",
        "ptrace_scope = 3",
        "CONFIG_SEAL_METADATA=true",
        '"schema_version":1',
        '\\"schema_version\\":1',
    )
    for html_path in html_files:
        text = html_path.read_text(encoding="utf-8")
        for stale in forbidden_stale_claims:
            if stale in text:
                errors.append(f"{html_path.name}: contains stale drifted claim {stale!r}")


def audit_css(errors: list[str]) -> None:
    css_files = list((SITE_ROOT / "assets").rglob("*.css"))
    if not css_files:
        errors.append("Missing CSS files under assets/")
        return

    ext_url_re = re.compile(r"url\(\s*['\"]?\s*(https?:|//)", re.IGNORECASE)
    import_re = re.compile(r"@import\s+", re.IGNORECASE)

    for css in css_files:
        text = css.read_text(encoding="utf-8")
        if ext_url_re.search(text):
            errors.append(f"{css.name}: external url() prohibited by privacy policy")
        if import_re.search(text):
            errors.append(f"{css.name}: @import prohibited; use local stylesheet directly")


def audit_headers_and_metadata(errors: list[str]) -> None:
    headers_path = SITE_ROOT / "_headers"
    if not headers_path.is_file():
        errors.append("Missing _headers file")
    else:
        hdr = headers_path.read_text(encoding="utf-8")
        required_snippets = [
            "Content-Security-Policy: default-src 'none'",
            "script-src 'self'",
            "style-src 'self'",
            "Strict-Transport-Security:",
            "X-Content-Type-Options: nosniff",
            "X-Frame-Options: DENY",
            "Referrer-Policy: no-referrer",
        ]
        for snip in required_snippets:
            if snip not in hdr:
                errors.append(f"_headers missing required security header snippet: {snip}")

    for req_file in ("CNAME", "robots.txt", "sitemap.xml", ".well-known/security.txt", "LICENSE"):
        if not (SITE_ROOT / req_file).is_file():
            errors.append(f"Missing required metadata file: {req_file}")


def main() -> int:
    errors: list[str] = []
    audit_html_and_links(errors)
    audit_css(errors)
    audit_headers_and_metadata(errors)

    if errors:
        for err in errors:
            print(f"[FAIL] {err}", file=sys.stderr)
        print(f"Site verification failed with {len(errors)} error(s).", file=sys.stderr)
        return 1

    print(f"[OK] TitaniumOS.org verification passed ({len(list(SITE_ROOT.glob('*.html')))} pages, strict CSP, zero third-party assets, all internal links & anchors valid).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
