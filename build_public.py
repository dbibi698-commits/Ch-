#!/usr/bin/env python3
"""Generate the separable static frontend in public/ for Firebase Hosting.

The same templates/static the FastAPI backend serves are rendered to plain
HTML files (clean URLs: /supported -> supported.html). Canonical/OG/sitemap
use PUBLIC_BASE_URL (default placeholder https://allsocialmediavideodownload.web.app —
update once the Firebase site name is confirmed).

After generating, set the backend URL in public/static/config.js:
    window.ASD_API_BASE = "https://<your-service>.onrender.com";
(an already-edited config.js with a non-empty base is preserved).

Usage:  python3 build_public.py
"""
import os
import shutil
from pathlib import Path

os.environ.setdefault("PUBLIC_BASE_URL", "https://allsocialmediavideodownload.web.app")

import main  # noqa: E402  (single source of truth: platforms, page rendering)

BASE = Path(__file__).resolve().parent
PUBLIC = BASE / "public"

PAGES = [
    # (route handler, output file)
    (main.home, "index.html"),
    (main.supported, "supported.html"),
    (main.privacy, "privacy.html"),
    (main.terms, "terms.html"),
    (main.dmca, "dmca.html"),
    (main.contact, "contact.html"),
    (main.faq, "faq.html"),
]


async def build() -> None:
    PUBLIC.mkdir(exist_ok=True)
    for handler, filename in PAGES:
        resp = await handler()
        (PUBLIC / filename).write_bytes(resp.body)
        print("page ", filename)

    # Static assets (style/app/config/favicon/og).
    dst_static = PUBLIC / "static"
    old_config = dst_static / "config.js"
    keep_config = None
    if old_config.is_file() and 'ASD_API_BASE = "http' in old_config.read_text():
        keep_config = old_config.read_text()
    if dst_static.exists():
        shutil.rmtree(dst_static)
    shutil.copytree(BASE / "static", dst_static)
    if keep_config:
        old_config.write_text(keep_config)
        print("kept existing public/static/config.js (API base already set)")
    print("static/ copied")

    base = main.PUBLIC_BASE_URL
    paths = ["/", "/supported", "/faq", "/privacy", "/terms", "/dmca", "/contact"]
    urls = "".join(f"<url><loc>{base}{p}</loc></url>" for p in paths)
    (PUBLIC / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{urls}</urlset>\n")
    (PUBLIC / "robots.txt").write_text(
        f"User-agent: *\nAllow: /\nSitemap: {base}/sitemap.xml\n")
    print("sitemap.xml + robots.txt for", base)


if __name__ == "__main__":
    import asyncio
    asyncio.run(build())
    print("\nNext: set window.ASD_API_BASE in public/static/config.js to the")
    print("Render backend URL, then: firebase deploy --only hosting")
