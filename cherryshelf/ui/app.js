"use strict";
/* Cherry Shelf page script. Everything that touches files or the network goes through window.pywebview.api. */
/* Changes to the look that can be taken back one by one: without its word here (and in style.css, [data-design~=…]) a part looks as in 1.1.
   all: a sign of its own for "all"; facts: the numbers of a game without boxes, right on the play button; side: more room for the tags in the
   catalog's left column; author: low boxes for the numbers of an author, so that there is room for the other names */
const DESIGN = ["all", "facts", "side", "author"];
const design = (part) => DESIGN.includes(part);
document.documentElement.dataset.design = DESIGN.join(" ");

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const icon = (name) => ICONS[name] || "";
const fillIcons = (root = document) => $$("[data-icon]", root).forEach((el) => { if (!el.firstChild) el.innerHTML = icon(el.dataset.icon); });
const FA_NAME = "Fangame Library";
const ytIcon = () => `<span class="yt-logo">${icon("youtube")}</span>`;
/** Eight outline cherries in a ring, blinking in turn. */
const SPIN_SVG = (() => {
  const cherry = '<circle cx="0" cy="1.2" r="2.3"/><path d="M.7 -.1C1.2 -.8 1.9 -1.6 2.9 -2.3"/>';
  const items = Array.from({ length: 8 }, (_, k) => {
    const a = (k / 8) * Math.PI * 2 - Math.PI / 2;
    return `<g class="c" style="--k:${k}" transform="translate(${(12 + Math.cos(a) * 8.4).toFixed(2)} ${(12 + Math.sin(a) * 8.4).toFixed(2)})">${cherry}</g>`;
  }).join("");
  return `<svg viewBox="0 1.1 24 24" fill="none" stroke="currentColor" stroke-width="1" stroke-linecap="round">${items}</svg>`;
})();
const spinner = (big = false) => `<span class="spinner${big ? " big" : ""}">${SPIN_SVG}</span>`;

// ---------------------------------------------------------------- formatting
const num = (n) => Number(n).toLocaleString("en-US");  // 31,289
/** Dates in the order and with the sign chosen in the settings; what is not known is left out. */
const DATE_ORDERS = [["YMD", "年月日"], ["DMY", "日月年"], ["MDY", "月日年"]], DATE_SIGNS = ["/", "-", "."];
const dateFormat = () => S.state?.settings?.date_format || "Y/M/D";
/** Two selects for a date format, the order and the sign between; first: more choices before the orders, without a sign. */
const datePick = (id, format, first = []) => `<select id="${id}-order">${[...first, ...DATE_ORDERS].map(([v, l]) => `<option value="${v}"${v === format.replace(/[^YMD]/g, "") ? " selected" : ""}>${l}</option>`).join("")}</select>
  <select id="${id}-sign" data-no-i18n${format ? "" : " hidden"}>${DATE_SIGNS.map((v) => `<option${v === (format[1] || "/") ? " selected" : ""}>${v}</option>`).join("")}</select>`;
const datePicked = (id) => [...$(`#${id}-order`).value].join($(`#${id}-sign`).value);
const putDate = (format, s) => { const [Y, M, D] = String(s).slice(0, 10).split("-"); return format.replace(/[YMD]/g, (k) => ({ Y, M, D })[k]); };
const fmtDate = (s) => (s ? putDate(dateFormat(), s) : "");
const fmtMonth = (s) => { const f = dateFormat(), sign = f[1]; return putDate(f.split(sign).filter((k) => k !== "D").join(sign), s); };
const fmtStamp = (s, end = 19) => (s ? `${fmtDate(s)} ${String(s).slice(11, end)}` : "");
function fmtSize(bytes) {
  if (!bytes) return "";
  const units = ["B", "KB", "MB", "GB"];
  let i = 0, v = Number(bytes);
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return `${v >= 100 || i === 0 ? Math.round(v) : v.toFixed(1)} ${units[i]}`;
}
/** Play time as h:mm:ss. */
/** How long the game was open, for where its own time is shown. */
const openTimeTip = (g) => T("総プレイ時間　{t}", { t: fmtDuration(g.open_seconds) });
function fmtDuration(sec) {
  sec = Math.max(0, Math.round(Number(sec || 0)));
  return [Math.floor(sec / 3600), Math.floor(sec / 60) % 60, sec % 60].map((n, i) => (i ? String(n).padStart(2, "0") : n)).join(":");
}
/** Colour for a score, as on DF: rating red (low) to green (high), difficulty green (easy) to red (hard). */
function scoreTone(kind, v) {
  if (v == null || v === "" || isNaN(v)) return "";
  const t = kind === "r" ? Math.min(1, Math.max(0, (Number(v) - 3) / 6)) : 1 - Math.min(1, Math.max(0, Number(v) / 90));
  // a light, solid fill: the text on it stays dark whatever the theme or wallpaper
  return ` style="--tone:hsl(${Math.round(t * 125)} 68% 72%)"`;
}
/** Scores always with one decimal (8.0, 53.0); a game nobody has rated yet shows a grey N/A. */
const scoreText = (v) => (v == null || v === "" || isNaN(v) ? null : Number(v).toFixed(1));
const heart = (v) => { const t = scoreText(v); return `<span class="score r${t == null ? " na" : ""}"${t == null ? "" : scoreTone("r", v)}><span class="sym">♥</span>${t ?? "N/A"}</span>`; };
const star = (v) => { const t = scoreText(v); return `<span class="score d${t == null ? " na" : ""}"${t == null ? "" : scoreTone("d", v)}><span class="sym">★</span>${t ?? "N/A"}</span>`; };
/** Small facts in a row: the ones that are not known take no room. */
const factSpans = (...texts) => texts.filter(Boolean).map((t) => `<span>${t}</span>`).join("");
const reviewCount = (n) => (n ? `<span class="rcount" data-tip="${esc(T("レビュー{n}件", { n: num(n) }))}">${icon("comment")}${num(n)}</span>` : "");
/** The site an address leads to: "mediafire.com". */
const siteOf = (url) => { try { return new URL(url).hostname.replace(/^www\./, ""); } catch (_) { return ""; } };
/** What a button that opens a page says, with the site in brackets. */
const toSite = (text, url) => T(text) + (siteOf(url) ? T("（{site}）", { site: siteOf(url) }) : "");
const linkBadge = (kind) => kind === "direct" ? `<span class="badge direct">${icon("download")}直リンク</span>`
  : kind === "external" ? `<span class="badge external">${icon("external")}外部リンク</span>`
  : `<span class="badge none">リンクなし</span>`;
const MARK_LABEL = { clear: "クリア", favorite: "お気に入り", bookmark: "ブックマーク" };
const MARK_ICON = { clear: "check", favorite: "heart", bookmark: "bookmark" };
function thumbHtml(url, cls = "thumb", stock = false) {
  if (!url) return `<div class="${cls} none"></div>`;
  return `<div class="${cls}${stock ? " stock" : ""}"><img loading="lazy" decoding="async" src="${esc(url)}" alt="" onload="this.classList.add('loaded')" onerror="this.parentNode.classList.add('none'); this.remove()"></div>`;
}
/** Inside a select: what is chosen, cut with … when long (an older WebView2 ignores it). */
const CHOSEN = "<button><selectedcontent></selectedcontent></button>";
const pct = (score) => score == null ? "" : `${Math.round(score * 100)}%`;
const pctClass = (score) => score >= 0.93 ? "hi" : score >= 0.8 ? "mid" : "lo";

/** DF comments use BBCode. Escape first, then turn the few common tags into HTML. */
function bbcode(text) {
  let h = esc(text);
  const safeUrl = (u) => /^https?:\/\//i.test(u.replaceAll("&amp;", "&")) ? u : "";
  for (let before = ""; before !== h;) {  // nested tags such as [b][u]..[/u][/b]
    before = h;
    h = h.replace(/\[(b|i|u|s)\]([\s\S]*?)\[\/\1\]/gi, (_m, t, body) => `<${t.toLowerCase()}>${body}</${t.toLowerCase()}>`);
  }
  h = h.replace(/\[url=([^\]]+)\]([\s\S]*?)\[\/url\]/gi, (m, u, body) => safeUrl(u) ? `<a href="#" data-url="${u}">${body}</a>` : body);
  h = h.replace(/\[url\]([\s\S]*?)\[\/url\]/gi, (m, u) => safeUrl(u) ? `<a href="#" data-url="${u}">${u}</a>` : u);
  h = h.replace(/\[img\](https:\/\/[^\s[]+)\[\/img\]/gi, (_m, u) => `<img src="${u}" alt="">`);
  h = h.replace(/\[\/?(color|size|quote|center|spoiler|font)(=[^\]]*)?\]/gi, "");
  // bare addresses (a video in a review, say) become links too; the tags made above are left alone
  h = h.split(/(<a [^>]*>[\s\S]*?<\/a>|<img [^>]*>)/).map((part, i) => i % 2 ? part
    : part.replace(/https?:\/\/[^\s<>"]+[^\s<>".,;:!?)\]]/gi, (u) => `<a href="#" data-url="${u}">${u}</a>`)).join("");
  return h;
}
/** Links in reviews and comments open in the browser, after a check that shows where they go. */
function bindLinks(root) {
  $$("a[data-url]", root).forEach((a) => a.onclick = async (e) => {
    e.preventDefault();
    const url = a.dataset.url.replaceAll("&amp;", "&");
    if (await confirmModal("ブラウザで開く", `次のページをブラウザで開きます。<br><code class="url-confirm">${esc(url)}</code>`, "開く")) api("open_url", url);
  });
}

/* Glass frames: the browser cannot blur behind an element while it (or something around it) fades
   in. Whatever is fading in and holds glass frames gets data-settling meanwhile: its frames show
   their see-through colour without the blur, and the blur eases in when the fade ends
   (see [data-settling] in style.css). Only the moving part changes, not the whole window. */
(() => {
  const GLASS = ".card, .detail, .df-left, .groups, .df-right, .df-filters, .df-bar, .df-search input";
  const FADES = new Set(["viewIn", "rowIn", "slideIn", "popIn"]);
  document.addEventListener("animationstart", (e) => {
    const t = e.target;
    if (!FADES.has(e.animationName) || !(t instanceof Element)) return;
    if (t.matches(GLASS) || t.querySelector(GLASS)) t.dataset.settling = "1";
  });
  const done = (e) => {
    const t = e.target;
    if (t instanceof Element && t.dataset.settling) requestAnimationFrame(() => { delete t.dataset.settling; });
  };
  document.addEventListener("animationend", done);
  document.addEventListener("animationcancel", done);
})();

// ---------------------------------------------------------------- bridge
let apiReady;
const ready = new Promise((resolve) => { apiReady = resolve; });
// pywebview puts an empty api object there first and fills it a moment later: calling in between failed
if (typeof window.pywebview?.api?.get_state === "function") apiReady();
window.addEventListener("pywebviewready", () => apiReady());
/* A click always shows that it arrived: while the call a button made is running, the spinner takes
   the place of its icon. Calls that open something outside (browser, Explorer) are over at once,
   what they open takes a moment longer. */
let pressed = null;
document.addEventListener("click", (e) => { pressed = e.target.closest?.("button"); setTimeout(() => { pressed = null; }); }, true);
const OPENS = new Set(["open_url", "youtube_search", "open_folder", "open_shots", "open_tree_path", "open_save_folder", "open_backups", "save_youtube", "review_on_df", "shot_on_df", "report_on_df", "df_login"]);
function busy(btn) {
  if (btn.classList.contains("busy")) return () => {};
  const spin = document.createElement("span");
  spin.className = "spinner"; spin.innerHTML = SPIN_SVG;
  if (!$("svg, img, .sym", btn)) { spin.style.color = getComputedStyle(btn).color; btn.classList.add("no-icon"); }
  btn.classList.add("busy");
  btn.prepend(spin);
  return () => { btn.classList.remove("busy", "no-icon"); spin.remove(); };
}
async function api(name, ...args) {
  const btn = pressed, opens = OPENS.has(name);
  let free = null, wait = 0;
  if (btn?.classList.contains("ctx-item")) { if (opens) { taskCard("open", T("開いています…")); setTimeout(() => endTask("open"), 1200); } }  // the menu is gone already
  else if (btn && name !== "launch") {
    const begin = () => { if (btn.isConnected) free = busy(btn); };
    if (opens) begin(); else wait = setTimeout(begin, 60);
  }
  try { return await callApi(name, args); }
  finally { clearTimeout(wait); if (free) setTimeout(free, opens ? 1000 : 150); }
}
async function callApi(name, args) {
  await ready;
  try {
    return await window.pywebview.api[name](...args);
  } catch (err) {
    const message = (err && (err.message || err.toString())) || "エラーが発生しました";
    toast(message.replace(/^Error:\s*/, ""), "error");
    throw err;
  }
}

/** Open or close a block in the flow: it grows or shrinks, and what is under it slides along. */
function reveal(el, open) {
  const now = el.dataset.open ? el.dataset.open === "1" : !el.hidden;
  if (now === open) return;
  el.dataset.open = open ? "1" : "0";
  const running = el.reveal_, from = running ? getComputedStyle(el) : null;
  const start = from && { height: from.height, opacity: from.opacity, marginTop: from.marginTop, paddingTop: from.paddingTop, paddingBottom: from.paddingBottom, borderWidth: from.borderTopWidth };
  running?.cancel(); el.reveal_ = null;
  el.hidden = false;
  if (calm() || !el.offsetParent) { el.hidden = !open; return; }
  const c = getComputedStyle(el);
  const full = { height: c.height, opacity: 1, marginTop: c.marginTop, paddingTop: c.paddingTop, paddingBottom: c.paddingBottom, borderWidth: c.borderTopWidth };
  const flat = { height: "0px", opacity: 0, marginTop: "0px", paddingTop: "0px", paddingBottom: "0px", borderWidth: "0px" };
  el.style.overflow = "hidden";
  const move = el.reveal_ = el.animate([start || (open ? flat : full), open ? full : flat], { duration: 240, easing: "cubic-bezier(.2, .8, .2, 1)" });
  move.finished.then(() => { el.reveal_ = null; el.style.overflow = ""; if (el.dataset.open === "0") el.hidden = true; }, () => {});
}
function toast(text, kind = "") {
  const el = document.createElement("div");
  el.className = `toast ${kind}`;
  el.textContent = text;
  $("#toasts").append(el);
  setTimeout(() => { el.classList.add("out"); setTimeout(() => el.remove(), 260); }, kind === "error" || kind === "info" ? 6500 : 3200);
}
async function copyText(text, label = "コピーしました") {
  await api("copy_text", text);
  toast(`${T(label)}${COLON}${text.length > 60 ? text.slice(0, 60) + "…" : text}`, "ok");
}

// ---------------------------------------------------------------- state
const DF_FILTER_DEFAULT = { scope: "all", clear: "any", download: "", rating_min: "", rating_max: "", difficulty_min: "", difficulty_max: "", tags: [], not_tags: [], year: "", month: "" };
const RANDOM_DEFAULT = { scope: "all", clear: "any", rating_min: "", rating_max: "", difficulty_min: "", difficulty_max: "", download: "" };
const prefs = Object.assign({
  catalogSort: "added", catalogDir: "desc", catalogFilter: "all", catalogMode: "list", catalogView: "list", dfView: "list",
  dfSort: "date", dfDir: "desc", dfFilters: { ...DF_FILTER_DEFAULT }, dfFiltersOpen: false, random: { ...RANDOM_DEFAULT },
}, JSON.parse(localStorage.getItem("cs-prefs") || "{}"));
prefs.dfFilters = { ...DF_FILTER_DEFAULT, ...prefs.dfFilters };
prefs.catalogRange = { tags: [], not_tags: [], ...prefs.catalogRange };
for (const f of [prefs.dfFilters, prefs.catalogRange]) { if (f.tag) f.tags = [f.tag]; delete f.tag; delete f.year_min; delete f.year_max; }  // it was a single tag
prefs.random = { ...RANDOM_DEFAULT, ...prefs.random };
if (["cleared", "uncleared", "noshot"].includes(prefs.catalogFilter)) prefs.catalogFilter = "all";  // moved to the folder column
// where the author can be reached
const CONTACT = { discord: ["Discord", "https://discord.com/users/534859571877904384"], x: ["X / Twitter", "https://x.com/tinpo_iw"] };
const savePrefs = () => localStorage.setItem("cs-prefs", JSON.stringify(prefs));
const S = {
  state: null,
  owned: [], groups: [], group: "all", selected: null, picked: new Set(), anchor: null,
  df: { page: 0, total: 0, games: [], sel: null },
  tree: "",
  game: null, reviews: { page: -1, more: false, total: null }, gameFrom: "df",
  tasks: {},
  launching: new Set(), running: new Set(), download: null,  // {id, text}: the game being downloaded and what its button says
};

// ---------------------------------------------------------------- window chrome
function paintMaximized(on) {
  document.body.classList.toggle("maximized", on);
  $("#win-max").innerHTML = icon(on ? "restore" : "max");
}
function initWindow() {
  $("#win-min").innerHTML = icon("min");
  $("#win-max").innerHTML = icon("max");
  $("#win-close").innerHTML = icon("x");
  $("#win-min").onclick = () => api("win_minimize");
  const toggleMax = async () => paintMaximized(await api("win_toggle_maximize"));
  api("win_is_maximized").then(paintMaximized).catch(() => {});
  $("#win-max").onclick = toggleMax;
  $$(".titlebar .pywebview-drag-region").forEach((el) => el.addEventListener("dblclick", toggleMax));
  $("#win-close").onclick = () => api("win_close");
  // Dragging the title bar of a maximized window first gives it its normal size back. (pywebview's
  // own dragging, stopped here, would push the full-size window around.)
  $$(".titlebar .pywebview-drag-region").forEach((el) => el.addEventListener("mousedown", (ev) => {
    if (!document.body.classList.contains("maximized")) return;
    ev.stopPropagation();
    if (ev.button !== 0) return;
    const dpr = window.devicePixelRatio || 1;
    let start = null, from = null, last = null, asked = false, busy = false;
    const flush = async () => {
      if (busy || !start || !last) return;
      busy = true;
      const e = last; last = null;
      try { await window.pywebview.api.win_set_rect(Math.round(start.x + (e.x - from.x) * dpr), Math.round(start.y + (e.y - from.y) * dpr), start.w, start.h); } catch (_) { /* ignore */ }
      busy = false;
      flush();
    };
    const move = async (e) => {
      last = { x: e.screenX, y: e.screenY };
      if (!asked && Math.hypot(e.screenX - ev.screenX, e.screenY - ev.screenY) > 5) {
        asked = true;
        from = last;
        start = await api("win_drag_restore", Math.round(from.x * dpr), Math.round(from.y * dpr), Math.round(ev.clientY * dpr));
      }
      flush();
    };
    const up = () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  }));

  // The window has no frame, so the edges are page elements that resize through Windows.
  $$(".resize").forEach((handle) => handle.addEventListener("mousedown", async (ev) => {
    if (ev.button !== 0) return;
    ev.preventDefault();
    const edge = handle.dataset.edge, dpr = window.devicePixelRatio || 1;
    const sx = ev.screenX, sy = ev.screenY;
    const start = await api("win_rect");
    let pending = null, busy = false;
    const flush = async () => {
      if (busy || !pending) return;
      busy = true;
      const r = pending; pending = null;
      try { await window.pywebview.api.win_set_rect(r.x, r.y, r.w, r.h); } catch (_) { /* ignore */ }
      busy = false;
      if (pending) flush();
    };
    const move = (e) => {
      const dx = (e.screenX - sx) * dpr, dy = (e.screenY - sy) * dpr;
      let { x, y, w, h } = start;
      if (edge.includes("left")) { x += dx; w -= dx; }
      if (edge.includes("right")) w += dx;
      if (edge.includes("top")) { y += dy; h -= dy; }
      if (edge.includes("bottom")) h += dy;
      const minW = 960 * dpr, minH = 620 * dpr;
      if (w < minW) { if (edge.includes("left")) x -= minW - w; w = minW; }
      if (h < minH) { if (edge.includes("top")) y -= minH - h; h = minH; }
      pending = { x: Math.round(x), y: Math.round(y), w: Math.round(w), h: Math.round(h) };
      flush();
    };
    const up = () => { window.removeEventListener("mousemove", move); window.removeEventListener("mouseup", up); };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", up);
  }));
}

// tooltips for icon buttons (data-tip)
function initTips() {
  const tip = $("#tip");
  let timer = null;
  document.addEventListener("mouseover", (e) => {
    const el = e.target.closest("[data-tip]");
    clearTimeout(timer);
    if (!el) { tip.hidden = true; return; }
    timer = setTimeout(() => {
      tip.textContent = el.dataset.tip;
      tip.style.left = "0px"; tip.style.top = "0px";  // measured at full width (see showCtx)
      tip.hidden = false;
      const r = el.getBoundingClientRect(), t = { width: tip.offsetWidth, height: tip.offsetHeight };
      tip.style.left = `${Math.max(6, Math.min(innerWidth - t.width - 6, r.left + r.width / 2 - t.width / 2))}px`;
      tip.style.top = `${r.bottom + 6 + t.height > innerHeight ? r.top - t.height - 6 : r.bottom + 6}px`;
    }, 350);
  });
  document.addEventListener("mousedown", () => { clearTimeout(timer); tip.hidden = true; });
}

// ---------------------------------------------------------------- navigation
function currentView() { return $(".view.active")?.id.replace("view-", ""); }
/* A page that is not shown forgets how far it was scrolled. */
const SCROLLS = ".scroll, .rows, .detail, .gp-body, .groups, #group-list, .tree-list";
const scrolled = new Map();
function show(view, back = false) {
  const from = currentView();
  if (from !== view) {
    if (from === "stats") STAT.left = statScroll();
    $$(SCROLLS, $(`#view-${from}`)).forEach((el) => scrolled.set(el, el.scrollTop));
  }
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${view}`));
  $$(".nav").forEach((n) => n.classList.toggle("active", n.dataset.view === view));
  hideCtx();
  if (view === "df" && !S.df.games.length) loadDf();
  if (view === "df" && S.stale && S.game) { S.stale = false; openGame(S.game.id, { from: S.gameFrom, keep: true }); }
  if (view === "settings") renderSettings();
  if (view === "help") renderHelp();
  if (view === "stats") renderStats(!back);
  if (view === "packs") renderPacks();
  if (from !== view && view !== "stats") for (const [el, top] of scrolled) {
    if (!el.isConnected) scrolled.delete(el);
    else if (el.closest(".view.active")) { el.scrollTop = top; scrolled.delete(el); }
  }
}
function initNav() {
  $$(".nav").forEach((btn) => btn.addEventListener("click", () => show(btn.dataset.view)));
}

// ---------------------------------------------------------------- context menu
/* An item can also be { list: items }: a part that scrolls by itself, with a box to find a name in when it is
   long; raw: its label is a name the person gave. Or { label, sub: () => items }: a menu of its own beside this one. */
function ctxItem(item) {
  if (item.head) { const el = document.createElement("div"); el.className = "ctx-head"; el.textContent = T(item.head); return el; }
  const btn = document.createElement("button");
  btn.className = `ctx-item${item.on ? " on" : ""}${item.danger ? " danger" : ""}`;
  btn.disabled = !!item.disabled;
  const ic = item.swatch ? `<span style="display:block;width:12px;height:12px;border-radius:4px;background:${esc(item.swatch)}"></span>`
    : item.icon === "youtube" ? ytIcon() : icon(item.icon);
  btn.innerHTML = `<span>${ic}</span><span class="nm">${esc(item.swatch || item.raw ? item.label : T(item.label))}</span>${item.sub ? `<span class="ctx-more">${icon("chevron")}</span>` : ""}`;
  if (item.depth) btn.style.paddingLeft = `${10 + Math.min(item.depth, 5) * 16}px`;
  if (item.sub) {
    btn.setAttribute("aria-haspopup", "menu");
    btn.onclick = btn.onmouseenter = () => openSubCtx(btn, item.sub());
  } else btn.onclick = () => { hideCtx(); item.action && item.action(); };
  return btn;
}
function fillCtx(box, items) {
  box.innerHTML = "";
  for (const item of items) {
    if (!item) continue;
    if (item.sep) { if (box.lastChild && !box.lastChild.classList.contains("ctx-sep")) box.insertAdjacentHTML("beforeend", `<div class="ctx-sep"></div>`); continue; }
    if (!item.list) { box.append(ctxItem(item)); continue; }
    const list = document.createElement("div");
    list.className = "ctx-list";
    list.append(...item.list.map(ctxItem));
    if (item.list.length > 12) {
      const find = document.createElement("input");
      find.type = "search"; find.className = "ctx-find"; find.placeholder = T("名前で探す");
      find.oninput = () => {
        const q = find.value.normalize("NFKC").trim().toLowerCase();
        [...list.children].forEach((el) => { el.hidden = !!q && (el.classList.contains("ctx-head") || !el.textContent.normalize("NFKC").toLowerCase().includes(q)); });
        list.scrollTop = 0;
      };
      find.onkeydown = (e) => { if (e.key === "Enter" && !e.isComposing) $$(".ctx-item", list).find((el) => !el.hidden)?.click(); };
      box.append(find);
    }
    box.append(list);
  }
  if (box.lastChild?.classList.contains("ctx-sep")) box.lastChild.remove();
}
function openSubCtx(btn, items) {
  const box = $("#ctx-sub");
  if (!box.hidden && openSubCtx.from === btn) return;
  openSubCtx.from = btn;
  fillCtx(box, items);
  box.style.left = box.style.top = "0px"; box.hidden = false;
  $$("#ctx .ctx-item").forEach((b) => b.classList.toggle("open", b === btn));
  const main = $("#ctx").getBoundingClientRect(), r = btn.getBoundingClientRect(), w = box.offsetWidth;
  const right = main.right + 4 + w <= innerWidth - 8;
  box.style.left = `${right ? main.right + 4 : Math.max(6, main.left - 4 - w)}px`;
  box.style.top = `${Math.max(6, Math.min(r.top - 6, innerHeight - box.offsetHeight - 8))}px`;
  const on = $(".ctx-list .on", box);
  if (on) on.scrollIntoView({ block: "nearest" });
}
function closeSubCtx() { $("#ctx-sub").hidden = true; openSubCtx.from = null; $$("#ctx .ctx-item.open").forEach((b) => b.classList.remove("open")); }
function showCtx(x, y, items, { right = null } = {}) {
  const box = $("#ctx");
  closeSubCtx();
  box.style.animation = "none"; void box.offsetWidth; box.style.animation = "";
  fillCtx(box, items);
  $$(".ctx-item", box).forEach((b) => { if (!b.hasAttribute("aria-haspopup")) b.onmouseenter = closeSubCtx; });
  // measure at the top-left corner: left where it was last time, near the right edge the
  // menu would be squeezed narrower and creep further left with every opening
  box.style.left = "0px"; box.style.top = "0px";
  box.hidden = false;
  // offsetWidth, not getBoundingClientRect: the menu opens with a small zoom-in animation, and a
  // second click while it is open measured it mid-animation, slightly narrower, so it moved a little
  const r = { width: box.offsetWidth, height: box.offsetHeight };
  if (right != null) x = right - r.width;  // menus of buttons on the right open leftwards
  box.style.left = `${Math.max(6, Math.min(x, innerWidth - r.width - 8))}px`;
  box.style.top = `${Math.max(6, Math.min(y, innerHeight - r.height - 8))}px`;
  $(".ctx-list .on", box)?.scrollIntoView({ block: "nearest" });
}
const hideCtx = () => { $("#ctx").hidden = true; closeSubCtx(); };
/** A button that opens a menu. The click must not reach the document, which closes menus. */
function menuButton(btn, items) {
  btn.addEventListener("click", (e) => {
    e.stopPropagation();
    const r = btn.getBoundingClientRect();
    const onRight = r.left > innerWidth / 2;
    showCtx(r.left, r.bottom + 6, typeof items === "function" ? items() : items, { right: onRight ? r.right : null });
  });
}

// ---------------------------------------------------------------- modal
/* What is open now may want to keep something when it goes (a review being written). */
let onModalLeave = null;
const leaveModal = () => { const run = onModalLeave; onModalLeave = null; run?.(); };
/** title: the text, or [what the dialog is for, the name it is about]. */
function openModal(title, body, foot = "", cls = "") {
  leaveModal();
  if (!$("#news").hidden) closeNews();  // it would cover the dialog
  const name = String(title), swap = !$("#modal").hidden && openModal.name_ !== name;  // another dialog in the place of an open one
  openModal.name_ = name;
  $("#lightbox").classList.remove("over");
  if (swap) $("#modal-box").animate([{ opacity: .2, transform: "translateY(6px)" }, { opacity: 1, transform: "none" }], { duration: 200, easing: "ease-out" });
  $("#modal-title").innerHTML = Array.isArray(title) ? `<small>${esc(T(title[0]))}</small><span data-no-i18n>${esc(title[1])}</span>` : esc(title);
  $("#modal-body").innerHTML = body;
  $("#modal-foot").innerHTML = foot;
  $("#modal-box").className = `modal-box ${cls}`;
  $("#modal").hidden = false;
  fillIcons($("#modal"));
  return $("#modal-body");
}
const closeModal = () => {
  leaveModal();
  if (!$("#modal").hidden && !calm()) {  // a copy without life fades away; the dialog itself is free at once
    const ghost = $("#modal").cloneNode(true);
    ghost.removeAttribute("id"); $$("[id]", ghost).forEach((el) => el.removeAttribute("id"));
    ghost.classList.add("ghost"); $("#modal").after(ghost);
    $(".modal-body", ghost).scrollTop = $("#modal-body").scrollTop;
    setTimeout(() => ghost.remove(), 170);
  }
  $("#modal").hidden = true; $("#modal-body").innerHTML = "";
};
/** A question on top of whatever is open, which stays as it is under it. left: it was closed without an answer. */
function openOver(title, body, foot = "", left = null) {
  const el = document.createElement("div");
  el.className = "modal over";
  el.innerHTML = `<div class="modal-box narrow"><header class="modal-head"><h2>${Array.isArray(title) ? `${esc(T(title[0]))}<small data-no-i18n>${esc(title[1])}</small>` : esc(T(title))}</h2><button class="icon-btn" data-icon="close"></button></header><div class="modal-body">${body}</div>${foot ? `<footer class="modal-foot">${foot}</footer>` : ""}</div>`;
  document.body.append(el); fillIcons(el);
  let pressed = null;
  el.close_ = () => { el.classList.add("ghost"); setTimeout(() => el.remove(), calm() ? 0 : 170); };
  el.leave_ = () => { el.close_(); left?.(); };
  $(".modal-head .icon-btn", el).onclick = el.leave_;
  el.onmousedown = (e) => { pressed = e.target; };
  el.onclick = (e) => { if (e.target === el && pressed === el) el.leave_(); };
  return el;
}
const baseName = (path) => path.split(/[\\/]/).pop();
/** The password of an archive, or "" when the person has none. wrong: the one before did not open it. */
function askPassword(name, wrong = false) {
  return new Promise((resolve) => {
    const el = openOver(["パスワードを入力", name], `<div class="field" style="border:0;padding-top:0"><input type="text" class="pw-in" maxlength="200" spellcheck="false" autocomplete="off" aria-label="パスワード"></div>
      ${wrong ? `<div class="pw-wrong">パスワードが違います</div>` : ""}<div class="hint">この圧縮ファイルにはパスワードが付いています。配布ページや作者のコメントに書いてあることがあります。</div>`,
      `<span></span><div style="display:flex;gap:8px"><button class="btn pw-no">キャンセル</button><button class="btn primary pw-ok" disabled>展開する</button></div>`, () => resolve(""));
    const box = $(".pw-in", el), ok = $(".pw-ok", el), go = () => { if (box.value.trim()) { el.close_(); resolve(box.value.trim()); } };
    box.oninput = () => { ok.disabled = !box.value.trim(); };
    box.onkeydown = (e) => { if (e.key === "Enter") go(); };
    ok.onclick = go; $(".pw-no", el).onclick = el.leave_;
    askPassword.now = el; box.focus();
  });
}
/** A download waits for a password. */
async function onPassword(ev) {
  if (ev.gone) { askPassword.now?.close_(); return; }
  await callApi("password_give", [ev.token, await askPassword(ev.name, ev.wrong)]);
}
const overOpen = () => $(".modal.over:not(.ghost)");
/** alert: two colours, only where records or save data are at stake. Other questions look like any dialog. */
function confirmModal(title, html, okLabel = "OK", alert = false) {
  return new Promise((resolve) => {
    openModal(title, `<div style="line-height:1.7">${html}</div>`,
      `<span></span><div style="display:flex;gap:8px"><button class="btn" id="cf-no">キャンセル</button><button class="btn primary" id="cf-yes">${esc(okLabel)}</button></div>`, alert ? "narrow alert" : "narrow");
    $("#cf-no").onclick = () => { closeModal(); resolve(false); };
    $("#cf-yes").onclick = () => { closeModal(); resolve(true); };
  });
}

// ---------------------------------------------------------------- screenshots and reports for DF
/* Like reviews: made here, then DF's own page opens with everything filled in. Its captcha and button stay with the person. */
const DF_SEND_TOAST = "Delicious Fruitのページを開きました。CAPTCHAを済ませて送信してください。";
const dfSendNote = (button) => `<div class="note-box">${icon("info")}<div>${T("「Delicious Fruitで送信」を押すと、入力した状態でDelicious Fruitのページが開きます。CAPTCHA（ロボットでない確認）を済ませてから、そのページの「{button}」を押すと送信されます。", { button })}
  ${S.state?.account ? "" : "<br><b>先に、右上からDelicious Fruitにログインしてください。</b>"}</div></div>`;
const dfSendFoot = `<span></span><div style="display:flex;gap:8px"><button class="btn" data-close>閉じる</button><button class="btn primary" id="ds-send">${icon("external")}Delicious Fruitで送信</button></div>`;
/** shots: the game's own screenshots; clearShot: the one of the clear, which DF does not want. */
function openShotSend(id, df, shots, clearShot = "", name = "") {
  let chosen = name || (shots.find((x) => x.thumb && x.name !== clearShot) || shots.find((x) => x.name !== clearShot) || shots[0])?.name || "";
  openModal(["スクショを提出", df.name], shots.length ? `
    <div class="send-shots"><div><div class="section-title">提出するスクショを選ぶ</div>
      <div class="my-shots">${shots.map((x) => `<div class="my-shot" data-pick="${esc(x.name)}" role="button" tabindex="0"></div>`).join("")}</div></div>
      <div><div class="section-title">Delicious Fruitにあるスクショ<span id="ds-n"></span></div><div class="my-shots" id="ds-there"><div class="hint">${spinner()}</div></div></div></div>
    <div class="field" style="border:0"><span class="label">説明（100文字まで。なくても送れます）</span><input type="text" class="in-english" id="ds-text" maxlength="100" placeholder="英語で書いてください（推奨）"></div>
    <div class="hint">クリア画面やネタバレになる画面は、Delicious Fruitの決まりで提出できません。タイトル画面や、作品の雰囲気が分かる画面が向いています。大きい画像は、送れる大きさに自動で縮めます（元の画像はそのままです）。</div>
    ${dfSendNote("Upload")}` : `<div class="empty">${icon("camera")}<div>${T("スクショがまだありません。ゲーム中に{key}を押すと撮れます。", { key: `<kbd>${esc(S.state?.hotkey?.key || "F11")}</kbd>` })}</div></div>`, dfSendFoot, "wide");
  const send = $("#ds-send"), paint = () => $$("#modal [data-pick]").forEach((el) => el.classList.toggle("picked", el.dataset.pick === chosen));
  $$("#modal [data-pick]").forEach((el) => {
    el.onclick = () => { chosen = el.dataset.pick; paint(); };
    el.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); el.click(); } };
    api("shot_preview", id, el.dataset.pick, false).then((uri) => { if (uri) el.style.backgroundImage = `url('${uri}')`; }, () => {});
  });
  paint();
  const there = $("#ds-there"), say = (text) => { there.innerHTML = `<div class="hint">${text}</div>`; };
  if (there) api("df_detail", df.id).then((g) => {
    if (g.problem) { say("Delicious Fruitから読み込めませんでした"); return; }
    if (!g.on_df.length) { say("まだありません"); return; }
    $("#ds-n").textContent = T("{n}枚", { n: g.on_df.length });
    there.innerHTML = g.on_df.map((x, i) => `<div class="my-shot" data-there="${i}" role="button" tabindex="0" style="background-image:url('${esc(x.url)}')"></div>`).join("");
    $$("[data-there]", there).forEach((el) => el.onclick = () => openLightbox(g.on_df[Number(el.dataset.there)].url, [], el));
  }, () => say("Delicious Fruitから読み込めませんでした"));
  $("#modal .picked")?.scrollIntoView({ block: "nearest" });
  send.disabled = !chosen || !S.state?.account;
  send.onclick = async () => { await api("shot_on_df", id, chosen, $("#ds-text").value); closeModal(); toast(DF_SEND_TOAST, "ok"); };
}
const REPORT_WHY = [["Suggested edit", "情報の修正"], ["Broken link", "リンク切れ"], ["Incorrect author(s)", "作者名の間違い"], ["Invalid name", "作品名の間違い"], ["Offensive content", "不適切な内容"], ["Ownership request", "自分の作品だと申請"], ["Link takedown request", "リンクの削除依頼"]];
const reportDrafts = {};  // what was typed stays until the app is closed
function openReport(gameId, name) {
  const kept = reportDrafts[gameId] ||= { why: 0, text: "" };
  openModal(["修正・問題を報告", name || ""], `
    <div class="field" style="border:0"><span class="label">種類</span><div class="tags" id="rp-why">${REPORT_WHY.map(([, l], i) => `<button class="tag${i === kept.why ? " on" : ""}" data-i="${i}">${T(l)}</button>`).join("")}</div></div>
    <div class="field" style="border:0"><span class="label">内容</span><textarea class="in-english" id="rp-text" rows="6" maxlength="1950" placeholder="英語で書いてください（推奨）">${esc(kept.text)}</textarea>
      <div class="hint">Delicious Fruitの管理者が読みます。種類は英語にして先頭に付けます。</div></div>
    ${dfSendNote("Submit Report")}`, dfSendFoot, "wide");
  const send = $("#ds-send"), text = $("#rp-text"), check = () => { kept.text = text.value; send.disabled = !text.value.trim() || !S.state?.account; };
  $$("#rp-why .tag").forEach((b) => b.onclick = () => { kept.why = Number(b.dataset.i); $$("#rp-why .tag").forEach((x) => x.classList.toggle("on", x === b)); });
  text.oninput = check; check();
  send.onclick = async () => { await api("report_on_df", gameId, `${REPORT_WHY[kept.why][0]}: ${text.value.trim()}`); closeModal(); toast(DF_SEND_TOAST, "ok"); };
}

// ---------------------------------------------------------------- review
/** The rating and difficulty sliders, coloured as on Delicious Fruit. */
const scoreRow = (id, label, max, step, value) => `
    <div class="rv-row"><label class="rv-on"><input type="checkbox" id="${id}-on"${value == null ? "" : " checked"}>${label}</label>
      <input type="range" class="${max === 10 ? "rating" : "difficulty"}" id="${id}" min="0" max="${max}" step="${step}" value="${value ?? max / 2}">
      <b class="rv-val" id="${id}-val"></b><span class="hint">/ ${max}</span></div>`;
const scoreRows = (rating, difficulty) => scoreRow("rv-rating", "評価をつける", 10, 0.1, rating) + scoreRow("rv-diff", "難易度をつける", 100, 1, difficulty);
const readScores = () => ({ rating: $("#rv-rating-on").checked ? Number($("#rv-rating").value) : null, difficulty: $("#rv-diff-on").checked ? Number($("#rv-diff").value) : null });
function bindScores(changed = () => {}) {
  for (const [id, digits] of [["rv-rating", 1], ["rv-diff", 0]]) {
    const el = $(`#${id}`), on = $(`#${id}-on`);
    const paint = () => { el.classList.toggle("off", !on.checked); $(`#${id}-val`).textContent = on.checked ? Number(el.value).toFixed(digits) : "—"; };
    el.oninput = () => { on.checked = true; paint(); changed(); };
    on.onchange = () => { paint(); changed(); };
    paint();
  }
}
/** A game that is not on DF: its scores stay here. */
function openOwnScore(id, name) {
  const o = S.owned.find((x) => x.id === id) || {};
  openModal(["評価と難易度", name], `${scoreRows(o.my_rating, o.my_difficulty)}
    <div class="hint" style="margin-top:8px">統計と並べ替えに使います。Delicious Fruitには送りません。</div>`,
    `<span></span><div style="display:flex;gap:8px"><button class="btn" data-close>キャンセル</button><button class="btn primary" id="os-ok">保存</button></div>`, "narrow");
  bindScores();
  $("#os-ok").onclick = async () => { const s = readScores(); await api("set_own_score", id, s.rating, s.difficulty); closeModal(); refreshCatalog(); };
}

