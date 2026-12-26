#!/usr/bin/env python3
"""All Social Media Downloader — public/permissioned social video downloader.

FastAPI + yt-dlp + ffmpeg. No user cookies, no login bypass, no DRM bypass:
only public or user-owned/permissioned content from an allowlist of major
social domains. Subprocesses always run with argument arrays (never shell).
"""
from __future__ import annotations

import asyncio
import hashlib
import ipaddress
import json
import os
import re
import hmac
import logging
import secrets
import shutil
import socket
import ssl
import sys
import tempfile
import time
from collections import defaultdict, deque
from pathlib import Path
from urllib.parse import quote, urljoin, urlparse

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse,
                               PlainTextResponse, Response)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.background import BackgroundTask

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
TEMPLATE_DIR = BASE_DIR / "templates"
# Placeholder public site (Firebase). Update env once the site name is confirmed.
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "https://allsocialmediavideodownload.web.app").rstrip("/")

# Free-tier caps (also stated on the site).
MAX_DURATION_SEC = 45 * 60          # 45 minutes
MAX_FILE_BYTES = 500 * 1024 * 1024  # 500 MB
MAX_HEIGHT = 1080                   # 1080p on the free server
INFO_TIMEOUT = 75                   # seconds for metadata extraction
DOWNLOAD_TIMEOUT = 20 * 60          # seconds per download job
CACHE_TTL = 10 * 60                 # metadata cache, seconds
JOB_TTL = 15 * 60                   # finished job files deleted after this
MAX_IMAGE_BYTES = 25 * 1024 * 1024  # image proxy cap: 25 MB
IMAGE_TIMEOUT = 15                  # seconds per image fetch hop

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
     "status": "supported", "color": "#e1306c", "note": "Public Reels, photos & posts are attempted. Instagram often login-walls even public posts; login-required/private stories cannot be downloaded here."},
    {"name": "Facebook", "domains": ["facebook.com", "fb.watch", "fb.com"],
     "status": "supported", "color": "#1877f2", "note": "Public videos, Reels & photos are attempted. Private/friends-only posts and login-required/private stories cannot be downloaded here."},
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
# Honest per-content-type status for the Supported page. "attempted" = we try
# the public extractor; the platform may still login-wall/block our server.
# Stories are almost always login-gated, so they usually fail here.
CONTENT_TYPES = [
    {"name": "Facebook Reel", "color": "#1877f2", "badge": "Public attempted",
     "note": "Public Facebook Reels are attempted. Login-required/private Reels cannot be downloaded here."},
    {"name": "Facebook Story", "color": "#1877f2", "badge": "Login/private: cannot download here",
     "note": "Public stories are attempted, but stories normally need a Facebook login, so login-required/private stories fail on this public website. We never use anyone's account."},
    {"name": "Facebook Photo", "color": "#1877f2", "badge": "Public attempted",
     "note": "Public Facebook photos are attempted; the image options the extractor exposes (original image or thumbnail, labelled honestly) can be downloaded."},
    {"name": "Instagram Reel", "color": "#e1306c", "badge": "Public attempted",
     "note": "Public Instagram Reels are attempted. Instagram often login-walls our server; login-required/private Reels cannot be downloaded here."},
    {"name": "Instagram Story", "color": "#e1306c", "badge": "Login/private: cannot download here",
     "note": "Public stories are attempted, but stories normally need an Instagram login, so login-required/private stories fail on this public website. We never use anyone's account."},
    {"name": "Instagram Photo", "color": "#e1306c", "badge": "Public attempted",
     "note": "Public Instagram photo posts are attempted; the image options the extractor exposes (original image or thumbnail, labelled honestly) can be downloaded."},
    {"name": "Photo / Video / Music", "color": "#7c4dff", "badge": "Public attempted",
     "note": "One paste box handles public photo, video and music links: MP4 with sound (all qualities), MP3, and image download where the extractor exposes an image."},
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
image_limiter = RateLimiter(60, 600)      # 60 image downloads / 10 min / IP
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


# Fast, safe options: single item only, short socket timeout and one retry so
# a blocked platform (e.g. YouTube bot-checking a datacenter IP) fails fast
# with an honest message instead of hanging. TLS verification stays ON.
YTDLP_BASE = [
    "--no-playlist", "--no-warnings", "--no-progress",
    "--socket-timeout", "15", "--retries", "1", "--fragment-retries", "1",
    "--extractor-retries", "1",
]


def friendly_error(stderr: str, url: str = "") -> str:
    s = (stderr or "").lower()
    path = urlparse(url).path.lower() if url else ""
    is_story = "/stories/" in path or path.endswith("/story.php") or "/story/" in path
    if "sign in to confirm" in s or "not a bot" in s:
        return ("The platform is bot-checking our free server right now "
                "(this often happens to YouTube on datacenter IPs), so this "
                "link cannot be fetched here at the moment. Please try again "
                "in a few minutes.")
    if ("login required" in s or "log in" in s or "cookies" in s
            or "authentication" in s or "private" in s
            or "friends only" in s or "followers only" in s):
        kind = "story" if is_story else "post"
        return (f"This {kind} needs a login or is private, so it cannot be "
                "downloaded here on this public website. Only public "
                "photo/video/music works — we never use anyone's account "
                "or cookies.")
    if is_story and ("unsupported url" in s or "unable to extract" in s
                     or "no video" in s or "not found" in s or "404" in s):
        return ("This story could not be fetched without a login. "
                "Login-required/private stories cannot be downloaded here "
                "on this public website.")
    if "unsupported url" in s or "no video" in s or "unable to extract" in s:
        return ("No downloadable photo, video or music was found at that "
                "link. Check the link points to a single public post. "
                "Login-required/private content cannot be downloaded here.")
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
    return ("Could not fetch this link. Make sure it is a single public "
            "photo/video/music post and try again. Login-required/private "
            "content cannot be downloaded here.")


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


IMAGE_EXTS = {"jpg", "jpeg", "png", "webp", "gif", "avif", "bmp"}


def _image_ext(url: str, ext: str | None) -> str | None:
    if ext and ext.lower() in IMAGE_EXTS:
        return "jpg" if ext.lower() == "jpeg" else ext.lower()
    suffix = Path(urlparse(url).path).suffix.lstrip(".").lower()
    if suffix in IMAGE_EXTS:
        return "jpg" if suffix == "jpeg" else suffix
    return None


def collect_images(data: dict, source_url: str = "") -> list[dict]:
    """Images yt-dlp exposes, labelled honestly.

    Image *formats* (photo posts) are the original image; entries in
    ``thumbnails`` / ``thumbnail`` are thumbnails (a video thumbnail is NOT
    the original photo, and we never label it as one).
    """
    found: dict[str, dict] = {}

    def add(url, kind, width=None, height=None, ext=None):
        if not url or not isinstance(url, str):
            return
        if urlparse(url).scheme != "https":  # proxy only ever fetches https
            return
        existing = found.get(url)
        if existing:
            if kind == "original":
                existing["kind"] = "original"
                existing["label"] = "Original image"
            existing["width"] = existing["width"] or width
            existing["height"] = existing["height"] or height
            return
        found[url] = {
            "image_id": hashlib.sha256(url.encode()).hexdigest()[:16],
            "kind": kind,
            "label": "Original image" if kind == "original" else "Thumbnail",
            "width": width, "height": height,
            "dimensions_label": (f"{width}×{height}" if width and height else None),
            "ext": _image_ext(url, ext),
            "preview_url": url,
        }

    def walk(node: dict, depth: int = 0):
        if not isinstance(node, dict) or depth > 2:
            return
        for f in node.get("formats") or []:
            if (f.get("ext") or "").lower() in IMAGE_EXTS and f.get("url"):
                add(f["url"], "original", f.get("width"), f.get("height"),
                    f.get("ext"))
        for t in node.get("thumbnails") or []:
            if isinstance(t, dict):
                add(t.get("url"), "thumbnail", t.get("width"), t.get("height"))
        add(node.get("thumbnail"), "thumbnail")
        for entry in (node.get("entries") or [])[:20]:
            if entry:
                walk(entry, depth + 1)

    walk(data)
    images = list(found.values())
    for img in images:
        img["dimensions_label"] = (
            f"{img['width']}×{img['height']}"
            if img["width"] and img["height"] else None)
        img["download_url"] = (
            f"/api/image?url={quote(source_url, safe='')}"
            f"&image_id={img['image_id']}" if source_url else None)
    originals = sorted((i for i in images if i["kind"] == "original"),
                       key=lambda i: (i["width"] or 0) * (i["height"] or 0),
                       reverse=True)
    thumbs = sorted((i for i in images if i["kind"] != "original"),
                    key=lambda i: (i["width"] or 0) * (i["height"] or 0),
                    reverse=True)[:8]  # largest thumbnail sizes only
    return (originals + thumbs)[:24]


def shape_info(data: dict, plat: dict, source_url: str = "") -> dict:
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
        "images": collect_images(data, source_url),
        "has_video": any(f["has_video"] for f in formats),
        "has_audio": any(f["has_audio"] for f in formats),
        "caps": {"max_duration_min": MAX_DURATION_SEC // 60,
                 "max_size_mb": MAX_FILE_BYTES // (1024 * 1024),
                 "max_height": MAX_HEIGHT,
                 "max_image_mb": MAX_IMAGE_BYTES // (1024 * 1024)},
        "over_duration_cap": bool(duration and duration > MAX_DURATION_SEC),
    }


_info_inflight: dict[str, asyncio.Task] = {}


async def _fetch_info_uncached(url: str, plat: dict) -> dict:
    async with info_semaphore:
        code, out, err = await run_ytdlp(
            [*YTDLP_BASE, "--dump-single-json", "--skip-download", "--", url],
            timeout=INFO_TIMEOUT)
    if code != 0 or not out.strip():
        raise UrlError(friendly_error(err, url))
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        raise UrlError("The platform returned unreadable data. Please try again.")
    if data.get("_type") == "playlist" and data.get("entries"):
        entries = [e for e in data["entries"] if e]
        if entries:
            # First entry drives title/formats; keep all entries so carousel
            # photo posts still expose every image the extractor returned.
            merged = dict(entries[0])
            merged["entries"] = entries
            data = merged
    info = shape_info(data, plat, source_url=url)
    if len(_info_cache) > 200:
        _info_cache.clear()
    _info_cache[url] = (time.time(), info)
    return info


async def fetch_info(url: str, plat: dict) -> dict:
    """Metadata with a 10-minute cache; concurrent lookups of the same link
    share one yt-dlp run instead of queueing duplicates."""
    cached = _info_cache.get(url)
    if cached and time.time() - cached[0] < CACHE_TTL:
        return cached[1]
    task = _info_inflight.get(url)
    if task is None:
        task = asyncio.create_task(_fetch_info_uncached(url, plat))
        _info_inflight[url] = task
        task.add_done_callback(lambda _t, u=url: _info_inflight.pop(u, None))
    return await asyncio.shield(task)


# ------------------------------------------------------- image proxy (SSRF-safe)
# The client never supplies an image URL. It supplies the *page* link plus an
# image_id from /api/info; the server re-derives the image URL from the
# extractor result for that page (cached) and only then fetches it, with:
# https only, no credentials/non-standard ports, every resolved IP must be
# public, the TLS connection goes to a validated IP (no DNS-rebinding gap),
# redirects re-validated hop by hop, image content-type only, 25 MB cap.
IMAGE_CONTENT_TYPES = {
    "image/jpeg": "jpg", "image/png": "png", "image/webp": "webp",
    "image/gif": "gif", "image/avif": "avif", "image/bmp": "bmp",
}


def _public_ips(host: str) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        raise UrlError("That image could not be downloaded. Please try again.")
    ips = []
    for info in infos:
        ip = info[4][0]
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            raise UrlError("That image could not be downloaded. Please try again.")
        if (not addr.is_global or addr.is_private or addr.is_loopback
                or addr.is_link_local or addr.is_multicast
                or addr.is_reserved or addr.is_unspecified):
            raise UrlError("That image could not be downloaded. Please try again.")
        if ip not in ips:
            ips.append(ip)
    if not ips:
        raise UrlError("That image could not be downloaded. Please try again.")
    return ips


def _read_exact(f, n: int) -> bytes:
    chunks, remaining = [], n
    while remaining > 0:
        chunk = f.read(min(remaining, 65536))
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)


