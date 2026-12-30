"""The cleared games in the person's own Google spreadsheet.

No Google account is connected to Cherry Shelf: the person pastes SCRIPT into their own spreadsheet and
publishes it as a web app. Its address and the key inside are all that is needed to write there, and the
script can touch that one spreadsheet only.

A row belongs to a game by the ID in a column of its own, so rows may be sorted, and other columns filled in,
by hand. Rows and columns are never deleted, and an empty value never replaces what stands in a cell: a new,
empty catalog must not wipe out the copy that was meant to save it. Only text is written, and only into cells
that say something else: colours, notes and links made in the spreadsheet stay. Only the columns are made to fit.
"""

import hashlib
import json
import re
import secrets
import unicodedata
import urllib.error
import urllib.request

from . import USER_AGENT

FIELDS = {"no": "番号", "title": "作品名", "authors": "作者", "my_rating": "評価", "my_difficulty": "難易度",
          "rating": "デリフル評価", "difficulty": "デリフル難易度", "deaths": "デス", "time": "タイム", "date": "クリア日", "video": "動画", "memo": "メモ",
          "df_url": "作品ページ"}
SCORES = {"rating": 1, "my_rating": 1, "difficulty": 10, "my_difficulty": 10}  # one star for so many points
LINKS = ("video", "df_url")
LINK_TEXT = "リンク"  # when the address is not shown and no other text was chosen
SORTS = ("no", "title", "authors", "my_rating", "my_difficulty", "rating", "difficulty", "deaths", "time", "date")
DATE_FORMATS = tuple(sign.join(order) for sign in "/-." for order in ("YMD", "DMY", "MDY"))
ID_NAME = "ID"
OLD_NAMES = {"id": "Cherry Shelf ID", "rating": "評価", "difficulty": "難易度", "my_rating": "自分の評価", "my_difficulty": "自分の難易度",
             "df_url": "DFのページ", "deaths": "デス数"}  # headings Cherry Shelf gave before, kept with the columns
# The columns from A on. key: one of FIELDS, "id", or "gap1", "gap2"...: a column of the person's own.
# style: "" / "stars" for a score, "" (as in Cherry Shelf) / one of DATE_FORMATS for a date, "" / "text" for a link
def _column(key: str, name: str = "", style: str = "", text: str = "") -> dict:
    return {"key": key, "name": name, "style": style, "text": text}


COLUMNS = [_column(k) for k in ("no", "title", "authors", "my_rating", "my_difficulty", "deaths", "time", "date", "video", "memo", "id")]
DEFAULTS = {"on": False, "url": "", "name": "", "link": "", "key": "", "app": "", "tab": "クリアアイワナ", "head": 1,
            "sort": "no", "up": True, "undated": True, "nodf": True, "columns": COLUMNS, "names": 2}
VERSION = 3  # of SCRIPT
TIMEOUT = 120
_URL = re.compile(r"https://script\.google\.com/(?:a/macros/[\w.-]+|macros)/s/[\w-]+/exec")
_GAP = re.compile(r"gap\d+")

