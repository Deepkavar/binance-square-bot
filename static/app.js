let statusData = null;
let countdownTimer = null;
let settingsLoadedOnce = false;
let dismissedErrorText = "";

function togglePasswordField(id, btn) {
  const input = document.getElementById(id);
  if (!input) return;
  const show = input.type === "password";
  input.type = show ? "text" : "password";
  btn.textContent = show ? "Hide" : "Show";
}

function dismissLastError() {
  if (statusData && statusData.last_error) dismissedErrorText = statusData.last_error;
  document.getElementById("errorAlertBanner").classList.add("hidden");
}

async function copyText(text, btn) {
  try {
    await navigator.clipboard.writeText(text || "");
    if (btn) {
      const orig = btn.textContent;
      btn.textContent = "Copied!";
      setTimeout(() => { btn.textContent = orig; }, 1600);
    }
    showToast("Post text copied to clipboard.");
  } catch {
    showToast("Clipboard permission denied.", true);
  }
}

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function showToast(msg, isError = false) {
  const el = document.getElementById("toastBanner");
  el.textContent = msg;
  el.className = `toast ${isError ? "err" : "ok"}`;
  setTimeout(() => {
    el.classList.add("hidden");
  }, 6000);
}

function switchTab(tabName, btn) {
  document.querySelectorAll(".tab-btn").forEach((b) => b.classList.remove("active"));
  document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
  btn.classList.add("active");
  document.getElementById(`tab-${tabName}`).classList.add("active");
  if (tabName === "ideas") loadIdeas();
  if (tabName === "logs" || tabName === "settings") loadLogs();
}

function formatLocalTime(iso) {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleString("en-IN", {
      month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit"
    });
  } catch {
    return iso;
  }
}

function updateCountdown() {
  const el = document.getElementById("countdownText");
  if (!statusData || !statusData.running || !statusData.next_run_at) {
    el.textContent = "Paused — Click Start to run every 15m";
    return;
  }
  const diffSec = Math.max(0, Math.floor((new Date(statusData.next_run_at).getTime() - Date.now()) / 1000));
  const m = String(Math.floor(diffSec / 60)).padStart(2, "0");
  const s = String(diffSec % 60).padStart(2, "0");
  el.textContent = diffSec === 0 ? "Executing cycle..." : `Next post in ${m}:${s}`;
}

async function loadStatus() {
  const res = await fetch("/api/status");
  statusData = await res.json();

  const running = statusData.running;
  document.getElementById("statusBadge").className = `status-badge ${running ? "running" : "stopped"}`;
  document.getElementById("statusText").textContent = running ? "RUNNING" : "STOPPED";
  document.getElementById("startBtn").classList.toggle("hidden", running);
  document.getElementById("stopBtn").classList.toggle("hidden", !running);
  updateCountdown();

  const q = statusData.quota;
  document.getElementById("remaining100").textContent = q.remaining_out_of_100;
  document.getElementById("quotaProgressBar").style.width = `${Math.min(100, (q.published_today / q.daily_hard_limit) * 100)}%`;
  document.getElementById("publishedTodayMeta").textContent = `${q.published_today} posted today (${q.dry_runs_today} previews)`;
  document.getElementById("targetRemainingMeta").textContent = `${q.remaining_out_of_target} / ${q.daily_target_posts} schedule left`;

  document.getElementById("spotRatioVal").textContent = `${q.spot_ratio_pct}%`;
  document.getElementById("ratioProgressBar").style.width = `${Math.min(100, q.spot_ratio_pct)}%`;
  document.getElementById("spotCountMeta").textContent = `${q.spot_signals_today} Spot Signals`;
  document.getElementById("insightCountMeta").textContent = `${q.insights_today} Insights / Ideas`;

  const upLeft = Math.max(0, q.upload_hard_limit - q.uploads_today);
  document.getElementById("uploadsRemaining").textContent = upLeft;
  document.getElementById("uploadProgressBar").style.width = `${Math.min(100, (q.uploads_today / q.upload_hard_limit) * 100)}%`;
  document.getElementById("uploadsUsedMeta").textContent = `${q.uploads_today} charts uploaded`;

  const resetHrs = Math.floor(statusData.utc_reset_seconds / 3600);
  const resetMins = Math.floor((statusData.utc_reset_seconds % 3600) / 60);
  document.getElementById("utcResetMeta").textContent = `UTC reset in ${resetHrs}h ${resetMins}m`;

  const cfg = statusData.settings;
  const enabledAi = Object.values(cfg.ai_providers || {})
    .filter((p) => p.enabled && p.has_key)
    .map((p) => p.label);
  document.getElementById("activeAiSummary").textContent =
    enabledAi.length ? `Quant + ${enabledAi.join(" + ")}` : "Quant 15m + Multi-Source Engine";

  const srcPills = Object.entries(cfg.research_sources || {})
    .filter(([, on]) => on)
    .map(([k]) => `<span class="mini-pill">${esc(k.replace(/_/g, " "))}</span>`)
    .join("");
  document.getElementById("activeSourcesPills").innerHTML = srcPills;
  document.getElementById("cadenceMeta").textContent = `Every ${cfg.interval_minutes} min (${cfg.daily_target_posts}/day)`;
  document.getElementById("keyMaskedMeta").textContent = `Key: ${cfg.binance_square_api_key_masked || "NOT SET"}`;
  document.getElementById("lastRunMeta").textContent = statusData.last_run_at
    ? `Last run: ${formatLocalTime(statusData.last_run_at)}`
    : "No runs yet";

  const errBanner = document.getElementById("errorAlertBanner");
  if (statusData.last_error && statusData.last_error !== dismissedErrorText) {
    document.getElementById("errorAlertText").textContent = `Last cycle error: ${statusData.last_error}`;
    errBanner.classList.remove("hidden");
  } else if (!statusData.last_error) {
    errBanner.classList.add("hidden");
  }

  if (!settingsLoadedOnce) {
    populateSettingsForm(cfg);
    settingsLoadedOnce = true;
  }
}

