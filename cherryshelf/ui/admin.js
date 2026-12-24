"use strict";
/* The maintainer's tab. Only shown where data/direct-df.txt exists; nobody else needs it, so it is in Japanese only.
   Uses app.js's helpers when called. */
const ADMIN = { job: "dates", tab: "todo", q: "", fa: [], state: null };
const RUN_STATE = { success: ["ok", "成功"], failure: ["bad", "失敗"], cancelled: ["bad", "中止"], timed_out: ["bad", "時間切れ"] };
const dfUrl = (id) => `https://delicious-fruit.com/game/${id}`;
const stampText = (iso) => { const d = new Date(iso); return `${isoDay(d).replaceAll("-", "/")} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`; };

async function renderAdmin() {
  const st = S.state;
  $("#admin-body").innerHTML = `<div class="ad-grid">
    <div class="ad-side">
      <div class="card ad-card"><div class="st-head"><b>毎日のデータ作成</b><button class="btn small" id="ad-reload">${icon("refresh")}確認</button></div><div id="ad-feed">${spinner()}</div></div>
      <div class="card ad-card"><div class="st-head"><b>Delicious Fruitの新着</b><button class="btn small" id="ad-new">${icon("download")}今すぐ取得</button></div>
        <div class="hint">最近増えた作品だけを、Delicious Fruitから直接読みます。今のデータ：${fmtDate(st.df_synced_at)}・${st.df_count}作品</div></div>
      <div class="card ad-card"><div class="st-head"><b>直した内容をGitHubへ送る</b><button class="btn primary small" id="ad-send" disabled>送る</button></div>
        <div class="hint" id="ad-unsent"></div></div>
      <div class="card ad-card"><div class="st-head"><b>配布版の見た目</b><button class="btn small" id="ad-public">切り替える</button></div>
        <div class="hint">ダウンロードした人に見える画面になります。右上のボタンか、再起動で戻ります。</div></div>
    </div>
    <div class="card ad-card ad-tall"><div class="st-head"><div class="seg" id="ad-jobs"><button class="seg-btn" data-job="dates">日付不明の作品</button><button class="seg-btn" data-job="links">紐づけの修正</button></div><div class="seg" id="ad-tabs"></div></div>
      <div class="ad-job" data-job="dates">
      <label class="search"><span data-icon="search"></span><input type="search" id="ad-q" placeholder="作品名・作者" value="${esc(ADMIN.q)}"></label>
      <div class="hint">2014、2014/5、2014/5/10 のどれかで入れてEnter。空にすると日付不明に戻ります。</div>
      <div class="ad-list" id="ad-dates"></div></div>
      <div class="ad-job" data-job="links">
      <label class="search"><span data-icon="search"></span><input type="search" id="ad-fa" placeholder="Fangame Archiveの作品名・作者、DFの番号"></label>
      <div class="hint">Fangame Archiveの作品が、違うDFの作品につながっているときに直します。ダウンロード先・スクショ・I Wanna Wikiの更新も、これで決まります。</div>
      <div class="ad-list" id="ad-links"></div></div></div></div>`;
  fillIcons($("#admin-body"));
  const pick = (job) => {
    ADMIN.job = job;
    $$("#ad-jobs .seg-btn").forEach((b) => b.classList.toggle("active", b.dataset.job === job));
    $$(".ad-job").forEach((el) => { el.hidden = el.dataset.job !== job; });
    $("#ad-tabs").hidden = job !== "dates";
  };
  $$("#ad-jobs .seg-btn").forEach((b) => b.onclick = () => pick(b.dataset.job));
  pick(ADMIN.job);
  $("#ad-reload").onclick = loadAdminFeed;
  $("#ad-new").onclick = async () => {
    if (await askLoad("Delicious Fruitの新着を取得", "最近増えた作品だけをDelicious Fruitから直接取得します（問い合わせは数回）。") && !await api("sync", true, false)) toast("すでに更新中です");
  };
  $("#ad-public").onclick = async () => { S.publicView = true; await refreshState(); show("settings"); };
  $("#ad-send").onclick = async (e) => {
    e.target.disabled = true;
    try { await api("admin_publish"); toast("GitHubへ送りました。次のデータ作成から全員に反映されます", "ok"); } catch (_) { /* shown by api() */ }
    loadAdminState();
  };
  let timer;
  $("#ad-q").oninput = (e) => { ADMIN.q = e.target.value; drawAdminDates(); };
  $("#ad-fa").oninput = (e) => { clearTimeout(timer); timer = setTimeout(() => findFa(e.target.value), 250); };
  ADMIN.fa = [];
  loadAdminFeed();
  loadAdminState();
}
async function loadAdminState() {
  ADMIN.state = await api("admin_state");
  if (!$("#ad-dates")) return;
  drawAdminDates();
  drawAdminLinks();
  paintUnsent(ADMIN.state.unsent);
}
function paintUnsent(unsent) {
  $("#ad-send").disabled = unsent === null;
  $("#ad-unsent").textContent = unsent === null ? "このフォルダはGitのリポジトリではないので送れません。" : unsent ? "まだ送っていない変更があります。" : "送っていない変更はありません。";
  $("#ad-unsent").classList.toggle("ad-warn", !!unsent);
}
async function loadAdminFeed() {
  const box = $("#ad-feed");
  box.innerHTML = spinner();
  let d;
  try { d = await api("admin_feed"); } catch (e) { box.innerHTML = `<div class="hint">読めませんでした。上の「確認」でやり直せます。</div>`; return; }
  if (!box.isConnected) return;
  const old = Date.now() - new Date(d.info.made_at) > 36 * 3600e3;
  box.innerHTML = `<div class="ad-now${old ? " ad-warn" : ""}"><b>${stampText(d.info.made_at)}</b> に作成${old ? "（1日以上たっています）" : ""}<br>DF ${d.info.df}作品・Fangame Archive ${d.info.fa}件</div>
    ${d.runs.map((r) => { const [cls, text] = r.status !== "completed" ? ["", "実行中"] : RUN_STATE[r.conclusion] || ["bad", r.conclusion];
      return `<button class="ad-run" data-url="${esc(r.url)}"><span>${stampText(r.createdAt)}</span><span class="hint">${r.event === "schedule" ? "自動" : "手動"}</span><b class="ad-${cls || "run"}">${esc(text)}</b></button>`; }).join("")}
    <button class="btn small" id="ad-rebuild" style="margin-top:8px">${icon("refresh")}今すぐ作り直す</button>`;
  $$(".ad-run", box).forEach((b) => b.onclick = () => api("open_url", b.dataset.url));
  $("#ad-rebuild").onclick = async () => {
    if (!await askLoad("データを作り直す", "GitHubで毎日のデータ作成をもう一度動かします。Delicious FruitとFangame Archiveを読むので、続けて何度も使わないでください。")) return;
    await api("admin_rebuild"); toast("作り直しを始めました。数分後に「確認」を押してください", "ok");
  };
}
function drawAdminDates() {
  const all = ADMIN.state?.dates || [], done = all.filter((g) => g.date);
  $("#ad-tabs").innerHTML = [["todo", `未入力 ${all.length - done.length}`], ["done", `入力済み ${done.length}`]].map(([k, l]) => `<button class="seg-btn${k === ADMIN.tab ? " active" : ""}" data-k="${k}">${l}</button>`).join("");
  $$("#ad-tabs .seg-btn").forEach((b) => b.onclick = () => { ADMIN.tab = b.dataset.k; drawAdminDates(); });
  const words = ADMIN.q.toLowerCase().split(/\s+/).filter(Boolean);
  const list = (ADMIN.tab === "done" ? done : all.filter((g) => !g.date)).filter((g) => words.every((w) => `${g.name} ${g.authors.join(" ")}`.toLowerCase().includes(w)));
  const box = $("#ad-dates");
  box.innerHTML = list.map((g) => `<div class="ad-row"><span class="grow"><b class="nm">${esc(g.name)}</b><span class="hint nm">${esc(g.authors.join(", "))}</span></span>
    <button class="icon-btn small" data-df="${g.id}" data-tip="Delicious Fruitで開く">${icon("external")}</button><button class="icon-btn small" data-yt="${g.id}" data-tip="YouTubeで探す">${icon("youtube")}</button>
    <input type="text" data-date="${g.id}" value="${esc(g.date.replaceAll("-", "/"))}" placeholder="日付"></div>`).join("") || `<div class="hint">ありません</div>`;
  $$("[data-df]", box).forEach((b) => b.onclick = () => api("open_url", dfUrl(b.dataset.df)));
  $$("[data-yt]", box).forEach((b) => b.onclick = () => api("youtube_search", list.find((g) => g.id === Number(b.dataset.yt)).name));
  $$("[data-date]", box).forEach((el) => {
    const game = list.find((g) => g.id === Number(el.dataset.date));
    el.onkeydown = (e) => { if (e.key === "Enter") { const next = $$("[data-date]", box)[$$("[data-date]", box).indexOf(el) + 1]; el.blur(); next?.focus(); } };
    el.onchange = async () => {
      try {
        game.date = await api("admin_set_date", game.id, el.value);
        el.value = game.date.replaceAll("-", "/"); el.classList.remove("bad"); el.classList.add("saved");
        paintUnsent(ADMIN.state.unsent === null ? null : true);
        const n = all.filter((g) => g.date).length;  // the row stays until the list is drawn again, so a typo can be mended
        $("#ad-tabs [data-k=todo]").textContent = `未入力 ${all.length - n}`; $("#ad-tabs [data-k=done]").textContent = `入力済み ${n}`;
      } catch (_) { el.classList.add("bad"); }
    };
  });
}
async function findFa(q) {
  ADMIN.faQuery = q;
  const found = q.trim() ? await api("admin_fa", q) : [];
  if (q !== ADMIN.faQuery || !$("#ad-links")) return;
  ADMIN.fa = found;
  drawAdminLinks();
}
function drawAdminLinks() {
  const box = $("#ad-links"), fixed = ADMIN.state?.links || [], q = $("#ad-fa").value.trim();
  box.innerHTML = q ? ADMIN.fa.map((f) => `<div class="ad-row"><span class="grow"><b class="nm">${esc(f.title)}</b><span class="hint nm">${esc(f.creator || "")}</span>
      <span class="ad-to nm">${icon("link")}${f.df_id ? `${esc(f.df_name || "?")} <span class="hint">${esc(f.df_authors.join(", "))}・${f.df_id}</span>` : "つながりなし"}</span></span>
      ${f.page_url ? `<button class="icon-btn small" data-page="${esc(f.page_url)}" data-tip="Fangame Archiveで開く">${icon("external")}</button>` : ""}
      <button class="btn small" data-fix="${f.id}">直す</button></div>`).join("") || `<div class="hint">見つかりません</div>`
    : `<div class="section-title">直したもの</div>${fixed.map((f) => `<div class="ad-row"><span class="grow"><b class="nm">${esc(f.title)}</b><span class="ad-to nm">${icon("link")}${f.df_id ? `${esc(f.name)} <span class="hint">${esc(f.df_id)}</span>` : "つながりなし"}</span></span>
      <button class="btn small" data-undo="${esc(f.fa_id)}">元に戻す</button></div>`).join("") || `<div class="hint">まだありません</div>`}`;
  $$("[data-page]", box).forEach((b) => b.onclick = () => api("open_url", b.dataset.page));
  $$("[data-undo]", box).forEach((b) => b.onclick = async () => { await api("admin_undo_link", Number(b.dataset.undo)); loadAdminState(); });
  $$("[data-fix]", box).forEach((b) => b.onclick = () => fixLink(ADMIN.fa.find((f) => f.id === Number(b.dataset.fix))));
}
function fixLink(entry) {
  openModal("つなぐ作品を選ぶ", `<div style="margin-bottom:10px">Fangame Archiveの「<b>${esc(entry.title)}</b>」${entry.creator ? `（${esc(entry.creator)}）` : ""}</div>
    <label class="search"><span data-icon="search"></span><input type="search" id="fl-q" value="${esc(entry.title)}"></label><div class="ad-list" id="fl-list" style="max-height:340px"></div>`,
    `<button class="btn danger" id="fl-none"${entry.df_id ? "" : " disabled"}>${icon("unlink")}どれにもつながない</button><button class="btn" id="fl-no">キャンセル</button>`, "");
  const save = async (df) => { await api("admin_set_link", entry.id, df); closeModal(); toast("直しました", "ok"); await loadAdminState(); findFa($("#ad-fa").value); };
  let timer, asked = "";
  const find = async () => {
    const q = asked = $("#fl-q").value, hits = await api("df_lookup", q);
    if (q !== asked || !$("#fl-list")) return;
    $("#fl-list").innerHTML = hits.map((g) => `<div class="ad-row"><span class="grow"><b class="nm">${esc(g.name)}</b><span class="hint nm">${esc((g.authors || []).join(", "))}・${g.id}</span></span><button class="btn small" data-pick="${g.id}"${g.id === entry.df_id ? " disabled" : ""}>${g.id === entry.df_id ? "今の作品" : "これにする"}</button></div>`).join("") || `<div class="hint">見つかりません</div>`;
    $$("[data-pick]").forEach((b) => b.onclick = () => save(Number(b.dataset.pick)));
  };
  $("#fl-q").oninput = () => { clearTimeout(timer); timer = setTimeout(find, 250); };
  $("#fl-no").onclick = closeModal;
  $("#fl-none").onclick = () => save(null);
  find();
}
