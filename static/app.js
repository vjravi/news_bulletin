/* Oasis Reader — SPA frontend */

const SOURCES = [
  { key: "all", label: "All Sources", icon: "explore" },
  { key: "hackernews", label: "HackerNews", icon: "code" },
  { key: "medium", label: "Medium", icon: "article" },
  { key: "tldr", label: "TLDR AI", icon: "newspaper" },
  { key: "papers", label: "HF Papers", icon: "science" },
];

let state = {
  bulletin: null,
  votes: {}, // article id -> 1 or -1
  saved: new Set(), // article ids in the reading list
  readingList: false, // showing the reading list instead of an edition
  today: null, // the server's date: editions follow its time zone, not the browser's
  availableDates: [],
  currentDate: null,
  activeSource: "all",
  activeFilter: "recommended",
  calendarMonth: null, // { year, month } 0-based month
};

// ── Bootstrap ────────────────────────────────────────────────────────────────

async function init() {
  const initialDate = document.body.dataset.initialDate || null;

  const datesRes = await api("/api/bulletins/dates");
  const datesData = await datesRes.json();

  state.availableDates = datesData.dates || [];
  state.today = datesData.today;

  // Pick the date to show
  const target = initialDate && state.availableDates.includes(initialDate)
    ? initialDate
    : state.availableDates[0] || null;

  // Initialise calendar month to the target date's month, or today
  const base = target ? new Date(target) : new Date();
  state.calendarMonth = { year: base.getFullYear(), month: base.getMonth() };

  renderCalendar();
  wireSourceNav();
  wireFilterButtons();
  wireSearch();
  wireRefreshButton();
  wireReadingList();
  wireThemes();
  showStaleNotice();

  if (target) {
    await loadBulletin(target);
  } else {
    renderEmpty("No bulletins yet. Hit Refresh to run the pipeline.");
  }
}

// Signed out, or no longer invited: go to the sign-in page
async function api(url, options) {
  const res = await fetch(url, options);
  if (res.status === 401) window.location.href = "/";
  return res;
}

// ── Data loading ─────────────────────────────────────────────────────────────

async function loadBulletin(date) {
  state.currentDate = date;
  updateCalendarSelection();

  const res = await api(`/api/bulletins/${date}`);
  setReadingList(false);
  if (!res.ok) {
    renderEmpty(`No bulletin for ${date}.`);
    return;
  }
  setBulletin(await res.json());
}

async function loadReadingList() {
  const res = await api("/api/saved");
  if (!res.ok) return;
  setReadingList(true);
  setBulletin({ items: (await res.json()).items, not_shown: [] });
}

function setBulletin(bulletin) {
  state.bulletin = bulletin;
  state.votes = {};
  state.saved = new Set();
  for (const it of [...bulletin.items, ...bulletin.not_shown]) {
    if (it.vote) state.votes[it.id] = it.vote;
    if (it.saved) state.saved.add(it.id);
  }
  renderBulletin();
}

function setReadingList(on) {
  state.readingList = on;
  const btn = document.getElementById("reading-list-btn");
  btn.classList.toggle("bg-orange-950", on);
  btn.classList.toggle("text-white", on);
  btn.classList.toggle("bg-white", !on);
  btn.classList.toggle("text-orange-600", !on);
  btn.classList.toggle("hover:bg-orange-50", !on);
}

// The daily run may have failed, or GitHub may have switched the schedule off
function showStaleNotice() {
  const newest = state.availableDates[0];
  const stale = newest && new Date(state.today) - new Date(newest) > 24 * 3600 * 1000;
  const notice = document.getElementById("stale-notice");
  notice.classList.toggle("hidden", !stale);
  if (stale) notice.textContent = `The newest edition is from ${newest}. Refresh to build today's.`;
}

// ── Rendering ─────────────────────────────────────────────────────────────────