function populateSettingsForm(cfg) {
  document.getElementById("settingsMaskedKey").textContent = cfg.binance_square_api_key_masked || "Not set";
  document.getElementById("cfgInterval").value = cfg.interval_minutes;
  document.getElementById("cfgDailyTarget").value = cfg.daily_target_posts;
  document.getElementById("cfgSpotRatio").value = Math.round((cfg.spot_signal_ratio || 0.8) * 100);
  document.getElementById("cfgCooldown").value = cfg.coin_cooldown_posts ?? 80;
  document.getElementById("cfgAiMode").value = cfg.ai_consensus_mode || "multi_model";
  document.getElementById("cfgUniqueDaily").checked = cfg.unique_coin_daily !== false;
  document.getElementById("cfgAttachChart").checked = !!cfg.attach_chart;
  document.getElementById("cfgDryRun").checked = !!cfg.dry_run_mode;

  const container = document.getElementById("aiProvidersContainer");
  container.innerHTML = Object.entries(cfg.ai_providers || {})
    .map(([prov, p]) => `
      <div class="ai-card" data-provider="${esc(prov)}">
        <div class="ai-card-head">
          <label class="inline-check" style="color:var(--text);font-weight:700;">
            <input type="checkbox" class="ai-enabled" ${p.enabled ? "checked" : ""} />
            <span>${esc(p.label)}</span>
          </label>
          <div style="display:flex;gap:8px;align-items:center;">
            <span class="mini-pill">${p.has_key ? `Key: ${esc(p.api_key_masked)}` : "No key"}</span>
            <button type="button" class="btn btn-sm btn-outline" onclick="testAiProvider('${esc(prov)}', this)">Test</button>
          </div>
        </div>
        <div class="form-row">
          <div class="input-with-toggle">
            <input type="password" class="ai-key" autocomplete="off" placeholder="Enter ${esc(p.label)} API key (leave blank to keep)" />
            <button type="button" class="pw-toggle" onclick="const i=this.previousElementSibling;const s=i.type==='password';i.type=s?'text':'password';this.textContent=s?'Hide':'Show';">Show</button>
          </div>
          <input type="text" class="ai-model" value="${esc(p.model)}" placeholder="Model name" />
        </div>
      </div>
    `)
    .join("");
}

