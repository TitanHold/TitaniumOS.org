#!/usr/bin/env python3
"""Static site, CSP/COEP compliance, accessibility, SVG, sitemap, and link verifier for TitaniumOS.org."""

from __future__ import annotations

import json
import re
import sys
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote

SITE_ROOT = Path(__file__).resolve().parent.parent

EXPECTED_PAGES = (
    "index.html",
    "features.html",
    "offutt.html",
    "rot.html",
    "install.html",
    "build.html",
    "faq.html",
)

# Cloudflare Pages serves /<page>.html at the extensionless URL /<page> (and 308-redirects the
# .html form), so canonicals, og:url, the sitemap and internal links all use extensionless URLs.
SITE_ORIGIN = "https://titaniumos.org"
NOT_FOUND_PAGE = "404.html"
OG_IMAGE_PATH = "assets/img/og-card.png"


def page_url(page: str) -> str:
    """index.html -> '/', faq.html -> '/faq'."""
    return "/" if page == "index.html" else "/" + page[: -len(".html")]


EXPECTED_URLS = tuple(page_url(p) for p in EXPECTED_PAGES)


def resolve_internal_path(path: str) -> Path | None:
    """Map a root-relative URL path to the file Cloudflare Pages would serve, or None."""
    if not path.startswith("/"):
        return None
    root_resolved = SITE_ROOT.resolve()
    if path == "/":
        idx = SITE_ROOT / "index.html"
        return idx if idx.is_file() else None
    rel = unquote(path).lstrip("/")
    direct = SITE_ROOT / rel
    try:
        direct_resolved = direct.resolve()
        if not direct_resolved.is_relative_to(root_resolved):
            return None
    except (OSError, ValueError):
        return None
    if direct_resolved.is_file():
        return direct_resolved
    if not rel.endswith("/") and "." not in Path(rel).name:
        html = SITE_ROOT / f"{rel}.html"
        try:
            html_resolved = html.resolve()
            if html_resolved.is_relative_to(root_resolved) and html_resolved.is_file():
                return html_resolved
        except (OSError, ValueError):
            return None
    return None

VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)


