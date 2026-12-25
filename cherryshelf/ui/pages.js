"use strict";
/* Loaded before app.js: the statistics page, the save data window, news and new versions.
   Everything here uses app.js's helpers when called ($, api, icon, T, openModal...). */

// ---------------------------------------------------------------- statistics
const STAT = { year: 0, metric: "seconds", month: "", day: "", data: null };
const STAT_METRICS = [["seconds", "プレイ時間"], ["deaths", "デス数"], ["clears", "クリア数"]];
const statShow = (metric, n) => (metric === "seconds" ? (n ? fmtDuration(n) : "0分") : metric === "deaths" ? T("{n}デス", { n: num(n) }) : T("{n}作品", { n }));
const isoDay = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

async function renderStats() {
  const year = STAT.year, d = await api("stats", year);
  if (year !== STAT.year) return;  // another year was chosen meanwhile
  STAT.data = d;
  const today = isoDay(new Date());
  if (!STAT.month || (STAT.year && !STAT.month.startsWith(`${STAT.year}-`))) {
    const played = Object.keys(d.calendar).sort().at(-1);
    STAT.month = (STAT.year && !today.startsWith(`${STAT.year}-`) ? played || `${STAT.year}-12` : today).slice(0, 7);
  }
  if (!STAT.day.startsWith(STAT.month)) STAT.day = Object.keys(d.calendar).filter((k) => k.startsWith(STAT.month)).sort().at(-1) || "";
  const tile = (v, k, sub = "") => `<div class="stat"><div class="v">${v}</div><div class="k">${k}${sub ? `<span class="hint">${sub}</span>` : ""}</div></div>`;
  const best = (label, g, value) => (g ? `<button class="yr-item" data-own="${g.owned_id ?? ""}" data-df="${g.df_id ?? ""}"><span class="hint">${label}</span><b class="nm">${esc(g.title)}</b><span>${value}</span></button>` : "");
  $("#stats-body").innerHTML = `
    <div class="st-bar"><div class="seg" id="st-years">${[0, ...d.years].map((y) => `<button class="seg-btn${y === STAT.year ? " active" : ""}" data-y="${y}">${y ? T("{y}年", { y }) : "全期間"}</button>`).join("")}</div>
      <span class="hint">${d.since ? T("日付ごとの記録は{date}から", { date: fmtDate(d.since) }) : "日付ごとの記録は、次に遊んだときから始まります"}</span></div>
    <div class="card st-tiles"><div class="stats">
      ${tile(statShow("seconds", d.seconds), "プレイ時間")}${tile(num(d.deaths), "デス数")}${tile(num(d.clears), "クリア", d.undated_clears ? T("（うち日付なし {n}）", { n: d.undated_clears }) : "")}
      ${tile(d.games, "遊んだゲーム")}${tile(d.days, "遊んだ日数")}</div>
      ${STAT.year ? `<div class="yr-row">${best("一番長く遊んだ", d.by_time[0], d.by_time[0] && statShow("seconds", d.by_time[0].seconds))}${best("一番死んだ", d.by_deaths[0], d.by_deaths[0] && statShow("deaths", d.by_deaths[0].deaths))}${best("一番難しいクリア", d.hardest, d.hardest && star(d.hardest.difficulty))}</div>` : ""}</div>
    <div class="st-grid">
      <div class="card st-card"><div class="st-head"><b>${STAT.year ? "月ごと" : "最近12か月"}</b><div class="seg" id="st-metric">${STAT_METRICS.map(([k, l]) => `<button class="seg-btn${k === STAT.metric ? " active" : ""}" data-m="${k}">${l}</button>`).join("")}</div></div>
        <div class="st-chart" id="st-months"></div></div>
      <div class="card st-card"><div class="st-head"><b>クリアした作品の難易度</b></div><div class="st-chart" id="st-diff"></div></div>
      <div class="card st-card"><div class="st-head"><b>プレイ日記</b><div class="cal-nav"><button class="icon-btn small" id="cal-prev">${icon("back")}</button><span id="cal-title"></span><button class="icon-btn small flip" id="cal-next">${icon("back")}</button></div></div>
        <div class="diary"><div id="st-cal"></div><div id="st-day"></div></div></div>
      <div class="card st-card"><div class="st-head"><b>ゲームごと</b></div><div class="tops"><div>${topHtml("プレイ時間", "seconds", d.by_time)}</div><div>${topHtml("デス数", "deaths", d.by_deaths)}</div></div></div>
    </div>`;
  $$("#st-years .seg-btn").forEach((b) => b.onclick = () => { STAT.year = Number(b.dataset.y); STAT.month = STAT.day = ""; renderStats(); });
  $$("#st-metric .seg-btn").forEach((b) => b.onclick = () => { STAT.metric = b.dataset.m; $$("#st-metric .seg-btn").forEach((x) => x.classList.toggle("active", x === b)); drawMonths(); });
  $("#cal-prev").onclick = () => moveMonth(-1);
  $("#cal-next").onclick = () => moveMonth(1);
  drawMonths();
  columns($("#st-diff"), d.difficulty.map((n, i) => ({ label: `${i * 10}`, value: n, name: `${T("難易度")} ${i * 10}–${i === 9 ? 100 : i * 10 + 9}` })), "クリアした作品がまだありません", (n) => T("{n}作品", { n }));
  drawCalendar();
  bindStatGames($("#stats-body"));
}
/** Columns of one measure. The value stands on the column under the pointer. */
function columns(box, items, empty, show) {
  const max = Math.max(...items.map((i) => i.value), 0);
  box.innerHTML = max ? items.map((it) => `<div class="col-hit" role="img" aria-label="${esc(`${it.name}：${show(it.value)}`)}"><div class="col-area"><span class="col-val">${esc(show(it.value))}</span><i style="height:${it.value ? Math.max(2, (it.value / max) * 100) : 0}%"></i></div><span class="col-label">${esc(it.label)}</span></div>`).join("")
    : `<div class="st-empty">${empty}</div>`;
}
function drawMonths() {
  const m = STAT.metric;
  columns($("#st-months"), STAT.data.months.map((it) => ({ label: String(Number(it.month.slice(5))), value: it[m], name: it.month.replace("-", "/") })), "この期間の記録はまだありません", (n) => statShow(m, n));
}
function topHtml(label, metric, list) {
  const max = list[0]?.[metric] || 1;
  return `<div class="section-title">${label}</div>${list.length ? list.map((g) => `<button class="top-row" data-own="${g.owned_id ?? ""}" data-df="${g.df_id ?? ""}"><span class="nm">${esc(g.title)}</span><b>${statShow(metric, g[metric])}</b><i style="width:${Math.max(1, (g[metric] / max) * 100)}%"></i></button>`).join("") : `<div class="hint">まだありません</div>`}`;
}
function bindStatGames(root) {
  $$("[data-own]", root).forEach((b) => b.onclick = () => {
    if (b.dataset.own) { show("catalog"); S.group = "all"; renderGroups(); renderCatalog(); showOwnedDetail(Number(b.dataset.own)); }
    else if (b.dataset.df) openGame(Number(b.dataset.df), { from: "catalog" });
  });
}
function moveMonth(step) {
  const [y, m] = STAT.month.split("-").map(Number);
  const next = isoDay(new Date(y, m - 1 + step, 1)).slice(0, 7);
  if (STAT.year && !next.startsWith(`${STAT.year}-`)) return;
  STAT.month = next;
  STAT.day = Object.keys(STAT.data.calendar).filter((k) => k.startsWith(next)).sort().at(-1) || "";
  drawCalendar();
}
function drawCalendar() {
  const [y, m] = STAT.month.split("-").map(Number), cal = STAT.data.calendar;
  $("#cal-title").textContent = `${y}/${String(m).padStart(2, "0")}`;
  const count = new Date(y, m, 0).getDate(), lead = new Date(y, m - 1, 1).getDay();
  const max = Math.max(1, ...Object.values(cal).map((d) => d.seconds));
  const week = LANG === "en" ? ["S", "M", "T", "W", "T", "F", "S"] : ["日", "月", "火", "水", "木", "金", "土"];
  let html = week.map((w) => `<span class="cal-w" data-no-i18n>${w}</span>`).join("") + "<span></span>".repeat(lead);
  for (let i = 1; i <= count; i++) {
    const key = `${STAT.month}-${String(i).padStart(2, "0")}`, d = cal[key];
    const tint = d?.seconds ? 18 + Math.round((d.seconds / max) * 57) : 0;
    html += `<button class="cal-d${key === STAT.day ? " on" : ""}${d ? " has" : ""}" data-day="${key}" style="--tint:${tint}%"${d ? ` data-tip="${esc(`${statShow("seconds", d.seconds)}・${statShow("deaths", d.deaths)}`)}"` : " disabled"}>${i}${d?.clears.length ? `<em>${icon("check")}</em>` : ""}</button>`;
  }
  $("#st-cal").innerHTML = html;
  $$("#st-cal .has").forEach((b) => b.onclick = () => { STAT.day = b.dataset.day; drawCalendar(); });
  const d = cal[STAT.day];
  $("#st-day").innerHTML = d ? `<div class="section-title">${fmtDate(STAT.day)}</div>
    ${d.clears.map((t) => `<div class="day-clear">${icon("check")}<span class="nm">${esc(t)}</span><span>クリア</span></div>`).join("")}
    ${d.games.map((g) => `<button class="day-game" data-own="${g.owned_id ?? ""}" data-df="${g.df_id ?? ""}"><span class="nm">${esc(g.title)}</span><span class="hint">${statShow("seconds", g.seconds)}${g.deaths ? `・${statShow("deaths", g.deaths)}` : ""}</span></button>`).join("")}`
    : `<div class="hint">この月の記録はありません</div>`;
  bindStatGames($("#st-day"));
}

