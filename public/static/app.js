"use strict";
/* API base: same-origin by default; on Firebase set window.ASD_API_BASE
   in static/config.js to the Render backend URL. */
const API_BASE = (window.ASD_API_BASE || "").replace(/\/$/, "");
/* Instant platform + content-type auto-detect (client-side, no network).
   One paste box handles photo / video / music links. */
const PLATFORMS = [
  ["YouTube", "#ff0033", ["youtube.com", "youtu.be", "youtube-nocookie.com"], true],
  ["Instagram", "#e1306c", ["instagram.com"], true],
  ["Facebook", "#1877f2", ["facebook.com", "fb.watch", "fb.com"], true],
  ["TikTok", "#25f4ee", ["tiktok.com"], true],
  ["X (Twitter)", "#e7e9ea", ["x.com", "twitter.com"], true],
  ["Pinterest", "#e60023", ["pinterest.com", "pin.it"], true],
  ["Reddit", "#ff4500", ["reddit.com", "redd.it"], true],
  ["Snapchat", "#fffc00", ["snapchat.com"], true],
  ["LinkedIn", "#0a66c2", ["linkedin.com"], true],
  ["Vimeo", "#1ab7ea", ["vimeo.com"], true],
  ["Dailymotion", "#9a9a9a", ["dailymotion.com", "dai.ly"], true],
  ["Twitch", "#9146ff", ["twitch.tv"], true],
  ["Likee", "#ff2d55", ["likee.video"], true],
  ["SoundCloud", "#ff5500", ["soundcloud.com"], true],
  ["Bilibili", "#00a1d6", ["bilibili.com", "b23.tv"], true],
  ["Bluesky", "#0285ff", ["bsky.app"], true],
  ["Tumblr", "#8aa0b8", ["tumblr.com"], true],
  ["Threads", "#888888", ["threads.com", "threads.net"], false],
  ["WhatsApp", "#25d366", ["whatsapp.com"], false],
  ["Moj", "#888888", ["mojapp.in"], false],
  ["ShareChat", "#888888", ["sharechat.com"], false],
  ["Josh", "#888888", ["myjosh.in"], false],
  ["Roposo", "#888888", ["roposo.com"], false],
  ["Telegram", "#229ed9", ["t.me", "telegram.org"], false],
];

/* Content-type patterns per platform. kind is shown to the user; story
   kinds carry the honest login/private warning. */
function contentKind(name, host, path) {
  const p = path.toLowerCase();
  if (name === "Facebook") {
    if (/^\/(reel|reels)(\/|$)/.test(p) || host === "fb.watch") return "Facebook Reel";
    if (/^\/stories(\/|$)/.test(p) || p === "/story.php" || /^\/story(\/|$)/.test(p)) return "Facebook Story";
    if (/^\/(photo|photos)(\/|$)/.test(p) || p === "/photo.php" || /^\/[^/]+\/photos(\/|$)/.test(p)) return "Facebook Photo";
    if (/^\/(watch|videos?)(\/|$)/.test(p) || /^\/[^/]+\/videos(\/|$)/.test(p)) return "Facebook Video";
    return "Facebook post";
  }
  if (name === "Instagram") {
    if (/^\/(reel|reels)(\/|$)/.test(p)) return "Instagram Reel";
    if (/^\/stories(\/|$)/.test(p)) return "Instagram Story";
    if (/^\/p(\/|$)/.test(p)) return "Instagram Photo";
    if (/^\/tv(\/|$)/.test(p)) return "Instagram Video";
    return "Instagram post";
  }
  if (name === "YouTube") {
    if (/^\/shorts(\/|$)/.test(p)) return "YouTube Short";
    if (host === "music.youtube.com") return "YouTube Music";
    return "YouTube Video";
  }
  if (name === "SoundCloud") return "Music track";
  if (name === "Pinterest") return "Pinterest Pin (photo/video)";
  if (name === "Snapchat") return "Snapchat Spotlight";
  return name + " post";
}

const $ = (id) => document.getElementById(id);
const input = $("urlInput"), detectDot = document.querySelector("#platformDetect .dot"),
      detectName = $("platformName"), result = $("result"), fetchBtn = $("fetchBtn");

function detect(raw) {
  const text = (raw || "").trim();
  if (!text) return null;
  let parsed;
  try { parsed = new URL(text.includes("://") ? text : "https://" + text); }
  catch { return { unknown: true }; }
  const host = parsed.hostname.toLowerCase();
  for (const [name, color, domains, supported] of PLATFORMS) {
    if (domains.some((d) => host === d || host.endsWith("." + d))) {
      const kind = contentKind(name, host, parsed.pathname);
      return { name, color, supported, kind, isStory: / Story$/.test(kind) };
    }
  }
  return { unknown: true, host };
}