async function startAutomation() {
  const runNow = document.getElementById("postOnStartCheck").checked;
  if (runNow && !confirm("Start 15-minute automation AND publish 1 post live to Binance Square right now?")) return;
  const btn = document.getElementById("startBtn");
  btn.disabled = true;
  const orig = btn.textContent;
  btn.textContent = runNow ? "Starting & Posting..." : "Starting...";
  try {
    const res = await fetch("/api/automation/start", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ run_immediately: runNow }),
    });
    const data = await res.json();
    showToast(data.ok ? "15-minute Binance Square automation STARTED!" : (data.error || "Failed to start"), !data.ok);
    await Promise.all([loadStatus(), loadPosts(), loadLogs()]);
  } finally {
    btn.disabled = false;
    btn.textContent = orig;
  }
}

async function stopAutomation() {
  const btn = document.getElementById("stopBtn");
  btn.disabled = true;
  try {
    await fetch("/api/automation/stop", { method: "POST" });
    showToast("Automation STOPPED. No scheduled posts will run until started again.");
    await Promise.all([loadStatus(), loadLogs()]);
  } finally {
    btn.disabled = false;
  }
}

async function triggerPost(dryRun, extra = {}) {
  if (!dryRun && !confirm("Publish 1 live post (with 15m chart) to your Binance Square account now?")) {
    return;
  }
  const btn = dryRun ? document.getElementById("previewBtn") : document.getElementById("postNowBtn");
  btn.disabled = true;
  const orig = btn.textContent;
  btn.textContent = dryRun ? "Generating Preview..." : "Publishing Live...";
  try {
    const res = await fetch("/api/post/trigger", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ dry_run: dryRun, ...extra }),
    });
    const data = await res.json();
    if (data.ok) {
      showToast(
        dryRun
          ? `Dry-Run Preview ready for $${data.post.symbol}!`
          : `Published $${data.post.symbol} to Binance Square!`,
        false
      );
      await Promise.all([loadStatus(), loadPosts(), loadIdeas(), loadLogs()]);
    } else {
      showToast(data.error || "Post cycle failed.", true);
    }
  } finally {
    btn.disabled = false;
    btn.textContent = orig;
  }
}