SCRIPT = r"""/** @OnlyCurrentDoc */
// Cherry Shelf: writes the cleared games into this spreadsheet.
const KEY = "__KEY__";
const VERSION = __VERSION__;

function doPost(e) {
  const lock = LockService.getScriptLock();
  let out;
  try {
    const q = JSON.parse(e.postData.contents);
    if (q.key !== KEY) throw new Error("wrong-key");
    lock.waitLock(60000);
    const book = SpreadsheetApp.getActiveSpreadsheet();
    out = q.op === "put" ? write(book, q) : {};
    out.v = VERSION;
    out.name = book.getName();
    out.link = book.getUrl();
    out.tabs = book.getSheets().map((s) => s.getName());
  } catch (err) {
    out = { error: String((err && err.message) || err) };
  } finally {
    lock.releaseLock();
  }
  return ContentService.createTextOutput(JSON.stringify(out)).setMimeType(ContentService.MimeType.JSON);
}

function write(book, q) {
  const sheet = book.getSheetByName(q.tab) || book.insertSheet(q.tab);
  if (sheet.getMaxColumns() < q.cols.length) sheet.insertColumnsAfter(sheet.getMaxColumns(), q.cols.length - sheet.getMaxColumns());
  if (sheet.getMaxRows() < q.head + 1) sheet.insertRowsAfter(sheet.getMaxRows(), q.head + 1 - sheet.getMaxRows());
  const at = places(sheet, q), first = q.head + 1, count = Math.max(0, sheet.getLastRow() - q.head);
  const read = (col) => (count ? sheet.getRange(first, col, count, 1).getDisplayValues().map((r) => r[0].trim()) : []);
  const ids = read(at.id);
  if (ids.some((v) => v && !/^(df|own):/.test(v))) throw new Error("id-column");

  const old = new Map(q.was.map((w) => [w.key, w.name])), cols = q.cols.filter((c) => at[c.key] && !c.gap);
  const head = sheet.getRange(q.head, 1, 1, sheet.getMaxColumns()).getDisplayValues()[0];
  cols.forEach((c) => {
    const now = head[at[c.key] - 1];
    if (now !== c.name && (!now || now === old.get(c.key))) { sheet.getRange(q.head, at[c.key]).setValue("'" + c.name); head[at[c.key] - 1] = c.name; }
  });

  // the row of each game: by its ID, else by the title in a row that has no ID of this catalog yet
  const byId = new Map(), byTitle = new Map(), titles = at.title ? read(at.title) : [];
  let used = 0;
  cols.forEach((c) => (c.key === "title" ? titles : c.key === "id" ? ids : read(at[c.key])).forEach((v, i) => { if (v) used = Math.max(used, i + 1); }));
  ids.forEach((v, i) => {
    if (v && !byId.has(v)) byId.set(v, i);
    const free = !v || (v.startsWith("own:") && !v.startsWith("own:" + q.app + ":")), t = (titles[i] || "").toLowerCase();
    if (free && t) byTitle.set(t, [...(byTitle.get(t) || []), i]);
  });
  const fresh = [], known = [], idOf = (r) => [r[0], r[3]].find((id) => byId.has(id));
  q.rows.filter(idOf).forEach((r) => known.push([byId.get(idOf(r)), r]));
  q.rows.filter((r) => !idOf(r)).forEach((r) => {
    const same = byTitle.get(String(r[1]).trim().toLowerCase());
    if (same && same.length) known.push([same.shift(), r]); else fresh.push(r);
  });
  const last = q.head + used + fresh.length;
  if (sheet.getMaxRows() < last) sheet.insertRowsAfter(sheet.getMaxRows(), last - sheet.getMaxRows());
  const rows = known.concat(fresh.map((r, i) => [used + i, r])).sort((a, b) => a[0] - b[0]);
  q.fields.forEach((key, n) => put(sheet, first, at[key], rows.map(([i, r]) => [i, r[2][n]]), q.links[key]));
  put(sheet, first, at.id, rows.map(([i, r]) => [i, r[0]]));
  if (q.order.length) sort(sheet, first, at.id, q.order);
  fit(sheet, q.head, q.cols.map((c) => at[c.key]).filter(Boolean));
  return { added: fresh.length, written: rows.length, at: at, head: head };
}

// Where each column is. It may have been moved by hand since the last time; a new order chosen in Cherry Shelf
// moves the columns with all they hold, new ones are put in between, and what is no longer wanted goes to the right.
function places(sheet, q) {
  const row = () => sheet.getRange(q.head, 1, 1, sheet.getMaxColumns()).getDisplayValues()[0];
  const head = row(), at = {};
  if (!q.was.length || sheet.getLastRow() === 0) {
    q.cols.forEach((c, i) => { at[c.key] = i + 1; });
    return at;
  }
  let shift = 0;
  q.was.forEach((w) => {
    if (w.gap) { at[w.key] = w.col + shift; return; }
    const same = head.map((h, i) => (h === w.name ? i + 1 : 0)).filter(Boolean);
    at[w.key] = same.includes(w.col) || same.length !== 1 ? w.col : same[0];
    shift = at[w.key] - w.col;
  });
  if (q.redo) {
    const tags = head.map(() => "");
    q.was.filter((w) => !w.gap).forEach((w) => { tags[at[w.key] - 1] = w.key; });
    q.was.filter((w) => w.gap).forEach((w) => { if (tags[at[w.key] - 1] === "") tags[at[w.key] - 1] = w.key; });
    q.cols.forEach((c, i) => {
      let j = tags.indexOf(c.key);
      if (j < 0 && !c.gap) j = tags.findIndex((t, x) => x >= i && !t && head[x] === c.name);  // taken out once, wanted again
      if (j < 0 && i < tags.length && !tags[i] && empty(sheet, i + 1)) j = i;
      if (j < 0) {
        if (i < tags.length) sheet.insertColumnBefore(i + 1); else sheet.insertColumnAfter(tags.length);
        tags.splice(i, 0, ""); head.splice(i, 0, "");
        j = i;
      }
      tags[j] = c.key;
      if (j === i) return;
      sheet.moveColumns(sheet.getRange(1, j + 1), i + 1);
      tags.splice(i, 0, tags.splice(j, 1)[0]);
      head.splice(i, 0, head.splice(j, 1)[0]);
    });
    q.cols.forEach((c, i) => { at[c.key] = i + 1; });
  }
  return at;
}

function empty(sheet, col) {
  return sheet.getRange(1, col, Math.max(1, sheet.getLastRow()), 1).getDisplayValues().every((r) => r[0] === "");
}

// Cells of one column, neighbours together. An empty value leaves the cell as it is, and so does one that is there already.
function put(sheet, first, col, cells, link) {
  cells = cells.filter((c) => c[1] !== "");
  if (!cells.length) return;
  const low = cells[0][0], range = sheet.getRange(first + low, col, cells[cells.length - 1][0] - low + 1, 1);
  if (link) {  // [text, address]
    const now = range.getRichTextValues();
    cells = cells.filter(([i, v]) => {
      const c = now[i - low][0];
      return !c || c.getLinkUrl() !== v[1] || ((link.again || !v[1]) && c.getText() !== v[0]);  // a name given to a link by hand stays
    }).map(([i, v]) => [i, SpreadsheetApp.newRichTextValue().setText(v[0]).setLinkUrl(v[1]).build()]);
  } else {
    const now = range.getValues();
    cells = cells.filter(([i, v]) => now[i - low][0] !== v).map(([i, v]) => [i, "'" + v]);  // always text
  }
  let from = 0, run = [];
  const flush = () => {
    const r = run.length && sheet.getRange(first + from, col, run.length, 1);
    if (r) { if (link) r.setRichTextValues(run); else r.setValues(run); }
    run = [];
  };
  cells.forEach(([i, value]) => {
    if (run.length && i !== from + run.length) flush();
    if (!run.length) from = i;
    run.push([value]);
  });
  flush();
}

// Every column as narrow as what it holds, an empty one as wide as a row is high. Hidden ones stay hidden.
function fit(sheet, head, columns) {
  SpreadsheetApp.flush();
  columns.forEach((col) => {
    if (sheet.isColumnHiddenByUser(col)) return;
    if (empty(sheet, col)) { sheet.setColumnWidth(col, sheet.getRowHeight(head + 1)); return; }
    sheet.autoResizeColumn(col);
    sheet.setColumnWidth(col, sheet.getColumnWidth(col) + 6);  // Japanese text comes out a little too narrow
  });
}

// Whole rows in the order of these IDs; the ones not among them stay behind, as they were.
function sort(sheet, first, idCol, order) {
  const count = sheet.getLastRow() - first + 1, rank = new Map(order.map((id, i) => [id, i]));
  if (count < 2) return;
  const keys = sheet.getRange(first, idCol, count, 1).getDisplayValues().map((r, i) => (rank.has(r[0]) ? rank.get(r[0]) : order.length + i));
  if (keys.every((k, i) => !i || keys[i - 1] < k)) return;
  const wide = sheet.getLastColumn();
  sheet.insertColumnAfter(wide);  // holds the order for a moment
  try {
    sheet.getRange(first, wide + 1, count, 1).setNumberFormat("0").setValues(keys.map((k) => [k]));
    sheet.getRange(first, 1, count, wide + 1).sort({ column: wide + 1, ascending: true });
  } finally {
    sheet.deleteColumn(wide + 1);
  }
}
"""


