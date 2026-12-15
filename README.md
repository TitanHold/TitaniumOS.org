# TitaniumOS.org

> [!WARNING]
> **Status: Alpha — Active Development, Not Ready for Public Use.** `TitaniumOS.org` is in an early Alpha stage and under active development; APIs, interfaces, and formats may change without notice and it is not yet ready for production or public use. Beta builds are planned for Q1 2027.

Static website and technical documentation hub for **[TitaniumOS](https://github.com/TitanHold/TitaniumOS)**, **[Offutt](https://github.com/TitanHold/Offutt)**, and the planned **Titanium RoT** hardware companion (`TitanHold/titanium-rot`).

## Privacy & Security Architecture

- **Privacy-first static assets**: Self-hosted fonts/assets with zero cookies, ad trackers, or third-party CDNs; cookieless Cloudflare Pages Web Analytics (`cloudflareinsights.com`) is enabled at the edge (public site disclosure pending).
- **Strict CSP (`_headers`)**: `default-src 'none'; base-uri 'self'; form-action 'none'; frame-ancestors 'none'; style-src 'self'; script-src 'self' https://static.cloudflareinsights.com; img-src 'self'; font-src 'self'; connect-src 'self' https://cloudflareinsights.com; upgrade-insecure-requests`.
- **No inline executable `<script>` or `style=` attributes** across any HTML page (structured data uses non-executable `application/ld+json` blocks).

## Local Preview

```bash
python3 scripts/verify-site.py
python3 scripts/serve.py 8080
```

Pages use extensionless URLs (`/faq`, `/features`), matching how Cloudflare Pages serves `faq.html`. `scripts/serve.py` reproduces that routing locally, including the `404.html` page. A plain `python3 -m http.server` won't resolve the extensionless links.

## Deployment

Deploy directly as a static root on **Cloudflare Pages** (automatically enforces `_headers`) or **GitHub Pages** (`CNAME` configured for `titaniumos.org`).

## License

MIT License — see [LICENSE](LICENSE).