async function loadPosts() {
  const status = document.getElementById("filterStatus").value;
  const type = document.getElementById("filterType").value;
  const res = await fetch(`/api/posts?limit=60&status=${encodeURIComponent(status)}&type=${encodeURIComponent(type)}`);
  const data = await res.json();
  const posts = data.posts || [];

  // Spotlight the latest item across all posts if on Overview
  if (posts.length > 0) {
    const p = posts[0];
    document.getElementById("spotlightEmpty").classList.add("hidden");
    document.getElementById("spotlightContent").classList.remove("hidden");
    document.getElementById("spotlightBody").textContent = p.body_text;
    const chartEl = document.getElementById("spotlightChart");
    if (p.chart_filename) {
      chartEl.src = `/charts/${encodeURIComponent(p.chart_filename)}`;
      chartEl.classList.remove("hidden");
    } else {
      chartEl.classList.add("hidden");
    }
    const linkPart = p.square_post_url
      ? ` • <a href="${esc(p.square_post_url)}" target="_blank" style="color:var(--gold)">Open on Binance Square ↗</a>`
      : "";
    document.getElementById("spotlightBadges").innerHTML = `
      <span class="badge coin">$${esc(p.symbol)}</span>
      <span class="badge ${esc(p.status)}">${esc(p.status.toUpperCase())}</span>
      <span class="badge">${esc(p.post_type.replace("_", " ").toUpperCase())}</span>
      ${p.signal_status ? `<span class="badge hit-tp">${esc(p.signal_status)}</span>` : ""}
    `;
    document.getElementById("spotlightMeta").innerHTML =
      `Models: ${esc((p.ai_models_used || []).join(", "))} • Sources: ${esc((p.sources_used || []).join(", "))}${linkPart}`;
  }

  const list = document.getElementById("postsList");
  if (!posts.length) {
    list.innerHTML = `<div class="empty-state">No posts match this filter yet.</div>`;
    return;
  }

  list.innerHTML = posts
    .map((p) => {
      const levelsHtml =
        p.post_type === "spot_signal"
          ? `<div class="levels-strip">
              <span class="lvl-pill">Entry: <strong>$${esc(p.buy_low)} – $${esc(p.buy_high)}</strong></span>
              <span class="lvl-pill">T1: <strong class="pos">$${esc(p.target_1)}</strong></span>
              <span class="lvl-pill">T2: <strong class="pos">$${esc(p.target_2)}</strong></span>
              <span class="lvl-pill">T3: <strong class="pos">$${esc(p.target_3)}</strong></span>
              <span class="lvl-pill">SL: <strong class="neg">$${esc(p.stop_loss)}</strong></span>
              ${
                p.live_market_price
                  ? `<span class="lvl-pill">Live: <strong>$${esc(p.live_market_price)}</strong> (${p.pnl_pct >= 0 ? "+" : ""}${p.pnl_pct}%)</span>`
                  : ""
              }
            </div>`
          : "";
      const hitBadge = p.signal_status
        ? `<span class="badge ${p.signal_status === "SL Hit" ? "hit-sl" : "hit-tp"}">${esc(p.signal_status)}</span>`
        : "";
      const thumbHtml = p.chart_filename
        ? `<img class="post-thumb" src="/charts/${encodeURIComponent(p.chart_filename)}" alt="$${esc(p.symbol)} 15m chart" onclick="openChartModal(this.src)" />`
        : `<div class="empty-state">No chart attached</div>`;
      const sqLink = p.square_post_url
        ? `<a href="${esc(p.square_post_url)}" target="_blank">View on Binance Square ↗</a>`
        : `<span class="muted">${p.status === "dry_run" ? "Preview only (not sent to Square)" : "No link returned"}</span>`;

      return `
        <article class="post-card">
          <div>
            <div class="post-head">
              <div class="post-badges">
                <span class="badge coin">$${esc(p.symbol)}</span>
                <span class="badge ${esc(p.status)}">${esc(p.status.toUpperCase())}</span>
                <span class="badge">${esc(p.post_type.replace("_", " ").toUpperCase())}</span>
                ${hitBadge}
              </div>
              <span class="muted" style="font-size:12px;">${esc(formatLocalTime(p.created_at))}</span>
            </div>
            ${levelsHtml}
            <pre class="post-pre" style="max-height:220px;">${esc(p.body_text)}</pre>
            <div class="post-links">
              ${sqLink}
              <button type="button" class="btn btn-sm btn-outline" onclick="copyText(this.closest('.post-card').querySelector('.post-pre').textContent, this)">Copy</button>
              <span class="muted">• AI: ${esc((p.ai_models_used || []).join(", "))}</span>
            </div>
          </div>
          <div>${thumbHtml}</div>
        </article>
      `;
    })
    .join("");
}

