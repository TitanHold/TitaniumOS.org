# TitaniumOS.org

Static website and technical documentation hub for **[TitaniumOS](https://github.com/adpaolucci/TitaniumOS)**, **[Offutt](https://github.com/adpaolucci/Offutt)**, and the planned **Titanium RoT** hardware companion (`adpaolucci/titanium-rot`).

## Privacy & Security Architecture

- **Zero third-party assets**: No external fonts, analytics, trackers, CDN scripts, or cookies.
- **Strict CSP (`_headers`)**: `default-src 'none'; base-uri 'self'; form-action 'none'; frame-ancestors 'none'; style-src 'self'; script-src 'self'; img-src 'self'; font-src 'self'; connect-src 'self'; upgrade-insecure-requests`.
- **No inline `<script>` or `style=` attributes** across any HTML page.

## Local Preview

```bash
python3 scripts/verify-site.py
python3 -m http.server 8080
```

## Deployment

Deploy directly as a static root on **Cloudflare Pages** (automatically enforces `_headers`) or **GitHub Pages** (`CNAME` configured for `titaniumos.org`).

## License

MIT License — see [LICENSE](LICENSE).
