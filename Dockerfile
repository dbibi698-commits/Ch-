# All Social Down — Render free tier (Docker web service, binds $PORT).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=10000

# ffmpeg for merging video+audio / MP3 extraction; curl+unzip for Deno.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg curl ca-certificates unzip \
 && rm -rf /var/lib/apt/lists/*

# Deno: JS runtime yt-dlp needs for full YouTube extraction (EJS).
# Pinned release, official dl.deno.land zip (~40 MB). Render runs linux/amd64.
ARG DENO_VERSION=2.5.4
RUN curl -fsSL "https://dl.deno.land/release/v${DENO_VERSION}/deno-x86_64-unknown-linux-gnu.zip" -o /tmp/deno.zip \
 && unzip -q /tmp/deno.zip -d /usr/local/bin \
 && rm /tmp/deno.zip \
 && deno --version

WORKDIR /app
COPY requirements.txt .
# yt-dlp[default] pulls the latest yt-dlp + yt-dlp-ejs solver scripts.
RUN pip install --no-cache-dir --upgrade pip \
 && pip install --no-cache-dir -r requirements.txt \
 && yt-dlp --version && ffmpeg -version | head -1

COPY main.py .
COPY static ./static
COPY templates ./templates

# Run as non-root; temp download dirs go to /tmp (writable).
RUN useradd --create-home --uid 10001 appuser \
 && chown -R appuser:appuser /app
USER appuser

EXPOSE 10000
HEALTHCHECK --interval=60s --timeout=10s --start-period=40s \
  CMD python -c "import os,urllib.request; urllib.request.urlopen(f\"http://127.0.0.1:{os.environ.get('PORT','10000')}/health\", timeout=5)" || exit 1

# Render injects $PORT. --proxy-headers so rate limiting sees the real client IP.
CMD ["sh", "-c", "exec uvicorn main:app --host 0.0.0.0 --port ${PORT:-10000} --workers 1 --no-access-log --proxy-headers --forwarded-allow-ips='*'"]