function renderBulletin() {
  const { bulletin } = state;

  document.getElementById("bulletin-date-label").textContent =
    state.readingList ? "Reading list" : `${themeName()} Edition — ${bulletin.date}`;

  const meta = document.getElementById("bulletin-meta");
  meta.innerHTML = state.readingList ? "" : `
    <p class="font-semibold uppercase tracking-wider">Generated</p>
    <p>${bulletin.generated_at ? new Date(bulletin.generated_at).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "—"}</p>
    <p>${bulletin.items.length} articles</p>
  `;

  renderArticles();
}

function renderArticles() {
  const { bulletin, activeSource, activeFilter } = state;
  if (!bulletin) return;

  let items = [...bulletin.items];
  renderNotShown();

  // Apply source filter
  if (activeSource !== "all") {
    items = items.filter(it => it.source === activeSource);
  }

  // Apply sort (items from the API are already ranked)
  if (activeFilter === "newest") {
    items.sort((a, b) => new Date(b.published_at) - new Date(a.published_at));
  } else if (activeFilter === "top") {
    items.sort((a, b) => b.popularity - a.popularity);
  }
  // "recommended" keeps the server's order

  const grid = document.getElementById("articles-grid");

  if (!items.length) {
    grid.innerHTML = `
      <div class="col-span-3 text-center py-24 text-orange-300">
        <span class="material-symbols-outlined text-6xl block mb-4">hourglass_empty</span>
        <p class="text-lg font-semibold">${state.readingList && !bulletin.items.length ? "Your reading list is empty. Tap the bookmark on an article to add it." : "No articles for this filter."}</p>
      </div>`;
    document.getElementById("articles-count").textContent = "";
    return;
  }

  grid.innerHTML = items.map(item => articleCard(item)).join("");
  document.getElementById("articles-count").textContent =
    `${items.length} articles • ${state.readingList ? "Reading list" : bulletin.date}`;

  wireCardButtons(grid);
}

function articleCard(item) {
  const safeUrl = (url) => (url && (url.startsWith("http://") || url.startsWith("https://"))) ? url : "#";
  const label = (item.topics || [])[0] || item.source;
  const badge = item.stage === "headline_only" ? "Headline only"
    : ["overstated", "misleading"].includes(item.headline_verdict) ? `${item.headline_verdict} headline` : "";

  return `
  <article class="article-card break-inside-avoid mb-8 bg-white border border-orange-100/50 rounded-2xl overflow-hidden shadow-sm hover:shadow-xl hover:shadow-orange-900/5 transition-all group flex flex-col"
           data-source="${escHtml(item.source)}"
           data-id="${escHtml(item.id)}">
    <div class="p-6 flex flex-col gap-4">
      <div class="flex items-center justify-between">
        <span class="inline-block bg-orange-950/80 px-3 py-1 rounded-lg text-[10px] font-black text-white uppercase tracking-[0.15em]">${escHtml(label.replaceAll("-", " "))}</span>
        ${badge ? `<span class="text-[10px] font-bold ${item.stage === "headline_only" ? "text-orange-400" : "text-red-500"} uppercase tracking-wider">${escHtml(badge)}</span>` : ""}
      </div>
      <div class="flex items-center gap-2">
        <span class="text-[11px] font-bold text-orange-400 uppercase tracking-wider">
          ${escHtml(item.published_at.slice(0, 10))} • ${escHtml(item.source)}
          ${item.popularity ? ` • ▲ ${item.popularity}` : ""}
        </span>
      </div>
      <h2 class="text-xl font-bold leading-tight text-orange-950 group-hover:text-sunset-orange transition-colors">
        <a href="${escHtml(safeUrl(item.url))}" target="_blank" rel="noopener">${escHtml(item.title)}</a>
      </h2>
      ${item.headline_note ? `<p class="headline-note text-sm font-semibold text-red-700/80 leading-relaxed">What it actually says: ${escHtml(item.headline_note)}</p>` : ""}
      ${item.summary ? `<p class="text-sm text-orange-900/70 leading-relaxed line-clamp-4">${escHtml(item.summary)}</p>` : ""}
      <div class="mt-2 pt-5 border-t border-orange-50 flex items-center justify-between">
        <a class="text-sm font-extrabold text-sunset-orange flex items-center gap-2 group/link" href="${escHtml(safeUrl(item.url))}" target="_blank" rel="noopener">
          Read Story
          <span class="material-symbols-outlined text-lg group-hover/link:translate-x-1 transition-transform">arrow_right_alt</span>
        </a>
        <div class="flex gap-1">
          <button class="save-btn" data-id="${escHtml(item.id)}" title="Reading list"><span class="material-symbols-outlined align-middle">bookmark</span></button>
          <button class="vote-btn" data-id="${escHtml(item.id)}" data-vote="1" title="Like">👍</button>
          <button class="vote-btn" data-id="${escHtml(item.id)}" data-vote="-1" title="Dislike">👎</button>
        </div>
      </div>
    </div>
  </article>`;
}