class SheetError(RuntimeError):
    pass


class SheetOffline(SheetError):
    """Google could not be reached: tried again later."""


def number(column: str) -> int:
    n = 0
    for c in column:
        n = n * 26 + ord(c) - 64
    return n


def _from_letters(columns: list, id_letter) -> list[dict]:
    """The first form of the setting, [[letter, key, name]...] and the letter of the ID: the same columns."""
    at = {number(c[0]): _column(c[1], str(c[2])) for c in columns
          if len(c) == 3 and c[1] in FIELDS and re.fullmatch(r"[A-Z]{1,2}", str(c[0]))}
    at[number(id_letter) if re.fullmatch(r"[A-Z]{1,2}", str(id_letter or "")) else max(at, default=0) + 1] = _column("id")
    gaps = iter(range(1, 1000))
    return [at.get(n) or _column(f"gap{next(gaps)}") for n in range(1, max(at) + 1)]


def _columns(saved, id_letter=None) -> list[dict]:
    if not isinstance(saved, list):
        return [dict(c) for c in COLUMNS]
    if any(isinstance(c, (list, tuple)) for c in saved):
        saved = _from_letters([c for c in saved if isinstance(c, (list, tuple))], id_letter)
    out: dict[str, dict] = {}
    for c in saved:
        key = c.get("key") if isinstance(c, dict) else None
        if not isinstance(key, str) or key in out or not (key in FIELDS or key == "id" or _GAP.fullmatch(key)):
            continue
        name, style, text = (str(c.get(k) or "").strip()[:100] for k in ("name", "style", "text"))
        allowed = ("stars",) if key in SCORES else DATE_FORMATS if key == "date" else ("text",) if key in LINKS else ()
        out[key] = _column(key, name, style if style in allowed else "", text if key in LINKS else "")
    out.setdefault("id", _column("id"))
    return list(out.values())


