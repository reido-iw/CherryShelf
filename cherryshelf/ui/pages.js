"use strict";
/* Loaded before app.js: the statistics page, the save data window, news and new versions.
   Everything here uses app.js's helpers when called ($, api, icon, T, openModal...). */

// ---------------------------------------------------------------- statistics
const STAT = { year: 0, metric: "seconds", month: "", day: "", data: null, sort: "date", up: false, band: null };
const STAT_METRICS = [["seconds", "タイム"], ["deaths", "デス"], ["clears", "クリア"]];
const statShow = (metric, n) => (metric === "seconds" ? fmtDuration(n) : metric === "deaths" ? T("{n}デス", { n: num(n) }) : T("{n}本", { n: num(n) }));
/** On a time of the games themselves: how long they were open. */
const openTip = (x) => ` data-tip="${esc(openTimeTip({ open_seconds: x.open }))}"`;
const statScroll = () => STAT_SCROLLS.map((q) => $(q)?.scrollTop || 0);
const isoDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** Totals count up to their number, once, when the page is opened. */
function countUp(el, value, show) {
  const from = performance.now(), last = () => { el.textContent = show(value); };
  if (calm() || value < 2) return last();
  let shown = "";
  (function step(now) {
    if (!el.isConnected) return;
    const t = Math.min(1, Math.max(0, now - from) / 600);
    if (t === 1) return last();
    const text = show(Math.round(value * (1 - (1 - t) ** 3)));
    if (text !== shown) el.textContent = shown = text;
    requestAnimationFrame(step);
  })(from);
}
const STAT_SCROLLS = ["#stats-body", "#st-left", "#clr-scroll"];
/** Difficulties in steps of ten, the last one for those not known. */
const bandOf = (g) => (g.difficulty == null ? 10 : Math.min(9, Math.max(0, Math.floor(g.difficulty / 10))));
const bandName = (i) => (i === 10 ? `${T("難易度")} ?` : `${T("難易度")} ${i * 10}–${i === 9 ? 100 : i * 10 + 9}`);
/** One page: the numbers on the left, every cleared game as a table on the right. */
async function renderStats(opened = true) {
  const year = STAT.year, d = await api("stats", year, myScores());
  if (year !== STAT.year) return;  // another year was chosen meanwhile
  STAT.data = d;
  const kept = STAT.left || (opened ? [] : statScroll());
  STAT.left = null;
  const today = isoDay(new Date());
  if (!STAT.month || (STAT.year && !STAT.month.startsWith(`${STAT.year}-`))) {
    const played = Object.keys(d.calendar).sort().at(-1);
    STAT.month = (STAT.year && !today.startsWith(`${STAT.year}-`) ? played || `${STAT.year}-12` : today).slice(0, 7);
  }
  STAT.first = [...Object.keys(d.calendar).map((k) => k.slice(0, 7)), STAT.month].sort()[0];  // the diary goes from the first entry to now
  STAT.last = [STAT.year ? `${STAT.year}-12` : today.slice(0, 7), today.slice(0, 7)].sort()[0];
  if (!STAT.day.startsWith(STAT.month) || !d.calendar[STAT.day]) STAT.day = "";  // no day chosen: the whole month is shown
  const figs = [["seconds", "タイム", (n) => statShow("seconds", n)], ["deaths", "デス", num], ["clears", "クリア", (n) => statShow("clears", n)], ["games", "遊んだゲーム", (n) => T("{n}本", { n: num(n) })], ["days", "遊んだ日数", (n) => T("{n}日", { n: num(n) })]];
  const best = [["一番長く遊んだアイワナ", d.by_time[0], (g) => `<b>${statShow("seconds", g.seconds)}</b>`], ["一番死んだアイワナ", d.by_deaths[0], (g) => `<b>${statShow("deaths", g.deaths)}</b>`],
    ["クリアした一番難しいアイワナ", d.cleared.find((g) => g.difficulty != null), (g) => star(g.difficulty)]];
  $("#stats-body").innerHTML = `
    <div class="st-both"><div id="st-years"><div class="seg">${[0, ...d.years].map((y) => `<button class="seg-btn${y === STAT.year ? " active" : ""}" data-y="${y}">${y ? T("{y}年", { y }) : "全期間"}</button>`).join("")}</div></div><div class="st-left" id="st-left">
      <div class="card st-figs">${figs.map(([k, l, show]) => `<div${k === "seconds" ? openTip(d) : k === "clears" && d.undated_clears ? ` data-tip="${esc(T("日付なし {n}", { n: d.undated_clears }))}"` : ""}><span>${l}</span><b data-fig="${k}">${show(d[k])}</b></div>`).join("")}</div>
      <div class="st-best">${best.map(([l, g, show]) => (g ? `<button class="best" data-own="${g.owned_id ?? ""}" data-df="${g.df_id ?? ""}">${statThumb(g)}<span><span class="best-top"><small>${l}</small>${show(g)}</span><span class="nm">${esc(g.title)}</span></span></button>`
          : `<div class="best no"><span><small>${l}</small><span class="nm">${T("なし")}</span></span></div>`)).join("")}</div>
      <div class="st-charts">
      <div class="card st-card"><div class="st-head"><b>${STAT.year ? "月ごと" : "最近12か月"}</b><div class="seg" id="st-metric">${STAT_METRICS.map(([k, l]) => `<button class="seg-btn${k === STAT.metric ? " active" : ""}" data-m="${k}">${l}</button>`).join("")}</div></div>
        <div class="st-chart" id="st-months"></div></div>
      <div class="card st-card"><div class="st-head"><b>クリアした作品の難易度</b></div><div class="st-chart" id="st-diff"></div></div>
      </div>
      <div class="card st-card st-diary"><div class="st-head"><b>プレイ日記</b><div class="day-sums" id="st-sums"></div><div class="cal-nav"><button class="icon-btn small" id="cal-prev">${icon("back")}</button><span id="cal-title"></span><button class="icon-btn small flip" id="cal-next">${icon("back")}</button></div></div>
        <div class="diary"><div id="st-cal-box"><div class="cal" id="st-cal"></div></div><div class="day-box"><div id="st-day"></div></div></div></div>
    </div>
    <div class="card clr-box"><div class="st-head"><b>クリアアイワナ<span class="hint" id="clr-count"></span></b><span class="clr-tools"><button class="btn small" id="clr-all" data-tip="すべての難易度に戻す"></button><button class="btn small" id="clr-sheet" data-tip="Googleスプレッドシートに書き込む">${icon("table")}スプレッドシート</button></span></div><div id="clr-scroll"></div></div></div>`;
  $$("#st-years .seg-btn").forEach((b) => b.onclick = () => { STAT.year = Number(b.dataset.y); STAT.month = STAT.day = ""; STAT.band = null; renderStats(); });
  $("#stats-body").classList.toggle("grow", opened);
  const years = $("#st-years");  // more years than fit: the wheel moves them sideways
  years.onwheel = (e) => { if (years.scrollWidth > years.clientWidth && !e.shiftKey) { e.preventDefault(); years.scrollLeft += e.deltaY || e.deltaX; } };
  $(".seg-btn.active", years)?.scrollIntoView({ block: "nearest", inline: "nearest" });
  $$("#st-metric .seg-btn").forEach((b) => b.onclick = () => { STAT.metric = b.dataset.m; $$("#st-metric .seg-btn").forEach((x) => x.classList.toggle("active", x === b)); drawMonths(); });
  if (opened) figs.forEach(([k, , show]) => countUp($(`[data-fig="${k}"]`), d[k], show));
  $("#cal-prev").onclick = () => moveMonth(-1);
  $("#cal-next").onclick = () => moveMonth(1);
  drawMonths();
  const steps = Array.from({ length: 11 }, () => 0);
  d.cleared.forEach((g) => { steps[bandOf(g)] += 1; });
  // the ones not known stand first, left of 0
  columns($("#st-diff"), [10, 0, 1, 2, 3, 4, 5, 6, 7, 8, 9].map((i) => ({ label: i === 10 ? "?" : `${i * 10}`, value: steps[i], name: bandName(i), key: steps[i] ? i : null })), "クリアした作品がまだありません", (n) => statShow("clears", n));
  const band = (i) => {  // the table shows only this difficulty; the same column again: all
    STAT.band = i === STAT.band ? null : i;
    drawClears(true);
    if (STAT.band != null && $("#stats-body").scrollHeight > $("#stats-body").clientHeight + 4) $(".clr-box").scrollIntoView({ block: "start", behavior: calm() ? "auto" : "smooth" });
  };
  $$("#st-diff [data-key]").forEach((b) => b.onclick = () => band(Number(b.dataset.key)));
  $("#clr-all").onclick = () => band(STAT.band);
  $("#clr-sheet").onclick = openSheet;
  drawCalendar();
  bindStatGames($(".st-best"));
  drawClears();
  kept.forEach((y, i) => { $(STAT_SCROLLS[i]).scrollTop = y; });
}
/** Columns of one measure. The value shows over a column while the mouse is on it, in no room of its own. */
function columns(box, items, empty, show) {
  const max = Math.max(...items.map((i) => i.value), 0);
  box.innerHTML = max ? items.map((it) => `<${it.key != null ? `button data-key="${it.key}"` : "div"} class="col-hit" aria-label="${esc(`${it.name}${COLON}${show(it.value)}`)}"><span class="col-area" style="--h:${it.value ? Math.max(2, (it.value / max) * 100) : 0}%"><i></i>${it.value ? `<span class="col-val">${esc(show(it.value))}</span>` : ""}</span><span class="col-label">${esc(it.label)}</span></${it.key != null ? "button" : "div"}>`).join("")
    : `<div class="st-empty">${empty}</div>`;
}
function drawMonths() {
  const m = STAT.metric;
  columns($("#st-months"), STAT.data.months.map((it) => ({ label: String(Number(it.month.slice(5))), value: it[m], name: fmtMonth(it.month), key: it.month >= STAT.first && it.month <= STAT.last ? it.month : null })),
    "この期間の記録はまだありません", (n) => statShow(m, n));
  $$("#st-months [data-key]").forEach((b) => b.onclick = () => { goMonth(b.dataset.key); $(".st-diary").scrollIntoView({ block: "nearest", behavior: calm() ? "auto" : "smooth" }); });  // that month in the diary
}
/** The picture of a played game, when it is still in the catalog. */
const ownedOf = (g) => S.owned.find((x) => (g.df_id ? x.df_id === g.df_id : x.id === g.owned_id));
const statThumb = (g) => { const o = ownedOf(g); return thumbHtml(o ? catThumb(o) : ownOnly() ? "" : g.thumb || ""); };
/** The date of a clear, which can be set or changed right there. */
const clearDate = (g) => `<span class="on-day${g.date ? "" : " none"}" role="button" tabindex="0" data-title="${esc(g.title)}" data-date="${esc(g.date)}" data-tip="${g.date ? "クリア日を変える" : "クリア日を付ける"}">${g.date ? fmtDate(g.date) : "?"}</span>`;
// every cleared game, a row each
const clearTime = (g) => (g.time ? String(g.time).split(":").reduce((n, x) => n * 60 + (parseFloat(x) || 0), 0) : g.open || null);
const NOTHING = `<span class="nil">—</span>`;
const CLEAR_COLS = [  // key, name, class, what it is sorted by, the cell
  ["no", "番号", "c-no", (g) => g.no, (g) => (g.no ? num(g.no) : "?")],
  ["pic", "", "c-pic", null, (g, i) => `<span class="clr-pic" data-i="${i}">${statThumb(g)}</span>`],
  ["title", "タイトル", "c-title", (g) => g.title, (g) => `<span class="two">${esc(g.title)}</span>`],
  ["authors", "作者", "c-by", (g) => g.authors.join(", "), (g) => (g.authors.length ? `<span class="two">${esc(g.authors.join(", "))}</span>` : NOTHING)],
  ["rating", "評価", "c-num", (g) => g.rating, (g) => (g.rating == null ? NOTHING : heart(g.rating))],
  ["difficulty", "難易度", "c-num", (g) => g.difficulty, (g) => (g.difficulty == null ? NOTHING : star(g.difficulty))],
  ["deaths", "デス", "c-num", (g) => g.deaths, (g) => (g.deaths ? num(g.deaths) : NOTHING)],
  ["time", "タイム", "c-time", clearTime, (g) => (g.time || g.open ? `<span${g.open ? openTip(g) : ""}>${g.time ? esc(g.time) : fmtDuration(g.open)}</span>` : NOTHING)],
  ["date", "日付", "c-date", (g) => g.no, (g) => clearDate(g)],
  ["video", "動画", "c-play", null, (g) => (g.video ? `<button class="clr-play" data-video data-tip="動画を開く">${icon("play")}</button>` : NOTHING)],
];
function drawClears(top = false) {
  const by = STAT.sort, value = CLEAR_COLS.find(([k]) => k === by)[3], side = STAT.up ? 1 : -1, blank = (v) => v == null || v === "" || v === 0;
  const list = STAT.data.cleared.filter((g) => STAT.band == null || bandOf(g) === STAT.band).sort((a, b) => {  // the ones without a value always last
    const x = value(a), y = value(b);
    return blank(x) || blank(y) ? blank(x) - blank(y) : side * (typeof x === "string" ? x.localeCompare(y, "ja", { sensitivity: "base" }) : x - y);
  });
  $("#clr-count").textContent = statShow("clears", list.length);
  $("#clr-all").hidden = STAT.band == null;
  $("#clr-all").innerHTML = STAT.band == null ? "" : `${bandName(STAT.band)}${icon("x")}`;
  $$("#st-diff .col-hit").forEach((el) => el.classList.toggle("on", STAT.band != null && el.dataset.key === String(STAT.band)));
  if (!list.length) { $("#clr-scroll").innerHTML = `<div class="empty">クリアした作品がまだありません</div>`; return; }
  const was = new Map($$("#clr-scroll tr.clr").map((el) => [el.dataset.df || `o${el.dataset.own}`, el.getBoundingClientRect().top]));
  $("#clr-scroll").innerHTML = `<table class="clr-table"><thead><tr>${CLEAR_COLS.map(([k, name, cls, sort]) => `<th class="${cls}">${sort ? `<button data-s="${k}" class="${k === by ? `on${STAT.up ? " up" : ""}` : ""}">${name}</button>` : name}</th>`).join("")}</tr></thead>
    <tbody>${list.map((g, i) => `<tr class="clr" data-i="${i}" data-own="${g.owned_id ?? ""}" data-df="${g.df_id ?? ""}">${CLEAR_COLS.map(([, , cls, , cell]) => `<td class="${cls}">${cell(g, i)}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
  $$("#clr-scroll th button").forEach((b) => b.onclick = () => {
    const k = b.dataset.s;
    STAT.up = k === by ? !STAT.up : k === "title" || k === "authors";
    STAT.sort = k; drawClears(true);
  });
  bindStatGames($("#clr-scroll"));
  $$("#clr-scroll [data-video]").forEach((b) => b.onclick = (e) => { e.stopPropagation(); api("open_url", list[Number(b.closest("tr").dataset.i)].video); });
  $$("#clr-scroll .clr-pic").forEach(rowTone);
  if (top) $("#clr-scroll").scrollTop = 0;
  moveRows(was);
}
/** After another order was chosen the rows glide from where they were; at first they come in one after the other. */
function moveRows(was) {
  const box = $("#clr-scroll");
  if (calm() || !box.offsetParent) return;
  const { top, bottom } = box.getBoundingClientRect(), end = Math.min(bottom, innerHeight);
  let n = 0;
  for (const el of $$("tr.clr", box)) {
    const at = el.getBoundingClientRect().top;
    if (at > end) break;  // below what can be seen
    if (at < top - 80) continue;
    const old = was.get(el.dataset.df || `o${el.dataset.own}`);
    if (old === undefined || !was.size) el.animate([{ opacity: 0, transform: "translateY(10px)" }, { opacity: 1, transform: "none" }], { duration: 300, delay: 22 * n, easing: EASE, fill: "backwards" });
    else if (Math.abs(old - at) > 1) el.animate([{ transform: `translateY(${Math.max(top - end, Math.min(end - top, old - at))}px)` }, { transform: "none" }], { duration: 340, easing: EASE });
    n += 1;
  }
}
/** The colours of its picture on the whole row, where they are in it: strongest beside it, and about as light as those of every other row. */
function rowTone(box) {
  const img = $("img", box), cell = $(".c-no", box.closest("tr"));
  if (!img) return;
  const paint = () => {
    const c = document.createElement("canvas"), g = c.getContext("2d"), few = document.createElement("canvas");
    c.className = "row-tone"; c.width = 14; c.height = 6; few.width = few.height = 3;
    toneOf(few, img, 3, 3);
    g.imageSmoothingQuality = "high"; g.drawImage(few, .5, .5, 2, 2, 0, 0, 14, 6);
    g.globalAlpha = .9; g.globalCompositeOperation = "luminosity"; g.fillStyle = "#ccc"; g.fillRect(0, 0, 14, 6);  // a dark picture would make a grey row
    // it fades into the card: painted, as a see-through end would show faint stripes
    const end = g.createLinearGradient(0, 0, 14, 0), card = getComputedStyle(cell).getPropertyValue("--card-solid").trim() || "#fff";
    end.addColorStop(0, `color-mix(in srgb, ${card} 1%, transparent)`); end.addColorStop(1, `color-mix(in srgb, ${card} 65%, transparent)`);
    g.globalAlpha = 1; g.globalCompositeOperation = "source-over"; g.fillStyle = end; g.fillRect(0, 0, 14, 6);
    $(".row-tone", cell)?.remove(); cell.append(c);
  };
  if (img.complete && img.naturalWidth) paint(); else img.addEventListener("load", paint, { once: true });
}
function editClearDate(g) {
  openModal(["クリア日", g.title], `<div class="rec-form"><label><span>クリア日</span><input type="date" id="cd-date" max="9999-12-31" value="${esc(g.date || isoDay(new Date()))}"></label></div>`,
    `${g.date ? `<button class="btn ghost" id="cd-none">日付なしにする</button>` : "<span></span>"}<div style="display:flex;gap:8px"><button class="btn" data-close>キャンセル</button><button class="btn primary" id="cd-ok">保存</button></div>`, "narrow");
  const save = async (day) => { await api("set_clear_date", g.df, g.own, day); closeModal(); refreshCatalog(); renderStats(false); };
  $("#cd-ok").onclick = () => { const day = $("#cd-date").value; if (day) save(day); else toast("クリア日を入力してください", "error"); };
  $("#cd-none")?.addEventListener("click", () => save(""));
}
function bindStatGames(root) {
  $$(".on-day", root).forEach((el) => {
    const row = el.closest("[data-own]"), edit = (e) => { e.stopPropagation(); e.preventDefault(); editClearDate({ title: el.dataset.title, date: el.dataset.date, df: Number(row.dataset.df) || null, own: Number(row.dataset.own) || null }); };
    el.onclick = edit;
    el.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") edit(e); };
  });
  $$("[data-own]", root).forEach((b) => b.onclick = () => {
    if (root.closest("#modal")) closeModal();
    goStatGame(Number(b.dataset.own), Number(b.dataset.df));
  });
}
function goStatGame(own, df) {
  if (own) { show("catalog"); S.group = "all"; renderGroups(); renderCatalog(); showOwnedDetail(own); }
  else if (df) openGame(df, { from: "stats" });
}
function moveMonth(step) {
  const [y, m] = STAT.month.split("-").map(Number);
  goMonth(isoDay(new Date(y, m - 1 + step, 1)).slice(0, 7));
}
/** Another month: the old one slides out, the new one comes in from the side it lies on. */
function goMonth(next) {
  if (next === STAT.month && !STAT.day || next < STAT.first || next > STAT.last) return;
  const side = next > STAT.month ? 1 : -1, box = $("#st-cal-box"), same = next === STAT.month;
  $$(".cal.old", box).forEach((el) => el.remove());
  const old = $("#st-cal").cloneNode(true);
  STAT.month = next; STAT.day = "";
  drawCalendar();
  if (same || calm()) return;
  old.id = ""; old.classList.add("old"); old.inert = true;
  box.append(old);
  const time = { duration: 280, easing: EASE };
  $("#st-cal").animate([{ transform: `translateX(${side * 100}%)` }, { transform: "none" }], time);
  old.animate([{ transform: "none" }, { transform: `translateX(${side * -100}%)` }], time).finished.then(() => old.remove(), () => old.remove());
}
/** The picture for a day: its hardest clear, as the chosen picture of that clear or else its thumbnail. */
function dayPicture(el, clears) {
  const hardest = [...clears].sort((a, b) => (b.difficulty ?? -1) - (a.difficulty ?? -1))[0];
  const o = ownedOf(hardest);
  const put = (url) => { if (url) { const pic = document.createElement("i"); pic.style.backgroundImage = `url("${url.replaceAll('"', "%22")}")`; el.prepend(pic); } };
  const plain = o ? catThumb(o) : ownOnly() ? "" : hardest.thumb;
  if (hardest.shot && o) api("shot_preview", o.id, hardest.shot, false, 200).then((uri) => put(uri || plain), () => put(plain));
  else put(plain);
}
function drawCalendar() {
  const [y, m] = STAT.month.split("-").map(Number), cal = STAT.data.calendar;
  $("#cal-prev").disabled = STAT.month <= STAT.first; $("#cal-next").disabled = STAT.month >= STAT.last;
  const count = new Date(y, m, 0).getDate(), lead = new Date(y, m - 1, 1).getDay();
  const max = Math.max(1, ...Object.values(cal).map((d) => d.seconds));
  const week = LANG === "en" ? ["S", "M", "T", "W", "T", "F", "S"] : ["日", "月", "火", "水", "木", "金", "土"];
  const gap = (n) => `<span class="cal-x"></span>`.repeat(n);  // always six weeks in all
  let html = week.map((w) => `<span class="cal-w" data-no-i18n>${w}</span>`).join("") + gap(lead);
  for (let i = 1; i <= count; i++) {
    const key = `${STAT.month}-${String(i).padStart(2, "0")}`, d = cal[key];
    const tint = d?.games.length ? 18 + Math.round((d.seconds / max) * 57) : 0;
    html += `<button class="cal-d${d ? " has" : ""}" data-day="${key}" style="--tint:${tint}%"${d ? ` data-tip="${esc(`${statShow("seconds", d.seconds)}${DOT}${statShow("deaths", d.deaths)}`)}"` : " disabled"}><span>${i}</span>${d?.clears.length ? `<em>${icon("check")}</em>` : ""}</button>`;
  }
  $("#st-cal").innerHTML = html + gap(42 - lead - count);
  $$("#st-cal .has").forEach((b) => {
    b.onclick = () => { STAT.day = STAT.day === b.dataset.day ? "" : b.dataset.day; drawDay(); };  // the same day again: the whole month
    if (cal[b.dataset.day].clears.length) dayPicture(b, cal[b.dataset.day].clears);
  });
  drawDay();
}
/** Beside the calendar: the chosen day, or the whole month while none is chosen. */
function drawDay() {
  const cal = STAT.data.calendar, d = cal[STAT.day], box = $("#st-day");
  $$("#st-cal .cal-d").forEach((b) => b.classList.toggle("on", b.dataset.day === STAT.day));
  const row = (g) => `<button class="day-game" data-own="${g.owned_id ?? ""}" data-df="${g.df_id ?? ""}">${statThumb(g)}<span class="day-text"><span class="nm">${esc(g.title)}</span><span class="hint"><span${openTip(g)}>${g.seconds ? statShow("seconds", g.seconds) : "?"}</span>${g.deaths ? `${DOT}${statShow("deaths", g.deaths)}` : ""}</span></span>${g.cleared ? `<span class="done" data-tip="クリア" aria-label="クリア">${icon("check")}</span>` : ""}</button>`;
  const clear = (g) => `<button class="day-game" data-own="${g.owned_id ?? ""}" data-df="${g.df_id ?? ""}">${statThumb(g)}<span class="day-text"><span class="nm">${esc(g.title)}</span></span><span class="done" data-tip="クリア" aria-label="クリア">${icon("check")}</span></button>`;
  const same = (a, b) => (a.df_id ? a.df_id === b.df_id : a.owned_id != null && a.owned_id === b.owned_id);
  /** Beside the heading: what this day or month came to. */
  const sums = (name, x) => { $("#cal-title").textContent = name; $("#st-sums").innerHTML = [["タイム", statShow("seconds", x.seconds), openTip(x)], ["デス", num(x.deaths), ""], ["クリア", statShow("clears", x.clears), ""]].map(([k, v, tip]) => `<span${tip}>${k}<b>${v}</b></span>`).join(""); };
  box.scrollTop = 0;
  if (d) {
    sums(fmtDate(STAT.day), { seconds: d.seconds, open: d.open, deaths: d.deaths, clears: d.clears.length });
    box.innerHTML = `${d.clears.filter((c) => !d.games.some((g) => same(c, g))).map(clear).join("")}${d.games.map((g) => row({ ...g, cleared: d.clears.some((c) => same(c, g)) })).join("")}`;
  } else {
    const days = Object.entries(cal).filter(([k]) => k.startsWith(STAT.month)).map(([, x]) => x), games = new Map();
    const total = { seconds: 0, open: 0, deaths: 0, clears: 0 };
    for (const x of days) {
      total.seconds += x.seconds; total.open += x.open; total.deaths += x.deaths; total.clears += x.clears.length;
      for (const g of x.games) {
        const key = g.df_id ? `df${g.df_id}` : `own${g.owned_id}`, sum = games.get(key) || { ...g, seconds: 0, open: 0, deaths: 0 };
        sum.seconds += g.seconds; sum.open += g.open; sum.deaths += g.deaths; games.set(key, sum);
      }
    }
    sums(fmtMonth(STAT.month), total);
    box.innerHTML = `${days.length ? `${games.size ? `<div class="section-title">この月に遊んだゲーム</div>${[...games.values()].sort((a, b) => b.seconds - a.seconds || b.open - a.open).map(row).join("")}` : ""}` : `<div class="hint">この月の記録はありません</div>`}`;
  }
  bindStatGames(box);
}

// ---------------------------------------------------------------- the clears in a Google spreadsheet
const letterOf = (n) => (n > 26 ? String.fromCharCode(64 + Math.floor((n - 1) / 26)) : "") + String.fromCharCode(65 + (n - 1) % 26);
async function openSheet() {
  const st = await api("sheet_state");
  if (!st.config.url) sheetSetup(st); else if (st.old) sheetRenew(st); else sheetChoices(st);
}
/** Not connected yet: how to put the script into a spreadsheet, with what has to be copied. */
function sheetSetup(st) {
  openModal("スプレッドシートに書き込む", `<ol class="sh-steps">
    <li>${T("書き込みたいスプレッドシートを開き、上のメニューの<b>「拡張機能」→「Apps Script」</b>を押します。")}<div class="row"><button class="btn small" id="sh-new">${icon("external")}新しいスプレッドシートを作る</button></div></li>
    <li>${T("書いてあるコードを全部消して、下のコードを貼り付け、<b>保存</b>（Ctrl+S）します。")}<div class="row"><button class="btn small" id="sh-code">${icon("copy")}コードをコピー</button></div></li>
    <li>${T("右上の<b>「デプロイ」→「新しいデプロイ」</b>を押し、歯車から<b>「ウェブアプリ」</b>を選びます。<b>「アクセスできるユーザー」を「全員」</b>にして「デプロイ」を押します。")}
      <div class="hint">${T("許可を求められたら、自分のアカウントを選んで許可します。「このアプリはGoogleで確認されていません」と出たら、「詳細」から進めます。自分で貼り付けたコードなので出る表示です。")}</div></li>
    <li>${T("表示された<b>ウェブアプリのURL</b>を貼り付けます。")}<div class="row"><input type="text" id="sh-url" class="plain" spellcheck="false" placeholder="https://script.google.com/macros/s/…/exec"></div></li></ol>
    <div class="hint" style="margin-top:14px">URLとコードの中の鍵を知っている人だけが書き込めます。ほかの人には教えないでください。</div>`,
    `<span></span><div style="display:flex;gap:8px"><button class="btn" data-close>キャンセル</button><button class="btn primary" id="sh-go">接続する</button></div>`, "wide");
  $("#sh-new").onclick = () => api("open_url", "https://sheets.new");
  $("#sh-code").onclick = async () => { await api("copy_text", st.script); toast("コードをコピーしました", "ok"); };
  $("#sh-go").onclick = async () => {
    const b = $("#sh-go"); b.disabled = true; b.textContent = T("接続中…");
    try { const found = await api("sheet_connect", $("#sh-url").value); if ($("#sh-go") === b) sheetChoices(found); }
    catch (_) { b.disabled = false; b.textContent = T("接続する"); }  // the reason is shown by api()
  };
}
/** The code in the spreadsheet is from an older Cherry Shelf: how to put the new one there. The address stays. */
function sheetRenew(st) {
  openModal("スプレッドシートのコードを新しくする", `<div class="modal-note">書き込み方が新しくなったので、スプレッドシート側のコードを1回だけ貼り替えてください。書き込んだ内容とURLはそのままです。</div><ol class="sh-steps">
    <li>${T("スプレッドシートを開き、上のメニューの<b>「拡張機能」→「Apps Script」</b>を押します。")}<div class="row"><button class="btn small" id="sh-open">${icon("external")}シートを開く</button></div></li>
    <li>${T("書いてあるコードを全部消して、下のコードを貼り付け、<b>保存</b>（Ctrl+S）します。")}<div class="row"><button class="btn small" id="sh-code">${icon("copy")}コードをコピー</button></div></li>
    <li>${T("右上の<b>「デプロイ」→「デプロイを管理」</b>を押し、鉛筆のボタンを押します。<b>「バージョン」を「新バージョン」</b>にして「デプロイ」を押します。")}</li></ol>`,
    `<button class="btn ghost" id="sh-leave">${icon("unlink")}接続をやめる</button><div style="display:flex;gap:8px"><button class="btn" data-close>あとで</button><button class="btn primary" id="sh-go">貼り替えた</button></div>`, "wide");
  $("#sh-open").onclick = () => api("open_url", st.config.link);
  $("#sh-code").onclick = async () => { await api("copy_text", st.script); toast("コードをコピーしました", "ok"); };
  $("#sh-leave").onclick = leaveSheet;
  $("#sh-go").onclick = async () => { const b = $("#sh-go"), now = await api("sheet_renewed"); if ($("#sh-go") === b) sheetChoices(now); };
}
async function leaveSheet() {
  if (await confirmModal("接続をやめる", "このスプレッドシートへの書き込みをやめます。書き込んだ内容は残ります。", "やめる")) { await api("sheet_leave"); toast("接続をやめました", "ok"); }
}
/** Connected: the first rows of the spreadsheet, whose columns are dragged, taken out and added right there.
    Kept, and written, with the button at the bottom. */
function sheetChoices(st) {
  const c = st.config, cols = c.columns.map((x) => ({ ...x })), gap = (x) => x.key.startsWith("gap");
  const nameOf = (x) => x.name || (x.key === "id" ? "ID" : T(st.fields[x.key] || ""));
  const kind = (key) => (/rating|difficulty/.test(key) ? "score" : key === "date" ? "date" : key === "video" || key === "df_url" ? "link" : "");
  let at = cols[0].key, rows = [], asked = 0;  // one column is always chosen, so that nothing below moves
  openModal("スプレッドシートに書き込む", `
    <div class="sh-now"><div><b data-no-i18n>${esc(c.name)}</b><span class="${st.error ? "bad-text" : "hint"}">${st.error ? esc(T(st.error)) : st.at ? T("{n}本を書き込み済み（{date}）", { n: num(st.count), date: esc(fmtStamp(st.at, 16)) }) : "まだ書き込んでいません"}</span></div>
      <button class="btn small" id="sh-open">${icon("external")}シートを開く</button></div>
    <div class="sh-table"><div class="sh-grid" id="sh-grid"></div>
      <div class="sh-bar"><div class="sh-edit" id="sh-edit"></div><button class="btn small" id="sh-add">${icon("plus")}列を追加</button></div></div>
    <div class="sh-set"><div><h4>書き込む作品</h4>
        <div class="set-row"><div class="set-l"><span class="label">並び順</span></div><div class="set-c"><select id="sh-sort">${st.sorts.map((k) => `<option value="${k}"${k === c.sort ? " selected" : ""}>${st.fields[k]}</option>`).join("")}</select><button class="btn small sh-dir" id="sh-dir"></button></div></div>
        <div class="set-row"><div class="set-l"><span class="label">クリア日のない作品も入れる</span></div><div class="set-c"><input type="checkbox" class="switch" id="sh-undated"${c.undated ? " checked" : ""}></div></div>
        <div class="set-row"><div class="set-l"><span class="label">Delicious Fruit未掲載の作品も入れる</span><div class="hint">オフにしても、すでに書き込んだ行は消えません</div></div><div class="set-c"><input type="checkbox" class="switch" id="sh-nodf"${c.nodf ? " checked" : ""}></div></div></div>
      <div><h4>書き込む場所</h4>
        <div class="set-row"><div class="set-l"><span class="label">シート名</span></div><div class="set-c"><input type="text" class="plain" id="sh-tab" list="sh-tabs" maxlength="100" value="${esc(c.tab)}"><datalist id="sh-tabs">${(st.tabs || []).map((t) => `<option value="${esc(t)}">`).join("")}</datalist></div></div>
        <div class="set-row"><div class="set-l"><span class="label">見出しの行</span></div><div class="set-c"><input type="number" class="plain" id="sh-head" min="1" max="1000" value="${c.head}"></div></div></div></div>
    <div class="hint sh-note">書き込むのは文字だけです。スプレッドシートで付けた色とメモは残り、列の幅は中身に合わせます。外した列は右端に移ります。</div>`,
    `<button class="btn ghost" id="sh-leave">${icon("unlink")}接続をやめる</button><div class="sh-foot"><label><input type="checkbox" class="switch" id="sh-on"${c.on || !st.at ? " checked" : ""}>変わったら自動で書き込む</label><button class="btn" data-close>キャンセル</button><button class="btn primary" id="sh-save">${icon("save")}保存して書き込む</button></div>`, "sheet-box");
  const grid = $("#sh-grid");
  const cell = (x, r) => { const v = r[x.key]; return Array.isArray(v) ? `<span class="sh-link">${esc(v[0])}</span>` : esc(v ?? ""); };
  const letters = () => $$(".sh-c", grid).forEach((el, i) => { $(".sh-l b", el).textContent = letterOf(i + 1); });
  const draw = () => {
    grid.innerHTML = cols.map((x) => `<div class="sh-c${x.key === at ? " on" : ""}${gap(x) ? " gap" : ""}" data-key="${x.key}"><div class="sh-l"><b data-no-i18n></b>${x.key === "id" ? "" : `<button aria-label="外す" data-tip="外す">${icon("x")}</button>`}</div>
      <div class="sh-h" data-no-i18n>${esc(gap(x) ? x.name : nameOf(x)) || "&nbsp;"}</div>${rows.map((r) => `<div class="sh-v" data-no-i18n>${gap(x) ? "&nbsp;" : cell(x, r) || "&nbsp;"}</div>`).join("")}</div>`).join("");
    letters();
    $$(".sh-c", grid).forEach((el) => {
      $("button", el)?.addEventListener("click", (e) => { e.stopPropagation(); const i = cols.findIndex((x) => x.key === el.dataset.key); cols.splice(i, 1); if (at === el.dataset.key) at = cols[Math.min(i, cols.length - 1)].key; draw(); });
      el.onpointerdown = (e) => drag(e, el);
    });
    fill(); edit();
  };
  /** The columns share what room is left in the frame; the one kept empty stays narrow. */
  const fill = () => {
    const els = $$(".sh-c:not(.gap)", grid);
    els.forEach((el) => el.removeAttribute("style"));
    els.map((el) => el.getBoundingClientRect().width).forEach((w, i) => { els[i].style.cssText = `flex:1 0 ${w}px;max-width:none`; });
  };
  const add = (key) => {
    let n = 1;
    if (key === "gap") { while (cols.some((x) => x.key === `gap${n}`)) n += 1; key = `gap${n}`; }
    cols.splice(cols.at(-1).key === "id" ? -1 : cols.length, 0, { key, name: "", style: "", text: "" });  // before the ID, when that is the last one
    at = key; draw(); look();
    $(".sh-c.on", grid).scrollIntoView({ block: "nearest", inline: "nearest" });
  };
  menuButton($("#sh-add"), () => [...Object.keys(st.fields).filter((k) => !cols.some((x) => x.key === k)).map((k) => ({ label: T(st.fields[k]), icon: "plus", action: () => add(k) })), { sep: true }, { label: "空けておく列", icon: "plus", action: () => add("gap") }]);
  /** What the chosen column is called and how it is written. */
  const edit = () => {
    const x = cols.find((y) => y.key === at), box = $("#sh-edit"), k = kind(x.key), many = x.key.includes("rating") ? "★★★★★★★★☆☆" : "★★★★★★★☆☆☆";
    const styles = k === "score" ? [["", x.key.includes("rating") ? "8.5" : "75.0"], ["stars", many]] : k === "link" ? [["", "URLのまま"], ["text", "文字を変える"]] : null;
    box.innerHTML = `<b class="sh-of" data-no-i18n>${letterOf(cols.indexOf(x) + 1)}</b>${x.key === "id" ? `<span class="hint">行と作品を結び付ける列です。スプレッドシートで非表示にしてもかまいません</span>`
      : gap(x) ? `<span class="hint">自分で自由に使える列です。何も書き込みません</span>`
      : `<label><span>見出し</span><input type="text" class="plain" id="sh-name" maxlength="60" value="${esc(nameOf(x))}"></label>${styles ? `<label><span>表し方</span><select id="sh-style">${styles.map(([v, l]) => `<option value="${v}"${v === x.style ? " selected" : ""}>${l}</option>`).join("")}</select></label>` : ""}
        ${k === "date" ? `<label><span>表し方</span>${datePick("sh-date", x.style, [["", "ツールと同じ"]])}</label>` : ""}
        ${k === "link" && x.style === "text" ? `<label><span>リンクの文字</span><input type="text" class="plain" id="sh-text" maxlength="60" value="${esc(x.text)}"></label>` : ""}`}`;
    $("#sh-name")?.addEventListener("input", (e) => { x.name = e.target.value.trim(); $(".sh-c.on .sh-h", grid).textContent = nameOf(x); fill(); });
    $("#sh-style")?.addEventListener("change", (e) => { x.style = e.target.value; if (x.style === "text" && !x.text) x.text = T("リンク"); edit(); look(); });
    $$("#sh-date-order, #sh-date-sign").forEach((el) => el.onchange = () => { x.style = $("#sh-date-order").value && datePicked("sh-date"); edit(); look(); });
    $("#sh-text")?.addEventListener("input", (e) => { x.text = e.target.value; look(); });
  };
  /** The first rows as they will be written. */
  const look = async () => {
    const turn = ++asked, got = await api("sheet_preview", { columns: cols, sort: c.sort, up: c.up, undated: $("#sh-undated").checked, nodf: $("#sh-nodf").checked });
    if (turn !== asked || !grid.isConnected) return;
    rows = got;
    if (!$(".sh-c.moving", grid)) { const typing = document.activeElement?.closest("#sh-edit"); if (typing) paint(); else draw(); }
  };
  const paint = () => ($$(".sh-c", grid).forEach((el) => { const x = cols.find((y) => y.key === el.dataset.key); $$(".sh-v", el).forEach((v, i) => { if (rows[i] && !gap(x)) v.innerHTML = cell(x, rows[i]) || "&nbsp;"; }); }), fill());
  /** A column follows the mouse sideways, the others make room; without moving it is a click. */
  const drag = (e, el) => {
    if (e.button || e.target.closest("button")) return;
    let from = e.clientX, moved = false, x = e.clientX, timer = 0;
    el.setPointerCapture(e.pointerId);
    const follow = () => {
      const r = grid.getBoundingClientRect(), edge = x < r.left + 40 ? -9 : x > r.right - 40 ? 9 : 0;
      if (edge) { const was = grid.scrollLeft; grid.scrollLeft += edge; from -= grid.scrollLeft - was; }
      const width = el.offsetWidth;
      for (;;) {  // it changes places when its middle is over the next one
        const by = x - from, next = el.nextElementSibling, before = el.previousElementSibling;
        if (next && by > next.offsetWidth / 2) { const w = next.offsetWidth; swap(next, width); el.before(next); from += w; }
        else if (before && -by > before.offsetWidth / 2) { const w = before.offsetWidth; swap(before, -width); el.after(before); from -= w; }
        else break;
      }
      el.style.transform = `translateX(${x - from}px)`;
      letters();
    };
    const swap = (other, by) => { if (!calm()) other.animate([{ transform: `translateX(${by}px)` }, { transform: "none" }], { duration: 160, easing: EASE }); };
    el.onpointermove = (m) => {
      x = m.clientX;
      if (!moved && Math.abs(x - from) < 5) return;
      if (!moved) { moved = true; el.classList.add("moving"); timer = setInterval(follow, 30); }
      follow();
    };
    el.onpointerup = el.onpointercancel = () => {
      clearInterval(timer);
      el.onpointermove = el.onpointerup = el.onpointercancel = null;
      if (moved) { const order = $$(".sh-c", grid).map((n) => n.dataset.key); cols.sort((a, b) => order.indexOf(a.key) - order.indexOf(b.key)); }
      at = el.dataset.key;
      draw();
    };
  };
  const order = () => { $("#sh-dir").innerHTML = `${icon(c.up ? "sortasc" : "sortdesc")}${c.up ? "昇順" : "降順"}`; };
  draw(); order(); look();
  $("#sh-sort").onchange = (e) => { c.sort = e.target.value; c.up = ["title", "authors", "no", "date"].includes(c.sort); order(); look(); };
  $("#sh-dir").onclick = () => { c.up = !c.up; order(); look(); };
  $("#sh-undated").onchange = $("#sh-nodf").onchange = look;
  $("#sh-open").onclick = () => api("open_url", c.link);
  $("#sh-leave").onclick = leaveSheet;
  $("#sh-save").onclick = async () => {
    const b = $("#sh-save"); b.disabled = true; b.textContent = T("書き込み中…");
    const want = { on: $("#sh-on").checked, tab: $("#sh-tab").value, head: Number($("#sh-head").value) || 1, sort: c.sort, up: c.up, undated: $("#sh-undated").checked, nodf: $("#sh-nodf").checked,
      columns: cols.map((x) => ({ ...x, name: gap(x) || x.key === "id" ? x.name : nameOf(x) })) };
    try { const r = await api("sheet_save", want); if ($("#sh-save") === b) closeModal(); toast(T("スプレッドシートに書き込みました（{n}本）", { n: num(r.written) }), "ok"); }
    catch (_) { b.disabled = false; b.innerHTML = `${icon("save")}${T("保存して書き込む")}`; }
  };
}

// ---------------------------------------------------------------- packs
/* The games of well-known lists: what of them is here, what can come by itself, and what has to be fetched by hand. The lists come
   with the program (packs.json), and newer ones from GitHub. */
const PACK_NOTES = { nhof: ["I Wanna Makerのステージは入れていません。"], ahof: ["I Wanna Makerのステージは入れていません。"] };
/** Games that do not come by themselves: what can be done about each. A file dropped on a row is that game. */
const awayText = (g) => (g.why === "page" ? toSite(AWAY.page[0], g.url) : T(AWAY[g.why][0]));
const AWAY = { page: ["ページを開く", "external"], discord: ["リンクをコピー", "copy"] };
const NODF = `<span class="badge nodf">デリフル未掲載</span>`;
const awayRow = (g, i) => `<div class="pa-row${g.landed ? " landed" : ""}" data-away="${i}"${g.owned_id ? "" : " data-take"} style="--i:${i}"><span class="pa-name"><b data-no-i18n>${g.about ? `<button class="pa-about" data-about data-tip="Fangame Libraryのページ">${esc(g.title || g.name)}</button>` : esc(g.title || g.name)}</b>${g.df_id ? "" : ` ${NODF}`}</span>${
  g.owned_id ? `<button class="btn small pa-have" data-page>${icon("check")}所持</button>` : AWAY[g.why] ? `<button class="btn small" data-page${g.why === "discord" ? ` data-tip="Discordに貼り付けると、そこからダウンロードできます"` : ""}>${icon(AWAY[g.why][1])}${awayText(g)}</button>` : `<span class="pa-none">非公開</span>`}</div>`;
const awayRows = (rows) => `<div class="pa-box">${rows.map((g, i) => awayRow(g, i)).join("")}</div>`;
const TAKE_NOTE = "ファイルを作品の行にドロップすると、カタログに入ります。";
const bindAway = (root, rows, then) => $$("[data-away]", root).forEach((el) => {
  const g = rows[Number(el.dataset.away)];
  el.take_ = g;
  el.taken_ = () => { const box = el.parentNode; el.outerHTML = awayRow(g, el.dataset.away); bindAway(box, rows, then); then?.(); };
  $("[data-about]", el)?.addEventListener("click", () => api("open_url", g.about));
  $("[data-page]", el)?.addEventListener("click", () => {
    if (g.owned_id) goStatGame(g.owned_id, null);
    else if (g.why === "discord") copyText(g.url);
    else api("open_url", g.url);
  });
});
/** A file dropped on the row of a game: into the catalog as that game, without the questions of the usual dialog. */
async function takeFile(el, paths) {
  if (paths.length > 1) { toast("ファイルは1つずつドロップしてください", "error"); return; }
  const g = typeof el.take_ === "function" ? await el.take_(paths[0]) : el.take_;
  if (!g) return;
  el.classList.add("taking");
  const r = await api("analyze_paths", paths).catch(() => null);
  if (!r?.rows.length) {
    el.classList.remove("taking");
    if (r) toast(T("{name} を追加できませんでした：{reason}", { name: g.name, reason: T(r.skipped[0]?.reason || "") }), "error");
    return;
  }
  if (r.rows.length > 1) { el.classList.remove("taking"); showRegister(r, el.closest("#modal") && S.bulkAgain); return; }  // several games in it: the person says which is which
  S.taken = (ev) => { S.taken = null; el.classList.remove("taking"); if (ev.done.length && el.isConnected) { g.owned_id = ev.done[0].id; g.landed = true; el.taken_(); } };
  const row = { source: r.rows[0].source, name: g.name, df_id: g.df_id || null, title: g.title || g.name, author: "", note: g.note || r.rows[0].note };
  if (!await api("register", [row], S.state?.settings.register_mode || "move", r.works)) { S.taken = null; el.classList.remove("taking"); api("add_cancel", r.works); toast("今のゲームの追加が終わってから、もう一度追加してください", "error"); }
}
/** key: a pack, or a part of one ("clear/A-Side"), or an author ("au:Name"). */
function openPack(key) {
  if (isAuthor(key)) { openAuthor(key.slice(3)); return; }
  const [id, part] = key.split("/");
  prefs.pack = id; if (part) prefs.packPart = { ...prefs.packPart, [id]: part };
  savePrefs(); show("packs");
}
/** Drawn at once from what is known, and again only when the answer says something else. */
async function renderPacks() {
  if (S.packs) paintPacks();
  const text = JSON.stringify(await api("packs"));
  if (S.packs && text === S.packs.text) return;
  const had = S.packs && new Set(S.packs.flatMap((p) => ownedIn(p))), first = !S.packs;
  S.packs = JSON.parse(text); Object.defineProperty(S.packs, "text", { value: text });
  S.landed = had ? new Set(S.packs.flatMap((p) => ownedIn(p)).filter((k) => !had.has(k))) : new Set();  // what came just now shows itself
  paintPacks(first);
  S.landed.clear();
}
const packGames = (p) => [...new Map(p.parts.flatMap((q) => q.tiers.flatMap((t) => t.games)).map((g) => [g.key, g])).values()];
const ownedIn = (p) => packGames(p).filter((g) => g.owned_id).map((g) => g.key);
/** Three pictures of a pack, one behind the other; they move apart under the pointer. */
function packFan(p) {
  const all = packGames(p).filter((g) => g.thumb), pick = [0, .4, .8].map((x) => all[Math.floor(x * all.length)]).filter(Boolean);
  return `<span class="pk-fan">${[...new Set(pick)].map((g, i) => `<span style="--n:${i}">${statThumb(g)}</span>`).join("")}</span>`;
}
/** What the download button of a section says. It opens the dialog as long as there is anything left, also what has to be fetched by hand. */
function packGet(tiers) {
  const all = (k) => new Set(tiers.flatMap((t) => t[k])).size, n = all("keys") || all("left"), gone = all("gone"), more = all("more");
  if (n) return { html: `${icon("download")}${T("{n}作品をダウンロード", { n })}` };
  if (!gone && more) return { html: T("別バージョンを選ぶ") };
  return { done: !gone, html: gone ? T("残り{n}作品（非公開）", { n: gone }) : `${icon("check")}${T("すべて所持")}` };
}
/** The same as a button. label: said instead of the number, while there is something to fetch. */
function packButton(tiers, attr, label = "") {
  const r = packGet(tiers), whole = label && tiers.some((t) => t.keys.length || t.left.length);
  return `<button class="btn small${whole ? " dl" : r.done ? " done" : ""}" ${attr}${r.done ? " disabled" : ""}>${whole ? `${icon("download")}${label}` : r.html}</button>`;
}
async function showPack(on, call, what) {
  await api(call, what, on);
  await refreshCatalog();
  toast(on ? "カタログに表示しました" : "カタログから隠しました。ゲームはそのままです", "ok");
}
/** The "+3" of a pack goes away once the pack was looked at. Which games they are stays there until another pack is chosen. */
function packSeen(p) {
  S.packNew[p.id] = p.added; p.added = [];
  api("packs_seen", p.id);
  setTimeout(() => $(`.pk-item[data-id="${p.id}"] .pk-new`)?.animate([{ transform: "none", opacity: 1 }, { transform: "scale(1.35)", opacity: 1, offset: .35 }, { transform: "scale(0)", opacity: 0 }], { duration: calm() ? 1 : 380, easing: EASE, fill: "forwards" }), 500);
}
function paintPacks(first = false) {
  S.packNew ||= {};
  const p = S.packs.find((x) => x.id === prefs.pack) || S.packs[0], body = $("#fs-body"), list = $("#fs-list");
  if (!p) { list.innerHTML = ""; body.innerHTML = `<div class="empty">パックのデータがありません</div>`; return; }
  const items = S.packs.map((x, i) => `<button class="pk-item" data-id="${x.id}" style="--i:${i}">${packFan(x)}<span class="pk-n"><b class="nm" data-no-i18n>${esc(x.name)}</b><span>${T("{n}作品", { n: x.of })}${x.added.length ? `<span class="pk-new" data-tip="${esc(T("この2週間でリストに増えた作品：{n}", { n: x.added.length }))}">+${x.added.length}</span>` : ""}</span></span></button>`).join("");
  if (list.html_ !== items) { list.html_ = items; list.innerHTML = items; list.classList.toggle("coming", first); }
  $$(".pk-item", list).forEach((b) => {
    b.classList.toggle("on", b.dataset.id === p.id);
    b.onclick = () => { if (b.dataset.id === p.id) return; delete S.packNew[prefs.pack]; prefs.pack = b.dataset.id; savePrefs(); paintPacks(); body.scrollTop = 0; };
  });
  const at = `${p.id} ${prefs.packPart?.[p.id]}`;  // drawn again because something changed: the cards do not come in anew
  const same = body.dataset.at === at, other = body.dataset.at?.split(" ")[0] !== p.id, scroll = body.scrollTop;
  body.classList.toggle("same", same); body.dataset.at = at;
  const part = p.parts.find((q) => q.name === prefs.packPart?.[p.id]) || p.parts[0], whole = p.parts.flatMap((q) => q.tiers), alone = p.parts.length === 1 && part.tiers.length === 1;
  if (p.added.length) packSeen(p);
  const fresh = S.packNew[p.id] || [];
  body.innerHTML = `<div class="card pk-head${other ? " fresh-head" : ""}"><div class="pk-top"><h2><span data-no-i18n>${esc(p.name)}</span><small>${T("{n}作品", { n: p.of })}</small></h2><button class="btn small" id="fs-page">${icon("external")}元のリストを開く</button><button class="btn small dl" id="fs-all">${icon("download")}全作品をダウンロード</button></div>
      <div class="pk-facts"><span>${icon("shelf")}${T("所持 {n}", { n: `${num(p.have)}/${num(p.of)}` })}</span><span class="ok">${icon("check")}${T("クリア {n}", { n: `${num(p.cleared)}/${num(p.of)}` })}</span>
        ${(PACK_NOTES[p.id] || []).map((x) => `<span class="hint">${x}</span>`).join("")}
        <label class="pk-show"><span>カタログに表示</span><input type="checkbox" class="switch" id="pk-show"${whole.some((t) => t.shown) ? " checked" : ""}></label></div>
      ${fresh.length ? `<div class="pk-note"><b>${T("最近リストに増えた作品（{n}）", { n: fresh.length })}</b> <span data-no-i18n>${fresh.map(esc).join(", ")}</span></div>` : ""}</div>
    ${p.parts.length > 1 ? `<div class="fs-parts"><div class="seg" id="fs-parts" data-no-i18n>${p.parts.map((q) => `<button class="seg-btn${q === part ? " active" : ""}" data-p="${esc(q.name)}">${esc(q.name)}<small>${q.of}</small></button>`).join("")}</div>${packButton(part.tiers, `id="fs-part"`)}</div>` : ""}
    ${part.tiers.map((t, i) => (!t.of ? "" : `${alone || part.tiers.length === 1 ? "" : `<div class="fs-tier"><h3 data-no-i18n>${esc(t.name)}</h3><span class="hint">${T("{n}作品", { n: t.of })}</span>${packButton([t], `data-tier="${i}"`)}</div>`}
      <div class="rows tiles au-list pk-games">${t.games.map((g, n) => `<div class="drow${stateCls(g.marks)}${S.landed?.has(g.key) ? " landed" : ""}" role="button" tabindex="0" data-k="${esc(g.key)}" style="--i:${n}">${cardHtml({ pic: statThumb(g), name: g.title, marks: g.marks, owned: g.owned_id, r: g.rating, d: g.difficulty, by: g.authors.join(", "), warn: g.df_id ? "" : NODF })}</div>`).join("")}</div>`)).join("")}`;
  if (same) body.scrollTop = scroll;
  const go = (tiers, ...names) => openBulk([p.name, ...names].join(" "), tiers.flatMap((t) => t.keys), { tiers: tiers.map((t) => t.key) });
  $("#fs-page").onclick = () => api("open_url", p.page);
  $("#fs-all").onclick = () => go(whole);
  $("#pk-show").onchange = (e) => showPack(e.target.checked, "show_packs", [p.id]);
  $("#fs-part")?.addEventListener("click", () => go(part.tiers, part.name));
  $$("#fs-parts .seg-btn").forEach((b) => b.onclick = () => { prefs.packPart = { ...prefs.packPart, [p.id]: b.dataset.p }; savePrefs(); paintPacks(); });
  $$("[data-tier]", body).forEach((b) => b.onclick = () => { const t = part.tiers[Number(b.dataset.tier)]; go([t], ...(p.parts.length > 1 ? [part.name] : []), t.name); });
  const games = new Map(part.tiers.flatMap((t) => t.games).map((g) => [g.key, g]));
  $$(".pk-games .drow", body).forEach((el) => bindCard(el, games.get(el.dataset.k), "packs"));
}
function bindCard(el, g, from) {
  const go = () => (g.df_id ? openGame(g.df_id, { from }) : g.owned_id ? goStatGame(g.owned_id, null) : g.page || g.why === "page" ? api("open_url", g.page || g.url) : g.why === "discord" ? copyText(g.url) : toast("この作品は非公開です"));
  el.onclick = go;
  el.onkeydown = (e) => { if (e.key === "Enter" && e.target === el) go(); };
  el.oncontextmenu = (e) => { e.preventDefault(); showCtx(e.clientX, e.clientY, [{ head: g.title }, g.owned_id && { label: "カタログで見る", icon: "shelf", action: () => goStatGame(g.owned_id, g.df_id) }, g.df_id && { label: "Delicious Fruitの作品ページ", icon: "cherry", action: go }, !g.df_id && !g.page && AWAY[g.why] && { label: awayText(g), icon: AWAY[g.why][1], action: () => (g.why === "discord" ? copyText(g.url) : api("open_url", g.url)) }, g.page && { label: "Fangame Libraryのページ", icon: "external", action: () => api("open_url", g.page) }]); };
}
/** Many games at once: what comes by itself, what has to be fetched by hand, and whether there is room.
    tiers: the parts of a pack, or author: whose games they are; the catalog shows them then. */
async function openBulk(name, keys, { tiers = null, author = "" } = {}) {
  S.bulkAgain = () => openBulk(name, keys, { tiers, author });
  const wait = setTimeout(() => openModal(["まとめてダウンロード", name], `<div class="empty">${spinner(true)}</div>`, "", "narrow"), 150);
  let r;
  try { r = await api("bulk_plan", keys, tiers, author); } finally { clearTimeout(wait); }
  const own = new Set(r.choices.filter((c) => !c.have).map((c) => c.options[0].key).filter(Boolean)), picked = new Set();
  const tall = (c) => c.options.length > 2 || c.options.reduce((n, o) => n + o.label.length, 0) > 14;
  r.choices.sort((a, b) => tall(b) - tall(a));  // those that need two lines side by side
  for (const c of r.choices) c.options.forEach((o) => { o.on = o.done; });
  // two versions of a game are one game; the options of a choice between two games are counted each
  const gets = (c) => { const on = c.options.filter((o) => o.on && o.key && !o.done).length; return c.apart ? on : Math.min(1, on); };
  const count = () => r.count - own.size + r.choices.reduce((n, c) => n + gets(c), 0);
  const have = () => r.have + r.pages.filter((g) => g.owned_id).length + r.choices.filter((c) => c.landed && !c.have).length;  // with what was dropped here meanwhile
  const after = () => have() + r.count - own.size + r.choices.filter((c) => !c.landed && !c.have && c.options.some((o) => o.on && o.key && !o.done && o.counts)).length;
  const size = () => r.choices.flatMap((c) => c.options).reduce((n, o) => n + (picked.has(o.key) ? o.size : 0) - (own.has(o.key) ? o.size : 0), r.size);
  // the versions of a game: those with a key come by themselves, the others are fetched from their page and dropped on the box
  const byHand = (o) => !o.key && !o.done;
  /** Everything chosen here is settled: it comes with the download, or its file is in the catalog. As long as it is not, a file can be dropped. */
  const ready = (c) => c.options.some((o) => o.on && (o.landed || (o.key && !o.done))) && !c.options.some((o) => o.on && byHand(o));
  const option = (c, o, i) => `<span class="bk-opt${o.done ? " here" : o.on ? " on" : ""}"><button data-opt="${i}" aria-pressed="${!!o.on}">${o.done ? icon("check") : `<i class="bk-tick">${icon("check")}</i>`}<span>${esc(T(o.label))}</span>${o.done || o.had ? `<small>${T("所持")}</small>` : o.key ? `<small>${fmtSize(o.size)}</small>` : ""}</button>${byHand(o) ? `<button class="bk-page" data-open="${i}" data-tip="${esc(toSite("ページを開く", o.url))}" aria-label="${esc(toSite("ページを開く", o.url))}">${icon("external")}</button>` : ""}</span>`;
  const choice = (c, i) => `<div class="bk-choice${ready(c) ? " ready" : ""}" data-c="${i}"${ready(c) ? "" : " data-take"}><b data-no-i18n>${esc(c.name)}</b><div>${c.options.map((o, k) => option(c, o, k)).join("")}</div></div>`;
  const kinds = [["どちらの作品をダウンロードしますか？（{n}作品）", "<span>別々の作品です。両方選ぶと、カタログにも別々に入ります。</span>", r.choices.filter((c) => c.apart && !c.have)],
    ["どのバージョンで遊びますか？（{n}作品）", "<span>いくつでも選べます。選んでいない作品はダウンロードされません。</span>", r.choices.filter((c) => !c.apart && !c.have)],
    ["持っている作品の別バージョン（{n}作品）", "<span>欲しいものだけ選んでください。今あるバージョンはそのまま残ります。</span>", r.choices.filter((c) => c.have)]];
  const ask = (ic, title, note, body) => `<section class="bk-ask"><h3><i>${icon(ic)}</i>${title}</h3><p>${note}</p>${body}</section>`;
  const any = r.count || r.choices.some((c) => c.options.some((o) => o.key && !o.done));  // there is something the button can fetch
  const sections = (some) => some.filter(([, , list]) => list.length).map(([title, note, list]) => ask("select", T(title, { n: list.length }), `${note}${list.some((c) => c.options.some(byHand)) ? `<span><i class="bk-ico">${icon("external")}</i><span>が付いたバージョンは、そこからページを開き、ダウンロードしたファイルを枠にドロップしてください。</span></span>` : ""}`, `<div class="bk-choices${list[0].apart ? " apart" : ""}">${list.map((c) => choice(c, r.choices.indexOf(c))).join("")}</div>`)).join("");
  openModal(["まとめてダウンロード", name], `<div class="bk-sum"><div><b id="bk-n"></b><span>ダウンロードする作品</span></div><div><b id="bk-size"></b><span>サイズ（圧縮）</span></div><div id="bk-free"><b>${fmtSize(r.free)}</b><span>ディスクの空き</span></div></div>
    <div class="bad-text bk-tight" id="bk-tight" hidden></div>
    <div class="bk-top"><div class="hint">${[`<span id="bk-after"></span>`, any ? T("1作品ずつ順番にダウンロードして、カタログに追加します。途中で中止しても、終わった分は残ります。") : ""].filter(Boolean).join("<br>")}</div>
    ${any ? `<label class="bk-fold"><span>${author ? "カタログにこの作者の作品を表示する" : "カタログにこのパックを表示する"}</span><input type="checkbox" class="switch" id="bk-fold"${prefs.bulkFolder === false ? "" : " checked"}></label>` : ""}</div>
    ${sections(kinds.slice(0, 2))}
    ${r.pages.length ? ask("info", T("この{n}作品は自動でダウンロードできません", { n: r.pages.length }), TAKE_NOTE, `<div class="bk-pages" id="bk-pages">${awayRows(r.pages)}</div>`) : ""}
    ${sections(kinds.slice(2))}`,
    `<span></span><div style="display:flex;gap:8px">${author ? `<button class="btn" id="bk-back">戻る</button>` : `<button class="btn" data-close>${any ? "キャンセル" : "閉じる"}</button>`}${any ? `<button class="btn dl" id="bk-go"></button>` : ""}</div>`, r.choices.length + r.pages.length > 5 ? "bulk-box" : "bulk-box less");
  const paint = () => {
    const bytes = size(), need = r.need + (bytes - r.size) * 2, tight = !!r.count && r.free < need, go = $("#bk-go");
    $("#bk-n").textContent = num(count());
    const now = `${num(have())}/${num(r.all)}`;
    $("#bk-after").innerHTML = after() === have() ? T("カタログの所持数：{a}", { a: now }) : T("カタログの所持数：{a} → {b}", { a: now, b: `<b>${num(after())}/${num(r.all)}</b>` });
    $("#bk-size").textContent = r.unknown ? T("約{size}", { size: fmtSize(bytes) }) : fmtSize(bytes) || "0 MB";
    $("#bk-free").classList.toggle("bad-text", tight); $("#bk-tight").hidden = !tight;
    $("#bk-tight").textContent = tight ? T("展開まで入れると約{size}必要です。始めることはできますが、空きが少なくなったところで止まります。", { size: fmtSize(need) }) : "";
    if (go) { go.disabled = r.busy || !count(); go.innerHTML = `${icon("download")}${r.busy ? T("ほかのダウンロードが終わるまでお待ちください") : T("{n}作品をダウンロード", { n: num(count()) })}`; }
  };
  const bindChoice = (el) => {
    const c = r.choices[Number(el.dataset.c)];
    const mark = (o, on) => { o.on = on; if (o.key) on ? picked.add(o.key) : picked.delete(o.key); const b = $(`[data-opt="${c.options.indexOf(o)}"]`, el); b.parentNode.classList.toggle("on", on); b.setAttribute("aria-pressed", on); };
    /** Which version a dropped file is: the one that waits for a file; of several, the one its link names, else the person says. */
    el.take_ = async (path) => {
      const left = c.options.filter((o) => !o.done), wait = left.filter((o) => o.on && byHand(o)), among = wait.length ? wait : left;
      const o = among.length === 1 ? among[0] : among.find((x) => fileOf(x.url) && fileOf(x.url) === fileOf(path)) || await askVersion(c, among);
      if (!o) return null;
      el.taken_ = () => {
        if (got.owned_id) api("version_here", o.key || o.url, got.owned_id);
        o.done = o.landed = o.on = true; picked.delete(o.key); c.landed ||= o.counts;
        const next = Object.assign(document.createElement("div"), { innerHTML: choice(c, el.dataset.c) }).firstChild;
        next.classList.add("landed"); el.replaceWith(next); bindChoice(next); paint();
      };
      const got = { name: o.name, df_id: o.df_id, note: c.apart || o === c.options[0] ? "" : o.name };
      return got;
    };
    $$("[data-open]", el).forEach((b) => b.onclick = () => api("open_url", c.options[Number(b.dataset.open)].url));
    $$("[data-opt]", el).forEach((b) => b.onclick = () => {
      const o = c.options[Number(b.dataset.opt)];
      if (o.done) return;
      mark(o, !o.on);
      el.classList.toggle("ready", ready(c)); el.toggleAttribute("data-take", !ready(c));
      paint();
    });
  };
  paint();
  if (r.pages.length) bindAway($("#bk-pages"), r.pages, paint);
  $$(".bk-choice").forEach(bindChoice);
  $("#bk-back")?.addEventListener("click", () => openAuthor(author));
  $("#bk-fold")?.addEventListener("change", (e) => { prefs.bulkFolder = e.target.checked; savePrefs(); });
  $("#bk-go")?.addEventListener("click", async () => {
    const n = count(), put = prefs.bulkFolder !== false, again = r.choices.filter((c) => c.have || c.options.some((o) => o.done)).flatMap((c) => [c.key, `df:${c.df_id}`]), asked = new Set(r.choices.flatMap((c) => [c.key, ...c.options.map((o) => o.key)]));
    closeModal();
    getBulk([...keys.filter((k) => !asked.has(k)), ...picked], n, name, put ? tiers : null, again, put ? author : "");
  });
}
/** The name of the file an address or a path ends in, to compare two of them. "" when it does not end in one. */
const fileOf = (at) => { let name = String(at || "").replace(/[?#].*$/, "").replace(/\/(file\/?)?$/, "").split(/[\\/]/).pop(); try { name = decodeURIComponent(name.replace(/\+/g, " ")); } catch (_) { /* as it is */ } return /\.\w{2,4}$/.test(name) ? name.replace(/\.\w+$/, "").toLowerCase().replace(/[\s_]+/g, " ") : ""; };
const askVersion = (c, among) => new Promise((done) => {
  const box = openOver(["どのバージョンのファイルですか？", c.name], `<div class="ov-pick">${among.map((o, i) => `<button class="btn" data-i="${i}">${esc(T(o.label))}</button>`).join("")}</div>`, "", () => done(null));
  $$("[data-i]", box).forEach((b) => b.onclick = () => { done(among[Number(b.dataset.i)]); box.close_(); });
});
async function getBulk(keys, n, name, tiers = null, again = null, author = "") {
  if (S.download) { toast("ほかのダウンロードが終わるまでお待ちください", "error"); return; }
  onDownload({ state: "start", df_id: null, name: "", batch: { name, at: 1, of: n } });
  if (await api("bulk_start", keys, name, tiers, again, author).catch(() => null)) return;
  endTask("download"); S.download = null; paintDownload();
}

// ---------------------------------------------------------------- save data
const SAVE_WHY = { before: "起動前", played: "終了後", manual: "手動", restore: "戻す前", recycle: "ごみ箱に入れる前" };
async function openSaves(id, title) {
  const d = await api("saves_info", id);
  openModal(["セーブデータ", title], `
    <div class="row sv-place"><code class="grow">${esc(d.folder)}</code><button class="btn small" id="sv-open"${d.exists ? "" : " disabled"}>${icon("folder")}開く</button></div>
    ${d.studio ? `<div class="field"><div class="row between"><span class="label">このゲーム専用の保存先に分ける</span><input type="checkbox" class="switch" id="sv-own"${d.mode === "own" ? " checked" : ""}${d.running ? " disabled" : ""}></div>
      <div class="hint">${d.others.length ? T("保存先のフォルダ名が次のゲームと同じです：{names}", { names: `<b data-no-i18n>${d.others.map(esc).join(", ")}</b>` }) + "<br>" : ""}分けると、Cherry Shelfから起動したときだけ専用の保存先を使います。</div>
      <div class="sv-how" id="sv-how"><div>${splitChoices(true)}<div class="row"><button class="btn small" id="sv-how-no">やめる</button><button class="btn primary small" id="sv-how-ok">分ける</button></div></div></div></div>` : ""}
    <div class="section-title" style="margin-top:12px">自動バックアップ<span class="grow"></span><button class="btn small" id="sv-now">${icon("save")}今の状態を保存</button></div>
    <div class="hint" style="margin-bottom:8px">${T("起動前と終了後に、セーブデータが変わっていれば保存します（最新{n}回分）。", { n: d.keep })}</div>
    <div class="save-list">${d.backups.length ? `<div class="bk-row saves head"><span>日時</span><span>種類</span><span class="n">デス</span><span class="n">タイム</span><span class="n">容量</span><span></span></div>` + d.backups.map((b) => `<div class="bk-row saves"><b>${esc(fmtStamp(b.made_at))}</b><span>${SAVE_WHY[b.why] || ""}</span>
      <span class="n">${b.deaths != null ? num(b.deaths) : ""}</span><span class="n">${esc(b.time || "")}</span><span class="n">${fmtSize(b.size)}</span><button class="btn small" data-sv="${esc(b.id)}"${d.running ? " disabled" : ""}>この時点に戻す</button></div>`).join("") : `<div class="hint">まだありません</div>`}</div>`,
    `<button class="btn ghost" id="sv-dir"${d.backups.length ? "" : " disabled"}>${icon("folder")}バックアップの場所</button><button class="btn" id="sv-close">閉じる</button>`, "wide");
  $("#sv-close").onclick = closeModal;
  $("#sv-open").onclick = () => api("open_save_folder", id, false);
  $("#sv-dir").onclick = () => api("open_save_folder", id, true);
  $("#sv-now").onclick = async () => { const made = await api("save_backup_now", id); toast(made ? "セーブをバックアップしました" : "前回のバックアップから変わっていません", made ? "ok" : "info"); openSaves(id, title); };
  $("#sv-own")?.addEventListener("change", async (e) => {
    const ask = e.target.checked && d.mode !== "own" && !d.own_exists && d.shared_exists;
    $("#sv-how").classList.toggle("open", ask);
    if (ask || (!e.target.checked && d.mode !== "own")) return;  // first how to do it, right under the switch
    if (!e.target.checked) await api("set_save_mode", id, "shared", false).catch(() => {});
    else await api("set_save_mode", id, "own", false).catch(() => {});
    openSaves(id, title);
  });
  $("#sv-how-no")?.addEventListener("click", () => { $("#sv-own").checked = false; $("#sv-how").classList.remove("open"); });
  $("#sv-how-ok")?.addEventListener("click", async () => {
    try { await applySplit(id); } catch (_) { return; }
    toast("専用の保存先に分けました", "ok");
    openSaves(id, title);
  });
  $$("[data-sv]").forEach((b) => b.onclick = async () => {
    const it = d.backups.find((x) => x.id === b.dataset.sv);
    const ok = await confirmModal("セーブを戻す", T("「{title}」のセーブを {date} の状態に戻します。<br>今のセーブは先にバックアップするので、あとで戻せます。", { title: esc(title), date: esc(fmtStamp(it.made_at)) }), "戻す", true);
    if (ok) { try { const n = await api("save_restore", id, it.id); toast(T("セーブを戻しました（{n}ファイル）", { n }), "ok"); } catch (_) { /* shown */ } }
    openSaves(id, title);
  });
}
/** The ways to give a game its own save folder; the first one is chosen. */
const splitChoices = (hasSaves, more = []) => `<div class="sv-choices">${[
  ...(hasSaves ? [["bring", "今のセーブをコピーして分ける", "続きから遊べます。元のセーブデータも残ります。"]] : []),
  ["new", "セーブなしで分ける", hasSaves ? "はじめから遊びたいときや、今のセーブデータが別のゲームのものだったときに選びます。" : "はじめから遊びます。"], ...more,
].map(([v, label, note], i) => `<label class="sv-choice"><input type="radio" name="sv-how" value="${v}"${i ? "" : " checked"}><span><b>${label}</b><span class="hint">${note}</span></span></label>`).join("")}</div>`;
const applySplit = (id) => { const how = $("input[name=sv-how]:checked").value; return api("set_save_mode", id, how === "shared" ? "shared" : "own", how === "bring"); };
/** A Studio game whose save folder other games use as well: asked once, before the first start. */
function askSaveSplit(id, title, ask, then) {
  openModal(["セーブの保存先を選ぶ", title], `<div style="line-height:1.75;margin-bottom:12px">${ask.others.length
    ? T("保存先のフォルダ名が次のゲームと同じです：{names}", { names: `<b data-no-i18n>${ask.others.map(esc).join(", ")}</b>` })
    : T("保存先のフォルダ名（<code>{name}</code>）は、ほかのゲームでもよく使われる名前です。", { name: esc(ask.name) })}<br>
    そのままだとセーブが混ざったり、上書きされたりすることがあります。</div>
    ${splitChoices(ask.has_saves, [["shared", "分けない", "ゲーム本来の保存先をそのまま使います。"]])}
    <div class="hint" style="margin-top:10px">あとから右の詳細の「セーブデータ」で変えられます。</div>`,
    `<span></span><div style="display:flex;gap:8px"><button class="btn" id="sa-no">キャンセル</button><button class="btn primary" id="sa-ok">${icon("play")}この設定で起動</button></div>`, "wide alert");
  $("#sa-no").onclick = closeModal;
  $("#sa-ok").onclick = async () => {
    try { await applySplit(id); } catch (_) { return; }
    closeModal();
    then();
  };
}

// ---------------------------------------------------------------- news and new versions
function paintBell() {
  const n = (S.state?.news || 0) + (S.state?.update ? 1 : 0), b = $("#bell");
  b.innerHTML = icon("bell") + (n ? `<b>${n > 99 ? "99+" : n}</b>` : "");
  b.classList.toggle("on", n > 0);
}
/* The bell opens a panel of its own under it instead of a dialog: whatever is being written stays open. */
const closeNews = () => { $("#news").hidden = true; $("#news").innerHTML = ""; $("#bell").setAttribute("aria-expanded", "false"); };
async function openNews(tab = "news") {
  const d = await api("news"), box = $("#news");
  const count = d.follows.authors.length + d.follows.tags.length;
  const chips = (kind, list) => list.length ? list.map((n) => `<span class="tag">${esc(n)}<button class="au-x" data-un="${kind}" data-name="${esc(n)}" data-tip="通知をやめる">${icon("x")}</button></span>`).join("") : `<span class="hint">まだありません</span>`;
  const row = (attr, g, title, note, side) => `<button class="news-row${g.unread ? " unread" : ""}" ${attr}="${g.id}">${thumbHtml(g.thumb)}<span class="grow"><b class="nm">${esc(title)}</b>${note}</span>${side}</button>`;
  const list = `
    ${d.update ? `<div class="up-box"><b>${T("Cherry Shelf v{v} が公開されています", { v: esc(d.update.version) })}</b><div class="hint">${T("今のバージョンは v{v} です。zipを今のフォルダに上書きすると更新できます（カタログとセーブはそのまま残ります）。", { v: esc(S.state.version) })}</div>
      ${d.update.notes ? `<pre class="up-notes selectable">${esc(d.update.notes)}</pre>` : ""}<button class="btn primary small" id="nw-up">${icon("external")}ダウンロードページ</button></div>` : ""}
    ${d.packs?.length ? adminNews(d.packs) : ""}
    ${d.games.length ? `<div class="section-title">カタログのゲームの更新</div>${d.games.map((g) => row("data-upd", g, g.title, `<span class="hint"><span class="nm">${g.old && g.new ? `${esc(g.old)} → ${esc(g.new)}` : esc((g.note || "").split("\n")[0])}</span></span>`, `<span class="hint">${fmtDate(g.date)}</span>`)).join("")}` : ""}
    ${d.items.length ? `<div class="section-title">新作</div>${d.items.map((g) => row("data-game", g, g.name, `<span class="hint"><span class="nm">${esc((g.authors || []).join(", "))}</span></span>`, `<span class="nw-side"><span class="tag">${esc(g.why)}</span><span class="hint">${g.release ? fmtDate(g.release) : T("日付不明")}</span></span>`)).join("")}` : ""}
    ${d.update || d.packs?.length || d.games.length || d.items.length ? "" : `<div class="empty">${icon("bell")}<div>新しいお知らせはありません</div>${count ? "" : `<div class="hint">作者やタグを登録すると、新作がDelicious Fruitに載ったときにここに表示されます。</div><button class="btn small" id="nw-go">${icon("plus")}作者・タグを登録</button>`}</div>`}`;
  const follow = `
    <div class="section-title">作者</div><div class="nw-tags">${chips("author", d.follows.authors)}</div>
    <div class="nw-add"><input type="text" id="nw-author" list="nw-authors" placeholder="作者名"><datalist id="nw-authors"></datalist><button class="btn small" id="nw-a">${icon("plus")}追加</button></div>
    <div class="section-title">タグ</div><div class="nw-tags">${chips("tag", d.follows.tags)}</div>
    <div class="nw-add"><input type="text" id="nw-tag" list="tag-list" placeholder="needle、avoidanceなど"><button class="btn small" id="nw-t">${icon("plus")}追加</button></div>
    <div class="hint">1日1回、作品データの更新時に確認します。タグは、作品にそのタグが付いたあとに通知されます。</div>`;
  box.innerHTML = `<div class="seg news-tabs"><button class="seg-btn${tab === "news" ? " active" : ""}" data-tab="news">お知らせ</button><button class="seg-btn${tab === "follow" ? " active" : ""}" data-tab="follow">通知する作者・タグ${count ? `<span class="n" data-no-i18n>${count}</span>` : ""}</button></div>
    <div class="news-body${tab === "follow" ? " follow" : ""}">${tab === "news" ? list : follow}</div>`;
  box.hidden = false;
  $("#bell").setAttribute("aria-expanded", "true");
  $$("[data-tab]", box).forEach((b) => b.onclick = () => openNews(b.dataset.tab));
  $("#nw-go")?.addEventListener("click", () => openNews("follow"));
  $("#nw-up")?.addEventListener("click", () => api("open_url", d.update.url));
  $$("[data-game]", box).forEach((b) => b.onclick = () => { closeNews(); closeModal(); openGame(Number(b.dataset.game), { from: "df" }); show("df"); });
  $$("[data-find]", box).forEach((b) => b.onclick = () => { closeNews(); closeModal(); openAdmin("packs"); });
  $$("[data-upd]", box).forEach((b) => b.onclick = () => { closeNews(); closeModal(); show("catalog"); S.group = "all"; renderGroups(); renderCatalog(); showOwnedDetail(Number(b.dataset.upd)); });
  $$("[data-un]", box).forEach((b) => b.onclick = async () => { await api("set_follow", b.dataset.un, b.dataset.name, false); openNews("follow"); });
  const add = async (kind, id) => { const el = $(id); if (!el.value.trim()) return; await api("set_follow", kind, el.value, true); await openNews("follow"); $(id)?.focus(); };
  if (tab === "follow") {
    $("#nw-a").onclick = () => add("author", "#nw-author");
    $("#nw-t").onclick = () => add("tag", "#nw-tag");
    $("#nw-author").onkeydown = (e) => { if (e.key === "Enter" && !e.isComposing) add("author", "#nw-author"); };
    $("#nw-tag").onkeydown = (e) => { if (e.key === "Enter" && !e.isComposing) add("tag", "#nw-tag"); };
    let timer = 0;
    $("#nw-author").oninput = (e) => { clearTimeout(timer); timer = setTimeout(async () => {
      const hits = await api("author_search", e.target.value);
      const names = $("#nw-authors"); if (names) names.innerHTML = hits.map((h) => `<option value="${esc(h.name)}">`).join("");
    }, 200); };
  }
  if (tab === "news" && [...d.items, ...d.games, ...(d.packs || [])].some((g) => g.unread)) { await api("news_read"); await refreshState(); }
}
function onAppUpdate(ev) {
  if (ev.state === "found") toast(T("Cherry Shelfの新しいバージョン（v{v}）が公開されています。右上のベルから確認できます", { v: ev.version }), "info");
  else if (ev.state === "none") toast("Cherry Shelfは最新です", "ok");
  else toast(ev.message, "error");
  refreshState();
}

// ---------------------------------------------------------------- the overlay for OBS
/** A button that puts a page into OBS when it is dragged there. Not a link: pywebview cancels the
    dragging of links. OBS reads the name and size of the new source from the address. */
const OBS_DRAG = () => `<div class="btn primary obs-drag" id="obs-drag" role="button" draggable="true">${icon("plus")}OBSの画面へドラッグして追加</div>`;
function bindObsDrag(url, name, size) {
  const el = $("#obs-drag");
  el.ondragstart = (e) => {
    const { width, height } = size();
    e.dataTransfer.setData("text/uri-list", `${url}?layer-name=${encodeURIComponent(name)}&layer-width=${width}&layer-height=${height}`);
    e.dataTransfer.effectAllowed = "copyLink";
  };
  el.onclick = () => toast("このボタンを、OBSの画面までドラッグしてください", "info");
}
const OBS_STYLES = [["simple", "シンプル"], ["text", "文字だけ"], ["ribbon", "リボン"], ["pill", "カプセル"], ["score", "スコア"], ["slant", "ななめ"], ["retro", "レトロ"], ["mincho", "明朝"], ["frame", "フレーム"], ["stitch", "ステッチ"], ["bubble", "ふきだし"], ["hand", "手書き"]];
/** The overlay is drawn by OBS, which does not know the theme of this window. */
const sendObsTheme = () => api("set_obs_theme", resolveTheme(loadTheme()).accent).catch(() => {});
async function openObs() {
  await sendObsTheme();
  let d = await api("obs_state"), c = d.config;
  const seg = (key, list) => `<div class="seg" data-seg="${key}">${list.map(([v, l]) => `<button class="seg-btn${c[key] === v ? " active" : ""}" data-v="${v}">${l}</button>`).join("")}</div>`;
  const sw = (key, label) => `<div class="row between"><span>${label}</span><input type="checkbox" class="switch" data-sw="${key}"${c[key] ? " checked" : ""}></div>`;
  const range = (key, label, min, max, step) => `<label class="slider"><span>${label}</span><input type="range" data-range="${key}" min="${min}" max="${max}" step="${step}" value="${c[key]}"><output></output></label>`;
  openModal("OBS用オーバーレイ", `
    <div class="obs-on"><div><b>OBSに表示する</b><div class="hint" id="obs-err"></div></div><input type="checkbox" class="switch" data-sw="on"${c.on ? " checked" : ""}></div>
    <div class="obs-prev"><div id="obs-prev"></div></div>
    <div class="row between obs-look"><b>見た目</b><div class="row"><label id="obs-color"><span>背景</span><input type="color"></label><label id="obs-accent"><span>アクセント</span><input type="color"></label></div></div>
    <div class="obs-styles">${OBS_STYLES.map(([v, l]) => `<button data-style="${v}"${c.style === v ? ` class="on"` : ""}><span class="obs-mini"><span data-no-i18n></span></span><span class="tn">${l}</span></button>`).join("")}</div>
    <div class="obs-cols"><div>${sw("title", "作品名")}${sw("deaths", "デス")}${sw("time", "タイム")}${sw("labels", "「Death」「Time」の文字")}${sw("date", "今日の日付")}</div>
      <div><div class="row between"><span>並べ方</span>${seg("layout", [["row", "横"], ["column", "縦"]])}</div>
        <div class="row between"><span>文字の位置</span>${seg("align", [["left", "左"], ["center", "中央"], ["right", "右"]])}</div>
        <div class="row between"><span>見本の作品名</span><input type="text" id="obs-sample" maxlength="100" placeholder="${esc(d.sample.title)}" value="${esc(c.sample)}"></div>
        <div class="row between"><span>よく使う横幅</span><div class="row"><button class="btn small" data-w="240">240px</button><button class="btn small" data-w="480">480px</button></div></div>
        <div class="row between" id="obs-date"><span>日付の表し方</span><div class="row"><select id="obs-format" data-no-i18n>${CHOSEN}${OVERLAY_DATES.map((f) => `<option value="${f}"${c.format === f ? " selected" : ""}>${overlayDate(f)}</option>`).join("")}</select>${seg("place", [["top", "上"], ["bottom", "下"], ["inline", "横"]])}</div></div></div></div>
    <div class="field obs-ranges">${range("width", "横幅", 200, 1920, 2)}${range("size", "文字の大きさ", 14, 80, 1)}${range("back", "背景の濃さ", 0, 100, 5)}</div>
    <div class="field"><div class="row"><code style="flex:1">${esc(d.url)}</code><button class="btn small" id="obs-copy">${icon("copy")}コピー</button></div>
      <details class="more"><summary>${icon("down")}<span>うまく表示されないとき・大きさを変えたとき</span></summary><ul class="plain-list">
        <li>見た目を変えたときや手動で追加するときは、OBSの「ブラウザ」のプロパティで、幅と高さを下の数値に合わせてください。</li>
        <li>OBSに何も表示されないときは、このソースを選んで「再読み込み」を押してください。</li>
        <li>ゲームを遊んでいない間は何も表示されません（この画面を開いている間は見本が表示されます）。</li>
        <li>デスとタイムは、読み取れるゲームでだけ表示されます。</li></ul></details></div>`,
    `<button class="btn ghost" id="obs-reset">${icon("refresh")}デフォルトに戻す</button><div class="obs-add"><span>OBSでの大きさ</span><b id="obs-size"></b>${OBS_DRAG()}</div><button class="btn" id="obs-close">閉じる</button>`, "");
  const body = $("#modal-body");
  const paint = () => {
    const size = overlaySize(c);
    $("#obs-prev").style.minWidth = `${c.width}px`;
    $("#obs-prev").style.zoom = 1;
    drawOverlay($("#obs-prev"), c, { ...d.sample, title: c.sample.trim() || d.sample.title }, d.labels);
    $("#obs-prev").style.zoom = Math.min(1, 96 / $("#obs-prev").offsetHeight);  // all of it is seen, also with the lines below each other
    $$("[data-style]", body).forEach((b) => {
      const look = { ...c, style: b.dataset.style, title: true, deaths: true, time: false, labels: true, date: false, layout: "row", align: "center", width: 300, size: 26, density: { [b.dataset.style]: Math.max(overlayBack(c, b.dataset.style), 60) } };
      drawOverlay($(".obs-mini > span", b), look, { title: "I wanna be", deaths: 128 }, d.labels);
      b.classList.toggle("on", c.style === b.dataset.style);
    });
    const colors = overlayColors(c), range = $("[data-range=back]", body), still = !colors[0];
    ["#obs-color input", "#obs-accent input"].forEach((q, i) => { const el = $(q); el.disabled = !colors[i]; el.value = colors[i] || "#888888"; el.closest("label").classList.toggle("obs-off", !colors[i]); });
    range.value = overlayBack(c); range.disabled = still; range.closest("label").classList.toggle("obs-off", still);
    $("#obs-date").classList.toggle("obs-off", !c.date);
    $$("#obs-date select, #obs-date button", body).forEach((e) => e.disabled = !c.date || (e.dataset.v === "inline" && (c.layout === "column" || !(c.deaths || c.time))));
    $("#obs-size").textContent = T("幅 {w} × 高さ {h}", { w: size.width, h: size.height });
    $$("[data-range]", body).forEach((el) => { const k = el.dataset.range, v = k === "back" ? overlayBack(c) : c[k]; el.nextElementSibling.textContent = k === "back" ? `${v}%` : `${v}px`; });
    const err = c.on ? d.error : "";
    $("#obs-err").textContent = err || (c.on ? "オンです。遊んでいるゲームをOBSに表示します。" : "オフです。オンにするまで、OBSには何も表示されません。");
    $("#obs-err").classList.toggle("bad-text", !!err);
    $(".obs-on").classList.toggle("on", c.on);
  };
  let timer;
  const save = () => { paint(); clearTimeout(timer); timer = setTimeout(async () => { await api("save_settings", { obs: c }); d = await api("obs_state"); if ($("#obs-prev")) paint(); }, 200); };
  $$("[data-sw]", body).forEach((el) => el.onchange = () => { c[el.dataset.sw] = el.checked; save(); });
  $$("[data-range]", body).forEach((el) => el.oninput = () => { const v = Number(el.value); if (el.dataset.range === "back") c.density = { ...c.density, [c.style]: v }; else c[el.dataset.range] = v; save(); });
  $$("[data-seg]", body).forEach((box) => $$(".seg-btn", box).forEach((b) => b.onclick = () => { c[box.dataset.seg] = b.dataset.v; $$(".seg-btn", box).forEach((x) => x.classList.toggle("active", x === b)); save(); }));
  $$("[data-style]", body).forEach((b) => b.onclick = () => { c.style = b.dataset.style; save(); });
  ["#obs-color input", "#obs-accent input"].forEach((q, i) => $(q).oninput = (e) => { const own = [...(c.palette[c.style] || ["", ""])]; own[i] = e.target.value; c.palette = { ...c.palette, [c.style]: own }; save(); });
  $("#obs-format").onchange = (e) => { c.format = e.target.value; save(); };
  $$("[data-w]", body).forEach((b) => b.onclick = () => { c.width = $("[data-range=width]", body).value = Number(b.dataset.w); save(); });
  $("#obs-reset").onclick = async () => { clearTimeout(timer); await api("save_settings", { obs: { ...d.defaults, on: c.on, sample: c.sample, theme: c.theme } }); openObs(); };
  $("#obs-sample").oninput = (e) => { c.sample = e.target.value; save(); };
  bindObsDrag(d.url, "Cherry Shelf", () => overlaySize(c));
  $("#obs-copy").onclick = async () => { await api("copy_text", d.url); toast("コピーしました", "ok"); };
  $("#obs-close").onclick = () => { closeModal(); if (currentView() === "settings") renderSettings(); };
  paint();
  const keep = setInterval(() => { if ($("#obs-prev")) api("obs_state").catch(() => {}); else clearInterval(keep); }, 3000);  // the sample in OBS lasts as long as this window
}