/* Write a review here, then open Delicious Fruit's page with its form filled in. Delicious Fruit
   only takes a review with its captcha, so sending stays on its page. The draft is kept. */
async function openReview(gameId, name) {
  const loggedIn = !!(S.state && S.state.account), title = ["評価・レビュー", name || ""];
  openModal(title, `<div class="hint">読み込み中…</div>`, "", "wide");
  const d = await api("review_draft", gameId).catch(() => ({ rating: null, difficulty: null, comment: "", tags: "", source: "new" }));
  const from = { draft: "保存した下書きを開きました。", posted: "Delicious Fruitに投稿済みのレビューを読み込みました。", new: "" }[d.source] || "";
  openModal(title, `
    ${from ? `<div class="hint" style="margin-bottom:8px">${from}</div>` : ""}
    ${scoreRows(d.rating, d.difficulty)}
    <div class="field" style="border:0"><span class="label">コメント</span>
      <textarea class="in-english" id="rv-comment" rows="9" maxlength="50000" placeholder="英語で書いてください（推奨）">${esc(d.comment || "")}</textarea></div>
    <div class="field" style="border:0"><div class="row between"><span class="label">タグ</span><span class="hint" id="rv-tag-n"></span></div>
      <div class="tag-box" id="rv-tags"><input type="text" id="rv-tag" list="tag-list" maxlength="400" autocomplete="off"></div>
      <div class="hint" id="rv-tag-note"></div></div>
    <div class="note-box">${icon("info")}<div>「Delicious Fruitで投稿」を押すと、Delicious Fruitの作品ページがこの内容を入力した状態で開きます。
      Delicious Fruit側でCAPTCHA（ロボットでない確認）を済ませてから、そのページの送信ボタンを押してください。
      ${loggedIn ? "" : "<br><b>Delicious Fruitにログインしていません。</b>開いたページでログインすると書けます。"}</div></div>`,
    `<div class="row"><button class="btn small ghost" id="rv-clear">${icon("trash")}下書きを消す</button><span class="hint" id="rv-state">下書きは自動で保存します</span></div>
     <div style="display:flex;gap:8px"><button class="btn" id="rv-cancel">閉じる</button>
     <button class="btn primary" id="rv-send">${icon("external")}Delicious Fruitで投稿</button></div>`, "wide");
  const tags = (d.tags || "").split(/\s+/).filter(Boolean);
  const read = () => ({
    ...readScores(),
    comment: $("#rv-comment").value, tags: [...tags, $("#rv-tag").value.trim()].filter(Boolean).join(" "),
  });
  // the draft keeps itself: shortly after each change, and at once when anything takes the dialog's place
  let saved = JSON.stringify(read()), timer = 0;
  const keep = async () => {
    clearTimeout(timer);
    const now = read(), text = JSON.stringify(now);
    if (text === saved) return;
    saved = text;
    const empty = now.rating == null && now.difficulty == null && !now.comment.trim() && !now.tags;
    try { await api("save_review_draft", gameId, empty ? null : now); paintRate(gameId); } catch (_) { saved = ""; return; }
    if ($("#rv-state")) $("#rv-state").textContent = "下書きを保存しました";
  };
  const changed = () => { clearTimeout(timer); timer = setTimeout(keep, 500); };
  onModalLeave = keep;
  bindScores(changed);
  $("#rv-comment").oninput = changed;
  bindTagBox(tags, changed);
  $("#rv-cancel").onclick = closeModal;
  $("#rv-clear").onclick = async () => {
    const gone = await confirmModal("下書きを消す", "このゲームのレビューの下書きを消します。Delicious Fruitに投稿済みのレビューは消えません。", "消す");
    if (gone) { await api("save_review_draft", gameId, null); paintRate(gameId); toast("下書きを消しました", "ok"); }
    openReview(gameId, name);
  };
  $("#rv-send").onclick = async () => { await api("review_on_df", gameId, read()); saved = JSON.stringify(read()); paintRate(gameId); closeModal(); toast("Delicious Fruitのページを開きました。CAPTCHAを済ませて送信してください。", "ok"); };
}

const REVIEW = `${icon("review")}${LANG === "en" ? "Review" : "レビュー"}`;
/** The review button is filled when the review is on Delicious Fruit. */
const rated = (gameId) => ((S.state?.reviewed || []).includes(gameId) ? " on" : "");
const paintRate = (gameId) => $$(`[data-rate="${gameId}"]`).forEach((b) => b.classList.toggle("on", !!rated(gameId)));

/** Tags as Delicious Fruit takes them (no spaces, 30 letters, 10 of them). A space or Enter turns
    the word into a tag of its own; its × or Backspace in the empty field takes it out again. */
const TAG_MAX = 10, TAG_LEN = 30;
function bindTagBox(tags, changed) {
  const box = $("#rv-tags"), input = $("#rv-tag"), note = $("#rv-tag-note");
  const HELP = "スペースかEnterで1つずつ登録します";
  const say = (text, bad = false) => { note.textContent = text; note.classList.toggle("bad-text", bad); };
  const draw = (added = -1) => {
    $$(".tag", box).forEach((el) => el.remove());
    input.insertAdjacentHTML("beforebegin", tags.map((t, i) => `<span class="tag${i === added ? " new" : ""}">${esc(t)}<button class="au-x" data-i="${i}" aria-label="${esc(t)}">${icon("x")}</button></span>`).join(""));
    $$("[data-i]", box).forEach((b) => b.onclick = () => { tags.splice(Number(b.dataset.i), 1); draw(); say(HELP); changed(); input.focus(); });
    input.placeholder = tags.length ? "" : "Needle";
    input.hidden = tags.length >= TAG_MAX;
    $("#rv-tag-n").textContent = `${tags.length} / ${TAG_MAX}`;
  };
  const take = (text) => {
    const words = text.split(/[\s,、]+/).filter(Boolean);
    let left = [], problem = "";
    for (const w of words) {
      if (tags.some((t) => t.toLowerCase() === w.toLowerCase())) problem = T("「{tag}」はすでに登録されています", { tag: w });
      else if (w.length > TAG_LEN) { problem = T("タグは{n}文字までです", { n: TAG_LEN }); left.push(w); }
      else if (tags.length >= TAG_MAX) problem = T("タグは{n}個までです", { n: TAG_MAX });
      else tags.push(S.tagNames?.get(w.toLowerCase()) || w);
    }
    input.value = left.join(" ");
    draw(words.length ? tags.length - 1 : -1);
    say(problem || HELP, !!problem);
    changed();
  };
  let composing = false;  // the space that chooses a word while typing Japanese is not the end of a tag
  input.addEventListener("compositionstart", () => { composing = true; });
  input.addEventListener("compositionend", () => { composing = false; if (/[\s,、]/.test(input.value)) take(input.value); });
  input.oninput = (e) => {
    if (composing || e.isComposing) return;
    // a choice from the list arrives whole, not letter by letter
    if (/[\s,、]/.test(input.value) || (input.value && (!e.inputType || e.inputType === "insertReplacementText"))) take(input.value);
    else { say(HELP); changed(); }
  };
  input.onkeydown = (e) => {
    if (e.isComposing) return;
    if (e.key === "Enter") { e.preventDefault(); if (input.value.trim()) take(input.value); }
    else if (e.key === "Backspace" && !input.value && tags.length) { e.preventDefault(); tags.pop(); draw(); say(HELP); changed(); }
  };
  input.onblur = () => { if (input.value.trim()) take(input.value); };
  box.onclick = (e) => { if (e.target === box) input.focus(); };
  draw(); say(HELP);
}

/** A picture in full. It grows out of the small one that was clicked (from) and goes back into it. */
async function openLightbox(url, actions, from = null) {
  const lb = $("#lightbox"), img = $("img", lb);
  img.getAnimations().forEach((a) => a.cancel());
  img.src = url;
  $("#crop").hidden = true;
  lbButtons(actions);
  lb.classList.toggle("over", !$("#modal").hidden);  // opened from a dialog: in front of it, else behind any that comes
  lb.from_ = calm() ? null : from;
  lb.classList.remove("closing");
  lb.classList.toggle("zoom", !!lb.from_);
  lb.hidden = false;
  if (!lb.from_) return;
  img.style.visibility = "hidden";  // until its size is known
  await img.decode().catch(() => {});
  img.style.visibility = "";
  const frames = zoomFrames(lb, img);
  if (frames) img.animate(frames, { duration: 280, easing: EASE });
}
function lbButtons(actions) {
  const box = $("#lightbox .lb-actions");
  box.innerHTML = actions.map((a, i) => `<button class="btn${a.danger ? " danger" : ""}${a.main ? " primary" : ""}" data-i="${i}">${icon(a.icon)}${esc(a.label)}</button>`).join("");
  box.onclick = (e) => {
    e.stopPropagation();
    const i = e.target.closest("button")?.dataset.i;
    if (i != null) actions[Number(i)].action();
  };
}
/** A 16:9 frame over the picture in full: dragged to its place, made smaller at its corner. save gets [left, top, width] as shares of the picture. */
function cropShown(save, back) {
  const img = $("#lightbox img"), box = $("#crop"), frame = $(".crop-frame", box);
  const ratio = img.naturalWidth / img.naturalHeight, tall = (w) => w * ratio * 9 / 16;  // the frame's height as a share, from its width
  const most = Math.min(1, 16 / 9 / ratio), clamp = (v, max) => Math.max(0, Math.min(max, v));
  let w = most, x = (1 - w) / 2, y = (1 - tall(w)) / 2;
  const paint = () => {
    Object.assign(box.style, { left: `${img.offsetLeft}px`, top: `${img.offsetTop}px`, width: `${img.offsetWidth}px`, height: `${img.offsetHeight}px` });
    Object.assign(frame.style, { left: `${x * 100}%`, top: `${y * 100}%`, width: `${w * 100}%`, height: `${tall(w) * 100}%` });
  };
  box.hidden = false; paint();
  addEventListener("resize", paint);
  box.onpointerdown = (e) => {
    e.preventDefault();
    const size = e.target.tagName === "I", at = { px: e.clientX, py: e.clientY, x, y, w }, r = box.getBoundingClientRect();
    box.setPointerCapture(e.pointerId);
    box.onpointermove = (m) => {
      const dx = (m.clientX - at.px) / r.width, dy = (m.clientY - at.py) / r.height;
      if (size) w = Math.max(.2 * most, Math.min(at.w + Math.max(dx, dy / tall(1)), most, 1 - x, (1 - y) / tall(1)));
      else { x = clamp(at.x + dx, 1 - w); y = clamp(at.y + dy, 1 - tall(w)); }
      paint();
    };
    box.onpointerup = box.onpointercancel = () => { box.onpointermove = null; };
  };
  box.onclick = (e) => e.stopPropagation();
  const end = () => { box.hidden = true; box.end_ = null; removeEventListener("resize", paint); back(); };
  box.end_ = end;
  lbButtons([{ label: "この範囲を保存", icon: "save", main: true, action: async () => { await save([x, y, w]); end(); } }, { label: "やめる", icon: "close", action: end }]);
}
function zoomFrames(lb, img) {
  const a = lb.from_?.isConnected && !lb.hidden && lb.from_.getBoundingClientRect(), b = img.getBoundingClientRect();
  if (!a?.width || !b.width) return null;
  const s = Math.max(a.width / b.width, a.height / b.height), x = Math.max(0, (b.width - a.width / s) / 2), y = Math.max(0, (b.height - a.height / s) / 2);
  return [{ transform: `translate(${a.left + a.width / 2 - b.left - b.width / 2}px, ${a.top + a.height / 2 - b.top - b.height / 2}px) scale(${s})`, clipPath: `inset(${y}px ${x}px round ${8 / s}px)` },
    { transform: "none", clipPath: "inset(0px 0px round 6px)" }];
}
async function closeLightbox() {
  const lb = $("#lightbox"), img = $("img", lb);
  if (lb.hidden || lb.classList.contains("closing")) return;
  if ($("#crop").end_) { $("#crop").end_(); return; }  // first out of choosing the 16:9 part
  img.getAnimations().forEach((a) => { if (!(a instanceof CSSAnimation)) a.cancel(); });
  const frames = zoomFrames(lb, img);
  if (frames) {
    lb.classList.add("closing");
    await img.animate(frames.reverse(), { duration: 220, easing: EASE, fill: "forwards" }).finished.catch(() => {});
    if (!lb.classList.contains("closing")) return;  // another picture was opened meanwhile
  }
  lb.hidden = true; lb.from_ = null;
  lb.classList.remove("closing");
  img.getAnimations().forEach((a) => a.cancel());
}
const webImageActions = (url, name) => [
  { icon: "copy", label: "画像をコピー", action: () => imageAction("copy", url, name) },
  { icon: "save", label: "保存", action: () => imageAction("save", url, name) },
  { icon: "link", label: "URLをコピー", action: () => imageAction("url", url, name) },
];
async function imageAction(kind, url, name) {
  if (kind === "copy") { taskCard("image", T("画像を読み込んでいます…"), null); try { await api("copy_image", url); } finally { endTask("image"); } toast("画像をコピーしました", "ok"); }
  if (kind === "save") {
    taskCard("image", T("画像を保存しています…"), null);
    try { toast(`${T("ダウンロードに保存しました")}${COLON}${(await api("save_image", url, name || "screenshot")).split("\\").pop()}`, "ok"); } finally { endTask("image"); }
  }
  if (kind === "url") copyText(url, "URLをコピーしました");
}

// ---------------------------------------------------------------- background tasks (sync, download, register)
/** progress: 0 to 1, null while it is unknown, false for no bar. sub: a second line under the text. */
function taskCard(id, text, progress = false, cancel = null, sub = "") {
  let card = S.tasks[id];
  if (!card) {
    card = document.createElement("div");
    card.className = "task";
    card.innerHTML = `<div class="task-row">${spinner()}<div class="task-main"><div class="task-text"></div><div class="task-sub"></div></div></div><div class="bar"><div></div></div>`;
    $("#tasks").append(card);
    S.tasks[id] = card;
    if (cancel) {
      const b = document.createElement("button");
      b.className = "icon-btn small"; b.innerHTML = icon("close"); b.dataset.tip = "中止";
      b.onclick = cancel;
      $(".task-row", card).append(b);
    }
  }
  $(".task-text", card).textContent = text;
  $(".task-sub", card).textContent = sub;
  const bar = $(".bar", card);
  bar.hidden = progress === false;
  bar.classList.toggle("indef", progress === null);
  if (typeof progress === "number") $("div", bar).style.width = `${Math.max(0, Math.min(100, progress * 100))}%`;
}
function endTask(id) {
  const card = S.tasks[id];
  if (!card) return;
  delete S.tasks[id];
  card.classList.add("out");
  card.style.animation = "toastOut .25s ease forwards";
  setTimeout(() => card.remove(), 260);
}

window.csEvent = (ev) => {
  switch (ev.type) {
    case "window": paintMaximized(ev.maximized); break;
    case "sync": onSync(ev); break;
    case "register": onRegister(ev); break;
    case "download": onDownload(ev); break;
    case "password": onPassword(ev); break;
    case "account": onAccount(ev); break;
    case "shot": onShot(ev); break;
    case "thumbs": refreshCatalog(); break;
    case "disk": S.owned.forEach((o) => { o.disk = ev.sizes[o.id] ?? o.disk; }); if (S.visible) paintCount(); break;
    case "reviewed": refreshState().then(() => $$("[data-rate]").forEach((b) => paintRate(Number(b.dataset.rate)))); refreshCatalog(); break;
    case "launched": onLaunched(ev); break;
    case "ruffle": ev.done ? endTask("ruffle") : taskCard("ruffle", T("Ruffle（swf再生用）をダウンロード中…"), ev.total ? ev.got / ev.total : null, () => api("cancel_ruffle")); break;
    case "played": S.running.delete(ev.owned_id); paintPlay(); refreshCatalog(); if (currentView() === "stats") renderStats(false); break;
    case "marks_sent": toast(T("オフライン中に変更したクリア・お気に入りなど{n}件を、Delicious Fruitに反映しました", { n: ev.count }), "ok"); marksChanged(); break;
    case "mark_refused": toast(T("{name} の変更はDelicious Fruitに反映できなかったため、元に戻しました：{message}", { name: ev.name, message: T(ev.message) }), "error"); marksChanged(); break;
    case "news": toast(T("登録した作者・タグの新作が{n}作品あります。右上のベルから確認できます", { n: ev.count }), "info"); refreshState(); break;
    case "app_update": onAppUpdate(ev); break;
    case "save_split_failed": toast(T("{name} は専用の保存先に対応していないため、元の保存先に戻しました", { name: ev.title }), "error"); break;
    case "wiki": onWiki(ev); break;
    case "drop": onDrop(ev.paths); break;
    case "error": toast(ev.message, "error"); break;
  }
};

function onWiki(ev) {
  if (ev.state === "failed") { if (!ev.quiet) toast(T("I Wanna Wikiを確認できませんでした\n{msg}", { msg: ev.message || "" }), "error"); return; }
  if (ev.downloaded) toast("今入れたものより新しいバージョンがI Wanna Wikiにあります。カタログの「更新あり」から確認できます", "info");
  else if (ev.found) toast(T("カタログの{n}作品に更新があります。右上のベルから確認できます", { n: ev.found }), "info");
  else if (!ev.quiet) toast("更新されたゲームはありませんでした", "ok");
  refreshCatalog();
  refreshState();
  if ($("#view-settings").classList.contains("active")) renderSettings();
}

function onSync(ev) {
  const chip = $("#sync-chip");
  if (ev.state === "start") {
    chip.hidden = false;
    $(".txt", chip).textContent = ev.what === "feed" ? "作品データを更新中…" : "Delicious Fruitを更新中…";
  } else {
    chip.hidden = true;
    if (ev.state === "done") {
      if (!ev.changed) { if (!ev.auto) toast("作品データは最新です", "ok"); refreshState(); return; }
      if (!ev.auto) toast(T("更新しました（Delicious Fruit {n}作品・{fa} {m}件）", { n: ev.count.toLocaleString(), fa: FA_NAME, m: ev.fa_count.toLocaleString() }), "ok");
      refreshState();
      refreshCatalog();
      if (S.df.games.length) loadDf(S.df.page, true);
    } else {
      toast("データの更新に失敗しました（設定からやり直せます）", "error");
    }
  }
}

function onShot(ev) {
  if (ev.state === "saved") {
    toast(`スクショを保存しました：${ev.title}${ev.thumb ? "\nカタログのサムネイルにしました" : ""}`, "ok");
    refreshCatalog();
  } else if (ev.state === "nogame") {
    toast("前面のウィンドウがカタログのゲームではありません", "error");
  } else {
    toast(`スクショを撮れませんでした：${ev.message}`, "error");
  }
}

// ---------------------------------------------------------------- state & title bar
/** The page of an extension (main.py: own_api). It is not part of the project. */
async function adminUi(st) {
  S.adminUi ||= new Promise((done) => {
    document.head.append(Object.assign(document.createElement("link"), { rel: "stylesheet", href: "admin.css" }), Object.assign(document.createElement("script"), { src: "admin.js", onload: () => done(true), onerror: () => done(false) }));
  });
  if (await S.adminUi) adminState(st);
}
async function refreshState() {
  S.state = await api("get_state");
  const st = S.state;
  if (st.admin) await adminUi(st);
  const chip = $("#account-chip");
  if (st.account) {
    chip.className = "account-chip";
    chip.innerHTML = `<span class="dot"></span>${esc(st.account.name)}${icon("down")}`;
  } else {
    chip.className = "account-chip out";
    chip.innerHTML = `<span class="dot"></span>Delicious Fruitにログイン`;
  }
  paintBell();
}
function initTitleTools() {
  $("#bell").addEventListener("click", () => ($("#news").hidden ? openNews() : closeNews()));
  // Logged in: a menu (refresh the lists, open the profile, log out). Logged out: start the login.
  $("#account-chip").addEventListener("click", (e) => {
    e.stopPropagation();
    if (!S.state?.account) { startLogin(); return; }
    const r = e.currentTarget.getBoundingClientRect();
    showCtx(r.right - 240, r.bottom + 6, [
      { head: T("{name} でログイン中", { name: S.state.account.name }) },
      { label: "クリア・お気に入りを再取得", icon: "refresh", action: () => api("df_sync_account") },
      { label: "Delicious Fruitのマイページを開く", icon: "external", action: () => api("open_url", `https://delicious-fruit.com/profile/${S.state.account.id}`) },
      { sep: true },
      { label: "ログアウト", icon: "login", danger: true, action: logout },
    ]);
  });
}
async function logout() {
  const n = S.state?.pending_marks || 0;
  const html = T("Delicious Fruitからログアウトします。もう一度ログインするまで、クリア・お気に入り・ブックマークは表示されません（Delicious Fruit側の記録は消えません）。")
    + (n ? `<br><b>${T("Delicious Fruitに未反映の変更が{n}件あります。次に同じアカウントでログインしたときに反映します。", { n })}</b>` : "");
  if (await confirmModal("ログアウト", html, "ログアウト")) await api("df_logout");
}
function startLogin() {
  api("df_login");
  toast("開いたウィンドウでDelicious Fruitにログインしてください。ログインが終わると自動で閉じます。");
}
function onAccount(ev) {
  if (ev.state === "login") toast(T("{name} でログインしました", { name: ev.name }), "ok");
  if (ev.state === "synced" && !ev.quiet) toast(T("Delicious Fruitのリストを取得しました（クリア {a}・お気に入り {b}・ブックマーク {c}）", { a: ev.counts.clear, b: ev.counts.favorite, c: ev.counts.bookmark }), "ok");
  if (ev.state === "expired") toast("Delicious Fruitのログインが切れました。もう一度ログインしてください。", "error");
  if (ev.state === "logout") toast("ログアウトしました");
  refreshState().then(() => {
    refreshCatalog();
    if (S.df.games.length) loadDf(S.df.page, true);
    if (S.game) reloadGame();
    if (currentView() === "settings") renderSettings();
  });
}

/** The catalog's picture of a game: own screenshots only, or (setting) the Delicious Fruit list's picture when there is none. */
const ownOnly = () => (prefs.catalogThumb || "df") === "own";
const catThumb = (o) => (o.thumb_own || !ownOnly() ? o.thumb || "" : "");
/** The catalog's game with an own thumbnail that stands for this Delicious Fruit game too (same setting). */
function ownFor(dfId) {
  if (!ownOnly()) return null;
  if (ownFor.of !== S.owned) { ownFor.of = S.owned; ownFor.map = new Map(S.owned.filter((o) => o.df_id && o.thumb_own).map((o) => [o.df_id, o])); }
  return ownFor.map.get(dfId) || null;
}
const dfThumb = (g) => ownFor(g.id)?.thumb || g.thumb;
const bgThumb = (cls, o) => { const t = catThumb(o); return `<div class="${cls}${t ? "" : " none"}" style="${t ? `background-image:url('${esc(t)}')` : ""}"></div>`; };

// ---------------------------------------------------------------- sidebar
function renderSidebar() {
  const recent = S.owned.filter((o) => o.last_played).sort((a, b) => (a.last_played < b.last_played ? 1 : -1)).slice(0, 10);
  $("#side-recent").innerHTML = recent.length ? `<div class="side-title">${icon("clock")}最近遊んだ</div>` + recent.map((o) => `
    <div class="recent" data-id="${o.id}">
      ${bgThumb("rthumb", o)}
      <div style="min-width:0;flex:1"><div class="rt">${esc(o.df_name || o.title)}</div><div class="rs">${fmtDate(o.last_played)}</div></div>
      <button class="rplay" data-play="${o.id}"${o.exe_ok ? "" : " disabled"}>${icon("play")}</button></div>`).join("") : "";
  $$("#side-recent .recent").forEach((el) => el.onclick = (e) => {
    const id = Number(el.dataset.id);
    if (e.target.closest("[data-play]")) { launch(id); return; }
    show("catalog"); S.group = "all"; renderGroups(); renderCatalog(); showOwnedDetail(id);
  });
  paintPlay();
  $("#app-version").textContent = S.state?.version ? `v${S.state.version}` : "";
  const cleared = S.owned.filter((o) => (o.marks || []).includes("clear")).length;
  $("#side-stats").innerHTML = `<div><b>${S.owned.length}</b><span>所持</span></div><div><b>${cleared}</b><span>クリア</span></div>
    <p data-tip="${esc(T("Delicious Fruitの作品データを取得した日時"))}"><span data-no-i18n>${LANG === "ja" ? "作品データ" : "Game lists updated"}</span><span data-no-i18n>${esc(fmtStamp(S.state?.df_synced_at, 16))}</span>${LANG === "ja" ? "<span>更新</span>" : ""}</p>`;
}

// ---------------------------------------------------------------- catalog
const GROUP_COLORS = ["#d7263d", "#ef7b45", "#e3a21a", "#3f9b5a", "#2a9d8f", "#3c6fd1", "#7b4fd1", "#c0479b", "#6b5a55", "#9aa0a6"];
const CATALOG_FILTERS = [
  ["all", "すべて"], ["unplayed", "未プレイ"], ["played", "プレイ済み"], ["nodf", "デリフル未掲載"], ["broken", "要確認"],
];

async function refreshCatalog() {
  const data = await api("list_owned");
  S.owned = prefs.hideNodf ? data.items.filter((o) => o.df_id) : data.items;
  S.packTree = data.packs.map((n) => ({ ...n, id: `pk:${n.key}`, ids: new Set(n.games) }));
  if (isPack(S.group) ? !packNode(S.group) : !SMART_GROUPS.includes(S.group) && !data.groups.some((g) => String(g.id) === String(S.group))) S.group = "all";
  S.running = new Set(data.items.filter((o) => o.running).map((o) => o.id));
  S.groups = data.groups;
  const sets = new Map(S.groups.filter((g) => g.is_set).map((g) => [g.id, g.color]));  // a tag in a group has the colour of the group
  S.groups.forEach((g) => { if (sets.has(g.parent)) { g.own = g.color; g.color = sets.get(g.parent); } });
  sortTags();
  for (const id of [...S.picked]) if (!S.owned.some((o) => o.id === id)) S.picked.delete(id);
  renderGroups();
  renderCatalog();
  renderSidebar();
  if (S.selected != null) {
    if (S.owned.some((o) => o.id === S.selected)) showOwnedDetail(S.selected, false);
    else { S.selected = null; emptyDetail(); }
  } else emptyDetail();
  if (prefs.catalogMode === "tree") loadTree(S.tree);
  if (currentView() === "packs") renderPacks();
}
function emptyDetail() {
  const last = [...S.owned].filter((o) => o.last_played).sort((a, b) => String(b.last_played).localeCompare(String(a.last_played)))[0];
  if (last) { showOwnedDetail(last.id, false); return; }
  $("#catalog-detail").innerHTML = `<div class="empty-detail">${icon("shelf")}ゲームを選ぶと、ここに詳細が表示されます</div>`;
}