function wireCardButtons(root) {
  root.querySelectorAll(".vote-btn").forEach(btn => btn.addEventListener("click", () => handleVote(btn)));
  root.querySelectorAll(".save-btn").forEach(btn => btn.addEventListener("click", () => handleSave(btn)));
  applyVoteStates();
  applySavedStates();
}

function applySavedStates() {
  document.querySelectorAll(".save-btn").forEach(btn => {
    btn.classList.toggle("saved", state.saved.has(btn.dataset.id));
  });
}

function applyVoteStates() {
  document.querySelectorAll(".vote-btn").forEach(btn => {
    const vote = Number(btn.dataset.vote);
    btn.classList.remove("liked", "disliked");
    if (state.votes[btn.dataset.id] === vote) {
      btn.classList.add(vote === 1 ? "liked" : "disliked");
    }
  });
}

function renderNotShown() {
  const items = state.bulletin.not_shown
    .filter(it => state.activeSource === "all" || it.source === state.activeSource);
  document.getElementById("not-shown").classList.toggle("hidden", !items.length);
  document.getElementById("not-shown-title").textContent = `Not shown (${items.length})`;

  const group = (title, list) => !list.length ? "" : `
    <div>
      <h3 class="text-[11px] font-black uppercase tracking-[0.2em] text-orange-400 mb-2">${title} (${list.length})</h3>
      <ul class="space-y-1">
        ${list.map(it => `<li><button class="open-article text-left text-sm text-orange-900/80 hover:text-sunset-orange" data-id="${escHtml(it.id)}">${escHtml(it.title)} <span class="text-orange-300">• ${escHtml(it.source)}</span></button></li>`).join("")}
      </ul>
    </div>`;
  const list = document.getElementById("not-shown-list");
  list.innerHTML = group("Outside your top list", items.filter(it => it.stage !== "skipped"))
    + group("Skipped by headline", items.filter(it => it.stage === "skipped"));
  list.querySelectorAll(".open-article").forEach(btn => {
    btn.addEventListener("click", () => openArticle(btn));
  });
}

// Replace a "Not shown" title with its full card. Skipped headlines are read on the spot.
async function openArticle(btn) {
  let item = state.bulletin.not_shown.find(it => it.id === btn.dataset.id);
  if (item.stage === "skipped") {
    btn.disabled = true;
    btn.classList.add("animate-pulse");
    const res = await api(`/api/articles/${encodeURIComponent(item.id)}/read`, { method: "POST" }).catch(() => null);
    btn.disabled = false;
    btn.classList.remove("animate-pulse");
    if (!res?.ok) {
      alert("This article could not be read. Please try again.");
      return;
    }
    Object.assign(item, await res.json());
  }
  const li = btn.parentElement;
  li.innerHTML = articleCard(item);
  wireCardButtons(li);
}

function renderEmpty(msg) {
  document.getElementById("articles-grid").innerHTML = `
    <div class="col-span-3 text-center py-24 text-orange-300">
      <span class="material-symbols-outlined text-6xl block mb-4">hourglass_empty</span>
      <p class="text-lg font-semibold">${escHtml(msg)}</p>
    </div>`;
  document.getElementById("loading-placeholder")?.remove();
}

// ── Vote handling ─────────────────────────────────────────────────────────────