async function submitIdea(ev) {
  ev.preventDefault();
  const btn = document.getElementById("ideaSubmitBtn");
  btn.disabled = true;
  try {
    const payload = {
      coin_symbol: document.getElementById("ideaCoin").value.trim(),
      post_mode: document.getElementById("ideaMode").value,
      priority: document.getElementById("ideaPriority").value,
      topic: document.getElementById("ideaTopic").value.trim(),
      notes: document.getElementById("ideaNotes").value.trim(),
      source: "user",
    };
    const res = await fetch("/api/ideas", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (data.ok) {
      document.getElementById("ideaForm").reset();
      showToast("Idea added to queue! It will be used automatically or you can post it now.");
      loadIdeas();
    } else {
      showToast(data.error || "Could not add idea", true);
    }
  } finally {
    btn.disabled = false;
  }
}

async function loadIdeas() {
  const res = await fetch("/api/ideas?status=all");
  const data = await res.json();
  const ideas = data.ideas || [];
  const box = document.getElementById("queuedIdeasList");
  if (!ideas.length) {
    box.innerHTML = `<div class="empty-state">No queued ideas yet. Add one above or discover from the internet!</div>`;
    return;
  }
  box.innerHTML = ideas
    .map((i) => `
      <div class="idea-card">
        <div class="idea-top">
          <div class="idea-title">${esc(i.topic)}</div>
          <div style="display:flex;gap:5px;">
            ${i.coin_symbol ? `<span class="badge coin">$${esc(i.coin_symbol)}</span>` : ""}
            <span class="badge">${esc(i.priority.toUpperCase())}</span>
            <span class="badge ${i.status === "used" ? "published" : "dry_run"}">${esc(i.status.toUpperCase())}</span>
          </div>
        </div>
        ${i.notes ? `<div class="muted small-p" style="margin-bottom:4px;">${esc(i.notes)}</div>` : ""}
        <div class="muted" style="font-size:11.5px;">Source: ${esc(i.source)} • Mode: ${esc(i.post_mode)}</div>
        <div class="idea-actions">
          ${i.status === "queued" ? `
            <button class="btn btn-sm btn-outline" onclick="triggerPost(true, {idea_id: ${i.id}})">Preview</button>
            <button class="btn btn-sm btn-gold" onclick="triggerPost(false, {idea_id: ${i.id}})">Post Live Now</button>
          ` : ""}
          <button class="btn btn-sm btn-danger-outline" onclick="deleteIdea(${i.id})">Delete</button>
        </div>
      </div>
    `)
    .join("");
}

async function deleteIdea(id) {
  await fetch(`/api/ideas/${id}`, { method: "DELETE" });
  loadIdeas();
}

async function discoverInternetIdeas() {
  const btn = document.getElementById("discoverBtn");
  btn.disabled = true;
  btn.textContent = "Fetching Live Ideas...";
  try {
    const res = await fetch("/api/ideas/discover");
    const data = await res.json();
    const ideas = data.ideas || [];
    const box = document.getElementById("internetIdeasList");
    if (!ideas.length) {
      box.innerHTML = `<div class="empty-state">No fresh internet headlines returned right now.</div>`;
      return;
    }
    window._discoveredIdeas = ideas;
    box.innerHTML = ideas
      .map((item, idx) => `
        <div class="idea-card">
          <div class="idea-top">
            <div class="idea-title">${esc(item.topic)}</div>
            <div style="display:flex;gap:5px;">
              ${item.coin_symbol ? `<span class="badge coin">$${esc(item.coin_symbol)}</span>` : ""}
              <span class="badge">${esc(item.source)}</span>
            </div>
          </div>
          ${item.notes ? `<div class="muted small-p" style="margin-bottom:6px;">${esc(item.notes)}</div>` : ""}
          <div class="idea-actions">
            <button class="btn btn-sm btn-outline" onclick="queueDiscoveredIdea(${idx}, 'normal')">+ Queue</button>
            <button class="btn btn-sm btn-green" onclick="queueDiscoveredIdea(${idx}, 'high')">⚡ Queue Next (High)</button>
            ${item.source_url ? `<a href="${esc(item.source_url)}" target="_blank" class="btn btn-sm btn-outline" style="text-decoration:none;">Source ↗</a>` : ""}
          </div>
        </div>
      `)
      .join("");
  } finally {
    btn.disabled = false;
    btn.textContent = "🌐 Fetch Live Internet Ideas";
  }
}

async function queueDiscoveredIdea(idx, priority) {
  const item = (window._discoveredIdeas || [])[idx];
  if (!item) return;
  await fetch("/api/ideas", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...item, priority }),
  });
  showToast(`Added "${item.topic.slice(0, 50)}..." to ${priority.toUpperCase()} queue.`);
  loadIdeas();
}