/* On the left stand the person's own tags (S.groups), which can stand in groups, and below them the packs shown in the catalog,
   with their parts under them (S.packTree). A game can have any number of tags; which packs it is in follows from their lists. */
const isPack = (id) => String(id).startsWith("pk:");
const isAuthor = (key) => key.startsWith("au:");  // the games of an author, shown like a pack
const packNode = (id) => (S.packTree || []).find((n) => n.id === id);
/** What the lists ask again and again, worked out once when the catalog was read: the tags of each game, the games of each tag. */
function sortTags() {
  S.tagsOf = new Map(); S.tagCount = new Map();
  const owned = new Map(S.owned.map((o) => [o.id, new Set(o.groups)]));
  for (const g of S.groups) {
    if (g.is_set) continue;
    const node = g.pack && packNode(`pk:${g.pack}`), tag = { id: g.pack ? `pk:${g.pack}` : g.id, name: g.name, color: g.color, pack: !!g.pack };
    let n = 0;
    for (const [id, own] of owned) if (node ? node.ids.has(id) : own.has(g.id)) { n++; S.tagsOf.set(id, [...(S.tagsOf.get(id) || []), tag]); }
    S.tagCount.set(g.id, n);
  }
  for (const set of S.groups.filter((g) => g.is_set)) { const inside = new Set(S.groups.filter((g) => g.parent === set.id).map((g) => g.id)); S.tagCount.set(set.id, S.owned.filter((o) => o.groups.some((x) => inside.has(x))).length); }
}
const tagsOf = (o) => S.tagsOf.get(o.id) || [];
const untagged = (o) => !tagsOf(o).some((g) => !g.pack);
function packMenu(n, g) {
  return [{ label: isAuthor(n.key) ? "作者のページを開く" : "パックのページを開く", icon: isAuthor(n.key) ? "user" : "pack", action: () => openPack(n.key) },
    g && { label: "名前と色を変更", icon: "edit", action: () => editGroup(g) },
    { label: "カタログに表示しない", icon: "close", action: async () => { await (isAuthor(n.key) ? api("show_author", n.key.slice(3), false) : api("show_packs", [n.key], false)); refreshCatalog(); } }];
}

/** A tag and, for a group, every tag inside it, as ids. */
function groupTree(id) {
  const ids = new Set([Number(id)]);
  for (const g of S.groups) if (ids.has(g.parent)) ids.add(g.id);  // S.groups: a group comes before the tags inside it
  return ids;
}
/* Groups are open until they are closed, packs closed until they are opened. */
const closedGroups = () => new Set(prefs.closedGroups || []);
const isClosed = (id) => (isPack(id) ? !(prefs.openPacks || []).includes(id.slice(3)) : closedGroups().has(Number(id)));
function foldGroup(id, closed) {
  if (isPack(id)) { const open = new Set(prefs.openPacks || []); closed ? open.delete(id.slice(3)) : open.add(id.slice(3)); prefs.openPacks = [...open]; savePrefs(); return; }
  const now = closedGroups();
  closed ? now.add(Number(id)) : now.delete(Number(id));
  prefs.closedGroups = [...now].filter((x) => S.groups.some((g) => g.id === x)); savePrefs();
}
/** The tags as they are shown: not the ones inside something closed. */
function shownGroups() {
  const closed = closedGroups(), rows = [];
  for (const g of S.groups) {
    if (closed.has(g.parent)) continue;
    if (!g.pack) { rows.push({ ...g, gid: g.id, kids: !!g.is_set, closed: closed.has(g.id), count: S.tagCount.get(g.id) || 0 }); continue; }
    const shown = new Set();
    for (const n of S.packTree) {
      const top = !n.parent && n.key === g.pack;
      if (!top && !(shown.has(n.parent) && !isClosed(`pk:${n.parent}`))) continue;
      shown.add(n.key);
      rows.push({ id: n.id, gid: top ? g.id : null, name: top ? g.name : n.name, color: g.color, pack: true, depth: n.depth, parent: n.parent,
        kids: S.packTree.some((x) => x.parent === n.key), closed: isClosed(n.id), count: n.have, all: n.cleared === n.of });
    }
  }
  return rows;
}

/** Rows that got another place slide there, and new ones fade in, instead of jumping. */
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const EASE = "cubic-bezier(.2, .8, .2, 1)";
function renderGroups(slide = true) {
  const was = new Map($$("#group-list .group").map((el) => [el.dataset.id, el.offsetTop]));
  paintGroups();
  if (!slide || !was.size || calm()) return;
  $$("#group-list .group").forEach((el) => {
    const from = was.get(el.dataset.id), by = from - el.offsetTop;
    if (from == null) el.animate([{ opacity: 0, transform: "translateX(-10px)" }, { opacity: 1, transform: "none" }], { duration: 240, easing: EASE });
    else if (by) el.animate([{ transform: `translateY(${by}px)` }, { transform: "none" }], { duration: 240, easing: EASE });
  });
}
/** Open or close a group or a pack: its rows grow out of it, or shrink back into it. */
async function toggleFold(id, close) {
  const inside = isPack(id) ? (x) => String(x).startsWith(`${id}/`) : ((tree) => (x) => x !== id && tree.has(Number(x)))(groupTree(id));
  const rows = () => $$("#group-list .group").filter((el) => inside(el.dataset.id));
  const flat = { height: "0px", opacity: 0, transform: "translateY(-8px)" }, full = { height: "36px", opacity: 1, transform: "none" };
  const run = (frames) => Promise.all(rows().map((el) => { el.getAnimations().forEach((a) => a.cancel()); el.style.overflow = "hidden"; return el.animate(frames, { duration: 220, easing: EASE, fill: "both" }).finished.catch(() => {}); }));
  foldGroup(id, close);
  // what is shown would be out of sight: show the one that was closed instead
  if (close && inside(S.group)) { S.group = String(id); renderCatalog(); }
  if (close) {
    $$("#group-list .group").find((el) => el.dataset.id === String(id))?.querySelector(".fold")?.classList.add("closed");  // it turns by itself (style.css)
    if (!calm()) await run([full, flat]);
    if (isClosed(id)) renderGroups(false);  // unless it was opened again meanwhile
    return;
  }
  const before = new Set(rows());
  renderGroups(false);
  if (calm()) return;
  await run([flat, full]);
  if (!isClosed(id)) rows().concat([...before]).forEach((el) => { el.style.overflow = ""; el.getAnimations().forEach((a) => a.cancel()); });
}
/** One straight line for each group a row is in, under the arrow of that group. "last": it ends here. */
function treeLines(rows) {
  rows.forEach((g, i) => { g.lines = Array.from({ length: g.depth || 0 }, (_, k) => ((rows[i + 1]?.depth || 0) > k ? "" : "last")); });
  return rows;
}
function paintGroups() {
  const marked = (k) => S.owned.filter((o) => (o.marks || []).includes(k)).length;
  const own = treeLines(shownGroups()), packs = own.filter((g) => g.pack);
  const rows = [
    { id: "all", name: "すべて", ...(design("all") ? { icon: "shelf", fixed: true } : { color: "var(--accent)" }), count: S.owned.length },
    { id: "updates", name: "更新あり", icon: "refresh", count: S.owned.filter((o) => o.update).length, hideEmpty: true },
    { id: "favorite", name: "お気に入り", icon: "heart", count: marked("favorite") },
    { id: "bookmark", name: "ブックマーク", icon: "bookmark", count: marked("bookmark") },
    { id: "cleared", name: "クリア", icon: "check", count: marked("clear") },
    { id: "uncleared", name: "未クリア", icon: "circle", count: S.owned.length - marked("clear"), always: true },
    { sep: true },
    ...own.filter((g) => !g.pack),
    { id: "none", name: "タグなし", color: "var(--line-strong)", count: S.owned.filter(untagged).length },
    ...(packs.length ? [{ title: "パック" }, ...packs] : []),
  ].filter((g) => !(g.hideEmpty && !g.count) && !(g.icon && !g.fixed && !g.hideEmpty && !S.state?.account && (g.always ? !marked("clear") : !g.count)));
  const html = rows.map((g) => g.sep ? `<div class="group-sep"></div>` : g.title ? `<div class="groups-head packs-head"><span>${g.title}</span></div>` : `<div class="group${g.icon ? ` smart ${g.id}` : ""}${g.is_set ? " set" : ""}${g.depth ? " member" : ""}" data-id="${g.id}"${g.depth != null ? `${g.gid ? ` data-gid="${g.gid}" draggable="true"` : ""} style="--depth:${g.depth};--set:${esc((g.pack ? g : S.groups.find((x) => x.id === g.parent) || g).color)}"` : ""}>
    ${(g.lines || []).map((l, i) => `<i class="tl ${l}" style="--i:${i}"></i>`).join("")}${g.kids ? `<button class="fold" aria-label="開く・閉じる">${icon("chevron")}</button>` : ""}${g.icon ? `<span class="gi">${icon(g.icon)}</span>` : g.pack ? (g.depth ? "" : `<span class="gi" style="color:${esc(g.color)}">${icon(isAuthor(g.id.slice(3)) ? "user" : "pack")}</span>`) : `<span class="swatch" style="background:${esc(g.color)}"></span>`}<span class="name">${esc(g.name)}</span>${g.all ? `<span class="all" data-tip="全作品クリア">${icon("check")}</span>` : ""}<span class="n">${g.count}</span></div>`);
  // A row that says the same stays the same element: made anew under the pointer, it lost its grey for a moment.
  const list = $("#group-list"), old = new Map([...list.children].map((el) => [el.html_, el])), hold = document.createElement("template");
  const now = html.map((text) => {
    let el = old.get(text);
    if (el) old.delete(text); else { hold.innerHTML = text; el = hold.content.firstElementChild; el.html_ = text; }
    return el;
  });
  const counts = new Map([...old.values()].filter((el) => el.dataset.id).map((el) => [el.dataset.id, $(".n", el)?.textContent]));
  now.forEach((el) => { const was = counts.get(el.dataset.id), n = $(".n", el); if (was != null && n && was !== n.textContent) n.classList.add("bump"); });  // a number that changed
  old.forEach((el) => el.remove());
  now.forEach((el, i) => {
    if (list.children[i] !== el) list.insertBefore(el, list.children[i] || null);
    const g = rows[i];
    if (g.sep || g.title) return;
    el.classList.toggle("active", String(S.group) === String(g.id));
    $(".fold", el)?.classList.toggle("closed", g.closed);
  });
  $$("#group-list .group").forEach((el) => {
    const id = el.dataset.id;
    el.onclick = () => {
      if (S.group === id) return;
      S.group = id; $$("#group-list .group").forEach((x) => x.classList.toggle("active", x === el)); renderCatalog(); renderGroups();
    };
    const node = packNode(id), gid = el.dataset.gid ? Number(el.dataset.gid) : null, fold = $(".fold", el), me = S.groups.find((x) => x.id === gid);
    if (fold) fold.onclick = (e) => { e.stopPropagation(); toggleFold(id, !fold.classList.contains("closed")); };
    el.oncontextmenu = (e) => {
      e.preventDefault();
      if (node && !me) showCtx(e.clientX, e.clientY, [{ head: node.name }, ...packMenu(node)]);
      else if (me) groupMenu(e.clientX, e.clientY, me);
    };
    if (me) dragGroup(el, gid);
    if (me || id === "none") {
      const takes = !node && !el.classList.contains("set");
      el.ondragover = (e) => { if (S.dragGroup != null) groupOver(e, el, me); else if (takes && e.dataTransfer.types.includes("text/cs-owned")) { e.preventDefault(); e.dataTransfer.dropEffect = "move"; el.classList.add("drop-target"); } };
      el.ondragleave = () => el.classList.remove("drop-target", "drop-before", "drop-after");
      el.ondrop = async (e) => {
        el.classList.remove("drop-target", "drop-before", "drop-after");
        if (S.dragGroup != null) {
          const to = groupSpot(e, el, me), moved = S.dragGroup;
          e.preventDefault(); S.dragGroup = null;
          if (to?.join) editGroup(null, { set: [to.join, moved] }); else if (to) await placeGroup(moved, to.parent, to.before);
          return;
        }
        const ids = JSON.parse(e.dataTransfer.getData("text/cs-owned") || "[]");
        if (!ids.length || !takes) return;
        e.preventDefault();
        await (me ? tagGames(ids, gid) : untagGames(ids));
      };
    }
  });
}
/** Tags are dragged too, to put them in order. */
function dragGroup(el, id) {
  el.ondragstart = (e) => {
    S.dragGroup = id;
    e.dataTransfer.setData("text/cs-group", String(id));
    e.dataTransfer.effectAllowed = "move";
    el.classList.add("dragging");
  };
  el.ondragend = () => {
    S.dragGroup = null;
    $$("#group-list .group").forEach((x) => x.classList.remove("dragging", "drop-target", "drop-before", "drop-after"));
  };
}
/** Where a dragged tag or group would go: above and below a row mean before and after it. The middle of a group
    means into it; the middle of a tag that is in no group makes a new group of the two. A pack stays at the top, as a group does. */
function groupSpot(e, el, g) {
  if (!g) return S.groups.find((x) => x.id === S.dragGroup)?.pack ? null : { parent: null, before: null, how: "drop-before" };
  const me = S.groups.find((x) => x.id === S.dragGroup);
  if (!me || g.id === me.id || g.parent === me.id || !g.pack !== !me.pack) return null;  // tags among tags, packs among packs
  const box = el.getBoundingClientRect(), at = (e.clientY - box.top) / box.height;
  const next = (x) => { const row = S.groups.filter((y) => y.parent === x.parent && y.id !== me.id && !y.pack === !x.pack); return row[row.findIndex((y) => y.id === x.id) + 1]?.id ?? null; };
  const kids = S.groups.filter((x) => x.parent === g.id && x.id !== me.id), open = g.is_set && kids.length && !closedGroups().has(g.id);
  if (me.is_set || me.pack) {  // a group goes between the top ones, never inside
    if (g.parent == null) return at < .5 || open ? { parent: null, before: g.id, how: "drop-before" } : { parent: null, before: next(g), how: "drop-after" };
    const around = S.groups.find((x) => x.id === g.parent);
    return next(g) == null ? { parent: null, before: next(around), how: "drop-after" } : null;
  }
  const middle = g.is_set || (g.parent == null && !g.pack);
  if (at < (middle ? .3 : .5)) return { parent: g.parent, before: g.id, how: "drop-before" };
  if (middle && at < .7) return g.is_set ? { parent: g.id, before: null, how: "drop-target" } : { join: g.id, how: "drop-target" };
  if (open) return { parent: g.id, before: kids[0].id, how: "drop-after", inside: true };
  return { parent: g.parent, before: next(g), how: "drop-after" };
}
function groupOver(e, el, g) {
  const to = groupSpot(e, el, g);
  for (const c of ["drop-target", "drop-before", "drop-after"]) el.classList.toggle(c, to?.how === c);
  el.classList.toggle("drop-inside", !!to?.inside);
  if (to) { e.preventDefault(); e.dataTransfer.dropEffect = "move"; }
}
async function placeGroup(id, parent, before = null) {
  if (parent != null) foldGroup(parent, false);  // show where it went
  await api("place_group", id, parent, before);
  await refreshCatalog();
}
/** The same without dragging: the groups a tag can go into. */
function placeMenu(x, y, g) {
  const sets = S.groups.filter((x) => x.is_set);
  showCtx(x, y, [
    { head: T("「{name}」を入れるグループ", { name: g.name }) },
    sets.length ? { list: sets.map((x) => ({ label: x.name, swatch: x.color, on: x.id === g.parent, action: () => placeGroup(g.id, x.id) })) } : null,
    sets.length ? { sep: true } : null,
    { label: "新しいグループを作る", icon: "plus", action: () => editGroup(null, { set: [g.id] }) },
    g.parent ? { label: "グループから出す", icon: "close", action: () => placeGroup(g.id, null) } : null,
  ]);
}
const SMART_GROUPS = ["all", "none", "favorite", "bookmark", "cleared", "uncleared", "updates"];
function groupMenu(x, y, g) {
  const row = S.groups.filter((s) => s.parent === g.parent && !s.pack === !g.pack), at = row.findIndex((s) => s.id === g.id);
  const move = (before) => async () => { await api("place_group", g.id, g.parent, before?.id ?? null); refreshCatalog(); };
  showCtx(x, y, [
    { head: g.name },
    ...(g.pack ? packMenu(packNode(`pk:${g.pack}`), g) : [
    g.is_set ? null : { label: "このタグを付けるゲームを選ぶ…", icon: "select", action: () => bulkGroup(g) },
    { label: "名前と色を変更", icon: "edit", action: () => editGroup(g) },
    g.is_set ? { label: "このグループにタグを作る", icon: "plus", action: () => editGroup(null, { parent: g.id }) }
      : { label: "グループに入れる…", icon: "folder", action: () => setTimeout(() => placeMenu(x, y, g)) }]),
    { sep: true },
    { label: "上へ", icon: "up", disabled: at <= 0, action: move(row[at - 1]) },
    { label: "下へ", icon: "down", disabled: at >= row.length - 1, action: move(row[at + 2]) },
    { sep: true },
    g.pack ? null : g.is_set ? { label: "グループを解除", icon: "close", action: async () => {  // nothing is lost: the tags stay
      await api("delete_group", g.id); if (String(S.group) === String(g.id)) S.group = "all"; refreshCatalog();
    } } : { label: "タグを削除", icon: "trash", danger: true, action: async () => {
      if (await confirmModal("タグを削除", T("「{name}」を削除します。ゲームは消えません。", { name: esc(g.name) }), "削除")) {
        await api("delete_group", g.id); if (String(S.group) === String(g.id)) S.group = "all"; refreshCatalog();
      } } },
  ]);
}
async function tagGames(ids, groupId, on = true) {
  if (on && ids.length === 1) S.newTag = `${ids[0]} ${groupId}`;  // it pops up where the tags of the game stand
  await api("tag_games", ids, groupId, on);
  const name = S.groups.find((x) => x.id === groupId)?.name || "";
  toast(ids.length === 1 ? T(on ? "タグ「{name}」を付けました" : "タグ「{name}」を外しました", { name }) : T(on ? "{n}件にタグ「{name}」を付けました" : "{n}件からタグ「{name}」を外しました", { n: ids.length, name }), "ok");
  refreshCatalog();
}
async function untagGames(ids) {
  await api("untag_games", ids);
  toast("タグを外しました", "ok");
  refreshCatalog();
}

/** Name and colour of a tag or a group. New: { parent } for a tag in that group, { set: ids } for a group of these tags, { games } to get the new tag. */
function editGroup(group = null, { parent = null, set = null, games = null } = {}) {
  const isSet = !!(set || group?.is_set);
  let color = group?.own || group?.color || GROUP_COLORS[S.groups.length % GROUP_COLORS.length];
  const fixed = !!(parent || S.groups.find((g) => g.id === group?.parent)?.is_set);  // in a group the group says the colour
  const body = openModal(isSet ? (group ? "グループを編集" : "グループを作る") : group ? "タグを編集" : "タグを作る", `
    <div class="form-grid"><div>名前</div><input type="text" id="g-name" value="${esc(group?.name || "")}" placeholder="${isSet ? "例：ジャンル別" : "例：高難度"}">
    ${fixed ? "" : `<div>色</div><div class="swatches">${GROUP_COLORS.map((c) => `<button class="swatch-btn${c === color ? " sel" : ""}" data-c="${c}" style="background:${c}"></button>`).join("")}
      <label class="swatch-btn custom${GROUP_COLORS.includes(color) ? "" : " sel"}" data-tip="好きな色" style="${GROUP_COLORS.includes(color) ? "" : `background:${color}`}"><input type="color" id="g-color" value="${color}"></label></div>`}</div>`,
    `<span></span><div style="display:flex;gap:8px"><button class="btn" data-close>キャンセル</button><button class="btn primary" id="g-ok">${group ? "保存" : "作成"}</button></div>`, "narrow");
  $$("button.swatch-btn", body).forEach((b) => b.onclick = () => { color = b.dataset.c; $$(".swatch-btn", body).forEach((x) => x.classList.toggle("sel", x === b)); });
  if (!fixed) $("#g-color").oninput = (e) => {
    color = e.target.value;
    const lab = e.target.parentNode; lab.style.background = color;
    $$(".swatch-btn", body).forEach((x) => x.classList.toggle("sel", x === lab));
  };
  $("#g-name").focus();
  const ok = async () => {
    const name = $("#g-name").value;
    let id = group?.id;
    if (group) await api("update_group", group.id, name, color); else id = set ? await api("add_set", name, color, set) : await api("add_group", name, color, parent);
    if (parent) foldGroup(parent, false);
    closeModal();
    await refreshCatalog();
    if (games) tagGames(games, id);
  };
  $("#g-ok").onclick = ok;
  $("#g-name").onkeydown = (e) => { if (e.key === "Enter") ok(); };
}

/** Tick games in a searchable list; the ticked ones have the tag then. */
function bulkGroup(g) {
  const inGroup = new Set(S.owned.filter((o) => o.groups.includes(g.id)).map((o) => o.id));
  const chosen = new Set(inGroup);
  const body = openModal(T("タグ「{name}」を付けるゲーム", { name: g.name }), `
    <div style="display:flex;gap:8px;margin-bottom:10px;align-items:center"><label class="search" style="flex:1"><span data-icon="search"></span><input type="search" id="bg-q" placeholder="検索"></label>
      <button class="btn small" id="bg-all">表示中をすべて選ぶ</button><button class="btn small" id="bg-none">すべて外す</button></div>
    <div class="pick-list" id="bg-list"></div>`,
    `<span class="hint" id="bg-n"></span><div style="display:flex;gap:8px"><button class="btn" data-close>キャンセル</button><button class="btn primary" id="bg-ok">保存</button></div>`, "narrow");
  const visible = () => { const q = $("#bg-q").value.trim().toLowerCase(); return S.owned.filter((o) => !q || `${o.df_name || o.title} ${(o.authors || []).join(" ")}`.toLowerCase().includes(q)); };
  const paint = () => {
    $("#bg-list").innerHTML = visible().map((o) => {
      return `<label class="pick-item"><input type="checkbox" data-id="${o.id}"${chosen.has(o.id) ? " checked" : ""}>${thumbHtml(catThumb(o), "thumb")}
        <span class="pt">${esc(o.df_name || o.title)}</span>${tagLabels(tagsOf(o).filter((x) => !x.pack && x.id !== g.id))}</label>`;
    }).join("") || `<div class="empty">見つかりません</div>`;
    $$("#bg-list input").forEach((c) => c.onchange = () => { c.checked ? chosen.add(Number(c.dataset.id)) : chosen.delete(Number(c.dataset.id)); count(); });
    count();
  };
  const count = () => { $("#bg-n").textContent = T("{n}件を選択中", { n: chosen.size }); };
  $("#bg-q").oninput = paint;
  $("#bg-all").onclick = () => { visible().forEach((o) => chosen.add(o.id)); paint(); };
  $("#bg-none").onclick = () => { chosen.clear(); paint(); };
  $("#bg-ok").onclick = async () => {
    const add = [...chosen].filter((id) => !inGroup.has(id));
    const remove = [...inGroup].filter((id) => !chosen.has(id));
    if (add.length) await api("tag_games", add, g.id);
    if (remove.length) await api("tag_games", remove, g.id, false);
    closeModal();
    toast(T("「{name}」を更新しました（{n}件）", { name: g.name, n: chosen.size }), "ok");
    refreshCatalog();
  };
  paint();
  $("#bg-q").focus();
}

/** The rating and difficulty the catalog shows, filters and sorts by: Delicious Fruit's or the person's own. */
const myScores = () => prefs.catalogScore === "mine";
const scoresOf = (o) => (myScores() || o.df_id === null ? { r: o.my_rating, d: o.my_difficulty } : { r: o.rating, d: o.difficulty });
function catalogItems() {
  const q = $("#catalog-q").value.trim().toLowerCase();
  const f = prefs.catalogFilter;
  const pack = packNode(S.group), branch = pack || SMART_GROUPS.includes(S.group) ? null : groupTree(S.group);
  let items = S.owned.filter((o) => S.group === "all" || (S.group === "none" ? untagged(o)
    : S.group === "favorite" || S.group === "bookmark" ? (o.marks || []).includes(S.group)
    : S.group === "cleared" || S.group === "uncleared" ? (o.marks || []).includes("clear") === (S.group === "cleared")
    : S.group === "updates" ? !!o.update
    : pack ? pack.ids.has(o.id) : o.groups.some((x) => branch.has(x))));
  if (q) items = items.filter((o) => `${o.df_name || ""} ${o.title} ${(o.authors || []).join(" ")}`.toLowerCase().includes(q));
  const cleared = (o) => (o.marks || []).includes("clear");
  const r = prefs.catalogRange || {};
  const bound = (k) => (r[k] === "" || r[k] == null || isEdge(k, r[k]) ? null : Number(r[k]));
  const [rmin, rmax, dmin, dmax] = ["rating_min", "rating_max", "difficulty_min", "difficulty_max"].map(bound);
  const R = (o) => scoresOf(o).r, D = (o) => scoresOf(o).d;
  if (rmin != null) items = items.filter((o) => R(o) != null && R(o) >= rmin);
  if (rmax != null) items = items.filter((o) => R(o) != null && R(o) <= rmax);
  if (dmin != null) items = items.filter((o) => D(o) != null && D(o) >= dmin);
  if (dmax != null) items = items.filter((o) => D(o) != null && D(o) <= dmax);
  if (r.year) { const when = `${r.year}${r.month ? `-${String(r.month).padStart(2, "0")}` : ""}`; items = items.filter((o) => String(o.release || "").startsWith(when)); }
  if (r.tags?.length || r.not_tags?.length) items = items.filter((o) => {
    const has = (t) => (o.tags || []).some((x) => sameTag(x, t));
    return (r.tags || []).every(has) && !(r.not_tags || []).some(has);
  });
  items = items.filter((o) => f === "all" || (f === "unplayed" && !o.launches) || (f === "played" && o.launches) || (f === "cleared" && cleared(o))
    || (f === "uncleared" && !cleared(o)) || (f === "nodf" && !o.df_id) || (f === "broken" && (!o.exists || !o.exe_ok)));
  const key = prefs.catalogSort, dir = prefs.catalogDir === "asc" ? 1 : -1;
  const val = (o) => ({ added: o.added_at || "", title: (o.df_name || o.title || "").toLowerCase(), release: o.release || "", rating: scoresOf(o).r ?? -1, difficulty: scoresOf(o).d ?? -1,
    played: o.last_played || "", playtime: o.play_seconds || 0 })[key];
  return items.sort((a, b) => { const x = val(a), y = val(b); return (key === "release" && !x - !y) || (x < y ? -1 : x > y ? 1 : a.id - b.id) * dir; });
}

const CATALOG_RANGE_KEYS = { "cf-rmin": "rating_min", "cf-rmax": "rating_max", "cf-dmin": "difficulty_min", "cf-dmax": "difficulty_max" };
function catalogFiltered() {
  const r = prefs.catalogRange || {};
  return prefs.catalogFilter !== "all" || !!(r.year || r.tags?.length || r.not_tags?.length) || Object.values(CATALOG_RANGE_KEYS).some((k) => r[k] !== "" && r[k] != null && !isEdge(k, r[k]));
}
function paintCatalogFilters() {
  reveal($("#catalog-filters"), !!prefs.catalogFiltersOpen);
  $("#catalog-filter-btn").classList.toggle("on", !!prefs.catalogFiltersOpen);
  $("#catalog-filter-dot").hidden = !catalogFiltered();
  paintTags();
}
function initCatalogFilters() {
  let timer = 0;
  whenPick("cf", () => prefs.catalogRange, (f) => setCatalogTags(f));
  tagPick("cf", () => prefs.catalogRange, (f) => { prefs.catalogRange = f; savePrefs(); paintCatalogFilters(); renderCatalog(); });
  for (const [el, key] of Object.entries(CATALOG_RANGE_KEYS)) {
    $(`#${el}`).value = rangeShow(key, prefs.catalogRange[key]);
    refillRange($(`#${el}`), key);
    $(`#${el}`).addEventListener("input", (e) => {
      prefs.catalogRange[key] = e.target.value;
      clearTimeout(timer);
      timer = setTimeout(() => { savePrefs(); paintCatalogFilters(); renderCatalog(); }, 200);
    });
  }
  $("#cf-reset").onclick = () => {
    prefs.catalogRange = { tags: [], not_tags: [] }; prefs.catalogFilter = "all"; savePrefs();
    Object.entries(CATALOG_RANGE_KEYS).forEach(([el, key]) => { $(`#${el}`).value = rangeShow(key, ""); });
    renderCatalogChips(); paintCatalogFilters(); renderCatalog();
  };
}
function renderCatalogChips() {
  if ($("#catalog-filter-dot")) $("#catalog-filter-dot").hidden = !catalogFiltered();
  $("#catalog-chips").innerHTML = CATALOG_FILTERS.map(([k, label]) => `<button class="chip${prefs.catalogFilter === k ? " on" : ""}" data-k="${k}">${label}</button>`).join("");
  $$("#catalog-chips .chip").forEach((c) => c.onclick = () => { prefs.catalogFilter = c.dataset.k; savePrefs(); renderCatalogChips(); renderCatalog(); });
}

/* What is known of a game, the same signs in every list and on every card. */
const MARKS_SHOWN = [["clear", "check", "クリア"], ["favorite", "heart", "お気に入り"], ["bookmark", "bookmark", "ブックマーク"]];
const markBadges = (marks, owned) => { const has = [...(owned ? [["owned", "shelf", "所持"]] : []), ...MARKS_SHOWN.filter(([k]) => (marks || []).includes(k))];
  return has.length ? `<span class="mks">${has.map(([k, ic, name]) => `<span class="mk ${k}" data-tip="${name}">${icon(ic)}</span>`).join("")}</span>` : ""; };
const stateCls = (marks) => ((marks || []).includes("clear") ? " cleared" : "");
/** The tags of a game in their colours. The ones there is no room for are left out whole (style.css); the tip has them all. */
const tagLabels = (tags) => (tags.length ? `<span class="t-tags" data-no-i18n data-tip="${esc(tags.map((g) => g.name).join(", "))}">${tags.map((g) => `<span class="fold-tag" style="--c:${esc(g.color)}">${esc(g.name)}</span>`).join("")}</span>` : "");
/** A game as a card: the picture with its signs, under it the name, the scores with its tags, and one more line. */
const cardHtml = ({ pic, name, marks, owned, r, d, by, warn = "", over = "", tags = "" }) =>
  `<span class="card-pic">${pic}${markBadges(marks, owned) + warn && `<span class="card-top">${markBadges(marks, owned)}${warn}</span>`}${over}</span><span class="au-t"><b class="nm" data-no-i18n title="${esc(name)}">${esc(name)}</b><span class="ms">${heart(r)}${star(d)}${tags}</span><span class="hint nm" data-no-i18n>${esc(by) || "&nbsp;"}</span></span>`;