def clean(saved) -> dict:
    saved = saved if isinstance(saved, dict) else {}
    out = {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS and isinstance(v, type(DEFAULTS[k]))}}
    out["columns"] = _columns(saved.get("columns"), saved.get("id"))
    if out["sort"] not in SORTS:
        out.update(sort=DEFAULTS["sort"], up=DEFAULTS["up"])
    if saved.get("names") != DEFAULTS["names"]:  # chosen under the old names: those become the new ones
        for c in out["columns"]:
            if c["name"] == OLD_NAMES.get(c["key"]):
                c["name"] = ""
        out["names"] = DEFAULTS["names"]
    if not _URL.fullmatch(out["url"]):
        out.update(url="", on=False)
    return out


def keys() -> dict:
    """Made once: what the script asks for, and the mark of this catalog in the IDs of games that are not on DF."""
    return {"key": secrets.token_urlsafe(24), "app": secrets.token_hex(3)}


def checked(config: dict) -> dict:
    """A choice made in the window; ValueError says what is wrong with it."""
    out = clean(config)
    out["tab"], out["head"] = out["tab"].strip(), min(max(out["head"], 1), 1000)
    if not any(c["key"] in FIELDS for c in out["columns"]):
        raise ValueError("書き込む列を1つ以上入れてください")
    if not out["tab"]:
        raise ValueError("シート名を入力してください")
    return out


def script(config: dict) -> str:
    return SCRIPT.replace("__KEY__", config["key"]).replace("__VERSION__", str(VERSION))