class PageAuditor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.h1_count = 0
        self.in_title = False
        self.title_parts: list[str] = []
        self.meta_description = ""
        self.canonical_urls: list[str] = []
        self.og_meta: dict[str, str] = {}
        self.duplicate_og_props: list[str] = []
        self.in_script = False
        self.inline_script_chars = 0
        self.in_json_ld = False
        self.json_ld_buf: list[str] = []
        self.json_ld_errors: list[str] = []
        self.json_ld_count = 0
        self.inline_style_attrs = 0
        self.inline_event_attrs: list[tuple[int, str, str]] = []
        self.ids: set[str] = set()
        self.duplicate_ids: list[str] = []
        self.external_asset_refs: list[str] = []
        self.internal_refs: list[tuple[str, str]] = []
        self.missing_alt_imgs: int = 0

        self.tag_stack: list[tuple[str, int]] = []
        self.tag_errors: list[str] = []

        self.in_nav = False
        self.nav_links: list[tuple[str, str | None]] = []
        self.in_footer = False
        self.footer_links: list[str] = []

        self.table_wraps: list[tuple[int, str]] = []
        self.table_accessibility_errors: list[str] = []
        self.caption_ids: set[str] = set()

        self._table_stack: list[dict[str, object]] = []
        self._row_stack: list[dict[str, object]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        lineno = self.getpos()[0]
        attr_map = dict(attrs)

        if tag_l not in VOID_TAGS:
            self.tag_stack.append((tag_l, lineno))

        el_id = (attr_map.get("id") or "").strip()
        if el_id:
            if el_id in self.ids:
                self.duplicate_ids.append(f"#{el_id} (line {lineno})")
            self.ids.add(el_id)

        for attr_name, _ in attrs:
            attr_l = attr_name.lower()
            if attr_l == "style":
                self.inline_style_attrs += 1
            elif attr_l.startswith("on") and len(attr_l) > 2:
                self.inline_event_attrs.append((lineno, tag_l, attr_l))

        classes = set((attr_map.get("class") or "").split())

        if tag_l == "h1":
            self.h1_count += 1
        elif tag_l == "title":
            self.in_title = True
        elif tag_l == "meta":
            name = (attr_map.get("name") or "").lower()
            prop = (attr_map.get("property") or "").lower()
            content = (attr_map.get("content") or "").strip()
            if name == "description":
                self.meta_description = content
            elif prop.startswith("og:"):
                if prop in self.og_meta:
                    self.duplicate_og_props.append(prop)
                self.og_meta[prop] = content
        elif tag_l == "script":
            src = (attr_map.get("src") or "").strip()
            stype = (attr_map.get("type") or "").strip().lower()
            if src:
                if src.startswith(("http://", "https://", "//")):
                    self.external_asset_refs.append(f"<script src={src!r}>")
                else:
                    self.internal_refs.append(("script", src))
            elif stype == "application/ld+json" and set(attr_map.keys()) == {"type"}:
                self.in_json_ld = True
                self.json_ld_buf = []
                self.json_ld_count += 1
            else:
                self.in_script = True
        elif tag_l == "link":
            rel = (attr_map.get("rel") or "").lower()
            rel_tokens = set(rel.split())
            href = (attr_map.get("href") or "").strip()
            if "canonical" in rel_tokens:
                self.canonical_urls.append(href)
            if href and any(r in rel for r in ("stylesheet", "icon")):
                if href.startswith(("http://", "https://", "//")):
                    self.external_asset_refs.append(f"<link rel={rel!r} href={href!r}>")
                else:
                    self.internal_refs.append(("link", href))
        elif tag_l == "img":
            src = (attr_map.get("src") or "").strip()
            alt = (attr_map.get("alt") or "").strip()
            if not alt:
                self.missing_alt_imgs += 1
            if src:
                if src.startswith(("http://", "https://", "//")):
                    self.external_asset_refs.append(f"<img src={src!r}>")
                else:
                    self.internal_refs.append(("img", src))
        elif tag_l == "a":
            href = (attr_map.get("href") or "").strip()
            if href and not href.startswith(("http://", "https://", "mailto:", "tel:")):
                self.internal_refs.append(("a", href))
            if self.in_nav:
                self.nav_links.append((href, attr_map.get("aria-current")))
            if self.in_footer:
                self.footer_links.append(href)
        elif tag_l == "nav" and el_id == "primary-nav":
            self.in_nav = True
        elif tag_l == "footer":
            self.in_footer = True
        elif tag_l == "div" and "table-wrap" in classes:
            if attr_map.get("tabindex") != "0":
                self.table_accessibility_errors.append(
                    f"line {lineno}: .table-wrap missing tabindex='0'"
                )
            if attr_map.get("role") != "region":
                self.table_accessibility_errors.append(
                    f"line {lineno}: .table-wrap missing role='region'"
                )
            labelledby = (attr_map.get("aria-labelledby") or "").strip()
            if not labelledby:
                self.table_accessibility_errors.append(
                    f"line {lineno}: .table-wrap missing aria-labelledby"
                )
            self.table_wraps.append((lineno, labelledby))
        elif tag_l == "table":
            self._table_stack.append(
                {
                    "line": lineno,
                    "has_caption": False,
                    "section": "",
                }
            )
        elif tag_l == "caption":
            if self._table_stack:
                self._table_stack[-1]["has_caption"] = True
                if "sr-only" not in classes:
                    self.table_accessibility_errors.append(
                        f"line {lineno}: <caption> missing class='sr-only'"
                    )
                if el_id:
                    self.caption_ids.add(el_id)
        elif tag_l in ("thead", "tbody", "tfoot"):
            if self._table_stack:
                self._table_stack[-1]["section"] = tag_l
        elif tag_l == "tr":
            section = str(self._table_stack[-1]["section"]) if self._table_stack else ""
            self._row_stack.append(
                {
                    "line": lineno,
                    "section": section,
                    "has_row_th": False,
                }
            )
        elif tag_l == "th":
            if self._row_stack:
                section = str(self._row_stack[-1]["section"])
                scope = (attr_map.get("scope") or "").strip()
                if section == "tbody" and scope == "row":
                    self._row_stack[-1]["has_row_th"] = True
                elif section == "thead" and scope != "col":
                    self.table_accessibility_errors.append(
                        f"line {lineno}: <thead> <th> missing scope='col'"
                    )

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag_l = tag.lower()
        if tag_l in VOID_TAGS:
            self.handle_starttag(tag, attrs)
        else:
            lineno = self.getpos()[0]
            self.tag_errors.append(f"line {lineno}: non-void tag <{tag_l}/> cannot be self-closing in HTML5")

    def handle_endtag(self, tag: str) -> None:
        tag_l = tag.lower()
        lineno = self.getpos()[0]

        if tag_l in VOID_TAGS:
            self.tag_errors.append(f"line {lineno}: unexpected closing tag </{tag_l}> for void element")
            return

        if not self.tag_stack:
            self.tag_errors.append(f"line {lineno}: unexpected closing tag </{tag_l}> with empty stack")
            return

        if self.tag_stack[-1][0] == tag_l:
            self.tag_stack.pop()
        else:
            match_idx = None
            for idx in range(len(self.tag_stack) - 1, -1, -1):
                if self.tag_stack[idx][0] == tag_l:
                    match_idx = idx
                    break
            if match_idx is None:
                self.tag_errors.append(
                    f"line {lineno}: unexpected closing tag </{tag_l}> (open: <{self.tag_stack[-1][0]}> from line {self.tag_stack[-1][1]})"
                )
            else:
                unclosed = self.tag_stack[match_idx + 1 :]
                for utag, uline in reversed(unclosed):
                    self.tag_errors.append(f"line {uline}: unclosed <{utag}> before </{tag_l}> on line {lineno}")
                del self.tag_stack[match_idx:]

        if tag_l == "title":
            self.in_title = False
        elif tag_l == "script":
            if self.in_json_ld:
                raw_ld = "".join(self.json_ld_buf).strip()
                try:
                    parsed = json.loads(raw_ld)
                    if not isinstance(parsed, dict) or "@context" not in parsed:
                        self.json_ld_errors.append(f"line {lineno}: JSON-LD block missing @context object")
                except json.JSONDecodeError as exc:
                    self.json_ld_errors.append(f"line {lineno}: invalid JSON-LD: {exc}")
                self.in_json_ld = False
                self.json_ld_buf = []
            self.in_script = False
        elif tag_l == "nav":
            self.in_nav = False
        elif tag_l == "footer":
            self.in_footer = False
        elif tag_l == "tr":
            if self._row_stack:
                row = self._row_stack.pop()
                if row["section"] == "tbody" and not row["has_row_th"]:
                    self.table_accessibility_errors.append(
                        f"line {row['line']}: <tbody> <tr> missing <th scope='row'>"
                    )
        elif tag_l in ("thead", "tbody", "tfoot"):
            if self._table_stack:
                self._table_stack[-1]["section"] = ""
        elif tag_l == "table":
            if self._table_stack:
                tbl = self._table_stack.pop()
                if not tbl["has_caption"]:
                    self.table_accessibility_errors.append(
                        f"line {tbl['line']}: <table> missing <caption class='sr-only'>"
                    )

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title_parts.append(data)
        if self.in_script and data.strip():
            self.inline_script_chars += len(data.strip())
        if self.in_json_ld:
            self.json_ld_buf.append(data)


def audit_html_and_links(errors: list[str]) -> tuple[set[str], dict[str, str]]:
    html_files = sorted(SITE_ROOT.glob("*.html"))
    expected_set = set(EXPECTED_PAGES)
    found_names = {p.name for p in html_files}
    for missing in sorted(expected_set - found_names):
        errors.append(f"Missing expected HTML page: {missing}")

    audits: dict[Path, PageAuditor] = {}
    page_canonicals: dict[str, str] = {}
    if NOT_FOUND_PAGE not in found_names:
        errors.append(f"Missing {NOT_FOUND_PAGE}: without it Cloudflare Pages serves index.html with HTTP 200 for unknown paths")
    for html_path in html_files:
        raw_bytes = html_path.read_bytes()
        rel = html_path.name
        is_404 = rel == NOT_FOUND_PAGE
        if raw_bytes.startswith(b"\xef\xbb\xbf"):
            errors.append(f"{rel}: UTF-8 BOM is prohibited")
        text = raw_bytes.decode("utf-8")

        auditor = PageAuditor()
        auditor.feed(text)
        auditor.close()
        audits[html_path] = auditor

        for utag, uline in auditor.tag_stack:
            auditor.tag_errors.append(f"line {uline}: unclosed <{utag}> at EOF")
        for terr in auditor.tag_errors:
            errors.append(f"{rel}: HTML tag error: {terr}")
        for dup in auditor.duplicate_ids:
            errors.append(f"{rel}: duplicate id attribute {dup}")

        title = "".join(auditor.title_parts).strip()
        if not title:
            errors.append(f"{rel}: empty <title>")
        if not auditor.meta_description:
            errors.append(f"{rel}: missing or empty <meta name='description'>")

        canonical = ""
        if is_404:
            if "noindex" not in text:
                errors.append(f"{rel}: 404 page must carry <meta name='robots' content='noindex'>")
            if auditor.canonical_urls:
                errors.append(f"{rel}: 404 page must not declare a canonical URL")
        elif len(auditor.canonical_urls) == 0:
            errors.append(f"{rel}: missing <link rel='canonical'>")
        elif len(auditor.canonical_urls) > 1:
            errors.append(f"{rel}: multiple <link rel='canonical'> elements found")
        else:
            canonical = auditor.canonical_urls[0]
            if not canonical:
                errors.append(f"{rel}: empty <link rel='canonical'> href")
            else:
                page_canonicals[rel] = canonical
                expected_canonical = SITE_ORIGIN + page_url(rel)
                if canonical != expected_canonical:
                    errors.append(f"{rel}: canonical {canonical!r} should be the extensionless URL {expected_canonical!r}")

        for dup_og in auditor.duplicate_og_props:
            errors.append(f"{rel}: duplicate Open Graph meta property '{dup_og}'")

        if is_404:
            pass
        elif auditor.og_meta.get("og:type") != "website":
            errors.append(f"{rel}: missing or invalid <meta property='og:type' content='website'>")
        og_title = auditor.og_meta.get("og:title", "")
        if is_404:
            pass
        elif not og_title:
            errors.append(f"{rel}: missing or empty <meta property='og:title'>")
        elif title and og_title != title:
            errors.append(f"{rel}: og:title {og_title!r} does not match <title> {title!r}")
        og_desc = auditor.og_meta.get("og:description", "")
        if is_404:
            pass
        elif not og_desc:
            errors.append(f"{rel}: missing or empty <meta property='og:description'>")
        elif auditor.meta_description and og_desc != auditor.meta_description:
            errors.append(f"{rel}: og:description does not match <meta name='description'>")
        og_url = auditor.og_meta.get("og:url", "")
        if is_404:
            pass
        elif not og_url:
            errors.append(f"{rel}: missing or empty <meta property='og:url'>")
        elif canonical and og_url != canonical:
            errors.append(f"{rel}: og:url {og_url!r} does not match canonical {canonical!r}")
        if not is_404:
            og_image = auditor.og_meta.get("og:image", "")
            if og_image != f"{SITE_ORIGIN}/{OG_IMAGE_PATH}":
                errors.append(f"{rel}: og:image should be {SITE_ORIGIN}/{OG_IMAGE_PATH}, got {og_image!r}")
            if 'name="twitter:card" content="summary_large_image"' not in text:
                errors.append(f"{rel}: missing <meta name='twitter:card' content='summary_large_image'>")

        if auditor.h1_count != 1:
            errors.append(f"{rel}: expected exactly 1 <h1>, found {auditor.h1_count}")
        if auditor.inline_script_chars > 0:
            errors.append(f"{rel}: inline <script> content violates strict CSP")
        for ld_err in auditor.json_ld_errors:
            errors.append(f"{rel}: {ld_err}")
        if not is_404 and auditor.json_ld_count == 0:
            errors.append(f"{rel}: missing <script type='application/ld+json'> structured data")
        if auditor.inline_style_attrs > 0:
            errors.append(f"{rel}: {auditor.inline_style_attrs} inline style= attribute(s) violate strict CSP")
        for ev_line, ev_tag, ev_attr in auditor.inline_event_attrs:
            errors.append(f"{rel}:{ev_line}: inline event handler '{ev_attr}' on <{ev_tag}> violates strict CSP")
        if auditor.missing_alt_imgs > 0:
            errors.append(f"{rel}: {auditor.missing_alt_imgs} <img> element(s) missing non-empty alt attribute")
        for ext in auditor.external_asset_refs:
            errors.append(f"{rel}: third-party asset reference prohibited: {ext}")

        for aerr in auditor.table_accessibility_errors:
            errors.append(f"{rel}: table accessibility error: {aerr}")
        for lineno, labelledby in auditor.table_wraps:
            if labelledby and labelledby not in auditor.ids:
                errors.append(
                    f"{rel}: line {lineno}: .table-wrap aria-labelledby='{labelledby}' references missing id"
                )
            elif labelledby and labelledby not in auditor.caption_ids:
                errors.append(
                    f"{rel}: line {lineno}: .table-wrap aria-labelledby='{labelledby}' should reference a <caption> id"
                )

        nav_hrefs = [href for href, _ in auditor.nav_links]
        if nav_hrefs != list(EXPECTED_URLS):
            errors.append(
                f"{rel}: primary nav links {nav_hrefs} do not match expected {list(EXPECTED_URLS)}"
            )
        active_nav = [href for href, cur in auditor.nav_links if cur == "page"]
        expected_active = [] if is_404 else [page_url(rel)]
        if active_nav != expected_active:
            errors.append(
                f"{rel}: expected aria-current='page' on {expected_active}, got {active_nav}"
            )

        footer_set = set(auditor.footer_links)
        for req_footer in (*EXPECTED_URLS, "/.well-known/security.txt"):
            if req_footer not in footer_set:
                errors.append(f"{rel}: footer missing standardized link '{req_footer}'")

    for html_path, auditor in audits.items():
        rel = html_path.name
        for tag, ref in auditor.internal_refs:
            target_part, _, fragment = ref.partition("#")
            target_part = target_part.partition("?")[0]
            if target_part == "":
                target_file = html_path
            else:
                if not target_part.startswith("/"):
                    # Relative refs break under deeper URLs (and Pages' fallback), so require root-relative.
                    errors.append(f"{rel}: {tag} target '{ref}' must be root-relative (start with '/')")
                    continue
                if target_part.endswith(".html"):
                    errors.append(f"{rel}: {tag} target '{ref}' should use the extensionless URL")
                resolved = resolve_internal_path(target_part)
                if resolved is None:
                    errors.append(f"{rel}: broken {tag} target '{ref}'")
                    continue
                target_file = resolved.resolve()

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
        "four-patch",
        "five-patch",
        "11-patch",
        "12-patch",
        "12-Patch",
        "0001-0005",
        "0001\u20130005",
        "0001-0011",
        "0001\u20130011",
        "0001-0012",
        "0001\u20130012",
        "<code>0001</code>&ndash;<code>0012</code>",
        "--bits 2048",
        "rsa-bits 2048",
        "hardened_malloc-13-r2",
        "cloudflareinsights.com",
        "allow_gaia_auth_factors_",
        "content_settings_default_provider.cc",
        "CHROMEOS_RELEASE_NAME=TitaniumOS",
        "/etc/update_engine.conf",
        "< 15 ms",
        "<15 ms",
        "&lt;15 ms",
        "&lt; 15 ms",
    )
    hm_crosvm_re = re.compile(
        r"(?:hardened_malloc|hardened-malloc)[^.<]{0,300}\bcrosvm\b|"
        r"\bcrosvm\b[^.<]{0,300}(?:hardened_malloc|hardened-malloc)",
        re.IGNORECASE | re.DOTALL,
    )
    for text_path in [*html_files, *(SITE_ROOT / p for p in ("llms.txt", "llms-full.txt") if (SITE_ROOT / p).is_file())]:
        text = text_path.read_text(encoding="utf-8")
        for stale in forbidden_stale_claims:
            if stale in text:
                errors.append(f"{text_path.name}: contains stale drifted claim {stale!r}")
        if text_path.suffix == ".html":
            plain_text = re.sub(r"<[^>]+>", " ", text)
            for para in re.split(r"\n\s*\n", plain_text):
                if hm_crosvm_re.search(para):
                    errors.append(
                        f"{text_path.name}: stale claim associating 'crosvm' with hardened_malloc daemon preload"
                    )

    return found_names, page_canonicals