/** The same games drawn again because something about one of them changed: they do not come in anew. */
const drawnAgain = (list, what) => { list.classList.toggle("same", list.what_ === what); list.what_ = what; };
/** Above the games of a pack: how much of it is here and how much is cleared. The bars grow from where they were. */
function paintGoal() {
  const n = packNode(S.group), box = $("#pack-goal");
  if (!n) { reveal(box, false); return; }
  const at = (id) => box.at_?.id === id, was = box.at_ || {}, pc = (k) => (n.of ? n[k] / n.of * 100 : 0);
  const bar = (k, label, ic) => `<div class="pg-row ${k}"><span>${icon(ic)}${label}</span><span class="pg-bar"><i style="width:${pc(k)}%"></i></span><span class="pg-n"><b>${num(n[k])}</b> / ${num(n.of)}</span></div>`;
  const html = `${bar("have", "所持", "shelf")}${bar("cleared", "クリア", "check")}`;
  if (box.html_ !== html) {
    box.innerHTML = box.html_ = html;
    for (const k of ["have", "cleared"]) {
      const from = was[k] ?? 0, i = $(`.pg-row.${k} i`, box);
      if (!calm()) i.animate([{ width: `${from}%` }, { width: `${pc(k)}%` }], { duration: 620, easing: EASE });
      if (at(n.id) && pc(k) > from) $(`.pg-row.${k} .pg-n b`, box).classList.add("bump");
    }
    box.at_ = { id: n.id, have: pc("have"), cleared: pc("cleared") };
  }
  reveal(box, true);
}
function renderCatalog() {
  const items = catalogItems();
  paintGoal();
  S.visible = items.map((o) => o.id);
  paintCount(items);
  const tiles = prefs.catalogView !== "list" && items.length > 0;
  $("#catalog-list").classList.toggle("tiles", tiles); $("#catalog-list").classList.toggle("small", tiles && prefs.catalogView === "small");
  drawnAgain($("#catalog-list"), `${prefs.catalogView} ${S.visible}`);
  $("#catalog-list").innerHTML = items.length ? items.map((o, i) => {
    const tags = tagLabels(tagsOf(o).filter((g) => !g.pack && String(g.id) !== String(S.group)));
    const cleared = (o.marks || []).includes("clear");
    const warn = !o.exists ? `<span class="badge bad">フォルダなし</span>` : !o.exe_ok ? `<span class="badge warn">起動ファイルなし</span>`
      : o.update ? `<span class="badge upd">${icon("refresh")}${LANG === "ja" ? "更新あり" : "Update"}</span>` : "";
    const sc = scoresOf(o);
    const head = `<div class="drow crow${cleared ? " cleared" : ""}${S.selected === o.id ? " sel" : ""}${S.picked.has(o.id) ? " picked" : ""}" data-id="${o.id}" draggable="true" style="--i:${i}">`;
    const play = o.exists ? `<button class="btn play play-mini" data-play="${o.id}" data-tip="起動"${o.exe_ok ? "" : " disabled"}>${icon("play")}</button>` : "";
    if (tiles) return `${head}${cardHtml({ pic: thumbHtml(catThumb(o)), name: o.df_name || o.title, marks: o.marks, r: sc.r, d: sc.d, by: (o.authors || []).join(", "), warn, over: play, tags })}</div>`;
    return `${head}
      ${thumbHtml(catThumb(o), "thumb")}
      <div class="info"><div class="name"><span class="t">${esc(o.df_name || o.title)}</span>${markBadges(o.marks)}${o.df_id ? "" : `<span class="badge nodf">デリフル未掲載</span>`}</div>
        <div class="by"><span class="t">${esc((o.authors || []).join(", ")) || "&nbsp;"}</span>${warn}</div>
        <div class="line">${heart(sc.r)}${star(sc.d)}<span class="ptime"${o.clock_total != null ? ` data-tip="${esc(openTimeTip(o))}"` : ""}>${o.launches ? fmtDuration(o.play_seconds) : "未プレイ"}</span>${tags}</div></div>
      ${play}
    </div>`;
  }).join("") : `<div class="empty">${S.owned.length ? "条件に合うゲームがありません" : "まだゲームがありません。<br>「ゲームを追加」かフォルダのドラッグ＆ドロップで登録できます。"}</div>`;

  $$("#catalog-list .drow").forEach((el) => {
    const id = Number(el.dataset.id);
    el.onclick = (e) => {
      if (e.target.closest("[data-play]") && !S.picked.size) return;
      if (e.ctrlKey) { togglePick(id); return; }
      if (e.shiftKey && S.anchor != null) { pickRange(S.anchor, id); return; }
      const again = S.selected === id && !S.picked.size;
      S.picked.clear(); S.anchor = id;
      renderPicks();
      if (!again) showOwnedDetail(id);
    };
    el.oncontextmenu = (e) => { e.preventDefault(); ownedMenu(e.clientX, e.clientY, id); };
    el.ondragstart = (e) => {
      const ids = S.picked.size && S.picked.has(id) ? [...S.picked] : [id];
      e.dataTransfer.setData("text/cs-owned", JSON.stringify(ids));
      e.dataTransfer.effectAllowed = "move";
    };
  });
  $$("#catalog-list [data-play]").forEach((b) => b.onclick = (e) => { if (S.picked.size) return; e.stopPropagation(); launch(Number(b.dataset.play)); });
  paintPlay();
  renderPicks();
}
/** How many games are shown, and the room they take on the disk. */
function paintCount(items = S.owned.filter((o) => S.visible.includes(o.id))) {
  const size = items.some((o) => o.disk == null && o.exists) ? "" : fmtSize(items.reduce((n, o) => n + (o.disk || 0), 0));
  $("#catalog-count").innerHTML = `${T("{n}作品", { n: `${items.length === S.owned.length ? "" : `${items.length} / `}${S.owned.length}` })}${size ? `<span class="room" data-tip="${esc(T("表示中の作品のフォルダの合計"))}">${size}</span>` : ""}`;
}
function togglePick(id) {
  if (!S.picked.size && S.selected != null && S.selected !== id) S.picked.add(S.selected);
  S.picked.has(id) ? S.picked.delete(id) : S.picked.add(id);
  S.anchor = id;
  renderPicks();
}
function pickRange(a, b) {
  const list = S.visible || [];
  let i = list.indexOf(a), j = list.indexOf(b);
  if (i < 0 || j < 0) return;
  if (i > j) [i, j] = [j, i];
  list.slice(i, j + 1).forEach((id) => S.picked.add(id));
  renderPicks();
}
function renderPicks() {
  $("#catalog-list").classList.toggle("picking", S.picked.size > 0);  // no game starts by a slip while games are being picked
  $$("#catalog-list .drow").forEach((el) => el.classList.toggle("picked", S.picked.has(Number(el.dataset.id))));
  const bar = $("#selbar");
  const on = S.picked.size > 0, was = bar.dataset.on === "1";
  bar.dataset.on = on ? "1" : "";
  if (!on) {
    if (!was || calm()) { bar.hidden = true; return; }
    bar.animate([{ opacity: 1, transform: "none" }, { opacity: 0, transform: "translateY(10px)" }], { duration: 160, easing: "ease-in" }).finished
      .then(() => { if (!bar.dataset.on) bar.hidden = true; }, () => {});
    return;
  }
  bar.getAnimations().forEach((a) => { if (!(a instanceof CSSAnimation)) a.cancel(); });
  bar.hidden = false;
  bar.innerHTML = `<b>${T("{n}件を選択中", { n: S.picked.size })}</b><button class="btn small" id="sb-move">${icon("tag")}タグ</button>
    <button class="btn small" id="sb-remove">${icon("trash")}カタログから外す</button><button class="icon-btn small" id="sb-clear" data-tip="選択を解除" style="color:inherit">${icon("close")}</button>`;
  menuButton($("#sb-move"), () => groupTargets([...S.picked]));
  $("#sb-remove").onclick = () => removeOwned([...S.picked]);
  $("#sb-clear").onclick = () => { S.picked.clear(); renderPicks(); };
}
/** The person's own tags, ticked when all of these games have them: a click gives the tag or takes it away. */
const groupTargets = (ids) => { const games = gamesOf(ids), has = (g) => games.every((o) => o.groups.includes(g.id));
  return [
    { list: S.groups.filter((g) => !g.pack).map((g) => (g.is_set ? { head: g.name } : { label: g.name, swatch: g.color, depth: g.depth, on: has(g), action: () => tagGames(ids, g.id, !has(g)) })) },
    { sep: true },
    { label: "新しいタグを作って付ける", icon: "plus", action: () => editGroup(null, { games: ids }) },
    games.some((o) => o.groups.length) && { label: "タグをすべて外す", icon: "close", action: () => untagGames(ids) },
  ]; };

function ownedMenu(x, y, id) {
  const o = S.owned.find((it) => it.id === id);
  if (!o) return;
  const ids = S.picked.size > 1 && S.picked.has(id) ? [...S.picked] : [id];
  const one = ids.length === 1;
  const title = o.df_name || o.title;
  showCtx(x, y, [
    { head: one ? title : T("{n}件を選択中", { n: ids.length }) },
    one && { label: S.running.has(o.id) ? "ゲームの画面を前に出す" : "起動", icon: S.running.has(o.id) ? "gamepad" : "play", disabled: !o.exe_ok, action: () => launch(id) },
    one && { label: "フォルダを開く", icon: "folder", disabled: !o.exists, action: () => api("open_folder", id, "") },
    one && o.df_id && { label: "Delicious Fruitの作品ページ", icon: "cherry", action: () => openGame(o.df_id, { from: "catalog" }) },
    one && { label: "YouTubeで検索", icon: "youtube", action: () => api("youtube_search", title) },
    one && { label: "スクショのフォルダ", icon: "camera", action: () => api("open_shots", id, "") },
    one && { label: "クリア記録…", icon: "check", action: async () => openRecord(id, await api("owned_detail", id)) },
    one && (o.authors || []).length && { label: "この作者の作品", icon: "user", action: () => openAuthor(o.authors[0]) },
    one && o.exists && !o.opens && !o.flash && { label: "新しいバージョンを入れる…", icon: "download", action: () => openUpdate(id) },
    one && o.exists && o.exe_ok && !o.opens && { label: "セーブデータ", icon: "save", action: () => openSaves(id, title) },
    { sep: true },
    one && { label: "タイトルをコピー", icon: "copy", action: () => copyText(title) },
    one && (o.authors || []).length && { label: "作者をコピー", icon: "user", action: () => copyText(o.authors.join(", ")) },
    { sep: true },
    { label: "タグ", icon: "tag", sub: () => groupTargets(ids) },
    { sep: true },
    { label: "カタログから外す", icon: "close", danger: true, action: () => removeOwned(ids) },
    ids.some((i) => S.owned.find((it) => it.id === i)?.exists) && { label: "ごみ箱に入れる", icon: "trash", danger: true, action: () => recycleOwned(ids) },
  ]);
}

/* Installing a new version: the person downloads it (wiki links are mostly MediaFire, Google Drive,
   MEGA...), then picks the archive or folder here. The tool unpacks it next to the old version (which
   stays), shows the save files it would copy, and only then puts it in place. */
