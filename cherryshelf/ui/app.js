"use strict";
/* Cherry Shelf page script. Everything that touches files or the network goes through window.pywebview.api. */

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const icon = (name) => ICONS[name] || "";
const fillIcons = (root = document) => $$("[data-icon]", root).forEach((el) => { if (!el.firstChild) el.innerHTML = icon(el.dataset.icon); });
const FA_NAME = "Fangame Archive (Kureist)";
const ytIcon = () => `<span class="yt-logo">${icon("youtube")}</span>`;
/** Eight outline cherries in a ring, blinking in turn. */
const SPIN_SVG = (() => {
  const cherry = '<circle cx="0" cy="1.2" r="2.3"/><path d="M.7 -.1C1.2 -.8 1.9 -1.6 2.9 -2.3"/>';
  const items = Array.from({ length: 8 }, (_, k) => {
    const a = (k / 8) * Math.PI * 2 - Math.PI / 2;
    return `<g class="c" style="--k:${k}" transform="translate(${(12 + Math.cos(a) * 8.4).toFixed(2)} ${(12 + Math.sin(a) * 8.4).toFixed(2)})">${cherry}</g>`;
  }).join("");
  return `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1" stroke-linecap="round">${items}</svg>`;
})();
const spinner = (big = false) => `<span class="spinner${big ? " big" : ""}">${SPIN_SVG}</span>`;

// ---------------------------------------------------------------- formatting
const num = (n) => Number(n).toLocaleString("en-US");  // 31,289
const fmtDate = (s) => (s ? String(s).slice(0, 10).replaceAll("-", "/") : "—");
function fmtSize(bytes) {
  if (!bytes) return "—";
  const units = ["B", "KB", "MB", "GB"];
  let i = 0, v = Number(bytes);
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
  return `${v >= 100 || i === 0 ? Math.round(v) : v.toFixed(1)} ${units[i]}`;
}
function fmtDuration(sec) {
  sec = Number(sec || 0);
  if (sec < 60) return sec ? T("{n}秒", { n: sec }) : "—";
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60);
  return h ? T("{h}時間{m}分", { h, m }) : T("{m}分", { m });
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
const linkBadge = (kind) => kind === "direct" ? `<span class="badge direct">${icon("download")}直リンク</span>`
  : kind === "external" ? `<span class="badge external">${icon("external")}外部リンク</span>`
  : `<span class="badge none">リンクなし</span>`;