def audit_svgs(errors: list[str]) -> None:
    svg_files = sorted((SITE_ROOT / "assets").rglob("*.svg"))
    if not svg_files:
        errors.append("Missing SVG files under assets/")
        return

    ext_url_re = re.compile(r"(?:https?://|//|javascript:|data:text/html)", re.IGNORECASE)
    for svg_path in svg_files:
        raw_bytes = svg_path.read_bytes()
        rel = svg_path.relative_to(SITE_ROOT).as_posix()
        if raw_bytes.startswith(b"\xef\xbb\xbf"):
            errors.append(f"{rel}: UTF-8 BOM is prohibited")
        text = raw_bytes.decode("utf-8")

        try:
            root = ET.fromstring(text)
        except ET.ParseError as exc:
            errors.append(f"{rel}: invalid SVG XML: {exc}")
            continue

        if root.tag not in ("svg", "{http://www.w3.org/2000/svg}svg"):
            errors.append(f"{rel}: unexpected SVG root tag '{root.tag}'")

        for elem in root.iter():
            local_tag = elem.tag.rsplit("}", 1)[-1].lower()
            if local_tag in ("script", "foreignobject"):
                errors.append(f"{rel}: prohibited SVG element <{local_tag}>")
            if local_tag == "style" and elem.text and ext_url_re.search(elem.text):
                errors.append(f"{rel}: external URL prohibited inside SVG <style>")
            for k, v in elem.attrib.items():
                attr_local = k.rsplit("}", 1)[-1].lower()
                if attr_local.startswith("on"):
                    errors.append(f"{rel}: prohibited SVG event handler attribute '{attr_local}'")
                if ext_url_re.search(v):
                    errors.append(f"{rel}: external or active URL prohibited in SVG attribute '{k}={v!r}'")

        css_url_re = re.compile(r"url\(\s*['\"]?\s*(?:https?:|//|javascript:)", re.IGNORECASE)
        if css_url_re.search(text):
            errors.append(f"{rel}: external url() reference prohibited inside SVG")