def _fetch_image_once(url: str) -> tuple[int, dict, bytes]:
    parts = urlparse(url)
    if parts.scheme != "https" or parts.username or parts.password:
        raise UrlError("That image could not be downloaded. Please try again.")
    host = (parts.hostname or "").lower()
    try:
        port = parts.port
    except ValueError:
        port = -1
    if not host or port not in (None, 443):
        raise UrlError("That image could not be downloaded. Please try again.")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if not literal.is_global or literal.is_private:
            raise UrlError("That image could not be downloaded. Please try again.")
        ips = [host]
    else:
        ips = _public_ips(host)
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    last_exc: Exception | None = None
    for ip in ips:
        try:
            raw = socket.create_connection((ip, 443), timeout=IMAGE_TIMEOUT)
            try:
                ctx = ssl.create_default_context()
                with ctx.wrap_socket(raw, server_hostname=host) as tls:
                    tls.settimeout(IMAGE_TIMEOUT)
                    request = (
                        f"GET {path} HTTP/1.1\r\nHost: {host}\r\n"
                        "User-Agent: Mozilla/5.0 (compatible; AllSocialDown/1.0)\r\n"
                        "Accept: image/*\r\nAccept-Encoding: identity\r\n"
                        "Connection: close\r\n\r\n")
                    tls.sendall(request.encode("ascii", "ignore"))
                    f = tls.makefile("rb")
                    status_line = f.readline(8192).decode("iso-8859-1", "replace")
                    m = re.match(r"HTTP/\d\.\d\s+(\d{3})", status_line)
                    if not m:
                        raise UrlError("That image could not be downloaded. Please try again.")
                    status = int(m.group(1))
                    headers: dict[str, str] = {}
                    for _ in range(100):
                        line = f.readline(8192)
                        if line in (b"\r\n", b"\n", b""):
                            break
                        if b":" in line:
                            k, v = line.split(b":", 1)
                            headers[k.strip().lower().decode("iso-8859-1")] = \
                                v.strip().decode("iso-8859-1")
                    if status in (301, 302, 303, 307, 308):
                        return status, headers, b""
                    if status != 200:
                        raise UrlError("That image could not be downloaded. Please try again.")
                    ctype = (headers.get("content-type") or "").split(";")[0].strip().lower()
                    if ctype not in IMAGE_CONTENT_TYPES:
                        raise UrlError("That link did not return an image, so nothing was downloaded.")
                    declared = headers.get("content-length")
                    if declared and declared.isdigit() and int(declared) > MAX_IMAGE_BYTES:
                        raise UrlError("That image is larger than our 25 MB limit.")
                    body = bytearray()
                    if (headers.get("transfer-encoding") or "").lower() == "chunked":
                        while True:
                            size_line = f.readline(8192).strip().split(b";")[0]
                            try:
                                size = int(size_line or b"0", 16)
                            except ValueError:
                                raise UrlError("That image could not be downloaded. Please try again.")
                            if size == 0:
                                break
                            body += _read_exact(f, size)
                            f.readline(8192)  # trailing CRLF
                            if len(body) > MAX_IMAGE_BYTES:
                                raise UrlError("That image is larger than our 25 MB limit.")
                    elif declared and declared.isdigit():
                        body += _read_exact(f, int(declared))
                    else:
                        while len(body) <= MAX_IMAGE_BYTES:
                            chunk = f.read(65536)
                            if not chunk:
                                break
                            body += chunk
                    if len(body) > MAX_IMAGE_BYTES:
                        raise UrlError("That image is larger than our 25 MB limit.")
                    if not body:
                        raise UrlError("That image could not be downloaded. Please try again.")
                    headers["content-type"] = ctype
                    return status, headers, bytes(body)
            finally:
                try:
                    raw.close()
                except OSError:
                    pass
        except UrlError:
            raise
        except (OSError, ssl.SSLError) as exc:  # try next validated IP
            last_exc = exc
            continue
    raise UrlError("That image could not be downloaded. Please try again.") from last_exc