async function handleVote(btn) {
  const id = btn.dataset.id;
  const vote = Number(btn.dataset.vote);
  const prev = state.votes[id];

  // Optimistic update; the same button again removes the vote
  if (prev === vote) delete state.votes[id];
  else state.votes[id] = vote;
  applyVoteStates();

  try {
    const res = prev === vote
      ? await api(`/api/votes/${encodeURIComponent(id)}`, { method: "DELETE" })
      : await api("/api/votes", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ article_id: id, value: vote }),
      });
    if (!res.ok) throw new Error();
  } catch {
    // Revert
    if (prev === undefined) delete state.votes[id];
    else state.votes[id] = prev;
    applyVoteStates();
  }
}

// ── Reading list ──────────────────────────────────────────────────────────────

async function handleSave(btn) {
  const id = btn.dataset.id;
  const wasSaved = state.saved.has(id);
  const set = (saved) => {
    if (saved) state.saved.add(id);
    else state.saved.delete(id);
    applySavedStates();
  };
  set(!wasSaved); // optimistic
  const res = await api(`/api/saved/${encodeURIComponent(id)}`, { method: wasSaved ? "DELETE" : "PUT" }).catch(() => null);
  if (!res?.ok) set(wasSaved);
}

function wireReadingList() {
  document.getElementById("reading-list-btn").addEventListener("click", () => {
    if (!state.readingList) loadReadingList();
    else if (state.currentDate) loadBulletin(state.currentDate);
    else window.location.href = "/";
  });
}

// ── Colour themes ─────────────────────────────────────────────────────────────

function themeName() {
  return document.getElementById("theme-select").selectedOptions[0].text;
}

function wireThemes() {
  const select = document.getElementById("theme-select");
  select.value = document.documentElement.dataset.theme;
  select.addEventListener("change", () => {
    document.documentElement.dataset.theme = select.value;
    localStorage.setItem("theme", select.value); // remembered in this browser only
    if (state.bulletin) renderBulletin();
  });
}

// ── Calendar ──────────────────────────────────────────────────────────────────