async function loadScanner() {
  const btn = document.getElementById("scanBtn");
  const coin = document.getElementById("scanCoinInput").value.trim().toUpperCase().replace("$", "");
  btn.disabled = true;
  btn.textContent = "Scanning 15m Charts...";
  try {
    const res = await fetch(`/api/market/scan?limit=10${coin ? `&symbol=${encodeURIComponent(coin)}` : ""}`);
    const data = await res.json();
    const rows = data.setups || [];
    const tbody = document.getElementById("scannerBody");
    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="10" class="muted center">No matching Spot USDT pairs found.</td></tr>`;
      return;
    }
    tbody.innerHTML = rows
      .map((r) => `
        <tr>
          <td><strong>$${esc(r.symbol)}</strong>${r.cmc_trending ? ' <span title="CMC Trending">🔥</span>' : ""}</td>
          <td>$${esc(r.live_price)}</td>
          <td class="${r.pct_24h >= 0 ? "pos" : "neg"}">${r.pct_24h >= 0 ? "+" : ""}${r.pct_24h}%</td>
          <td>${r.rsi14}</td>
          <td>${esc(r.tv_rating_label)}</td>
          <td>$${esc(r.buy_low)} – $${esc(r.buy_high)}</td>
          <td class="pos">$${esc(r.target_1)} / $${esc(r.target_2)} / $${esc(r.target_3)}</td>
          <td class="neg">$${esc(r.stop_loss)}</td>
          <td><strong>${r.composite_score}</strong></td>
          <td>
            <button class="btn btn-sm btn-outline" onclick="triggerPost(true, {force_type:'spot_signal', coin_symbol:'${esc(r.symbol)}'})">Preview</button>
            <button class="btn btn-sm btn-gold" onclick="triggerPost(false, {force_type:'spot_signal', coin_symbol:'${esc(r.symbol)}'})">Post Live</button>
          </td>
        </tr>
      `)
      .join("");
  } finally {
    btn.disabled = false;
    btn.textContent = "🔍 Scan 15m Setups";
  }
}

async function saveSettings(ev) {
  ev.preventDefault();
  const ai_providers = {};
  document.querySelectorAll("#aiProvidersContainer .ai-card").forEach((card) => {
    const prov = card.dataset.provider;
    ai_providers[prov] = {
      enabled: card.querySelector(".ai-enabled").checked,
      model: card.querySelector(".ai-model").value.trim(),
    };
    const keyVal = card.querySelector(".ai-key").value.trim();
    if (keyVal) ai_providers[prov].api_key = keyVal;
  });

  const payload = {
    interval_minutes: Number(document.getElementById("cfgInterval").value),
    daily_target_posts: Number(document.getElementById("cfgDailyTarget").value),
    spot_signal_ratio: Number(document.getElementById("cfgSpotRatio").value) / 100,
    unique_coin_daily: document.getElementById("cfgUniqueDaily").checked,
    coin_cooldown_posts: Number(document.getElementById("cfgCooldown").value),
    ai_consensus_mode: document.getElementById("cfgAiMode").value,
    attach_chart: document.getElementById("cfgAttachChart").checked,
    dry_run_mode: document.getElementById("cfgDryRun").checked,
    ai_providers,
  };
  const sqKey = document.getElementById("cfgSquareKey").value.trim();
  if (sqKey) payload.binance_square_api_key = sqKey;

  const res = await fetch("/api/settings", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (data.ok) {
    document.getElementById("cfgSquareKey").value = "";
    settingsLoadedOnce = false;
    showToast("Settings saved successfully!");
    await loadStatus();
  } else {
    showToast("Failed to save settings", true);
  }
}

async function testAiProvider(prov, btn) {
  const card = btn.closest(".ai-card");
  const key = card.querySelector(".ai-key").value.trim();
  const model = card.querySelector(".ai-model").value.trim();
  btn.disabled = true;
  btn.textContent = "Testing...";
  try {
    const res = await fetch("/api/ai/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ provider: prov, api_key: key, model }),
    });
    const data = await res.json();
    showToast(data.ok ? `${data.label}: ${data.reply}` : `${prov} error: ${data.error}`, !data.ok);
  } finally {
    btn.disabled = false;
    btn.textContent = "Test";
  }
}

async function loadLogs() {
  const res = await fetch("/api/logs");
  const data = await res.json();
  const box = document.getElementById("logsContainer");
  box.innerHTML = (data.logs || [])
    .map((l) => `<div class="log-line log-${esc(l.level)}">[${esc(formatLocalTime(l.timestamp))}] [${esc(l.level)}] (${esc(l.category)}) ${esc(l.message)}</div>`)
    .join("");
}

function openChartModal(src) {
  document.getElementById("modalChartImg").src = src;
  document.getElementById("chartModal").classList.remove("hidden");
}

function closeChartModal() {
  document.getElementById("chartModal").classList.add("hidden");
}

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") closeChartModal();
});

async function init() {
  await Promise.all([loadStatus(), loadPosts(), loadIdeas(), loadLogs()]);
  countdownTimer = setInterval(updateCountdown, 1000);
  setInterval(() => {
    loadStatus();
    loadPosts();
  }, 20000);
}

init();