def fetch_image_bytes(url: str) -> tuple[bytes, str]:
    """Fetch an extractor-supplied image URL with full SSRF validation."""
    current = url
    for _ in range(4):  # initial + up to 3 redirects, each re-validated
        status, headers, body = _fetch_image_once(current)
        if status in (301, 302, 303, 307, 308):
            location = headers.get("location")
            if not location:
                break
            current = urljoin(current, location)
            continue
        return body, headers["content-type"]
    raise UrlError("That image could not be downloaded. Please try again.")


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
            raise UrlError(friendly_error(err, url))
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
app = FastAPI(title="All Social Media Downloader", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Frontend may live on Firebase (*.web.app / *.firebaseapp.com) while the API
# runs on Render (*.onrender.com); Admin APK uses the same API.
# CORS locked to this site's own origins only (placeholder + name candidates
# until the Firebase site name is confirmed, then trim to the real one).
# Requests with no Origin header (Admin APK, curl) are unaffected by CORS and
# may use the public endpoints; they are still rate-limited.
ALLOWED_ORIGINS = [
    "https://allsocialmediavideodownload.web.app",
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
        "style-src 'self'; script-src 'self'; "
        "connect-src 'self' https://all-social-down-4i5w.onrender.com; "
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


def content_type_cards() -> str:
    cards = []
    for c in CONTENT_TYPES:
        badge_cls = "no" if c["badge"].startswith("Login") else "ok"
        cards.append(
            f'<article class="platform-card"><div class="platform-head">'
            f'<span class="dot" style="background:{c["color"]}"></span>'
            f'<h3>{c["name"]}</h3>'
            f'<span class="badge {badge_cls}">{c["badge"]}</span></div>'
            f'<p>{c["note"]}</p></article>')
    return "\n".join(cards)


@app.get("/", response_class=HTMLResponse)
async def home():
    chips = "".join(
        f'<span class="chip"><span class="dot" style="background:{p["color"]}"></span>{p["name"]}</span>'
        for p in SUPPORTED)
    return render_page(
        "home.html",
        "All Social Media Downloader – Photo, Video & Music Downloader MP4 MP3 Image",
        "Paste a public YouTube, Instagram, Facebook, TikTok, X or other social photo, "
        "video or music link, see every quality, and download MP4 with sound, MP3 or image. "
        "Free, no sign-up. Login-required/private stories cannot be downloaded here.",
        "/", {"{{PLATFORM_CHIPS}}": chips})


@app.get("/supported", response_class=HTMLResponse)
async def supported():
    return render_page(
        "supported.html",
        f"Supported Platforms ({len(SUPPORTED)} of {len(PLATFORMS)} listed) — All Social Media Downloader",
        "Honest platform list: which social sites work for public photo/video/music downloads "
        "here (including Facebook/Instagram Reel, Story and Photo status), and which "
        "(Threads, WhatsApp, Moj, ShareChat, Josh, Roposo, Telegram) do not yet.",
        "/supported",
        {"{{SUPPORTED_CARDS}}": platform_cards(SUPPORTED),
         "{{UNSUPPORTED_CARDS}}": platform_cards(UNSUPPORTED),
         "{{CONTENT_TYPE_CARDS}}": content_type_cards()})


@app.get("/privacy", response_class=HTMLResponse)
async def privacy():
    return render_page("privacy.html", "Privacy Policy — All Social Media Downloader",
                       "What All Social Media Downloader collects (almost nothing), how downloads are processed and deleted.",
                       "/privacy")


@app.get("/terms", response_class=HTMLResponse)
async def terms():
    return render_page("terms.html", "Terms of Use — All Social Media Downloader",
                       "Terms for using All Social Media Downloader: public/permissioned content only, free limits, no DRM or login bypass.",
                       "/terms")


@app.get("/dmca", response_class=HTMLResponse)
async def dmca():
    return render_page("dmca.html", "DMCA / Copyright — All Social Media Downloader",
                       "Copyright policy and takedown contact for All Social Media Downloader.",
                       "/dmca")


@app.get("/contact", response_class=HTMLResponse)
async def contact():
    return render_page("contact.html", "Contact — All Social Media Downloader",
                       "Contact All Social Media Downloader by email, Instagram or YouTube.",
                       "/contact")


@app.get("/faq", response_class=HTMLResponse)
async def faq():
    return render_page("faq.html", "FAQ — All Social Media Downloader",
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
    started = time.monotonic()
    try:
        url, plat = validate_url(req.url)
        was_cached = bool(_info_cache.get(url)
                          and time.time() - _info_cache[url][0] < CACHE_TTL)
        info = await fetch_info(url, plat)
    except UrlError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    # Copy so per-request timing never mutates the cached entry.
    return {**info, "cached": was_cached,
            "elapsed_ms": int((time.monotonic() - started) * 1000)}


@app.get("/api/image")
async def api_image(url: str, image_id: str, request: Request):
    """Download one image from /api/info as an attachment.

    Only image URLs the extractor returned for this exact page link are
    fetchable: the client sends the page link + image_id, never an image
    URL, and the server looks the URL up in the (cached) extractor result.
    """
    if not image_limiter.allow(client_ip(request)):
        return JSONResponse({"error": "Too many image downloads — please wait a few minutes."},
                            status_code=429)
    if not re.fullmatch(r"[a-f0-9]{16}", image_id or ""):
        return JSONResponse({"error": "That image option is not valid. Fetch the link again."},
                            status_code=400)
    try:
        page_url, plat = validate_url(url)
        info = await fetch_info(page_url, plat)
        image = next((i for i in info.get("images") or []
                      if i["image_id"] == image_id), None)
        if image is None:
            return JSONResponse(
                {"error": "That image option is no longer available. Fetch the link again."},
                status_code=404)
        body, content_type = await asyncio.to_thread(
            fetch_image_bytes, image["preview_url"])
    except UrlError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    ext = IMAGE_CONTENT_TYPES[content_type]
    filename = sanitize_filename(
        f"{info['title']} {image['label']}", ext)
    return Response(
        content=body, media_type=content_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"',
                 "Cache-Control": "private, no-store"})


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