/** Where the new version can be fetched; nothing when the wiki has no link or marks it as dead. */
const updateLink = (u) => (!u.broken_link && /^https?:\/\//i.test(u.url || "") ? u.url : "");
async function openUpdate(id, dropped = null) {
  const o = S.owned.find((it) => it.id === id);
  if (!o) return;
  const name = o.df_name || o.title;
  let token = null;
  const cancel = () => { if (token) api("update_cancel", token).catch(() => {}); token = null; closeModal(); };
  const first = () => {
    openModal(["新しいバージョンを入れる", name], `
      <div style="line-height:1.75">ダウンロードしたファイル（zip・rar・7zなど）か、展開したフォルダを選んでください。
      <ul class="plain-list"><li>新しいバージョンは別のフォルダに入るので、今のバージョンもそのまま残ります。</li>
      <li>セーブデータは新しいバージョンへコピーします。どれをコピーするかは、次の画面で確認できます。</li>
<li>この画面にファイルをドロップしても選べます。</li></ul></div>`,
      `<span></span><div style="display:flex;gap:8px"><button class="btn" id="up-no">キャンセル</button>
       <button class="btn" id="up-dir">${icon("folder")}フォルダを選ぶ</button><button class="btn primary" id="up-file">${icon("file")}圧縮ファイルを選ぶ</button></div>`, "wide");
    $("#up-no").onclick = cancel;
    $("#up-dir").onclick = () => pick(true);
    $("#up-file").onclick = () => pick(false);
    $("#up-file").drop_ = (path) => take(path);
  };
  const pick = async (folder) => {
    const path = await api("choose_update_source", folder);
    if (path) take(path);
  };
  const take = async (path, password = "") => {
    $("#modal-body").innerHTML = `<div class="hint">展開して中身を調べています…</div>`;
    $("#modal-foot").innerHTML = "";
    let plan;
    try { plan = await api("update_prepare", id, path, password); }
    catch (_) { first(); return; }
    if (plan.locked) { const text = await askPassword(baseName(path), !!password); if (text) take(path, text); else first(); return; }
    token = plan.token;
    review(plan);
  };
  const review = (plan) => {
    const why = { written: "遊んだときに更新されたファイル", name: "セーブデータらしい名前" };
    const rows = plan.saves.map((f, i) => `<label class="save-row"><input type="checkbox" data-i="${i}"${f.why === "written" || !f.exists ? " checked" : ""}>
      <span class="nm" data-no-i18n>${esc(f.path)}</span><span class="hint">${why[f.why] || ""}${f.exists ? T("・新しいバージョンの同じ名前のファイルに上書き") : ""}</span><span class="hint sz">${fmtSize(f.size)}</span></label>`).join("");
    openModal(["新しいバージョンを入れる", name], `
      <div class="upd-plan"><div><span class="k">今のバージョン</span><code data-no-i18n>${esc(plan.old)}</code><span class="hint">そのまま残ります</span></div>
        <div><span class="k">新しいバージョン</span><code data-no-i18n>${esc(plan.folder)}</code></div>
        <div><span class="k">起動するexe</span><code data-no-i18n>${esc(plan.exe)}</code></div></div>
      <div class="section-title" style="margin-top:12px">新しいバージョンへコピーするセーブデータ</div>
      ${plan.saves.length ? `<div class="save-list">${rows}</div>
        <div class="hint" style="margin-top:6px">チェックしたファイルをコピーします。わからないときは、そのままで大丈夫です。今のバージョンのフォルダは残るので、あとから自分でコピーすることもできます。</div>`
        : `<div class="hint">今のバージョンのフォルダに、セーブデータらしいファイルは見つかりませんでした。AppDataにセーブするゲームなら、そのまま続きから遊べます。</div>`}`,
      `<span></span><div style="display:flex;gap:8px"><button class="btn" id="up-no">キャンセル</button><button class="btn primary" id="up-go">${icon("download")}入れる</button></div>`, "wide");
    $("#up-no").onclick = cancel;
    $("#up-go").onclick = async () => {
      const chosen = $$(".save-row input:checked").map((el) => plan.saves[Number(el.dataset.i)].path);
      $("#up-go").disabled = true;
      try {
        const r = await api("update_commit", token, chosen);
        token = null; closeModal();
        toast(T("新しいバージョンを入れました（{folder}）\nセーブ {n}件をコピーしました", { folder: r.folder, n: r.copied }), "ok");
        refreshCatalog();
      } catch (_) { token = null; closeModal(); }
    };
  };
  first();
  if (dropped) take(dropped);
}

/** "「name」", or how many games when there are several. */
const whichGames = (games) => (games.length > 1 ? T("{n}件", { n: games.length }) : T("「{name}」", { name: esc(games[0].df_name || games[0].title) }));
const gamesOf = (ids) => ids.map((i) => S.owned.find((o) => o.id === i)).filter(Boolean);
async function removeOwned(ids) {
  const games = gamesOf(ids), what = whichGames(games);
  if (!await confirmModal("カタログから外す", games.some((o) => o.exists)
    ? T("{what}をカタログから外します。起動回数と総プレイ時間は消えます。<br><b>フォルダとセーブデータはディスクに残ります。</b>", { what })
    : T("{what}をカタログから外します。起動回数と総プレイ時間は消えます。", { what }), "外す", true)) return;
  await api("remove_from_catalog", ids);
  S.picked.clear();
  gamesChanged();
}
/** The folder goes to the recycle bin, the game out of the catalog. */
async function recycleOwned(ids) {
  const games = gamesOf(ids), what = whichGames(games);
  if (!await confirmModal("ごみ箱に入れる", T("{what}のフォルダをごみ箱に入れて、カタログからも外します。起動回数と総プレイ時間は消えます。<br><b>フォルダの中のセーブデータも、一緒にごみ箱に入ります。</b>", { what }), "ごみ箱に入れる", true)) return;
  taskCard("recycle", T("ごみ箱に入れています…"));
  try { await api("recycle_games", ids); toast("ごみ箱に入れて、カタログから外しました", "ok"); S.picked.clear(); }
  catch (_) { /* shown by api() */ }
  endTask("recycle");
  gamesChanged();
}
/** Folders came or went: the catalog and the game page on the DF tab show it. */
function gamesChanged() {
  refreshCatalog();
  refreshState();
  if (S.df.games.length) loadDf(S.df.page, true);
  if (S.game) reloadGame();
}

/* From the click until the game's window is there, every play button of the game shows the spinner;
   while the game runs, it brings the game to the front instead of starting it twice. */
function paintPlay() {
  $$("[data-end]").forEach((b) => { b.hidden = !S.running.has(Number(b.dataset.end)); });
  $$("[data-play], [data-launch]").forEach((b) => {
    const id = Number(b.dataset.play || b.dataset.launch), big = !!b.dataset.launch;
    const now = S.launching.has(id) ? "launching" : S.running.has(id) ? "running" : "";
    if (now === (b.now_ || "")) return;
    if (!b.now_) { b.was_ = b.innerHTML; b.tip_ = b.dataset.tip; }
    b.now_ = now;
    b.classList.toggle("launching", now === "launching");
    b.classList.toggle("running", now === "running");
    b.innerHTML = now === "launching" ? spinner() + (big ? T("起動しています…") : "") : now === "running" ? icon("gamepad") + (big ? T("プレイ中") : "") : b.was_;
    if (now === "running") b.dataset.tip = T("ゲームの画面を前に出す"); else if (b.tip_) b.dataset.tip = b.tip_; else delete b.dataset.tip;
  });
}
const gameName = (id) => { const o = S.owned.find((it) => it.id === id); return o ? o.df_name || o.title : T("ゲーム"); };
function launchOver(id) { S.launching.delete(id); endTask(`launch${id}`); paintPlay(); }
/** A game with more than one file to start (an easy version beside it): which one, at the button that was pressed. */
function pickStart(id, starts, restart) {
  const at = launch.at || {}, r = at.btn?.isConnected ? at.btn.getBoundingClientRect() : null;
  const file = (e) => e.split(/[\\/]/).pop(), same = (e) => starts.filter((x) => file(x) === file(e)).length > 1;
  setTimeout(() => showCtx(r ? r.left : at.x ?? innerWidth / 2, r ? r.bottom + 6 : at.y ?? innerHeight / 2,
    [{ head: "起動するファイル" }, ...starts.map((e) => ({ label: same(e) ? e : file(e), raw: true, icon: "play", action: () => launch(id, restart, e) }))],
    { right: r && r.left > innerWidth / 2 ? r.right : null }));  // after this click, which closes menus
}
document.addEventListener("pointerdown", (e) => { launch.at = { btn: e.target.closest?.(".ctx") ? null : e.target.closest?.("button"), x: e.clientX, y: e.clientY }; }, true);
async function launch(id, restart = false, exe = "") {
  if (S.launching.has(id)) return;
  if (S.running.has(id) && !restart) {
    const result = await api("show_game", id);
    if (result.shown) return;
    if (result.running) { askRestart(id); return; }
    S.running.delete(id);  // closed a moment ago: start it
  }
  const starts = S.owned.find((o) => o.id === id)?.starts || [];
  if (!exe && starts.length > 1) { pickStart(id, starts, restart); return; }
  S.launching.add(id);
  paintPlay();
  taskCard(`launch${id}`, T("{name} を起動しています…", { name: gameName(id) }));
  let result;
  try { result = await api("launch", id, restart, exe); }
  catch (_) { launchOver(id); gamesChanged(); return; }  // the message is shown by api(); the folder may be gone
  if (result.cancelled) { launchOver(id); return; }
  if (result.running) { S.running.add(id); launchOver(id); if (!result.shown) askRestart(id); return; }
  if (result.ask) { launchOver(id); askSaveSplit(id, gameName(id), result.ask, () => launch(id, restart, exe)); return; }
  setTimeout(() => { if (S.launching.has(id)) launchOver(id); }, 15000);
}
/** The program is there but has no window: closed badly, or still loading. */
async function askRestart(id) {
  if (await confirmModal("ゲームの画面が見つかりません", T("{name} は起動していますが、画面がありません。まだ読み込み中か、うまく終了できていない可能性があります。<br>起動し直すと、今動いている方は終了します。", { name: T("「{name}」", { name: esc(gameName(id)) }) }), "起動し直す")) launch(id, true);
}
function onLaunched(ev) {
  if (ev.ok) S.running.add(ev.owned_id);
  launchOver(ev.owned_id);
  const name = gameName(ev.owned_id);
  if (ev.ok) toast(T("{name} を起動しました", { name }) + (ev.patched ? `\n${T("パッチ")}${COLON}${ev.patched}` : ""), "ok");
  else toast(T("{name} は起動してすぐに終了しました", { name }), "error");
  refreshCatalog();
}
/** Folders deleted or put back in Explorer meanwhile. */
async function checkFolders() {
  if (!S.owned.length || document.hidden) return;
  const now = await api("folders_state").catch(() => null);
  if (now) { S.running = new Set(Object.keys(now).filter((id) => now[id][2]).map(Number)); paintPlay(); }
  clearTimeout(checkFolders.again);  // a game just closed may need a moment to end
  if (S.running.size) checkFolders.again = setTimeout(() => { if (document.hasFocus()) checkFolders(); }, 3000);
  if (now && S.owned.some((o) => now[o.id] && (now[o.id][0] !== o.exists || now[o.id][1] !== o.exe_ok))) { refreshCatalog(); if (S.game) reloadGame(); }
}
window.addEventListener("focus", checkFolders);

const sameTag = (a, b) => String(a || "").trim().toLowerCase() === String(b || "").trim().toLowerCase();
/** Light up the tag each tab is filtered by. */
/** The tag filter of a list, f = {tags: [...], not_tags: [...]}: a click on a tag asks for it, a right click
    leaves it out, and either click on a tag that is already used takes it back. */
function tagSwitch(f, name, not = false) {
  const free = (list) => (list || []).filter((t) => !sameTag(t, name));
  const used = [...(f.tags || []), ...(f.not_tags || [])].some((t) => sameTag(t, name));
  const next = { ...f, tags: free(f.tags), not_tags: free(f.not_tags) };
  if (!used) next[not ? "not_tags" : "tags"] = [...next[not ? "not_tags" : "tags"], name];
  return next;
}
/** The two boxes of a filter panel (with, without) and the chosen tags under them. */
function tagPick(id, get, set) {
  const known = (text) => {
    const names = [...new Set([...(S.tagNames?.values() || []), ...S.owned.flatMap((o) => o.tags || []).map((t) => S.tagNames?.get(String(t).toLowerCase()) || String(t))])];
    return names.find((t) => sameTag(t, text));
  };
  for (const [box, not] of [[$(`#${id}-tag`), false], [$(`#${id}-nottag`), true]]) {
    const add = (name) => {
      const f = get(), key = not ? "not_tags" : "tags";
      box.value = "";
      if ((f[key] || []).some((t) => sameTag(t, name))) return;
      const free = { ...f, tags: (f.tags || []).filter((t) => !sameTag(t, name)), not_tags: (f.not_tags || []).filter((t) => !sameTag(t, name)) };
      set(tagSwitch(free, name, not));
    };
    // a choice from the list of names comes without an input type (or as a replacement)
    box.addEventListener("input", (e) => { if (!e.inputType || e.inputType === "insertReplacementText") { const t = known(box.value); if (t) add(t); } });
    box.addEventListener("keydown", (e) => {
      if (e.key !== "Enter" || !box.value.trim()) return;
      const t = known(box.value);
      t ? add(t) : toast(T("「{name}」というタグはありません", { name: box.value.trim() }), "error");
    });
    box.addEventListener("change", () => { const t = known(box.value); if (t) add(t); });
  }
}
function paintPicked(id, f, set) {
  const row = $(`#${id}-tags`), key = JSON.stringify([f.tags, f.not_tags]);
  if (row.dataset.key === key) return;
  const chip = (not) => (t) => `<button class="tag ${not ? "not" : "on"}" data-t="${esc(t)}" data-tip="クリックで外す">${esc(t)}${icon("x")}</button>`;
  const on = (f.tags || []).length + (f.not_tags || []).length > 0;
  row.dataset.key = key;
  if (on) row.innerHTML = [...(f.tags || []).map(chip(false)), ...(f.not_tags || []).map(chip(true))].join("");
  reveal(row, on);
  $$("[data-t]", row).forEach((b) => b.onclick = () => set(tagSwitch(f, b.dataset.t)));
}
/** The year a game came out, and the month when only that one is wanted. */
function paintWhen(id, f, years) {
  const y = $(`#${id}-year`), m = $(`#${id}-month`);
  const list = [...new Set([...years, Number(f.year)])].filter(Boolean).sort((a, b) => b - a), key = list.join();
  if (y.dataset.key !== key) {
    y.dataset.key = key;
    y.innerHTML = `${CHOSEN}<option value="">いつでも</option>${list.map((n) => `<option value="${n}">${T("{y}年", { y: n })}</option>`).join("")}`;
    m.innerHTML = `${CHOSEN}<option value="">月</option>${Array.from({ length: 12 }, (_, i) => `<option value="${i + 1}">${T("{m}月", { m: i + 1 })}</option>`).join("")}`;
  }
  y.value = f.year || ""; m.value = f.year ? f.month || "" : "";
  m.disabled = !f.year;
}
function whenPick(id, get, set) {
  $(`#${id}-year`).onchange = (e) => set({ ...get(), year: e.target.value, month: e.target.value ? get().month || "" : "" });
  $(`#${id}-month`).onchange = (e) => set({ ...get(), month: e.target.value });
}
const setCatalogTags = (f) => { prefs.catalogRange = f; savePrefs(); paintCatalogFilters(); renderCatalog(); };
const setDfTags = (f) => { prefs.dfFilters = f; savePrefs(); paintFilterState(); loadDf(0); };
function paintTags() {
  const paint = (el, name, f, tip) => {
    const on = (f.tags || []).some((t) => sameTag(t, name)), not = (f.not_tags || []).some((t) => sameTag(t, name));
    el.classList.toggle("on", on); el.classList.toggle("not", not);
    el.dataset.tip = on || not ? "もう一度クリックで絞り込みを解除" : tip;
  };
  paintWhen("cf", prefs.catalogRange, S.owned.map((o) => Number(String(o.release || "").slice(0, 4))));
  paintWhen("df", prefs.dfFilters, S.years || []);
  paintPicked("cf", prefs.catalogRange, setCatalogTags);
  paintPicked("df", prefs.dfFilters, setDfTags);
  $$("[data-ctag]").forEach((el) => paint(el, el.dataset.ctag, prefs.catalogRange, "クリックでカタログを絞り込む・右クリックで除外"));
  $$("[data-tag]").forEach((el) => paint(el, el.dataset.tag, prefs.dfFilters, "クリックで絞り込む・右クリックで除外"));
}

/** Turn a picture box into a slide show: every 5 s the next picture fades in, dots jump to one,
    and it waits while the pointer is on it. load(item) gives a picture's address (null: it is one). */
function startSlides(hero, items, load, open) {
  if (!hero || !items.length) return;
  hero.style.cursor = "zoom-in";
  let at = 0, hold = false;
  hero.onclick = (e) => { if (!e.target.closest(".dots")) open(at); };
  if (items.length < 2 && !load) return;
  if (items.length > 1) hero.insertAdjacentHTML("beforeend", `<div class="dots">${items.map((_, i) => `<button${i ? "" : ` class="on"`} data-i="${i}" aria-label="${i + 1}"></button>`).join("")}</div>`);
  const show = async (i) => {
    const want = at = (i + items.length) % items.length;
    const url = load ? await load(items[want]).catch(() => "") : items[want];
    if (!url || !hero.isConnected || at !== want) return;
    const img = new Image();
    img.className = "slide"; img.alt = "";
    img.onload = () => {
      if (!hero.isConnected || at !== want) return;
      const old = $$("img", hero);
      hero.classList.remove("none");
      if (old.length) old[old.length - 1].after(img); else hero.prepend(img);
      void img.offsetWidth; img.classList.add("loaded");
      setTimeout(() => old.forEach((o) => o.remove()), 700);
      $$(".dots button", hero).forEach((b, n) => b.classList.toggle("on", n === want));
    };
    img.src = url;
  };
  $$(".dots button", hero).forEach((b) => b.onclick = () => show(Number(b.dataset.i)));
  if (load) show(0);  // the list's small picture is replaced by a sharp one
  if (items.length < 2) return;
  hero.onmouseenter = () => { hold = true; };
  hero.onmouseleave = () => { hold = false; };
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const timer = setInterval(() => {
    if (!hero.isConnected) { clearInterval(timer); return; }
    if (!hold && !document.hidden && document.hasFocus() && hero.offsetParent && $("#modal").hidden && $("#lightbox").hidden) show(at + 1);
  }, 5000);
}

async function showOwnedDetail(id, animate = true) {
  await flushMemo();
  S.selected = id;
  $$("#catalog-list .drow").forEach((el) => el.classList.toggle("sel", Number(el.dataset.id) === id));
  const d = await api("owned_detail", id);
  if (!d || S.selected !== id) return;
  const box = $("#catalog-detail");
  const scroll = box.scrollTop;
  box.classList.toggle("fresh", animate);
  const df = d.df;
  const title = df ? df.name : d.title;
  const authors = df ? df.authors.join(", ") : "";
  const key = S.state?.hotkey?.key || "F11";
  const pic = catThumb(d), stock = !pic;
  const patchKind = d.patched ? d.patched.split(":")[0] : "";
  const patchText = d.patched ? `<span data-tip="${esc(d.patched)}">${{ ok: "パッチ済み", skip: "パッチ不要", fail: "パッチ失敗" }[patchKind] || "パッチ済み"}</span>`
    : S.state?.settings.patch_before_launch ? "初回起動時にパッチを当てます" : "パッチなし";
  const sc = scoresOf(S.owned.find((o) => o.id === id) || { rating: df?.rating, difficulty: df?.difficulty });
  const rec = d.record || {};
  // the picture walks through the own screenshots, or the work's pictures while there are none
  const own = [...d.shots].sort((a, b) => b.thumb - a.thumb).slice(0, 12).map((x) => x.name);
  const slides = own.length ? own : !ownOnly() && df?.shots?.length ? df.shots : [];
  const facts = df ? [heart(sc.r) + star(sc.d), factSpans(fmtDate(df.release)),
    df.size ? `<span>${fmtSize(df.size)}</span>` : "", df.engine ? `<span data-no-i18n>${esc(df.engine)}</span>` : ""].filter(Boolean).join("") : heart(sc.r) + star(sc.d);
  // the note being typed survives a redraw (a game ending, the catalog reloading)
  const typing = !animate && document.activeElement?.id === "d-memo" && document.activeElement.dataset.id === String(id)
    ? { text: document.activeElement.value, at: document.activeElement.selectionStart } : null;
  box.innerHTML = `
    ${!d.exists ? `<div class="upd-box gone">
      <div class="upd-head"><b class="upd-title">${icon("folder")}ゲームのフォルダがありません</b></div>
      <div class="upd-note">削除したか、移動した可能性があります。元の場所に戻すと、そのまま遊べます。</div>
      <div class="upd-btns">${df ? `<button class="btn" id="g-dl" data-dl="${df.id}">${icon("download")}もう一度ダウンロード</button>` : ""}
        <button class="btn" id="g-remove">${icon("close")}カタログから外す</button></div></div>` : d.update ? `<div class="upd-box">
      <div class="upd-head"><b class="upd-title">${icon("refresh")}ゲームの更新があります</b>
        <span class="upd-ver" data-no-i18n>${d.update.new ? `${d.update.old ? `${esc(d.update.old)} → ` : "Ver "}${esc(d.update.new)}` : esc(fmtDate(d.update.note_date || d.update.updated_at))}</span></div>
      ${d.update.note ? `<div class="upd-note selectable" data-no-i18n>${esc(d.update.note)}</div>`
        : `<div class="upd-note">更新内容は書かれていません。ダウンロード先や説明文だけが変わった可能性もあります。</div>`}
      <div class="upd-btns"><button class="btn" id="u-dl">${icon("external")}${esc(toSite("ダウンロードしに行く", updateLink(d.update) || d.update.page))}</button>
        <button class="btn" id="u-install">${icon("download")}ダウンロードしたファイルを入れる</button></div>
      <button class="upd-hide" id="u-hide">このお知らせを非表示</button></div>` : ""}
    <div class="d-top">
      <div class="detail-hero${stock ? " none" : ""}">${stock ? "" : `<img src="${esc(pic)}" onload="this.classList.add('loaded')" alt="">`}
        ${!own.length && ownOnly() ? `<div class="hero-note">${icon("camera")}<span>ゲーム中に <kbd>${esc(key)}</kbd> でタイトル画面を撮るとサムネイルになります</span></div>` : ""}</div>
      <div class="d-head">
        <div>
          <h2><span class="copyable selectable" data-copy="${esc(title)}" data-tip="クリックでコピー">${esc(title)}</span></h2>
          <div class="authors">${df && df.authors.length ? authorsHtml(df.authors) : esc((!df && d.author) || "Unknown")}</div>
        </div>
        ${facts ? `<div class="d-facts">${facts}</div>` : ""}
        ${df ? `<div class="d-tags" id="d-tags"></div>` : ""}
        <div class="stats">
          <div class="stat"><div class="v">${d.launches || 0}</div><div class="k">起動回数</div></div>
          <div class="stat" id="d-time" data-tip="${esc(d.clock_total != null ? openTimeTip(d) : "ゲーム内のタイムを読み取れないため、起動していた時間です")}"><div class="v">${fmtDuration(d.play_seconds)}</div><div class="k">${d.clock_total != null ? "タイム" : "総プレイ時間"}</div></div>
          <div class="stat" id="d-deaths"${d.deaths_total != null ? ` data-tip="${esc(T("総デス　{n}", { n: num(d.deaths_total) }))}"` : ""}><div class="v">${(d.deaths ?? d.deaths_total) != null ? num(d.deaths ?? d.deaths_total) : "—"}</div><div class="k">デス</div></div>
          <div class="stat"><div class="v">${d.last_played ? fmtDate(d.last_played) : "—"}</div><div class="k">最終プレイ</div></div>
        </div>
        ${d.exists ? `<button class="btn play big wide" id="d-play" data-launch="${id}"${d.exe_ok ? "" : " disabled"}>${icon("play")}プレイ</button>${d.opens ? `<button class="btn small" id="d-end" data-end="${id}" hidden>計測を終える</button>` : ""}` : ""}
      </div>
    </div>
    <div class="detail-inner">
      <div class="tiles">
        <button class="tile" id="d-folder"${d.exists ? "" : " disabled"}>${icon("folder")}フォルダ</button>
        <button class="tile" id="d-yt">${ytIcon()}YouTube</button>
        ${df ? `<button class="tile" id="d-df" data-tip="Delicious Fruitの作品ページ（Ctrl+クリックでブラウザで開く）">${icon("cherry")}デリフル</button><button class="tile rv${rated(df.id)}" id="d-rate" data-rate="${df.id}">${REVIEW}</button>` : `<button class="tile rv${sc.r != null || sc.d != null ? " on" : ""}" id="d-score">${REVIEW}</button>`}
        ${d.logged_in && df ? ["clear", "favorite", "bookmark"].map((k) => `<button class="tile ${k}${d.marks.includes(k) ? " on" : ""}" data-mark="${k}">${icon(MARK_ICON[k])}${MARK_LABEL[k]}</button>`).join("") : ""}
        <button class="tile" id="d-shots" data-tip="撮影キー：${esc(key)}">${icon("camera")}スクショ</button>
      </div>
      <div class="d-cols">
      <div class="d-col">
        <div class="section"><div class="section-title">クリア記録</div>
          ${rec.cleared_at ? `<div class="rec-box">${rec.shot && d.shots.some((x) => x.name === rec.shot) ? `<div class="my-shot rec-shot" data-shot="${esc(rec.shot)}"></div>` : ""}
              <div class="rec-main"><b>${icon("check")}${fmtDate(rec.cleared_at)}</b><span>${[rec.deaths != null ? T("{n}デス", { n: num(rec.deaths) }) : "", esc(rec.time || "")].filter(Boolean).join(LANG === "ja" ? " ・ " : DOT)}</span></div>
              <div class="rec-btns">${rec.video ? `<button class="btn small" id="rec-video">${icon("external")}動画</button>` : ""}<button class="btn small ghost" id="rec-edit">${icon("edit")}編集</button></div></div>`
            : `<button class="btn small" id="rec-edit">${icon("check")}クリア記録を付ける</button>`}</div>
        <div class="section memo-section"><div class="section-title">メモ<span class="grow"></span><span id="d-memo-state"></span></div>
          <textarea id="d-memo" data-id="${id}" placeholder="例：「Medium」「100%」（自動で保存されます）">${esc(rec.memo || "")}</textarea></div>
        ${df && d.author_games?.length ? `<div class="section"><div class="section-title">同じ作者の作品<span class="grow"></span><button class="link-btn" id="d-author">${T("すべて見る（{n}）", { n: d.author_count + 1 })}</button></div>
          <div class="mates">${d.author_games.map((g) => `<button class="mate${stateCls(g.marks)}" data-game="${g.id}" data-tip="${esc(g.name)}${g.owned ? inBrackets(T("所持")) : ""}">${thumbHtml(dfThumb(g))}<span class="mt"><b class="nm">${esc(g.name)}</b><span class="ms">${heart(g.rating)}${star(g.difficulty)}</span></span></button>`).join("")}</div></div>` : ""}
        <div class="section"><div class="section-title">${df ? "Delicious Fruitの作品" : "作品名と作者"}</div><div id="d-link"></div></div>
      </div>
      <div class="d-col">
        <div class="section"><div class="section-title">スクリーンショット<span class="grow"></span>${d.shots.length > SHOTS_SHOWN ? `<button class="link-btn" id="d-all-shots">${T("すべて見る（{n}枚）", { n: d.shots.length })}</button>` : d.shots.length ? `<span>${T("{n}枚", { n: d.shots.length })}</span>` : ""}<button class="btn small" id="d-shot-add">${icon("plus")}画像を取り込む</button></div>
          ${d.shots.length ? `<div class="my-shots own-shots">${d.shots.slice(0, SHOTS_SHOWN).map(shotTile).join("")}</div>`
            : `<div class="hint">${T("ゲーム中に{key}を押すと、ここに並びます。", { key: `<kbd>${esc(key)}</kbd>` })}</div>`}</div>
        ${d.readmes.length ? `<div class="section"><div class="section-title">テキスト<span class="grow"></span>${d.readmes.length > 4 ? `<span>${T("{n}件", { n: d.readmes.length })}</span>` : ""}</div>
          <div class="text-list">${d.readmes.map((r) => `<div class="file-link" data-rel="${esc(r)}" data-tip="${esc(r)}">${icon("file")}<span class="nm">${esc(r.split(/[\\/]/).pop())}</span></div>`).join("")}</div></div>` : ""}
        <div class="section"><div class="section-title">タグ</div>
          <div class="own-tags">${tagsOf(d).filter((g) => !g.pack).map((g) => `<span class="fold-tag${S.newTag === `${id} ${g.id}` ? " new" : ""}" style="--c:${esc(g.color)}"><span data-no-i18n>${esc(g.name)}</span><button data-untag="${g.id}" data-tip="外す">${icon("x")}</button></span>`).join("")}
            <button class="btn small" id="d-group">${icon("plus")}タグを付ける</button></div></div>
        ${tagsOf(d).some((g) => g.pack) ? `<div class="section"><div class="section-title">入っているパック</div>
          <div class="own-tags">${tagsOf(d).filter((g) => g.pack).map((g) => `<button class="btn small in-pack" data-pack="${esc(g.id.slice(3))}" style="--c:${esc(g.color)}">${icon(isAuthor(g.id.slice(3)) ? "user" : "pack")}<span data-no-i18n>${esc(g.name)}</span></button>`).join("")}</div></div>` : ""}
        ${d.exists ? `<div class="section"><div class="section-title">起動するファイル</div>
          ${d.exes.length ? `<div class="exe-list">${(d.starts.length ? d.starts : [""]).map((s, i) => `<div class="exe-pick"><select data-start="${esc(s)}">${CHOSEN}${(s && !d.exes.includes(s) ? [s, ...d.exes] : d.exes).filter((e) => e === s || !d.starts.includes(e)).map((e) => `<option${e === s ? " selected" : ""}>${esc(e)}</option>`).join("")}</select>
            ${d.starts.length > 1 ? `<button class="icon-btn small" data-unstart="${esc(s)}" data-tip="外す">${icon("x")}</button>` : ""}${i === Math.max(d.starts.length, 1) - 1 && d.starts.length && d.exes.some((e) => !d.starts.includes(e)) ? `<button class="icon-btn small framed" id="d-start-add" data-tip="起動するファイルを追加">${icon("plus")}</button>` : ""}</div>`).join("")}</div>` : `<div class="hint">遊べるファイルが見つかりません</div>`}
          ${d.url ? `<div class="path selectable" data-no-i18n>${esc(d.url)}</div>` : ""}
          ${d.opens ? `<div class="hint" style="margin-top:6px">いつものアプリで開きます。総プレイ時間は、ゲームの画面が前に出ている間だけ数えます。</div>` : d.flash ? `<div class="hint" style="margin-top:6px">${d.flash === "ruffle" ? "Ruffle（Flashの再生ソフト）で起動します" : "同じフォルダのFlash Playerで起動します"}</div>` : `<div class="exe-row"><span class="hint">${patchText}</span><button class="btn small" id="d-update" data-tip="ダウンロードした新しいバージョンを、セーブデータを引き継いで入れます">${icon("download")}新しいバージョンを入れる…</button></div>`}</div>` : ""}
        <div class="section"><div class="section-title">場所<span class="grow"></span><span>${[d.disk ? fmtSize(d.disk) : "", `${T("追加日")} ${fmtDate(d.added_at)}`].filter(Boolean).join(LANG === "ja" ? " ・ " : DOT)}</span></div><div class="path">${esc(d.folder)}</div></div>
        <div class="row danger-row">
          ${d.exists !== false && d.exe && !d.opens ? `<button class="btn small" id="d-saves">${icon("save")}セーブデータ</button>` : ""}
          <button class="btn small quiet" id="d-reset"${d.launches || d.play_seconds ? "" : " disabled"}>${icon("refresh")}プレイ記録をリセット</button>
          ${d.exists ? `<button class="btn small quiet" id="d-remove">${icon("close")}カタログから外す</button>
          <button class="btn small quiet" id="d-recycle">${icon("trash")}ごみ箱に入れる</button>` : ""}</div>
      </div>
      </div>
    </div>`;
  if (!animate) box.scrollTop = !d.exists && box.dataset.gone !== String(id) ? 0 : scroll;  // the notice must be seen when it comes up
  box.dataset.gone = d.exists ? "" : id;
  bindMemo(id, typing);
  bindAuthors(box);
  $("#rec-edit").onclick = () => openRecord(id, d);
  $("#rec-video")?.addEventListener("click", () => api("open_url", rec.video));
  $("#d-update")?.addEventListener("click", () => openUpdate(id));
  $("#d-author")?.addEventListener("click", () => openAuthor(df.authors[0]));
  $$("[data-game]", box).forEach((el) => el.onclick = () => openGame(Number(el.dataset.game), { from: "catalog" }));
  const drawTags = (tags) => {
    const list = $("#d-tags");
    if (!list || S.selected !== id) return;
    list.innerHTML = tags.map((t) => `<button class="tag" data-ctag="${esc(t.name)}">${esc(t.name)}${t.count ? `<span class="n">${t.count}</span>` : ""}</button>`).join("");
    $$("[data-ctag]", list).forEach((el) => {
      const use = (not) => setCatalogTags(tagSwitch(prefs.catalogRange, el.dataset.ctag, not));
      el.onclick = () => use(false);
      el.oncontextmenu = (e) => { e.preventDefault(); use(true); };
    });
    paintTags();
  };
  if (df) {
    drawTags(df.tags);
    if (!d.tags_counted) api("owned_tags", id).then((tags) => { if (tags.length) { const o = S.owned.find((x) => x.id === id); if (o) o.tags = [...new Set([...(o.tags || []), ...tags.map((t) => t.name)])]; drawTags(tags); } }).catch(() => {});
  }
  tone(box, pic);
  if (animate) arrive(box);
  startSlides($(".detail-hero", box), slides, own.length ? (name) => api("shot_preview", id, name, false, 960) : null,
    (i) => (own.length ? openOwnShot(id, slides[i], $(".detail-hero", box)) : openLightbox(slides[i], webImageActions(slides[i], title), $(".detail-hero", box))));
  $("#d-all-shots")?.addEventListener("click", () => openAllShots(id, d.shots));
  $("#d-shot-add").onclick = async () => {
    const paths = await api("choose_shots");
    if (!paths.length) return;
    const r = await api("import_shots", id, paths);
    if (r.added) toast(T("{n}枚を取り込みました", { n: r.added }), "ok");
    if (r.failed.length) toast(T("読み込めなかった画像：{names}", { names: r.failed.join(COMMA) }), "error");
    refreshCatalog();
  };
  $("#d-play")?.addEventListener("click", () => launch(id));
  $("#d-score")?.addEventListener("click", () => openOwnScore(id, title));
  $("#d-end")?.addEventListener("click", () => api("stop_opened", id));
  paintPlay();
  $("#g-dl")?.addEventListener("click", () => openDownload(df.id));
  $("#g-remove")?.addEventListener("click", () => removeOwned([id]));
  paintDownload();
  $("#d-folder").onclick = () => api("open_folder", id, "");
  if (df) { $("#d-df").onclick = (e) => (e.ctrlKey ? api("open_url", `https://delicious-fruit.com/game/${df.id}`) : openGame(df.id, { from: "catalog" })); $("#d-rate").onclick = () => openReview(df.id, df.name); }
  $("#d-yt").onclick = () => api("youtube_search", title);
  $("#d-shots").onclick = () => api("open_shots", id, "");
  $$("[data-start]", box).forEach((el) => el.onchange = async () => { await api("set_exe", id, el.value, el.dataset.start); refreshCatalog(); });
  $$("[data-unstart]", box).forEach((el) => el.onclick = async () => { await api("remove_exe", id, el.dataset.unstart); refreshCatalog(); });
  if ($("#d-start-add")) menuButton($("#d-start-add"), () => d.exes.filter((e) => !d.starts.includes(e)).map((e) => ({ label: e, raw: true, icon: "plus", action: async () => { await api("add_exe", id, e); refreshCatalog(); } })));
  menuButton($("#d-group"), () => groupTargets([id]));
  $$("[data-pack]", box).forEach((b) => b.onclick = () => openPack(b.dataset.pack));
  S.newTag = "";
  $$("[data-untag]", box).forEach((b) => b.onclick = () => tagGames([id], Number(b.dataset.untag), false));
  fitHead();
  $$(".file-link", box).forEach((el) => el.onclick = () => openReadme(id, el.dataset.rel));
  $$("[data-copy]", box).forEach((el) => el.onclick = () => copyText(el.dataset.copy));
  bindMarkTiles(box, df?.id, () => refreshCatalog());
  bindShots(box, id);
  renderLink(id, df, d);
  if (d.update && d.exists) {
    const openLink = async (url) => { if (await confirmModal("ブラウザで開く", `次のページをブラウザで開きます。<br><code class="url-confirm">${esc(url)}</code>`, "開く")) api("open_url", url); };
    $("#u-dl").onclick = () => openLink(updateLink(d.update) || d.update.page);
    $("#u-install").onclick = () => openUpdate(id);
    $("#u-hide").onclick = async () => {
      if (!await confirmModal("お知らせを非表示", "この更新のお知らせを非表示にします。<br>次に更新があったときは、またお知らせします。", "非表示にする")) return;
      await api("wiki_dismiss", id); refreshCatalog(); refreshState();
    };
  }
  $("#d-remove")?.addEventListener("click", () => removeOwned([id]));
  $("#d-recycle")?.addEventListener("click", () => recycleOwned([id]));
  $("#d-saves")?.addEventListener("click", () => openSaves(id, title));
  $("#d-reset").onclick = async () => {
    const ok = await confirmModal("プレイ記録をリセット", T("「{title}」の<b>起動回数 {n}回</b>と<b>総プレイ時間 {t}</b>を0に戻し、統計の日ごとの記録も消します。<br>元には戻せません（最終プレイ日・スクショ・セーブデータはそのままです）。", { title: esc(title), n: d.launches || 0, t: fmtDuration(d.play_seconds) }), "リセットする", true);
    if (!ok) return;
    await api("reset_play_record", id);
    toast("プレイ記録をリセットしました", "ok");
    refreshCatalog();
  };
}

/** The start button ends where the picture beside it ends. What stands above gives way: rows of tags first, then the space between. */
function fitHead() {
  const top = $("#catalog-detail .d-top"), head = top && $(".d-head", top), pic = top && $(".detail-hero", top), tags = top && $(".d-tags", top);
  if (!head || !head.offsetParent) return;
  // not wide enough for all of it beside the picture: the four numbers go under both
  const stats = $(".stats", top), under = top.offsetWidth <= 760;
  if (under !== (stats.parentNode === top)) under ? top.append(stats) : $(".d-tags, .d-facts", head) ? [...$$(".d-tags, .d-facts", head)].at(-1).after(stats) : head.firstElementChild.after(stats);
  top.style.gridTemplateColumns = "";
  if (head.offsetLeft === pic.offsetLeft) { head.removeAttribute("style"); head.classList.remove("tight"); return; }  // narrow: one under the other
  head.style.minHeight = "";
  // then a lower button, and last a larger picture
  for (const [gap, rows, button, wide] of [[10, 3, 46, 46], [10, 2, 46, 46], [8, 2, 46, 46], [8, 1, 46, 46], [6, 1, 42, 46], [5, 1, 38, 46], [3, 1, 34, 46], [5, 1, 38, 49], [5, 1, 38, 52], [5, 1, 38, 55]]) {
    head.classList.toggle("tight", button < 46); head.style.gap = `${gap}px`; head.style.setProperty("--gap", `${gap}px`); head.style.setProperty("--play", `${button}px`);
    top.style.gridTemplateColumns = wide > 46 ? `${wide}% minmax(0, 1fr)` : "";
    if (tags) tags.style.height = `${rows * 29 - 5}px`;
    if (head.offsetHeight <= pic.offsetHeight) break;
  }
  if (head.offsetHeight > pic.offsetHeight) top.style.gridTemplateColumns = "";  // a title of many lines
  head.style.minHeight = `${pic.offsetHeight}px`;
}
/** Author names: a click copies the name, the button beside it opens the author's page. */
const authorsHtml = (names) => names.map((a) => `<span class="author"><span class="copyable" data-copy="${esc(a)}" data-tip="クリックでコピー">${esc(a)}</span><button class="author-btn" data-author="${esc(a)}" data-tip="この作者の作品を見る">${icon("user")}</button></span>`).join("");
const bindAuthors = (root) => $$("[data-author]", root).forEach((b) => b.onclick = (e) => { e.stopPropagation(); openAuthor(b.dataset.author); });

// The note under a game: saved half a second after the last key, and before anything replaces the box.
let memoSave = null;
async function flushMemo() { const run = memoSave; memoSave = null; if (run) await run(); }
function bindMemo(id, typing) {
  const el = $("#d-memo"), state = $("#d-memo-state");
  let timer = 0;
  const save = async () => {
    clearTimeout(timer);
    try { await api("save_record", id, { memo: el.value }); if (el.isConnected) state.textContent = "保存しました"; } catch (_) { state.textContent = ""; }
  };
  el.oninput = () => {
    state.textContent = "";
    memoSave = save;
    clearTimeout(timer);
    timer = setTimeout(flushMemo, 500);
  };
  el.onblur = flushMemo;
  if (typing) { el.value = typing.text; el.focus(); el.setSelectionRange(typing.at, typing.at); }
}

function openRecord(id, d) {
  const r = d.record || {}, title = d.df ? d.df.name : d.title;
  const now = new Date(), today = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
  const isNew = !r.cleared_at;
  const askDf = d.logged_in && d.df && !d.marks.includes("clear");
  let shot = r.shot || "";
  openModal(["クリア記録", title], `
    <div class="rec-form">
      <label><span>クリア日</span><input type="date" id="rc-date" max="9999-12-31" value="${esc(r.cleared_at || today)}"></label>
      <label><span>デス</span><input type="number" id="rc-deaths" min="0" step="1" value="${(isNew ? d.deaths : r.deaths) ?? ""}"></label>
      <label><span>タイム</span><input type="text" id="rc-time" placeholder="1:23:45" value="${esc((isNew ? d.game_time : r.time) || "")}"></label>
      <label class="full"><span>動画のURL</span><input type="text" id="rc-video" placeholder="https://" value="${esc(r.video || "")}"></label>
    </div>
    ${isNew && (d.deaths != null || d.game_time) ? `<div class="hint">デスとタイムは、最後に遊んだセーブデータから読み取った値です。違っていたら直してください。</div>` : ""}
    <div class="section-title" style="margin-top:14px">クリア画面</div>
    ${d.shots.length ? `<div class="my-shots rec-shots">${d.shots.slice(0, 24).map((x) => `<div class="my-shot${x.name === shot ? " picked" : ""}" data-shot="${esc(x.name)}"></div>`).join("")}</div>`
      : `<div class="hint">ゲーム中に撮影したスクリーンショットがあると、ここで選べます。</div>`}
    ${askDf ? `<label class="rec-df"><input type="checkbox" id="rc-df" checked>Delicious Fruitでもクリア済みにする</label>` : ""}`,
    `${isNew ? "<span></span>" : `<button class="btn danger small" id="rc-del">${icon("trash")}記録を消す</button>`}
     <div style="display:flex;gap:8px"><button class="btn" id="rc-no">キャンセル</button><button class="btn primary" id="rc-ok">保存</button></div>`, "wide");
  const body = $("#modal-body");
  $$(".rec-shots .my-shot", body).forEach(async (el) => {
    el.onclick = () => { shot = shot === el.dataset.shot ? "" : el.dataset.shot; $$(".rec-shots .my-shot", body).forEach((x) => x.classList.toggle("picked", x.dataset.shot === shot)); };
    const uri = await api("shot_preview", id, el.dataset.shot, false);
    if (uri) el.style.backgroundImage = `url('${uri}')`;
  });
  $("#rc-no").onclick = closeModal;
  $("#rc-del")?.addEventListener("click", async () => {
    if (!await confirmModal("クリア記録を消す", "このゲームのクリア記録を消します。メモとスクリーンショット、Delicious Fruitのクリア済みはそのまま残ります。", "消す", true)) return;
    await api("save_record", id, { cleared_at: "", deaths: null, time: "", video: "", shot: "" });
    toast("クリア記録を消しました", "ok"); refreshCatalog();
  });
  $("#rc-ok").onclick = async () => {
    const date = $("#rc-date").value;
    if (!date) { toast("クリア日を入力してください", "error"); return; }
    try {
      await api("save_record", id, { cleared_at: date, deaths: $("#rc-deaths").value, time: $("#rc-time").value, video: $("#rc-video").value, shot });
    } catch (_) { return; }
    const mark = $("#rc-df")?.checked;
    closeModal();
    toast("クリア記録を保存しました", "ok");
    if (mark) await api("df_mark", d.df.id, "clear", true).then((r) => { if (r.queued) markToast("clear", true, true); }, () => {});
    refreshCatalog();
  };
}

/* Every work of an author, with what is owned and cleared. Names the person says are the same
   author are shown together. */
const AUTHOR_SORTS = [["date", "リリース日"], ["rating", "評価"], ["difficulty", "難易度"], ["name", "名前"]];
function authorSorted(games) {
  const val = { date: (g) => g.release || null, rating: (g) => g.rating, difficulty: (g) => g.difficulty, name: (g) => g.name.toLowerCase() }[prefs.authorSort];
  const sign = prefs.authorDir === "asc" ? 1 : -1;
  // games without a score always come last
  return [...games].sort((a, b) => { const x = val(a), y = val(b); return (x == null) - (y == null) || (x < y ? -1 : x > y ? 1 : 0) * sign || b.id - a.id; });
}
/** The work an author is known for: well rated by many. A few votes are pulled towards the middle, so
    one enthusiastic review does not win, and a joke game never drags the author down. */
function bestWork(games, names) {
  const score = (g) => (g.rating * g.rating_count + 5.3 * 8) / (g.rating_count + 8);
  const own = new Set(names.map((n) => n.toLowerCase())), solo = (g) => g.authors.every((a) => own.has(a.toLowerCase()));
  // a work made alone comes before one made together
  return games.filter((g) => g.rating != null && g.rating_count > 0).sort((a, b) => solo(b) - solo(a) || score(b) - score(a))[0] || null;
}
async function openAuthor(name) {
  const p = await api("author_page", name);
  if (!AUTHOR_SORTS.some(([k]) => k === prefs.authorSort)) prefs.authorSort = "date";
  const games = p.games, cleared = games.filter((g) => g.marks.includes("clear")).length, owned = games.filter((g) => g.owned).length;
  const best = bestWork(games, p.names);
  openModal(name, `
    <div class="au-top">
      ${best ? `<button class="au-best" data-game="${best.id}" data-tip="評価の高さとレビューの多さで選んでいます">${thumbHtml(dfThumb(best))}<span class="mt"><small>代表作</small><b class="nm">${esc(best.name)}</b>
        <span class="ms">${heart(best.rating)}${star(best.difficulty)}${factSpans(fmtDate(best.release))}</span></span></button>` : ""}
      <div class="au-side"><div class="stats">
        <div class="stat"><div class="v">${games.length}</div><div class="k">作品数</div></div>
        <div class="stat"><div class="v">${owned}<small> / ${games.length}</small></div><div class="k">所持</div></div>
        <div class="stat${games.length && cleared === games.length ? " all-clear" : ""}"><div class="v">${cleared}<small> / ${games.length}</small></div><div class="k">クリア</div></div></div>
        <div class="au-names">${p.names.length > 1 ? `<span class="hint">名義</span>${p.names.map((n) => `<span class="tag">${esc(n)}${n !== name ? `<button class="au-x" data-split="${esc(n)}" data-tip="別の作者に戻す">${icon("x")}</button>` : ""}</span>`).join("")}` : ""}
          <button class="btn small ghost" id="au-add">${icon("plus")}別名義をまとめる</button></div></div></div>
    <div id="au-search" hidden><input type="search" id="au-q" placeholder="同じ作者の別の名前"><div id="au-res"></div></div>
    <div class="au-bar"><b>作品一覧</b><label class="pk-show" data-tip="パックと同じように、カタログの左側に表示します"><span>カタログに表示</span><input type="checkbox" class="switch" id="au-show"${p.shown ? " checked" : ""}></label>${packButton([p.get], `id="au-all"`, "全作品をダウンロード")}<div class="sorter"><select id="au-sort">${AUTHOR_SORTS.map(([k, a]) => `<option value="${k}">${a}</option>`).join("")}</select><button class="icon-btn dir-btn" id="au-dir"></button></div></div>
    <div class="rows tiles au-list" id="au-list"></div>`,
    `<div style="display:flex;gap:8px"><button class="btn" id="au-follow"></button><button class="btn ghost" id="au-copy">${icon("copy")}名前をコピー</button></div><button class="btn" id="au-close">閉じる</button>`, "author-box");
  const body = $("#modal-body");
  $("#au-close").onclick = closeModal;
  $("#au-copy").onclick = () => copyText(name);
  $("#au-all").onclick = () => openBulk(name, p.get.keys, { author: name });
  $("#au-show").onchange = (e) => showPack(e.target.checked, "show_author", name);
  let following = p.following;
  const paintFollow = () => {
    const b = $("#au-follow");
    b.classList.toggle("on", following); b.setAttribute("aria-pressed", following);
    b.innerHTML = following ? `${icon("check")}新作を通知中` : `${icon("bell")}新作を通知する`;
    b.dataset.tip = following ? "押すと通知をやめます" : "Delicious Fruitに新作が載ったら、右上のベルでお知らせします";
  };
  paintFollow();
  $("#au-follow").onclick = async () => { const on = !following; await api("set_follow", "author", name, on); following = on; if ($("#au-follow")) paintFollow(); toast(on ? T("{name} の新作が出たらお知らせします", { name }) : "通知をやめました", "ok"); };
  const draw = () => {
    $("#au-list").innerHTML = authorSorted(games).map((g, i) => `<button class="drow${stateCls(g.marks)}" data-game="${g.id}" style="--i:${i}">${cardHtml({ pic: thumbHtml(dfThumb(g)), name: g.name, marks: g.marks, owned: g.owned, r: g.rating, d: g.difficulty, by: fmtDate(g.release) })}</button>`).join("");
    $$("[data-game]", body).forEach((el) => el.onclick = () => { closeModal(); openGame(Number(el.dataset.game), { from: S.gameFrom === "random" ? "df" : currentView() === "catalog" ? "catalog" : S.gameFrom }); });
  };
  $("#au-sort").value = prefs.authorSort;
  dirButton($("#au-dir"), "authorDir", () => draw());
  $("#au-sort").onchange = (e) => { prefs.authorSort = e.target.value; savePrefs(); draw(); };
  draw();
  $$("[data-split]", body).forEach((b) => b.onclick = async () => { await api("author_split", b.dataset.split); openAuthor(name); });
  $("#au-add").onclick = () => { $("#au-search").hidden = !$("#au-search").hidden; $("#au-q").focus(); };
  let timer = 0;
  $("#au-q").oninput = () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const hits = (await api("author_search", $("#au-q").value)).filter((h) => !p.names.includes(h.name));
      if (!$("#au-res")) return;
      $("#au-res").innerHTML = hits.map((h) => `<div class="pick-row"><div><b data-no-i18n>${esc(h.name)}</b> <span class="hint">${T("{n}作品", { n: h.count })}</span></div><button class="btn small" data-merge="${esc(h.name)}">まとめる</button></div>`).join("")
        || ($("#au-q").value.trim() ? `<div class="hint" style="padding:6px 0">見つかりません</div>` : "");
      $$("[data-merge]", body).forEach((b) => b.onclick = async () => { await api("author_merge", name, b.dataset.merge); openAuthor(name); });
    }, 200);
  };
}

function renderLink(id, df, d) {
  const box = $("#d-link");
  if (df) {
    box.innerHTML = `<div class="linked"><button class="linked-go" id="d-linked">${thumbHtml(dfThumb(df))}<span class="lt"><b>${esc(df.name)}</b><span>${[esc(df.authors.join(", ")), fmtDate(df.release)].filter(Boolean).join(DOT)}</span></span></button>
      <button class="btn small quiet" id="d-unlink">${icon("unlink")}外す</button></div>
      <div class="df-do"><button class="btn small" id="d-send-shot">${icon("camera")}スクショを提出…</button><button class="btn small" id="d-report">${icon("info")}修正・問題を報告…</button></div>`;
    $("#d-linked").onclick = () => openGame(df.id, { from: "catalog" });
    $("#d-send-shot").onclick = () => openShotSend(id, df, d.shots, d.record?.shot);
    $("#d-report").onclick = () => openReport(df.id, df.name);
    $("#d-unlink").onclick = async () => {
      if (!await confirmModal("Delicious Fruitとの紐づけを外す", T("「{name}」との紐づけを外します。<br>評価・スクショ・作品名の表示がなくなり、別の作品を選び直せるようになります。<br>（ゲームのフォルダとセーブデータはそのままです）", { name: esc(df.name) }), "外す")) return;
      await api("relink", id, null);
      toast("紐づけを外しました。作品を選び直せます。", "ok");
      refreshCatalog();
    };
    return;
  }
  box.innerHTML = `<div class="own-info"><input type="text" id="oi-title" maxlength="200" placeholder="作品名" value="${esc(d.title)}"><input type="text" id="oi-author" maxlength="200" placeholder="作者名（任意）" value="${esc(d.author || "")}"><button class="btn" id="oi-save" disabled>保存</button></div>
    <div class="section-title">Delicious Fruitの作品と紐づける</div><div class="hint" style="margin-bottom:6px">紐づけると評価・スクショ・作品名がDelicious Fruitから表示され、フォルダ名もDelicious Fruitの作品名になります。</div>
    <div class="lookup"><input type="search" id="d-lookup" placeholder="作品名かDelicious FruitのID"><button class="btn" id="d-lookup-go">${icon("search")}</button></div><div id="d-lookup-res"></div>`;
  const info = () => [$("#oi-title").value.trim(), $("#oi-author").value.trim()];
  $("#oi-title").oninput = $("#oi-author").oninput = () => { const [t, a] = info(); $("#oi-save").disabled = !t || (t === d.title && a === (d.author || "")); };
  $("#oi-save").onclick = async () => { await api("set_own_info", id, ...info()); toast("保存しました", "ok"); refreshCatalog(); };
  const o = S.owned.find((x) => x.id === id);
  $("#d-lookup").value = o ? o.title : "";
  const lookup = async () => {
    const res = await api("df_lookup", $("#d-lookup").value);
    $("#d-lookup-res").innerHTML = res.length ? res.map((c) => `<div class="pick-row"><div style="min-width:0"><b>${esc(c.name)}</b><div class="hint">${[esc(c.authors.join(", ")), fmtDate(c.date)].filter(Boolean).join(DOT)}</div></div><button class="btn small" data-pick="${c.id}">これにする</button></div>`).join("") : `<div class="hint" style="padding:6px 0">見つかりません</div>`;
    $$("[data-pick]", box).forEach((b) => b.onclick = async () => { await api("relink", id, Number(b.dataset.pick)); toast("Delicious Fruitの作品と紐づけました", "ok"); refreshCatalog(); });
  };
  $("#d-lookup-go").onclick = lookup;
  $("#d-lookup").onkeydown = (e) => { if (e.key === "Enter") lookup(); };
}

const ownShotActions = (id, name) => [
  { label: "画像をコピー", icon: "copy", action: async () => { await api("copy_shot", id, name); toast("コピーしました", "ok"); } },
  { label: "16:9に変換", icon: "crop", action: async () => {
    if ($("#lightbox").hidden) await openOwnShot(id, name);
    if ($("#lightbox").hidden) return;
    cropShown(async (frame) => { await api("save_youtube", id, name, frame); toast("YouTubeフォルダに16:9版を保存しました", "ok"); }, () => lbButtons(shownActions(id, name)));
  } },
  { label: "サムネイルにする", icon: "image", action: async () => { await api("set_thumb", id, name); toast("サムネイルにしました", "ok"); refreshCatalog(); } },
  { label: "フォルダを開く", icon: "folder", action: () => api("open_shots", id, name) },
  { label: "削除", icon: "trash", danger: true, action: () => deleteShot(id, name) },
];
const shownActions = (id, name) => ownShotActions(id, name).map((a) => ({ ...a, action: () => { a.action(); if (a.icon === "image") closeLightbox(); } }));
async function deleteShot(id, name) {
  const all = !!$("#modal .all-shots"), again = async () => { if (all) openAllShots(id, (await api("owned_detail", id)).shots); };
  const uri = await api("shot_preview", id, name, false);
  if (!await confirmModal("スクリーンショットを削除", `${uri ? `<img class="del-shot" src="${uri}" alt="">` : ""}このスクリーンショットをごみ箱に移します。<br>16:9版を作っていた場合は、それも一緒に移します。`, "削除", true)) { again(); return; }
  await api("delete_shot", id, name);
  closeLightbox();
  toast("ごみ箱に移しました", "ok");
  refreshCatalog();
  again();
}
/** Shots as tiles: a click shows one in full, the right button has what can be done with it. */
const shotTile = (x) => `<div class="my-shot${x.thumb ? " thumb-on" : ""}" data-shot="${esc(x.name)}"><button class="shot-del" data-del-shot="${esc(x.name)}" data-tip="このスクショを削除">${icon("trash")}</button></div>`;
function bindShots(box, id) {
  $$("[data-del-shot]", box).forEach((b) => b.onclick = (e) => { e.stopPropagation(); deleteShot(id, b.dataset.delShot); });
  $$(".my-shot[data-shot]", box).forEach(async (el) => {
    const name = el.dataset.shot;
    el.onclick = () => openOwnShot(id, name, el);
    el.oncontextmenu = (e) => { e.preventDefault(); showCtx(e.clientX, e.clientY, ownShotActions(id, name)); };
    const uri = await api("shot_preview", id, name, false);
    if (uri) el.style.backgroundImage = `url('${uri}')`;
  });
}
function openAllShots(id, shots) {
  if (!shots.length) return;
  const o = S.owned.find((x) => x.id === id);
  bindShots(openModal([T("スクリーンショット {n}枚", { n: shots.length }), o?.df_name || o?.title || ""], `<div class="my-shots all-shots">${shots.map(shotTile).join("")}</div>`, "", "wide"), id);
}
const SHOTS_SHOWN = 9;
async function openOwnShot(id, name, from = null) {
  const uri = await api("shot_preview", id, name, true);
  if (!uri) return;
  await openLightbox(uri, shownActions(id, name), from);
}

async function openReadme(id, rel) {
  const r = await api("read_file", id, rel);
  openModal(rel.split(/[\\/]/).pop(), `<pre class="reader">${esc(r.text)}</pre>`,
    `<button class="btn ghost" id="rd-open">${icon("folder")}場所を開く</button><div style="display:flex;gap:8px"><button class="btn" id="rd-copy">${icon("copy")}全文コピー</button><button class="btn" data-close>閉じる</button></div>`, "reader-box");
  $("#rd-open").onclick = () => api("open_folder", id, rel);
  $("#rd-copy").onclick = () => copyText(r.text, "全文をコピーしました");
}