def audit_sitemap(
    found_html_names: set[str], page_canonicals: dict[str, str], errors: list[str]
) -> None:
    sitemap_path = SITE_ROOT / "sitemap.xml"
    if not sitemap_path.is_file():
        errors.append("Missing sitemap.xml")
        return

    raw_bytes = sitemap_path.read_bytes()
    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        errors.append("sitemap.xml: UTF-8 BOM is prohibited")
    text = raw_bytes.decode("utf-8")

    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        errors.append(f"sitemap.xml: invalid XML: {exc}")
        return

    ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    loc_nodes = root.findall(".//sm:loc", ns) or root.findall(".//loc")
    sitemap_pages: list[str] = []
    sitemap_urls: dict[str, str] = {}
    prefix = "https://titaniumos.org/"
    for node in loc_nodes:
        loc = (node.text or "").strip()
        if not loc.startswith(prefix):
            errors.append(f"sitemap.xml: unexpected <loc> URL '{loc}' (expected '{prefix}...')")
            continue
        slug = loc[len(prefix) :]
        resolved = resolve_internal_path("/" + slug)
        page = resolved.name if resolved is not None and resolved.suffix == ".html" else slug
        sitemap_pages.append(page)
        sitemap_urls[page] = loc

    if len(sitemap_pages) != len(set(sitemap_pages)):
        errors.append("sitemap.xml: duplicate <loc> entries detected")

    sitemap_set = set(sitemap_pages)
    if NOT_FOUND_PAGE in sitemap_set:
        errors.append(f"sitemap.xml: must not list {NOT_FOUND_PAGE}")
    for missing in sorted(found_html_names - sitemap_set - {NOT_FOUND_PAGE}):
        errors.append(f"sitemap.xml: missing HTML page '{missing}'")
    for extra in sorted(sitemap_set - found_html_names):
        errors.append(f"sitemap.xml: lists non-existent HTML page '{extra}'")

    for page, canonical in sorted(page_canonicals.items()):
        expected_loc = sitemap_urls.get(page)
        if expected_loc and canonical != expected_loc:
            errors.append(
                f"{page}: canonical '{canonical}' does not match sitemap.xml <loc> '{expected_loc}'"
            )