def show_date(day: str, form: str) -> str:
    parts = dict(zip("YMD", day.split("-")))
    return re.sub("[YMD]", lambda m: parts.get(m[0], ""), form) if day else ""


def stars(value: float, step: int) -> str:
    n = min(10, max(0, int(value // step)))
    return "★" * n + "☆" * (10 - n)


def _values(game: dict, mine: dict) -> dict:
    own = (mine.get(str(game["df_id"])) or [None, None]) if game["df_id"] else [game["rating"], game["difficulty"]]
    there = {} if game["df_id"] else {"rating": None, "difficulty": None}  # DF has none for it
    return {**game, **there, "authors": ", ".join(game["authors"]), "my_rating": own[0], "my_difficulty": own[1],
            "df_url": f"https://delicious-fruit.com/game/{game['df_id']}" if game["df_id"] else ""}


def _cell(column: dict, value, dates: str):
    """What stands in the cell: text, or for a link [text, address]."""
    key = column["key"]
    if value is None or value == "":
        return ""
    if key in SCORES:
        return stars(value, SCORES[key]) if column["style"] == "stars" else f"{value:.1f}"
    if key == "date":
        return show_date(value, column["style"] or dates)
    if key in LINKS and re.match(r"https?://\S+$", str(value), re.I):
        return [(column["text"] or LINK_TEXT) if column["style"] == "text" else value, value]
    return [str(value), None] if key in LINKS else str(value)


def _text_order(text: str) -> str:
    """Upper and lower case, wide and narrow letters, hiragana and katakana are the same."""
    return "".join(chr(ord(c) - 96) if "ァ" <= c <= "ヶ" else c for c in unicodedata.normalize("NFKC", text).casefold())


def _sorted(config: dict, games: list[dict]) -> list[dict]:
    """In the chosen order, the ones without a value last. Equal ones: by their
    number, whatever the direction, then the ones without a number (as they come: the hardest first)."""
    key = {"date": "no"}.get(config["sort"], config["sort"])
    games = sorted(games, key=lambda g: (not g.get("no"), g.get("no") or 0))

    def value(g):
        v = g.get(key)
        if key == "time":
            parts = re.findall(r"\d+(?:\.\d+)?", str(v or ""))
            return sum(float(p) * 60 ** i for i, p in enumerate(reversed(parts)))
        return _text_order(v or "") if key in ("title", "authors") else v
    known = [g for g in games if value(g)]
    return sorted(known, key=value, reverse=not config["up"]) + [g for g in games if not value(g)]


def fields(config: dict) -> list[dict]:
    return [c for c in config["columns"] if c["key"] in FIELDS]


def rows(config: dict, cleared: list[dict], mine: dict, dates: str = DATE_FORMATS[0]) -> list[list]:
    """[ID, title, the values of the columns, its ID before it was linked to DF] for each cleared game."""
    out = []
    for game in _sorted(config, [_values(g, mine) for g in cleared if (g["df_id"] or (g["owned_id"] and config["nodf"])) and (g["date"] or config["undated"])]):
        cells = [_cell(c, game.get(c["key"]), dates) for c in fields(config)]
        here = f"own:{config['app']}:{game['owned_id']}" if game["owned_id"] else ""
        out.append([f"df:{game['df_id']}" if game["df_id"] else here, game["title"], cells, here if game["df_id"] else ""])
    return out


def digest(value) -> str:
    return hashlib.sha1(json.dumps(value, ensure_ascii=True).encode()).hexdigest()[:12]


def layout(config: dict, dates: str = "") -> str:
    """Changes when everything has to be written again."""
    return digest([config[k] for k in ("url", "tab", "head", "columns", "sort", "up")] + [dates, VERSION])


def name_of(column: dict) -> str:
    return column["name"] or (ID_NAME if column["key"] == "id" else FIELDS.get(column["key"], ""))


def placed(config: dict) -> list[dict]:
    """Where the columns are, kept until the next time."""
    return [{**c, "name": name_of(c), "col": i + 1} for i, c in enumerate(config["columns"])]


def found(config: dict, answer: dict) -> list[dict]:
    """The columns as they stand in the spreadsheet now, moved or renamed by hand."""
    at, head = answer.get("at") or {}, answer.get("head") or []
    ours = {at[c["key"]]: c for c in config["columns"] if c["key"] in at and not _GAP.fullmatch(c["key"])}
    if "id" not in at or len(ours) != sum(not _GAP.fullmatch(c["key"]) for c in config["columns"]):
        return config["columns"]
    gaps = {at.get(c["key"]): c["key"] for c in config["columns"] if _GAP.fullmatch(c["key"])}
    free = (f"gap{n}" for n in range(1, 1000) if f"gap{n}" not in gaps.values())
    out = []
    for n in range(1, max(ours) + 1):
        name = str(head[n - 1])[:100] if n <= len(head) else ""
        out.append({**ours[n], "name": name or ours[n]["name"]} if n in ours else _column(gaps.get(n) or next(free), name))
    return out


def write(config: dict, lines: list[list], order: list[str], was: list[dict], redo: bool) -> dict:
    """was: placed() of the last time. redo: the columns were chosen anew, so they are put in that order."""
    old = {w["key"]: w for w in was}
    again = {c["key"]: any((old.get(c["key"]) or c)[k] != c[k] for k in ("style", "text")) for c in fields(config) if c["key"] in LINKS}
    return _ask(config, op="put", tab=config["tab"], head=config["head"], app=config["app"],
                cols=[{"key": c["key"], "name": name_of(c), "gap": bool(_GAP.fullmatch(c["key"]))} for c in config["columns"]],
                was=[{"key": w["key"], "name": w["name"], "col": w["col"], "gap": bool(_GAP.fullmatch(w["key"]))} for w in was],
                fields=[c["key"] for c in fields(config)], links={k: {"again": v} for k, v in again.items()},
                redo=redo, rows=lines, order=order)


def check(config: dict) -> dict:
    return _ask(config, op="check")


OLD_SCRIPT = "スプレッドシート側のコードが古くなっています。「スプレッドシート」の画面から、新しいコードに貼り替えてください"
_ERRORS = {
    "wrong-key": "スクリプトのコードが、このCherry Shelfのものと違います。コードをコピーして貼り直し、「デプロイを管理」から新しいバージョンにしてください",
    "id-column": "照合用IDの列に、別の文字が入っています。照合用IDを空いている列に移してください",
}


def _ask(config: dict, **query) -> dict:
    if not _URL.fullmatch(config["url"]):
        raise SheetError("ウェブアプリのURLを貼り付けてください（https://script.google.com/ で始まり、/exec で終わります）")
    request = urllib.request.Request(config["url"], data=json.dumps({"key": config["key"], **query}).encode("ascii"),
                                     headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as answer:
            text = answer.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        if exc.code >= 500 or exc.code == 429:
            raise SheetOffline("Googleが混み合っています。しばらくしてからもう一度試します") from exc
        if exc.code in (401, 403):
            raise SheetError("書き込めませんでした。デプロイの「アクセスできるユーザー」を「全員」にしてください") from exc
        raise SheetError(f"ウェブアプリが見つかりません（{exc.code}）。URLを確認してください") from exc
    except OSError as exc:
        raise SheetOffline("Googleに接続できませんでした") from exc
    try:
        out = json.loads(text)
        assert isinstance(out, dict)
    except (ValueError, AssertionError) as exc:  # a page of Google instead: mostly the one to log in
        raise SheetError("書き込めませんでした。デプロイの「アクセスできるユーザー」が「全員」になっているか確認してください") from exc
    if out.get("error"):
        raise SheetError(_ERRORS.get(out["error"], f"スプレッドシートのエラー：{out['error']}"))
    if (out.get("v") or 1) < VERSION:
        raise SheetError(OLD_SCRIPT)
    return out
