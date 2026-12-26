#!/usr/bin/env python3
"""All Social Down Web App — public/permissioned social video downloader.

FastAPI + yt-dlp + ffmpeg. No user cookies, no login bypass, no DRM bypass:
only public or user-owned/permissioned content from an allowlist of major
social domains. Subprocesses always run with argument arrays (never shell).
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import hmac
import logging
import secrets
import shutil
import sys
import tempfile
import time
from collections import defaultdict, deque
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
TEMPLATE_DIR = BASE_DIR / "templates"
# Placeholder public site (Firebase). Update env once the site name is confirmed.
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "https://all-social-down.web.app").rstrip("/")

# Free-tier caps (also stated on the site).
MAX_DURATION_SEC = 45 * 60          # 45 minutes
MAX_FILE_BYTES = 500 * 1024 * 1024  # 500 MB
MAX_HEIGHT = 1080                   # 1080p on the free server
INFO_TIMEOUT = 75                   # seconds for metadata extraction
DOWNLOAD_TIMEOUT = 20 * 60          # seconds per download job
CACHE_TTL = 10 * 60                 # metadata cache, seconds
JOB_TTL = 15 * 60                   # finished job files deleted after this

logging.getLogger("all-social-down").setLevel(logging.WARNING)  # never log URLs/cookies
STARTED_AT = time.time()
CONTACT_EMAIL = "dbibi698@gmail.com"
INSTAGRAM_URL = "https://www.instagram.com/murshidsk598/"
# Verified from workspace memory (channel ID recorded 2026-12-07 / 2026-12-10).
YOUTUBE_URL = "https://www.youtube.com/channel/UCNENpBDC8znf0QaiBvVqj9g"

# ---------------------------------------------------------------- platforms
# status: "supported" = yt-dlp extractor exists (public posts, best effort,
# platform may still login-wall/block); "unsupported" = no reliable extractor.
PLATFORMS = [
    {"name": "YouTube", "domains": ["youtube.com", "youtu.be", "youtube-nocookie.com"],
     "status": "supported", "color": "#ff0033", "note": "Videos, Shorts & public live replays. Datacenter IPs sometimes get a bot-check."},
    {"name": "Instagram", "domains": ["instagram.com"],
     "status": "supported", "color": "#e1306c", "note": "Public Reels/posts. Instagram often login-walls even public posts."},
    {"name": "Facebook", "domains": ["facebook.com", "fb.watch", "fb.com"],
     "status": "supported", "color": "#1877f2", "note": "Public videos & Reels. Private/friends-only posts are not accessible."},
    {"name": "TikTok", "domains": ["tiktok.com"],
     "status": "supported", "color": "#25f4ee", "note": "Public videos. Availability varies by region."},
    {"name": "X (Twitter)", "domains": ["x.com", "twitter.com"],
     "status": "supported", "color": "#e7e9ea", "note": "Public posts with video."},
    {"name": "Pinterest", "domains": ["pinterest.com", "pin.it"],
     "status": "supported", "color": "#e60023", "note": "Public Idea Pins / video pins."},
    {"name": "Reddit", "domains": ["reddit.com", "redd.it"],
     "status": "supported", "color": "#ff4500", "note": "Public posts; video+audio are merged for you. Login sometimes required by Reddit."},
    {"name": "Snapchat", "domains": ["snapchat.com"],
     "status": "supported", "color": "#fffc00", "note": "Spotlight videos only — private stories/snaps are never accessible."},
    {"name": "LinkedIn", "domains": ["linkedin.com"],
     "status": "supported", "color": "#0a66c2", "note": "Public posts with video."},
    {"name": "Vimeo", "domains": ["vimeo.com"],
     "status": "supported", "color": "#1ab7ea", "note": "Public videos (not password/private/DRM ones)."},
    {"name": "Dailymotion", "domains": ["dailymotion.com", "dai.ly"],
     "status": "supported", "color": "#0a0a0a", "note": "Public videos."},
    {"name": "Twitch", "domains": ["twitch.tv"],
     "status": "supported", "color": "#9146ff", "note": "Public VODs & clips (subscriber-only VODs excluded)."},
    {"name": "Likee", "domains": ["likee.video"],
     "status": "supported", "color": "#ff2d55", "note": "Public videos."},
    {"name": "SoundCloud", "domains": ["soundcloud.com"],
     "status": "supported", "color": "#ff5500", "note": "Public tracks — MP3/audio download."},
    {"name": "Bilibili", "domains": ["bilibili.com", "b23.tv"],
     "status": "supported", "color": "#00a1d6", "note": "Public videos."},
    {"name": "Bluesky", "domains": ["bsky.app"],
     "status": "supported", "color": "#0285ff", "note": "Public posts with video."},
    {"name": "Tumblr", "domains": ["tumblr.com"],
     "status": "supported", "color": "#36465d", "note": "Public posts with video."},
    {"name": "Threads", "domains": ["threads.com", "threads.net"],
     "status": "unsupported", "color": "#888888", "note": "No reliable extractor exists yet — downloads are not promised."},
    {"name": "WhatsApp", "domains": ["whatsapp.com"],
     "status": "unsupported", "color": "#25d366", "note": "End-to-end encrypted; statuses are contacts-only. Cannot be downloaded here."},
    {"name": "Moj", "domains": ["mojapp.in"],
     "status": "unsupported", "color": "#888888", "note": "No extractor found — not supported yet."},
    {"name": "ShareChat", "domains": ["sharechat.com"],
     "status": "unsupported", "color": "#888888", "note": "No extractor found — not supported yet."},
    {"name": "Josh", "domains": ["myjosh.in"],
     "status": "unsupported", "color": "#888888", "note": "No extractor found — not supported yet."},
    {"name": "Roposo", "domains": ["roposo.com"],
     "status": "unsupported", "color": "#888888", "note": "No extractor found — not supported yet."},
    {"name": "Telegram", "domains": ["t.me", "telegram.org"],
     "status": "unsupported", "color": "#229ed9", "note": "No reliable extractor; private chats/channels are never accessible."},
]
SUPPORTED = [p for p in PLATFORMS if p["status"] == "supported"]
UNSUPPORTED = [p for p in PLATFORMS if p["status"] != "supported"]
DOMAIN_MAP: dict[str, dict] = {}
for _p in PLATFORMS:
    for _d in _p["domains"]:
        DOMAIN_MAP[_d] = _p


def platform_for_host(host: str) -> dict | None:
    host = host.lower().rstrip(".")
    for domain, plat in DOMAIN_MAP.items():
        if host == domain or host.endswith("." + domain):
            return plat
    return None


# ---------------------------------------------------------------- validation
class UrlError(ValueError):
    pass


def validate_url(raw: str) -> tuple[str, dict]:
    """Return (clean_url, platform) or raise UrlError with a friendly message."""
    url = (raw or "").strip()
    if not url or len(url) > 2048:
        raise UrlError("Please paste a valid video link.")
    if any(ord(c) < 32 or c.isspace() for c in url):
        raise UrlError("That link contains spaces or invalid characters.")
    try:
        parts = urlparse(url)
    except ValueError:
        raise UrlError("That link could not be read.")
    if parts.scheme not in ("http", "https"):
        raise UrlError("Only http:// or https:// links are accepted.")
    if parts.username or parts.password:
        raise UrlError("Links with embedded usernames/passwords are not accepted.")
    host = (parts.hostname or "").lower()
    if not host:
        raise UrlError("That link has no website address.")
    # Reject IP literals, localhost and internal names outright.
    try:
        ipaddress.ip_address(host)
        is_ip = True
    except ValueError:
        is_ip = False
    if is_ip:
        raise UrlError("IP-address links are not accepted — paste the platform link.")
    if host in ("localhost",) or host.endswith((".local", ".internal", ".lan", ".home")):
        raise UrlError("Local/internal addresses are not accepted.")
    try:
        port = parts.port
    except ValueError:
        raise UrlError("That link has an invalid port.")
    if port is not None and port not in (80, 443):
        raise UrlError("Links with non-standard ports are not accepted.")
    plat = platform_for_host(host)
    if plat is None:
        raise UrlError(
            "This website is not in our supported list yet. "
            "See the Supported page for every platform we accept."
        )
    if plat["status"] != "supported":
        raise UrlError(
            f"{plat['name']} is not supported yet: {plat['note']}"
        )
    return url, plat


# ---------------------------------------------------------------- rate limit
class RateLimiter:
    def __init__(self, limit: int, window: int):
        self.limit, self.window = limit, window
        self.hits: dict[str, deque] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.time()
        q = self.hits[key]
        while q and q[0] <= now - self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        if len(self.hits) > 5000:  # keep memory bounded
            self.hits = defaultdict(deque, {k: v for k, v in self.hits.items() if v})
        return True


info_limiter = RateLimiter(30, 60)        # 30 info lookups / min / IP
download_limiter = RateLimiter(10, 600)   # 10 downloads / 10 min / IP
info_semaphore = asyncio.Semaphore(3)
download_semaphore = asyncio.Semaphore(1)  # 1 concurrent download (free tier)

_info_cache: dict[str, tuple[float, dict]] = {}


def client_ip(request: Request) -> str:
    # Behind Render, uvicorn runs with --proxy-headers so client.host is real.
    return request.client.host if request.client else "unknown"


# ---------------------------------------------------------------- yt-dlp
def ytdlp_cmd() -> list[str]:
    exe = shutil.which("yt-dlp")
    return [exe] if exe else [sys.executable, "-m", "yt_dlp"]


YTDLP_BASE = [
    "--no-playlist", "--no-warnings", "--no-progress",
    "--socket-timeout", "20", "--retries", "2", "--fragment-retries", "2",
    "--no-check-certificate",  # NOTE: removed below; kept list explicit
]
YTDLP_BASE.remove("--no-check-certificate")  # TLS verification stays ON


def friendly_error(stderr: str) -> str:
    s = (stderr or "").lower()
    if "sign in to confirm" in s or "not a bot" in s:
        return ("The platform is bot-checking our free server right now. "
                "Please try again in a few minutes.")
    if "login required" in s or "log in" in s or "cookies" in s or "authentication" in s:
        return ("This post needs a login on the platform, so it cannot be "
                "downloaded here. Only public posts work — we never use anyone's account.")
    if "private" in s:
        return "This content is private. Only public or your own/permissioned content can be downloaded."
    if "unsupported url" in s or "no video" in s or "unable to extract" in s:
        return "No downloadable video was found at that link. Check the link points to a single public video post."
    if "drm" in s:
        return "This content is DRM-protected and cannot be downloaded."
    if "429" in s or "too many requests" in s or "rate" in s:
        return "The platform is rate-limiting us right now. Please wait a minute and try again."
    if "unavailable" in s or "removed" in s or "not found" in s or "404" in s:
        return "This video is unavailable, removed, or region-blocked for our server."
    if "age-restricted" in s or "age restricted" in s or "confirm your age" in s:
        return "This video is age-restricted and needs a signed-in account, so it cannot be downloaded here."
    if "certificate" in s or "ssl" in s:
        return "A secure-connection error stopped the fetch. Please try again."
    return "Could not fetch this link. Make sure it is a single public video post and try again."


async def run_ytdlp(args: list[str], timeout: int) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *ytdlp_cmd(), *args,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise UrlError("The platform took too long to respond. Please try again.")
    return proc.returncode or 0, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


def fmt_size(n) -> str | None:
    if not n:
        return None
    n = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024
    return None


def fmt_duration(sec) -> str | None:
    if sec is None:
        return None
    sec = int(sec)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def shape_info(data: dict, plat: dict) -> dict:
    formats = []
    for f in data.get("formats") or []:
        vcodec = f.get("vcodec") or "none"
        acodec = f.get("acodec") or "none"
        has_video = vcodec != "none"
        has_audio = acodec != "none"
        if not has_video and not has_audio:
            continue
        if (f.get("protocol") or "") in ("mhtml",) or f.get("ext") == "mhtml":
            continue
        height = f.get("height")
        size = f.get("filesize") or f.get("filesize_approx")
        compatible = (vcodec.startswith(("avc1", "h264")) if has_video else True) and \
                     (acodec.startswith(("mp4a", "aac")) if has_audio else True)
        label_parts = []
        if has_video:
            label_parts.append(f"{height}p" if height else (f.get("resolution") or "Video"))
            if f.get("fps") and f["fps"] > 30:
                label_parts.append(f"{int(f['fps'])}fps")
        else:
            label_parts.append("Audio only")
        label_parts.append((f.get("ext") or "").upper())
        formats.append({
            "format_id": str(f.get("format_id")),
            "label": " ".join(p for p in label_parts if p),
            "height": height, "width": f.get("width"), "fps": f.get("fps"),
            "ext": f.get("ext"), "vcodec": None if not has_video else vcodec.split(".")[0],
            "acodec": None if not has_audio else acodec.split(".")[0],
            "has_video": has_video, "has_audio": has_audio,
            "filesize": size, "filesize_label": fmt_size(size),
            "tbr": f.get("tbr"), "abr": f.get("abr"),
            "compatible_mp4": bool(compatible),
            "over_free_cap": bool(height and height > MAX_HEIGHT),
            "best": False, "highest": False,
        })
    # Best = best H264/AAC-compatible MP4 <= cap (plays everywhere); if none,
    # highest quality overall. "highest" separately marks max resolution.
    video_fmts = [f for f in formats if f["has_video"] and not f["over_free_cap"]]
    if video_fmts:
        compat = [f for f in video_fmts if f["compatible_mp4"]]
        pool = compat or video_fmts
        best = max(pool, key=lambda f: (f["height"] or 0, f["tbr"] or 0))
        best["best"] = True
        highest = max(video_fmts, key=lambda f: (f["height"] or 0, f["tbr"] or 0))
        highest["highest"] = True
    formats.sort(key=lambda f: (f["has_video"], f["height"] or 0, f["tbr"] or 0), reverse=True)
    duration = data.get("duration")
    return {
        "platform": plat["name"],
        "title": data.get("title") or "Untitled",
        "uploader": data.get("uploader") or data.get("channel"),
        "thumbnail": data.get("thumbnail"),
        "duration": duration,
        "duration_label": fmt_duration(duration),
        "webpage_url": data.get("webpage_url"),
        "formats": formats,
        "caps": {"max_duration_min": MAX_DURATION_SEC // 60,
                 "max_size_mb": MAX_FILE_BYTES // (1024 * 1024),
                 "max_height": MAX_HEIGHT},
        "over_duration_cap": bool(duration and duration > MAX_DURATION_SEC),
    }


async def fetch_info(url: str, plat: dict) -> dict:
    now = time.time()
    cached = _info_cache.get(url)
    if cached and now - cached[0] < CACHE_TTL:
        return cached[1]
    async with info_semaphore:
        code, out, err = await run_ytdlp(
            [*YTDLP_BASE, "--dump-single-json", "--skip-download", "--", url],
            timeout=INFO_TIMEOUT)
    if code != 0 or not out.strip():
        raise UrlError(friendly_error(err))
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        raise UrlError("The platform returned unreadable data. Please try again.")
    if data.get("_type") == "playlist" and data.get("entries"):
        entries = [e for e in data["entries"] if e]
        if entries:
            data = entries[0]
    info = shape_info(data, plat)
    if len(_info_cache) > 200:
        _info_cache.clear()
    _info_cache[url] = (now, info)
    return info


# ---------------------------------------------------------------- jobs
jobs: dict[str, dict] = {}


def sanitize_filename(title: str, ext: str) -> str:
    name = re.sub(r"[^\w\- ]+", "", title or "video", flags=re.UNICODE).strip()
    name = re.sub(r"\s+", "_", name)[:80] or "video"
    return f"{name}.{ext}"


async def run_download(job_id: str, url: str, plat: dict, mode: str,
                       format_id: str | None):
    job = jobs[job_id]
    tmpdir = Path(tempfile.mkdtemp(prefix="asd-"))
    job["dir"] = str(tmpdir)
    try:
        info = await fetch_info(url, plat)
        if info["over_duration_cap"]:
            raise UrlError(
                f"This video is longer than our free limit of "
                f"{MAX_DURATION_SEC // 60} minutes.")
        title = info["title"]
        if mode == "mp3":
            selector = "bestaudio/best"
            extra = ["-x", "--audio-format", "mp3", "--audio-quality", "192K"]
            want_ext = "mp3"
        else:
            want_ext = "mp4"
            extra = ["--merge-output-format", "mp4"]
            chosen = None
            if format_id:
                chosen = next((f for f in info["formats"]
                               if f["format_id"] == format_id and f["has_video"]), None)
                if chosen is None:
                    raise UrlError("That quality is no longer available. Fetch the link again.")
                if chosen["over_free_cap"]:
                    raise UrlError(f"Free downloads are capped at {MAX_HEIGHT}p on this server.")
                if chosen["filesize"] and chosen["filesize"] > MAX_FILE_BYTES:
                    raise UrlError("That quality is larger than our 500 MB free limit.")
            if chosen and chosen["has_audio"]:
                selector = chosen["format_id"]
            elif chosen:
                fid = chosen["format_id"]
                selector = (f"{fid}+bestaudio[acodec^=mp4a]/{fid}+bestaudio/{fid}")
            else:
                selector = (
                    f"bestvideo[height<={MAX_HEIGHT}][vcodec^=avc1]+bestaudio[acodec^=mp4a]/"
                    f"bestvideo[height<={MAX_HEIGHT}]+bestaudio/"
                    f"best[height<={MAX_HEIGHT}]/best")
        out_tpl = str(tmpdir / "download.%(ext)s")
        args = [*YTDLP_BASE, "-f", selector, *extra,
                "--max-filesize", f"{MAX_FILE_BYTES // (1024 * 1024)}M",
                "--no-part", "-o", out_tpl, "--", url]
        job["status"] = "downloading"
        async with download_semaphore:  # only 1 at a time on the free server
            code, _out, err = await run_ytdlp(args, timeout=DOWNLOAD_TIMEOUT)
        if code != 0:
            raise UrlError(friendly_error(err))
        files = [p for p in tmpdir.iterdir() if p.is_file() and p.stat().st_size > 0]
        if not files:
            raise UrlError("Download finished but no file was produced. Please try again.")
        final = max(files, key=lambda p: p.stat().st_size)
        if final.stat().st_size > MAX_FILE_BYTES:
            raise UrlError("That file is larger than our 500 MB free limit.")
        job.update(status="ready", file=str(final),
                   filename=sanitize_filename(title, final.suffix.lstrip(".") or want_ext),
                   size=final.stat().st_size, finished_at=time.time())
    except UrlError as e:
        job.update(status="error", error=str(e), finished_at=time.time())
        shutil.rmtree(tmpdir, ignore_errors=True)
    except Exception:  # never leak internals
        job.update(status="error", error="Something went wrong while downloading. Please try again.",
                   finished_at=time.time())
        shutil.rmtree(tmpdir, ignore_errors=True)


async def job_sweeper():
    while True:
        await asyncio.sleep(60)
        now = time.time()
        for jid in list(jobs):
            job = jobs[jid]
            done = job.get("finished_at")
            if done and now - done > JOB_TTL:
                if job.get("dir"):
                    shutil.rmtree(job["dir"], ignore_errors=True)
                jobs.pop(jid, None)


# ---------------------------------------------------------------- app
app = FastAPI(title="All Social Down Web App", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Frontend may live on Firebase (*.web.app / *.firebaseapp.com) while the API
# runs on Render (*.onrender.com); Admin APK uses the same API.
# CORS locked to this site's own origins only (placeholder + name candidates
# until the Firebase site name is confirmed, then trim to the real one).
# Requests with no Origin header (Admin APK, curl) are unaffected by CORS and
# may use the public endpoints; they are still rate-limited.
ALLOWED_ORIGINS = [
    "https://all-social-down.web.app",
    "https://allsocialdown.web.app",
    "https://social-down.web.app",
    "https://all-social-downloader.web.app",
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
    max_age=86400,
)


@app.on_event("startup")
async def _startup():
    asyncio.create_task(job_sweeper())


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' https: data:; "
        "style-src 'self'; script-src 'self'; connect-src 'self'; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'")
    return resp


def render_page(template: str, title: str, description: str, path: str,
                extra: dict[str, str] | None = None) -> HTMLResponse:
    body = (TEMPLATE_DIR / template).read_text(encoding="utf-8")
    base = PUBLIC_BASE_URL
    repl = {
        "{{TITLE}}": title,
        "{{DESCRIPTION}}": description,
        "{{CANONICAL}}": f"{base}{path}" if base else path,
        "{{OG_IMAGE}}": f"{base}/static/og.svg" if base else "/static/og.svg",
        "{{CONTACT_EMAIL}}": CONTACT_EMAIL,
        "{{INSTAGRAM_URL}}": INSTAGRAM_URL,
        "{{YOUTUBE_URL}}": YOUTUBE_URL,
        "{{SUPPORTED_COUNT}}": str(len(SUPPORTED)),
        "{{TOTAL_COUNT}}": str(len(PLATFORMS)),
        "{{UNSUPPORTED_COUNT}}": str(len(UNSUPPORTED)),
    }
    if extra:
        repl.update(extra)
    for k, v in repl.items():
        body = body.replace(k, v)
    return HTMLResponse(body)


def platform_cards(plats: list[dict]) -> str:
    cards = []
    for p in plats:
        badge = ('<span class="badge ok">Supported</span>' if p["status"] == "supported"
                 else '<span class="badge no">Not supported yet</span>')
        cards.append(
            f'<article class="platform-card"><div class="platform-head">'
            f'<span class="dot" style="background:{p["color"]}"></span>'
            f'<h3>{p["name"]}</h3>{badge}</div>'
            f'<p>{p["note"]}</p>'
            f'<p class="domains">{", ".join(p["domains"])}</p></article>')
    return "\n".join(cards)


@app.get("/", response_class=HTMLResponse)
async def home():
    chips = "".join(
        f'<span class="chip"><span class="dot" style="background:{p["color"]}"></span>{p["name"]}</span>'
        for p in SUPPORTED)
    return render_page(
        "home.html",
        "All Social Down – All Social Media Video Downloader MP4 MP3",
        "Paste a public YouTube, Instagram, Facebook, TikTok, X or other social video link, "
        "see every quality, and download MP4 with sound or MP3. Free, no sign-up.",
        "/", {"{{PLATFORM_CHIPS}}": chips})


@app.get("/supported", response_class=HTMLResponse)
async def supported():
    return render_page(
        "supported.html",
        f"Supported Platforms ({len(SUPPORTED)} of {len(PLATFORMS)} listed) — All Social Down",
        "Honest platform list: which social sites work for public video downloads here, "
        "and which (Threads, WhatsApp, Moj, ShareChat, Josh, Roposo, Telegram) do not yet.",
        "/supported",
        {"{{SUPPORTED_CARDS}}": platform_cards(SUPPORTED),
         "{{UNSUPPORTED_CARDS}}": platform_cards(UNSUPPORTED)})


@app.get("/privacy", response_class=HTMLResponse)
async def privacy():
    return render_page("privacy.html", "Privacy Policy — All Social Down",
                       "What All Social Down collects (almost nothing), how downloads are processed and deleted.",
                       "/privacy")


@app.get("/terms", response_class=HTMLResponse)
async def terms():
    return render_page("terms.html", "Terms of Use — All Social Down",
                       "Terms for using All Social Down: public/permissioned content only, free limits, no DRM or login bypass.",
                       "/terms")


@app.get("/dmca", response_class=HTMLResponse)
async def dmca():
    return render_page("dmca.html", "DMCA / Copyright — All Social Down",
                       "Copyright policy and takedown contact for All Social Down.",
                       "/dmca")


@app.get("/contact", response_class=HTMLResponse)
async def contact():
    return render_page("contact.html", "Contact — All Social Down",
                       "Contact All Social Down by email, Instagram or YouTube.",
                       "/contact")


@app.get("/faq", response_class=HTMLResponse)
async def faq():
    return render_page("faq.html", "FAQ — All Social Down",
                       "Answers about qualities, MP4 with sound, MP3, limits, private videos and unsupported platforms.",
                       "/faq")


@app.get("/health")
async def health():
    """Liveness/status for the website and the Admin APK indicator."""
    return {"status": "ok", "service": "all-social-down",
            "supported_platforms": len(SUPPORTED),
            "unsupported_platforms": len(UNSUPPORTED),
            "total_platforms": len(PLATFORMS),
            "yt_dlp": shutil.which("yt-dlp") is not None,
            "ffmpeg": shutil.which("ffmpeg") is not None,
            "active_jobs": sum(1 for j in jobs.values()
                               if j["status"] in ("queued", "downloading")),
            "caps": {"max_duration_min": MAX_DURATION_SEC // 60,
                     "max_size_mb": MAX_FILE_BYTES // (1024 * 1024),
                     "max_height": MAX_HEIGHT}}


@app.get("/api/admin/status")
async def api_admin_status(request: Request):
    """Admin/status details — requires Authorization: Bearer $ADMIN_TOKEN.

    The token lives ONLY in the Render environment; it is never in frontend
    code. If ADMIN_TOKEN is unset, this endpoint always returns 401.
    """
    expected = os.environ.get("ADMIN_TOKEN", "")
    header = request.headers.get("authorization", "")
    provided = header[7:] if header.lower().startswith("bearer ") else ""
    if not expected or not provided or not hmac.compare_digest(provided, expected):
        return JSONResponse({"error": "Unauthorized."}, status_code=401,
                            headers={"WWW-Authenticate": "Bearer"})
    return {
        "status": "ok",
        "uptime_sec": int(time.time() - STARTED_AT),
        "active_jobs": sum(1 for j in jobs.values()
                           if j["status"] in ("queued", "downloading")),
        "total_jobs_tracked": len(jobs),
        "metadata_cache_entries": len(_info_cache),
        "supported_platforms": len(SUPPORTED),
        "yt_dlp_present": shutil.which("yt-dlp") is not None,
        "ffmpeg_present": shutil.which("ffmpeg") is not None,
        "deno_present": shutil.which("deno") is not None,
    }


@app.get("/api/platforms")
async def api_platforms():
    """Same platform list/status the website shows — for Admin APK sync."""
    return {
        "supported_count": len(SUPPORTED),
        "unsupported_count": len(UNSUPPORTED),
        "total_count": len(PLATFORMS),
        "platforms": [
            {"name": p["name"], "domains": p["domains"], "status": p["status"],
             "supported": p["status"] == "supported", "note": p["note"],
             "color": p["color"]}
            for p in PLATFORMS
        ],
        "caps": {"max_duration_min": MAX_DURATION_SEC // 60,
                 "max_size_mb": MAX_FILE_BYTES // (1024 * 1024),
                 "max_height": MAX_HEIGHT},
    }


@app.get("/robots.txt", response_class=PlainTextResponse)
async def robots():
    base = PUBLIC_BASE_URL
    sitemap = f"{base}/sitemap.xml" if base else "/sitemap.xml"
    return (f"User-agent: *\nAllow: /\nDisallow: /api/\nSitemap: {sitemap}\n")


@app.get("/sitemap.xml")
async def sitemap():
    base = PUBLIC_BASE_URL
    paths = ["/", "/supported", "/faq", "/privacy", "/terms", "/dmca", "/contact"]
    urls = "".join(f"<url><loc>{base}{p}</loc></url>" for p in paths)
    xml = ('<?xml version="1.0" encoding="UTF-8"?>'
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
           f"{urls}</urlset>")
    return PlainTextResponse(xml, media_type="application/xml")


# ---------------------------------------------------------------- API
class InfoRequest(BaseModel):
    url: str = Field(max_length=2048)


class DownloadRequest(BaseModel):
    url: str = Field(max_length=2048)
    mode: str = Field(default="mp4", pattern="^(mp4|mp3)$")
    format_id: str | None = Field(default=None, max_length=64,
                                  pattern=r"^[A-Za-z0-9][A-Za-z0-9._\-+]*$")


@app.post("/api/info")
async def api_info(req: InfoRequest, request: Request):
    if not info_limiter.allow(client_ip(request)):
        return JSONResponse({"error": "Too many lookups — please wait a minute."},
                            status_code=429)
    try:
        url, plat = validate_url(req.url)
        info = await fetch_info(url, plat)
    except UrlError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    return info


@app.post("/api/download")
async def api_download(req: DownloadRequest, request: Request):
    if not download_limiter.allow(client_ip(request)):
        return JSONResponse({"error": "Too many downloads — please wait a few minutes."},
                            status_code=429)
    try:
        url, plat = validate_url(req.url)
    except UrlError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    job_id = secrets.token_urlsafe(24)
    jobs[job_id] = {"status": "queued", "created_at": time.time()}
    asyncio.create_task(run_download(job_id, url, plat, req.mode,
                                     req.format_id if req.mode == "mp4" else None))
    return {"job_id": job_id, "status": "queued"}


@app.get("/api/jobs/{job_id}")
async def api_job(job_id: str):
    job = jobs.get(job_id)
    if not job:
        return JSONResponse({"error": "Job not found or expired."}, status_code=404)
    out = {"status": job["status"]}
    if job["status"] == "ready":
        out.update(filename=job["filename"], size=job["size"],
                   size_label=fmt_size(job["size"]),
                   download_url=f"/api/jobs/{job_id}/file")
    if job["status"] == "error":
        out["error"] = job.get("error", "Download failed.")
    return out


@app.get("/api/jobs/{job_id}/file")
async def api_job_file(job_id: str):
    job = jobs.get(job_id)
    if not job or job["status"] != "ready" or not Path(job["file"]).is_file():
        return JSONResponse({"error": "File not ready or already downloaded/expired."},
                            status_code=404)
    path = Path(job["file"])
    media = "audio/mpeg" if path.suffix == ".mp3" else "video/mp4"

    def cleanup():
        shutil.rmtree(job.get("dir", ""), ignore_errors=True)
        jobs.pop(job_id, None)

    return FileResponse(path, media_type=media, filename=job["filename"],
                        background=BackgroundTask(cleanup))


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