def audit_css(errors: list[str]) -> None:
    css_files = list((SITE_ROOT / "assets").rglob("*.css"))
    if not css_files:
        errors.append("Missing CSS files under assets/")
        return

    ext_url_re = re.compile(r"url\(\s*['\"]?\s*(https?:|//)", re.IGNORECASE)
    import_re = re.compile(r"@import\s+", re.IGNORECASE)

    for css in css_files:
        raw_bytes = css.read_bytes()
        if raw_bytes.startswith(b"\xef\xbb\xbf"):
            errors.append(f"{css.name}: UTF-8 BOM is prohibited")
        text = raw_bytes.decode("utf-8")
        if ext_url_re.search(text):
            errors.append(f"{css.name}: external url() prohibited by privacy policy")
        if import_re.search(text):
            errors.append(f"{css.name}: @import prohibited; use local stylesheet directly")
        if css.name == "titanium.css":
            code_block = re.search(r"(?ms)^code\s*\{([^}]*)\}", text)
            if not code_block or "overflow-wrap: anywhere" not in code_block.group(1):
                errors.append(
                    "titanium.css: inline `code` rule must include `overflow-wrap: anywhere` to prevent mobile horizontal overflow"
                )


def audit_headers_and_metadata(errors: list[str]) -> None:
    headers_path = SITE_ROOT / "_headers"
    readme_path = SITE_ROOT / "README.md"
    if not headers_path.is_file():
        errors.append("Missing _headers file")
    else:
        hdr_bytes = headers_path.read_bytes()
        if hdr_bytes.startswith(b"\xef\xbb\xbf"):
            errors.append("_headers: UTF-8 BOM is prohibited")
        hdr = hdr_bytes.decode("utf-8")
        required_snippets = [
            "Content-Security-Policy: default-src 'none'",
            "script-src 'self'",
            "script-src-attr 'none'",
            "style-src 'self'",
            "style-src-attr 'none'",
            "img-src 'self'",
            "font-src 'self'",
            "connect-src 'self'",
            "object-src 'none'",
            "Strict-Transport-Security:",
            "X-Content-Type-Options: nosniff",
            "X-Frame-Options: DENY",
            "Referrer-Policy: no-referrer",
            "Cross-Origin-Embedder-Policy: require-corp",
            "/llms.txt",
            "/llms-full.txt",
        ]
        for snip in required_snippets:
            if snip not in hdr:
                errors.append(f"_headers missing required security header snippet: {snip}")

        csp_match = re.search(r"^\s*Content-Security-Policy:\s*(.+)$", hdr, re.MULTILINE)
        if not csp_match:
            errors.append("_headers missing Content-Security-Policy directive line")
        else:
            csp_val = csp_match.group(1).strip()
            has_coep_req = "Cross-Origin-Embedder-Policy: require-corp" in hdr
            readme_txt = readme_path.read_text(encoding="utf-8") if readme_path.is_file() else ""
            zero_analytics_claim = (
                "Zero third-party assets" in readme_txt
                or "No external fonts, analytics" in readme_txt
            )
            if has_coep_req or zero_analytics_claim:
                # Allow only Cloudflare Pages cookieless Web Analytics (which serves CORP: cross-origin).
                allowed_cf = (
                    csp_val
                    .replace("https://static.cloudflareinsights.com", "")
                    .replace("https://cloudflareinsights.com", "")
                )
                third_party_re = re.compile(
                    r"(?:https?://|//|\*|\'unsafe-inline\'|\'unsafe-eval\'|"
                    r"google-analytics\.com|googletagmanager\.com|plausible\.io)",
                    re.IGNORECASE,
                )
                for bad in third_party_re.findall(allowed_cf):
                    errors.append(
                        f"_headers CSP conflict with COEP/privacy policy: prohibited token {bad!r} in CSP"
                    )
            if readme_txt:
                readme_csp = re.search(r"Strict CSP \(`_headers`\)\*{0,2}:\s*`([^`]+)`", readme_txt)
                if not readme_csp:
                    errors.append(
                        "README.md missing parseable Strict CSP (`_headers`) documentation line"
                    )
                elif readme_csp.group(1).strip() != csp_val:
                    errors.append(
                        "_headers Content-Security-Policy does not match Strict CSP documented in README.md"
                    )

        assets_block = re.search(
            r"(?ms)^/assets/\*\s*\n((?:[ \t]+\S[^\n]*\n?)*)",
            hdr,
        )
        if assets_block:
            assets_headers = assets_block.group(1)
            cc_match = re.search(r"^\s*Cache-Control:\s*(.+)$", assets_headers, re.MULTILINE | re.IGNORECASE)
            if cc_match and re.search(r"\bimmutable\b", cc_match.group(1), re.IGNORECASE):
                hashed_asset_re = re.compile(r"[.-][0-9a-f]{8,}\.[a-z0-9]+$", re.IGNORECASE)
                unhashed_refs: list[str] = []
                for html_path in sorted(SITE_ROOT.glob("*.html")):
                    auditor = PageAuditor()
                    auditor.feed(html_path.read_text(encoding="utf-8"))
                    auditor.close()
                    for _, ref in auditor.internal_refs:
                        clean_ref = ref.partition("#")[0].partition("?")[0].lstrip("/")
                        if clean_ref.startswith("assets/") and not hashed_asset_re.search(clean_ref):
                            if clean_ref not in unhashed_refs:
                                unhashed_refs.append(clean_ref)
                if unhashed_refs:
                    sample = ", ".join(unhashed_refs[:3])
                    errors.append(
                        f"_headers /assets/* Cache-Control must not use 'immutable' with unhashed HTML asset refs ({sample})"
                    )

    for req_file in (
        "CNAME",
        "robots.txt",
        "sitemap.xml",
        "llms.txt",
        "llms-full.txt",
        ".well-known/security.txt",
        ".well-known/mta-sts.txt",
        "LICENSE",
        OG_IMAGE_PATH,
        "assets/img/apple-touch-icon.png",
    ):
        if not (SITE_ROOT / req_file).is_file():
            errors.append(f"Missing required metadata file: {req_file}")

    security_txt_path = SITE_ROOT / ".well-known/security.txt"
    if security_txt_path.is_file():
        sec_txt = security_txt_path.read_text(encoding="utf-8")
        if f"Canonical: {SITE_ORIGIN}/.well-known/security.txt" not in sec_txt:
            errors.append(".well-known/security.txt missing canonical URL entry")
        if not re.search(r"^Contact:\s*\S+", sec_txt, re.MULTILINE):
            errors.append(".well-known/security.txt missing Contact field")
        if not re.search(r"^Expires:\s*\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\s*$", sec_txt, re.MULTILINE):
            errors.append(".well-known/security.txt missing valid UTC RFC 3339 Expires field")

    mta_sts_path = SITE_ROOT / ".well-known/mta-sts.txt"
    if mta_sts_path.is_file():
        sts_lines = [line.strip() for line in mta_sts_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        if "version: STSv1" not in sts_lines:
            errors.append(".well-known/mta-sts.txt missing 'version: STSv1'")
        if not any(re.fullmatch(r"mode:\s*(?:testing|enforce|none)", ln) for ln in sts_lines):
            errors.append(".well-known/mta-sts.txt missing valid 'mode:' (testing|enforce|none)")
        if not any(re.fullmatch(r"mx:\s*[a-z0-9*.-]+", ln, re.IGNORECASE) for ln in sts_lines):
            errors.append(".well-known/mta-sts.txt missing at least one 'mx:' host entry")
        max_age_matches = [re.fullmatch(r"max_age:\s*(\d+)", ln) for ln in sts_lines]
        max_ages = [int(m.group(1)) for m in max_age_matches if m]
        if not max_ages or max_ages[0] <= 0:
            errors.append(".well-known/mta-sts.txt missing positive integer 'max_age:'")

    indexnow_keys = sorted(
        p for p in SITE_ROOT.glob("*.txt") if re.fullmatch(r"[a-f0-9]{32}", p.stem)
    )
    if len(indexnow_keys) != 1:
        errors.append(
            f"Expected exactly 1 root 32-hex IndexNow key file (<key>.txt), found {len(indexnow_keys)}"
        )
    else:
        key_file = indexnow_keys[0]
        key_val = key_file.read_text(encoding="utf-8").strip()
        if key_val != key_file.stem:
            errors.append(
                f"IndexNow key file {key_file.name} content does not match filename stem"
            )
        deploy_yml = SITE_ROOT / ".github/workflows/deploy.yml"
        if deploy_yml.is_file():
            deploy_txt = deploy_yml.read_text(encoding="utf-8")
            for required_staged in (key_file.name, ".well-known/mta-sts.txt"):
                if required_staged not in deploy_txt:
                    errors.append(
                        f".github/workflows/deploy.yml missing staging entry for {required_staged}"
                    )


def audit_protected_titles_and_encoding(errors: list[str]) -> None:
    text_exts = {".html", ".md", ".svg", ".js", ".css", ".txt", ".xml", ".yml", ".yaml"}
    paolucci_near_eng = re.compile(
        r"(?:paolucci.{0,180}\bengineers?\b|\bengineers?\b.{0,180}paolucci)",
        re.IGNORECASE | re.DOTALL,
    )
    title_eng = re.compile(
        r"\b(?:software|systems|security|hardware|firmware|lead|principal|staff|chief)\s+engineers?\b",
        re.IGNORECASE,
    )
    for path in sorted(SITE_ROOT.rglob("*")):
        if not path.is_file() or ".git" in path.parts:
            continue
        if path.suffix.lower() not in text_exts and path.name != "_headers":
            continue
        rel = path.relative_to(SITE_ROOT).as_posix()
        raw = path.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf"):
            errors.append(f"{rel}: UTF-8 BOM is prohibited")
        txt = raw.decode("utf-8")
        plain = re.sub(r"<[^>]+>", " ", txt)
        if paolucci_near_eng.search(plain):
            errors.append(f"{rel}: protected title violation ('engineer' near Paolucci)")
        if title_eng.search(plain):
            errors.append(f"{rel}: prohibited compound title containing 'engineer'")


def main() -> int:
    errors: list[str] = []
    found_html_names, page_canonicals = audit_html_and_links(errors)
    audit_svgs(errors)
    audit_sitemap(found_html_names, page_canonicals, errors)
    audit_css(errors)
    audit_headers_and_metadata(errors)
    audit_protected_titles_and_encoding(errors)

    if errors:
        for err in errors:
            print(f"[FAIL] {err}", file=sys.stderr)
        print(f"Site verification failed with {len(errors)} error(s).", file=sys.stderr)
        return 1

    print(
        f"[OK] TitaniumOS.org verification passed ({len(found_html_names)} pages, strict CSP/COEP, "
        "SVG XML, sitemap parity, table accessibility, protected-title check, all internal links & anchors valid)."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