function renderCalendar() {
  const root = document.getElementById("calendar-root");
  if (!root) return;

  const { year, month } = state.calendarMonth;
  const available = new Set(state.availableDates);
  const today = state.today;

  // Month navigation header
  const monthName = new Date(year, month, 1).toLocaleString("default", { month: "long", year: "numeric" });

  // First day of month and total days
  const firstDay = new Date(year, month, 1).getDay();
  const daysInMonth = new Date(year, month + 1, 0).getDate();

  // Prev/next bounds
  const allDates = state.availableDates;
  const earliest = allDates.length ? new Date(allDates[allDates.length - 1]) : null;
  const latest = allDates.length ? new Date(allDates[0]) : null;

  const canPrev = earliest && new Date(year, month - 1, 1) >= new Date(earliest.getFullYear(), earliest.getMonth(), 1);
  const canNext = latest && new Date(year, month + 1, 1) <= new Date(latest.getFullYear(), latest.getMonth(), 1);

  let dayCells = "";
  // Empty cells for days before month start
  for (let i = 0; i < firstDay; i++) {
    dayCells += `<div></div>`;
  }
  for (let d = 1; d <= daysInMonth; d++) {
    const isoDate = `${year}-${String(month + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
    const hasData = available.has(isoDate);
    const isToday = isoDate === today;
    const isSelected = isoDate === state.currentDate;

    let cls = "text-center text-xs py-1 ";
    if (hasData) {
      cls += "font-bold cursor-pointer hover:bg-orange-100 rounded-lg ";
      if (isSelected) cls += "bg-orange-950 !text-white rounded-lg ";
      else cls += "text-orange-950 ";
    } else {
      cls += "text-orange-200 ";
    }
    if (isToday && !isSelected) cls += "ring-1 ring-sunset-orange rounded-lg ";

    const onclick = hasData ? `data-cal-date="${isoDate}"` : "";
    dayCells += `<div class="${cls}" ${onclick}>${d}</div>`;
  }

  root.innerHTML = `
    <div class="space-y-2">
      <div class="flex items-center justify-between px-1">
        <button id="cal-prev" class="text-orange-400 hover:text-orange-950 transition-colors ${canPrev ? "" : "opacity-30 pointer-events-none"}">
          <span class="material-symbols-outlined text-sm">chevron_left</span>
        </button>
        <span class="text-xs font-bold text-orange-700">${monthName}</span>
        <button id="cal-next" class="text-orange-400 hover:text-orange-950 transition-colors ${canNext ? "" : "opacity-30 pointer-events-none"}">
          <span class="material-symbols-outlined text-sm">chevron_right</span>
        </button>
      </div>
      <div class="grid grid-cols-7 gap-0.5 text-center">
        ${["S","M","T","W","T","F","S"].map(d => `<div class="text-[10px] font-black text-orange-300 py-1">${d}</div>`).join("")}
        ${dayCells}
      </div>
    </div>`;

  root.querySelectorAll("[data-cal-date]").forEach(el => {
    el.addEventListener("click", () => {
      const d = el.dataset.calDate;
      if (d) {
        const url = new URL(window.location.href);
        url.searchParams.set("date", d);
        window.history.pushState({}, "", url);
        loadBulletin(d);
      }
    });
  });

  document.getElementById("cal-prev")?.addEventListener("click", () => {
    if (!canPrev) return;
    state.calendarMonth = { year: month === 0 ? year - 1 : year, month: month === 0 ? 11 : month - 1 };
    renderCalendar();
  });
  document.getElementById("cal-next")?.addEventListener("click", () => {
    if (!canNext) return;
    state.calendarMonth = { year: month === 11 ? year + 1 : year, month: month === 11 ? 0 : month + 1 };
    renderCalendar();
  });
}

function updateCalendarSelection() {
  // Re-render the calendar to update the selected date highlight
  renderCalendar();
}

// ── Controls wiring ───────────────────────────────────────────────────────────

function wireSourceNav() {
  document.querySelectorAll(".source-link").forEach(link => {
    link.addEventListener("click", () => {
      document.querySelectorAll(".source-link").forEach(l => {
        l.classList.remove("bg-white", "text-sunset-orange", "font-bold", "shadow-sm", "border", "border-orange-100");
        l.classList.add("text-orange-800/70", "hover:bg-white/60");
      });
      link.classList.add("bg-white", "text-sunset-orange", "font-bold", "shadow-sm", "border", "border-orange-100");
      link.classList.remove("text-orange-800/70");
      state.activeSource = link.dataset.source;
      renderArticles();
    });
  });
}

function wireFilterButtons() {
  document.querySelectorAll(".filter-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".filter-btn").forEach(b => {
        b.classList.remove("bg-orange-950", "text-white");
        b.classList.add("bg-white", "text-orange-600");
      });
      btn.classList.add("bg-orange-950", "text-white");
      btn.classList.remove("bg-white", "text-orange-600");
      state.activeFilter = btn.dataset.filter;
      renderArticles();
    });
  });
}

function wireSearch() {
  document.getElementById("search-input").addEventListener("input", function () {
    const q = this.value.toLowerCase();
    document.querySelectorAll(".article-card").forEach(card => {
      const text = card.innerText.toLowerCase();
      card.style.display = (!q || text.includes(q)) ? "" : "none";
    });
  });
}

function renderSkeletonCards(n = 6) {
  const grid = document.getElementById("articles-grid");
  grid.innerHTML = Array.from({ length: n }, () => `
    <article class="break-inside-avoid mb-8 bg-white border border-orange-100/50 rounded-2xl overflow-hidden shadow-sm flex flex-col animate-pulse">
      <div class="p-6 flex flex-col gap-4">
        <div class="flex items-center justify-between">
          <div class="h-4 w-20 bg-orange-100 rounded-lg"></div>
          <div class="h-4 w-8 bg-orange-50 rounded"></div>
        </div>
        <div class="h-3 w-32 bg-orange-50 rounded"></div>
        <div class="h-6 w-full bg-orange-100 rounded-lg"></div>
        <div class="space-y-2">
          <div class="h-3 w-full bg-orange-50 rounded"></div>
          <div class="h-3 w-5/6 bg-orange-50 rounded"></div>
          <div class="h-3 w-4/6 bg-orange-50 rounded"></div>
        </div>
        <div class="mt-2 pt-5 border-t border-orange-50 flex items-center justify-between">
          <div class="h-4 w-20 bg-orange-100 rounded"></div>
          <div class="flex gap-1">
            <div class="h-6 w-6 bg-orange-50 rounded"></div>
            <div class="h-6 w-6 bg-orange-50 rounded"></div>
          </div>
        </div>
      </div>
    </article>`).join("");
  document.getElementById("articles-count").textContent = "Collecting and reading…";
}

function wireRefreshButton() {
  document.getElementById("refresh-btn").addEventListener("click", async () => {
    const btn = document.getElementById("refresh-btn");
    const icon = btn.querySelector("span.material-symbols-outlined");

    // Check if already running before posting
    const statusRes = await api("/api/status");
    const { running, finished_at: lastFinished } = await statusRes.json();
    if (running) {
      // Pipeline is already running — show skeletons and wait for it
      renderSkeletonCards();
      icon.textContent = "hourglass_empty";
      btn.disabled = true;
      pollUntilDone(btn, icon, lastFinished);
      return;
    }

    const res = await api("/api/refresh", { method: "POST" });
    if (!res.ok) {
      alert("Failed to start refresh.");
      return;
    }
    if (!(await res.json()).started) {
      alert("Today's edition is already complete.");
      return;
    }

    renderSkeletonCards();
    icon.textContent = "hourglass_empty";
    btn.disabled = true;
    pollUntilDone(btn, icon, lastFinished);
  });
}

function showProgressBar() {
  let bar = document.getElementById("summarize-progress");
  if (!bar) {
    bar = document.createElement("div");
    bar.id = "summarize-progress";
    bar.className = "fixed top-16 left-0 right-0 z-50 px-0";
    bar.innerHTML = `
      <div class="h-1 bg-orange-100">
        <div id="summarize-progress-fill" class="h-1 bg-sunset-orange transition-all duration-500" style="width:0%"></div>
      </div>
      <div id="summarize-progress-label" class="text-center text-xs text-orange-400 py-1 bg-white/80 backdrop-blur">
        Collecting headlines…
      </div>`;
    document.body.appendChild(bar);
  }
  return bar;
}

function hideProgressBar() {
  document.getElementById("summarize-progress")?.remove();
}

async function pollUntilDone(btn, icon, lastFinished) {
  const started = Date.now();

  const bar = showProgressBar();
  const fill = bar.querySelector("#summarize-progress-fill");
  const label = bar.querySelector("#summarize-progress-label");

  while (true) {
    await new Promise(r => setTimeout(r, 2000));
    try {
      const statusRes = await api("/api/status");
      const { running, done, total, finished_at } = await statusRes.json();

      if (total > 0) {
        const pct = Math.round((done / total) * 100);
        fill.style.width = `${pct}%`;
        label.textContent = `Reading ${done} / ${total} articles…`;
      }

      // The job needs a moment to start, so "not running" alone does not mean finished
      if (!running && (finished_at !== lastFinished || Date.now() - started > 120000)) break;
    } catch {
      // Network hiccup — keep polling
    }
  }

  fill.style.width = "100%";
  label.textContent = "Done!";
  await new Promise(r => setTimeout(r, 600));
  hideProgressBar();

  // Pipeline done — reload today's bulletin
  const datesRes = await api("/api/bulletins/dates");
  const { dates, today } = await datesRes.json();
  state.availableDates = dates;
  state.today = today;
  showStaleNotice();
  renderCalendar();

  const dateToLoad = dates.includes(today) ? today : dates[0];
  if (dateToLoad) {
    await loadBulletin(dateToLoad);
  } else {
    renderEmpty("No bulletins found after refresh.");
  }

  btn.disabled = false;
  icon.textContent = "refresh";
}

// ── Utilities ─────────────────────────────────────────────────────────────────

function escHtml(str) {
  if (str == null) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// ── Start ─────────────────────────────────────────────────────────────────────

document.addEventListener("DOMContentLoaded", init);