// real folder view
async function loadTree(rel) {
  S.tree = rel;
  const r = await api("list_tree", rel);
  const parts = rel ? rel.split(/[\\/]/) : [];
  $("#tree-crumbs").innerHTML = `<button class="crumb" data-rel="">${icon("folder")}Catalog</button>` +
    parts.map((p, i) => `${icon("chevron")}<button class="crumb" data-rel="${esc(parts.slice(0, i + 1).join("\\"))}">${esc(p)}</button>`).join("");
  $$("#tree-crumbs .crumb").forEach((b) => b.onclick = () => loadTree(b.dataset.rel));
  $("#tree-list").innerHTML = r.entries.length ? r.entries.map((e, i) => `<div class="tree-row${e.dir ? " dir" : ""}" style="--i:${i}" data-name="${esc(e.name)}" data-dir="${e.dir ? 1 : 0}">
      <span class="ic">${icon(e.dir ? "folder" : "file")}</span><span class="nm">${esc(e.name)}</span>
      ${e.owned_id ? `<span class="badge owned">カタログ</span>` : ""}<span class="sz">${e.dir ? "" : fmtSize(e.size)}</span></div>`).join("")
    : `<div class="empty">${r.rel ? "空のフォルダです" : "カタログフォルダはまだ空です"}</div>`;
  $$("#tree-list .tree-row").forEach((el) => {
    const child = rel ? `${rel}\\${el.dataset.name}` : el.dataset.name;
    if (el.dataset.dir === "1") el.onclick = () => loadTree(child);
    else el.ondblclick = () => api("open_tree_path", child);
    el.oncontextmenu = (e) => {
      e.preventDefault();
      showCtx(e.clientX, e.clientY, [
        { head: el.dataset.name },
        { label: "フォルダを開く", icon: "folder", action: () => api("open_tree_path", child) },
        { label: "名前をコピー", icon: "copy", action: () => copyText(el.dataset.name) },
        { label: "場所をコピー", icon: "link", action: () => copyText(`${r.root}\\${child}`) },
      ]);
    };
  });
}

function setCatalogMode(mode) {
  prefs.catalogMode = mode; savePrefs();
  $("#btn-tree").classList.toggle("on", mode === "tree");
  $("#btn-tree span:last-child").textContent = T(mode === "tree" ? "一覧に戻る" : "実フォルダ");
  $("#catalog-list-mode").hidden = mode !== "list";
  $("#catalog-detail").hidden = mode !== "list";
  $("#catalog-tree-mode").hidden = mode !== "tree";
  if (mode === "tree") loadTree(S.tree);
}

async function checkCatalog() {
  const r = await api("check_catalog");
  if (!r.missing.length && !r.untracked.length) { toast("カタログとフォルダは一致しています", "ok"); return; }
  const body = openModal("カタログを確認", `
    ${!r.root_exists ? `<div class="warn-box">${icon("close")}<div><b>カタログフォルダが見つかりません。</b>移動した場合は設定で場所を指定し直してください。</div></div>` : ""}
    ${r.missing.length ? `<div class="section-title">${T("フォルダが見つからない（{n}）", { n: r.missing.length })}</div>
      <div class="modal-note">エクスプローラーなどで削除したか、移動した可能性があります。</div>
      ${r.missing.map((m) => `<div class="pick-row"><div><b data-no-i18n>${esc(m.title)}</b><div class="path">${esc(m.folder)}</div></div><label class="check"><input type="checkbox" class="ck-miss" value="${m.id}" checked>外す</label></div>`).join("")}` : ""}
    ${r.untracked.length ? `<div class="section-title"${r.missing.length ? ' style="margin-top:18px"' : ""}>${T("未登録のフォルダ（{n}）", { n: r.untracked.length })}</div>
      <div class="modal-note">カタログフォルダにありますが、まだ登録されていません。</div>
      ${r.untracked.map((p) => `<div class="pick-row"><div><b data-no-i18n>${esc(p.split(/[\\/]/).pop())}</b><div class="path">${esc(p)}</div></div><label class="check"><input type="checkbox" class="ck-new" value="${esc(p)}" checked>登録</label></div>`).join("")}` : ""}`,
    `<span></span><div style="display:flex;gap:8px"><button class="btn" data-close>閉じる</button><button class="btn primary" id="ck-go">実行</button></div>`, "narrow");
  $("#ck-go").onclick = async () => {
    const miss = $$(".ck-miss:checked", body).map((c) => Number(c.value));
    const add = $$(".ck-new:checked", body).map((c) => c.value);
    closeModal();
    if (miss.length) { await api("remove_from_catalog", miss); await refreshCatalog(); }
    if (add.length) addPaths(add);
  };
}

// ---------------------------------------------------------------- registration
const ARCHIVE = /\.(zip|rar|7z|lzh|tar|gz)$/i;
async function addPaths(paths) {
  if (!paths || !paths.length) return;
  const packed = paths.some((p) => ARCHIVE.test(p));
  const body = openModal("ゲームを追加", `<div class="empty" id="reg-wait">${spinner()}<br>${packed ? "圧縮ファイルを展開しています…" : "Delicious Fruitと照合しています…"}</div>`);
  let r;
  try { r = await api("analyze_paths", paths); } catch (_) { if ($("#reg-wait", body)) closeModal(); return; }
  if (!$("#reg-wait", body)) { if (r.works.length) api("add_cancel", r.works); return; }  // closed meanwhile
  for (const file of r.skipped.filter((s) => s.locked)) {
    for (let wrong = false; ; wrong = true) {
      const text = await askPassword(baseName(file.path), wrong);
      if (!text) break;
      const more = await api("analyze_paths", [file.path], text).catch(() => null);
      if (!more) break;
      if (more.skipped.some((s) => s.locked)) continue;
      r.skipped = r.skipped.filter((s) => s !== file).concat(more.skipped); r.rows.push(...more.rows); r.works.push(...more.works);
      break;
    }
    if (!$("#reg-wait", body)) { if (r.works.length) api("add_cancel", r.works); return; }
  }
  showRegister(r);
}

/** A game that is a web page: Roblox, Scratch, itch.io and the like. */
function addUrl() {
  openModal("URLを登録", `<div class="field" style="border:0"><span class="label">ゲームのページのURL</span><input type="text" id="au-url" maxlength="2000" placeholder="https://" spellcheck="false"></div>
    <div class="hint">プレイを押すと、いつものブラウザで開きます。総プレイ時間は、そのページが前に出ている間だけ数えます。</div>`,
    `<span></span><div style="display:flex;gap:8px"><button class="btn" data-close>キャンセル</button><button class="btn primary" id="au-go">次へ</button></div>`, "narrow");
  const box = $("#au-url"), go = () => {
    const url = box.value.trim();
    if (/^https?:\/\/[^\s/]+\S*$/i.test(url)) addPaths([url]); else toast("http:// か https:// で始まるURLを入力してください", "error");
  };
  $("#au-go").onclick = go;
  box.onkeydown = (e) => { if (e.key === "Enter") go(); };
  box.focus();
}

/** then: what was open before, and opens again afterwards. */
function showRegister(r, then = null) {
  const mode = S.state?.settings.register_mode || "move";
  const rows = r.rows;
  const body = openModal("ゲームを追加", `
    ${r.df_count ? "" : `<div class="warn-box">${icon("close")}<div>Delicious Fruitのデータがまだありません。データの取得が終わってから追加すると、作品名で整理できます。</div></div>`}
    ${r.skipped.length ? `<div class="modal-note">${T("追加できないもの：{names}", { names: r.skipped.map((s) => `${esc(s.path.split(/[\\/]/).pop())}${inBrackets(esc(T(s.reason)))}`).join(COMMA) })}</div>` : ""}
    <div id="reg-rows" data-mode="${mode}">${rows.map((row, i) => regRow(row, i)).join("") || `<div class="empty">追加できるゲームがありません</div>`}</div>`,
    `<div class="seg" id="reg-mode"><button class="seg-btn${mode === "move" ? " active" : ""}" data-v="move">移動</button><button class="seg-btn${mode === "copy" ? " active" : ""}" data-v="copy">コピー</button></div>
     <div style="display:flex;gap:8px"><button class="btn" data-close>キャンセル</button><button class="btn primary" id="reg-go"${rows.length ? "" : " disabled"}>${icon("plus")}追加</button></div>`);
  let modeValue = mode;
  $$("#reg-mode .seg-btn").forEach((b) => b.onclick = () => { modeValue = b.dataset.v; $$("#reg-mode .seg-btn").forEach((x) => x.classList.toggle("active", x === b)); $("#reg-rows").dataset.mode = modeValue; });
  const root = S.state?.settings.catalog_root || "";
  const updateDest = (i) => {
    const row = rows[i], el = $(`.reg-row[data-i="${i}"]`, body);
    const cand = row.candidates.find((c) => c.id === row.df_id), folder = cand ? cand.folder : row.title.trim() || row.name;
    $(".own-info", el).hidden = !!cand;
    $(".dest", el).innerHTML = `→ ${esc(root)}\\<b>${esc(folder)}</b>${row.single || folder === row.folder_name ? "" : `\\${esc(row.folder_name)}`}`;
  };
  rows.forEach((row, i) => {
    const el = $(`.reg-row[data-i="${i}"]`, body);
    row.title = row.name; row.author = ""; row.first = row.df_id;
    $(".own-title", el).oninput = (e) => { row.title = e.target.value; updateDest(i); };
    $(".own-author", el).oninput = (e) => { row.author = e.target.value; };
    $("input[type=checkbox]", el).onchange = (e) => el.classList.toggle("off", !e.target.checked);
    $("select", el).onchange = (e) => { row.df_id = e.target.value ? Number(e.target.value) : null; updateDest(i); };
    $(".find", el).onclick = async () => {
      const q = prompt(T("Delicious Fruitで探す作品名（またはID）"), row.name);
      if (!q) return;
      const res = await api("df_lookup", q);
      if (!res.length) { toast("見つかりませんでした", "error"); return; }
      for (const c of res) if (!row.candidates.some((x) => x.id === c.id)) row.candidates.push(c);
      row.df_id = res[0].id;
      $("select", el).innerHTML = candOptions(row);
      updateDest(i);
    };
    updateDest(i);
  });
  if (rows.length && rows.every((row) => row.url)) $("#reg-mode").style.visibility = "hidden";  // nothing to move
  $("#reg-go").onclick = async () => {
    const chosen = rows.filter((_, i) => $(`.reg-row[data-i="${i}"] input[type=checkbox]`, body).checked)
      .map((row) => ({ source: row.source, name: row.name, df_id: row.df_id, title: row.title, author: row.author, note: row.note && row.df_id === row.first ? row.note : "" }));
    if (!chosen.length) return;
    api("save_settings", { register_mode: modeValue });
    onModalLeave = null;
    closeModal();
    if (then) S.taken = () => { S.taken = null; then(); };
    if (!await api("register", chosen, modeValue, r.works)) { S.taken = null; then?.(); api("add_cancel", r.works); toast("今のゲームの追加が終わってから、もう一度追加してください", "error"); }
  };
  if (r.works.length || then) onModalLeave = () => { if (r.works.length) api("add_cancel", r.works); if (then) setTimeout(then); };  // closed without adding
}
const candOptions = (row) => `${CHOSEN}<option value="">Delicious Fruit未掲載の作品として追加</option>` + row.candidates.map((c) =>
  `<option value="${c.id}"${c.id === row.df_id ? " selected" : ""}>${c.score != null ? `<b class="match ${c.score >= .93 ? "high" : c.score >= .8 ? "mid" : "low"}">${pct(c.score)}</b> ` : ""}<span>${esc(c.name)}</span>${c.authors.length ? ` <span class="by">${esc(c.authors.join(", "))}</span>` : ""}</option>`).join("");
function regRow(row, i) {
  const badge = row.status === "auto" ? `<span class="badge ok">${icon("check")}自動</span>` : row.status === "check" ? `<span class="badge warn">要確認</span>` : `<span class="badge bad">見つからない</span>`;
  return `<div class="reg-row" data-i="${i}" style="--i:${i}"><input type="checkbox" checked>
    <div><div class="src-name">${esc(row.name)}</div>${row.url ? `<div class="path" data-no-i18n>${esc(row.url)}</div>` : ""}<div class="badges" style="margin-top:4px">${badge}</div>${row.reason ? `<div class="reason">${esc(row.reason)}</div>` : ""}${row.packed ? `<div class="hint reg-move">元のファイルは、追加できたらごみ箱に移します</div><div class="hint reg-copy">元のファイルはそのまま残ります</div>` : ""}</div>
    <div><div class="pick"><select>${candOptions(row)}</select><button class="btn find" data-tip="Delicious Fruitで探す">${icon("search")}</button></div>
      <div class="own-info"><input type="text" class="own-title" maxlength="200" placeholder="作品名" value="${esc(row.name)}"><input type="text" class="own-author" maxlength="200" placeholder="作者名（任意）"></div><div class="dest"></div></div></div>`;
}
/** New games with several programs in them: which to start is asked once, one game after the other in one window.
    now: also over a dialog that is open, because the person has just dropped the file there. */
let startsAsked = [];
function askStarts(games, now = false) {
  startsAsked.push(...(games || []));
  if (!startsAsked.length) return;
  if (overOpen() || (!now && !$("#modal").hidden)) { setTimeout(() => askStarts([], now), 1500); return; }  // after what is open now
  const list = startsAsked; startsAsked = [];
  const body = openOver("起動するファイルを選ぶ", `<div class="modal-note">起動できるファイルが2つ以上あります。2つ以上選ぶと、プレイを押したときにどれを起動するか選べます。</div>
    ${list.map((g, i) => `<div class="st-game" data-i="${i}"><b data-no-i18n>${esc(g.title)}</b>${g.exes.map((e) => `<label><input type="checkbox" value="${esc(e)}"${e === g.now ? " checked" : ""}><span data-no-i18n>${esc(e)}</span></label>`).join("")}</div>`).join("")}`,
    `<span class="hint">あとから、ゲームの詳細の「起動するファイル」で変えられます。</span><button class="btn primary" id="st-ok">決定</button>`);
  const chosen = (i) => $$(`.st-game[data-i="${i}"] input:checked`, body).map((x) => x.value);
  $$("input", body).forEach((x) => x.onchange = () => { $("#st-ok").disabled = list.some((_, i) => !chosen(i).length); });
  $("#st-ok").onclick = async () => {
    const picks = list.map((g, i) => [g, chosen(i)]).filter(([g, e]) => e.length > 1 || e[0] !== g.now);
    body.close_();
    for (const [g, exes] of picks) await api("choose_starts", g.id, exes);
    if (picks.length) refreshCatalog();
  };
}
function onRegister(ev) {
  if (ev.state === "progress") taskCard("register", T("登録中 {i}/{n}：{name}", { i: ev.index + 1, n: ev.total, name: ev.name }), (ev.index + 1) / ev.total);
  if (ev.state === "done") {
    endTask("register"); S.taken?.(ev);
    if (ev.done.length) toast(T("{n}件を追加しました", { n: ev.done.length }), "ok");
    if (ev.failed.length) toast(T("追加できなかったもの：\n{names}", { names: ev.failed.map((f) => `${f.name}${COLON}${T(f.reason)}`).join("\n") }), "error");
    if (prefs.hideNodf) toast("設定で、Delicious Fruit未掲載の作品はカタログに表示しないようになっています");
    refreshCatalog(); refreshState(); askStarts(ev.choose, true);
  }
}

// ---------------------------------------------------------------- Delicious Fruit list
const SCOPES = [["all", "すべて"], ["owned", "所持"], ["unowned", "未所持"], ["unplayed", "未プレイ"]];
const CLEARS = [["any", "すべて"], ["uncleared", "未クリア"], ["cleared", "クリア済み"]];
const DLS = [["", "すべて"], ["direct", "直リンクのみ"]];
function chipGroup(el, options, get, set) {
  el.innerHTML = options.map(([v, label]) => `<button class="chip${get() === v ? " on" : ""}" data-v="${v}">${label}</button>`).join("");
  $$(".chip", el).forEach((c) => c.onclick = () => { set(c.dataset.v); $$(".chip", el).forEach((x) => x.classList.toggle("on", x === c)); });
}
function dfFilters() { return { ...prefs.dfFilters, query: $("#df-q").value.trim() }; }
/** A range bound at the end of the scale is no condition (the search treats it the same way). */
const RANGE_EDGE = { rating_min: 0, rating_max: 10, difficulty_min: 0, difficulty_max: 100 };
/** What a range box shows: an empty bound shows the end of the scale (0, 10, 100), which is no condition. */
const rangeShow = (k, v) => ((v === "" || v == null) && k in RANGE_EDGE ? String(RANGE_EDGE[k]) : v ?? "");
/** A range box stays on the scale: -1 turns into 0 and 101 into 100 as it is typed (before the search
    reads it), and an emptied box gets its end of the scale back when it is left. */
const refillRange = (el, k) => {
  if (!(k in RANGE_EDGE)) return;
  const max = k.startsWith("rating") ? 10 : 100;
  el.min = 0; el.max = max;
  el.addEventListener("input", () => {
    if (el.value === "") return;
    const v = Number(el.value);
    if (v < 0 || Object.is(v, -0)) el.value = "0"; else if (v > max) el.value = String(max);
  }, true);
  el.addEventListener("change", () => { if (el.value === "") el.value = RANGE_EDGE[k]; });
};
const isEdge = (k, v) => k in RANGE_EDGE && v !== "" && v != null && (k.endsWith("_min") ? Number(v) <= RANGE_EDGE[k] : Number(v) >= RANGE_EDGE[k]);
function filtersActive() { return Object.entries(DF_FILTER_DEFAULT).some(([k, v]) => String(prefs.dfFilters[k] ?? "") !== String(v) && !isEdge(k, prefs.dfFilters[k])); }
function paintFilterState() {
  $("#df-filter-dot").hidden = !filtersActive();
  $("#df-filter-btn").classList.toggle("on", prefs.dfFiltersOpen);
  reveal($("#df-filters"), !!prefs.dfFiltersOpen);
  paintTags();
}

async function loadDf(page = 0, keepScroll = false) {
  const ask = loadDf.ask = (loadDf.ask || 0) + 1;
  const r = await api("df_search", dfFilters(), prefs.dfSort, prefs.dfDir, page);
  if (ask !== loadDf.ask) return;  // the conditions changed again meanwhile: an older answer can come later than the newest
  S.df = { ...S.df, page: r.page, total: r.total, games: r.games };
  const rows = $("#df-rows");
  const scroll = rows.scrollTop;
  $("#df-total").textContent = T("{n}件", { n: r.total.toLocaleString() });
  const tiles = prefs.dfView !== "list" && r.games.length > 0;
  rows.classList.toggle("tiles", tiles); rows.classList.toggle("small", tiles && prefs.dfView === "small");
  drawnAgain(rows, `${prefs.dfView} ${r.games.map((g) => g.id)}`);
  rows.innerHTML = r.games.length ? r.games.map((g, i) => {
    const head = `<div class="drow${stateCls(g.marks)}${S.df.sel === g.id ? " sel" : ""}" data-id="${g.id}" style="--i:${i}">`;
    if (tiles) return `${head}${cardHtml({ pic: thumbHtml(dfThumb(g)), name: g.name, marks: g.marks, owned: g.owned, r: g.rating, d: g.difficulty, by: g.authors.join(", ") })}</div>`;
    return `<div class="drow${stateCls(g.marks)}${S.df.sel === g.id ? " sel" : ""}" data-id="${g.id}" style="--i:${i}">
      ${thumbHtml(dfThumb(g))}
      <div class="info"><div class="name"><span class="t">${esc(g.name)}</span>${markBadges(g.marks, g.owned)}</div>
        <div class="by">${esc(g.authors.join(", ")) || "&nbsp;"}</div>
        <div class="line">${heart(g.rating)}${star(g.difficulty)}${reviewCount(g.rating_count)}${factSpans(fmtDate(g.release))}${g.size ? `<span class="size">${fmtSize(g.size)}</span>` : ""}${linkBadge(g.link)}</div></div></div>`;
  }).join("") : `<div class="empty">条件に合う作品がありません</div>`;
  rows.scrollTop = keepScroll ? scroll : 0;
  $$(".drow", rows).forEach((el) => {
    const id = Number(el.dataset.id);
    el.onclick = () => openGame(id, { from: "df" });
    el.oncontextmenu = (e) => { e.preventDefault(); gameMenu(e.clientX, e.clientY, r.games.find((x) => x.id === id)); };
  });
  const pages = Math.max(1, Math.ceil(r.total / r.page_size));
  const to = (id, page, ic, tip) => `<button class="icon-btn" id="${id}" data-page="${page}" data-tip="${tip}"${page < 0 || page >= pages || page === r.page ? " disabled" : ""}>${icon(ic)}</button>`;
  $("#df-pager").innerHTML = pages > 1 ? `${to("pg-first", 0, "first", "最初のページ")}${to("pg-prev", r.page - 1, "back", "前のページ")}
    <input type="text" inputmode="numeric" id="pg-at" value="${r.page + 1}" maxlength="${String(pages).length}" aria-label="ページ番号" data-tip="ページ番号を入力して移動"><span>/ ${pages.toLocaleString()}</span>
    ${to("pg-next", r.page + 1, "chevron", "次のページ")}${to("pg-last", pages - 1, "last", "最後のページ")}` : "";
  $$("#df-pager [data-page]").forEach((b) => b.onclick = () => loadDf(Number(b.dataset.page)));
  const at = $("#pg-at");
  if (at) {
    at.onfocus = () => at.select();
    at.onchange = () => {  // Enter, or leaving the box
      const n = Math.round(Number(at.value.normalize("NFKC")));
      const page = n > 0 ? Math.min(pages, n) - 1 : r.page;
      at.value = page + 1;
      if (page !== r.page) loadDf(page);
    };
    at.onkeydown = (e) => { if (e.key === "Enter") at.blur(); };
  }
  if (!S.game && currentView() === "df") paneEmpty();
}
function markSelectedRow() { $$("#df-rows .drow").forEach((el) => el.classList.toggle("sel", Number(el.dataset.id) === S.df.sel)); }

function gameMenu(x, y, g) {
  const logged = !!S.state?.account;
  const owned = S.owned.filter((o) => o.df_id === g.id && o.exe_ok);
  showCtx(x, y, [
    { head: g.name },
    owned.length && { label: "プレイ", icon: "play", action: () => launch(owned[0].id) },
    g.versions ? { label: "ダウンロード先を選ぶ", icon: "download", action: () => openDownload(g.id) }
      : g.link === "external" ? { label: toSite("配布ページを開く", g.link_url), icon: "external", action: () => openDownload(g.id) }
      : { label: !g.link ? "ファイルを探す" : owned.length ? "別のバージョンを追加" : "ダウンロードして追加", icon: g.link ? "download" : "search", disabled: g.link === "direct" && !!S.download, action: () => openDownload(g.id) },
    { label: "YouTubeで検索", icon: "youtube", action: () => api("youtube_search", g.name) },
    { label: "Delicious Fruitをブラウザで開く", icon: "external", action: () => api("open_url", `https://delicious-fruit.com/game/${g.id}`) },
    { sep: true },
    logged && { label: "クリア", icon: "check", on: g.marks.includes("clear"), action: () => toggleMark(g.id, "clear", !g.marks.includes("clear")) },
    logged && { label: "お気に入り", icon: "heart", on: g.marks.includes("favorite"), action: () => toggleMark(g.id, "favorite", !g.marks.includes("favorite")) },
    logged && { label: "ブックマーク", icon: "bookmark", on: g.marks.includes("bookmark"), action: () => toggleMark(g.id, "bookmark", !g.marks.includes("bookmark")) },
    { label: "評価・レビューを書く", icon: "star", action: () => openReview(g.id, g.name) },
    { label: "修正・問題を報告…", icon: "info", action: () => openReport(g.id, g.name) },
    { sep: true },
    { label: "タイトルをコピー", icon: "copy", action: () => copyText(g.name) },
    g.authors.length && { label: "作者をコピー", icon: "user", action: () => copyText(g.authors.join(", ")) },
    { label: "Delicious FruitのURLをコピー", icon: "link", action: () => copyText(`https://delicious-fruit.com/game/${g.id}`) },
  ]);
}

function markToast(kind, on, queued, dated = "") {
  if (dated) toast(T("クリアに追加しました（クリア日：{date}）", { date: fmtDate(dated) }), "ok");
  else toast(T(on ? "{mark}に追加しました" : "{mark}から外しました", { mark: T(MARK_LABEL[kind]) }), "ok");
  if (queued) { toast("Delicious Fruitに接続できません。次に接続できたときに自動で反映します", "info"); refreshState(); }
}
/** Marks waiting for a connection were sent (or refused). */
async function marksChanged() {
  await refreshState();
  refreshCatalog();
  if (S.df.games.length) loadDf(S.df.page, true);
  if (currentView() === "settings") renderSettings();
}
window.addEventListener("online", () => api("marks_send").catch(() => {}));

async function toggleMark(gameId, kind, on) {
  const { queued, dated } = await api("df_mark", gameId, kind, on);
  markToast(kind, on, queued, dated);
  refreshCatalog();
  if (S.df.games.length) loadDf(S.df.page, true);
  if (S.game && S.game.id === gameId) openGame(gameId, { from: S.gameFrom, keep: true });
}
function bindMarkTiles(root, gameId, after) {
  const now = S.popped;  // the page is drawn again after a click: the sign that was switched on still pops up
  if (now && gameId && now.id === gameId && Date.now() - now.at < 900) $(`[data-mark="${now.mark}"].on`, root)?.classList.add("popped");
  $$("[data-mark]", root).forEach((b) => b.onclick = async () => {
    const on = !b.classList.contains("on");
    const { queued, dated } = await api("df_mark", gameId, b.dataset.mark, on);
    b.classList.toggle("on", on); b.classList.toggle("popped", on); if (on) S.popped = { id: gameId, mark: b.dataset.mark, at: Date.now() };
    markToast(b.dataset.mark, on, queued, dated);
    after && after();
    if (S.df.games.length) loadDf(S.df.page, true);
  });
}

function initDf() {
  let timer;
  const reload = () => { clearTimeout(timer); timer = setTimeout(() => { savePrefs(); paintFilterState(); loadDf(0); }, 250); };
  $("#df-q").addEventListener("input", reload);
  const nums = { "#df-rmin": "rating_min", "#df-rmax": "rating_max", "#df-dmin": "difficulty_min", "#df-dmax": "difficulty_max" };
  for (const [sel, key] of Object.entries(nums)) {
    $(sel).value = rangeShow(key, prefs.dfFilters[key]);
    refillRange($(sel), key);
    $(sel).addEventListener("input", (e) => { prefs.dfFilters[key] = e.target.value.trim(); reload(); });
  }
  whenPick("df", () => prefs.dfFilters, (f) => setDfTags(f));
  tagPick("df", () => prefs.dfFilters, setDfTags);
  const chips = () => {
    chipGroup($("#f-scope"), SCOPES, () => prefs.dfFilters.scope, (v) => { prefs.dfFilters.scope = v; reload(); });
    chipGroup($("#f-clear"), CLEARS, () => prefs.dfFilters.clear, (v) => { prefs.dfFilters.clear = v; reload(); });
    chipGroup($("#f-dl"), DLS, () => prefs.dfFilters.download, (v) => { prefs.dfFilters.download = v; reload(); });
  };
  chips();
  $("#df-filter-btn").onclick = () => { prefs.dfFiltersOpen = !prefs.dfFiltersOpen; savePrefs(); paintFilterState(); };
  $("#df-reset").onclick = () => {
    prefs.dfFilters = { ...DF_FILTER_DEFAULT };
    for (const [sel, key] of Object.entries(nums)) $(sel).value = rangeShow(key, "");
    chips(); reload();
  };
  $("#df-sort").value = prefs.dfSort;
  $("#df-sort").onchange = (e) => { prefs.dfSort = e.target.value; savePrefs(); loadDf(0); };
  dirButton($("#df-dir"), "dfDir", () => loadDf(0));
  viewButton($("#df-view"), "dfView", () => loadDf(S.df.page));
  $("#btn-random").onclick = openRandom;
  paintFilterState();
  api("df_years").then((years) => { S.years = years; paintTags(); }).catch(() => {});
  api("df_tags").then((tags) => { S.tagNames = new Map(tags.map((t) => [t.toLowerCase(), t])); $("#tag-list").innerHTML = tags.map((t) => `<option value="${esc(t)}">`).join(""); }).catch(() => {});
}
/** Switches a list between rows, cards and small cards; the icon shows what a click changes to. */
const VIEWS = { list: ["tiles", "tiles", "カードで表示"], tiles: ["small", "tilesmall", "小さいカードで表示"], small: ["list", "grid", "一覧で表示"] };
function viewButton(btn, key, after) {
  const next = () => VIEWS[prefs[key]] || VIEWS.list, paint = () => { const [, ic, tip] = next(); btn.innerHTML = icon(ic); btn.dataset.tip = tip; };
  paint();
  btn.onclick = () => { prefs[key] = next()[0]; savePrefs(); paint(); after(); };
}
function dirButton(btn, key, after) {
  const paint = () => { btn.innerHTML = icon(prefs[key] === "asc" ? "sortasc" : "sortdesc"); btn.dataset.tip = prefs[key] === "asc" ? "昇順" : "降順"; };
  paint();
  btn.onclick = () => { prefs[key] = prefs[key] === "asc" ? "desc" : "asc"; savePrefs(); paint(); after(); };
}

// ---------------------------------------------------------------- random (its own remembered settings)
const RANDOM_OPTS = {
  scope: [["all", "すべて"], ["owned", "所持"], ["unowned", "未所持"], ["unplayed", "未プレイ"]],
  clear: [["any", "問わない"], ["uncleared", "未クリア"], ["cleared", "クリア済み"]],
  download: [["", "問わない"], ["direct", "直リンクのみ"]],
};
const RANDOM_LABELS = { scope: "対象", clear: "クリア", download: "DL" };
function randomFilters() {
  const r = prefs.random;
  return { scope: r.scope, clear: r.clear, rating_min: r.rating_min, rating_max: r.rating_max,
    difficulty_min: r.difficulty_min, difficulty_max: r.difficulty_max, download: r.download };
}
async function drawRandom() {
  const id = await api("df_random", randomFilters());
  if (id == null) { toast("条件に合う作品がありません", "error"); return false; }
  openGame(id, { from: "random" });
  return true;
}
function openRandom() {
  const group = (k) => `<div class="rnd-group"><span class="flabel">${RANDOM_LABELS[k]}</span><div class="chips" id="rn-${k}"></div></div>`;
  const range = (label, sym, a, b, max, step) => `<div class="rnd-group"><span class="flabel">${label}</span>
    <div class="range"><span class="sym-lead">${sym}</span><input type="number" data-rk="${a}" min="0" max="${max}" step="${step}" placeholder="0"><span>–</span><input type="number" data-rk="${b}" min="0" max="${max}" step="${step}" placeholder="${max}"></div></div>`;
  const body = openModal("ランダム", group("scope") + group("clear")
    + `<div class="rnd-pair">${range("評価", `<span class="heart">♥</span>`, "rating_min", "rating_max", 10, 0.5)}${range("難易度", `<span class="star">★</span>`, "difficulty_min", "difficulty_max", 100, 5)}</div>`
    + group("download")
    + (S.state?.account ? "" : `<div class="hint">クリア状況はDelicious Fruitにログインすると使えます</div>`),
    `<span class="hint">条件は保存され、次回も同じ条件で引けます</span><div style="display:flex;gap:8px"><button class="btn" data-close>閉じる</button><button class="btn primary" id="rn-go">${icon("dice")}引く</button></div>`, "narrow");
  for (const [k, opts] of Object.entries(RANDOM_OPTS)) chipGroup($(`#rn-${k}`, body), opts, () => prefs.random[k], (v) => { prefs.random[k] = v; savePrefs(); });
  $$("[data-rk]", body).forEach((el) => {
    el.value = rangeShow(el.dataset.rk, prefs.random[el.dataset.rk]);
    refillRange(el, el.dataset.rk);
    el.oninput = () => { prefs.random[el.dataset.rk] = el.value.trim(); savePrefs(); };
  });
  $("#rn-go").onclick = async () => { if (await drawRandom()) closeModal(); };
}

// ---------------------------------------------------------------- the game on the right of the DF view
/** Read the shown game again without leaving the tab that is open. */
function reloadGame() {
  if (currentView() === "df") openGame(S.game.id, { from: S.gameFrom, keep: true });
  else S.stale = true;
}
function paneEmpty() {
  $("#df-pane").innerHTML = `<div class="pane-empty"><div class="big-ico">${icon("cherry")}</div><div>作品を選ぶと、ここに表示されます</div>
    <button class="btn" id="pe-random">${icon("dice")}ランダムに選ぶ</button></div>`;
  $("#pe-random").onclick = () => drawRandom();
}

