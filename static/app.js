"use strict";
/* API base: same-origin by default; on Firebase set window.ASD_API_BASE
   in static/config.js to the Render backend URL. */
const API_BASE = (window.ASD_API_BASE || "").replace(/\/$/, "");
/* Instant platform auto-detect (client-side, no network) + info/download flow. */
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

const $ = (id) => document.getElementById(id);
const input = $("urlInput"), detectDot = document.querySelector("#platformDetect .dot"),
      detectName = $("platformName"), result = $("result"), fetchBtn = $("fetchBtn");

function detect(raw) {
  const text = (raw || "").trim();
  if (!text) return null;
  let host = "";
  try { host = new URL(text.includes("://") ? text : "https://" + text).hostname.toLowerCase(); }
  catch { return { unknown: true }; }
  for (const [name, color, domains, supported] of PLATFORMS) {
    if (domains.some((d) => host === d || host.endsWith("." + d))) {
      return { name, color, supported };
    }
  }
  return { unknown: true, host };
}

function refreshDetect() {
  const d = detect(input.value);
  if (!d) {
    detectDot.className = "dot idle"; detectDot.style.background = "";
    detectName.textContent = "Waiting for your link…";
  } else if (d.unknown) {
    detectDot.className = "dot"; detectDot.style.background = "#ff6b81";
    detectName.textContent = "⚠ This website is not in our supported list";
  } else if (!d.supported) {
    detectDot.className = "dot"; detectDot.style.background = d.color;
    detectName.textContent = `${d.name} detected — not supported yet (see Supported page)`;
  } else {
    detectDot.className = "dot"; detectDot.style.background = d.color;
    detectName.textContent = `✓ ${d.name} detected — ready!`;
  }
}
input.addEventListener("input", refreshDetect);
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
async function fetchInfo() {
  const url = input.value.trim();
  if (!url) { showStatus("Paste a video link first.", true); input.focus(); return; }
  currentUrl = url;
  fetchBtn.disabled = true; fetchBtn.textContent = "Fetching…";
  showStatus('<span class="spinner"></span>Fetching qualities from the platform… ' +
             '<span style="color:var(--muted)">(first request after idle can take ~1 minute on the free server)</span>');
  try {
    const info = await postJSON("/api/info", { url });
    renderInfo(info);
  } catch (err) {
    showStatus("❌ " + esc(err.message), true);
  } finally {
    fetchBtn.disabled = false; fetchBtn.textContent = "Fetch qualities →";
  }
}
fetchBtn.addEventListener("click", fetchInfo);

function renderInfo(info) {
  const videoFormats = (info.formats || []).filter((f) => f.has_video);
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
  if (!cards.length) {
    cards.push(`<div class="qcard best"><h3>Best MP4</h3><span class="tag best">★ BEST</span>
      <p>Highest quality up to ${info.caps.max_height}p, sound merged in.</p>
      <button class="btn primary" data-mode="mp4">⬇ MP4 with sound</button></div>`);
  }
  cards.push(`<div class="qcard"><h3>MP3 Audio</h3><span class="tag compat">192 kbps</span>
    <p>Audio only, extracted from the video.</p>
    <button class="btn" data-mode="mp3">⬇ Download MP3</button></div>`);

  result.className = "result";
  result.innerHTML = `<div class="card">
    <div class="media-head">
      ${info.thumbnail ? `<img src="${esc(info.thumbnail)}" alt="Video thumbnail" loading="lazy">` : ""}
      <div>
        <span class="tag compat">${esc(info.platform)}</span>
        <h2>${esc(info.title)}</h2>
        <p class="meta">${esc(info.uploader || "")}${info.duration_label ? " · ⏱ " + esc(info.duration_label) : ""}</p>
        ${info.over_duration_cap ? `<p class="meta" style="color:var(--bad)">⚠ Longer than the free ${info.caps.max_duration_min}-minute limit.</p>` : ""}
      </div>
    </div>
    <div class="qualities">${cards.join("")}</div>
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
        status.innerHTML = '<div class="status"><span class="spinner"></span>Queued — one download runs at a time on the free server…</div>';
      } else if (data.status === "downloading") {
        status.innerHTML = '<div class="status"><span class="spinner"></span>Downloading & merging video + sound… keep this tab open.</div>';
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