const MARK_LABEL = { clear: "クリア", favorite: "お気に入り", bookmark: "ブックマーク" };
const MARK_ICON = { clear: "check", favorite: "heart", bookmark: "bookmark" };
const markBadges = (marks = []) => marks.map((m) => `<span class="badge ${m}">${icon(MARK_ICON[m])}${MARK_LABEL[m]}</span>`).join("");
function thumbHtml(url, cls = "thumb", stock = false) {
  if (!url) return `<div class="${cls} none"></div>`;
  return `<div class="${cls}${stock ? " stock" : ""}"><img loading="lazy" src="${esc(url)}" alt="" onload="this.classList.add('loaded')" onerror="this.parentNode.classList.add('none'); this.remove()"></div>`;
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
async function api(name, ...args) {
  await ready;
  try {
    return await window.pywebview.api[name](...args);
  } catch (err) {
    const message = (err && (err.message || err.toString())) || "エラーが発生しました";
    toast(message.replace(/^Error:\s*/, ""), "error");
    throw err;
  }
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
  toast(`${T(label)}：${text.length > 60 ? text.slice(0, 60) + "…" : text}`, "ok");
}

// ---------------------------------------------------------------- state
const DF_FILTER_DEFAULT = { scope: "all", clear: "any", download: "", rating_min: "", rating_max: "", difficulty_min: "", difficulty_max: "", tag: "" };
const RANDOM_DEFAULT = { scope: "all", clear: "any", rating_min: "", rating_max: "", difficulty_min: "", difficulty_max: "", download: "" };
const prefs = Object.assign({
  catalogSort: "added", catalogDir: "desc", catalogFilter: "all", catalogMode: "list", catalogView: "list", dfView: "list",
  dfSort: "date", dfDir: "desc", dfFilters: { ...DF_FILTER_DEFAULT }, dfFiltersOpen: false, random: { ...RANDOM_DEFAULT },
}, JSON.parse(localStorage.getItem("cs-prefs") || "{}"));
prefs.dfFilters = { ...DF_FILTER_DEFAULT, ...prefs.dfFilters };
prefs.random = { ...RANDOM_DEFAULT, ...prefs.random };
if (["cleared", "uncleared"].includes(prefs.catalogFilter)) prefs.catalogFilter = "all";  // moved to the folder column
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
function show(view) {
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${view}`));
  $$(".nav").forEach((n) => n.classList.toggle("active", n.dataset.view === view));
  hideCtx();
  if (view === "df" && !S.df.games.length) loadDf();
  if (view === "settings") renderSettings();
  if (view === "help") renderHelp();
  if (view === "stats") renderStats();
  if (view === "admin") renderAdmin();
}
function initNav() {
  $$(".nav").forEach((btn) => btn.addEventListener("click", () => show(btn.dataset.view)));
}

// ---------------------------------------------------------------- context menu
function showCtx(x, y, items, { right = null } = {}) {
  const box = $("#ctx");
  box.innerHTML = "";
  box.style.animation = "none"; void box.offsetWidth; box.style.animation = "";
  for (const item of items) {
    if (!item) continue;
    if (item.sep) { if (box.lastChild && !box.lastChild.classList.contains("ctx-sep")) box.insertAdjacentHTML("beforeend", `<div class="ctx-sep"></div>`); continue; }
    if (item.head) { box.insertAdjacentHTML("beforeend", `<div class="ctx-head">${esc(item.head)}</div>`); continue; }
    const btn = document.createElement("button");
    btn.className = `ctx-item${item.on ? " on" : ""}${item.danger ? " danger" : ""}`;
    btn.disabled = !!item.disabled;
    const ic = item.swatch ? `<span style="display:block;width:12px;height:12px;border-radius:4px;background:${esc(item.swatch)}"></span>`
      : item.icon === "youtube" ? ytIcon() : icon(item.icon);
    btn.innerHTML = `<span>${ic}</span><span>${esc(item.label)}</span>`;
    btn.onclick = () => { hideCtx(); item.action && item.action(); };
    box.append(btn);
  }
  if (box.lastChild?.classList.contains("ctx-sep")) box.lastChild.remove();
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
}
const hideCtx = () => { $("#ctx").hidden = true; };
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
function openModal(title, body, foot = "", cls = "") {
  $("#modal-title").textContent = title;
  $("#modal-body").innerHTML = body;
  $("#modal-foot").innerHTML = foot;
  $("#modal-box").className = `modal-box ${cls}`;
  $("#modal").hidden = false;
  fillIcons($("#modal"));
  return $("#modal-body");
}
const closeModal = () => { $("#modal").hidden = true; $("#modal-body").innerHTML = ""; };
/** danger: something is lost for good. Steps that can be taken back ask without the red. */
function confirmModal(title, html, okLabel = "OK", danger = false) {
  return new Promise((resolve) => {
    openModal(title, danger ? `<div class="warn-box">${icon("warn")}<div>${html}</div></div>` : `<div style="line-height:1.7">${html}</div>`,
      `<span></span><div style="display:flex;gap:8px"><button class="btn" id="cf-no">キャンセル</button><button class="btn ${danger ? "danger solid" : "primary"}" id="cf-yes">${esc(okLabel)}</button></div>`, "narrow");
    $("#cf-no").onclick = () => { closeModal(); resolve(false); };
    $("#cf-yes").onclick = () => { closeModal(); resolve(true); };
  });
}

// ---------------------------------------------------------------- review
/* Write a review here, then open Delicious Fruit's page with its form filled in. Delicious Fruit
   only takes a review with its captcha, so sending stays on its page. The draft is kept. */
async function openReview(gameId, name) {
  const loggedIn = !!(S.state && S.state.account);
  openModal("評価・レビュー", `<div class="hint">読み込み中…</div>`, "", "wide");
  const d = await api("review_draft", gameId).catch(() => ({ rating: null, difficulty: null, comment: "", tags: "", source: "new" }));
  const from = { draft: "保存した下書きを開きました。", posted: "Delicious Fruitに投稿済みのレビューを読み込みました。", new: "" }[d.source] || "";
  const slider = (id, label, min, max, step, value, unit) => `
    <div class="rv-row"><span class="rv-label">${label}</span>
      <label class="rv-none"><input type="checkbox" id="${id}-none"${value == null ? " checked" : ""}>つけない</label>
      <input type="range" id="${id}" min="${min}" max="${max}" step="${step}" value="${value ?? (min + max) / 2}"${value == null ? " disabled" : ""}>
      <b class="rv-val" id="${id}-val"></b><span class="hint">${unit}</span></div>`;
  openModal(`評価・レビュー：${name || ""}`, `
    ${from ? `<div class="hint" style="margin-bottom:8px">${from}</div>` : ""}
    ${slider("rv-rating", "評価", 0, 10, 0.1, d.rating, "/ 10")}
    ${slider("rv-diff", "難易度", 0, 100, 1, d.difficulty, "/ 100")}
    <div class="field" style="border:0"><span class="label">コメント</span>
      <textarea id="rv-comment" rows="9" maxlength="50000" placeholder="遊んだ感想を書きます">${esc(d.comment || "")}</textarea></div>
    <div class="field" style="border:0"><span class="label">タグ</span>
      <input type="text" id="rv-tags" list="tag-list" value="${esc(d.tags || "")}" placeholder="スペースで区切る（1つ30文字まで、10個まで）"></div>
    <div class="note-box">${icon("info")}<div>「Delicious Fruitで投稿」を押すと、Delicious Fruitの作品ページがこの内容を入力した状態で開きます。
      Delicious Fruit側でCAPTCHA（ロボットでない確認）を済ませてから、そのページの送信ボタンを押してください。書いた内容は下書きとして残ります。
      ${loggedIn ? "" : "<br><b>Delicious Fruitにログインしていません。</b>開いたページでログインすると書けます。"}</div></div>`,
    `<button class="link-btn" id="rv-clear">下書きを消す</button>
     <div style="display:flex;gap:8px"><button class="btn" id="rv-cancel">閉じる</button><button class="btn" id="rv-save">下書き保存</button>
     <button class="btn primary" id="rv-send">${icon("external")}Delicious Fruitで投稿</button></div>`, "wide");
  const paint = (id, digits) => { const on = !$(`#${id}-none`).checked; $(`#${id}`).disabled = !on; $(`#${id}-val`).textContent = on ? Number($(`#${id}`).value).toFixed(digits) : "—"; };
  for (const [id, digits] of [["rv-rating", 1], ["rv-diff", 0]]) {
    $(`#${id}`).oninput = () => paint(id, digits);
    $(`#${id}-none`).onchange = () => paint(id, digits);
    paint(id, digits);
  }
  const read = () => ({
    rating: $("#rv-rating-none").checked ? null : Number($("#rv-rating").value),
    difficulty: $("#rv-diff-none").checked ? null : Number($("#rv-diff").value),
    comment: $("#rv-comment").value, tags: $("#rv-tags").value.trim(),
  });
  $("#rv-cancel").onclick = closeModal;
  $("#rv-save").onclick = async () => { await api("save_review_draft", gameId, read()); toast("下書きを保存しました", "ok"); closeModal(); };
  $("#rv-clear").onclick = async () => {
    if (!(await confirmModal("下書きを消す", "このゲームのレビューの下書きを消します。Delicious Fruitに投稿済みのレビューは消えません。", "消す", true))) return;
    await api("save_review_draft", gameId, null);
    toast("下書きを消しました", "ok");
  };
  $("#rv-send").onclick = async () => { await api("review_on_df", gameId, read()); closeModal(); toast("Delicious Fruitのページを開きました。CAPTCHAを済ませて送信してください。", "ok"); };
}

// ---------------------------------------------------------------- lightbox
function openLightbox(url, actions) {
  const lb = $("#lightbox");
  $("img", lb).src = url;
  $(".lb-actions", lb).innerHTML = actions.map((a, i) => `<button class="btn" data-i="${i}">${icon(a.icon)}${esc(a.label)}</button>`).join("");
  $(".lb-actions", lb).onclick = (e) => {
    e.stopPropagation();
    const i = e.target.closest("button")?.dataset.i;
    if (i != null) actions[Number(i)].action();
  };
  lb.hidden = false;
}
const webImageActions = (url, name) => [
  { icon: "copy", label: "画像をコピー", action: () => imageAction("copy", url, name) },
  { icon: "save", label: "保存", action: () => imageAction("save", url, name) },
  { icon: "link", label: "URLをコピー", action: () => imageAction("url", url, name) },
];
async function imageAction(kind, url, name) {
  if (kind === "copy") { await api("copy_image", url); toast("画像をコピーしました", "ok"); }
  if (kind === "save") { const path = await api("save_image", url, name || "screenshot"); if (path) toast(`保存しました：${path}`, "ok"); }
  if (kind === "url") copyText(url, "URLをコピーしました");
}

// ---------------------------------------------------------------- background tasks (sync, download, register)
function taskCard(id, text, progress = null, cancel = null) {
  let card = S.tasks[id];
  if (!card) {
    card = document.createElement("div");
    card.className = "task";
    card.innerHTML = `<div class="task-row">${spinner()}<span class="task-text"></span></div><div class="bar"><div></div></div>`;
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
  const bar = $(".bar", card);
  bar.classList.toggle("indef", progress == null);
  if (progress != null) $("div", bar).style.width = `${Math.max(2, Math.min(100, progress * 100))}%`;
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
    case "account": onAccount(ev); break;
    case "shot": onShot(ev); break;
    case "thumbs": refreshCatalog(); break;
    case "played": refreshCatalog(); if (currentView() === "stats") renderStats(); break;
    case "marks_sent": toast(T("オフラインで付けた印{n}件をDelicious Fruitへ送りました", { n: ev.count }), "ok"); marksChanged(); break;
    case "mark_refused": toast(T("{name} の印はDelicious Fruitに受け付けられなかったため、元に戻しました：{message}", { name: ev.name, message: T(ev.message) }), "error"); marksChanged(); break;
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
  if (ev.downloaded) toast("入れた版はFangame Archiveに置かれていた版で、I Wanna Wikiにはこれより新しい版があります。カタログの「更新あり」から確認できます", "info");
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
async function refreshState() {
  S.state = await api("get_state");
  const st = S.state;
  $("#public-back").hidden = !(st.direct && S.publicView);
  st.direct = st.direct && !S.publicView;
  $("#nav-admin").hidden = !st.direct;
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
  $("#bell").addEventListener("click", openNews);
  $("#public-back").onclick = async () => { S.publicView = false; await refreshState(); show("admin"); };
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
    + (n ? `<br><b>${T("まだ送っていない印が{n}件あります。次に同じアカウントでログインしたときに送ります。", { n })}</b>` : "");
  if (await confirmModal("ログアウト", html, "ログアウト")) await api("df_logout");
}
function startLogin() {
  api("df_login");
  toast("開いたウィンドウでDelicious Fruitにログインしてください。済むと自動で閉じます。");
}
function onAccount(ev) {
  if (ev.state === "login") toast(T("{name} でログインしました", { name: ev.name }), "ok");
  if (ev.state === "synced") toast(T("Delicious Fruitのリストを取得しました（クリア {a}・お気に入り {b}・ブックマーク {c}）", { a: ev.counts.clear, b: ev.counts.favorite, c: ev.counts.bookmark }), "ok");
  if (ev.state === "expired") toast("Delicious Fruitのログインが切れました。もう一度ログインしてください。", "error");
  if (ev.state === "logout") toast("ログアウトしました");
  refreshState().then(() => {
    refreshCatalog();
    if (S.df.games.length) loadDf(S.df.page, true);
    if (S.game) openGame(S.game.id, { from: S.gameFrom, keep: true });
    if (currentView() === "settings") renderSettings();
  });
}

/** The catalog's picture of a game: own screenshots only, or (setting) the Delicious Fruit list's picture when there is none. */
const ownOnly = () => (prefs.catalogThumb || "df") === "own";
const catThumb = (o) => (o.thumb_own || !ownOnly() ? o.thumb || "" : "");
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
  const cleared = S.owned.filter((o) => (o.marks || []).includes("clear")).length;
  const total = S.owned.reduce((n, o) => n + (o.play_seconds || 0), 0);
  $("#side-stats").innerHTML = `<div><b>${S.owned.length}</b><span>所持</span></div><div><b>${cleared}</b><span>クリア</span></div><div><b>${total >= 3600 ? Math.floor(total / 3600) + "h" : Math.floor(total / 60) + "m"}</b><span>合計プレイ</span></div>`;
}

// ---------------------------------------------------------------- catalog
const GROUP_COLORS = ["#d7263d", "#ef7b45", "#e3a21a", "#3f9b5a", "#2a9d8f", "#3c6fd1", "#7b4fd1", "#c0479b", "#6b5a55", "#9aa0a6"];
const CATALOG_FILTERS = [
  ["all", "すべて"], ["unplayed", "未プレイ"], ["played", "プレイ済み"], ["noshot", "サムネ未撮影"], ["broken", "要確認"],
];

async function refreshCatalog() {
  const data = await api("list_owned");
  S.owned = data.items;
  S.groups = data.groups;
  for (const id of [...S.picked]) if (!S.owned.some((o) => o.id === id)) S.picked.delete(id);
  renderGroups();
  renderCatalog();
  renderSidebar();
  if (S.selected != null) {
    if (S.owned.some((o) => o.id === S.selected)) showOwnedDetail(S.selected, false);
    else { S.selected = null; emptyDetail(); }
  } else emptyDetail();
  if (prefs.catalogMode === "tree") loadTree(S.tree);
}
function emptyDetail() {
  const last = [...S.owned].filter((o) => o.last_played).sort((a, b) => String(b.last_played).localeCompare(String(a.last_played)))[0];
  if (last) { showOwnedDetail(last.id, false); return; }
  $("#catalog-detail").innerHTML = `<div class="empty-detail">${icon("shelf")}ゲームを選ぶと詳細を表示します</div>`;
}

function renderGroups() {
  const marked = (k) => S.owned.filter((o) => (o.marks || []).includes(k)).length;
  const rows = [
    { id: "all", name: "すべて", color: "var(--accent)", count: S.owned.length },
    { id: "updates", name: "更新あり", icon: "refresh", count: S.owned.filter((o) => o.update).length, hideEmpty: true },
    { id: "favorite", name: "お気に入り", icon: "heart", count: marked("favorite") },
    { id: "bookmark", name: "ブックマーク", icon: "bookmark", count: marked("bookmark") },
    { id: "cleared", name: "クリア", icon: "check", count: marked("clear") },
    { id: "uncleared", name: "未クリア", icon: "circle", count: S.owned.length - marked("clear"), always: true },
    { sep: true },
    ...S.groups,
    { id: "none", name: "未分類", color: "var(--line-strong)", count: S.owned.filter((o) => !o.group_id).length },
  ].filter((g) => !(g.hideEmpty && !g.count) && !(g.icon && !g.hideEmpty && !S.state?.account && (g.always ? !marked("clear") : !g.count)));
  $("#group-list").innerHTML = rows.map((g) => g.sep ? `<div class="group-sep"></div>` : `<div class="group${String(S.group) === String(g.id) ? " active" : ""}${g.icon ? ` smart ${g.id}` : ""}" data-id="${g.id}">
    ${g.icon ? `<span class="gi">${icon(g.icon)}</span>` : `<span class="swatch" style="background:${esc(g.color)}"></span>`}<span class="name">${esc(g.name)}</span><span class="n">${g.count}</span></div>`).join("");
  $$("#group-list .group").forEach((el) => {
    const id = el.dataset.id;
    el.onclick = () => { S.group = id; renderGroups(); renderCatalog(); };
    el.oncontextmenu = (e) => {
      e.preventDefault();
      if (SMART_GROUPS.includes(id)) return;
      groupMenu(e.clientX, e.clientY, S.groups.find((x) => String(x.id) === id));
    };
    if (!SMART_GROUPS.includes(id) || id === "none") {
      el.ondragover = (e) => { if (e.dataTransfer.types.includes("text/cs-owned")) { e.preventDefault(); e.dataTransfer.dropEffect = "move"; el.classList.add("drop-target"); } };
      el.ondragleave = () => el.classList.remove("drop-target");
      el.ondrop = async (e) => {
        el.classList.remove("drop-target");
        const ids = JSON.parse(e.dataTransfer.getData("text/cs-owned") || "[]");
        if (!ids.length) return;
        e.preventDefault();
        await moveToGroup(ids, id === "none" ? null : Number(id));
      };
    }
  });
}
const SMART_GROUPS = ["all", "none", "favorite", "bookmark", "cleared", "uncleared", "updates"];
function groupMenu(x, y, g) {
  showCtx(x, y, [
    { head: g.name },
    { label: "ゲームをまとめて入れる…", icon: "select", action: () => bulkGroup(g) },
    { label: "名前と色を変更", icon: "edit", action: () => editGroup(g) },
    { label: "上へ", icon: "up", action: async () => { await api("move_group", g.id, -1); refreshCatalog(); } },
    { label: "下へ", icon: "down", action: async () => { await api("move_group", g.id, 1); refreshCatalog(); } },
    { sep: true },
    { label: "フォルダを削除", icon: "trash", danger: true, action: async () => {
      if (await confirmModal("フォルダを削除", T("「{name}」を削除します。中のゲームは未分類に戻ります（ファイルは消えません）。", { name: esc(g.name) }), "削除", true)) {
        await api("delete_group", g.id); if (String(S.group) === String(g.id)) S.group = "all"; refreshCatalog();
      } } },
  ]);
}
async function moveToGroup(ids, groupId) {
  await api("set_group", ids, groupId);
  const g = S.groups.find((x) => x.id === groupId);
  toast(T("{n}件を「{name}」へ移しました", { n: ids.length, name: g ? g.name : T("未分類") }), "ok");
  S.picked.clear();
  refreshCatalog();
}

function editGroup(group = null) {
  let color = group?.color || GROUP_COLORS[S.groups.length % GROUP_COLORS.length];
  const body = openModal(group ? "フォルダを編集" : "フォルダを作る", `
    <div class="form-grid"><div>名前</div><input type="text" id="g-name" value="${esc(group?.name || "")}" placeholder="例：高難度">
    <div>色</div><div class="swatches">${GROUP_COLORS.map((c) => `<button class="swatch-btn${c === color ? " sel" : ""}" data-c="${c}" style="background:${c}"></button>`).join("")}
      <label class="swatch-btn custom${GROUP_COLORS.includes(color) ? "" : " sel"}" data-tip="好きな色" style="${GROUP_COLORS.includes(color) ? "" : `background:${color}`}"><input type="color" id="g-color" value="${color}"></label></div></div>`,
    `<span class="hint">ツール内だけの分類です</span><div style="display:flex;gap:8px"><button class="btn" data-close>キャンセル</button><button class="btn primary" id="g-ok">${group ? "保存" : "作成"}</button></div>`, "narrow");
  $$("button.swatch-btn", body).forEach((b) => b.onclick = () => { color = b.dataset.c; $$(".swatch-btn", body).forEach((x) => x.classList.toggle("sel", x === b)); });
  $("#g-color").oninput = (e) => {
    color = e.target.value;
    const lab = e.target.parentNode; lab.style.background = color;
    $$(".swatch-btn", body).forEach((x) => x.classList.toggle("sel", x === lab));
  };
  $("#g-name").focus();
  const ok = async () => {
    const name = $("#g-name").value;
    let id = group?.id;
    if (group) await api("update_group", group.id, name, color); else id = await api("add_group", name, color);
    closeModal();
    await refreshCatalog();
    if (!group && S.picked.size) moveToGroup([...S.picked], id);
  };
  $("#g-ok").onclick = ok;
  $("#g-name").onkeydown = (e) => { if (e.key === "Enter") ok(); };
}

/** Tick games in a searchable list; the ticked ones end up in the folder. */
function bulkGroup(g) {
  const inGroup = new Set(S.owned.filter((o) => o.group_id === g.id).map((o) => o.id));
  const chosen = new Set(inGroup);
  const groupOf = (o) => S.groups.find((x) => x.id === o.group_id);
  const body = openModal(T("「{name}」に入れるゲーム", { name: g.name }), `
    <div style="display:flex;gap:8px;margin-bottom:10px;align-items:center"><label class="search" style="flex:1"><span data-icon="search"></span><input type="search" id="bg-q" placeholder="検索"></label>
      <button class="btn small" id="bg-all">表示中をすべて選ぶ</button><button class="btn small" id="bg-none">すべて外す</button></div>
    <div class="pick-list" id="bg-list"></div>`,
    `<span class="hint" id="bg-n"></span><div style="display:flex;gap:8px"><button class="btn" data-close>キャンセル</button><button class="btn primary" id="bg-ok">保存</button></div>`, "narrow");
  const visible = () => { const q = $("#bg-q").value.trim().toLowerCase(); return S.owned.filter((o) => !q || `${o.df_name || o.title} ${(o.authors || []).join(" ")}`.toLowerCase().includes(q)); };
  const paint = () => {
    $("#bg-list").innerHTML = visible().map((o) => {
      const og = groupOf(o);
      return `<label class="pick-item"><input type="checkbox" data-id="${o.id}"${chosen.has(o.id) ? " checked" : ""}>${thumbHtml(catThumb(o), "thumb")}
        <span class="pt">${esc(o.df_name || o.title)}</span>${og && og.id !== g.id ? `<span class="pg"><i style="background:${esc(og.color)}"></i>${esc(og.name)}</span>` : ""}</label>`;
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
    if (add.length) await api("set_group", add, g.id);
    if (remove.length) await api("set_group", remove, null);
    closeModal();
    toast(T("「{name}」を更新しました（{n}件）", { name: g.name, n: chosen.size }), "ok");
    refreshCatalog();
  };
  paint();
  $("#bg-q").focus();
}

/** The rating and difficulty the catalog shows, filters and sorts by: Delicious Fruit's or the person's own. */
const myScores = () => prefs.catalogScore === "mine";
const scoresOf = (o) => (myScores() ? { r: o.my_rating, d: o.my_difficulty } : { r: o.rating, d: o.difficulty });
function catalogItems() {
  const q = $("#catalog-q").value.trim().toLowerCase();
  const f = prefs.catalogFilter;
  let items = S.owned.filter((o) => S.group === "all" || (S.group === "none" ? !o.group_id
    : S.group === "favorite" || S.group === "bookmark" ? (o.marks || []).includes(S.group)
    : S.group === "cleared" || S.group === "uncleared" ? (o.marks || []).includes("clear") === (S.group === "cleared")
    : S.group === "updates" ? !!o.update
    : String(o.group_id) === String(S.group)));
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
  const tag = (r.tag || "").trim().toLowerCase();
  if (tag) items = items.filter((o) => (o.tags || []).some((t) => String(t).toLowerCase() === tag));
  items = items.filter((o) => f === "all" || (f === "unplayed" && !o.launches) || (f === "played" && o.launches) || (f === "cleared" && cleared(o))
    || (f === "uncleared" && !cleared(o)) || (f === "noshot" && !o.thumb_own && ownOnly()) || (f === "broken" && (!o.exists || !o.exe_ok)));
  const key = prefs.catalogSort, dir = prefs.catalogDir === "asc" ? 1 : -1;
  const val = (o) => ({ added: o.added_at || "", title: (o.df_name || o.title || "").toLowerCase(), release: o.release || "", rating: scoresOf(o).r ?? -1, difficulty: scoresOf(o).d ?? -1,
    played: o.last_played || "", playtime: o.play_seconds || 0 })[key];
  return items.sort((a, b) => { const x = val(a), y = val(b); return (key === "release" && !x - !y) || (x < y ? -1 : x > y ? 1 : a.id - b.id) * dir; });
}

const CATALOG_RANGE_KEYS = { "cf-rmin": "rating_min", "cf-rmax": "rating_max", "cf-dmin": "difficulty_min", "cf-dmax": "difficulty_max", "cf-tag": "tag" };
function catalogFiltered() {
  const r = prefs.catalogRange || {};
  return prefs.catalogFilter !== "all" || Object.values(CATALOG_RANGE_KEYS).some((k) => r[k] !== "" && r[k] != null && !isEdge(k, r[k]));
}
function paintCatalogFilters() {
  $("#catalog-filters").hidden = !prefs.catalogFiltersOpen;
  $("#catalog-filter-btn").classList.toggle("on", !!prefs.catalogFiltersOpen);
  $("#catalog-filter-dot").hidden = !catalogFiltered();
  paintTags();
}
function initCatalogFilters() {
  prefs.catalogRange = prefs.catalogRange || {};
  let timer = 0;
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
    prefs.catalogRange = {}; prefs.catalogFilter = "all"; savePrefs();
    Object.entries(CATALOG_RANGE_KEYS).forEach(([el, key]) => { $(`#${el}`).value = rangeShow(key, ""); });
    renderCatalogChips(); paintCatalogFilters(); renderCatalog();
  };
}
function renderCatalogChips() {
  if (!ownOnly() && prefs.catalogFilter === "noshot") prefs.catalogFilter = "all";
  if ($("#catalog-filter-dot")) $("#catalog-filter-dot").hidden = !catalogFiltered();
  $("#catalog-chips").innerHTML = CATALOG_FILTERS.filter(([k]) => k !== "noshot" || ownOnly()).map(([k, label]) => `<button class="chip${prefs.catalogFilter === k ? " on" : ""}" data-k="${k}">${label}</button>`).join("");
  $$("#catalog-chips .chip").forEach((c) => c.onclick = () => { prefs.catalogFilter = c.dataset.k; savePrefs(); renderCatalogChips(); renderCatalog(); });
}

/** A game in the picture view: the picture with its name on it, and a tick when it is cleared. */
const tileHtml = (thumb, name, cleared) => `${thumbHtml(thumb)}${cleared ? `<span class="tile-clear">${icon("check")}</span>` : ""}<div class="tile-name"><span class="t">${esc(name)}</span></div>`;

function renderCatalog() {
  const items = catalogItems();
  S.visible = items.map((o) => o.id);
  $("#catalog-count").textContent = T("{n}作品", { n: `${items.length === S.owned.length ? "" : `${items.length} / `}${S.owned.length}` });
  const groupOf = (id) => S.groups.find((g) => g.id === id);
  const tiles = prefs.catalogView === "tiles" && items.length > 0;
  $("#catalog-list").classList.toggle("tiles", tiles);
  $("#catalog-list").innerHTML = items.length ? items.map((o, i) => {
    const g = groupOf(o.group_id);
    const cleared = (o.marks || []).includes("clear");
    const warn = !o.exists ? `<span class="badge bad">フォルダなし</span>` : !o.exe_ok ? `<span class="badge warn">exe未設定</span>`
      : o.update ? `<span class="badge upd">${icon("refresh")}更新あり</span>` : "";
    const sc = scoresOf(o);
    const head = `<div class="drow crow${cleared ? " cleared" : ""}${S.selected === o.id ? " sel" : ""}${S.picked.has(o.id) ? " picked" : ""}" data-id="${o.id}" draggable="true" style="--i:${i};--gc:${g ? esc(g.color) : "transparent"}">`;
    if (tiles) return `${head}${tileHtml(catThumb(o), o.df_name || o.title, cleared)}${warn}
      <button class="btn play play-mini" data-play="${o.id}" data-tip="起動"${o.exe_ok ? "" : " disabled"}>${icon("play")}</button></div>`;
    return `${head}
      ${thumbHtml(catThumb(o), "thumb")}
      <div class="info"><div class="name"><span class="t">${esc(o.df_name || o.title)}</span></div>
        <div class="by">${esc((o.authors || []).join(", ")) || (o.df_id ? "&nbsp;" : T("Delicious Fruit未紐づけ"))}</div>
        <div class="line">${heart(sc.r)}${star(sc.d)}<span class="ptime">${o.launches ? fmtDuration(o.play_seconds) : "未プレイ"}</span>${warn}</div></div>
      <button class="btn play play-mini" data-play="${o.id}" data-tip="起動"${o.exe_ok ? "" : " disabled"}>${icon("play")}</button>
    </div>`;
  }).join("") : `<div class="empty">${S.owned.length ? "条件に合うゲームがありません" : "まだゲームがありません。<br>「ゲームを追加」かフォルダのドラッグ＆ドロップで登録できます。"}</div>`;

  $$("#catalog-list .drow").forEach((el) => {
    const id = Number(el.dataset.id);
    el.onclick = (e) => {
      if (e.target.closest("[data-play]")) return;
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
  $$("#catalog-list [data-play]").forEach((b) => b.onclick = (e) => { e.stopPropagation(); launch(Number(b.dataset.play)); });
  renderPicks();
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
  $$("#catalog-list .drow").forEach((el) => el.classList.toggle("picked", S.picked.has(Number(el.dataset.id))));
  const bar = $("#selbar");
  if (!S.picked.size) { bar.hidden = true; return; }
  bar.hidden = false;
  bar.innerHTML = `<b>${T("{n}件を選択中", { n: S.picked.size })}</b><button class="btn small" id="sb-move">${icon("folder")}フォルダへ</button>
    <button class="btn small" id="sb-remove">${icon("trash")}カタログから外す</button><button class="icon-btn small" id="sb-clear" data-tip="選択を解除" style="color:inherit">${icon("close")}</button>`;
  menuButton($("#sb-move"), () => groupTargets([...S.picked]));
  $("#sb-remove").onclick = () => removeOwned([...S.picked]);
  $("#sb-clear").onclick = () => { S.picked.clear(); renderPicks(); };
}
const groupTargets = (ids) => [
  { head: "移動先" },
  ...S.groups.map((g) => ({ label: g.name, swatch: g.color, action: () => moveToGroup(ids, g.id) })),
  { label: "未分類", icon: "close", action: () => moveToGroup(ids, null) },
  { sep: true },
  { label: "新しいフォルダを作って入れる", icon: "plus", action: () => { S.picked = new Set(ids); editGroup(); } },
];

function ownedMenu(x, y, id) {
  const o = S.owned.find((it) => it.id === id);
  if (!o) return;
  const ids = S.picked.size > 1 && S.picked.has(id) ? [...S.picked] : [id];
  const one = ids.length === 1;
  const title = o.df_name || o.title;
  showCtx(x, y, [
    { head: one ? title : T("{n}件を選択中", { n: ids.length }) },
    one && { label: "起動", icon: "play", disabled: !o.exe_ok, action: () => launch(id) },
    one && { label: "フォルダを開く", icon: "folder", action: () => api("open_folder", id, "") },
    one && o.df_id && { label: "Delicious Fruitの作品ページ", icon: "cherry", action: () => openGame(o.df_id, { from: "catalog" }) },
    one && { label: "YouTubeで検索", icon: "youtube", action: () => api("youtube_search", title) },
    one && { label: "スクショのフォルダ", icon: "camera", action: () => api("open_shots", id, "") },
    one && { label: "クリア記録…", icon: "check", action: async () => openRecord(id, await api("owned_detail", id)) },
    one && (o.authors || []).length && { label: "この作者の作品", icon: "user", action: () => openAuthor(o.authors[0]) },
    one && o.exists && { label: "新しい版を入れる…", icon: "download", action: () => openUpdate(id) },
    one && o.exists && o.exe_ok && { label: "セーブデータ", icon: "save", action: () => openSaves(id, title) },
    { sep: true },
    one && { label: "タイトルをコピー", icon: "copy", action: () => copyText(title) },
    one && (o.authors || []).length && { label: "作者をコピー", icon: "user", action: () => copyText(o.authors.join(", ")) },
    { sep: true },
    ...groupTargets(ids),
    { sep: true },
    { label: "カタログから外す", icon: "trash", danger: true, action: () => removeOwned(ids) },
  ]);
}

/* Installing a new version: the person downloads it (wiki links are mostly MediaFire, Google Drive,
   MEGA...), then picks the archive or folder here. The tool unpacks it next to the old version (which
   stays), shows the save files it would copy, and only then puts it in place. */
async function openUpdate(id) {
  const o = S.owned.find((it) => it.id === id);
  if (!o) return;
  const name = o.df_name || o.title;
  let token = null;
  const cancel = () => { if (token) api("update_cancel", token).catch(() => {}); token = null; closeModal(); };
  const first = () => {
    openModal(T("新しい版を入れる：{name}", { name }), `
      <div style="line-height:1.75">ダウンロードした新しい版の圧縮ファイル（zip・rar・7z など）か、展開したフォルダを選んでください。
      <ul class="plain-list"><li>新しい版は今の版の隣に別のフォルダとして入ります。今の版のフォルダはそのまま残ります。</li>
      <li>今の版のセーブデータを探して、新しい版へコピーします（コピーする前に一覧を確認できます）。</li>
      <li>コピーするセーブは、先にCherry Shelfのdata\\save-backupsフォルダにもバックアップします。</li></ul></div>`,
      `<span></span><div style="display:flex;gap:8px"><button class="btn" id="up-no">キャンセル</button>
       <button class="btn" id="up-dir">${icon("folder")}フォルダを選ぶ</button><button class="btn primary" id="up-file">${icon("file")}圧縮ファイルを選ぶ</button></div>`, "wide");
    $("#up-no").onclick = cancel;
    $("#up-dir").onclick = () => pick(true);
    $("#up-file").onclick = () => pick(false);
  };
  const pick = async (folder) => {
    const path = await api("choose_update_source", folder);
    if (!path) return;
    $("#modal-body").innerHTML = `<div class="hint">展開して中身を調べています…</div>`;
    $("#modal-foot").innerHTML = "";
    let plan;
    try { plan = await api("update_prepare", id, path); }
    catch (_) { first(); return; }
    token = plan.token;
    review(plan);
  };
  const review = (plan) => {
    const why = { written: "遊んだ後に書き込まれた", name: "名前がセーブらしい" };
    const rows = plan.saves.map((f, i) => `<label class="save-row"><input type="checkbox" data-i="${i}"${f.why === "written" || !f.exists ? " checked" : ""}>
      <span class="nm" data-no-i18n>${esc(f.path)}</span><span class="hint">${why[f.why] || ""}${f.exists ? T("・新しい版の同名ファイルを置き換え") : ""}</span><span class="hint sz">${fmtSize(f.size)}</span></label>`).join("");
    openModal(T("新しい版を入れる：{name}", { name }), `
      <div class="upd-plan"><div><span class="k">今の版</span><code data-no-i18n>${esc(plan.old)}</code><span class="hint">そのまま残ります</span></div>
        <div><span class="k">新しい版</span><code data-no-i18n>${esc(plan.folder)}</code></div>
        <div><span class="k">起動するexe</span><code data-no-i18n>${esc(plan.exe)}</code></div></div>
      <div class="section-title" style="margin-top:12px">新しい版へコピーするセーブデータ</div>
      ${plan.saves.length ? `<div class="save-list">${rows}</div>
        <div class="hint" style="margin-top:6px">チェックしたファイルを新しい版へコピーします。わからないときは、そのままで大丈夫です（今の版のフォルダは残るので、あとからでも手でコピーできます）。</div>`
        : `<div class="hint">今の版のフォルダにセーブらしいファイルは見つかりませんでした。AppDataにセーブを作るゲームは、そのまま新しい版に引き継がれます。</div>`}`,
      `<span></span><div style="display:flex;gap:8px"><button class="btn" id="up-no">キャンセル</button><button class="btn primary" id="up-go">${icon("download")}入れる</button></div>`, "wide");
    $("#up-no").onclick = cancel;
    $("#up-go").onclick = async () => {
      const chosen = $$(".save-row input:checked").map((el) => plan.saves[Number(el.dataset.i)].path);
      $("#up-go").disabled = true;
      try {
        const r = await api("update_commit", token, chosen);
        token = null; closeModal();
        toast(T("新しい版を入れました（{folder}）\nセーブ {n}件をコピーしました", { folder: r.folder, n: r.copied }), "ok");
        refreshCatalog();
      } catch (_) { token = null; closeModal(); }
    };
  };
  first();
}

async function removeOwned(ids) {
  const names = ids.map((i) => S.owned.find((o) => o.id === i)).filter(Boolean).map((o) => o.df_name || o.title);
  if (!await confirmModal("カタログから外す", T("{what}をカタログから外します。<br><b>フォルダとセーブデータはディスクに残ります。</b>", { what: names.length > 1 ? T("{n}件", { n: names.length }) : `「${esc(names[0])}」` }), "外す")) return;
  await api("remove_from_catalog", ids);
  S.picked.clear();
  refreshCatalog();
}

async function launch(id) {
  const o = S.owned.find((it) => it.id === id);
  const result = await api("launch", id);
  if (result.ask) { askSaveSplit(id, o ? o.df_name || o.title : "", result.ask, () => launch(id)); return; }
  toast(T("{name} を起動しました", { name: o ? o.df_name || o.title : T("ゲーム") }) + (result.patched ? `\n${T("パッチ")}：${result.patched}` : ""), "ok");
  setTimeout(refreshCatalog, 800);
}

/** Correct the total of deaths by hand (deaths from before Cherry Shelf, another computer...). */
function editDeaths(id, title, now) {
  openModal(T("総デス数：{name}", { name: title }), `
    <div class="hint">遊んでいる間に増えたデス数を、セーブデータが変わっても足し続けた数です。Cherry Shelfから起動していないときの分などは、ここで直せます。</div>
    <input type="number" id="dt-n" min="0" step="1" value="${now ?? 0}" style="margin-top:12px;width:160px">`,
    `<span></span><div style="display:flex;gap:8px"><button class="btn" id="dt-no">キャンセル</button><button class="btn primary" id="dt-ok">保存</button></div>`, "narrow");
  $("#dt-no").onclick = closeModal;
  const save = async () => {
    const n = Math.floor(Number($("#dt-n").value));
    if ($("#dt-n").value === "" || !(n >= 0)) { toast("0以上の数を入れてください", "error"); return; }
    await api("set_deaths_total", id, n); closeModal(); refreshCatalog();
  };
  $("#dt-ok").onclick = save;
  $("#dt-n").onkeydown = (e) => { if (e.key === "Enter") save(); };
  $("#dt-n").select();
}

const sameTag = (a, b) => String(a || "").trim().toLowerCase() === String(b || "").trim().toLowerCase();
/** Light up the tag each tab is filtered by. */
function paintTags() {
  $$("[data-ctag]").forEach((el) => { const on = sameTag(prefs.catalogRange?.tag, el.dataset.ctag); el.classList.toggle("on", on); el.dataset.tip = on ? "もう一度クリックで絞り込みを解除" : "このタグでカタログを絞り込む"; });
  $$("[data-tag]").forEach((el) => { const on = sameTag(prefs.dfFilters.tag, el.dataset.tag); el.classList.toggle("on", on); el.dataset.tip = on ? "もう一度クリックで絞り込みを解除" : "このタグで絞り込む"; });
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
    if (!hold && !document.hidden && hero.offsetParent && $("#modal").hidden && $("#lightbox").hidden) show(at + 1);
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
  if (animate) { box.style.animation = "none"; void box.offsetWidth; box.style.animation = ""; }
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
  const facts = df ? [heart(sc.r) + star(sc.d), `<span>${df.release ? fmtDate(df.release) : "日付不明"}</span>`,
    df.size ? `<span>${fmtSize(df.size)}</span>` : "", df.engine ? `<span data-no-i18n>${esc(df.engine)}</span>` : ""].filter(Boolean).join("") : "";
  // the note being typed survives a redraw (a game ending, the catalog reloading)
  const typing = !animate && document.activeElement?.id === "d-memo" && document.activeElement.dataset.id === String(id)
    ? { text: document.activeElement.value, at: document.activeElement.selectionStart } : null;
  box.innerHTML = `
    <div class="d-top">
      <div class="detail-hero${stock ? " none" : ""}">${stock ? "" : `<img src="${esc(pic)}" onload="this.classList.add('loaded')" alt="">`}
        ${!own.length && ownOnly() ? `<div class="hero-note">${icon("camera")}<span>ゲーム中に <kbd>${esc(key)}</kbd> でタイトル画面を撮るとサムネイルになります</span></div>` : ""}</div>
      <div class="d-head">
        <div>
          <h2><span class="copyable selectable" data-copy="${esc(title)}" data-tip="クリックでコピー">${esc(title)}</span></h2>
          <div class="authors">${df && df.authors.length ? authorsHtml(df.authors) : df ? "作者不明" : "Delicious Fruitと未紐づけ"}</div>
        </div>
        ${facts ? `<div class="d-facts">${facts}</div>` : ""}
        ${d.exists ? "" : `<div class="badges"><span class="badge bad">フォルダなし</span></div>`}
        ${df ? `<div class="d-tags" id="d-tags"></div>` : ""}
        <div class="stats">
          <div class="stat"><div class="v">${d.launches || 0}</div><div class="k">起動回数</div></div>
          <div class="stat"><div class="v">${fmtDuration(d.play_seconds)}</div><div class="k">プレイ時間</div></div>
          <div class="stat" id="d-deaths" role="button" data-tip="${esc(T("全セーブデータの合計（最後に遊んだデータ：{n}）。クリックで直せます", { n: d.deaths != null ? num(d.deaths) : "—" }))}"><div class="v">${(d.deaths_total ?? d.deaths) != null ? num(d.deaths_total ?? d.deaths) : "—"}</div><div class="k">総デス数</div></div>
          <div class="stat"><div class="v">${d.last_played ? fmtDate(d.last_played) : "—"}</div><div class="k">最終プレイ</div></div>
        </div>
        <button class="btn play big wide" id="d-play"${d.exe_ok ? "" : " disabled"}>${icon("play")}プレイ</button>
      </div>
    </div>
    <div class="detail-inner">
      ${d.update ? `<div class="upd-box">
        <div class="upd-head">${icon("refresh")}<b>I Wanna Wikiで更新されています</b><span class="hint">${esc(fmtDate(d.update.note_date || d.update.updated_at))}</span></div>
        ${d.update.note ? `<div class="upd-note" data-no-i18n>${esc(d.update.note)}</div>` : `<div class="hint">更新内容の説明はありません（ダウンロード先や説明文だけが変わった場合もあります）。</div>`}
        <div class="upd-actions">
          ${d.update.url ? `<button class="btn small" id="u-dl">${icon("external")}ダウンロードページ</button>` : ""}
          <button class="btn small ghost" id="u-wiki">${icon("link")}wikiのページ</button>
          <span class="grow"></span>
          <button class="btn small ghost" id="u-skip" data-tip="次の更新まで表示しません">今回は入れない</button>
          <button class="btn small primary" id="u-install"${d.exists ? "" : " disabled"}>${icon("download")}新しい版を入れる</button>
        </div></div>` : ""}
      <div class="tiles">
        <button class="tile" id="d-folder"${d.exists ? "" : " disabled"}>${icon("folder")}フォルダ</button>
        <button class="tile" id="d-yt">${ytIcon()}YouTube</button>
        ${df ? `<button class="tile" id="d-df" data-tip="Delicious Fruitの作品ページ">${icon("cherry")}DF</button><button class="tile" id="d-rate">${icon("review")}評価する</button>` : ""}
        ${d.logged_in && df ? ["clear", "favorite", "bookmark"].map((k) => `<button class="tile ${k}${d.marks.includes(k) ? " on" : ""}" data-mark="${k}">${icon(MARK_ICON[k])}${MARK_LABEL[k]}</button>`).join("") : ""}
        <button class="tile" id="d-shots" data-tip="撮影キー：${esc(key)}">${icon("camera")}スクショ</button>
      </div>
      <div class="d-cols">
      <div class="d-col">
        <div class="section"><div class="section-title">クリア記録</div>
          ${rec.cleared_at ? `<div class="rec-box">${rec.shot && d.shots.some((x) => x.name === rec.shot) ? `<div class="my-shot rec-shot" data-shot="${esc(rec.shot)}"></div>` : ""}
              <div class="rec-main"><b>${icon("check")}${fmtDate(rec.cleared_at)}</b><span>${[rec.deaths != null ? T("{n}デス", { n: num(rec.deaths) }) : "", esc(rec.time || "")].filter(Boolean).join(" ・ ")}</span></div>
              <div class="rec-btns">${rec.video ? `<button class="btn small" id="rec-video">${icon("external")}動画</button>` : ""}<button class="btn small ghost" id="rec-edit">${icon("edit")}編集</button></div></div>`
            : `<button class="btn small" id="rec-edit">${icon("check")}クリア記録を付ける</button>`}</div>
        <div class="section memo-section"><div class="section-title">メモ<span class="grow"></span><span id="d-memo-state"></span></div>
          <textarea id="d-memo" data-id="${id}" placeholder="攻略のメモ、詰まった場所など（自動で保存します）">${esc(rec.memo || "")}</textarea></div>
        ${df && d.author_games?.length ? `<div class="section"><div class="section-title">同じ作者の作品<span class="grow"></span><button class="link-btn" id="d-author">${T("すべて見る（{n}）", { n: d.author_count + 1 })}</button></div>
          <div class="mates">${d.author_games.map((g) => `<button class="mate${g.owned ? " own" : ""}" data-game="${g.id}" data-tip="${esc(g.name)}${g.owned ? `（${T("所持")}）` : ""}">${thumbHtml(g.thumb)}<span class="mt"><b class="nm">${esc(g.name)}</b><span class="ms">${heart(g.rating)}${star(g.difficulty)}</span></span></button>`).join("")}</div></div>` : ""}
        <div class="section"><div class="section-title">Delicious Fruitの作品</div><div id="d-link"></div></div>
      </div>
      <div class="d-col">
        <div class="section"><div class="section-title">スクリーンショット<span class="grow"></span>${d.shots.length ? `<span>${T("{n}枚", { n: d.shots.length })}</span>` : ""}</div>
          ${d.shots.length ? `<div class="my-shots own-shots">${d.shots.map((x) => `<div class="my-shot${x.thumb ? " thumb-on" : ""}" data-shot="${esc(x.name)}"><button class="shot-del" data-del-shot="${esc(x.name)}" data-tip="このスクショを削除">${icon("trash")}</button></div>`).join("")}</div>`
            : `<div class="hint">${T("ゲーム中に{key}を押すと、ここに並びます。", { key: `<kbd>${esc(key)}</kbd>` })}</div>`}</div>
        ${d.readmes.length ? `<div class="section"><div class="section-title">テキスト<span class="grow"></span>${d.readmes.length > 4 ? `<span>${T("{n}件", { n: d.readmes.length })}</span>` : ""}</div>
          <div class="text-list">${d.readmes.map((r) => `<div class="file-link" data-rel="${esc(r)}" data-tip="${esc(r)}">${icon("file")}<span class="nm">${esc(r.split(/[\\/]/).pop())}</span></div>`).join("")}</div></div>` : ""}
        <div class="section"><div class="section-title">フォルダ分け</div>
          <button class="select-like" id="d-group">${(() => { const g = S.groups.find((x) => x.id === d.group_id);
            return g ? `<i class="sw" style="background:${esc(g.color)}"></i>${esc(g.name)}` : `<i class="sw none"></i>未分類`; })()}${icon("down")}</button></div>
        <div class="section"><div class="section-title">起動するexe</div>
          ${d.exes.length ? `<select id="d-exe">${CHOSEN}${d.exes.map((e) => `<option${e === d.exe ? " selected" : ""}>${esc(e)}</option>`).join("")}</select>` : `<div class="hint">exeが見つかりません</div>`}
          <div class="exe-row"><span class="hint">${patchText}</span><button class="btn small" id="d-update"${d.exists ? "" : " disabled"} data-tip="ダウンロードした新しい版を、セーブを引き継いで追加します">${icon("download")}新しい版を入れる…</button></div></div>
        <div class="section"><div class="section-title">場所<span class="grow"></span><span>${T("追加日")} ${fmtDate(d.added_at)}</span></div><div class="path">${esc(d.folder)}</div></div>
        <div class="row danger-row">
          ${d.exists !== false && d.exe ? `<button class="btn small" id="d-saves">${icon("save")}セーブデータ</button>` : ""}
          <button class="btn small quiet" id="d-reset"${d.launches || d.play_seconds ? "" : " disabled"}>${icon("refresh")}プレイ記録をリセット</button>
          <button class="btn small quiet" id="d-remove">${icon("trash")}カタログから外す</button></div>
      </div>
      </div>
    </div>`;
  if (!animate) box.scrollTop = scroll;
  bindMemo(id, typing);
  bindAuthors(box);
  $("#rec-edit").onclick = () => openRecord(id, d);
  $("#rec-video")?.addEventListener("click", () => api("open_url", rec.video));
  $("#d-update").onclick = () => openUpdate(id);
  $("#d-author")?.addEventListener("click", () => openAuthor(df.authors[0]));
  $$("[data-game]", box).forEach((el) => el.onclick = () => openGame(Number(el.dataset.game), { from: "catalog" }));
  const drawTags = (tags) => {
    const list = $("#d-tags");
    if (!list || S.selected !== id) return;
    list.innerHTML = tags.map((t) => `<button class="tag" data-ctag="${esc(t)}">${esc(t)}</button>`).join("");
    $$("[data-ctag]", list).forEach((el) => el.onclick = () => {
      const tag = sameTag(prefs.catalogRange?.tag, el.dataset.ctag) ? "" : el.dataset.ctag;
      prefs.catalogRange = { ...(prefs.catalogRange || {}), tag }; $("#cf-tag").value = tag;
      savePrefs(); paintCatalogFilters(); renderCatalog();
    });
    paintTags();
  };
  if (df) {
    drawTags(df.tags);
    if (!d.tags_counted) api("owned_tags", id).then((tags) => { if (tags.length) { const o = S.owned.find((x) => x.id === id); if (o) o.tags = [...new Set([...(o.tags || []), ...tags])]; drawTags(tags); } }).catch(() => {});
  }
  startSlides($(".detail-hero", box), slides, own.length ? (name) => api("shot_preview", id, name, false, 960) : null,
    (i) => (own.length ? openOwnShot(id, slides[i]) : openLightbox(slides[i], webImageActions(slides[i], title))));
  $("#d-deaths").onclick = () => editDeaths(id, title, d.deaths_total ?? d.deaths);
  $$("[data-del-shot]", box).forEach((b) => b.onclick = (e) => { e.stopPropagation(); deleteShot(id, b.dataset.delShot); });
  $("#d-play").onclick = () => launch(id);
  $("#d-folder").onclick = () => api("open_folder", id, "");
  if (df) { $("#d-df").onclick = () => openGame(df.id, { from: "catalog" }); $("#d-rate").onclick = () => openReview(df.id, df.name); }
  $("#d-yt").onclick = () => api("youtube_search", title);
  $("#d-shots").onclick = () => api("open_shots", id, "");
  $("#d-exe")?.addEventListener("change", async (e) => { await api("set_exe", id, e.target.value); refreshCatalog(); });
  menuButton($("#d-group"), () => [
    ...S.groups.map((g) => ({ label: g.name, swatch: g.color, on: g.id === d.group_id, action: () => moveToGroup([id], g.id) })),
    { label: "未分類", icon: "close", on: !d.group_id, action: () => moveToGroup([id], null) },
    { sep: true },
    { label: "新しいフォルダを作って入れる", icon: "plus", action: () => { S.picked = new Set([id]); editGroup(); } },
  ]);
  $$(".file-link", box).forEach((el) => el.onclick = () => openReadme(id, el.dataset.rel));
  $$("[data-copy]", box).forEach((el) => el.onclick = () => copyText(el.dataset.copy));
  bindMarkTiles(box, df?.id, () => refreshCatalog());
  $$(".my-shot[data-shot]", box).forEach(async (el) => {
    const name = el.dataset.shot;
    el.onclick = () => openOwnShot(id, name);
    el.oncontextmenu = (e) => { e.preventDefault(); showCtx(e.clientX, e.clientY, ownShotActions(id, name)); };
    const uri = await api("shot_preview", id, name, false);
    if (uri) el.style.backgroundImage = `url('${uri}')`;
  });
  renderLink(id, df);
  if (d.update) {
    const openLink = async (url) => { if (await confirmModal("ブラウザで開く", `次のページをブラウザで開きます。<br><code class="url-confirm">${esc(url)}</code>`, "開く")) api("open_url", url); };
    $("#u-dl")?.addEventListener("click", () => openLink(d.update.url));
    $("#u-wiki").onclick = () => openLink(d.update.page);
    $("#u-skip").onclick = async () => { await api("wiki_dismiss", id); refreshCatalog(); refreshState(); };
    $("#u-install").onclick = () => openUpdate(id);
  }
  $("#d-remove").onclick = () => removeOwned([id]);
  $("#d-saves")?.addEventListener("click", () => openSaves(id, title));
  $("#d-reset").onclick = async () => {
    const ok = await confirmModal("プレイ記録をリセット", T("「{title}」の<b>起動回数 {n}回</b>と<b>プレイ時間 {t}</b>を0に戻し、統計の日ごとの記録も消します。<br>元には戻せません（最終プレイ日・スクショ・セーブデータはそのままです）。", { title: esc(title), n: d.launches || 0, t: fmtDuration(d.play_seconds) }), "リセットする", true);
    if (!ok) return;
    await api("reset_play_record", id);
    toast("プレイ記録をリセットしました", "ok");
    refreshCatalog();
  };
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
  openModal(T("クリア記録：{name}", { name: title }), `
    <div class="rec-form">
      <label><span>クリア日</span><input type="date" id="rc-date" max="9999-12-31" value="${esc(r.cleared_at || today)}"></label>
      <label><span>デス数</span><input type="number" id="rc-deaths" min="0" step="1" value="${(isNew ? d.deaths : r.deaths) ?? ""}"></label>
      <label><span>タイム</span><input type="text" id="rc-time" placeholder="1:23:45" value="${esc((isNew ? d.game_time : r.time) || "")}"></label>
      <label class="full"><span>動画のURL</span><input type="text" id="rc-video" placeholder="https://" value="${esc(r.video || "")}"></label>
    </div>
    ${isNew && (d.deaths != null || d.game_time) ? `<div class="hint">デス数とタイムは、最後に遊んだセーブデータから読み取れた値です。違っていたら直してください。</div>` : ""}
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
    if (!await confirmModal("クリア記録を消す", "このゲームのクリア記録を消します。メモとスクリーンショット、Delicious Fruitのクリアの印はそのまま残ります。", "消す", true)) return;
    await api("save_record", id, { cleared_at: "", deaths: null, time: "", video: "", shot: "" });
    toast("クリア記録を消しました", "ok"); refreshCatalog();
  });
  $("#rc-ok").onclick = async () => {
    const date = $("#rc-date").value;
    if (!date) { toast("クリア日を入れてください", "error"); return; }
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
async function openAuthor(name) {
  const p = await api("author_page", name);
  if (!AUTHOR_SORTS.some(([k]) => k === prefs.authorSort)) prefs.authorSort = "date";
  const games = p.games, cleared = games.filter((g) => g.marks.includes("clear")).length, owned = games.filter((g) => g.owned).length;
  const rated = games.filter((g) => g.rating != null);
  const avg = rated.length ? rated.reduce((n, g) => n + g.rating, 0) / rated.length : null;
  openModal(T("作者：{name}", { name }), `
    <div class="au-head"><div class="stats">
        <div class="stat"><div class="v">${games.length}</div><div class="k">作品数</div></div>
        <div class="stat"><div class="v">${owned}<small> / ${games.length}</small></div><div class="k">所持</div></div>
        <div class="stat${games.length && cleared === games.length ? " all-clear" : ""}"><div class="v">${cleared}<small> / ${games.length}</small></div><div class="k">クリア</div></div>
        <div class="stat"><div class="v">${heart(avg)}</div><div class="k">評価の平均</div></div></div>
      <div class="au-names"><span class="hint">名義</span>${p.names.map((n) => `<span class="tag">${esc(n)}${n !== name && p.names.length > 1 ? `<button class="au-x" data-split="${esc(n)}" data-tip="別の作者に戻す">${icon("x")}</button>` : ""}</span>`).join("")}
        <button class="btn small ghost" id="au-add">${icon("plus")}別名義をまとめる</button></div>
      <div id="au-search" hidden><input type="search" id="au-q" placeholder="同じ作者の別の名前"><div id="au-res"></div></div></div>
    <div class="au-bar"><span class="hint">金色の枠は所持、緑はクリア済み</span><div class="sorter"><select id="au-sort">${AUTHOR_SORTS.map(([k, a]) => `<option value="${k}">${a}</option>`).join("")}</select><button class="icon-btn dir-btn" id="au-dir"></button></div></div>
    <div class="au-list" id="au-list"></div>`,
    `<div style="display:flex;gap:8px"><button class="btn" id="au-copy">${icon("copy")}名前をコピー</button><button class="btn" id="au-follow"></button></div><button class="btn" id="au-close">閉じる</button>`, "author-box");
  const body = $("#modal-body");
  $("#au-close").onclick = closeModal;
  $("#au-copy").onclick = () => copyText(name);
  let following = p.following;
  const paintFollow = () => { $("#au-follow").innerHTML = `${icon("bell")}${following ? "新作の通知をやめる" : "新作を通知する"}`; };
  paintFollow();
  $("#au-follow").onclick = async () => { following = !following; await api("set_follow", "author", name, following); paintFollow(); toast(following ? T("{name} の新作が出たら知らせます", { name }) : "通知をやめました", "ok"); };
  const draw = () => {
    $("#au-list").innerHTML = authorSorted(games).map((g) => `<button class="mate${g.owned ? " own" : ""}${g.marks.includes("clear") ? " cleared" : ""}" data-game="${g.id}">${thumbHtml(g.thumb)}<span class="mt"><b class="nm">${esc(g.name)}</b>
      <span class="ms">${heart(g.rating)}${star(g.difficulty)}<span>${fmtDate(g.release)}</span></span></span></button>`).join("");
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

function renderLink(id, df) {
  const box = $("#d-link");
  if (df) {
    box.innerHTML = `<div class="linked">${thumbHtml(df.thumb)}<div class="lt"><b>${esc(df.name)}</b><span>${esc(df.authors.join(", "))}・${df.release ? fmtDate(df.release) : T("日付不明")}</span></div>
      <button class="btn small quiet" id="d-unlink">${icon("unlink")}外す</button></div>`;
    $("#d-unlink").onclick = async () => {
      if (!await confirmModal("Delicious Fruitとの紐づけを外す", T("「{name}」との紐づけを外します。<br>評価・スクショ・作品名の表示がなくなり、別の作品を選び直せるようになります。<br>（ゲームのフォルダとセーブデータはそのままです）", { name: esc(df.name) }), "外す")) return;
      await api("relink", id, null);
      toast("紐づけを外しました。作品を選び直せます。", "ok");
      refreshCatalog();
    };
    return;
  }
  box.innerHTML = `<div class="hint" style="margin-bottom:6px">紐づけると評価・スクショ・作品名がDelicious Fruitから表示され、フォルダ名もDelicious Fruitの作品名になります。</div>
    <div class="lookup"><input type="search" id="d-lookup" placeholder="作品名かDelicious FruitのID"><button class="btn" id="d-lookup-go">${icon("search")}</button></div><div id="d-lookup-res"></div>`;
  const o = S.owned.find((x) => x.id === id);
  $("#d-lookup").value = o ? o.title : "";
  const lookup = async () => {
    const res = await api("df_lookup", $("#d-lookup").value);
    $("#d-lookup-res").innerHTML = res.length ? res.map((c) => `<div class="pick-row"><div style="min-width:0"><b>${esc(c.name)}</b><div class="hint">${esc(c.authors.join(", "))}・${fmtDate(c.date)}</div></div><button class="btn small" data-pick="${c.id}">これにする</button></div>`).join("") : `<div class="hint" style="padding:6px 0">見つかりません</div>`;
    $$("[data-pick]", box).forEach((b) => b.onclick = async () => { await api("relink", id, Number(b.dataset.pick)); toast("Delicious Fruitの作品と紐づけました", "ok"); refreshCatalog(); });
  };
  $("#d-lookup-go").onclick = lookup;
  $("#d-lookup").onkeydown = (e) => { if (e.key === "Enter") lookup(); };
}

const ownShotActions = (id, name) => [
  { label: "画像をコピー", icon: "copy", action: async () => { await api("copy_shot", id, name); toast("コピーしました", "ok"); } },
  { label: "YouTubeサムネ用に保存（16:9）", icon: "save", action: async () => { await api("save_youtube", id, name); toast("YouTubeフォルダに16:9版を保存しました", "ok"); } },
  { label: "サムネイルにする", icon: "image", action: async () => { await api("set_thumb", id, name); toast("サムネイルにしました", "ok"); refreshCatalog(); } },
  { label: "エクスプローラーで表示", icon: "folder", action: () => api("open_shots", id, name) },
  { label: "削除", icon: "trash", danger: true, action: () => deleteShot(id, name) },
];
async function deleteShot(id, name) {
  const uri = await api("shot_preview", id, name, false);
  if (!await confirmModal("スクリーンショットを削除", `${uri ? `<img class="del-shot" src="${uri}" alt="">` : ""}このスクリーンショットをごみ箱に移します。<br>16:9版を作っていた場合は、それも一緒に移します。`, "削除", true)) return;
  await api("delete_shot", id, name);
  $("#lightbox").hidden = true;
  toast("ごみ箱に移しました", "ok");
  refreshCatalog();
}
async function openOwnShot(id, name) {
  const uri = await api("shot_preview", id, name, true);
  if (!uri) return;
  openLightbox(uri, ownShotActions(id, name).map((a) => ({ ...a, action: () => { a.action(); if (a.icon === "image") $("#lightbox").hidden = true; } })));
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
        { label: "エクスプローラーで表示", icon: "folder", action: () => api("open_tree_path", child) },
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
      <div class="modal-note">エクスプローラーなどで消したか、移動したものです。</div>
      ${r.missing.map((m) => `<div class="pick-row"><div><b data-no-i18n>${esc(m.title)}</b><div class="path">${esc(m.folder)}</div></div><label class="check"><input type="checkbox" class="ck-miss" value="${m.id}" checked>外す</label></div>`).join("")}` : ""}
    ${r.untracked.length ? `<div class="section-title"${r.missing.length ? ' style="margin-top:18px"' : ""}>${T("未登録のフォルダ（{n}）", { n: r.untracked.length })}</div>
      <div class="modal-note">カタログフォルダにあるけれど登録されていないものです。</div>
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
async function addPaths(paths) {
  if (!paths || !paths.length) return;
  openModal("ゲームを追加", `<div class="empty">${spinner()}<br>Delicious Fruitと照合しています…</div>`);
  const r = await api("analyze_paths", paths);
  showRegister(r);
}

function showRegister(r) {
  const mode = S.state?.settings.register_mode || "move";
  const rows = r.rows;
  const body = openModal("ゲームを追加", `
    ${r.df_count ? "" : `<div class="warn-box">${icon("close")}<div>Delicious Fruitのデータがまだありません。同期が終わってから追加すると作品名で整理できます。</div></div>`}
    ${r.skipped.length ? `<div class="modal-note">追加できないもの：${r.skipped.map((s) => `${esc(s.path.split(/[\\/]/).pop())}（${esc(s.reason)}）`).join("、")}</div>` : ""}
    <div id="reg-rows">${rows.map((row, i) => regRow(row, i)).join("") || `<div class="empty">追加できるゲームがありません</div>`}</div>`,
    `<div class="seg" id="reg-mode"><button class="seg-btn${mode === "move" ? " active" : ""}" data-v="move">移動</button><button class="seg-btn${mode === "copy" ? " active" : ""}" data-v="copy">コピー</button></div>
     <div style="display:flex;gap:8px"><button class="btn" data-close>キャンセル</button><button class="btn primary" id="reg-go"${rows.length ? "" : " disabled"}>${icon("plus")}追加</button></div>`);
  let modeValue = mode;
  $$("#reg-mode .seg-btn").forEach((b) => b.onclick = () => { modeValue = b.dataset.v; $$("#reg-mode .seg-btn").forEach((x) => x.classList.toggle("active", x === b)); });
  const root = S.state?.settings.catalog_root || "";
  const updateDest = (i) => {
    const row = rows[i], el = $(`.reg-row[data-i="${i}"]`, body);
    const cand = row.candidates.find((c) => c.id === row.df_id);
    $(".dest", el).innerHTML = `→ ${esc(root)}\\<b>${esc(cand ? cand.folder : row.unmatched_folder)}</b>${(cand ? cand.folder : row.unmatched_folder) === row.folder_name ? "" : `\\${esc(row.name)}`}`;
  };
  rows.forEach((row, i) => {
    const el = $(`.reg-row[data-i="${i}"]`, body);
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
  $("#reg-go").onclick = async () => {
    const chosen = rows.filter((_, i) => $(`.reg-row[data-i="${i}"] input[type=checkbox]`, body).checked)
      .map((row) => ({ source: row.source, df_id: row.df_id }));
    if (!chosen.length) return;
    api("save_settings", { register_mode: modeValue });
    closeModal();
    await api("register", chosen, modeValue);
  };
}
const candOptions = (row) => `${CHOSEN}<option value="">Delicious Fruitと紐づけない</option>` + row.candidates.map((c) =>
  `<option value="${c.id}"${c.id === row.df_id ? " selected" : ""}>${c.score != null ? `${pct(c.score)}・` : ""}${esc(c.name)}${c.authors.length ? ` — ${esc(c.authors.join(", "))}` : ""}</option>`).join("");
function regRow(row, i) {
  const badge = row.status === "auto" ? `<span class="badge ok">${icon("check")}自動</span>` : row.status === "check" ? `<span class="badge warn">要確認</span>` : `<span class="badge bad">見つからない</span>`;
  return `<div class="reg-row" data-i="${i}" style="--i:${i}"><input type="checkbox" checked>
    <div><div class="src-name">${esc(row.name)}</div><div class="badges" style="margin-top:4px">${badge}</div>${row.reason ? `<div class="reason">${esc(row.reason)}</div>` : ""}</div>
    <div><div class="pick"><select>${candOptions(row)}</select><button class="btn find" data-tip="Delicious Fruitで探す">${icon("search")}</button></div><div class="dest"></div></div></div>`;
}
function onRegister(ev) {
  if (ev.state === "progress") taskCard("register", T("登録中 {i}/{n}：{name}", { i: ev.index + 1, n: ev.total, name: ev.name }), (ev.index + 1) / ev.total);
  if (ev.state === "done") {
    endTask("register");
    if (ev.done.length) toast(T("{n}件を追加しました", { n: ev.done.length }), "ok");
    if (ev.failed.length) toast(`追加できなかったもの：\n${ev.failed.map((f) => `${f.name}：${f.reason}`).join("\n")}`, "error");
    refreshCatalog(); refreshState();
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
  $("#df-filters").hidden = !prefs.dfFiltersOpen;
  paintTags();
}

async function loadDf(page = 0, keepScroll = false) {
  const r = await api("df_search", dfFilters(), prefs.dfSort, prefs.dfDir, page);
  S.df = { ...S.df, page: r.page, total: r.total, games: r.games };
  const rows = $("#df-rows");
  const scroll = rows.scrollTop;
  $("#df-total").textContent = T("{n}件", { n: r.total.toLocaleString() });
  const tiles = prefs.dfView === "tiles" && r.games.length > 0;
  rows.classList.toggle("tiles", tiles);
  rows.innerHTML = r.games.length ? r.games.map((g, i) => {
    const cleared = g.marks.includes("clear");
    if (tiles) return `<div class="drow${g.owned ? " owned" : ""}${S.df.sel === g.id ? " sel" : ""}" data-id="${g.id}" style="--i:${i}">${tileHtml(g.thumb, g.name, cleared)}</div>`;
    const marks = g.marks.filter((m) => m !== "clear").map((m) => `<span style="color:${m === "favorite" ? "var(--accent)" : "var(--gold)"}" title="${MARK_LABEL[m]}">${icon(MARK_ICON[m])}</span>`).join("");
    return `<div class="drow${cleared ? " cleared" : g.owned ? " owned" : ""}${S.df.sel === g.id ? " sel" : ""}" data-id="${g.id}" style="--i:${i}">
      ${thumbHtml(g.thumb)}
      <div class="info"><div class="name"><span class="t">${esc(g.name)}</span>${marks}</div>
        <div class="by">${esc(g.authors.join(", ")) || "&nbsp;"}</div>
        <div class="line">${heart(g.rating)}${star(g.difficulty)}<span>${fmtDate(g.release)}</span><span class="size">${fmtSize(g.size)}</span>${linkBadge(g.link)}</div></div></div>`;
  }).join("") : `<div class="empty">条件に合う作品がありません</div>`;
  rows.scrollTop = keepScroll ? scroll : 0;
  $$(".drow", rows).forEach((el) => {
    const id = Number(el.dataset.id);
    el.onclick = () => openGame(id, { from: "df" });
    el.oncontextmenu = (e) => { e.preventDefault(); gameMenu(e.clientX, e.clientY, r.games.find((x) => x.id === id)); };
  });
  const pages = Math.max(1, Math.ceil(r.total / r.page_size));
  $("#df-pager").innerHTML = pages > 1 ? `<button class="icon-btn" id="pg-prev"${r.page ? "" : " disabled"}>${icon("back")}</button>
    <span>${(r.page + 1).toLocaleString()} / ${pages.toLocaleString()}</span>
    <button class="icon-btn" id="pg-next"${r.page + 1 < pages ? "" : " disabled"}>${icon("chevron")}</button>` : "";
  $("#pg-prev")?.addEventListener("click", () => loadDf(r.page - 1));
  $("#pg-next")?.addEventListener("click", () => loadDf(r.page + 1));
  if (!S.game && currentView() === "df") paneEmpty();
}
function markSelectedRow() { $$("#df-rows .drow").forEach((el) => el.classList.toggle("sel", Number(el.dataset.id) === S.df.sel)); }

function gameMenu(x, y, g) {
  const logged = !!S.state?.account;
  const owned = S.owned.filter((o) => o.df_id === g.id);
  showCtx(x, y, [
    { head: g.name },
    owned.length && { label: "プレイ", icon: "play", action: () => launch(owned[0].id) },
    g.link === "external" ? { label: "配布ページを開く", icon: "external", action: () => openDownload(g.id) }
      : { label: !g.link ? "ファイルを探す" : owned.length ? "別の版を追加" : "ダウンロードして追加", icon: g.link ? "download" : "search", action: () => openDownload(g.id) },
    { label: "YouTubeで検索", icon: "youtube", action: () => api("youtube_search", g.name) },
    { label: "Delicious Fruitをブラウザで開く", icon: "external", action: () => api("open_url", `https://delicious-fruit.com/game/${g.id}`) },
    { sep: true },
    logged && { label: "クリア", icon: "check", on: g.marks.includes("clear"), action: () => toggleMark(g.id, "clear", !g.marks.includes("clear")) },
    logged && { label: "お気に入り", icon: "heart", on: g.marks.includes("favorite"), action: () => toggleMark(g.id, "favorite", !g.marks.includes("favorite")) },
    logged && { label: "ブックマーク", icon: "bookmark", on: g.marks.includes("bookmark"), action: () => toggleMark(g.id, "bookmark", !g.marks.includes("bookmark")) },
    { label: "評価・レビューを書く", icon: "star", action: () => openReview(g.id, g.name) },
    { sep: true },
    { label: "タイトルをコピー", icon: "copy", action: () => copyText(g.name) },
    g.authors.length && { label: "作者をコピー", icon: "user", action: () => copyText(g.authors.join(", ")) },
    { label: "Delicious FruitのURLをコピー", icon: "link", action: () => copyText(`https://delicious-fruit.com/game/${g.id}`) },
  ]);
}

function markToast(kind, on, queued) {
  toast(T(on ? "{mark}に追加しました" : "{mark}から外しました", { mark: T(MARK_LABEL[kind]) }), "ok");
  if (queued) { toast("今はDelicious Fruitにつながらないため、つながったときに自動で送ります", "info"); refreshState(); }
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
  const { queued } = await api("df_mark", gameId, kind, on);
  markToast(kind, on, queued);
  refreshCatalog();
  if (S.df.games.length) loadDf(S.df.page, true);
  if (S.game && S.game.id === gameId) openGame(gameId, { from: S.gameFrom, keep: true });
}
function bindMarkTiles(root, gameId, after) {
  $$("[data-mark]", root).forEach((b) => b.onclick = async () => {
    const on = !b.classList.contains("on");
    const { queued } = await api("df_mark", gameId, b.dataset.mark, on);
    b.classList.toggle("on", on); b.classList.add("pulse"); setTimeout(() => b.classList.remove("pulse"), 400);
    markToast(b.dataset.mark, on, queued);
    after && after();
    if (S.df.games.length) loadDf(S.df.page, true);
  });
}

function initDf() {
  let timer;
  const reload = () => { clearTimeout(timer); timer = setTimeout(() => { savePrefs(); paintFilterState(); loadDf(0); }, 250); };
  $("#df-q").addEventListener("input", reload);
  const nums = { "#df-rmin": "rating_min", "#df-rmax": "rating_max", "#df-dmin": "difficulty_min", "#df-dmax": "difficulty_max", "#df-tag": "tag" };
  for (const [sel, key] of Object.entries(nums)) {
    $(sel).value = rangeShow(key, prefs.dfFilters[key]);
    refillRange($(sel), key);
    $(sel).addEventListener("input", (e) => { prefs.dfFilters[key] = e.target.value.trim(); reload(); });
  }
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
  api("df_tags").then((tags) => { $("#tag-list").innerHTML = tags.map((t) => `<option value="${esc(t)}">`).join(""); }).catch(() => {});
}
/** Switches a list between rows and pictures; the icon shows what a click changes to. */
function viewButton(btn, key, after) {
  const paint = () => { const on = prefs[key] === "tiles"; btn.innerHTML = icon(on ? "grid" : "tiles"); btn.dataset.tip = on ? "一覧で表示" : "サムネイルで表示"; };
  paint();
  btn.onclick = () => { prefs[key] = prefs[key] === "tiles" ? "list" : "tiles"; savePrefs(); paint(); after(); };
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
function paneEmpty() {
  $("#df-pane").innerHTML = `<div class="pane-empty"><div class="big-ico">${icon("cherry")}</div><div>作品を選ぶとここに表示します</div>
    <button class="btn" id="pe-random">${icon("dice")}ランダムに選ぶ</button></div>`;
  $("#pe-random").onclick = () => drawRandom();
}

async function openGame(id, { from = "df", keep = false } = {}) {
  S.gameFrom = from;
  S.df.sel = id;
  if (currentView() !== "df") { show("df"); }
  markSelectedRow();
  const pane = $("#df-pane");
  const scroll = $(".gp-body", pane)?.scrollTop || 0;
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
  const owned = g.owned[0];
  const hero = (g.screenshots[0] || {}).url;
  const fromFa = g.screenshots.length && g.screenshots[0].by === "Fangame Archive";
  const canDirect = g.direct_available;
  const listed = S.df.games.find((x) => x.id === id);
  if (hero && listed && !listed.thumb) {  // the page had a picture the list did not know yet
    listed.thumb = hero;
    const none = $(`#df-rows .drow[data-id="${id}"] .thumb.none`);
    if (none) none.outerHTML = thumbHtml(hero);
  }
  pane.innerHTML = `<div class="gp">
    <div class="gp-top">
      ${from === "catalog" ? `<button class="btn ghost small" id="gp-back">${icon("back")}カタログ</button>` : ""}
      ${from === "random" ? `<button class="btn small" id="gp-reroll">${icon("dice")}もう一度引く</button>` : ""}
      <button class="url-chip" id="gp-url" data-tip="クリックでURLをコピー">${icon("link")}<span>${esc(g.page_url.replace(/^https?:\/\//, ""))}</span></button>
    </div>
    <div class="gp-body">
    ${g.problem ? `<div class="gp-problem">${icon("info")}<span>${esc(T(g.problem))}<small>保存してある情報だけを表示しています</small></span><button class="btn small" id="gp-retry">もう一度読み込む</button></div>` : ""}
    <div class="gp-hero">
      ${thumbHtml(hero, "thumb")}
      <div style="min-width:0">
        <h1><span class="copyable selectable" id="gp-title" data-tip="クリックでコピー">${esc(g.name)}</span></h1>
        <div class="authors">${authorsHtml(g.authors) || "作者不明"}</div>
        <div class="big-scores">${heart(g.rating)}${star(g.difficulty)}</div>
        <div class="meta"><span>${g.release ? fmtDate(g.release) : "日付不明"}</span><span>${fmtSize(g.size)}</span>${g.engine ? `<span>${esc(g.engine)}</span>` : ""}
          <span class="badges">${linkBadge(canDirect ? "direct" : g.url_kind)}${owned ? `<span class="badge owned">所持</span>` : ""}${markBadges(g.marks)}</span></div>
        ${g.tags.length ? `<div class="tags">${g.tags.map((t) => `<span class="tag" data-tag="${esc(t.name)}">${esc(t.name)}<span class="n">${t.count}</span></span>`).join("")}</div>` : ""}
      </div>
    </div>
    <div class="gp-actions">
      <div class="main-row">
        ${owned ? `<button class="btn play big" id="gp-play">${icon("play")}プレイ</button><button class="btn big" id="gp-shelf">${icon("shelf")}カタログで見る</button>`
          : `<button class="btn dl big" id="gp-dl">${icon(canDirect ? "download" : g.link_page ? "external" : "search")}${canDirect ? "ダウンロードして追加" : g.link_page ? "配布ページを開く" : "ファイルを探す"}</button>`}
      </div>
      <div class="tiles">
        <button class="tile" id="gp-yt">${ytIcon()}YouTube</button>
        <button class="tile" id="gp-df" data-tip="Delicious Fruitのページをブラウザで開く">${icon("cherry")}DF</button>
        <button class="tile" id="gp-rate">${icon("review")}評価する</button>
        ${g.logged_in ? ["clear", "favorite", "bookmark"].map((k) => `<button class="tile ${k}${g.marks.includes(k) ? " on" : ""}" data-mark="${k}">${icon(MARK_ICON[k])}${MARK_LABEL[k]}</button>`).join("") : ""}
      </div>
    </div>
    <div class="block"><h2>スクリーンショット<span class="n">${g.screenshots.length || ""}</span>${g.screenshots.length ? `<span class="src">${fromFa ? FA_NAME : "Delicious Fruit"}</span>` : ""}</h2>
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
  $("#gp-back")?.addEventListener("click", () => { show("catalog"); });
  $("#gp-reroll")?.addEventListener("click", () => drawRandom());
  $("#gp-title").onclick = () => copyText(name);
  $$("[data-copy]", pane).forEach((el) => el.onclick = () => copyText(el.dataset.copy));
  $$("[data-tag]", pane).forEach((el) => el.onclick = () => {
    const off = sameTag(prefs.dfFilters.tag, el.dataset.tag);
    prefs.dfFilters.tag = off ? "" : el.dataset.tag; $("#df-tag").value = prefs.dfFilters.tag;
    if (!off) prefs.dfFiltersOpen = true;
    savePrefs(); paintFilterState(); loadDf(0);
  });
  paintTags();
  $("#gp-play")?.addEventListener("click", () => launch(owned.id));
  $("#gp-shelf")?.addEventListener("click", () => { show("catalog"); showOwnedDetail(owned.id); });
  $("#gp-dl")?.addEventListener("click", () => openDownload(g.id));
  $("#gp-yt").onclick = () => api("youtube_search", name);
  $("#gp-df").onclick = () => api("open_url", g.page_url);
  $("#gp-rate").onclick = () => openReview(g.id, g.name);
  $("#gp-url").onclick = () => copyText(g.page_url);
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
    el.onclick = (e) => { const a = e.target.closest("button")?.dataset.a; if (a) imageAction(a, shot.url, fname); else openLightbox(shot.url, webImageActions(shot.url, fname)); };
    el.oncontextmenu = (e) => { e.preventDefault(); showCtx(e.clientX, e.clientY, webImageActions(shot.url, fname).map((a) => ({ ...a }))); };
  });
  startSlides($(".gp-hero .thumb", pane), g.screenshots.slice(0, 12).map((s) => s.url), null,
    (i) => openLightbox(g.screenshots[i].url, webImageActions(g.screenshots[i].url, name)));
  S.reviews = { page: -1, more: false, total: null };
  if (g.problem) $("#gp-reviews").innerHTML = `<div class="hint">読み込めませんでした</div>`;
  else loadReviews(g.id, true);
}

async function loadReviews(gameId, first = false) {
  const page = S.reviews.page + 1;
  const btn = $("#gp-more-reviews");
  if (btn) btn.disabled = true;
  let r;
  try { r = await api("df_reviews", gameId, page); } catch (_) { $("#gp-reviews").innerHTML = `<div class="hint">読み込めませんでした</div>`; return; }
  if (!S.game || S.game.id !== gameId) return;
  S.reviews = { page, more: r.more, total: r.total };
  $("#gp-rcount").textContent = r.total ? r.total.toLocaleString() : "";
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
  let sel = opts.findIndex((o) => o.kind === "direct" && o.linked);  // a file found by name alone is the person's choice
  const body = openModal(r.game.name, `
    ${opts.length ? `<div class="modal-note">「直リンク」は、ダウンロードからカタログへの追加まで自動です。</div>` : ""}
    ${opts.length ? opts.map((o, i) => `<div class="opt" data-i="${i}" style="--i:${i}">
      <input type="radio" name="dl-opt">
      <div style="min-width:0"><div class="ot">${esc(o.title)}</div>
        <div class="om"><span>${esc(o.creator || "")}</span><span>${fmtDate(o.date)}</span><span>${fmtSize(o.size)}</span><span>${o.source === "df" ? "Delicious Fruitのリンク" : o.linked ? "Delicious Fruitと紐づけ済み" : o.score != null ? T("名前の一致 {p}", { p: `<b class="${pctClass(o.score)} pct">${pct(o.score)}</b>` }) : "名前で一致"}</span>${o.extended && !o.linked ? "<span>別の版かもしれません</span>" : ""}</div></div>
      ${linkBadge(o.kind)}</div>`).join("")
    : `<div class="empty">ダウンロードできるファイルが見つかりませんでした</div>`}`,
    `<button class="btn ghost" id="dl-page"${opts.length ? "" : " disabled"}>${icon("external")}ページを開く</button>
     <div style="display:flex;gap:8px"><button class="btn" data-close>キャンセル</button><button class="btn dl" id="dl-go"${opts.length ? "" : " disabled"}></button></div>`, "narrow");
  const paint = () => {
    $$(".opt", body).forEach((el, i) => { el.classList.toggle("sel", i === sel); $("input", el).checked = i === sel; });
    const o = opts[sel];
    $("#dl-page").disabled = !o;
    $("#dl-go").innerHTML = !o || o.kind === "direct" ? `${icon("download")}ダウンロードして追加` : `${icon("external")}ブラウザで開く`;
    $("#dl-go").disabled = !o;
  };
  paint();
  $$(".opt", body).forEach((el, i) => el.onclick = () => { sel = i; paint(); });
  $("#dl-page").onclick = () => opts[sel] && api("open_url", opts[sel].page || opts[sel].url);
  $("#dl-go").onclick = async () => {
    const o = opts[sel];
    if (!o) return;
    if (o.kind !== "direct") { api("open_url", o.url); return; }
    closeModal();
    const started = await api("download_start", dfId, o.url, o.title);
    if (!started) toast("ほかのダウンロードが終わるまでお待ちください", "error");
  };
}
function onDownload(ev) {
  const cancel = () => api("download_cancel");
  if (ev.state === "start") taskCard("download", T("{name} をダウンロード中…", { name: ev.name }), null, cancel);
  if (ev.state === "progress") {
    const total = ev.total ? ` / ${fmtSize(ev.total)}` : "";
    taskCard("download", `${ev.name}  ${fmtSize(ev.received)}${total}・${fmtSize(ev.speed)}/s`, ev.total ? ev.received / ev.total : null, cancel);
  }
  if (ev.state === "unpack") taskCard("download", T("{name} を展開中…", { name: ev.name }), null, cancel);
  if (["done", "failed", "cancelled"].includes(ev.state)) {
    endTask("download");
    if (ev.state === "done") { toast(T("{name} をカタログに追加しました", { name: ev.name }), "ok"); refreshCatalog(); refreshState(); if (S.game) openGame(S.game.id, { from: S.gameFrom, keep: true }); }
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
  if (r.started.length) parts.push(`起動：${r.started.join("、")}`);
  if (r.skipped.length) parts.push(`起動済み：${r.skipped.join("、")}`);
  if (r.failed.length) parts.push(`失敗：${r.failed.join("、")}`);
  toast(parts.join("\n") || "有効なプログラムがありません", r.failed.length ? "error" : "ok");
}

// ---------------------------------------------------------------- settings
/** Ask before a refresh that calls another site's server. heavy: the warning style. */
const askLoad = (title, html, heavy = false) => confirmModal(title, html + `<div class="hint" style="margin-top:8px">${T("ほかのサイトのサーバーに問い合わせます。必要なときだけ使ってください。")}</div>`, "取得する", heavy);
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
          : `<button class="theme-card add" id="th-save" data-tip="色・壁紙・枠の設定ごと1つ保存でき、あとで呼び出せます">${icon("plus")}今の見た目を追加</button>`}</div>`)
      + card("edit", `色<button class="link-btn" id="th-reset">色を戻す</button>`, `
        <div class="colors">${THEME_KEYS.map((k) => `<label class="color"><input type="color" data-color="${k}" value="${cur[k]}"><span>${THEME_LABELS[k]}</span></label>`).join("")}</div>`)
      + card("image", "壁紙", `
        <div class="wall-row">
          <div class="wall-prev${wallUri ? " has" : ""}" id="th-prev" style="aspect-ratio:${panelRatio()}"${wallUri ? ` data-tip="ドラッグで表示する場所を動かす"` : ""}>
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
        opt("カタログフォルダ", `<button class="btn small" id="st-root">変更</button>`, `<code>${esc(s.catalog_root)}</code><br>変更しても、今あるゲームは動きません。`)
        + opt("追加するとき", seg("st-mode", s.register_mode, [["move", "移動"], ["copy", "コピー"]]), "元のフォルダを移すか、残してコピーするかを選びます。"))
      + card("shelf", "一覧の表示",
        opt("サムネイル", seg("st-thumb", ownOnly() ? "own" : "df", [["df", "Delicious Fruitと同じ"], ["own", "自分で撮ったもの"]]))
        + opt("評価・難易度", seg("st-score", myScores() ? "mine" : "df", [["df", "Delicious Fruitの平均"], ["mine", "自分の評価"]]), "「自分の評価」は、Delicious Fruitに投稿したレビューの値です。"))
      + card("save", "バックアップ",
        opt("カタログのバックアップ", `<button class="btn small" id="st-bk">${icon("save")}保存</button><button class="btn small" id="st-rs">復元</button>`, "1日1回、起動時に自動でも保存します。"))],
    ["play", "play", "ゲーム中", card("camera", "スクリーンショット",
        opt("撮影キー", `<select id="st-hotkey">${hk.choices.map((c) => `<option${c === s.shot_hotkey ? " selected" : ""}>${c}</option>`).join("")}</select>`,
          hk.ok ? "カタログのゲームを遊んでいるときに押すと保存します。" : `<span class="bad-text">${esc(hk.error || "キーを登録できませんでした")}</span>`)
        + opt("保存先", `<button class="btn small" id="st-shots">${icon("folder")}開く</button>`, `<code>${esc(st.shots_dir)}</code>`))
      + card("chart", "配信", opt("OBS用の表示", `<button class="btn small" id="st-obs">${icon("edit")}設定</button>`, "遊んでいるゲームの名前・デス・タイムを配信画面に出します。"))
      + card("patch", "起動前のパッチ",
        opt("初回起動時にパッチを当てる", toggle("st-patch", s.patch_before_launch), "GameMaker 8系のゲームが対象です。それ以外はそのまま起動します。")
        + opt("vpatchも当てる", toggle("st-vpatch", s.patch_vpatch)) + opt("元のexeを.bakで残す", toggle("st-backup", s.patch_backup)))],
    ["data", "cherry", "アカウントとデータ", card("cherry", "Delicious Fruit",
        (st.account ? opt(T("{name} でログイン中", { name: `<b>${esc(st.account.name)}</b>` }), `<button class="btn small" id="st-acc-sync">${icon("refresh")}再取得</button><button class="btn small" id="st-logout">ログアウト</button>`)
          : opt("ログインしていません", `<button class="btn primary small" id="st-login">${icon("login")}Delicious Fruitにログイン</button>`, "クリア・お気に入り・ブックマークを付けられます。パスワードは保存しません。"))
        + (S.state.pending_marks ? `<div class="hint"><b>${T("まだ送っていない印：{n}件（つながると自動で送ります）", { n: S.state.pending_marks })}</b></div>` : ""))
      + card("refresh", "データの更新",
        opt("作品データ", `<button class="btn small" id="st-feed">最新にする</button>`, `${T("Delicious Fruit {n}作品", { n: st.df_count.toLocaleString() })}（${fmtDate(st.df_synced_at)}）<br>${T("{name} {n}件", { name: FA_NAME, n: st.fa_count.toLocaleString() })}（${fmtDate(st.fa_synced_at)}）`)
        + opt("I Wanna Wikiの更新チェック", `<button class="btn small" id="st-wiki">今すぐ確認</button>`, `${T("カタログのゲームに更新がないか確かめます。")}（${st.wiki_checked_at ? fmtDate(st.wiki_checked_at) : T("まだ")}）`)
        + `<div class="hint set-note">どちらも自動で更新します。各サイトに負担をかけないよう、GitHubでまとめて作ったデータを受け取ります。</div>`)],
    ["app", "info", "このアプリ", card("globe", `<span data-no-i18n>言語 / Language</span>`,
        opt("表示する言語", `<div class="seg" id="st-lang">${LANGS.map(([k, label]) => `<button class="seg-btn${LANG === k ? " active" : ""}" data-v="${k}" data-no-i18n>${label}</button>`).join("")}</div>`))
      + card("info", "Cherry Shelf",
        opt(`<span data-no-i18n>v${esc(st.version)}</span>`, `<button class="btn small" id="st-app">新しい版を確認</button>`)
        + `<div class="set-row contact" data-no-i18n><span>${T("バグや要望があれば、{discord}か{x}で気軽に連絡してください。", Object.fromEntries(Object.entries(CONTACT).map(([k, [name]]) => [k, `<button class="link-btn" data-contact="${k}">${name}</button>`])))}</span></div>
        <div class="set-row hint credits"><span>データ：Delicious Fruit / ${FA_NAME} / I Wanna Wiki</span><span>パッチ：Improved Debugger Helper</span></div>`)],
  ];
  splitPage(box, "settings", pages);
  const save = (changes) => api("save_settings", changes).then(refreshState);
  $$("#st-thumb .seg-btn").forEach((b) => b.onclick = () => {
    prefs.catalogThumb = b.dataset.v; savePrefs();
    $$("#st-thumb .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
    renderCatalogChips(); renderCatalog(); renderSidebar(); if (S.selected != null) showOwnedDetail(S.selected, false);
  });
  $$("#st-score .seg-btn").forEach((b) => b.onclick = () => {
    prefs.catalogScore = b.dataset.v; savePrefs();
    $$("#st-score .seg-btn").forEach((x) => x.classList.toggle("active", x === b));
    renderCatalog(); if (S.selected != null) showOwnedDetail(S.selected, false);
  });
  $$("#st-lang .seg-btn").forEach((b) => b.onclick = () => setLang(b.dataset.v));
  $("#st-wiki")?.addEventListener("click", async (e) => {
    // the maintainer's copy may ask the site itself (see _wiki_recent); the others only read from GitHub
    if (st.direct && !(await askLoad("I Wanna Wikiの更新チェック", T("I Wanna Wikiに1回だけ問い合わせて、カタログのゲームに更新がないか確かめます（小さな通信です）。<br>起動中は3時間ごとに自動でも確かめています。<br>前回：{date}", { date: fmtDate(st.wiki_checked_at) })))) return;
    e.target.disabled = true; if (!(await api("wiki_check", true))) e.target.disabled = false;
  });
  $$("[data-theme]", box).forEach((b) => b.onclick = () => { const t = loadTheme(); saveTheme({ ...t, preset: b.dataset.theme, custom: {} }); renderSettings(); });
  $("#th-glass")?.addEventListener("change", (e) => { saveTheme({ ...loadTheme(), glass: e.target.checked }); renderSettings(); });
  $("#th-blur")?.addEventListener("input", (e) => saveTheme({ ...loadTheme(), blur: Number(e.target.value) }));
  $("#th-save")?.addEventListener("click", () => { storeMyTheme(loadTheme()); toast("今の見た目を保存しました", "ok"); renderSettings(); });
  $("#th-mine")?.addEventListener("click", async (e) => {
    if (e.target.closest("#th-mine-del")) {
      if (await confirmModal("マイテーマを消す", "マイテーマを消します。今の見た目は変わりません。", "消す", true)) { storeMyTheme(null); renderSettings(); }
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
  $("#st-hotkey").onchange = async (e) => { await save({ shot_hotkey: e.target.value }); renderSettings(); };
  $("#st-shots").onclick = () => api("open_shots", null, "");
  $("#st-root").onclick = async () => { const r = await api("choose_folders", false); if (r.length) { await save({ catalog_root: r[0] }); renderSettings(); } };
  $$("#st-mode .seg-btn").forEach((b) => b.onclick = () => { save({ register_mode: b.dataset.v }); $$("#st-mode .seg-btn").forEach((x) => x.classList.toggle("active", x === b)); });
  $("#st-patch").onchange = (e) => save({ patch_before_launch: e.target.checked });
  $("#st-vpatch").onchange = (e) => save({ patch_vpatch: e.target.checked });
  $("#st-backup").onchange = (e) => save({ patch_backup: e.target.checked });
  $("#st-bk").onclick = openBackupSave;
  $("#st-rs").onclick = openBackupRestore;
  $("#st-login")?.addEventListener("click", startLogin);
  $("#st-logout")?.addEventListener("click", logout);
  $("#st-acc-sync")?.addEventListener("click", () => api("df_sync_account"));
  $("#st-feed").onclick = async () => { if (!await api("sync", false, false)) toast("すでに更新中です"); };
  $("#st-obs").onclick = openObs;
  $$("[data-contact]", box).forEach((b) => b.onclick = () => api("open_url", CONTACT[b.dataset.contact][1]));
  $("#st-app").onclick = () => api("app_update_check", true);
}

// What the page keeps itself (theme, view settings) goes into the backup with the catalog.
const UI_KEYS = ["cs-prefs", "cs-theme", "cs-themes", "cs-lang"];
const uiState = () => Object.fromEntries(UI_KEYS.map((k) => [k, localStorage.getItem(k)]).filter(([, v]) => v != null));
async function openBackupSave() {
  openModal("バックアップを保存", `<div style="line-height:1.75">カタログ（登録したゲームの一覧・フォルダ分け・プレイ記録・クリア記録・メモ・作者の名義）と設定を、1つのzipにまとめます。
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
    ${items.length ? `<div class="save-list"><div class="bk-row head"><span>日時</span><span>種類</span><span class="n">容量</span><span></span></div>${items.map((b, i) => `<div class="bk-row"><b>${esc(b.date.replace("T", " ").replaceAll("-", "/"))}</b><span>${b.before_restore ? "復元する前の状態" : "自動"}</span><span class="n">${fmtSize(b.size)}</span><button class="btn small" data-bk="${i}">これにする</button></div>`).join("")}</div>`
      : `<div class="hint">まだありません（1日1回、起動時に保存します）。</div>`}`,
    `<button class="btn ghost" id="bk-dir">${icon("folder")}場所を開く</button><div style="display:flex;gap:8px"><button class="btn" id="bk-no">キャンセル</button><button class="btn primary" id="bk-file">${icon("file")}ファイルを選ぶ</button></div>`, "narrow");
  $("#bk-no").onclick = closeModal;
  $("#bk-dir").onclick = () => api("open_backups");
  const restore = async (path) => {
    if (!path) return;
    try {
      const b = await api("backup_info", path);
      const ok = await confirmModal("バックアップから復元", T("{date} のバックアップに戻します（ゲーム {n}件・クリア記録とメモ {r}件）。<br>今のカタログと設定は、このバックアップの内容に<b>置き換わります</b>。<br>今の状態は先に自動で保存するので、あとで戻せます。ゲームのファイルとセーブデータは変わりません。",
        { date: esc(b.created.replace("T", " ").replaceAll("-", "/")), n: b.owned, r: b.records }), "復元する", true);
      if (!ok) return;
      await flushMemo();
      const r = await api("backup_restore", path, uiState());
      UI_KEYS.forEach((k) => { if (typeof r.ui[k] === "string") localStorage.setItem(k, r.ui[k]); });
      openModal("復元しました", `<div style="line-height:1.75">${T("ゲーム {n}件を戻しました。", { n: r.owned })}${r.missing ? `<br>${T("{n}件はゲームのフォルダが見つかりません。絞り込みの「要確認」で確かめられます。", { n: r.missing })}` : ""}</div>`,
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
      ["追加", t("<ul><li>左上の「ゲームを追加」でフォルダを選ぶか、カタログにドラッグ＆ドロップします。</li><li>Delicious Fruitの作品と自動で照合します。{check}は候補の一致度を確かめてください。</li><li>置き場所は{place}。別バージョンもその中に並び、セーブデータは上書きされません。</li></ul>")],
      ["遊ぶ", t("<ul><li>{play}か右の「プレイ」で起動します。何も選んでいないときは、前回遊んだゲームが右に出ます。</li><li>初回起動時、GameMaker 8系のゲームには内蔵のImproved Debugger Helperを当てます（元のexeは.bakで残ります）。</li></ul>")],
      ["アカウント", t("<p>右上からログインすると、クリア・お気に入り・ブックマークの切り替えとレビューのいいねができます。「評価する」でレビューを書き、Delicious Fruitのページで送信します。</p>")],
      ["起動セット", t("<p>左下の「起動セット」に登録したプログラムを{play}でまとめて起動します。ゲームと同時に起動することもできます。</p>")],
    ]],
    ["shelf", "shelf", "カタログの整理", [
      ["整理", t("<ul><li>左のフォルダはツール内だけの分類です。ドラッグでも入れられます。「お気に入り」「ブックマーク」でDelicious Fruitの印の付いたゲームだけを表示します。</li><li>{ctrl}+クリックで複数選択、{shift}+クリックで範囲選択。下のバーからまとめて移せます。</li><li>緑はDelicious Fruitでクリア済みのゲームです。</li></ul>")],
      ["フォルダを直接消したとき", t("<p>{gone}になり、絞り込みの「要確認」で探せます。左下の「カタログの確認」で、まとめて外したり、手で置いたフォルダを登録したりできます。</p>")],
      ["新しい版に上げる", t("<ul><li>新しい版を自分でダウンロードします（zipなどのままで大丈夫です）。</li><li>右の詳細の「新しい版を入れる…」でそのファイルを選びます。今の版は残り、セーブデータは確認してからコピーします。</li></ul>")],
    ]],
    ["record", "chart", "記録とセーブ", [
      ["記録とメモ", t("<ul><li>右の「クリア記録を付ける」でクリア日・デス数・タイム・動画・クリア画面を残せます。</li><li>「総デス数」は遊んでいる間に自動で数え、セーブデータを変えても足し続けます。クリックで直せます。</li><li>メモは自動で保存します。作者名の横の人のマークで、その作者の作品を一覧できます。</li></ul>")],
      ["統計とお知らせ", t("<ul><li>「統計」で、プレイ時間・デス数・クリアを年ごとに振り返れます。カレンダーの日を押すと、その日に遊んだゲームが出ます。</li><li>右上のベルに、カタログのゲームの更新、登録した作者・タグの新作、Cherry Shelfの新しい版が届きます。作者は、作者の一覧画面からも登録できます。</li></ul>")],
      ["セーブデータ", t("<ul><li>起動前と遊び終わりに、セーブを自動でバックアップします。右の詳細の「セーブデータ」から、好きな時点に戻せます。</li><li>保存先の名前がほかのゲームと重なるStudio製のゲームは、最初の起動のときに専用の保存先に分けるか選べます。</li></ul>")],
      ["スクリーンショット", t("<ul><li>ゲーム中に{key}で撮影します（設定で変更可）。最初の1枚がサムネイルになります。</li><li>画像を右クリックすると、YouTubeサムネ用の16:9版を{yt}に作ったり、削除したりできます。</li></ul>")],
      ["OBS用の表示", t("<p>設定の「ゲーム中」にある「OBS用の表示」を開き、ボタンをOBSの画面へドラッグすると、遊んでいるゲームの名前・デス数・タイムを配信に出せます。</p>")],
    ]],
    ["df", "cherry", "Delicious Fruit", [
      ["一覧と作品", t("<ul><li>左が一覧、右が選んだ作品です。{up}{down}で一覧を移動できます。</li><li>{heart}は評価（10点満点）、{star}は難易度（100点満点）。色は値の高さです。</li><li>オレンジは所持、緑はクリア済みです。</li></ul>")],
      ["絞り込みとランダム", t("<p>{filter}で絞り込み、{dice}でランダム。ランダムの条件は次回も使います。</p>")],
      ["ダウンロード", t("<p>{fa}に保存されたファイルを選べます。直リンクはダウンロード・展開（zip / rar / 7z）・登録まで自動です。</p>")],
    ]],
    ["etc", "settings", "そのほか", [
      ["キーボード", t("<ul><li>{ctrl}+<kbd>F</kbd> 検索</li><li>{ctrl}+<kbd>R</kbd> ランダム</li><li>{ctrl}+<kbd>A</kbd> カタログを全選択</li><li><kbd>Esc</kbd> 閉じる・選択解除</li></ul>")],
      ["見た目", t("<p>設定の「見た目」で色・壁紙・枠の濃さを変えられます。枠を透かすと、ガラス風（後ろの壁紙をぼかす）にもできます。</p>")],
      ["言語", t("<p>設定の「このアプリ」で日本語・英語を切り替えられます。</p>")],
    ]],
  ];
  splitPage($("#help-body"), "help", pages.map(([k, ico, title, parts]) => [k, ico, T(title), parts.map(([h, body]) => `<div class="card help-card"><h3>${T(h)}</h3>${body}</div>`).join("")]));
}

// ---------------------------------------------------------------- global input
/** Files dropped on the window: added as programs while the startup set is open, otherwise registered on the catalog. */
async function onDrop(paths) {
  const view = currentView();
  if (startupOpen()) {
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
function dropLabel() {
  const view = currentView();
  return startupOpen() ? "ドロップして起動セットに追加" : view === "catalog" ? "ドロップしてカタログに登録" : "";
}
function initInput() {
  document.addEventListener("click", (e) => {
    if (!e.target.closest("#ctx")) hideCtx();
    if (e.target.closest("[data-close]") || e.target === $("#modal")) closeModal();
  });
  document.addEventListener("contextmenu", (e) => {
    if (!e.target.closest("input, textarea, .selectable, .comment, .reader") && !e.defaultPrevented) e.preventDefault();
  });
  $("#lightbox").onclick = () => { $("#lightbox").hidden = true; };
  document.addEventListener("keydown", (e) => {
    const typing = e.target.closest("input, textarea, select");
    if (e.key === "Escape") {
      if (!$("#ctx").hidden) hideCtx();
      else if (!$("#lightbox").hidden) $("#lightbox").hidden = true;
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
    if (!isFiles(e) || !dropLabel()) return;
    depth++; $("#drop-text").textContent = dropLabel(); $("#drop-overlay").hidden = false;
  });
  document.addEventListener("dragover", (e) => { if (isFiles(e)) { e.preventDefault(); e.dataTransfer.dropEffect = dropLabel() ? "copy" : "none"; }
    // a link let go on this window would open in place of the app
    else if (e.dataTransfer.types.includes("text/uri-list") && !e.target.closest?.("input, textarea")) { e.preventDefault(); e.dataTransfer.dropEffect = "none"; } });
  document.addEventListener("dragleave", (e) => { if (isFiles(e) && --depth <= 0) { depth = 0; $("#drop-overlay").hidden = true; } });
  document.addEventListener("drop", (e) => { depth = 0; $("#drop-overlay").hidden = true; if (isFiles(e)) e.preventDefault(); }, true);
}

function initCatalog() {
  $("#btn-add").onclick = async () => addPaths(await api("choose_folders", true));
  $("#btn-check").onclick = checkCatalog;
  $("#btn-add-group").onclick = () => editGroup();
  $("#catalog-q").addEventListener("input", renderCatalog);
  $("#catalog-sort").value = prefs.catalogSort;
  $("#catalog-sort").onchange = (e) => { prefs.catalogSort = e.target.value; savePrefs(); renderCatalog(); };
  dirButton($("#catalog-dir"), "catalogDir", renderCatalog);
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

// ---------------------------------------------------------------- start
async function start() {
  fillIcons();
  $("#sync-spin").innerHTML = SPIN_SVG;
  initWindow();
  initTips();
  initNav();
  initInput();
  initTitleTools();
  initCatalog();
  initDf();
  setCatalogMode(prefs.catalogMode);
  await refreshState();
  await refreshCatalog();
  ensureWallpaper();
  api("set_ui_bg", resolveTheme(loadTheme()).chrome).catch(() => {});
  api("sync", false, true).catch(() => {});
  api("backup_auto", uiState()).catch(() => {});
  api("wiki_check", false).catch(() => {});
  api("app_update_check", false).catch(() => {});
  setInterval(() => api("wiki_check", false).catch(() => {}), 30 * 60 * 1000);
}
start();