// ---------------------------------------------------------------- save data
const SAVE_WHY = { before: "起動前", played: "遊び終わり", manual: "手動", restore: "戻す前" };
async function openSaves(id, title) {
  const d = await api("saves_info", id);
  openModal(T("セーブデータ：{name}", { name: title }), `
    <div class="row sv-place"><code class="grow">${esc(d.folder)}</code><button class="btn small" id="sv-open"${d.exists ? "" : " disabled"}>${icon("folder")}開く</button></div>
    ${d.studio ? `<div class="field"><div class="row between"><span class="label">このゲーム専用の保存先に分ける</span><input type="checkbox" class="switch" id="sv-own"${d.mode === "own" ? " checked" : ""}${d.running ? " disabled" : ""}></div>
      <div class="hint">${d.others.length ? T("保存先の名前が次のゲームと同じです：{names}", { names: `<b data-no-i18n>${d.others.map(esc).join(", ")}</b>` }) + "<br>" : ""}分けると、Cherry Shelfから起動したときだけ専用の保存先を使います。</div></div>` : ""}
    <div class="section-title" style="margin-top:12px">自動バックアップ<span class="grow"></span><button class="btn small" id="sv-now">${icon("save")}今の状態を保存</button></div>
    <div class="hint" style="margin-bottom:8px">${T("起動前と遊び終わりに、セーブが変わっていれば保存します（新しい{n}回分）。", { n: d.keep })}</div>
    <div class="save-list">${d.backups.length ? `<div class="bk-row saves head"><span>日時</span><span>種類</span><span class="n">デス数</span><span class="n">タイム</span><span class="n">容量</span><span></span></div>` + d.backups.map((b) => `<div class="bk-row saves"><b>${esc(b.made_at.replace("T", " ").replaceAll("-", "/"))}</b><span>${SAVE_WHY[b.why] || ""}</span>
      <span class="n">${b.deaths != null ? num(b.deaths) : "—"}</span><span class="n">${esc(b.time || "—")}</span><span class="n">${fmtSize(b.size)}</span><button class="btn small" data-sv="${esc(b.id)}"${d.running ? " disabled" : ""}>この時点に戻す</button></div>`).join("") : `<div class="hint">まだありません</div>`}</div>`,
    `<button class="btn ghost" id="sv-dir"${d.backups.length ? "" : " disabled"}>${icon("folder")}バックアップの場所</button><button class="btn" id="sv-close">閉じる</button>`, "wide");
  $("#sv-close").onclick = closeModal;
  $("#sv-open").onclick = () => api("open_save_folder", id, false);
  $("#sv-dir").onclick = () => api("open_save_folder", id, true);
  $("#sv-now").onclick = async () => { const made = await api("save_backup_now", id); toast(made ? "セーブをバックアップしました" : "前回のバックアップから変わっていません", made ? "ok" : "info"); openSaves(id, title); };
  $("#sv-own")?.addEventListener("change", async (e) => {
    if (!e.target.checked) await api("set_save_mode", id, "shared", false).catch(() => {});
    else if (!d.own_exists && d.shared_exists) { askSaveSplit(id, title, { name: d.studio, others: d.others, has_saves: true }, () => openSaves(id, title)); return; }
    else await api("set_save_mode", id, "own", false).catch(() => {});
    openSaves(id, title);
  });
  $$("[data-sv]").forEach((b) => b.onclick = async () => {
    const it = d.backups.find((x) => x.id === b.dataset.sv);
    const ok = await confirmModal("セーブを戻す", T("「{title}」のセーブを {date} の状態に戻します。<br>今のセーブは先にバックアップするので、あとで戻せます。", { title: esc(title), date: esc(it.made_at.replace("T", " ").replaceAll("-", "/")) }), "戻す");
    if (ok) { try { const n = await api("save_restore", id, it.id); toast(T("セーブを戻しました（{n}ファイル）", { n }), "ok"); } catch (_) { /* shown */ } }
    openSaves(id, title);
  });
}
/** A Studio game whose save folder other games use as well: asked once, before the first start. */
function askSaveSplit(id, title, ask, then) {
  openModal("セーブの保存先を選ぶ", `<div style="line-height:1.75">${T("「{title}」は、セーブを <code>{name}</code> という名前のフォルダに保存します。", { title: esc(title), name: esc(ask.name) })}<br>
    ${ask.others.length ? T("これは次のゲームと同じ名前です：{names}", { names: `<b data-no-i18n>${ask.others.map(esc).join(", ")}</b>` }) : "ゲームエンジンの名前のままなので、同じエンジンのほかのゲームと重なります。"}
    そのままだとセーブが混ざったり、上書きされたりします。</div>
    <div class="sv-choices"><button class="sv-choice" data-c="new"><b>専用の保存先に分ける（はじめから）</b><span class="hint">今あるセーブは別のゲームのもの、またはまだ遊んでいないとき。</span></button>
    ${ask.has_saves ? `<button class="sv-choice" data-c="bring"><b>専用の保存先に分ける（今のセーブをコピー）</b><span class="hint">今あるセーブがこのゲームのもののとき。元のファイルも残ります。</span></button>` : ""}
    <button class="sv-choice" data-c="shared"><b>分けない</b><span class="hint">ゲームが決めた保存先をそのまま使います。</span></button></div>
    <div class="hint">あとから右の詳細の「セーブデータ」で変えられます。</div>`,
    `<span></span><button class="btn" id="sa-no">キャンセル</button>`, "");
  $("#sa-no").onclick = closeModal;
  $$(".sv-choice").forEach((b) => b.onclick = async () => {
    try { await api("set_save_mode", id, b.dataset.c === "shared" ? "shared" : "own", b.dataset.c === "bring"); } catch (_) { return; }
    closeModal();
    then();
  });
}

