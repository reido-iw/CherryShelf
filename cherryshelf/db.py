"""SQLite storage: settings, the Delicious Fruit and Fangame Archive caches, and the catalog."""

import json
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path

from . import obs
from .matcher import loose, normalize

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS df_games (
    id           INTEGER PRIMARY KEY,
    name         TEXT NOT NULL,
    sortname     TEXT,
    authors      TEXT NOT NULL DEFAULT '[]',
    url          TEXT,
    rating       REAL,
    difficulty   REAL,
    rating_count INTEGER NOT NULL DEFAULT 0,
    date_created TEXT,
    norm         TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS df_games_norm ON df_games(norm);
CREATE TABLE IF NOT EXISTS fa_games (
    id           INTEGER PRIMARY KEY,
    df_id        INTEGER,
    wiki_id      INTEGER,
    title        TEXT NOT NULL,
    creator      TEXT,
    url          TEXT,
    tags         TEXT NOT NULL DEFAULT '[]',
    engine       TEXT,
    release_date TEXT,
    file_size    INTEGER NOT NULL DEFAULT 0,
    screenshots  TEXT NOT NULL DEFAULT '[]',
    page_url     TEXT,
    norm         TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS fa_games_df ON fa_games(df_id);
CREATE INDEX IF NOT EXISTS fa_games_norm ON fa_games(norm);
CREATE TABLE IF NOT EXISTS owned (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    df_id       INTEGER,
    title       TEXT NOT NULL,
    folder      TEXT NOT NULL UNIQUE,
    exe         TEXT,
    added_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS owned_df ON owned(df_id);
CREATE TABLE IF NOT EXISTS groups (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    name   TEXT NOT NULL,
    color  TEXT NOT NULL DEFAULT '#d7263d',
    sort   INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS user_lists (
    kind    TEXT NOT NULL,           -- clear / favorite / bookmark
    game_id INTEGER NOT NULL,
    PRIMARY KEY (kind, game_id)
);
CREATE TABLE IF NOT EXISTS records (  -- clear record and note, kept when a game leaves the catalog
    key        TEXT PRIMARY KEY,      -- "df:<DF id>", or "own:<owned id>" for games without one
    cleared_at TEXT NOT NULL DEFAULT '',
    deaths     INTEGER,
    time       TEXT NOT NULL DEFAULT '',
    video      TEXT NOT NULL DEFAULT '',
    shot       TEXT NOT NULL DEFAULT '',
    memo       TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS plays (   -- one row per play session, kept when a game leaves the catalog
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    owned_id   INTEGER,
    df_id      INTEGER,
    title      TEXT NOT NULL,
    started_at TEXT NOT NULL,
    seconds    INTEGER NOT NULL DEFAULT 0,
    deaths     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS plays_started ON plays(started_at);
"""

# Columns added after the first release, applied to existing databases on start.
MIGRATIONS = {
    "df_games": {"fa_id": "INTEGER", "df_thumb": "TEXT",
                 "df_tags": "TEXT"},  # [[name, count]...] most used first, read with the game's page
    "owned": {
        "group_id": "INTEGER",
        "launches": "INTEGER NOT NULL DEFAULT 0",
        "last_played": "TEXT",
        "play_seconds": "INTEGER NOT NULL DEFAULT 0",
        "patched": "TEXT",
        "thumb": "TEXT",           # file name of the user's own title screenshot
        "deaths": "INTEGER",       # last seen in the game's title bar
        "game_time": "TEXT",
        "deaths_total": "INTEGER", # every death seen, over all save data (library.count_deaths)
        "deaths_max": "INTEGER",
        "death_ends": "TEXT",
        "save_mode": "TEXT",       # Studio games: "own" (a save folder of its own) / "shared" / not asked yet
    },
}

DEFAULT_SETTINGS = {
    "catalog_root": "",
    "register_mode": "move",       # move / copy
    "patch_before_launch": True,   # run Debugger Helper once before the first launch
    "patch_vpatch": True,
    "patch_backup": True,
    "startup_apps": [],            # [{"path": str, "args": str, "enabled": bool}]
    "startup_with_game": False,    # also start the enabled apps when a game is launched
    "shot_hotkey": "F11",          # global key that saves a screenshot of the running game
    "obs": dict(obs.DEFAULTS),     # the overlay for OBS (obs.py)
}

# Release date: the archive's date when it has one, else the day the game was added to DF. About 200
# games carry DF's placeholder 2000-01-01, one 1999-12-31: no fangame is that old, so NULL (unknown).
NO_DATE = "2000-01-01"
RELEASE = (f"COALESCE(CASE WHEN f.release_date > '{NO_DATE}' THEN f.release_date END, "
           f"CASE WHEN d.date_created > '{NO_DATE}' THEN d.date_created END)")

SORTS = {
    "date": RELEASE,
    "rating": "d.rating",
    "difficulty": "d.difficulty",
    "name": "lower(d.name)",
    "size": "f.file_size",
    "count": "d.rating_count",
}


def _json(value, default):
    try:
        return json.loads(value) if value else default
    except ValueError:
        return default


def _game_row(row) -> dict:
    game = dict(row)
    game["authors"] = _json(game.get("authors"), [])
    for key in ("fa_tags", "fa_screenshots", "df_tags"):
        if key in game:
            game[key] = _json(game[key], [])
    game.pop("norm", None)
    return game


class Database:
    def __init__(self, path: Path):
        self.lock = threading.RLock()
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        with self.lock:
            self.conn.executescript(SCHEMA)
            for table, columns in MIGRATIONS.items():
                have = {row["name"] for row in self.conn.execute(f"PRAGMA table_info({table})")}
                for column, decl in columns.items():
                    if column not in have:
                        self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
            self.conn.execute("CREATE INDEX IF NOT EXISTS df_games_fa ON df_games(fa_id)")
            self.conn.commit()

    def close(self):
        with self.lock:
            self.conn.close()

    # ---- meta / settings -------------------------------------------------

    def get_meta(self, key: str, default=None):
        with self.lock:
            row = self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return default if row is None else json.loads(row["value"])

    def set_meta(self, key: str, value) -> None:
        with self.lock:
            self.conn.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value, ensure_ascii=False)),
            )
            self.conn.commit()

    def settings(self) -> dict:
        saved = self.get_meta("settings", {}) or {}
        return {**DEFAULT_SETTINGS, **saved, "obs": obs.clean(saved.get("obs"))}

    def save_settings(self, changes: dict) -> dict:
        merged = self.settings()
        merged.update({k: v for k, v in changes.items() if k in DEFAULT_SETTINGS})
        if not isinstance(merged.get("shot_hotkey"), str):
            merged["shot_hotkey"] = DEFAULT_SETTINGS["shot_hotkey"]
        if merged["register_mode"] not in ("move", "copy"):
            merged["register_mode"] = "move"
        apps = []
        for app in merged.get("startup_apps") or []:
            if isinstance(app, dict) and isinstance(app.get("path"), str) and app["path"].strip():
                apps.append({"path": app["path"].strip(), "args": str(app.get("args") or ""),
                             "enabled": bool(app.get("enabled", True))})
        merged["startup_apps"] = apps
        for key in ("patch_before_launch", "patch_vpatch", "patch_backup", "startup_with_game"):
            merged[key] = bool(merged[key])
        merged["obs"] = obs.clean(merged.get("obs"))
        self.set_meta("settings", merged)
        return merged

    # ---- Delicious Fruit cache -------------------------------------------

    def upsert_df_games(self, games: list[dict]) -> int:
        rows = [
            (g["id"], g["name"], g.get("sortname") or "", json.dumps(g.get("authors") or [], ensure_ascii=False),
             g.get("url") or "", g.get("rating"), g.get("difficulty"), int(g.get("rating_count") or 0),
             g.get("date_created") or "", normalize(g["name"]))
            for g in games
        ]
        with self.lock:
            self.conn.executemany(
                "INSERT INTO df_games(id, name, sortname, authors, url, rating, difficulty, rating_count, "
                "date_created, norm) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET name = excluded.name, sortname = excluded.sortname, "
                "authors = excluded.authors, url = excluded.url, rating = excluded.rating, "
                "difficulty = excluded.difficulty, rating_count = excluded.rating_count, "
                "date_created = excluded.date_created, norm = excluded.norm",
                rows,
            )
            self.conn.executemany(
                "UPDATE df_games SET fa_id = (SELECT min(id) FROM fa_games WHERE df_id = ?) WHERE id = ?",
                [(g["id"], g["id"]) for g in games],
            )
            self.conn.commit()
        return len(rows)

    # ---- the shared list (feed.py) ------------------------------------------

    _FEED_DF = "id, name, sortname, authors, url, rating, difficulty, rating_count, date_created, df_thumb"
    _FEED_FA = "id, df_id, wiki_id, title, creator, url, tags, engine, release_date, file_size, screenshots, page_url"

    def feed_rows(self) -> dict:
        with self.lock:
            return {kind: [list(row) for row in self.conn.execute(f"SELECT {columns} FROM {table} ORDER BY id")]
                    for kind, columns, table in (("df", self._FEED_DF, "df_games"), ("fa", self._FEED_FA, "fa_games"))}

    def apply_feed(self, df: list[list], fa: list[list]) -> int:
        """Take over a shared list. Only rows that differ are written, so a daily update is quick
        and the window stays responsive. Returns how many games changed."""
        have = {kind: {row[0]: row for row in rows} for kind, rows in self.feed_rows().items()}
        new_df = []
        for row in df:
            old = have["df"].get(row[0])
            row = [*row[:9], row[9] or (old[9] if old else None)]  # a picture found on the game's page stays
            if row != old:
                new_df.append((*row, normalize(row[1])))
        new_fa = [(*row, normalize(row[3])) for row in fa if row != have["fa"].get(row[0])]
        gone = have["fa"].keys() - {row[0] for row in fa}
        with self.lock:
            names = self._FEED_DF.split(", ") + ["norm"]
            self.conn.executemany(
                f"INSERT INTO df_games({', '.join(names)}) VALUES({', '.join('?' * len(names))}) ON CONFLICT(id) DO UPDATE SET "
                + ", ".join(f"{n} = excluded.{n}" for n in names[1:]), new_df)
            self.conn.executemany("DELETE FROM fa_games WHERE id = ?", [(i,) for i in gone])
            self.conn.executemany(f"INSERT OR REPLACE INTO fa_games({self._FEED_FA}, norm) VALUES({', '.join('?' * 13)})", new_fa)
            if new_df or new_fa or gone:
                self.conn.execute("UPDATE df_games SET fa_id = (SELECT min(id) FROM fa_games WHERE df_id = df_games.id) "
                                  "WHERE fa_id IS NOT (SELECT min(id) FROM fa_games WHERE df_id = df_games.id)")
            self.conn.commit()
        return len(new_df) + len(new_fa) + len(gone)

    def set_release_dates(self, dates: dict[int, str]) -> int:
        """Dates people looked up (dates.csv); they win over both sites' dates."""
        with self.lock:
            rows = [(date, game_id) for game_id, date in dates.items()]
            done = self.conn.executemany("UPDATE df_games SET date_created = ? WHERE id = ?", rows).rowcount
            self.conn.executemany("UPDATE fa_games SET release_date = ? WHERE df_id = ?", rows)
            self.conn.commit()
        return max(0, done)

    def set_fa_links(self, links: dict[int, int | None]) -> None:
        """Corrected links (links.csv): {Fangame Archive id: DF id or None}."""
        with self.lock:
            touched = {i for i in links.values() if i}
            for fa_id, df_id in links.items():
                row = self.conn.execute("SELECT df_id FROM fa_games WHERE id = ?", (fa_id,)).fetchone()
                if row is not None and row["df_id"]:
                    touched.add(row["df_id"])
                self.conn.execute("UPDATE fa_games SET df_id = ? WHERE id = ?", (df_id, fa_id))
            self.conn.executemany("UPDATE df_games SET fa_id = (SELECT min(id) FROM fa_games WHERE df_id = df_games.id) WHERE id = ?",
                                  [(i,) for i in touched])
            self.conn.commit()

    def undated_games(self, also=()) -> list[dict]:
        """Games without a known release date, and the ones in also, by name."""
        also = set(also)
        with self.lock:
            rows = self.conn.execute(f"SELECT d.id, d.name, d.authors, {RELEASE} AS release FROM df_games d "
                                     "LEFT JOIN fa_games f ON f.id = d.fa_id ORDER BY lower(d.name)").fetchall()
        return [{"id": r["id"], "name": r["name"], "authors": _json(r["authors"], [])}
                for r in rows if not r["release"] or r["id"] in also]

    def search_fa(self, query: str, limit: int = 40) -> list[dict]:
        """Fangame Archive entries by title or creator (all words), or by a DF id, with the DF game each belongs to."""
        words = query.split()
        if not words:
            return []
        where = " AND ".join("(f.title LIKE ? ESCAPE '\\' OR f.creator LIKE ? ESCAPE '\\')" for _ in words)
        params = [p for w in words for p in ["%" + w.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"] * 2]
        if query.strip().isdigit():
            where, params = f"({where}) OR f.df_id = ?", [*params, int(query)]
        with self.lock:
            rows = self.conn.execute("SELECT f.id, f.title, f.creator, f.page_url, f.df_id, d.name AS df_name, d.authors AS df_authors "
                                     f"FROM fa_games f LEFT JOIN df_games d ON d.id = f.df_id WHERE {where} "
                                     "ORDER BY length(f.title), f.title LIMIT ?", [*params, limit]).fetchall()
        return [{**dict(r), "df_authors": _json(r["df_authors"], [])} for r in rows]

    def update_df_detail(self, game: dict) -> None:
        """Refresh one cached game from a detail answer, keeping fields the detail lacks."""
        with self.lock:
            self.conn.execute(
                "UPDATE df_games SET name = ?, authors = ?, url = ?, rating = ?, difficulty = ?, norm = ? "
                "WHERE id = ?",
                (game["name"], json.dumps(game.get("authors") or [], ensure_ascii=False), game.get("url") or "",
                 game.get("rating"), game.get("difficulty"), normalize(game["name"]), game["id"]),
            )
            self.conn.commit()

    def set_df_thumb(self, game_id: int, url: str) -> None:
        with self.lock:
            self.conn.execute("UPDATE df_games SET df_thumb = ? WHERE id = ?", (url or "", game_id))
            self.conn.commit()

    def set_df_thumbs(self, urls: dict[int, str]) -> None:
        with self.lock:
            self.conn.executemany("UPDATE df_games SET df_thumb = ? WHERE id = ?",
                                  [(url, game_id) for game_id, url in urls.items()])
            self.conn.commit()

    def set_df_tags(self, game_id: int, tags: list[dict]) -> None:
        rows = [[t["name"], t["count"]] for t in tags]
        with self.lock:
            self.conn.execute("UPDATE df_games SET df_tags = ? WHERE id = ?",
                              (json.dumps(rows, ensure_ascii=False), game_id))
            self.conn.commit()

    def df_count(self) -> int:
        with self.lock:
            return self.conn.execute("SELECT COUNT(*) FROM df_games").fetchone()[0]

    _GAME_SELECT = (
        "SELECT d.*, f.file_size AS size, f.url AS fa_url, f.tags AS fa_tags, f.screenshots AS fa_screenshots, "
        f"f.release_date AS fa_release, {RELEASE} AS release, f.engine AS engine, f.title AS fa_title "
        "FROM df_games d LEFT JOIN fa_games f ON f.id = d.fa_id"
    )

    def df_game(self, game_id: int) -> dict | None:
        with self.lock:
            row = self.conn.execute(f"{self._GAME_SELECT} WHERE d.id = ?", (game_id,)).fetchone()
        return None if row is None else _game_row(row)

    def df_games_for_matching(self) -> list[tuple[int, str, str]]:
        with self.lock:
            rows = self.conn.execute("SELECT id, name, norm FROM df_games").fetchall()
        return [(row["id"], row["name"], row["norm"]) for row in rows]

    def df_namesakes(self, game_id: int) -> list[int]:
        """Other DF games with the same title (ignoring case and spacing, but not symbols)."""
        with self.lock:
            rows = self.conn.execute(
                "SELECT id, name FROM df_games WHERE norm = (SELECT norm FROM df_games WHERE id = ?)",
                (game_id,),
            ).fetchall()
        names = {row["id"]: loose(row["name"]) for row in rows}
        mine = names.get(game_id)
        return [other for other, name in names.items() if other != game_id and name == mine]

    def _filters(self, f: dict) -> tuple[list[str], list]:
        where, params = [], []
        for word in (f.get("query") or "").split():
            where.append("(d.name LIKE ? ESCAPE '\\' OR d.authors LIKE ? ESCAPE '\\')")
            like = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            params += [like, like]
        owned = "d.id IN (SELECT df_id FROM owned WHERE df_id IS NOT NULL)"
        scope = f.get("scope") or "all"
        if scope == "owned":
            where.append(owned)
        elif scope == "unowned":
            where.append(f"NOT {owned}")
        elif scope == "unplayed":
            where.append("d.id IN (SELECT df_id FROM owned WHERE df_id IS NOT NULL GROUP BY df_id "
                         "HAVING sum(launches) = 0)")
        clear = f.get("clear") or "any"
        if clear == "uncleared":
            where.append("d.id NOT IN (SELECT game_id FROM user_lists WHERE kind = 'clear')")
        elif clear == "cleared":
            where.append("d.id IN (SELECT game_id FROM user_lists WHERE kind = 'clear')")
        # A bound at the end of the scale (rating 0-10, difficulty 0-100) is no condition at all:
        # "difficulty up to 100" used to drop every game nobody has rated yet (about 3,000).
        for key, column, edge in (("rating_min", "d.rating >= ?", 0), ("rating_max", "d.rating <= ?", 10),
                                  ("difficulty_min", "d.difficulty >= ?", 0), ("difficulty_max", "d.difficulty <= ?", 100)):
            value = f.get(key)
            if value in (None, ""):
                continue
            try:
                number = float(value)
            except (TypeError, ValueError):
                continue
            if (key.endswith("_min") and number <= edge) or (key.endswith("_max") and number >= edge):
                continue
            where.append(column)
            params.append(number)
        tag = (f.get("tag") or "").strip().casefold()
        if tag:
            where.append("(EXISTS (SELECT 1 FROM json_each(f.tags) WHERE lower(json_each.value) = ?) OR "
                         "EXISTS (SELECT 1 FROM json_each(d.df_tags) t WHERE lower(json_extract(t.value, '$[0]')) = ?))")
            params += [tag, tag]
        if f.get("download") == "direct":
            where.append("(f.url LIKE 'https://file.fangame-archive.com/%')")
        return where, params

    def search_df(self, filters: dict | None = None, sort: str = "date", direction: str = "desc",
                  page: int = 0, limit: int = 50) -> tuple[list[dict], int]:
        where, params = self._filters(filters or {})
        clause = ("WHERE " + " AND ".join(where)) if where else ""
        order = SORTS.get(sort, RELEASE)
        direction = "ASC" if str(direction).lower() == "asc" else "DESC"
        nulls = f"{order} IS NULL, " if sort in ("date", "rating", "difficulty", "size") else ""
        base = "FROM df_games d LEFT JOIN fa_games f ON f.id = d.fa_id"
        with self.lock:
            total = self.conn.execute(f"SELECT COUNT(*) {base} {clause}", params).fetchone()[0]
            rows = self.conn.execute(
                f"{self._GAME_SELECT} {clause} ORDER BY {nulls}{order} {direction}, d.id DESC LIMIT ? OFFSET ?",
                params + [limit, max(0, page) * limit],
            ).fetchall()
        return [_game_row(row) for row in rows], total

    def random_df_id(self, filters: dict | None = None) -> int | None:
        where, params = self._filters(filters or {})
        clause = ("WHERE " + " AND ".join(where)) if where else ""
        with self.lock:
            row = self.conn.execute(
                f"SELECT d.id FROM df_games d LEFT JOIN fa_games f ON f.id = d.fa_id {clause} "
                "ORDER BY RANDOM() LIMIT 1", params).fetchone()
        return None if row is None else row["id"]

    def all_tags(self) -> list[str]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT lower(json_each.value) AS tag, COUNT(*) AS n FROM fa_games, json_each(fa_games.tags) "
                "WHERE df_id IS NOT NULL GROUP BY tag HAVING n >= 3 ORDER BY n DESC LIMIT 400").fetchall()
        return [row["tag"] for row in rows]

    # ---- Fangame Archive cache ---------------------------------------------

    def replace_fa_games(self, games: list[dict]) -> int:
        rows = [
            (g["id"], g.get("df_id"), g.get("wiki_id"), g["title"], g.get("creator") or "", g.get("url") or "",
             json.dumps(g.get("tags") or [], ensure_ascii=False), g.get("engine") or "", g.get("release_date") or "",
             int(g.get("file_size") or 0), json.dumps(g.get("screenshots") or [], ensure_ascii=False),
             g.get("page_url") or "", normalize(g["title"]))
            for g in games
        ]
        with self.lock:
            self.conn.execute("DELETE FROM fa_games")
            self.conn.executemany(
                "INSERT OR REPLACE INTO fa_games(id, df_id, wiki_id, title, creator, url, tags, engine, release_date, "
                "file_size, screenshots, page_url, norm) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
            self.conn.execute("UPDATE df_games SET fa_id = (SELECT min(id) FROM fa_games WHERE df_id = df_games.id)")
            self.conn.commit()
        return len(rows)

    def fa_count(self) -> int:
        with self.lock:
            return self.conn.execute("SELECT COUNT(*) FROM fa_games").fetchone()[0]

    def fa_for_df(self, df_id: int) -> list[dict]:
        with self.lock:
            rows = self.conn.execute("SELECT * FROM fa_games WHERE df_id = ? ORDER BY id", (df_id,)).fetchall()
        return [self._fa_row(row) for row in rows]

    def fa_game(self, fa_id: int) -> dict | None:
        with self.lock:
            row = self.conn.execute("SELECT * FROM fa_games WHERE id = ?", (fa_id,)).fetchone()
        return None if row is None else self._fa_row(row)

    def fa_for_matching(self) -> list[tuple[int, str, str]]:
        with self.lock:
            rows = self.conn.execute("SELECT id, title, norm FROM fa_games").fetchall()
        return [(row["id"], row["title"], row["norm"]) for row in rows]

    @staticmethod
    def _fa_row(row) -> dict:
        game = dict(row)
        game["tags"] = _json(game.get("tags"), [])
        game["screenshots"] = _json(game.get("screenshots"), [])
        game.pop("norm", None)
        return game

    # ---- account lists -----------------------------------------------------

    def set_user_list(self, kind: str, ids) -> None:
        with self.lock:
            self.conn.execute("DELETE FROM user_lists WHERE kind = ?", (kind,))
            self.conn.executemany("INSERT OR IGNORE INTO user_lists(kind, game_id) VALUES(?, ?)",
                                  [(kind, int(i)) for i in ids])
            self.conn.commit()

    def toggle_user_list(self, kind: str, game_id: int, on: bool) -> None:
        with self.lock:
            if on:
                self.conn.execute("INSERT OR IGNORE INTO user_lists(kind, game_id) VALUES(?, ?)", (kind, game_id))
            else:
                self.conn.execute("DELETE FROM user_lists WHERE kind = ? AND game_id = ?", (kind, game_id))
            self.conn.commit()

    def user_marks(self, ids=None) -> dict[int, set[str]]:
        with self.lock:
            rows = self.conn.execute("SELECT kind, game_id FROM user_lists").fetchall()
        marks: dict[int, set[str]] = {}
        wanted = set(ids) if ids is not None else None
        for row in rows:
            if wanted is None or row["game_id"] in wanted:
                marks.setdefault(row["game_id"], set()).add(row["kind"])
        return marks

    def clear_user_lists(self) -> None:
        with self.lock:
            self.conn.execute("DELETE FROM user_lists")
            self.conn.commit()

    # ---- owned catalog ---------------------------------------------------

    def add_owned(self, df_id: int | None, title: str, folder: str, exe: str | None) -> int:
        with self.lock:
            cur = self.conn.execute(
                "INSERT INTO owned(df_id, title, folder, exe, added_at) VALUES(?, ?, ?, ?, ?)",
                (df_id, title, folder, exe, datetime.now().isoformat(timespec="seconds")),
            )
            self.conn.commit()
            return cur.lastrowid

    def owned(self, owned_id: int) -> dict | None:
        with self.lock:
            row = self.conn.execute("SELECT * FROM owned WHERE id = ?", (owned_id,)).fetchone()
        return None if row is None else dict(row)

    def owned_by_df(self, df_id: int) -> list[dict]:
        with self.lock:
            rows = self.conn.execute("SELECT * FROM owned WHERE df_id = ? ORDER BY id", (df_id,)).fetchall()
        return [dict(row) for row in rows]

    def owned_by_folder(self, folder: str) -> dict | None:
        with self.lock:
            row = self.conn.execute("SELECT * FROM owned WHERE lower(folder) = lower(?)", (folder,)).fetchone()
        return None if row is None else dict(row)

    def list_owned(self) -> list[dict]:
        with self.lock:
            rows = self.conn.execute(
                f"SELECT o.*, d.name AS df_name, d.authors, d.rating, d.difficulty, d.date_created, {RELEASE} AS release, "
                "d.df_thumb, d.df_tags, f.screenshots AS fa_screenshots, f.file_size AS size, f.tags AS tags "
                "FROM owned o LEFT JOIN df_games d ON d.id = o.df_id LEFT JOIN fa_games f ON f.id = d.fa_id"
            ).fetchall()
        result = []
        for row in rows:
            item = dict(row)
            item["authors"] = _json(item.get("authors"), [])
            item["fa_screenshots"] = _json(item.get("fa_screenshots"), [])
            item["tags"] = list(dict.fromkeys(_json(item.get("tags"), []) + [t[0] for t in _json(item.pop("df_tags"), [])]))
            result.append(item)
        return result

    def owned_wiki(self) -> list[dict]:
        """Catalog games with their I Wanna Wiki entry (through Fangame Archive, which links both)."""
        with self.lock:
            rows = self.conn.execute(
                "SELECT o.id, o.added_at, o.folder, o.exe, MIN(f.wiki_id) AS wiki_id FROM owned o "
                "JOIN fa_games f ON f.df_id = o.df_id WHERE o.df_id IS NOT NULL AND f.wiki_id IS NOT NULL "
                "GROUP BY o.id").fetchall()
        return [dict(row) for row in rows]

    def owned_df_ids(self) -> set[int]:
        with self.lock:
            rows = self.conn.execute("SELECT DISTINCT df_id FROM owned WHERE df_id IS NOT NULL").fetchall()
        return {row["df_id"] for row in rows}

    def update_owned(self, owned_id: int, **fields) -> None:
        allowed = {k: v for k, v in fields.items()
                   if k in ("df_id", "title", "folder", "exe", "group_id", "patched", "last_played", "thumb",
                            "deaths", "game_time", "deaths_total", "deaths_max", "death_ends", "save_mode")}
        if not allowed:
            return
        sets = ", ".join(f"{key} = ?" for key in allowed)
        with self.lock:
            self.conn.execute(f"UPDATE owned SET {sets} WHERE id = ?", [*allowed.values(), owned_id])
            self.conn.commit()

    def record_launch(self, owned_id: int) -> None:
        with self.lock:
            self.conn.execute("UPDATE owned SET launches = launches + 1, last_played = ? WHERE id = ?",
                              (datetime.now().isoformat(timespec="seconds"), owned_id))
            self.conn.commit()

    def add_play_time(self, owned_id: int, seconds: int) -> None:
        with self.lock:
            self.conn.execute("UPDATE owned SET play_seconds = play_seconds + ? WHERE id = ?",
                              (max(0, int(seconds)), owned_id))
            self.conn.commit()

    def add_play(self, item: dict, started_at: str, seconds: int, deaths: int) -> None:
        with self.lock:
            self.conn.execute("INSERT INTO plays(owned_id, df_id, title, started_at, seconds, deaths) VALUES(?, ?, ?, ?, ?, ?)",
                              (item["id"], item.get("df_id"), item["title"], started_at, max(0, int(seconds)), max(0, int(deaths))))
            self.conn.commit()

    def plays(self) -> list[dict]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT p.*, d.name AS df_name FROM plays p LEFT JOIN df_games d ON d.id = p.df_id ORDER BY p.started_at").fetchall()
        return [dict(row) for row in rows]

    def cleared_ids(self) -> set[int]:
        with self.lock:
            return {r["game_id"] for r in self.conn.execute("SELECT game_id FROM user_lists WHERE kind = 'clear'")}

    def recent_games(self, days: int) -> list[dict]:
        """Games added to DF in the last days, with authors and tags."""
        since = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
        with self.lock:
            rows = self.conn.execute(
                "SELECT d.id, d.name, d.authors, d.df_tags, f.tags AS fa_tags FROM df_games d "
                "LEFT JOIN fa_games f ON f.id = d.fa_id WHERE d.date_created >= ? ORDER BY d.id DESC", (since,)).fetchall()
        return [_game_row(row) for row in rows]

    def reset_play_record(self, owned_id: int) -> None:
        """Start counting launches and play time again (the last-played date stays)."""
        with self.lock:
            self.conn.execute("DELETE FROM plays WHERE owned_id = ?", (owned_id,))
            self.conn.execute("UPDATE owned SET launches = 0, play_seconds = 0 WHERE id = ?", (owned_id,))
            self.conn.commit()

    def remove_owned(self, owned_id: int) -> None:
        with self.lock:
            self.conn.execute("DELETE FROM owned WHERE id = ?", (owned_id,))
            self.conn.commit()

    # ---- clear records and notes ---------------------------------------------

    RECORD_FIELDS = ("cleared_at", "deaths", "time", "video", "shot", "memo")

    @staticmethod
    def record_key(item: dict) -> str:
        return f"df:{item['df_id']}" if item.get("df_id") else f"own:{item['id']}"

    def records(self) -> dict[str, dict]:
        with self.lock:
            rows = self.conn.execute("SELECT * FROM records").fetchall()
        return {row["key"]: {k: row[k] for k in self.RECORD_FIELDS} for row in rows}

    def record(self, key: str) -> dict:
        with self.lock:
            row = self.conn.execute("SELECT * FROM records WHERE key = ?", (key,)).fetchone()
        return {k: row[k] for k in self.RECORD_FIELDS} if row else \
            {"cleared_at": "", "deaths": None, "time": "", "video": "", "shot": "", "memo": ""}

    def save_record(self, key: str, **changes) -> dict:
        with self.lock:
            merged = {**self.record(key), **{k: v for k, v in changes.items() if k in self.RECORD_FIELDS}}
            if any(v not in ("", None) for v in merged.values()):
                self.conn.execute(
                    "INSERT OR REPLACE INTO records(key, cleared_at, deaths, time, video, shot, memo) "
                    "VALUES(?, ?, ?, ?, ?, ?, ?)", (key, *(merged[k] for k in self.RECORD_FIELDS)))
            else:
                self.conn.execute("DELETE FROM records WHERE key = ?", (key,))
            self.conn.commit()
        return merged

    def move_record(self, old: str, new: str) -> None:
        """The game was linked to another DF entry: its record follows, unless that one has its own."""
        with self.lock:
            if old != new and not self.conn.execute("SELECT 1 FROM records WHERE key = ?", (new,)).fetchone():
                if old.startswith("df:") and self.conn.execute(
                        "SELECT 1 FROM owned WHERE df_id = ?", (int(old[3:]),)).fetchone():
                    return  # another copy of that game still uses it
                self.conn.execute("UPDATE records SET key = ? WHERE key = ?", (new, old))
                self.conn.commit()

    # ---- authors ---------------------------------------------------------------

    def games_by_authors(self, names, limit: int | None = None) -> list[dict]:
        """Every DF game credited to one of the names (whole names, any case), newest first."""
        wanted = {n.strip().casefold() for n in names if n and n.strip()}
        if not wanted:
            return []
        with self.lock:
            # json_each compares whole names; casefold is done here because SQLite's lower() is ASCII only
            ids = [row["id"] for row in self.conn.execute(
                "SELECT d.id, a.value AS name FROM df_games d, json_each(d.authors) a")
                if str(row["name"]).strip().casefold() in wanted]
            ids = list(dict.fromkeys(ids))
            rows = []
            for start in range(0, len(ids), 500):
                part = ids[start:start + 500]
                rows += self.conn.execute(
                    f"{self._GAME_SELECT} WHERE d.id IN ({','.join('?' * len(part))})", part).fetchall()
        games = sorted((_game_row(row) for row in rows), key=lambda g: (g.get("release") or "", g["id"]), reverse=True)
        return games[:limit] if limit else games

    def author_names(self, query: str, limit: int = 8) -> list[dict]:
        query = (query or "").strip().casefold()
        if not query:
            return []
        with self.lock:
            rows = self.conn.execute("SELECT a.value AS name, COUNT(*) AS n FROM df_games d, json_each(d.authors) a "
                                     "GROUP BY a.value").fetchall()
        hits = [{"name": r["name"], "count": r["n"]} for r in rows if query in str(r["name"]).casefold()]
        hits.sort(key=lambda h: (h["name"].casefold() != query, not h["name"].casefold().startswith(query), -h["count"]))
        return hits[:limit]

    # ---- backup --------------------------------------------------------------------

    # What the person made. The caches can be downloaded again and the login must stay out.
    BACKUP_META = ("settings", "review_drafts", "df_liked", "wiki_ack", "wiki_updates", "author_aliases", "follows")

    def export_catalog(self) -> dict:
        with self.lock:
            out = {table: [dict(row) for row in self.conn.execute(f"SELECT * FROM {table}")]
                   for table in ("owned", "groups", "records", "plays")}
            out["meta"] = {key: self.get_meta(key) for key in self.BACKUP_META if self.get_meta(key) is not None}
        return out

    def import_catalog(self, data: dict) -> None:
        """Replace the catalog with an exported one, all or nothing."""
        with self.lock:
            try:
                for table in ("owned", "groups", "records", "plays"):
                    if table == "plays" and table not in data:
                        continue  # a backup from before v0.6: keep the diary there is
                    columns = {row["name"] for row in self.conn.execute(f"PRAGMA table_info({table})")}
                    self.conn.execute(f"DELETE FROM {table}")
                    for row in data.get(table) or []:
                        row = {k: v for k, v in row.items() if k in columns}
                        self.conn.execute(
                            f"INSERT INTO {table}({', '.join(row)}) VALUES({', '.join('?' * len(row))})", list(row.values()))
                for key in self.BACKUP_META:
                    if key in (data.get("meta") or {}):
                        self.conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES(?, ?)",
                                          (key, json.dumps(data["meta"][key], ensure_ascii=False)))
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise

    # ---- groups (folders shown only inside the app) --------------------------

    def groups(self) -> list[dict]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT g.*, (SELECT COUNT(*) FROM owned o WHERE o.group_id = g.id) AS count "
                "FROM groups g ORDER BY sort, id").fetchall()
        return [dict(row) for row in rows]

    def add_group(self, name: str, color: str) -> int:
        with self.lock:
            sort = self.conn.execute("SELECT COALESCE(MAX(sort), 0) + 1 FROM groups").fetchone()[0]
            cur = self.conn.execute("INSERT INTO groups(name, color, sort) VALUES(?, ?, ?)", (name, color, sort))
            self.conn.commit()
            return cur.lastrowid

    def update_group(self, group_id: int, name: str | None = None, color: str | None = None) -> None:
        with self.lock:
            if name is not None:
                self.conn.execute("UPDATE groups SET name = ? WHERE id = ?", (name, group_id))
            if color is not None:
                self.conn.execute("UPDATE groups SET color = ? WHERE id = ?", (color, group_id))
            self.conn.commit()

    def delete_group(self, group_id: int) -> None:
        with self.lock:
            self.conn.execute("UPDATE owned SET group_id = NULL WHERE group_id = ?", (group_id,))
            self.conn.execute("DELETE FROM groups WHERE id = ?", (group_id,))
            self.conn.commit()

    def move_group(self, group_id: int, offset: int) -> None:
        groups = self.groups()
        ids = [g["id"] for g in groups]
        if group_id not in ids:
            return
        i = ids.index(group_id)
        j = max(0, min(len(ids) - 1, i + offset))
        ids.insert(j, ids.pop(i))
        with self.lock:
            self.conn.executemany("UPDATE groups SET sort = ? WHERE id = ?", [(n, gid) for n, gid in enumerate(ids)])
            self.conn.commit()
