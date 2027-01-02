# TitaniumOS.org

> [!WARNING]
> **Status: Alpha — Active Development, Not Ready for Public Use.** `TitaniumOS.org` is in an early Alpha stage and under active development; APIs, interfaces, and formats may change without notice and it is not yet ready for production or public use. Beta builds are planned for Q1 2027.

Static website and technical documentation hub for **[TitaniumOS](https://github.com/TitanHold/TitaniumOS)**, **[Offutt](https://github.com/TitanHold/Offutt)**, and the planned **Titanium RoT** hardware companion (`TitanHold/titanium-rot`).

## Privacy & Security Architecture

- **Privacy-first static assets**: Self-hosted fonts/assets with zero cookies, ad trackers, or third-party CDNs; cookieless Cloudflare Pages Web Analytics (`cloudflareinsights.com`) is enabled at the edge.
- **Strict CSP (`_headers`)**: `default-src 'none'; base-uri 'self'; form-action 'none'; frame-ancestors 'none'; style-src 'self'; style-src-attr 'none'; script-src 'self' https://static.cloudflareinsights.com; script-src-attr 'none'; img-src 'self'; font-src 'self'; connect-src 'self' https://cloudflareinsights.com; object-src 'none'; upgrade-insecure-requests`.
- **No inline executable `<script>` or `style=` attributes** across any HTML page (structured data uses non-executable `application/ld+json` blocks).

## Local Preview

```bash
python3 scripts/verify-site.py
python3 scripts/serve.py 8080
```

Pages use extensionless URLs (`/faq`, `/features`), matching how Cloudflare Pages serves `faq.html`. `scripts/serve.py` reproduces that routing locally, including the `404.html` page. A plain `python3 -m http.server` won't resolve the extensionless links.

## Deployment

Deploy directly as a static root on **Cloudflare Pages** (automatically enforces `_headers`) or **GitHub Pages** (`CNAME` configured for `titaniumos.org`).

## Pure-Static Web & Python Verifier Best Practices

- **100% Pure-Static Cloudflare Pages (Zero Compute):** This repository MUST remain pure static with zero `_worker.js`, zero `wrangler.*` (`wrangler.toml`, `wrangler.jsonc`, `wrangler.json`), and zero Pages Functions (`functions/`). `.github/workflows/deploy.yml` stages an explicit allowlist of static HTML pages, `assets/`, `_headers`, and discovery files (`robots.txt`, `sitemap.xml`, `llms.txt`, `llms-full.txt`, IndexNow key, `.well-known/security.txt`, `.well-known/mta-sts.txt`).
- **Self-Only `_headers` & `COEP: require-corp`:** `_headers` pairs the `'self'`-only CSP above (zero `'unsafe-inline'` or `'unsafe-eval'`) with `Cross-Origin-Embedder-Policy: require-corp`, `Cross-Origin-Opener-Policy: same-origin`, `Cross-Origin-Resource-Policy: same-origin`, HSTS preload, `Referrer-Policy: no-referrer`, and `X-Robots-Tag: noindex, nofollow` on `*.pages.dev`. Never set `immutable` caching on unhashed `/assets/*` references; target `_headers` hardening adds explicit `style-src-attr 'none'`, `script-src-attr 'none'`, and `object-src 'none'` directives.
- **HTML, CSS & SVG Verification Standards:** Run `py scripts/verify-site.py` (or `python3 scripts/verify-site.py`) and `py -m unittest discover -s tests -v` before committing to enforce balanced HTML5 tags, extensionless canonical/sitemap parity, zero inline scripts/styles/event handlers, accessible tables, safe SVG XML, and BOM-free UTF-8 with Unix LF (`\n`). Target CI quality gates add The Nu Html Checker (`vnu`) or `HTMLHint` for HTML5/ARIA validation and **Stylelint** (`stylelint-config-standard`) for `assets/css/*.css`.
- **Python Verifier & Workflow Hardening:** Standardize **`ruff`** (`ruff check` + `ruff format --check`) across `scripts/*.py` and `tests/*.py`, and run **`zizmor`** static workflow auditing across `.github/workflows/*.yml` alongside full-SHA pinned GitHub Actions.

## License

MIT License — see [LICENSE](LICENSE).