// ---------------------------------------------------------------- news and new versions
function paintBell() {
  const n = (S.state?.news || 0) + (S.state?.update ? 1 : 0), b = $("#bell");
  b.innerHTML = icon("bell") + (n ? `<b>${n > 99 ? "99+" : n}</b>` : "");
  b.classList.toggle("on", n > 0);
}
async function openNews() {
  const d = await api("news");
  const chips = (kind, list) => list.map((n) => `<span class="tag">${esc(n)}<button class="au-x" data-un="${kind}" data-name="${esc(n)}" data-tip="通知をやめる">${icon("x")}</button></span>`).join("");
  openModal("お知らせ", `
    ${d.update ? `<div class="up-box"><div><b>${T("Cherry Shelf v{v} が出ています", { v: esc(d.update.version) })}</b><div class="hint">${T("今の版は v{v} です。zipを今のフォルダに上書きすると更新できます（カタログとセーブはそのまま残ります）。", { v: esc(S.state.version) })}</div>
      ${d.update.notes ? `<pre class="up-notes selectable">${esc(d.update.notes)}</pre>` : ""}</div><button class="btn primary small" id="nw-up">${icon("external")}ダウンロードページ</button></div>` : ""}
    ${d.games.length ? `<div class="section-title">カタログのゲームの更新</div><div class="news-list">${d.games.map((g) => `<button class="news-row${g.unread ? " unread" : ""}" data-upd="${g.id}">${thumbHtml(g.thumb)}<span class="grow"><b class="nm">${esc(g.title)}</b><span class="hint"><span class="nm">${esc((g.note || "").split("\n")[0])}</span></span></span><span class="hint">${fmtDate(g.date)}</span></button>`).join("")}</div>` : ""}
    <div class="section-title"${d.games.length ? ' style="margin-top:16px"' : ""}>新作</div>
    ${d.items.length ? `<div class="news-list">${d.items.map((g) => `<button class="news-row${g.unread ? " unread" : ""}" data-game="${g.id}">${thumbHtml(g.thumb)}<span class="grow"><b class="nm">${esc(g.name)}</b><span class="hint"><span class="nm">${esc((g.authors || []).join(", "))}</span>・${g.release ? fmtDate(g.release) : T("日付不明")}</span></span><span class="tag">${esc(g.why)}</span></button>`).join("")}</div>`
      : `<div class="hint">まだありません。登録した作者・タグの新作がDelicious Fruitに載ると、ここに出ます。</div>`}
    <div class="section-title" style="margin-top:16px">通知する作者</div><div class="nw-tags">${chips("author", d.follows.authors)}</div>
    <div class="row nw-add"><input type="text" id="nw-author" list="nw-authors" placeholder="作者名"><datalist id="nw-authors"></datalist><button class="btn small" id="nw-a">${icon("plus")}追加</button></div>
    <div class="section-title" style="margin-top:12px">通知するタグ</div><div class="nw-tags">${chips("tag", d.follows.tags)}</div>
    <div class="row nw-add"><input type="text" id="nw-tag" list="tag-list" placeholder="needle、avoidanceなど"><button class="btn small" id="nw-t">${icon("plus")}追加</button></div>
    <div class="hint" style="margin-top:8px">作品データの更新（1日1回）のときに確かめます。タグは、作品に付いてから通知されます。</div>`,
    `<span></span><button class="btn" id="nw-close">閉じる</button>`, "");
  $("#nw-close").onclick = closeModal;
  $("#nw-up")?.addEventListener("click", () => api("open_url", d.update.url));
  $$("[data-game]", $("#modal-body")).forEach((b) => b.onclick = () => { closeModal(); openGame(Number(b.dataset.game), { from: "df" }); show("df"); });
  $$("[data-un]").forEach((b) => b.onclick = async () => { await api("set_follow", b.dataset.un, b.dataset.name, false); openNews(); });
  const add = async (kind, el) => { if (el.value.trim()) { await api("set_follow", kind, el.value, true); openNews(); } };
  $("#nw-a").onclick = () => add("author", $("#nw-author"));
  $("#nw-t").onclick = () => add("tag", $("#nw-tag"));
  $("#nw-author").onkeydown = (e) => { if (e.key === "Enter") add("author", e.target); };
  $("#nw-tag").onkeydown = (e) => { if (e.key === "Enter") add("tag", e.target); };
  let timer = 0;
  $("#nw-author").oninput = (e) => { clearTimeout(timer); timer = setTimeout(async () => {
    const hits = await api("author_search", e.target.value);
    const list = $("#nw-authors"); if (list) list.innerHTML = hits.map((h) => `<option value="${esc(h.name)}">`).join("");
  }, 200); };
  $$("[data-upd]", $("#modal-body")).forEach((b) => b.onclick = () => { closeModal(); show("catalog"); S.group = "all"; renderGroups(); renderCatalog(); showOwnedDetail(Number(b.dataset.upd)); });
  if ([...d.items, ...d.games].some((g) => g.unread)) { await api("news_read"); await refreshState(); }
}
function onAppUpdate(ev) {
  if (ev.state === "found") toast(T("Cherry Shelfの新しい版（v{v}）が出ています。右上のベルから確認できます", { v: ev.version }), "info");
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
  el.onclick = () => toast("このボタンを押したまま、OBSの画面まで動かしてください", "info");
}
async function openObs() {
  let d = await api("obs_state"), c = d.config;
  const seg = (key, list) => `<div class="seg" data-seg="${key}">${list.map(([v, l]) => `<button class="seg-btn${c[key] === v ? " active" : ""}" data-v="${v}">${l}</button>`).join("")}</div>`;
  const sw = (key, label) => `<div class="row between"><span>${label}</span><input type="checkbox" class="switch" data-sw="${key}"${c[key] ? " checked" : ""}></div>`;
  const range = (key, label, min, max, step) => `<label class="slider"><span>${label}</span><input type="range" data-range="${key}" min="${min}" max="${max}" step="${step}" value="${c[key]}"><output></output></label>`;
  openModal("OBS用の表示", `
    <div class="obs-prev"><div id="obs-prev"></div></div>
    <div class="obs-cols"><div>${sw("title", "作品名")}${sw("deaths", "デス数")}${sw("time", "タイム")}${sw("labels", "「Death」「Time」の文字")}</div>
      <div><div class="row between"><span>並べ方</span>${seg("layout", [["row", "横"], ["column", "縦"]])}</div>
        <div class="row between"><span>寄せ方</span>${seg("align", [["left", "左"], ["center", "中央"], ["right", "右"]])}</div>
        <div class="row between"><span>見本の作品名</span><input type="text" id="obs-sample" maxlength="100" placeholder="${esc(d.sample.title)}" value="${esc(c.sample)}"></div>
        <div class="row between"><span>決まった横幅</span><div class="row"><button class="btn small" data-w="240">240px</button><button class="btn small" data-w="480">480px</button></div></div></div></div>
    <div class="field obs-ranges">${range("width", "横幅", 200, 1920, 2)}${range("size", "文字の大きさ", 14, 80, 1)}${range("back", "背景の濃さ", 0, 100, 5)}</div>
    <div class="field"><div class="row between"><b>OBSに出す</b><input type="checkbox" class="switch" data-sw="on"${c.on ? " checked" : ""}></div>
      <div class="row"><code style="flex:1">${esc(d.url)}</code><button class="btn small" id="obs-copy">${icon("copy")}コピー</button></div>
      <div class="hint" id="obs-err" style="color:var(--red-text)"></div>
      <div class="obs-add">${OBS_DRAG()}
        <span>OBSでの大きさ</span><b id="obs-size"></b></div>
      <details class="more"><summary>${icon("down")}<span>うまく表示されないとき・大きさを変えたとき</span></summary><ul class="plain-list">
        <li>見た目を変えたあとや、自分で入れるときは、OBSの「ブラウザ」のプロパティで幅と高さを上の数字にしてください。</li>
        <li>OBSに何も出ないときは、このソースを選んで「再読み込み」を押してください。</li>
        <li>ゲームを遊んでいない間は何も出ません（この画面を開いている間は見本が出ます）。</li>
        <li>デス数とタイムは、読み取れるゲームだけに出ます。</li></ul></details></div>`,
    `<button class="btn ghost" id="obs-reset">${icon("refresh")}デフォルトに戻す</button><button class="btn" id="obs-close">閉じる</button>`, "");
  const body = $("#modal-body");
  const paint = () => {
    const size = overlaySize(c);
    $("#obs-prev").style.minWidth = `${c.width}px`;
    drawOverlay($("#obs-prev"), c, { ...d.sample, title: c.sample.trim() || d.sample.title }, d.labels);
    $("#obs-size").textContent = T("幅 {w} × 高さ {h}", { w: size.width, h: size.height });
    $$("[data-range]", body).forEach((el) => { const k = el.dataset.range, v = c[k]; el.nextElementSibling.textContent = k === "back" ? `${v}%` : `${v}px`; });
    $("#obs-err").textContent = c.on ? d.error : "";
  };
  let timer;
  const save = () => { paint(); clearTimeout(timer); timer = setTimeout(async () => { await api("save_settings", { obs: c }); d = await api("obs_state"); if ($("#obs-prev")) paint(); }, 200); };
  $$("[data-sw]", body).forEach((el) => el.onchange = () => { c[el.dataset.sw] = el.checked; save(); });
  $$("[data-range]", body).forEach((el) => el.oninput = () => { c[el.dataset.range] = Number(el.value); save(); });
  $$("[data-seg]", body).forEach((box) => $$(".seg-btn", box).forEach((b) => b.onclick = () => { c[box.dataset.seg] = b.dataset.v; $$(".seg-btn", box).forEach((x) => x.classList.toggle("active", x === b)); save(); }));
  $$("[data-w]", body).forEach((b) => b.onclick = () => { c.width = $("[data-range=width]", body).value = Number(b.dataset.w); save(); });
  $("#obs-reset").onclick = async () => { clearTimeout(timer); await api("save_settings", { obs: { ...d.defaults, on: c.on, sample: c.sample } }); openObs(); };
  $("#obs-sample").oninput = (e) => { c.sample = e.target.value; save(); };
  bindObsDrag(d.url, "Cherry Shelf", () => overlaySize(c));
  $("#obs-copy").onclick = async () => { await api("copy_text", d.url); toast("コピーしました", "ok"); };
  $("#obs-close").onclick = closeModal;
  paint();
  const keep = setInterval(() => { if ($("#obs-prev")) api("obs_state").catch(() => {}); else clearInterval(keep); }, 3000);  // the sample in OBS lasts as long as this window
}
