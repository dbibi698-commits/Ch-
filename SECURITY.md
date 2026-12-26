# Security — All Social Down

## Rules
- **No secret/API key/token in frontend HTML/CSS/JS.** The only frontend
  config is `static/config.js` with the public backend API base URL.
  Secrets live only in Render environment variables (e.g. `ADMIN_TOKEN`).
- **CORS locked** to `https://allsocialmediavideodownload.web.app` plus the three other
  candidate site names (`allsocialdown`, `social-down`,
  `all-social-downloader` `.web.app`) until the Firebase name is confirmed —
  then trim `ALLOWED_ORIGINS` in `main.py` to the real origin only.
  No-Origin requests (Admin APK/curl) may use public endpoints; CORS is a
  browser control, and those requests are still rate-limited.
- **Admin/status endpoint** `GET /api/admin/status` requires
  `Authorization: Bearer $ADMIN_TOKEN` (constant-time compare); 401 without
  it, and always 401 if `ADMIN_TOKEN` is unset on Render. Public `/health`
  stays minimal for the APK status indicator.
- **SSRF allowlist:** http/https only; major social domains + subdomains
  only; credentials-in-URL, IP literals, localhost/private/metadata hosts
  and non-standard ports rejected. yt-dlp runs with argument arrays (never
  shell); no user cookies/headers/flags are ever accepted or used.
- **Rate limits:** 30 info lookups/min/IP, 10 downloads/10 min/IP,
  1 concurrent download, 45 min / 500 MB / 1080p caps, subprocess timeouts.
- **Job IDs:** `secrets.token_urlsafe(24)` (random, unguessable), file
  served once then deleted, 15-minute TTL sweep for unclaimed jobs.
- **Headers:** CSP (`default-src 'self'`, `frame-ancestors 'none'`; Firebase
  copy additionally allows `connect-src https://*.onrender.com`),
  `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
  `Referrer-Policy: strict-origin-when-cross-origin` — on both the backend
  (middleware) and Firebase (`firebase.json`).
- **No source maps, no directory listing** (`/static/` → 404). Backend Docker
  image excludes `public/`, `firebase.json`, docs; runs as non-root.
- **Logs without URLs/cookies:** uvicorn runs with `--no-access-log`; the app
  never logs user URLs, cookies or yt-dlp stderr (errors are mapped to
  friendly messages).

## Test notes (2026-12-26, local)
- Frontend secret scan (`grep -riE 'api[_-]?key|secret|token|password'`
  over `public/ static/ templates/`): only the word “password” in user-facing
  copy (“never ask for your password”); no keys/tokens. 0 `*.map` files.
- CORS preflight: `allsocialmediavideodownload.web.app` + candidate → allowed;
  `random-site.web.app`, `*.onrender.com`, `evil.example.com` → no
  `Access-Control-Allow-Origin` (denied). No-Origin `GET /api/platforms` → 200.
- `GET /api/admin/status`: no token → 401, wrong token → 401, correct
  bearer (local test value) → 200 with uptime/jobs/cache/tool presence.
- SSRF validation: localhost, credentials-in-URL, `:8443` port,
  `169.254.169.254`, lookalike domain, `file://`, non-allowlisted site and
  unsupported Threads → all rejected with friendly errors.
- `/static/` directory listing → 404; `/static/app.js.map` → 404.
- Security headers present on `/` (CSP, nosniff, DENY, Referrer-Policy).
- Server log contained no user URLs after info/download tests.
- End-to-end: `/api/info` on a Creative Commons sample (Big Buck Bunny,
  Blender) returned title/thumbnail/duration + 38 formats, best = 720p
  H.264 MP4; MP4 download (360p) ffprobe-verified h264+aac merged;
  MP3 ffprobe-verified; file deleted after one download (second fetch 404).