const BACK = { catalog: "カタログ", stats: "統計", packs: "パック" };  // opened from there: a button leads back
async function openGame(id, { from = "df", keep = false } = {}) {
  S.gameFrom = from;
  S.df.sel = id;
  if (currentView() !== "df") { show("df"); }
  markSelectedRow();
  const pane = $("#df-pane");
  const scroll = $(".gp-body", pane)?.scrollTop || 0;
  pane.classList.toggle("fresh", !keep);
  if (!keep) pane.innerHTML = `<div class="pane-empty">${spinner(true)}</div>`;
  const quick = Date.now() - (openGame.at || 0) < 400;  // running through the list: only the game it stops at is read
  openGame.at = Date.now();
  if (quick && !keep) { await new Promise((r) => setTimeout(r, 350)); if (S.df.sel !== id) return; }
  let g;
  try { g = await api("df_detail", id); }
  catch (_) {
    if (S.df.sel !== id || keep) return;
    pane.innerHTML = `<div class="pane-empty"><div>読み込めませんでした</div><button class="btn" id="pe-retry">${icon("refresh")}もう一度読み込む</button></div>`;
    $("#pe-retry").onclick = () => openGame(id, { from });
    return;
  }
  if (S.df.sel !== id) return;
  S.game = g;
  const cleared = g.marks.includes("clear");
  const owned = g.owned.find((o) => o.exists) || g.owned[0], gone = owned && !owned.exists;
  const hero = (g.screenshots[0] || {}).url, mine = ownFor(id);
  const fromFa = g.screenshots.length && g.screenshots[0].by === "Fangame Library";
  const canDirect = g.direct_available, linkKind = canDirect ? "direct" : g.link_page ? "external" : "none";
  const listed = S.df.games.find((x) => x.id === id);
  if (hero && listed && !listed.thumb) {  // the page had a picture the list did not know yet
    listed.thumb = hero;
    const none = $(`#df-rows .drow[data-id="${id}"] .thumb.none`);
    if (none) none.outerHTML = thumbHtml(dfThumb(listed));
  }
  pane.innerHTML = `<div class="gp">
    <div class="gp-top">
      ${BACK[from] ? `<button class="btn ghost small" id="gp-back">${icon("back")}${BACK[from]}</button>` : ""}
      ${from === "random" ? `<button class="btn small" id="gp-reroll">${icon("dice")}もう一度引く</button>` : ""}
      <button class="url-chip" id="gp-url" data-tip="クリックでURLをコピー">${icon("link")}<span>${esc(g.page_url.replace(/^https?:\/\//, ""))}</span></button>
    </div>
    <div class="gp-body">
    ${g.problem ? `<div class="gp-problem">${icon("info")}<span>${esc(T(g.problem))}<small>保存済みの情報だけを表示しています</small></span><button class="btn small" id="gp-retry">もう一度読み込む</button></div>` : ""}
    <div class="gp-hero">
      ${thumbHtml(mine?.thumb || hero, "thumb")}
      <div style="min-width:0">
        <h1><span class="copyable selectable" id="gp-title" data-tip="クリックでコピー">${esc(g.name)}</span></h1>
        <div class="authors">${authorsHtml(g.authors) || "Unknown"}</div>
        <div class="big-scores">${heart(g.rating)}${star(g.difficulty)}</div>
        <div class="meta">${factSpans(fmtDate(g.release), fmtSize(g.size), esc(g.engine || ""))}
          <span class="badges">${linkBadge(linkKind)}${gone ? `<span class="badge bad">フォルダなし</span>` : ""}</span></div>
        ${g.tags.length ? `<div class="tags">${g.tags.map((t) => `<span class="tag" data-tag="${esc(t.name)}">${esc(t.name)}<span class="n">${t.count}</span></span>`).join("")}</div>` : ""}
      </div>
    </div>
    <div class="gp-actions">
      <div class="main-row">
        ${owned && !gone ? `<button class="btn play big" id="gp-play" data-launch="${owned.id}"${owned.exe_ok ? "" : " disabled"}>${icon("play")}プレイ</button>`
          : `<button class="btn dl ${linkKind} big" id="gp-dl"${canDirect ? ` data-dl="${g.id}"` : ""}>${icon(canDirect || g.versions ? "download" : g.link_page ? "external" : "search")}${canDirect ? "ダウンロードして追加" : g.versions ? "ダウンロード先を選ぶ" : g.link_page ? esc(toSite("配布ページを開く", g.link_url)) : "ファイルを探す"}</button>`}
        ${owned ? `<button class="btn big" id="gp-shelf">${icon("shelf")}カタログで見る</button>` : ""}
      </div>
      <div class="tiles">
        <button class="tile" id="gp-yt">${ytIcon()}YouTube</button>
        <button class="tile" id="gp-df" data-tip="Delicious Fruitのページをブラウザで開く">${icon("cherry")}デリフル</button>
        <button class="tile rv${rated(g.id)}" id="gp-rate" data-rate="${g.id}">${REVIEW}</button>
        ${g.logged_in ? ["clear", "favorite", "bookmark"].map((k) => `<button class="tile ${k}${g.marks.includes(k) ? " on" : ""}" data-mark="${k}">${icon(MARK_ICON[k])}${MARK_LABEL[k]}</button>`).join("") : ""}
      </div>
    </div>
    <div class="block"><h2>スクリーンショット<span class="n">${g.screenshots.length || ""}</span>${g.owned.some((o) => o.shot_count) ? `<button class="btn small" id="gp-send-shot">${icon("camera")}スクショを提出…</button>` : ""}${g.screenshots.length ? `<span class="src">${fromFa ? FA_NAME : "Delicious Fruit"}</span>` : ""}</h2>
      ${g.screenshots.length ? `<div class="shots">${g.screenshots.map((s, i) => `<div class="shot" data-i="${i}"><img loading="lazy" src="${esc(s.url)}" onload="this.classList.add('loaded');this.parentNode.style.animation='none'" alt=""></div>`).join("")}</div>` : `<div class="hint">ありません</div>`}
    </div>
    ${g.owner_comment ? `<div class="block"><h2>作者コメント</h2><div class="reviews">${reviewsHtml([g.owner_comment])}</div></div>` : ""}
    <div class="block"><h2>レビュー<span class="n" id="gp-rcount"></span></h2><div id="gp-reviews" class="reviews"><div class="hint">${spinner()}</div></div>
      <div class="more-row" id="gp-more-row"></div></div>
    </div>
  </div>`;
  if (keep) $(".gp-body", pane).scrollTop = scroll;
  $("#gp-retry")?.addEventListener("click", () => openGame(id, { from }));
  const name = g.name;
  bindLinks(pane);
  bindAuthors(pane);
  $("#gp-back")?.addEventListener("click", () => show(from, true));
  $("#gp-reroll")?.addEventListener("click", () => drawRandom());
  $("#gp-title").onclick = () => copyText(name);
  $$("[data-copy]", pane).forEach((el) => el.onclick = () => copyText(el.dataset.copy));
  $$("[data-tag]", pane).forEach((el) => {
    const use = (not) => {
      if (!el.classList.contains("on") && !el.classList.contains("not")) prefs.dfFiltersOpen = true;
      setDfTags(tagSwitch(prefs.dfFilters, el.dataset.tag, not));
    };
    el.onclick = () => use(false);
    el.oncontextmenu = (e) => { e.preventDefault(); use(true); };
  });
  paintTags();
  $("#gp-play")?.addEventListener("click", () => launch(owned.id));
  paintPlay();
  paintDownload();
  $("#gp-shelf")?.addEventListener("click", () => { show("catalog"); showOwnedDetail(owned.id); });
  $("#gp-dl")?.addEventListener("click", () => openDownload(g.id));
  $("#gp-yt").onclick = () => api("youtube_search", name);
  $("#gp-df").onclick = () => api("open_url", g.page_url);
  $("#gp-rate").onclick = () => openReview(g.id, g.name);
  $("#gp-url").onclick = () => copyText(g.page_url);
  $("#gp-send-shot")?.addEventListener("click", async () => {
    const own = g.owned.find((o) => o.shot_count), d = await api("owned_detail", own.id);
    openShotSend(own.id, { id: g.id, name: g.name }, d.shots, d.record?.shot);
  });
  bindMarkTiles(pane, g.id, () => refreshCatalog());
  pane.onclick = async (e) => {
    const btn = e.target.closest("button[data-like]");
    if (!btn || btn.disabled || !btn.dataset.like) return;
    const on = !btn.classList.contains("on");
    btn.disabled = true;
    try {
      const count = await api("df_like", Number(btn.dataset.like), on);
      btn.classList.toggle("on", on); btn.classList.toggle("has", count > 0);
      $("span", btn).textContent = count; btn.dataset.tip = on ? "いいねを取り消す" : "いいね";
    } catch (_) { /* shown by api() */ }
    btn.disabled = false;
  };
  $$(".shot", pane).forEach((el) => {
    const shot = g.screenshots[Number(el.dataset.i)];
    const fname = `${name}${Number(el.dataset.i) ? `_${Number(el.dataset.i) + 1}` : ""}`;
    el.onclick = (e) => { const a = e.target.closest("button")?.dataset.a; if (a) imageAction(a, shot.url, fname); else openLightbox(shot.url, webImageActions(shot.url, fname), $("img", el)); };
    el.oncontextmenu = (e) => { e.preventDefault(); showCtx(e.clientX, e.clientY, webImageActions(shot.url, fname).map((a) => ({ ...a }))); };
  });
  tone($(".gp", pane), mine?.thumb || hero);
  if (!keep) arrive(pane);
  if (mine) startSlides($(".gp-hero .thumb", pane), [mine.thumb_name], (name) => api("shot_preview", mine.id, name, false, 960), () => openOwnShot(mine.id, mine.thumb_name, $(".gp-hero .thumb", pane)));
  else startSlides($(".gp-hero .thumb", pane), g.screenshots.slice(0, 12).map((s) => s.url), null,
    (i) => openLightbox(g.screenshots[i].url, webImageActions(g.screenshots[i].url, name), $(".gp-hero .thumb", pane)));
  S.reviews = { page: -1, more: false, total: null };
  if (g.problem) $("#gp-reviews").innerHTML = `<div class="hint">読み込めませんでした</div>`;
  else loadReviews(g.id, true);
}

async function loadReviews(gameId, first = false) {
  const page = S.reviews.page + 1;
  const btn = $("#gp-more-reviews");
  if (btn) btn.disabled = true;
  let r;
  try { r = await api("df_reviews", gameId, page); } catch (_) { r = null; }
  if (!S.game || S.game.id !== gameId || S.df.sel !== gameId || !$("#gp-rcount")) return;  // another game was opened meanwhile
  if (!r) { $("#gp-reviews").innerHTML = `<div class="hint">読み込めませんでした</div>`; return; }
  S.reviews = { page, more: r.more, total: r.total };
  $("#gp-rcount").textContent = r.total ? r.total.toLocaleString() : "";
  const row = $(`#df-rows .drow[data-id="${gameId}"] .rcount`), known = S.df.games?.find((g) => g.id === gameId);
  if (known) { known.rating_count = r.total; if (row) row.outerHTML = reviewCount(r.total); }
  const html = reviewsHtml(r.reviews);
  if (first) $("#gp-reviews").innerHTML = html; else $("#gp-reviews").insertAdjacentHTML("beforeend", html);
  bindLinks($("#gp-reviews"));
  $("#gp-more-row").innerHTML = r.more ? `<button class="btn" id="gp-more-reviews">もっと見る</button>` : "";
  $("#gp-more-reviews")?.addEventListener("click", () => loadReviews(gameId));
}
function likeHtml(r) {
  const me = S.state?.account;
  const can = me && r.id != null && r.user_id !== me.id;
  const tip = !me ? "Delicious Fruitにログインするといいねできます" : r.user_id === me.id ? "自分のレビュー" : r.liked ? "いいねを取り消す" : "いいね";
  return `<button class="like${r.liked ? " on" : ""}${r.likes ? " has" : ""}" data-like="${r.id ?? ""}" data-tip="${tip}"${can ? "" : " disabled"}>${icon("thumb")}<span>${r.likes}</span></button>`;
}
function reviewsHtml(reviews) {
  if (!reviews.length) return `<div class="hint">ありません</div>`;
  return reviews.map((r) => `<div class="review${r.owner ? " owner" : ""}"><div class="rhead"><span class="user">${esc(r.user)}</span>
    ${r.owner ? `<span class="badge owner">作者</span>` : ""}${r.rating != null ? heart(r.rating) : ""}${r.difficulty != null ? star(r.difficulty) : ""}<span class="date">${fmtDate(r.date)}</span>
    ${likeHtml(r)}</div>
    ${r.comment ? `<div class="comment">${bbcode(r.comment)}</div>` : ""}
    ${r.tags && r.tags.length ? `<div class="rtags">${r.tags.map((t) => `<span class="tag">${esc(t)}</span>`).join("")}</div>` : ""}</div>`).join("");
}

// ---------------------------------------------------------------- downloads
async function openDownload(dfId) {
  const wait = setTimeout(() => openModal("ダウンロード", `<div class="empty">${spinner(true)}<br>ファイルを探しています…</div>`, "", "narrow"), 150);
  let r;
  try { r = await api("download_options", dfId); } finally { clearTimeout(wait); }
  if (r.page) {  // only a download page: straight to it
    closeModal();
    api("open_url", r.page);
    toast("配布ページをブラウザで開きました。ダウンロードして展開したフォルダは「ゲームを追加」から入れられます", "info");
    return;
  }
  const opts = r.options;
  let sel = opts.findIndex((o) => o.newer || (o.kind === "direct" && o.linked && !o.version));  // a file found by name alone is the person's choice
  if (sel < 0) sel = opts.findIndex((o) => o.linked);
  const optHtml = (o, i) => `<div class="opt" data-i="${i}" style="--i:${i}">
      <input type="radio" name="dl-opt">
      <div style="min-width:0"><div class="ot">${esc(o.title)}</div>
        <div class="om">${factSpans(o.label ? esc(T(o.label)) : "", esc(o.creator || ""), fmtDate(o.date), fmtSize(o.size))}${o.source === "old" ? `<span>${T("{name}の以前の保管庫", { name: FA_NAME })}</span>` : o.source === "df" ? `<span>Delicious Fruitのリンク</span>` : o.newer ? "<span>更新版</span>" : o.linked ? "" : `<span>${o.score != null ? T("名前の一致 {p}", { p: `<b class="${pctClass(o.score)} pct">${pct(o.score)}</b>` }) : "名前で一致"}</span>`}${o.extended && !o.linked ? "<span>別のバージョンかもしれません</span>" : ""}</div></div>
      ${linkBadge(o.kind)}</div>`;
  const best = opts.filter((o) => o.linked).length;  // these come first
  const tied = (o) => o.linked && !o.version, rows = (which) => opts.map((o, i) => (which(o) ? optHtml(o, i) : "")).join("");
  const body = openModal(["ダウンロード", r.game.name], `
    ${opts.length ? `<div class="modal-note">「直リンク」は、ダウンロードからカタログへの追加まで自動です。</div>` : ""}
    ${opts.some(tied) ? `<div class="opt-best"><div class="opt-head">${icon("link")}Delicious Fruitと紐づけ済み</div>${rows(tied)}</div>` : ""}
    ${opts.some((o) => o.linked && o.version) ? `<div class="section-title">別のバージョン</div>${rows((o) => o.linked && o.version)}` : ""}
    ${best && opts.length > best ? `<div class="section-title">名前が似ているほかのファイル</div>` : ""}
    ${opts.length ? opts.slice(best).map((o, i) => optHtml(o, i + best)).join("")
    : `<div class="empty">ダウンロードできるファイルが見つかりませんでした</div>`}`,
    `<button class="btn ghost" id="dl-page"${opts.length ? "" : " disabled"}>${icon("external")}ページを開く</button>
     <div style="display:flex;gap:8px"><button class="btn" data-close>キャンセル</button><button class="btn dl" id="dl-go"${opts.length ? "" : " disabled"}></button></div>`, "narrow");
  const paint = () => {
    $$(".opt", body).forEach((el) => { const on = Number(el.dataset.i) === sel; el.classList.toggle("sel", on); $("input", el).checked = on; });
    const o = opts[sel];
    $("#dl-page").disabled = !o;
    const taken = o?.kind === "direct" && S.download;  // one download at a time
    $("#dl-go").innerHTML = taken ? `${spinner()}ダウンロード中…` : !o || o.kind === "direct" ? `${icon("download")}ダウンロードして追加` : `${icon("external")}${esc(toSite("ブラウザで開く", o.url))}`;
    $("#dl-go").disabled = !o || !!taken;
    $("#dl-go").classList.toggle("external", !!o && o.kind !== "direct"); $("#dl-go").classList.toggle("none", !o);
  };
  S.optPaint = () => { if (body.contains($("#modal .opt"))) paint(); };
  paint();
  $$(".opt", body).forEach((el) => el.onclick = () => { sel = Number(el.dataset.i); paint(); });
  $("#dl-page").onclick = () => opts[sel] && api("open_url", opts[sel].page || opts[sel].url);
  $("#dl-go").onclick = async () => {
    const o = opts[sel];
    if (!o) return;
    if (o.kind !== "direct") { api("open_url", o.url); return; }
    closeModal();
    onDownload({ state: "start", df_id: dfId, name: r.game.name, total: o.size });  // at once, not when the server answers
    const started = await api("download_start", dfId, o.url, o.title).catch(() => null);
    if (started) return;
    endTask("download"); S.download = null; paintDownload();
    if (started === false) toast("ほかのダウンロードが終わるまでお待ちください", "error");
  };
}
/** The download buttons of the game that is coming say how far it is; the others wait. */
function paintDownload() {
  $$("[data-dl]").forEach((b) => {
    const now = S.download;
    if (!now) { if (b.was_ != null) { b.innerHTML = b.was_; b.was_ = null; b.disabled = false; } return; }
    if (b.was_ == null) { b.was_ = b.innerHTML; b.disabled = true; b.innerHTML = `${spinner()}<span class="dl-now"></span>`; }
    $(".dl-now", b).textContent = Number(b.dataset.dl) === now.id ? now.text : T("ほかのゲームをダウンロード中…");
  });
  S.optPaint?.();
}
function onDownload(ev) {
  const cancel = () => api("download_cancel"), many = ev.batch;  // one of many (openBulk): the card counts them, and says how it went at the end
  const say = (text, progress, sub) => { S.download = { id: ev.df_id, text }; taskCard("download", many ? `${many.name}${GAP}${many.at} / ${many.of}` : ev.name, progress, cancel, many && ev.name ? `${ev.name}${GAP}${sub}` : sub); paintDownload(); };
  if (ev.state === "batch") {
    endTask("download"); S.download = null; paintDownload(); gamesChanged();
    if (currentView() === "packs") renderPacks();
    if (!$("#modal").hidden && $("#modal-box.author-box")) openAuthor($("#modal-title").textContent);
    const said = [T("「{name}」の{n}作品をカタログに追加しました", { name: ev.name, n: num(ev.done) })];
    if (ev.end === "full") said.push(T("ディスクの空きが少なくなったので止めました"));
    if (ev.end === "cancelled") said.push(T("残りは中止しました"));
    if (ev.end === "failed") said.push(T("ダウンロードが続けて失敗したので止めました。時間をおいてもう一度試してください"));
    if (ev.failed.length) said.push(T("失敗：{names}", { names: ev.failed.slice(0, 5).join(COMMA) + (ev.failed.length > 5 ? "…" : "") }));
    toast(said.join("\n"), ev.end === "done" && !ev.failed.length ? "ok" : ev.end === "cancelled" ? "info" : "error");
    askStarts(ev.choose);
    return;
  }
  if (ev.state === "added") { refreshCatalog(); return; }
  if (ev.state === "start" && (many || !S.download)) say(T("ダウンロード中…"), 0, `${T("接続しています…")}${ev.total ? `  ${fmtSize(ev.total)}` : ""}`);
  if (ev.state === "progress") {
    const part = ev.total ? ev.received / ev.total : null;
    say(part == null ? T("ダウンロード中…") : T("ダウンロード中… {p}%", { p: Math.floor(part * 100) }), part,
      `${fmtSize(ev.received)}${ev.total ? ` / ${fmtSize(ev.total)}` : ""}${GAP}${fmtSize(ev.speed)}/s`);
  }
  if (ev.state === "unpack") say(T("展開しています…"), 1, T("展開しています…"));
  if (["done", "failed", "cancelled"].includes(ev.state)) {
    endTask("download"); S.download = null; paintDownload();
    if (ev.state === "done") { toast(T("{name} をカタログに追加しました", { name: ev.name }), "ok"); gamesChanged(); askStarts(ev.choose); }
    if (ev.state === "failed") toast(`${T("{name} のダウンロードに失敗しました", { name: ev.name })}\n${ev.message}`, "error");
    if (ev.state === "cancelled") toast("ダウンロードを中止しました");
  }
}

// ---------------------------------------------------------------- startup programs
/** The startup set, opened from the catalog's left column. */
async function openStartup() {
  await refreshState();
  const s = S.state.settings;
  const apps = [...(s.startup_apps || [])];
  const save = (changes) => api("save_settings", changes).then(refreshState);
  openModal("起動セット", "", `<button class="btn" id="su-add">${icon("plus")}プログラムを追加</button>
    <div style="display:flex;gap:8px"><button class="btn" data-close>閉じる</button><button class="btn primary" id="su-run">${icon("rocket")}まとめて起動</button></div>`, "wide startup-box");
  const box = $("#modal-body");
  S.startupPaint = () => {
    const list = S.state.settings.startup_apps || [];
    apps.splice(0, apps.length, ...list);
    box.innerHTML = `
      <div class="app-list">${apps.length ? apps.map((a, i) => `<div class="app-row" style="--i:${i}">
          <input type="checkbox" class="switch" data-en="${i}"${a.enabled ? " checked" : ""}>
          <div class="app-ico" data-ico="${esc(a.path)}">${S.appIcons?.[a.path] ? `<img src="${S.appIcons[a.path]}" alt="">` : icon("rocket")}</div>
          <div class="grow"><div class="nm">${esc(a.path.split(/[\\/]/).pop())}</div><div class="pth" title="${esc(a.path)}">${esc(a.path)}</div></div>
          <input type="text" data-args="${i}" value="${esc(a.args || "")}" placeholder="引数（任意）">
          <button class="icon-btn" data-del="${i}" data-tip="削除">${icon("trash")}</button></div>`).join("")
        : `<div class="empty">${icon("rocket").replace("<svg", '<svg style="width:34px;height:34px;margin:0 auto 8px;opacity:.3"')}まだありません。<br>オートスプリッター・入力表示・録画ソフトなどを登録しておくと、ワンクリックでまとめて起動できます。</div>`}</div>
      <div class="hint su-drop">exeやahk（AutoHotkey）をこの画面にドロップしても追加できます</div>
      <div class="su-opts">
        <div class="row between"><div><b>ゲームと一緒に起動</b><div class="hint">カタログからゲームを起動したときにも起動します。起動済みのものは二重に起動しません。.lnk・.batも登録できます。</div></div>
          <input type="checkbox" class="switch" id="su-with"${S.state.settings.startup_with_game ? " checked" : ""}></div>
      </div>`;
    if (apps.some((a) => S.appIcons?.[a.path] === undefined)) api("startup_icons").then((icons) => {
      S.appIcons = Object.fromEntries(apps.map((a) => [a.path, icons[a.path] || ""]));
      $$("[data-ico]", box).forEach((el) => { const src = icons[el.dataset.ico]; if (src) el.innerHTML = `<img src="${src}" alt="">`; });
    }).catch(() => {});
    $$("[data-en]", box).forEach((el) => el.onchange = () => { apps[el.dataset.en].enabled = el.checked; save({ startup_apps: apps }); });
    $$("[data-args]", box).forEach((el) => el.onchange = () => { apps[el.dataset.args].args = el.value; save({ startup_apps: apps }); });
    $$("[data-del]", box).forEach((el) => el.onclick = async () => { apps.splice(Number(el.dataset.del), 1); await save({ startup_apps: apps }); S.startupPaint(); });
    $("#su-with").onchange = (e) => save({ startup_with_game: e.target.checked });
  };
  $("#su-add").onclick = async () => { const p = await api("choose_program"); if (p) { apps.push({ path: p, args: "", enabled: true }); await save({ startup_apps: apps }); S.startupPaint(); } };
  $("#su-run").onclick = runStartup;
  S.startupPaint();
}
const startupOpen = () => !$("#modal").hidden && $("#modal-box").classList.contains("startup-box");
async function runStartup() {
  const r = await api("launch_startup_apps");
  const parts = [];
  if (r.started.length) parts.push(T("起動：{names}", { names: r.started.join(COMMA) }));
  if (r.skipped.length) parts.push(T("起動済み：{names}", { names: r.skipped.join(COMMA) }));
  if (r.failed.length) parts.push(T("失敗：{names}", { names: r.failed.join(COMMA) }));
  toast(parts.join("\n") || "有効なプログラムがありません", r.failed.length ? "error" : "ok");
}