function refreshDetect() {
  const t0 = performance.now();
  const d = detect(input.value);
  const ms = Math.max(0.1, performance.now() - t0);
  const timing = ` · detected in ${ms.toFixed(1)} ms`;
  if (!d) {
    detectDot.className = "dot idle"; detectDot.style.background = "";
    detectName.textContent = "Waiting for your link…";
  } else if (d.unknown) {
    detectDot.className = "dot"; detectDot.style.background = "#ff6b81";
    detectName.textContent = "⚠ This website is not in our supported list" + timing;
  } else if (!d.supported) {
    detectDot.className = "dot"; detectDot.style.background = d.color;
    detectName.textContent = `${d.name} detected — not supported yet (see Supported page)` + timing;
  } else if (d.isStory) {
    detectDot.className = "dot"; detectDot.style.background = d.color;
    detectName.textContent = `✓ ${d.kind} detected — public attempted; ` +
      `login-required/private stories cannot be downloaded here` + timing;
  } else {
    detectDot.className = "dot"; detectDot.style.background = d.color;
    detectName.textContent = `✓ ${d.kind} detected — ready!` + timing;
  }
  return d;
}
input.addEventListener("input", refreshDetect);
/* Instant detect on paste, then fetch right away for supported links. */
input.addEventListener("paste", () => {
  requestAnimationFrame(() => {
    const d = refreshDetect();
    if (d && !d.unknown && d.supported && input.value.trim()) fetchInfo();
  });
});
input.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); fetchInfo(); }
});

