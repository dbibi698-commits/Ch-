# All Social Media Downloader

Paste a **public** social photo/video/music link → platform + content type
(Facebook/Instagram Reel, Story, Photo…) auto-detected instantly on paste →
thumbnail/title/duration + **every quality** + image options → MP4 with sound
merged (H.264 + AAC preferred, best labelled), MP3 (192 kbps), or image
download (original image vs thumbnail labelled honestly, 25 MB cap).

Only public, own, or permissioned content. No login/cookies are ever used,
so private, login-required (including most stories), paywalled, age-gated or
DRM content cannot be fetched — the site says so plainly.
17 platforms supported, 7 honestly listed as unsupported
(Threads, WhatsApp, Moj, ShareChat, Josh, Roposo, Telegram) — see `/supported`.

## Stack
Python FastAPI + yt-dlp (`yt-dlp[default]`, latest) + ffmpeg + Deno (YouTube EJS).
No database. In-memory metadata cache (10 min), rate limits, **1 concurrent
download**, temp files deleted right after download (15-min TTL sweep).
Free caps stated on site: **45 min · 500 MB · 1080p**.

## Run locally
```bash
cd web
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt        # needs ffmpeg on PATH; Deno optional locally
uvicorn main:app --host 0.0.0.0 --port 8000
# open http://localhost:8000   ·   health: http://localhost:8000/health
```

## Run with Docker (same as Render)
```bash
docker build -t all-social-down .
docker run --rm -p 10000:10000 -e PORT=10000 all-social-down
# open http://localhost:10000
```

## Deploy on Render (free)
1. Push this `web/` folder to a GitHub repo (Dockerfile at repo root, or set
   Render **Root Directory** to the folder containing the Dockerfile).
2. Render Dashboard → **New → Web Service** → connect the repo →
   **Runtime: Docker**, **Plan: Free**. (Or use the included `render.yaml`
   Blueprint.) No start command needed — the Dockerfile binds `$PORT`.
3. After the first deploy, set env var `PUBLIC_BASE_URL` to the service URL
   (e.g. `https://all-social-down.onrender.com`) and redeploy, so canonical,
   Open-Graph and sitemap URLs are absolute.
4. Verify: `https://<service>.onrender.com/health` → `{"status":"ok",...}`.

Free-tier reality: the service sleeps after ~15 min idle (first request
~1 minute), 512 MB RAM, small bandwidth — hence 1 concurrent download and
the caps above. YouTube/Instagram may bot-check datacenter IPs; the site
shows the honest error when that happens.

## API
- `POST /api/info` `{"url": "..."}` → title, thumbnail, duration, all formats grouped by quality,
  `images[]` (original image / thumbnail, dimensions, `image_id`, `download_url`), `cached`, `elapsed_ms`
- `GET /api/image?url=<page link>&image_id=<id from /api/info>` → image as attachment.
  SSRF-safe: client never supplies an image URL; server re-derives it from the extractor
  result for that page, https only, public IPs only (TLS to validated IP), redirects
  re-validated, image content-type only, 25 MB cap
- `POST /api/download` `{"url": "...", "mode": "mp4"|"mp3", "format_id": "..."}` → `{"job_id": ...}`
- `GET /api/jobs/{id}` → `queued|downloading|ready|error`
- `GET /api/jobs/{id}/file` → the file once; deleted immediately after
- `GET /health`, `/supported`, `/faq`, `/privacy`, `/terms`, `/dmca`,
  `/contact`, `/sitemap.xml`, `/robots.txt`

## Security
http/https only; allowlist of major social domains (+ subdomains);
credentials-in-URL, IP literals, localhost/private/metadata hosts and
non-standard ports rejected; yt-dlp run with argument arrays (never shell);
no user-supplied cookies/headers/flags; per-IP rate limits; security headers
+ CSP; non-root container user.

Contact: dbibi698@gmail.com · Instagram @murshidsk598 · YouTube AIGALAXY.
No AdSense/ads code included.

## Frontend on Firebase Hosting (*.web.app) — separable `public/`
The frontend is static and separable from the Render backend:
```bash
python3 build_public.py     # renders templates -> public/*.html (+static, sitemap, robots)
# edit public/static/config.js:
#   window.ASD_API_BASE = "https://<your-service>.onrender.com";
firebase login
firebase projects:create        # or: firebase use --add  (existing project)
# Hosting site name candidates to try, in order:
#   all-social-down, allsocialdown, social-down, all-social-downloader
# (all four returned 404 = apparently unclaimed on 2026-12-26; availability is
#  only confirmed when Firebase creates the site)
firebase deploy --only hosting  # uses firebase.json (public/, cleanUrls)
```
Canonical/OG/sitemap/robots currently use the placeholder
`https://allsocialmediavideodownload.web.app`. Once the real site name is confirmed,
regenerate with it and redeploy:
```bash
PUBLIC_BASE_URL=https://<confirmed-name>.web.app python3 build_public.py
firebase deploy --only hosting
```
Also set the same `PUBLIC_BASE_URL` on the Render backend.
CORS is locked to `https://allsocialmediavideodownload.web.app` (plus the three other
candidate site names until one is confirmed — then trim `ALLOWED_ORIGINS` in
`main.py`). No-Origin requests (Admin APK) may use the public endpoints.
Same-origin remains the
default when the backend serves the site itself (`ASD_API_BASE = ""`).

## Ad slot
Home page has a labelled 300×250 house-promo slot (“Advertisement”).
**No Mondiad/Adsterra code is included** — add Mondiad only after it approves
this new site; the Privacy page already discloses that Mondiad may serve ads
if approved.

## Admin APK sync
- `GET /api/platforms` → supported/unsupported platform list + status + caps (JSON)
- `GET /health` → status indicator (`status`, yt-dlp/ffmpeg presence, active jobs, caps)

## Security
See [SECURITY.md](SECURITY.md). In short: no secrets in frontend code (secrets
only in Render env, e.g. `ADMIN_TOKEN` for `GET /api/admin/status`, 401
without it), locked CORS, SSRF allowlist, rate limits, security headers/CSP,
random expiring one-time job IDs, no URL/cookie logging, no source maps or
directory listing.