// ---------------------------------------------------------------- settings
/** Ask before a refresh that calls another site's server. heavy: the warning style. */
const askLoad = (title, html) => confirmModal(title, html + `<div class="hint" style="margin-top:8px">${T("ほかのサイトのサーバーに接続するので、必要なときだけ使ってください。")}</div>`, "取得する");
/** width / height of the main panel, for the wallpaper preview */
const panelRatio = () => { const r = $(".panel").getBoundingClientRect(); return `${Math.round(r.width)} / ${Math.round(r.height)}`; };
/** A page with its topics on the left and the chosen one on the right: [[key, icon, title, html], ...]. */
const SPLIT = {};
function splitPage(box, name, pages) {
  const now = pages.some(([k]) => k === SPLIT[name]) ? SPLIT[name] : pages[0][0];
  box.innerHTML = `<div class="split"><div class="split-nav">${pages.map(([k, ico, title]) => `<button class="split-tab" data-page="${k}">${icon(ico)}<span>${title}</span></button>`).join("")}</div>
    <div class="split-body">${pages.map(([k, , , html]) => `<div class="split-page" data-page="${k}">${html}</div>`).join("")}</div></div>`;
  const pick = (key) => {
    SPLIT[name] = key;
    $$(".split-tab", box).forEach((b) => b.classList.toggle("active", b.dataset.page === key));
    $$(".split-page", box).forEach((p) => { p.hidden = p.dataset.page !== key; });
  };
  $$(".split-tab", box).forEach((b) => b.onclick = () => { pick(b.dataset.page); box.scrollTop = 0; });
  pick(now);
}
async function renderSettings() {
  await refreshState();
  const st = S.state, s = st.settings;
  const theme = loadTheme();
  const cur = resolveTheme(theme);
  const mine = loadMyTheme();
  const swatch = (t) => `<span class="sw"><i style="flex:1;background:${t.chrome}"></i><i style="flex:2;background:${t.panel}"></i><i style="flex:1;background:${t.accent}"></i></span>`;
  const wallUri = theme.wallpaper ? (WALL_MEMO[theme.wallpaper] || localStorage.getItem(wallKey(theme.wallpaper))) : "";
  const box = $("#settings-body");
  const hk = st.hotkey;
  const seg = (id, now, items) => `<div class="seg" id="${id}">${items.map(([v, l]) => `<button class="seg-btn${v === now ? " active" : ""}" data-v="${v}">${l}</button>`).join("")}</div>`;
  const toggle = (id, on) => `<input type="checkbox" class="switch" id="${id}"${on ? " checked" : ""}>`;
  // one line per setting: what it is (and a short note) on the left, the control on the right
  const opt = (label, control, note = "") => `<div class="set-row"><div class="set-l"><span class="label">${label}</span>${note ? `<div class="hint">${note}</div>` : ""}</div><div class="set-c">${control}</div></div>`;
  const card = (ico, title, body) => `<div class="card set-card"><div class="set-title">${icon(ico)}${title}</div>${body}</div>`;
  const pages = [
    ["look", "palette", "見た目", card("palette", "テーマ", `
        <div class="themes">${Object.entries(THEMES).map(([k, t]) => `<button class="theme-card${theme.preset === k && !(mine && sameTheme(mine, theme)) ? " on" : ""}" data-theme="${k}">
          ${swatch(t)}<span class="tn">${t.name}</span></button>`).join("")}${mine ? `<button class="theme-card mine${sameTheme(mine, theme) ? " on" : ""}" id="th-mine">
          ${swatch(resolveTheme(mine))}<span class="tn">マイテーマ</span><span class="del" id="th-mine-del" data-tip="消す">${icon("x")}</span></button>`
          : `<button class="theme-card add" id="th-save" data-tip="色・壁紙・枠の設定をまとめて1つ保存でき、あとで呼び出せます">${icon("plus")}今の見た目を追加</button>`}</div>`)
      + card("edit", `色<button class="link-btn" id="th-reset">色を戻す</button>`, `
        <div class="colors">${THEME_KEYS.map((k) => `<label class="color"><input type="color" data-color="${k}" value="${cur[k]}"><span>${THEME_LABELS[k]}</span></label>`).join("")}</div>`)
      + card("image", "壁紙", `
        <div class="wall-row">
          <div class="wall-prev${wallUri ? " has" : ""}" id="th-prev" style="aspect-ratio:${panelRatio()}"${wallUri ? ` data-tip="ドラッグで表示位置を調整"` : ""}>
            ${wallUri ? `<div class="wp-img" style="background-image:url('${wallUri}')"></div>` : "なし"}</div>
          <div class="wall-ctl">
            <div class="row"><button class="btn small" id="th-wall">${icon("image")}画像を選ぶ</button>${theme.wallpaper ? `<button class="btn small ghost" id="th-wall-off">外す</button>` : ""}</div>
            ${theme.wallpaper ? `<label class="slider"><span>拡大</span><input type="range" id="th-zoom" min="1" max="3" step="0.05" value="${theme.wallZoom ?? 1}"></label>
            <label class="slider"><span>見やすさ</span><input type="range" id="th-dim" min="0" max="0.92" step="0.02" value="${theme.wallDim ?? 0.6}"></label>
            <label class="slider"><span>枠の濃さ</span><input type="range" id="th-frame" min="0.3" max="1" step="0.02" value="${theme.frame ?? 1}"></label>
            <div class="row between glass-row"><span>ガラス風（枠の後ろの壁紙をぼかす）</span><input type="checkbox" class="switch" id="th-glass"${theme.glass === false ? "" : " checked"}${(theme.frame ?? 1) >= 1 ? " disabled" : ""}></div>
            ${(theme.frame ?? 1) < 1 && theme.glass !== false ? `<label class="slider"><span>ぼかし</span><input type="range" id="th-blur" min="2" max="40" step="1" value="${theme.blur ?? 16}"></label>` : ""}
            ${(theme.frame ?? 1) >= 1 ? `<div class="hint">枠の濃さを下げると、枠が透けてガラス風にできます。</div>` : ""}` : ""}
          </div></div>`)],
    ["catalog", "shelf", "カタログ", card("folder", "ゲームの置き場所",
        opt("カタログフォルダ", `<button class="btn small" id="st-root">変更</button>`, `<code>${esc(s.catalog_root)}</code><br>変更しても、今あるゲームは移動しません。`)
        + opt("追加するとき", seg("st-mode", s.register_mode, [["move", "移動"], ["copy", "コピー"]]), "元のフォルダを移すか、残してコピーするかを選びます。"))
      + card("shelf", "一覧の表示",
        opt("Delicious Fruit未掲載の作品を表示する", toggle("st-nodf", !prefs.hideNodf), "オフにすると、カタログと「最近遊んだ」に出なくなります。登録と記録は残ります。")
        + opt("サムネイル", seg("st-thumb", ownOnly() ? "own" : "df", [["df", "Delicious Fruitと同じ"], ["own", "自分で撮ったもの"]]))
        + opt("評価・難易度", seg("st-score", myScores() ? "mine" : "df", [["df", "Delicious Fruitの平均"], ["mine", "自分の評価"]]), "「自分の評価」は、Delicious Fruitに投稿したレビューの値です。"))
      + card("save", "バックアップ",
        opt("カタログのバックアップ", `<button class="btn small" id="st-bk">${icon("save")}保存</button><button class="btn small" id="st-rs">復元</button>`, "1日1回、起動時に自動でも保存します。")
        + opt("クリアアイワナをスプレッドシートに書き込む", `<button class="btn small" id="st-sheet">${icon("table")}設定</button>`, "クリアした作品の一覧を、自分のGoogleスプレッドシートにも残します。"))],
    ["play", "play", "ゲーム中", card("chart", "配信", opt("OBS用オーバーレイ", `<span class="state${s.obs.on ? " on" : ""}">${s.obs.on ? "オン" : "オフ"}</span><button class="btn small" id="st-obs">${icon("edit")}設定</button>`, "遊んでいるゲームの名前・デス・タイム・今日の日付を配信画面に表示します。"))
      + card("camera", "スクリーンショット",
        opt("撮影キー", `<select id="st-hotkey">${hk.choices.map((c) => `<option${c === s.shot_hotkey ? " selected" : ""}>${c}</option>`).join("")}</select>`,
          hk.ok ? "カタログのゲームを遊んでいるときに押すと保存します。" : `<span class="bad-text">${esc(hk.error || "キーを登録できませんでした")}</span>`)
        + opt("保存先", `<button class="btn small" id="st-shots">${icon("folder")}開く</button>`, `<code>${esc(st.shots_dir)}</code>`))
      + card("patch", "起動前のパッチ",
        opt("初回起動時にパッチを当てる", toggle("st-patch", s.patch_before_launch), "GameMaker 8とGameMaker Studioのゲームで、入力や表示の遅れを減らします。ほかのゲームはそのまま起動します。")
        + opt("vpatchも当てる", toggle("st-vpatch", s.patch_vpatch)) + opt("元のexeを.bakで残す", toggle("st-backup", s.patch_backup)))],
    ["app", "cherry", "アカウントとアプリ", card("cherry", "Delicious Fruit",
        (st.account ? opt(T("{name} でログイン中", { name: `<b>${esc(st.account.name)}</b>` }), `<button class="btn small" id="st-acc-sync">${icon("refresh")}再取得</button><button class="btn small" id="st-logout">ログアウト</button>`)
          : opt("ログインしていません", `<button class="btn primary small" id="st-login">${icon("login")}Delicious Fruitにログイン</button>`, "クリア・お気に入り・ブックマークを付けられます。パスワードは保存しません。"))
        + (S.state.pending_marks ? `<div class="hint"><b>${T("Delicious Fruitに未反映の変更：{n}件（接続できると自動で反映します）", { n: S.state.pending_marks })}</b></div>` : ""))
      + card("refresh", "データの更新",
        opt("作品データ", `<button class="btn small" id="st-feed">最新にする</button>`, `${T("Delicious Fruit {n}作品", { n: st.df_count.toLocaleString() })}${inBrackets(fmtDate(st.df_synced_at))}<br>${T("{name} {n}件", { name: FA_NAME, n: st.fa_count.toLocaleString() })}${inBrackets(fmtDate(st.fa_synced_at))}`)
        + `<div class="hint set-note">作品データと、カタログのゲームに更新がないかの確認は、自動で行います。各サイトに負担をかけないよう、GitHubに用意したデータをダウンロードします。</div>`)
      + card("globe", `<span data-no-i18n>言語 / Language</span>`,
        opt("表示する言語", `<div class="seg" id="st-lang">${LANGS.map(([k, label]) => `<button class="seg-btn${LANG === k ? " active" : ""}" data-v="${k}" data-no-i18n>${label}</button>`).join("")}</div>`)
        + opt("日付の表し方", datePick("st-date", s.date_format), `<span data-no-i18n>${putDate(s.date_format, "2026-12-28")}</span>`))
      + card("info", "Cherry Shelf",
        opt(`<span data-no-i18n>v${esc(st.version)}</span>`, `<button class="btn small" id="st-app">新しいバージョンを確認</button>`)
        + `<div class="set-row contact" data-no-i18n><span>${T("バグや要望があれば、{discord}か{x}で気軽に連絡してください。", Object.fromEntries(Object.entries(CONTACT).map(([k, [name]]) => [k, `<button class="link-btn" data-contact="${k}">${name}</button>`])))}</span></div>
        <div class="set-row hint credits"><span>データ：Delicious Fruit / ${FA_NAME} / I Wanna Wiki</span><span>パッチ：Improved Debugger Helper</span><span>swfの再生：Ruffle</span></div>`)],
  ];
  splitPage(box, "settings", pages);
  const save = (changes) => api("save_settings", changes).then(refreshState);
  $$("#st-thumb .seg-btn").forEach((b) => b.onclick = () => {
    prefs.catalogThumb = b.dataset.v; savePrefs();
    $$("#st-thumb .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
    S.stale = true; if (S.df.games?.length) loadDf(S.df.page, true);
    renderCatalogChips(); renderCatalog(); renderSidebar(); if (S.selected != null) showOwnedDetail(S.selected, false);
  });
  $("#st-nodf").onchange = (e) => { prefs.hideNodf = !e.target.checked; savePrefs(); refreshCatalog(); };
  $$("#st-score .seg-btn").forEach((b) => b.onclick = () => {
    prefs.catalogScore = b.dataset.v; savePrefs();
    $$("#st-score .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
    renderCatalog(); if (S.selected != null) showOwnedDetail(S.selected, false);
  });
  $$("#st-lang .seg-btn").forEach((b) => b.onclick = () => setLang(b.dataset.v));
  $$("[data-theme]", box).forEach((b) => b.onclick = () => { const t = loadTheme(); saveTheme({ ...t, preset: b.dataset.theme, custom: {} }); renderSettings(); });
  $("#th-glass")?.addEventListener("change", (e) => { saveTheme({ ...loadTheme(), glass: e.target.checked }); renderSettings(); });
  $("#th-blur")?.addEventListener("input", (e) => saveTheme({ ...loadTheme(), blur: Number(e.target.value) }));
  $("#th-save")?.addEventListener("click", () => { storeMyTheme(loadTheme()); toast("今の見た目を保存しました", "ok"); renderSettings(); });
  $("#th-mine")?.addEventListener("click", async (e) => {
    if (e.target.closest("#th-mine-del")) {
      if (await confirmModal("マイテーマを消す", "マイテーマを消します。今の見た目は変わりません。", "消す")) { storeMyTheme(null); renderSettings(); }
      return;
    }
    saveTheme({ ...THEME_DEFAULT, ...loadMyTheme() }); await ensureWallpaper(); renderSettings();
  });
  $("#th-wall").onclick = async () => {
    const name = await api("choose_wallpaper");
    if (!name) return;
    saveTheme({ ...loadTheme(), wallpaper: name, wallX: 50, wallY: 50, wallZoom: 1 });
    await ensureWallpaper();
    renderSettings();
  };
  $("#th-wall-off")?.addEventListener("click", () => { saveTheme({ ...loadTheme(), wallpaper: "" }); renderSettings(); });
  $("#th-dim")?.addEventListener("input", (e) => saveTheme({ ...loadTheme(), wallDim: Number(e.target.value) }));
  $("#th-frame")?.addEventListener("input", (e) => saveTheme({ ...loadTheme(), frame: Number(e.target.value) }));
  $("#th-frame")?.addEventListener("change", () => renderSettings());
  const paintPrev = () => {
    const t = loadTheme(), img = $("#th-prev .wp-img");
    if (!img) return;
    img.style.backgroundPosition = `${t.wallX ?? 50}% ${t.wallY ?? 50}%`;
    img.style.transformOrigin = `${t.wallX ?? 50}% ${t.wallY ?? 50}%`;
    img.style.transform = `scale(${t.wallZoom ?? 1})`;
  };
  paintPrev();
  $("#th-zoom")?.addEventListener("input", (e) => { saveTheme({ ...loadTheme(), wallZoom: Number(e.target.value) }); paintPrev(); });
  // drag the preview: the picture follows the pointer
  const prev = $("#th-prev");
  if (prev && $(".wp-img", prev)) {
    prev.onpointerdown = (e) => {
      prev.setPointerCapture(e.pointerId);
      const start = { x: e.clientX, y: e.clientY, t: loadTheme() };
      const rect = prev.getBoundingClientRect();
      const clamp = (v) => Math.max(0, Math.min(100, v));
      prev.onpointermove = (m) => {
        const z = start.t.wallZoom ?? 1;
        const x = clamp((start.t.wallX ?? 50) - ((m.clientX - start.x) / rect.width) * 100 / z);
        const y = clamp((start.t.wallY ?? 50) - ((m.clientY - start.y) / rect.height) * 100 / z);
        saveTheme({ ...loadTheme(), wallX: Math.round(x * 10) / 10, wallY: Math.round(y * 10) / 10 });
        paintPrev();
      };
      prev.onpointerup = () => { prev.onpointermove = null; };
    };
  }
  $$("[data-color]", box).forEach((inp) => inp.oninput = () => { const t = loadTheme(); t.custom = { ...t.custom, [inp.dataset.color]: inp.value }; saveTheme(t); });
  $$("[data-color]", box).forEach((inp) => inp.onchange = () => renderSettings());
  $("#th-reset").onclick = () => { const t = loadTheme(); saveTheme({ ...t, custom: {} }); renderSettings(); };
  $("#st-date-order").onchange = $("#st-date-sign").onchange = async () => {  // everything that shows a date is drawn again
    await save({ date_format: datePicked("st-date") });
    renderSettings(); renderCatalog(); renderSidebar();
    if (S.df.games.length) loadDf(S.df.page, true);
    if (S.selected != null) showOwnedDetail(S.selected, false);
    S.stale = true;
  };
  $("#st-hotkey").onchange = async (e) => { await save({ shot_hotkey: e.target.value }); renderSettings(); };
  $("#st-shots").onclick = () => api("open_shots", null, "");
  $("#st-root").onclick = async () => { const r = await api("choose_folders", false); if (r.length) { await save({ catalog_root: r[0] }); renderSettings(); } };
  $$("#st-mode .seg-btn").forEach((b) => b.onclick = () => { save({ register_mode: b.dataset.v }); $$("#st-mode .seg-btn").forEach((x) => x.classList.toggle("active", x === b)); });
  $("#st-patch").onchange = (e) => save({ patch_before_launch: e.target.checked });
  $("#st-vpatch").onchange = (e) => save({ patch_vpatch: e.target.checked });
  $("#st-backup").onchange = (e) => save({ patch_backup: e.target.checked });
  $("#st-bk").onclick = openBackupSave;
  $("#st-rs").onclick = openBackupRestore;
  $("#st-sheet").onclick = openSheet;
  $("#st-login")?.addEventListener("click", startLogin);
  $("#st-logout")?.addEventListener("click", logout);
  $("#st-acc-sync")?.addEventListener("click", () => api("df_sync_account"));
  $("#st-feed").onclick = async () => { if (!await api("sync", false)) toast("すでに更新中です"); };
  $("#st-obs").onclick = openObs;
  $$("[data-contact]", box).forEach((b) => b.onclick = () => api("open_url", CONTACT[b.dataset.contact][1]));
  $("#st-app").onclick = () => api("app_update_check", true);
}

// What the page keeps itself (theme, view settings) goes into the backup with the catalog.
const UI_KEYS = ["cs-prefs", "cs-theme", "cs-themes", "cs-lang"];
const uiState = () => Object.fromEntries(UI_KEYS.map((k) => [k, localStorage.getItem(k)]).filter(([, v]) => v != null));
async function openBackupSave() {
  openModal("バックアップを保存", `<div style="line-height:1.75">カタログ（登録したゲームの一覧・タグ・プレイ記録・クリア記録・メモ・作者の名義）と設定を、1つのzipにまとめます。
    <ul class="plain-list"><li>ゲーム本体とゲームのセーブデータは入りません。</li><li>Delicious Fruitのログインは入りません。</li></ul></div>
    <label class="rec-df"><input type="checkbox" id="bk-shots" checked>自分のスクリーンショットも入れる</label>`,
    `<span></span><div style="display:flex;gap:8px"><button class="btn" id="bk-no">キャンセル</button><button class="btn primary" id="bk-go">${icon("save")}保存先を選ぶ</button></div>`, "narrow");
  $("#bk-no").onclick = closeModal;
  $("#bk-go").onclick = async () => {
    const shots = $("#bk-shots").checked;
    $("#bk-go").disabled = true;
    try {
      const r = await api("backup_save", uiState(), shots);
      if (!r) { $("#bk-go").disabled = false; return; }
      closeModal(); toast(T("バックアップを保存しました（{size}）", { size: fmtSize(r.size) }), "ok");
    } catch (_) { closeModal(); }
  };
}
async function openBackupRestore() {
  const { items } = await api("backup_list");
  openModal("バックアップから復元", `<div class="section-title">自動で保存したもの</div>
    ${items.length ? `<div class="save-list"><div class="bk-row head"><span>日時</span><span>種類</span><span class="n">容量</span><span></span></div>${items.map((b, i) => `<div class="bk-row"><b>${esc(fmtStamp(b.date))}</b><span>${b.before_restore ? "復元する前の状態" : "自動"}</span><span class="n">${fmtSize(b.size)}</span><button class="btn small" data-bk="${i}">これにする</button></div>`).join("")}</div>`
      : `<div class="hint">まだありません（1日1回、起動時に保存します）。</div>`}`,
    `<button class="btn ghost" id="bk-dir">${icon("folder")}場所を開く</button><div style="display:flex;gap:8px"><button class="btn" id="bk-no">キャンセル</button><button class="btn primary" id="bk-file">${icon("file")}ファイルを選ぶ</button></div>`, "narrow");
  $("#bk-no").onclick = closeModal;
  $("#bk-dir").onclick = () => api("open_backups");
  const restore = async (path) => {
    if (!path) return;
    try {
      const b = await api("backup_info", path);
      const ok = await confirmModal("バックアップから復元", T("{date} のバックアップに戻します（ゲーム {n}件・クリア記録とメモ {r}件）。<br>今のカタログと設定は、このバックアップの内容に<b>置き換わります</b>。<br>今の状態は先に自動で保存するので、あとで戻せます。ゲームのファイルとセーブデータは変わりません。",
        { date: esc(fmtStamp(b.created)), n: b.owned, r: b.records }), "復元する", true);
      if (!ok) return;
      await flushMemo();
      const r = await api("backup_restore", path, uiState());
      UI_KEYS.forEach((k) => { if (typeof r.ui[k] === "string") localStorage.setItem(k, r.ui[k]); });
      openModal("復元しました", `<div style="line-height:1.75">${T("ゲーム {n}件を戻しました。", { n: r.owned })}${r.missing ? `<br>${T("{n}件はゲームのフォルダが見つかりません。絞り込みの「要確認」で確認できます。", { n: r.missing })}` : ""}</div>`,
        `<span></span><button class="btn primary" id="bk-ok">画面を読み込み直す</button>`, "narrow");
      $("#bk-ok").onclick = () => location.reload();
    } catch (_) { /* shown by api() */ }
  };
  $("#bk-file").onclick = async () => restore(await api("backup_choose"));
  $$("[data-bk]").forEach((el) => el.onclick = () => restore(items[Number(el.dataset.bk)].path));
}

/** Make sure the theme's wallpaper is cached (it lives in data/wallpapers; the page keeps a copy). */
async function ensureWallpaper() {
  const t = loadTheme();
  if (!t.wallpaper || WALL_MEMO[t.wallpaper] || localStorage.getItem(wallKey(t.wallpaper))) { applyTheme(t); return; }
  const uri = await api("wallpaper_uri", t.wallpaper).catch(() => null);
  if (uri) cacheWallpaper(t.wallpaper, uri);
  applyTheme(t);
}

// ---------------------------------------------------------------- help
function renderHelp() {
  const key = S.state?.hotkey?.key || "F11";
  const ic = (n) => icon(n).replace("<svg", '<svg style="display:inline;width:12px;height:12px;vertical-align:-1px"');
  // the pieces the texts refer to; each text is translated as a whole (i18n.js)
  const v = { key: `<kbd>${esc(key)}</kbd>`, play: ic("play"), filter: ic("filter"), dice: ic("dice"), heart: heart(8.5), star: star(60),
    check: `<span class="badge warn">${T("要確認")}</span>`, gone: `<span class="badge bad">${T("フォルダなし")}</span>`, fa: FA_NAME,
    ctrl: "<kbd>Ctrl</kbd>", shift: "<kbd>Shift</kbd>", up: "<kbd>↑</kbd>", down: "<kbd>↓</kbd>",
    place: `<code>Catalog\\${T("Delicious Fruitの作品名")}</code>`, yt: `<code>Screenshots\\${T("作品")}\\YouTube</code>` };
  const t = (s) => T(s, v);
  const pages = [
    ["start", "rocket", "はじめに", [
      ["追加", t("<ul><li>左上の「ゲームを追加」でフォルダか圧縮ファイルを選ぶか、カタログにドラッグ＆ドロップします。</li><li>Delicious Fruitの作品と自動で照合します。{check}と出たものは、候補の一致度を見て選んでください。</li><li>置き場所は{place}。別のバージョンも同じ場所に入り、セーブデータは上書きされません。</li></ul>")],
      ["exe以外のゲーム", t("<ul><li>swf・sb3・htmlなどのファイルや、Roblox・ScratchなどのページのURLも追加できます。</li><li>swfは、Ruffle（Flashの再生ソフト）で起動します。Ruffleは、初めて使うときに自動でダウンロードします（約22MB）。同じフォルダにFlash Playerがあるときは、そのFlash Playerで開きます。</li><li>ほかのファイルとページは、Windowsでいつも使っているアプリやブラウザで開きます。総プレイ時間は、ゲームの画面が前に出ている間だけ数えます。ブラウザでは、ページのタイトルで見分けます。</li></ul>")],
      ["遊ぶ", t("<ul><li>{play}か右の「プレイ」で起動します。何も選んでいないときは、前回遊んだゲームが右に表示されます。</li><li>遊んでいる間はボタンが「プレイ中」になり、押すとゲームの画面が前に出ます。</li><li>初回起動時、GameMaker 8とGameMaker Studioのゲームには、内蔵のImproved Debugger Helperで入力や表示の遅れを減らすパッチを当てます（元のexeは.bakで残ります）。</li></ul>")],
      ["アカウント", t("<p>右上からログインすると、クリア・お気に入り・ブックマークの切り替えとレビューのいいねができます。「レビュー」でレビューを書き、Delicious Fruitのページで送信します。</p>")],
      ["起動セット", t("<p>左下の「起動セット」に登録したプログラムを{play}でまとめて起動します。ゲームと同時に起動することもできます。</p>")],
    ]],
    ["shelf", "shelf", "カタログの整理", [
      ["整理", t("<ul><li>左のタグはCherry Shelfの中だけのものです。1つのゲームに何個でも付けられます。ゲームをタグにドラッグしても付けられます。タグもドラッグで並べ替えられます。タグを別のタグに重ねると、グループにまとめられます。「お気に入り」「ブックマーク」を選ぶと、Delicious Fruitで追加したゲームだけを表示します。</li><li>{ctrl}+クリックで複数選択、{shift}+クリックで範囲選択。下のバーからまとめてタグを付けられます。</li><li>緑はDelicious Fruitでクリア済みのゲームです。</li></ul>")],
      ["フォルダを直接消したとき", t("<p>{gone}になり、絞り込みの「要確認」で探せます。左下の「カタログの確認」で、まとめて外したり、自分で置いたフォルダを登録したりできます。</p>")],
      ["新しいバージョンに更新する", t("<ul><li>まず、新しいバージョンを自分でダウンロードします（zipなどは展開しなくて大丈夫です）。</li><li>右の詳細の「新しいバージョンを入れる…」でそのファイルを選びます。今のバージョンは残り、セーブデータは確認してからコピーします。</li></ul>")],
    ]],
    ["record", "chart", "記録とセーブ", [
      ["記録とメモ", t("<ul><li>右の「クリア記録を付ける」でクリア日・デス・タイム・動画・クリア画面を残せます。</li><li>「デス」にマウスを乗せると、全セーブデータを合わせた総デスが出ます。</li><li>メモは自動で保存します。作者名の横の人型アイコンを押すと、その作者の作品を一覧で見られます。まとめてダウンロードしたり、パックと同じようにカタログに表示したりもできます。</li></ul>")],
      ["統計とお知らせ", t("<ul><li>「統計」で、タイム・デス・クリアを年ごとに振り返れます。カレンダーの日付を押すと、その日に遊んだゲームが表示されます。</li><li>統計のタイムは、ゲーム内のタイムの合計です。読み取れないゲームは、クリア記録に書いたタイムか、総プレイ時間で数えます。カタログや統計のタイムにマウスを乗せると、総プレイ時間（起動していた時間）が出ます。</li><li>右上のベルに、カタログのゲームの更新、登録した作者・タグの新作、Cherry Shelfの新しいバージョンが届きます。作者は、作者の一覧画面からも登録できます。</li></ul>")],
      ["セーブデータ", t("<ul><li>起動前と終了後に、セーブデータを自動でバックアップします。右の詳細の「セーブデータ」から、好きな時点に戻せます。</li><li>保存先のフォルダ名がほかのゲームと重なるゲーム（GameMaker Studio製）は、最初に起動するときに、専用の保存先に分けるか選べます。</li></ul>")],
      ["スクリーンショット", t("<ul><li>ゲーム中に{key}で撮影します（設定で変更可）。最初の1枚がサムネイルになります。</li><li>画像を右クリックすると、好きな範囲を16:9に切り抜いて{yt}に保存したり、削除したりできます。</li></ul>")],
      ["OBS用オーバーレイ", t("<p>設定の「ゲーム中」にある「OBS用オーバーレイ」を開き、ボタンをOBSの画面へドラッグすると、遊んでいるゲームの名前・デス・タイム・今日の日付を配信画面に表示できます。</p>")],
    ]],
    ["df", "cherry", "Delicious Fruit", [
      ["一覧と作品", t("<ul><li>左が一覧、右が選んだ作品です。{up}{down}で一覧を移動できます。</li><li>{heart}は評価（10点満点）、{star}は難易度（100点満点）。色は値の高さを表します。</li><li>オレンジは所持、緑はクリア済みです。</li></ul>")],
      ["絞り込みとランダム", t("<p>{filter}で絞り込み、{dice}でランダム。ランダムの条件は次回も使います。</p>")],
      ["ダウンロード", t("<p>{fa}に保存されたファイルを選べます。直リンクはダウンロード・展開（zip / rar / 7z）・登録まで自動です。</p>")],
    ]],
    ["etc", "settings", "そのほか", [
      ["キーボード", t("<ul><li>{ctrl}+<kbd>F</kbd> 検索</li><li>{ctrl}+<kbd>R</kbd> ランダム</li><li>{ctrl}+<kbd>A</kbd> カタログを全選択</li><li><kbd>Esc</kbd> 閉じる・選択解除</li></ul>")],
      ["見た目", t("<p>設定の「見た目」で色・壁紙・枠の濃さを変えられます。枠を透かすと、ガラス風（後ろの壁紙をぼかす）にもできます。</p>")],
      ["言語", t("<p>設定の「アカウントとアプリ」で日本語・英語を切り替えられます。</p>")],
    ]],
  ];
  splitPage($("#help-body"), "help", pages.map(([k, ico, title, parts]) => [k, ico, T(title), parts.map(([h, body]) => `<div class="card help-card"><h3>${T(h)}</h3>${body}</div>`).join("")]));
}

// ---------------------------------------------------------------- global input
/** Files dropped on the window. Where they were let go says what becomes of them (dropPlace). */
async function onDrop(paths) {
  const place = S.dropAt || {}, view = currentView();
  S.dropAt = null;
  if (place.row) takeFile(place.row, paths);
  else if (place.update) place.update(paths[0]);
  else if (place.rows) return;
  else if (startupOpen()) {
    const exes = paths.filter((p) => /\.(exe|ahk|bat|cmd|lnk)$/i.test(p));
    if (!exes.length) { toast("exeかahkをドロップしてください", "error"); return; }
    const apps = [...(S.state?.settings.startup_apps || [])];
    exes.forEach((p) => { if (!apps.some((a) => a.path.toLowerCase() === p.toLowerCase())) apps.push({ path: p, args: "", enabled: true }); });
    await api("save_settings", { startup_apps: apps });
    await refreshState();
    S.startupPaint?.();
    toast(T("起動セットに{n}件追加しました", { n: exes.length }), "ok");
  } else if (view === "catalog") {
    addPaths(paths);
  }
}
const listOpen = (el) => { try { return !!el?.matches(":open"); } catch (_) { return false; } };  // (an older WebView2 does not know :open)
function dropLabel() {
  const view = currentView();
  return startupOpen() ? "ドロップして起動セットに追加" : $("#up-file") ? "ドロップして新しいバージョンとして入れる" : view === "catalog" ? "ドロップしてカタログに登録" : "";
}
/** The rows of games a file can be dropped on: those of the open dialog. */
const takeRows = () => $$("#modal-body [data-take]");
/** What would happen to a file let go here. */
function dropPlace(e) {
  if (overOpen()) return { rows: true };
  if (takeRows().length) return { rows: true, row: e.target.closest?.("[data-take]") };
  if ($("#up-file")) return { update: $("#up-file").drop_ };
  const box = $("#drop-new"), r = !box.hidden && box.getBoundingClientRect();
  return r && e.clientX >= r.left && e.clientY >= r.top ? { update: (path) => openUpdate(S.selected, path), side: true } : {};
}
/** While a file is dragged over the window: the places for it. In the catalog the open game has one of its own, for a new version. */
function showDrop(on) {
  const all = $("#drop-overlay"), side = $("#drop-new"), rows = on ? takeRows() : [];
  $$(".for-drop").forEach((el) => el.classList.remove("for-drop", "over"));
  all.hidden = side.hidden = true; all.style.right = "";
  if (!on || overOpen()) return;
  if (rows.length) { rows.forEach((el) => el.classList.add("for-drop")); return; }
  if (!dropLabel()) return;
  $("#drop-text").textContent = T(dropLabel()); all.hidden = false;
  const o = S.owned.find((x) => x.id === S.selected), r = $("#catalog-detail").getBoundingClientRect();
  if (currentView() !== "catalog" || !$("#modal").hidden || !o?.exists || o.opens || o.flash || !r.width) return;
  $("#drop-new-text").textContent = T("「{name}」の新しいバージョンを入れる", { name: o.df_name || o.title });
  Object.assign(side.style, { left: `${r.left}px`, top: `${r.top}px`, width: `${r.width}px`, height: `${r.height}px` });
  all.style.right = `${innerWidth - r.left + 10}px`; side.hidden = false;
}
function initInput() {
  let pressed = null;
  document.addEventListener("mousedown", (e) => { pressed = e.target; }, true);
  document.addEventListener("click", (e) => {
    if (!e.target.closest("#ctx, #ctx-sub")) hideCtx();
    if (!$("#news").hidden && e.target.isConnected && !e.target.closest("#news, #bell")) closeNews();
    // a press that began inside (selecting text) and ended outside does not close the dialog
    if (e.target.closest("[data-close]") || (e.target === $("#modal") && pressed === e.target)) closeModal();
  });
  document.addEventListener("contextmenu", (e) => {
    if (!e.target.closest("input, textarea, .selectable, .comment, .reader") && !e.defaultPrevented) e.preventDefault();
  });
  $("#lightbox").onclick = closeLightbox;
  document.addEventListener("keydown", (e) => {
    const typing = e.target.closest("input, textarea, select");
    if (e.key === "Escape") {
      if (overOpen()) { overOpen().leave_(); return; }
      if (listOpen(e.target.closest("select"))) return;  // it closes its list, not the dialog around it
      if (!$("#ctx").hidden) hideCtx();
      else if (!$("#news").hidden) closeNews();
      else if (!$("#lightbox").hidden && ($("#modal").hidden || $("#lightbox").classList.contains("over"))) closeLightbox();
      else if (!$("#modal").hidden) closeModal();
      else if (S.picked.size) { S.picked.clear(); renderPicks(); }
    }
    if (e.ctrlKey && e.key.toLowerCase() === "f") {
      e.preventDefault();
      if (currentView() === "df") $("#df-q").focus();
      else if (currentView() === "catalog") $("#catalog-q").focus();
    }
    if (e.ctrlKey && e.key.toLowerCase() === "r") { e.preventDefault(); if ($("#modal").hidden) openRandom(); }
    if (e.ctrlKey && e.key.toLowerCase() === "a" && !typing && currentView() === "catalog") {
      e.preventDefault(); (S.visible || []).forEach((id) => S.picked.add(id)); renderPicks();
    }
    if (!typing && currentView() === "df" && (e.key === "ArrowDown" || e.key === "ArrowUp") && $("#modal").hidden) {
      e.preventDefault();
      const ids = S.df.games.map((g) => g.id);
      if (!ids.length) return;
      const i = ids.indexOf(S.df.sel);
      const next = ids[Math.max(0, Math.min(ids.length - 1, i < 0 ? 0 : i + (e.key === "ArrowDown" ? 1 : -1)))];
      openGame(next, { from: "df" });
      $(`#df-rows .drow[data-id="${next}"]`)?.scrollIntoView({ block: "nearest" });
    }
  });
  // Files dropped from Explorer: the page accepts the drag; Python receives the drop with the
  // full paths (main.py). Internal drags (games onto folders) never reach Python.
  const isFiles = (e) => e.dataTransfer && [...e.dataTransfer.types].includes("Files");
  let depth = 0;
  document.addEventListener("dragenter", (e) => {
    if (isFiles(e) && !depth++) showDrop(true);
  });
  let over = null;
  document.addEventListener("dragover", (e) => { if (isFiles(e)) {
      const place = dropPlace(e);
      e.preventDefault(); e.dataTransfer.dropEffect = place.rows ? (place.row ? "copy" : "none") : dropLabel() ? "copy" : "none";
      if (place.row !== over) { over?.classList.remove("over"); over = place.row; over?.classList.add("over"); }
      $("#drop-new").classList.toggle("over", !!place.side); $("#drop-overlay").classList.toggle("over", !place.side);
    }
    // a link let go on this window would open in place of the app
    else if (e.dataTransfer.types.includes("text/uri-list") && !e.target.closest?.("input, textarea")) { e.preventDefault(); e.dataTransfer.dropEffect = "none"; } });
  document.addEventListener("dragleave", (e) => { if (isFiles(e) && --depth <= 0) { depth = 0; showDrop(false); } });
  document.addEventListener("drop", (e) => { if (isFiles(e)) { e.preventDefault(); S.dropAt = dropPlace(e); } depth = 0; showDrop(false); }, true);
}

function initCatalog() {
  menuButton($("#btn-add"), [
    { label: "フォルダを選ぶ", icon: "folder", action: async () => addPaths(await api("choose_folders", true)) },
    { label: "圧縮ファイルを選ぶ", icon: "file", action: async () => addPaths(await api("choose_archives")) },
    { label: "exe以外のファイルを選ぶ", icon: "file", action: async () => addPaths(await api("choose_files")) },
    { label: "URLを登録", icon: "link", action: addUrl }]);
  $("#btn-check").onclick = checkCatalog;
  menuButton($("#btn-add-group"), () => [{ label: "タグを作る", icon: "tag", action: () => editGroup() }, { label: "グループを作る", icon: "plus", action: () => editGroup(null, { set: [] }) }]);
  $("#catalog-q").addEventListener("input", renderCatalog);
  $("#catalog-sort").value = prefs.catalogSort;
  $("#catalog-sort").onchange = (e) => { prefs.catalogSort = e.target.value; savePrefs(); sortCatalog(); };
  dirButton($("#catalog-dir"), "catalogDir", sortCatalog);
  viewButton($("#catalog-view"), "catalogView", renderCatalog);
  $("#btn-tree").onclick = () => setCatalogMode(prefs.catalogMode === "tree" ? "list" : "tree");
  $("#catalog-filter-btn").onclick = () => { prefs.catalogFiltersOpen = !prefs.catalogFiltersOpen; savePrefs(); paintCatalogFilters(); };
  initCatalogFilters();
  paintCatalogFilters();
  $("#btn-startup").onclick = openStartup;
  $("#btn-startup-run").onclick = runStartup;
  renderCatalogChips();
  emptyDetail();
}

/** The rows on screen slide to their new places when the order changes; the others are simply there. */
function sortCatalog() {
  const list = $("#catalog-list"), rows = new Map($$(".drow", list).map((el) => [Number(el.dataset.id), el])), order = catalogItems().map((o) => o.id);
  if (order.length !== rows.size || order.some((id) => !rows.has(id))) return renderCatalog();
  const before = new Map([...rows.values()].map((el) => [el.dataset.id, el.getBoundingClientRect()]));
  S.visible = order;
  list.append(...order.map((id) => rows.get(id)));  // the same rows: nothing is drawn or loaded again
  if (calm()) return;
  const box = list.getBoundingClientRect(), seen = (r) => r.bottom > box.top && r.top < box.bottom;
  const moves = $$(".drow", list).map((el) => { el.style.animation = "none"; return [el, before.get(el.dataset.id), el.getBoundingClientRect()]; });
  for (const [el, a, b] of moves) {
    if (!a || !(seen(a) || seen(b))) continue;
    const far = box.height, dx = a.left - b.left, dy = Math.max(-far, Math.min(far, a.top - b.top));
    if (dx || dy) el.animate([{ transform: `translate(${dx}px, ${dy}px)` }, { transform: "none" }], { duration: 320, easing: "cubic-bezier(.2, .8, .2, 1)" });
  }
}
/** What has just been shown comes up from below, once. */
function arrive(box) {
  clearTimeout(box.settled_);
  box.settled_ = setTimeout(() => box.classList.remove("fresh"), 600);
}
/** A picture in so few points (across, down) that no shape of it is left, spread over the canvas. */
function toneOf(canvas, img, across, down) {
  const g = canvas.getContext("2d"), small = document.createElement("canvas"), s = small.getContext("2d");
  small.width = across; small.height = down;
  s.imageSmoothingQuality = g.imageSmoothingQuality = "high"; s.filter = "saturate(2.2) brightness(1.25)";
  s.drawImage(img, 0, 0, across, down);
  g.drawImage(small, 0, 0, canvas.width, canvas.height);
}
/** The colours of a picture, faintly behind its whole page: a drawing of a few points, stretched. */
function tone(box, url) {
  if (!url) return;
  const hold = document.createElement("div"), c = document.createElement("canvas"), img = new Image();
  const w = c.width = 24, h = c.height = 18;
  hold.className = "tone"; hold.append(c);
  img.onload = () => {
    const g = c.getContext("2d"), down = g.createLinearGradient(0, 0, 0, h), side = g.createLinearGradient(w - 2, 0, w, 0);
    toneOf(c, img, 6, 5);
    g.globalCompositeOperation = "destination-in";
    down.addColorStop(0, "#000"); down.addColorStop(1, "rgba(0, 0, 0, .6)");
    g.fillStyle = down; g.fillRect(0, 0, w, h);
    if (!box.classList.contains("detail")) return;
    side.addColorStop(0, "#000"); side.addColorStop(1, "transparent");  // no hard edge at the scrollbar's strip
    g.fillStyle = side; g.fillRect(0, 0, w, h);
  };
  img.src = url;
  box.prepend(hold);
}

// ---------------------------------------------------------------- start
async function start() {
  fillIcons();
  $("#sync-spin").innerHTML = SPIN_SVG;
  initWindow();
  initTips();
  initNav();
  initInput();
  new ResizeObserver(() => fitHead()).observe($("#catalog-detail"));
  new ResizeObserver(([e]) => e.target.style.setProperty("--detail-h", `${e.target.clientHeight}px`)).observe($("#catalog-detail"));  // for tone()
  initTitleTools();
  initCatalog();
  initDf();
  setCatalogMode(prefs.catalogMode);
  await refreshState();
  await refreshCatalog();
  ensureWallpaper();
  sendObsTheme();
  api("set_ui_bg", resolveTheme(loadTheme()).chrome).catch(() => {});
  api("password_asked").then((ask) => ask && onPassword(ask), () => {});
  api("sync", true).catch(() => {});
  api("backup_auto", uiState()).catch(() => {});
  api("wiki_check", false).catch(() => {});
  api("app_update_check", false).catch(() => {});
  setInterval(() => api("wiki_check", false).catch(() => {}), 30 * 60 * 1000);
}
start();