$("pasteBtn").addEventListener("click", async () => {
  try {
    input.value = await navigator.clipboard.readText();
    refreshDetect(); input.focus();
    if (input.value.trim()) fetchInfo();
  } catch { input.focus(); showStatus("Clipboard access was blocked — long-press / Ctrl+V to paste.", true); }
});
$("clearBtn").addEventListener("click", () => {
  input.value = ""; refreshDetect(); result.className = "result hidden"; result.innerHTML = ""; input.focus();
});
const box = $("pasteBox");
["dragenter", "dragover"].forEach((ev) => box.addEventListener(ev, (e) => { e.preventDefault(); box.classList.add("drag"); }));
["dragleave", "drop"].forEach((ev) => box.addEventListener(ev, (e) => { e.preventDefault(); box.classList.remove("drag"); }));
box.addEventListener("drop", (e) => {
  const text = e.dataTransfer.getData("text/plain") || e.dataTransfer.getData("text/uri-list");
  if (text) { input.value = text.trim(); refreshDetect(); fetchInfo(); }
});

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}
function showStatus(html, isError) {
  result.className = "result";
  result.innerHTML = `<div class="status${isError ? " error" : ""}">${html}</div>`;
  result.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

/* Skeleton card + elapsed progress timer while the server fetches metadata,
   so the wait is visible instead of a frozen page. */
let progressTimer = null;
function showSkeleton(kindLabel) {
  const started = performance.now();
  result.className = "result";
  result.innerHTML = `<div class="card skeleton-card" aria-busy="true">
    <div class="media-head">
      <div class="skel skel-thumb"></div>
      <div class="skel-lines">
        <div class="skel skel-line w40"></div>
        <div class="skel skel-line w90"></div>
        <div class="skel skel-line w60"></div>
      </div>
    </div>
    <div class="qualities">
      <div class="skel skel-q"></div><div class="skel skel-q"></div><div class="skel skel-q"></div>
    </div>
    <div class="progress-wrap">
      <div class="progress-bar"><span id="progressFill"></span></div>
      <p class="progress-text"><span class="spinner"></span><span id="progressMsg">Fetching ${esc(kindLabel || "photo/video/music")}…</span>
        <strong id="progressTime">0.0s</strong></p>
      <p class="meta">First request after idle can take ~1 minute while the free server wakes up. Repeat links are cached.</p>
    </div>
  </div>`;
  result.scrollIntoView({ behavior: "smooth", block: "nearest" });
  const timeEl = $("progressTime"), msgEl = $("progressMsg"), fillEl = $("progressFill");
  clearInterval(progressTimer);
  progressTimer = setInterval(() => {
    const sec = (performance.now() - started) / 1000;
    if (timeEl) timeEl.textContent = sec.toFixed(1) + "s";
    if (fillEl) fillEl.style.width = Math.min(92, 8 + sec * 4) + "%";
    if (msgEl) {
      msgEl.textContent = sec < 3 ? "Fetching qualities from the platform…"
        : sec < 15 ? "Platform is responding slowly — still fetching…"
        : sec < 45 ? "Free server may be waking up — still fetching…"
        : "Taking unusually long — the platform may be blocking our server…";
    }
  }, 100);
}
function stopProgress() { clearInterval(progressTimer); progressTimer = null; }

async function postJSON(path, body) {
  const r = await fetch(API_BASE + path, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.error || `Request failed (${r.status})`);
  return data;
}

let currentUrl = "";
let fetchSeq = 0;
async function fetchInfo() {
  const url = input.value.trim();
  if (!url) { showStatus("Paste a photo, video or music link first.", true); input.focus(); return; }
  const d = refreshDetect();
  currentUrl = url;
  const seq = ++fetchSeq;
  fetchBtn.disabled = true; fetchBtn.textContent = "Fetching…";
  showSkeleton(d && d.kind ? d.kind : null);
  try {
    const info = await postJSON("/api/info", { url });
    if (seq !== fetchSeq) return;  // a newer paste superseded this fetch
    stopProgress();
    renderInfo(info);
  } catch (err) {
    if (seq !== fetchSeq) return;
    stopProgress();
    let msg = err.message;
    if (d && d.isStory && !/login|private/i.test(msg)) {
      msg += " Login-required/private stories cannot be downloaded here on this public website.";
    }
    showStatus("❌ " + esc(msg), true);
  } finally {
    if (seq === fetchSeq) {
      fetchBtn.disabled = false; fetchBtn.textContent = "Fetch qualities →";
    }
  }
}
fetchBtn.addEventListener("click", fetchInfo);

function imageCards(info) {
  const images = info.images || [];
  if (!images.length) return "";
  const cards = images.map((img) => {
    const href = API_BASE + "/api/image?url=" + encodeURIComponent(currentUrl) +
                 "&image_id=" + encodeURIComponent(img.image_id);
    const dims = img.dimensions_label ? esc(img.dimensions_label) + " px" : "Size unknown";
    return `<div class="qcard image-card">
      ${img.preview_url ? `<img src="${esc(img.preview_url)}" alt="${esc(img.label)} preview" loading="lazy">` : ""}
      <h3>${esc(img.label)}</h3>
      <span class="tag ${img.kind === "original" ? "best" : "compat"}">${img.kind === "original" ? "ORIGINAL IMAGE" : "THUMBNAIL"}</span>
      <p>${dims}${img.ext ? " · " + esc(img.ext.toUpperCase()) : ""}</p>
      <a class="btn ${img.kind === "original" ? "primary" : ""}" href="${esc(href)}" download>⬇ Download image</a>
    </div>`;
  }).join("");
  return `<h3 class="section-title">🖼 Photo / image download</h3>
    <p class="meta">Labelled honestly: “Original image” is the photo file the platform exposes;
    “Thumbnail” is only the preview image. Max 25 MB.</p>
    <div class="qualities">${cards}</div>`;
}

function renderInfo(info) {
  const videoFormats = (info.formats || []).filter((f) => f.has_video);
  const hasAudio = (info.formats || []).some((f) => f.has_audio);
  const hasImages = (info.images || []).length > 0;
  const seen = new Set(); const cards = [];
  for (const f of videoFormats) {
    const key = `${f.height || f.label}-${f.fps || ""}-${f.vcodec || ""}`;
    if (seen.has(key) && !f.best) continue;
    seen.add(key);
    const tags = [
      f.best ? '<span class="tag best">★ BEST MP4</span>' : "",
      f.highest && !f.best ? '<span class="tag compat">Highest quality</span>' : "",
      f.compatible_mp4 ? '<span class="tag compat">MP4 · plays everywhere</span>' : "",
      f.over_free_cap ? `<span class="tag cap">Over ${info.caps.max_height}p free cap</span>` : "",
    ].join(" ");
    cards.push(`<div class="qcard${f.best ? " best" : ""}">
      <h3>${esc(f.label)}</h3>${tags}
      <p>${esc([f.vcodec, f.has_audio ? f.acodec : "sound merged in"].filter(Boolean).join(" + "))}</p>
      <p>${f.filesize_label ? "≈ " + esc(f.filesize_label) : "Size unknown until download"}</p>
      <button class="btn ${f.best ? "primary" : ""}" data-mode="mp4" data-format="${esc(f.format_id)}"
        ${f.over_free_cap ? "disabled" : ""}>⬇ MP4 with sound</button>
    </div>`);
  }
  if (!cards.length && !hasImages && !hasAudio) {
    // No format list at all (some extractors): offer the generic best MP4.
    cards.push(`<div class="qcard best"><h3>Best MP4</h3><span class="tag best">★ BEST</span>
      <p>Highest quality up to ${info.caps.max_height}p, sound merged in.</p>
      <button class="btn primary" data-mode="mp4">⬇ MP4 with sound</button></div>`);
  }
  if (hasAudio || videoFormats.length) {
    cards.push(`<div class="qcard"><h3>MP3 Audio</h3><span class="tag compat">192 kbps</span>
      <p>${videoFormats.length ? "Audio only, extracted from the video." : "Music/audio download."}</p>
      <button class="btn" data-mode="mp3">⬇ Download MP3</button></div>`);
  }
  const kindNote = (!videoFormats.length && hasImages && !hasAudio)
    ? '<p class="meta">📸 Photo post — download the image below.</p>'
    : (!videoFormats.length && hasAudio)
      ? '<p class="meta">🎵 Music/audio post — download the MP3 below.</p>' : "";

  result.className = "result";
  result.innerHTML = `<div class="card">
    <div class="media-head">
      ${info.thumbnail ? `<img src="${esc(info.thumbnail)}" alt="Post thumbnail" loading="lazy">` : ""}
      <div>
        <span class="tag compat">${esc(info.platform)}</span>
        ${info.cached ? '<span class="tag compat">cached · instant</span>' : ""}
        <h2>${esc(info.title)}</h2>
        <p class="meta">${esc(info.uploader || "")}${info.duration_label ? " · ⏱ " + esc(info.duration_label) : ""}</p>
        ${kindNote}
        ${info.over_duration_cap ? `<p class="meta" style="color:var(--bad)">⚠ Longer than the free ${info.caps.max_duration_min}-minute limit.</p>` : ""}
      </div>
    </div>
    ${cards.length ? `<div class="qualities">${cards.join("")}</div>` : ""}
    ${imageCards(info)}
    <div id="jobStatus"></div>
  </div>`;
  result.querySelectorAll("button[data-mode]").forEach((btn) =>
    btn.addEventListener("click", () => startDownload(btn)));
  result.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

async function startDownload(btn) {
  const status = $("jobStatus");
  const all = result.querySelectorAll("button[data-mode]");
  all.forEach((b) => (b.disabled = true));
  const started = performance.now();
  const elapsed = () => ((performance.now() - started) / 1000).toFixed(0) + "s";
  status.innerHTML = '<div class="status"><span class="spinner"></span>Starting download on the server…</div>';
  try {
    const job = await postJSON("/api/download", {
      url: currentUrl, mode: btn.dataset.mode,
      format_id: btn.dataset.format || null,
    });
    for (;;) {
      await new Promise((r) => setTimeout(r, 2000));
      const r = await fetch(`${API_BASE}/api/jobs/${encodeURIComponent(job.job_id)}`);
      const data = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(data.error || "Job expired — fetch the link again.");
      if (data.status === "queued") {
        status.innerHTML = `<div class="status"><span class="spinner"></span>Queued (${elapsed()}) — one download runs at a time on the free server…</div>`;
      } else if (data.status === "downloading") {
        status.innerHTML = `<div class="status"><span class="spinner"></span>Downloading & merging video + sound… (${elapsed()}) keep this tab open.</div>`;
      } else if (data.status === "ready") {
        status.innerHTML = `<div class="status">✅ Ready (${esc(data.size_label || "")}) — your download is starting.
          <a href="${esc(API_BASE + data.download_url)}" download>Tap here if it does not start</a>.
          The file is deleted from our server after this download.</div>`;
        const a = document.createElement("a");
        a.href = API_BASE + data.download_url; a.download = data.filename || "";
        document.body.appendChild(a); a.click(); a.remove();
        break;
      } else if (data.status === "error") {
        throw new Error(data.error || "Download failed.");
      }
    }
  } catch (err) {
    status.innerHTML = `<div class="status error">❌ ${esc(err.message)}</div>`;
  } finally {
    all.forEach((b) => { if (!b.closest(".qcard")?.querySelector(".tag.cap")) b.disabled = false; });
  }
}
refreshDetect();
