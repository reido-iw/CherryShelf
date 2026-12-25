"""The bridge the page calls through window.pywebview.api.

Every public method returns plain JSON data. Long work runs on a thread and
reports back through window.csEvent(...) in the page.
"""

import base64
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import traceback
import webbrowser
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote_plus
from urllib.request import Request, urlopen

import webview

from . import app_update
from . import APP_NAME, APP_VERSION, USER_AGENT, backup, corrections, df_api, downloader, fa_api, feed, library, maintain, obs, saves, screenshots, stats, wiki_api, winutil
from .db import Database
from .matcher import variants, Matcher, judge
from .paths import app_dir, data_dir, default_catalog_dir

FEED_CHECK_EVERY = timedelta(hours=20)   # the shared game list is made once a day
DIRECT_AFTER = timedelta(days=3)         # without it for this long, DF's new games are read from DF (maintainer only)
MARK_AGAIN = 10.0  # seconds before the same mark is sent to Delicious Fruit again
LIKES_AGAIN, LIKES_WITHIN = 2, 30.0  # changes of one like, per seconds
DIRECT_FILE = "direct-df.txt"            # in the data folder of the maintainer only, see _direct_allowed
NEWS_DAYS = 60                           # games added to DF this recently can be "new"
REVIEW_PAGE = 20
WIKI_CHECK_EVERY = timedelta(hours=1)    # I Wanna Wiki's recent updates, read from GitHub (made there every 3 hours)
WIKI_DIRECT_EVERY = timedelta(hours=3)   # the same from the wiki itself, only the maintainer's copy while GitHub has none
_JWT = re.compile(r"eyJ[\w-]{8,}\.eyJ[\w-]{8,}\.[\w-]{8,}")

# Runs in DF's own game page: opens "Write a Review" and puts the draft into its form. The form
# is React, so each value goes in through the element's own setter and an input event. Nothing is
# submitted: the captcha and the submit button are left to the person.
_FILL_REVIEW = r"""
(() => {
  const draft = __DRAFT__;
  const set = (el, value) => {
    const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value").set.call(el, String(value));
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
  };
  let tries = 0;
  const step = () => {
    tries += 1;
    const form = document.getElementById("rating");
    if (!form) {
      const toggle = document.getElementById("myreviewtoggle");
      if (toggle && tries % 5 === 1) toggle.click();
      if (tries < 60) setTimeout(step, 250);
      return;
    }
    set(form, draft.rating == null ? -0.1 : draft.rating);
    const diff = document.getElementById("difficulty");
    if (diff) set(diff, draft.difficulty == null ? -1 : draft.difficulty);
    const comment = document.getElementById("mycomment");
    if (comment) set(comment, draft.comment || "");
    const tags = document.getElementById("tags");
    if (tags) set(tags, draft.tags || "");
    form.scrollIntoView({ behavior: "smooth", block: "center" });
  };
  step();
})();
"""


_NATIVE_TEXT = {
    "ja": {},
    "en": {"プログラム": "Programs", "すべてのファイル": "All files", "画像": "Images", "PNG 画像": "PNG image",
           "Delicious Fruit にログイン": "Log in to Delicious Fruit", "新しいフォルダ": "New folder", "圧縮ファイル": "Archives",
           "Cherry Shelfのバックアップ": "Cherry Shelf backup"},
}


def _local_to_utc(stamp: str | None) -> datetime | None:
    """A local time this app stored ("2026-12-21T09:54:45") as an aware UTC datetime."""
    if not stamp:
        return None
    try:
        return datetime.fromisoformat(stamp).astimezone(timezone.utc)
    except ValueError:
        return None


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _older_than(stamp: str | None, age: timedelta) -> bool:
    if not stamp:
        return True
    try:
        return datetime.now() - datetime.fromisoformat(stamp) > age
    except ValueError:
        return True


class DeathCounter:
    """Follows one play session: reads the game's title bar and keeps the total of deaths.

    Windows gives the title as text, so this works in full screen and has nothing to do with
    screenshots. Games that show no deaths there are read from their DeathTime file instead."""

    def __init__(self, db: Database, owned_id: int, game_dir: Path):
        self.db, self.owned_id, self.dir = db, owned_id, game_dir
        row = db.owned(owned_id) or {}
        known = row.get("deaths") or 0
        self.state = {"total": row["deaths_total"] if row.get("deaths_total") is not None else known,
                      "max": row.get("deaths_max") or known, "ends": json.loads(row.get("death_ends") or "[]"),
                      "last": None}
        if known and known not in self.state["ends"]:
            self.state["ends"].append(known)
        self.fresh = row.get("deaths_total") is None and row.get("deaths") is None
        self.slots = library.death_slots(game_dir)
        self.from_title = False
        self.stats: tuple = (None, "")
        # deaths of this session = total at the end - begin. A game seen for the first time may load
        # an old save: its deaths are not from today
        self.begin = None if self.fresh else self.state["total"]
        self.at = self.file_at = time.monotonic()

    def look(self, titles: list[str]) -> None:
        now = time.monotonic()
        stats = next((s for s in map(library.title_stats, titles) if s[0] is not None or s[1]), None)
        if stats and stats[0] is not None:
            self.from_title = True
            if stats[0] != self.state["last"]:
                self.state = library.count_deaths(self.state, stats[0], now - self.at)
                if self.begin is None and stats[0]:
                    self.begin = self.state["total"] - (1 if stats[0] == 1 else 0)
        self.at = now
        if stats and stats != self.stats:
            self.stats = stats
            self._save(deaths=stats[0], game_time=stats[1])
        if not self.from_title and now - self.file_at >= 5:
            self.file_at = now
            self._look_file()

    def _look_file(self) -> None:
        slots, before = library.death_slots(self.dir), self.slots
        if slots is None or (slots == before and not self.fresh):
            return
        if self.fresh or before is None or len(before) != len(slots):
            if not any(slots):
                self.slots = slots
                return
            grown = sum(slots) if self.fresh else 0
            if self.begin is None:
                self.begin = self.state["total"] + sum(before or ())
        else:
            grown = sum(max(0, new - old) for new, old in zip(slots, before))
        changed = [new for new, old in zip(slots, before or [0] * len(slots)) if new != old] or [max(slots)]
        self.slots, self.fresh = slots, False
        self.state["total"] += grown
        self.state["max"] = max(self.state["max"], *slots)
        self._save(deaths=changed[0])

    def _save(self, deaths=None, game_time="") -> None:
        # "Deaths: 0" is the title screen before a save is loaded
        changes = {k: v for k, v in (("deaths", deaths), ("game_time", game_time)) if v}
        if self.state["total"] or changes.get("deaths"):
            changes.update(deaths_total=self.state["total"], deaths_max=self.state["max"],
                           death_ends=json.dumps(self.state["ends"]))
        if changes:
            self.db.update_owned(self.owned_id, **changes)

    def finish(self) -> None:
        if not self.from_title:
            self._look_file()  # deaths written while the game closed
        self.state = library.leave_deaths(self.state)
        self._save()

    def session_deaths(self) -> int:
        return max(0, self.state["total"] - self.begin) if self.begin is not None else 0


class Api:
    def __init__(self):
        self._db = Database(data_dir() / "cherryshelf.sqlite3")
        self._window = None
        self._hwnd = None
        self._login_window = None
        self._matchers: dict[str, Matcher] = {}
        self._matcher_lock = threading.Lock()
        self._sync_lock = threading.Lock()
        self._register_lock = threading.Lock()
        self._download_lock = threading.Lock()
        self._download_cancel = threading.Event()
        self._wiki_lock = threading.Lock()
        self._updates: dict[str, dict] = {}  # new versions unpacked and waiting for the person's OK
        self._detail_cache: dict[int, dict] = {}
        self._review_cache: dict[int, list] = {}
        self._thumb_fill = False
        self._playing: set[int] = set()  # owned ids of games that run now
        self._live: list[tuple[dict, DeathCounter]] = []  # the same games with their counters, newest last
        self._overlay = obs.Overlay(self._overlay_data)
        self._overlay_sample = 0.0
        self._marks_lock = threading.Lock()
        self._marks_wake = threading.Event()
        self._marks_thread: threading.Thread | None = None
        self._marks_sent: dict[tuple, float] = {}  # (kind, game id) -> when DF was last asked
        self._held_timer: threading.Timer | None = None
        self._likes_sent: dict[int, list[float]] = {}
        self._marks_done: dict[tuple, tuple] = {}  # (kind, game id) -> (on, when), set or sent in this run
        self._hotkey = screenshots.HotkeyListener(self._on_hotkey)
        if not self._db.settings()["catalog_root"]:
            self._db.save_settings({"catalog_root": str(default_catalog_dir())})

    # ---- plumbing ----------------------------------------------------------

    def _attach(self, window) -> None:
        self._window = window
        self._hotkey.start(self._db.settings()["shot_hotkey"])
        self._overlay.set(self._db.settings()["obs"]["on"])

    def _emit(self, event: dict) -> None:
        if self._window is not None:
            try:
                self._window.evaluate_js(f"window.csEvent && window.csEvent({json.dumps(event, ensure_ascii=False)})")
            except Exception:  # the window may be closing
                pass

    # ---- language (the page translates itself; these are the few texts Windows shows) -----

    def set_lang(self, lang: str) -> None:
        self._db.set_meta("lang", lang if lang in _NATIVE_TEXT else "ja")

    def _tr(self, ja: str) -> str:
        lang = self._db.get_meta("lang") or "ja"
        return (_NATIVE_TEXT.get(lang) or {}).get(ja, ja)

    def _run(self, name: str, work) -> None:
        def runner():
            try:
                work()
            except Exception as exc:
                traceback.print_exc()
                self._emit({"type": "error", "job": name, "message": str(exc)})
        threading.Thread(target=runner, name=name, daemon=True).start()

    def _matcher(self, kind: str) -> Matcher:
        with self._matcher_lock:
            if kind not in self._matchers:
                rows = self._db.df_games_for_matching() if kind == "df" else self._db.fa_for_matching()
                self._matchers[kind] = Matcher(rows)
            return self._matchers[kind]

    def _reset_matchers(self) -> None:
        with self._matcher_lock:
            self._matchers.clear()

    def _catalog_root(self) -> Path:
        return Path(self._db.settings()["catalog_root"])

    def _staging(self) -> Path:
        return self._catalog_root() / ".cherryshelf-tmp"

    # ---- window (the title bar is drawn by the page) -------------------------

    def _form(self):
        return self._window.native if self._window is not None else None

    def win_minimize(self) -> None:
        self._window.minimize()

    def win_toggle_maximize(self) -> bool:
        maximized = self.win_is_maximized()
        if maximized:
            self._window.restore()
        else:
            winutil.maximize(self._form())
        return not maximized

    def win_is_maximized(self) -> bool:
        form = self._form()
        return bool(form is not None and str(form.WindowState) == "Maximized")

    def win_tell_state(self) -> None:
        self._emit({"type": "window", "maximized": self.win_is_maximized()})

    def win_drag_restore(self, x: int, y: int, grab: int) -> dict:
        """The title bar of the maximized window is being dragged: back to the normal size, with the
        pointer (physical pixels, grab: its distance from the top) over the same part of the title bar."""
        full = self.win_rect()
        size = winutil.get_placement(self._hwnd)
        self._window.restore()
        part = min(max((int(x) - full["x"]) / max(full["w"], 1), 0), 1)
        winutil.set_window_rect(self._hwnd, int(x) - round(part * size["w"]), int(y) - int(grab), size["w"], size["h"])
        return self.win_rect()

    def win_close(self) -> None:
        from .main import save_placement

        save_placement(self._window)
        self._window.destroy()

    def win_rect(self) -> dict:
        if self._hwnd is None:
            self._hwnd = winutil.hwnd_of(self._form())
        return winutil.window_rect(self._hwnd)

    def win_set_rect(self, x: int, y: int, w: int, h: int) -> None:
        if self._hwnd is None:
            self._hwnd = winutil.hwnd_of(self._form())
        winutil.set_window_rect(self._hwnd, x, y, max(960, int(w)), max(620, int(h)))

    # ---- app state & settings ---------------------------------------------------

    def get_state(self) -> dict:
        auth = self._db.get_meta("df_auth") or {}
        return {
            "app": APP_NAME,
            "version": APP_VERSION,
            "settings": self._db.settings(),
            "df_count": self._db.df_count(),
            "fa_count": self._db.fa_count(),
            "df_synced_at": self._db.get_meta("df_synced_at"),
            "fa_synced_at": self._db.get_meta("fa_synced_at"),
            "wiki_checked_at": self._db.get_meta("wiki_at") or self._db.get_meta("wiki_checked_at"),
            "direct": self._direct_allowed(),
            "update": self._app_update(),
            "news": sum(1 for e in self._db.get_meta("news") or [] if e["unread"])
            + sum(1 for u in self._game_updates() if u["unread"]),
            "owned_count": len(self._db.list_owned()),
            "pending_marks": sum(not p.get("held") for p in self._pending_marks(auth.get("id"))) if auth.get("token") else 0,
            "account": {"name": auth.get("name"), "id": auth.get("id")} if auth.get("token") else None,
            "hotkey": {"key": self._hotkey.key, "ok": self._hotkey.ok, "error": self._hotkey.error,
                       "choices": screenshots.HOTKEY_CHOICES},
            "shots_dir": str(self._shots_root()),
        }

    def save_settings(self, changes: dict) -> dict:
        before = self._db.settings()["shot_hotkey"]
        saved = self._db.save_settings(changes or {})
        if saved["shot_hotkey"] != before or not self._hotkey.ok:
            self._hotkey.start(saved["shot_hotkey"])
        self._overlay.set(saved["obs"]["on"])
        return saved

    def choose_folders(self, multiple: bool = True) -> list[str]:
        if self._window is None:
            return []
        result = self._window.create_file_dialog(webview.FileDialog.FOLDER, allow_multiple=bool(multiple))
        return list(result or [])

    def choose_program(self) -> str | None:
        if self._window is None:
            return None
        result = self._window.create_file_dialog(
            webview.FileDialog.OPEN, file_types=(
                self._tr("プログラム・スクリプト") + " (*.exe;*.ahk;*.lnk;*.bat;*.cmd)",
                "AutoHotkey (*.ahk)", self._tr("すべてのファイル") + " (*.*)"))
        return result[0] if result else None

    def set_ui_bg(self, color: str) -> None:
        """Colour of the window before the page has loaded (main.py reads it at start)."""
        if isinstance(color, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            (data_dir() / "ui.json").write_text(json.dumps({"bg": color}), encoding="utf-8")

    # ---- wallpaper ---------------------------------------------------------

    def _wallpapers(self) -> Path:
        return data_dir() / "wallpapers"

    def choose_wallpaper(self) -> str | None:
        """Pick an image; a screen-sized JPEG copy goes to data/wallpapers. Returns its file name."""
        if self._window is None:
            return None
        result = self._window.create_file_dialog(
            webview.FileDialog.OPEN, file_types=(self._tr("画像") + " (*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.gif)", self._tr("すべてのファイル") + " (*.*)"))
        if not result:
            return None
        return self.add_wallpaper(result[0])

    def add_wallpaper(self, path: str) -> str:
        import hashlib
        from PIL import Image, ImageOps

        source = Path(path)
        with Image.open(source) as image:
            image = ImageOps.exif_transpose(image).convert("RGB")
            image.thumbnail((2560, 1600), Image.LANCZOS)
            folder = self._wallpapers()
            folder.mkdir(parents=True, exist_ok=True)
            name = hashlib.sha1(source.read_bytes()).hexdigest()[:16] + ".jpg"
            image.save(folder / name, "JPEG", quality=86, optimize=True)
        return name

    def wallpaper_uri(self, name: str) -> str | None:
        import base64

        path = self._wallpapers() / Path(str(name)).name
        if not path.is_file():
            return None
        return "data:image/jpeg;base64," + base64.b64encode(path.read_bytes()).decode("ascii")

    def open_url(self, url: str) -> None:
        if isinstance(url, str) and url.startswith(("https://", "http://")):
            with library.clean_dll_path():
                webbrowser.open(url)

    def youtube_search(self, title: str) -> None:
        with library.clean_dll_path():
            webbrowser.open("https://www.youtube.com/results?search_query=" + quote_plus(f'"{title}"'))

    # ---- clipboard & images ------------------------------------------------------

    def copy_text(self, text: str) -> None:
        winutil.copy_text(str(text or ""))

    def _image_bytes(self, url: str) -> bytes:
        if not isinstance(url, str) or not url.startswith("https://"):
            raise ValueError("画像の URL が正しくありません")
        with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=30) as response:
            return response.read(20 * 1024 * 1024)

    def copy_image(self, url: str) -> None:
        winutil.copy_image(self._image_bytes(url))

    def save_image(self, url: str, name: str) -> str | None:
        data = winutil.to_png(self._image_bytes(url))
        result = self._window.create_file_dialog(
            webview.FileDialog.SAVE, save_filename=library.safe_folder_name(name or "screenshot") + ".png",
            file_types=(self._tr("PNG 画像") + " (*.png)",))
        if not result:
            return None
        path = Path(result if isinstance(result, str) else result[0])
        if path.suffix.lower() != ".png":
            path = path.with_suffix(".png")
        path.write_bytes(data)
        return str(path)

    # ---- syncing the DF and FA caches -------------------------------------------

    def sync(self, direct: bool = False, auto: bool = False) -> bool:
        """Bring the game lists up to date from the shared list (feed.py), which one machine makes
        once a day. Nobody's copy reads the lists from Delicious Fruit itself, except the maintainer's
        (_direct_allowed): its new games, when wanted now (direct) or without the shared list for days.

        auto=True is the check on start, at most once a day."""
        self._watch_marks(first=0)  # what was marked offline last time
        if self._sync_lock.locked():
            return False
        empty = self._db.df_count() == 0 or self._db.fa_count() == 0
        new_seed = not empty and feed.seed_key() != self._db.get_meta("seed_key")
        if auto and not empty and not new_seed and not _older_than(self._db.get_meta("feed_checked_at"), FEED_CHECK_EVERY):
            if self._db.get_meta("df_auth") and self._db.get_meta("my_reviews") is None:  # own ratings never read
                self._run("account", lambda: self._refresh_account(quiet=True))
            return False

        def work():
            with self._sync_lock:
                try:
                    changed = 0
                    lists = feed.seed() if empty or new_seed else None
                    if lists and (empty or self._newer_list(lists["made_at"])):
                        self._emit({"type": "sync", "state": "start", "what": "feed"})
                        changed += self._apply_feed(lists)
                        self._emit({"type": "sync", "state": "done", "count": self._db.df_count(),
                                    "fa_count": self._db.fa_count(), "auto": True, "changed": changed})
                    self._db.set_meta("seed_key", feed.seed_key())
                    if direct and self._direct_allowed():
                        changed += self._read_new_games()
                    else:
                        try:
                            changed += self._read_feed()
                        except feed.FeedError:
                            traceback.print_exc()
                            if self._db.df_count() == 0 or not auto:
                                raise
                            if self._direct_allowed() and _older_than(self._db.get_meta("df_synced_at"), DIRECT_AFTER):
                                changed += self._read_new_games()
                        self._db.set_meta("feed_checked_at", _now())
                    if not empty:
                        self._find_news()
                    self._emit({"type": "sync", "state": "done", "count": self._db.df_count(),
                                "fa_count": self._db.fa_count(), "auto": auto, "changed": changed})
                except Exception:
                    self._emit({"type": "sync", "state": "failed"})
                    raise
            if self._db.get_meta("df_auth"):
                self._refresh_account(quiet=True)

        self._run("sync", work)
        return True

    def _newer_list(self, made_at: str) -> bool:
        return made_at > (self._db.get_meta("feed_at") or "") and \
            feed.to_local(made_at) > (self._db.get_meta("df_synced_at") or "")

    @staticmethod
    def _direct_allowed() -> bool:
        """Reading lists from Delicious Fruit is not for the copies people download: many of them doing it
        would load the site. The file is never part of a release (tools/make_release.py)."""
        return (data_dir() / DIRECT_FILE).is_file()

    # ---- new games of followed authors and tags ---------------------------------------

    def _follows(self) -> dict:
        saved = self._db.get_meta("follows") or {}
        return {"authors": list(saved.get("authors") or []), "tags": list(saved.get("tags") or [])}

    def _news_matches(self, authors: list[str], tags: list[str]) -> dict[int, str]:
        """{game id: the followed name it matches} among the games added to DF lately."""
        people = {}
        for name in authors:  # an author's other names count too
            for alias in self._aliases_of([name]):
                people.setdefault(alias.strip().casefold(), name)
        wanted = {t.strip().casefold(): t for t in tags}
        found = {}
        for game in self._db.recent_games(NEWS_DAYS) if people or wanted else []:
            why = next((people[a.strip().casefold()] for a in game["authors"] if a.strip().casefold() in people), None)
            have = [str(t) for t in game.get("fa_tags") or []] + [str(t[0]) for t in game.get("df_tags") or []]
            why = why or next((wanted[t.strip().casefold()] for t in have if t.strip().casefold() in wanted), None)
            if why:
                found[game["id"]] = why
        return found

    def _find_news(self) -> None:
        follows = self._follows()
        matches = self._news_matches(follows["authors"], follows["tags"])
        seen = set(self._db.get_meta("news_seen") or [])
        fresh = [(i, why) for i, why in matches.items() if i not in seen]
        self._db.set_meta("news_seen", sorted(set(matches) | seen)[-2000:])
        if fresh:
            news = [{"id": i, "why": why, "at": _now(), "unread": True} for i, why in fresh]
            self._db.set_meta("news", (news + (self._db.get_meta("news") or []))[:100])
            self._emit({"type": "news", "count": len(fresh)})

    def set_follow(self, kind: str, name: str, on: bool) -> dict:
        kind, name = ("tags" if kind == "tag" else "authors"), str(name or "").strip()
        if not name:
            raise ValueError("名前を入れてください")
        follows = self._follows()
        follows[kind] = [n for n in follows[kind] if n.casefold() != name.casefold()] + ([name] if on else [])
        if on:  # what is there already is not news
            known = self._news_matches([name] if kind == "authors" else [], [name] if kind == "tags" else [])
            self._db.set_meta("news_seen", sorted(set(self._db.get_meta("news_seen") or []) | set(known)))
        self._db.set_meta("follows", follows)
        return follows

    def news(self) -> dict:
        items = []
        for entry in self._db.get_meta("news") or []:
            game = self._db.df_game(entry["id"])
            if game:
                items.append({**self._decorate([game])[0], **{k: entry[k] for k in ("why", "at", "unread")}})
        return {"items": items, "games": self._game_updates(), "follows": self._follows(), "update": self._app_update()}

    def news_read(self) -> None:
        self._db.set_meta("news", [{**e, "unread": False} for e in self._db.get_meta("news") or []])
        updates = self._db.get_meta("wiki_updates") or {}
        self._db.set_meta("wiki_updates", {k: {**u, "read": True} for k, u in updates.items()})

    def _game_updates(self) -> list[dict]:
        """Catalog games with a newer version on I Wanna Wiki, latest first, for the bell."""
        updates = self._db.get_meta("wiki_updates") or {}
        if not updates:
            return []
        out = []
        for item in self._db.list_owned():
            update = updates.get(str(item["id"]))
            if update:
                own = self._owned_summary(item)
                out.append({"id": item["id"], "title": item.get("df_name") or item["title"], "thumb": own.get("thumb") or "",
                            "date": update["note_date"] or update["updated_at"], "at": update["updated_at"], "note": update["note"],
                            "unread": not update.get("read")})
        return sorted(out, key=lambda u: u["at"], reverse=True)

    # ---- new versions of Cherry Shelf --------------------------------------------------

    def _app_update(self) -> dict | None:
        found = self._db.get_meta("app_update")
        return found if found and app_update.newer(found["version"], APP_VERSION) else None

    def app_update_check(self, manual: bool = False) -> bool:
        """Ask GitHub for the latest release: once a day by itself, or when the person asks."""
        if not manual and not _older_than(self._db.get_meta("app_update_checked_at"), FEED_CHECK_EVERY):
            return False

        def work():
            try:
                latest = app_update.latest()
            except app_update.UpdateError as exc:
                if manual:
                    self._emit({"type": "app_update", "state": "failed", "message": str(exc)})
                return
            self._db.set_meta("app_update_checked_at", _now())
            told = (self._db.get_meta("app_update") or {}).get("version")
            self._db.set_meta("app_update", latest)
            update = self._app_update()
            if update and (manual or update["version"] != told):
                self._emit({"type": "app_update", "state": "found", "version": update["version"]})
            elif manual:
                self._emit({"type": "app_update", "state": "none"})
        self._run("app-update", work)
        return True

    def _read_feed(self) -> int:
        info = feed.fetch_info()
        if info["made_at"] <= (self._db.get_meta("feed_at") or ""):
            return 0
        self._emit({"type": "sync", "state": "start", "what": "feed"})
        return self._apply_feed(feed.fetch(info))

    def _apply_feed(self, lists: dict) -> int:
        changed = self._db.apply_feed(lists["df"], lists["fa"])
        if self._direct_allowed():  # corrections made here that the shared list does not have yet
            self._db.set_release_dates(corrections.read_dates(app_dir() / corrections.DATES))
            self._db.set_fa_links(corrections.read_links(app_dir() / corrections.LINKS))
        self._db.set_meta("feed_at", lists["made_at"])
        made = feed.to_local(lists["made_at"])
        self._db.set_meta("fa_synced_at", made)
        self._db.set_meta("df_synced_at", max(made, self._db.get_meta("df_synced_at") or ""))
        if changed:
            self._reset_matchers()
        return changed

    def _read_new_games(self) -> int:
        self._emit({"type": "sync", "state": "start", "what": "df"})
        before = self._db.df_count()
        df_api.sync_games(self._db, full=False)
        self._db.set_df_thumbs(df_api.fetch_screenshot_index())  # the list of games has no pictures
        self._db.set_meta("df_synced_at", _now())
        self._reset_matchers()
        return self._db.df_count() - before

    # ---- Delicious Fruit ---------------------------------------------------

    def _decorate(self, games: list[dict]) -> list[dict]:
        owned = self._db.owned_df_ids()
        marks = self._db.user_marks([g["id"] for g in games])
        for game in games:
            game["owned"] = game["id"] in owned
            game["marks"] = sorted(marks.get(game["id"], ()))
            shots = game.pop("fa_screenshots", None) or []
            game["thumb"] = shots[0] if shots else (game.get("df_thumb") or self._other_shot(game["id"]))
            fa_kind = fa_api.link_kind(game.get("fa_url") or "")
            df_kind = fa_api.link_kind(game.get("url") or "")
            game["link"] = "direct" if "direct" in (fa_kind, df_kind) else (fa_kind or df_kind)
            game.pop("fa_tags", None)
            game.pop("df_tags", None)
        return games

    def _other_shot(self, df_id: int | None) -> str:
        """The archive can hold a game more than once: the picture of another copy, as on the game's page."""
        return next((shot for entry in self._db.fa_for_df(df_id) for shot in entry["screenshots"]), "") if df_id else ""

    def df_search(self, filters: dict | None = None, sort: str = "date", direction: str = "desc",
                  page: int = 0) -> dict:
        games, total = self._db.search_df(filters or {}, sort, direction, int(page), 50)
        return {"games": self._decorate(games), "total": total, "page": int(page), "page_size": 50}

    def df_tags(self) -> list[str]:
        return self._db.all_tags()

    def df_random(self, filters: dict | None = None) -> int | None:
        return self._db.random_df_id(filters or {})

    def df_detail(self, game_id: int) -> dict:
        game_id = int(game_id)
        if game_id not in self._detail_cache:
            try:
                detail = df_api.fetch_detail(game_id)
            except df_api.DFError as exc:
                if not self._db.df_game(game_id):
                    raise
                return self._offline_detail(game_id, str(exc))
            if self._db.df_game(game_id):
                self._db.update_df_detail(detail)
            else:
                self._db.upsert_df_games([{**detail, "rating_count": len(detail["reviews"])}])
            detail["tags"].sort(key=lambda t: -t["count"])
            self._db.set_df_tags(game_id, detail["tags"])
            self._detail_cache[game_id] = detail
        detail = dict(self._detail_cache[game_id])
        if detail["screenshots"] or self._db.df_game(game_id).get("df_thumb") is None:
            self._db.set_df_thumb(game_id, detail["screenshots"][0]["url"] if detail["screenshots"] else "")
        return self._finish_detail(game_id, detail)

    def _offline_detail(self, game_id: int, problem: str) -> dict:
        """The game's page from what is already here, while Delicious Fruit does not answer."""
        game = self._db.df_game(game_id)
        tags = [{"name": name, "count": count} for name, count in game["df_tags"]] or \
            [{"name": name, "count": ""} for name in game["fa_tags"] if name not in ("x", "archive")]
        return self._finish_detail(game_id, {
            **{k: game[k] for k in ("id", "name", "authors", "url", "rating", "difficulty", "date_created")},
            "speedrun_url": "", "collab": False, "owner_comment": None, "tags": tags, "reviews": [],
            "screenshots": [{"url": game["df_thumb"], "by": "", "description": ""}] if game["df_thumb"] else [],
            "page_url": df_api.game_page_url(game_id), "problem": problem})

    def _finish_detail(self, game_id: int, detail: dict) -> dict:
        cached = self._db.df_game(game_id) or {}
        fa_entries = self._db.fa_for_df(game_id)
        fa_shots = [shot for entry in fa_entries for shot in entry["screenshots"]]
        detail["screenshots"] = ([{"url": url, "by": "Fangame Archive"} for url in dict.fromkeys(fa_shots)]
                                 or detail["screenshots"])
        detail["date_created"] = detail.get("date_created") or cached.get("date_created") or ""
        detail["release"] = cached.get("release") or ""
        detail["rating_count"] = max(int(cached.get("rating_count") or 0), len(detail["reviews"]))
        primary = fa_entries[0] if fa_entries else {}
        detail["size"] = primary.get("file_size") or 0
        detail["engine"] = primary.get("engine") or ""
        detail["fa_page"] = primary.get("page_url") or ""
        detail["url_kind"] = fa_api.link_kind(detail.get("url") or "")
        detail["direct_available"] = any(fa_api.link_kind(e["url"]) == "direct" for e in fa_entries) \
            or detail["url_kind"] == "direct"
        detail["link_page"] = not detail["direct_available"] and "external" in (
            detail["url_kind"], *(fa_api.link_kind(e["url"]) for e in fa_entries))
        detail["owned"] = [self._owned_summary(item) for item in self._db.owned_by_df(game_id)]
        if detail.get("owner_comment"):
            liked = set(self._db.get_meta("df_liked") or [])
            detail["owner_comment"] = {**detail["owner_comment"], "liked": detail["owner_comment"].get("id") in liked}
        detail["marks"] = sorted(self._db.user_marks([game_id]).get(game_id, ()))
        detail["logged_in"] = bool(self._db.get_meta("df_auth"))
        return detail

    def df_reviews(self, game_id: int, page: int = 0) -> dict:
        """Reviews most liked first, REVIEW_PAGE at a time (all pages are read once, then cached)."""
        game_id, page = int(game_id), max(0, int(page))
        if game_id not in self._review_cache:
            self._review_cache[game_id] = df_api.fetch_all_reviews(game_id)
        reviews = self._review_cache[game_id]
        liked = set(self._db.get_meta("df_liked") or [])
        part = [{**r, "liked": r["id"] in liked} for r in reviews[page * REVIEW_PAGE:(page + 1) * REVIEW_PAGE]]
        return {"reviews": part, "page": page, "total": len(reviews),
                "more": (page + 1) * REVIEW_PAGE < len(reviews)}

    def df_like(self, review_id: int, on: bool) -> int:
        """Like or unlike a review on DF; returns the new like count.

        DF does not say which reviews were liked before, so only likes made here are remembered.
        """
        review_id, on = int(review_id), bool(on)
        auth = self._token()
        lately = [t for t in self._likes_sent.get(review_id, []) if time.monotonic() - t < LIKES_WITHIN]
        if len(lately) >= LIKES_AGAIN:
            raise ValueError("同じいいねを何度も切り替えています。少し待ってからもう一度押してください")
        self._likes_sent[review_id] = [*lately, time.monotonic()]
        try:
            df_api.set_review_like(auth["token"], review_id, int(auth["id"]), on)
        except df_api.DFAuthError:
            self._db.set_meta("df_auth", None)
            raise
        liked = set(self._db.get_meta("df_liked") or [])
        (liked.add if on else liked.discard)(review_id)
        self._db.set_meta("df_liked", sorted(liked))
        count = 0
        for reviews in self._review_cache.values():
            for review in reviews:
                if review["id"] == review_id:
                    review["likes"] = max(0, review["likes"] + (1 if on else -1))
                    count = review["likes"]
        for detail in self._detail_cache.values():
            comment = detail.get("owner_comment")
            if comment and comment.get("id") == review_id:
                comment["likes"] = max(0, comment["likes"] + (1 if on else -1))
                count = comment["likes"]
        return count

    # ---- writing a review ---------------------------------------------------
    # DF only takes a review together with a Cloudflare Turnstile proof, which the person makes
    # on DF's own page. So the tool keeps the draft and fills DF's review form with it; the
    # captcha and the submit button stay with the person.

    def review_draft(self, game_id: int) -> dict:
        """The draft for a game, else the person's review already on DF, else an empty one."""
        game_id = int(game_id)
        drafts = self._db.get_meta("review_drafts") or {}
        if str(game_id) in drafts:
            return {**drafts[str(game_id)], "source": "draft"}
        auth = self._db.get_meta("df_auth") or {}
        if auth.get("id") is not None:
            try:
                if game_id not in self._review_cache:
                    self._review_cache[game_id] = df_api.fetch_all_reviews(game_id)
                mine = next((r for r in self._review_cache[game_id] if r.get("user_id") == auth["id"]), None)
            except df_api.DFError:
                mine = None
            if mine:
                own = self._db.get_meta("my_reviews") or {}
                own[str(game_id)] = [mine.get("rating"), mine.get("difficulty")]
                self._db.set_meta("my_reviews", own)
                return {"rating": mine.get("rating"), "difficulty": mine.get("difficulty"),
                        "comment": mine.get("comment") or "", "tags": " ".join(mine.get("tags") or []),
                        "source": "posted"}
        return {"rating": None, "difficulty": None, "comment": "", "tags": "", "source": "new"}

    def save_review_draft(self, game_id: int, draft: dict | None) -> None:
        drafts = self._db.get_meta("review_drafts") or {}
        if draft is None:
            drafts.pop(str(int(game_id)), None)
        else:
            drafts[str(int(game_id))] = {
                "rating": None if draft.get("rating") in (None, "") else round(float(draft["rating"]), 1),
                "difficulty": None if draft.get("difficulty") in (None, "") else int(draft["difficulty"]),
                "comment": str(draft.get("comment") or "")[:50000],
                "tags": str(draft.get("tags") or "")[:400],
            }
        self._db.set_meta("review_drafts", drafts)

    def review_on_df(self, game_id: int, draft: dict) -> None:
        """Save the draft, then open DF's page with the review form filled in."""
        self.save_review_draft(game_id, draft)
        self._df_window(int(game_id), (self._db.get_meta("review_drafts") or {}).get(str(int(game_id))))

    def _df_window(self, game_id: int, draft: dict | None) -> None:
        # DF keeps its login only in a cookie that ends with the window ("session"), so a new
        # window starts signed out. The tool's own login is handed to the page once.
        token = (self._db.get_meta("df_auth") or {}).get("token") or ""
        window = webview.create_window("Delicious Fruit", df_api.game_page_url(game_id), width=1100, height=860)
        state = {"signed": not token}

        def loaded():
            try:
                if not state["signed"]:
                    state["signed"] = True
                    if not window.evaluate_js("/(^|;\\s*)session=/.test(document.cookie)"):
                        window.evaluate_js(
                            f"document.cookie = 'session=' + {json.dumps(token)} + '; path=/; secure; samesite=lax';"
                            " location.reload();")
                        return  # the reload brings this handler back, signed in
                if draft and not state.get("filled"):
                    state["filled"] = True
                    window.evaluate_js(_FILL_REVIEW.replace("__DRAFT__", json.dumps(draft, ensure_ascii=False)))
            except Exception:
                traceback.print_exc()

        window.events.loaded += loaded

    # ---- DF account --------------------------------------------------------

    def df_login(self) -> None:
        if self._login_window is not None:
            return
        window = webview.create_window(self._tr("Delicious Fruit にログイン"), f"{df_api.SITE}/login", width=960, height=780)
        self._login_window = window
        window.events.closed += lambda: setattr(self, "_login_window", None)

        def watch():
            for _ in range(60 * 15):  # give up after 15 minutes
                time.sleep(1)
                if self._login_window is not window:
                    return
                try:
                    dump = window.evaluate_js(
                        "JSON.stringify({ls: Object.keys(localStorage).map(k => localStorage.getItem(k)),"
                        " ss: Object.keys(sessionStorage).map(k => sessionStorage.getItem(k)), ck: document.cookie})")
                except Exception:
                    continue
                for token in _JWT.findall(dump or ""):
                    try:
                        user = df_api.refresh_login(token)
                    except df_api.DFError:
                        continue
                    self._db.set_meta("df_auth", user)
                    try:
                        window.destroy()
                    except Exception:
                        pass
                    self._emit({"type": "account", "state": "login", "name": user["name"]})
                    self._refresh_account(quiet=False)
                    return

        threading.Thread(target=watch, daemon=True).start()

    def df_logout(self) -> None:
        self._db.set_meta("df_auth", None)
        self._db.set_meta("my_reviews", None)
        self._db.clear_user_lists()
        self._emit({"type": "account", "state": "logout"})

    def _token(self) -> dict:
        auth = self._db.get_meta("df_auth") or {}
        if not auth.get("token"):
            raise ValueError("Delicious Fruitにログインしていません（設定からログインできます）")
        return auth

    def _refresh_account(self, quiet: bool) -> None:
        try:
            auth = self._token()
            user = df_api.refresh_login(auth["token"])
            self._db.set_meta("df_auth", user)
            self._send_marks(user)
            asked = time.monotonic()
            lists = self._with_own_marks(df_api.user_lists(user["token"], user["id"]), user["id"], asked)
            for kind, ids in lists.items():
                self._db.set_user_list(kind, ids)
            try:
                mine = df_api.fetch_user_reviews(user["id"])
                self._db.set_meta("my_reviews", {str(r["game_id"]): [r["rating"], r["difficulty"]]
                                                 for r in mine if r.get("game_id") is not None})
            except df_api.DFError:
                pass
            self._emit({"type": "account", "state": "synced", "name": user["name"],
                        "counts": {k: len(v) for k, v in lists.items()}})
        except df_api.DFAuthError as exc:
            self._db.set_meta("df_auth", None)
            self._emit({"type": "account", "state": "expired", "message": str(exc)})
        except Exception as exc:
            if not quiet:
                self._emit({"type": "error", "message": f"Delicious Fruitのリストを取得できませんでした: {exc}"})

    def df_sync_account(self) -> None:
        self._run("account", lambda: self._refresh_account(quiet=False))

    def df_mark(self, game_id: int, kind: str, on: bool) -> dict:
        """Set or remove a mark. Without a connection it is kept here and sent to DF later. The same
        mark switched again and again is sent at once only the first time; after that only what it
        ended up as goes out, MARK_AGAIN seconds later."""
        if kind not in df_api.LIST_PATHS:
            raise ValueError("unknown list")
        auth, game_id, on = self._token(), int(game_id), bool(on)
        with self._marks_lock:
            waiting = self._db.get_meta("pending_marks") or []
            same = [p for p in waiting if (p["user"], p["kind"], p["game_id"]) == (auth["id"], kind, game_id)]
            rest = [p for p in waiting if p not in same]
            queued = False
            held = time.monotonic() - self._marks_sent.get((kind, game_id), -MARK_AGAIN) < MARK_AGAIN
            try:
                if held:
                    if not (same and same[0]["on"] != on):
                        rest.append({"user": auth["id"], "kind": kind, "game_id": game_id, "on": on, "held": True})
                else:
                    self._marks_sent[(kind, game_id)] = time.monotonic()
                    df_api.set_mark(auth["token"], kind, game_id, on)
            except df_api.DFAuthError:
                self._db.set_meta("df_auth", None)
                raise
            except df_api.DFUnreachable:
                # changed and changed back before it was sent: DF already has it like this
                queued = not (same and same[0]["on"] != on)
                if queued:
                    rest.append({"user": auth["id"], "kind": kind, "game_id": game_id, "on": on})
            if rest != waiting:
                self._db.set_meta("pending_marks", rest)
            self._db.toggle_user_list(kind, game_id, on)
            self._marks_done[(kind, game_id)] = (on, time.monotonic())
        if queued:
            self._watch_marks(first=30)
        elif held:
            self._send_held_later()
        elif rest:
            self._marks_wake.set()
        return {"marks": sorted(self._db.user_marks([game_id]).get(game_id, ())), "queued": queued}

    def _send_held_later(self) -> None:
        if self._held_timer and self._held_timer.is_alive():
            return

        def send():
            self._held_timer = None
            self._marks_wake.set()
            self._watch_marks(first=0)
        self._held_timer = threading.Timer(MARK_AGAIN, send)
        self._held_timer.daemon = True
        self._held_timer.start()

    def _pending_marks(self, user_id) -> list[dict]:
        return [p for p in self._db.get_meta("pending_marks") or [] if p["user"] == user_id]

    def marks_send(self) -> None:
        """The page noticed that the network is back."""
        self._marks_wake.set()
        self._watch_marks(first=0)

    def _with_own_marks(self, lists: dict, user_id, asked: float) -> dict:
        """DF's lists as they are once everything done here has arrived: marks still waiting, and
        marks made while the lists were being read, must not disappear from the screen."""
        own = [(key, on) for key, (on, when) in list(self._marks_done.items()) if when >= asked]
        own += [((p["kind"], p["game_id"]), p["on"]) for p in self._pending_marks(user_id)]
        out = {kind: set(ids) for kind, ids in lists.items()}
        for (kind, game_id), on in own:
            (out[kind].add if on else out[kind].discard)(game_id)
        return {kind: sorted(ids) for kind, ids in out.items()}

    def _send_marks(self, auth: dict) -> bool:
        """Send the waiting marks of this account. False when DF cannot be reached."""
        sent, reached = 0, True
        try:
            while True:
                with self._marks_lock:
                    item = next(iter(self._pending_marks(auth["id"])), None)
                    if item is None:
                        break
                    try:
                        self._marks_sent[(item["kind"], item["game_id"])] = time.monotonic()
                        df_api.set_mark(auth["token"], item["kind"], item["game_id"], item["on"])
                        sent += not item.get("held")
                    except df_api.DFUnreachable:
                        self._db.set_meta("pending_marks", [{k: v for k, v in p.items() if k != "held"}
                                                            for p in self._db.get_meta("pending_marks") or []])
                        reached = False
                        break
                    except df_api.DFAuthError:
                        raise
                    except df_api.DFError as exc:
                        if item["on"] or exc.status != 404:  # 404 on removing: it is gone already
                            self._db.toggle_user_list(item["kind"], item["game_id"], not item["on"])
                            game = self._db.df_game(item["game_id"]) or {}
                            self._emit({"type": "mark_refused", "name": game.get("name") or str(item["game_id"]), "message": str(exc)})
                    self._db.set_meta("pending_marks", [p for p in self._db.get_meta("pending_marks") or [] if p != item])
                    self._marks_done[(item["kind"], item["game_id"])] = (item["on"], time.monotonic())
                time.sleep(0.3)
        finally:
            if sent:
                self._emit({"type": "marks_sent", "count": sent})
        return reached

    def _watch_marks(self, first: float) -> None:
        """Try to send the waiting marks until they are gone: after `first` seconds, then less and
        less often (at most every 10 minutes), or at once when the network comes back."""
        def work():
            wait = first
            while True:
                if wait:
                    self._marks_wake.wait(wait)
                self._marks_wake.clear()
                auth = self._db.get_meta("df_auth") or {}
                if not auth.get("token") or not self._pending_marks(auth["id"]):
                    return
                try:
                    user = df_api.refresh_login(auth["token"])
                    if (self._db.get_meta("df_auth") or {}).get("id") != user["id"]:
                        return  # logged out meanwhile
                    self._db.set_meta("df_auth", user)
                    if self._send_marks(user):
                        return
                except df_api.DFAuthError as exc:  # they stay, and go out after the next login
                    self._db.set_meta("df_auth", None)
                    self._emit({"type": "account", "state": "expired", "message": str(exc)})
                    return
                except df_api.DFError:
                    pass
                wait = min(max(30, wait * 2), 600)

        def run():
            try:
                work()
            finally:
                self._marks_thread = None

        if self._marks_thread is None and self._db.get_meta("pending_marks"):
            self._marks_thread = threading.Thread(target=run, name="marks", daemon=True)
            self._marks_thread.start()

    # ---- downloading -------------------------------------------------------

    def download_options(self, df_id: int) -> dict:
        """Files for a DF game: the ones tied to it first, then unclaimed archive files of the same name.

        A game that only has a download page gets that page and nothing else: the archive does not
        have it, and what it has under a similar name is some other game."""
        df_id = int(df_id)
        game = self._db.df_game(df_id)
        if game is None:
            raise ValueError("Delicious Fruitのゲームが見つかりません")
        options, seen = [], set()

        def add(entry, score, linked):
            if entry["id"] in seen or not fa_api.link_kind(entry["url"]):
                return
            seen.add(entry["id"])
            options.append({
                "source": "fa", "fa_id": entry["id"], "title": entry["title"], "creator": entry["creator"],
                "url": entry["url"], "kind": fa_api.link_kind(entry["url"]), "size": entry["file_size"],
                "date": entry["release_date"], "score": score, "linked": linked, "page": entry["page_url"],
            })

        tied = self._db.fa_for_df(df_id)
        links = [entry["url"] for entry in tied] + [game.get("url") or ""]
        if not any(fa_api.link_kind(url) == "direct" for url in links):
            page = next((url for url in reversed(links) if fa_api.link_kind(url) == "external" and url.startswith("http")), "")
            if page:
                return {"game": {"id": df_id, "name": game["name"]}, "page": page, "options": []}
        for entry in tied:
            add(entry, 1.0, True)
        df_matcher = self._matcher("df")

        def free(entry) -> bool:
            # not a file Fangame Archive ties to another DF game, nor a title that is another DF game
            if not entry or entry.get("df_id") not in (None, df_id):
                return False
            return not {i for form in variants(entry["title"]) for i in df_matcher.by_norm.get(form, ())} - {df_id}

        for candidate in self._matcher("fa").candidates([game["name"]], limit=8):
            entry = self._db.fa_game(candidate["id"])
            if candidate["score"] >= 1 and free(entry):
                add(entry, candidate["score"], False)
        for fa_id in self._matcher("fa").extended(game["name"], limit=30):
            entry = self._db.fa_game(fa_id)
            if entry and entry["id"] not in seen and fa_api.link_kind(entry["url"]) and free(entry):
                add(entry, None, False)
                options[-1]["extended"] = True
        if game.get("url"):
            options.append({"source": "df", "fa_id": None, "title": game["name"], "creator": ", ".join(game["authors"]),
                            "url": game["url"], "kind": fa_api.link_kind(game["url"]), "size": 0, "date": "",
                            "score": None, "linked": True, "page": game["url"]})
        options.sort(key=lambda o: (o["kind"] != "direct", not o["linked"], -(o["score"] or 0)))
        return {"game": {"id": df_id, "name": game["name"]}, "page": "", "options": options}

    def download_start(self, df_id: int, url: str, title: str = "") -> bool:
        if self._download_lock.locked():
            return False
        if fa_api.link_kind(url) != "direct":
            raise ValueError("直接ダウンロードできるリンクではありません")
        df_id = int(df_id)
        game = self._db.df_game(df_id)
        if game is None:
            raise ValueError("Delicious Fruitのゲームが見つかりません")
        self._download_cancel.clear()

        def work():
            with self._download_lock:
                name = game["name"]
                self._emit({"type": "download", "state": "start", "name": name})
                work_dir = None
                try:
                    work_dir, folder, file_date = downloader.fetch_and_unpack(
                        url, self._staging(), cancel=self._download_cancel,
                        progress=lambda got, total, speed: self._emit(
                            {"type": "download", "state": "unpack" if got < 0 else "progress",
                             "name": name, "received": got, "total": total, "speed": speed}))
                    # Archive files are named by id ("1200.zip"): name the version folder after the title.
                    if title and folder.parent == work_dir and re.fullmatch(r"\d+", folder.name):
                        renamed = folder.with_name(library.safe_folder_name(title))
                        folder.rename(renamed)
                        folder = renamed
                    entry = self._register_one(folder, df_id, self._catalog_root(), "move")
                    self._emit({"type": "download", "state": "done", "name": name, "owned_id": entry["id"]})
                    self._wiki_after_download(entry["id"], file_date)
                except InterruptedError:
                    self._emit({"type": "download", "state": "cancelled", "name": name})
                except Exception as exc:
                    traceback.print_exc()
                    self._emit({"type": "download", "state": "failed", "name": name, "message": str(exc)})
                finally:
                    if work_dir is not None:
                        shutil.rmtree(work_dir, ignore_errors=True)
                    try:
                        self._staging().rmdir()  # only when empty
                    except OSError:
                        pass

        self._run("download", work)
        return True

    def download_cancel(self) -> None:
        self._download_cancel.set()

    # ---- updates from I Wanna Wiki --------------------------------------------
    # The wiki's list of recently updated games comes from GitHub (feed.py). A catalog game whose
    # wiki entry changed after the game was added (or after the person last dealt with it) gets
    # an update notice. Installing puts the new version next to the old one (which is kept) and
    # copies the save files over, after the person has seen and ticked them.

    def wiki_check(self, force: bool = False) -> bool:
        if not force and not _older_than(self._db.get_meta("wiki_checked_at"), WIKI_CHECK_EVERY):
            return False
        if self._wiki_lock.locked():
            return False

        def work():
            with self._wiki_lock:
                try:
                    recent = self._wiki_recent(force)
                except (feed.FeedError, wiki_api.WikiError) as exc:
                    self._emit({"type": "wiki", "state": "failed", "message": str(exc), "quiet": not force})
                    return
                found = self._wiki_apply(recent["updated"] + recent["new"])
                if recent["made_at"]:
                    self._db.set_meta("wiki_at", feed.to_local(recent["made_at"]))
                self._db.set_meta("wiki_checked_at", datetime.now().isoformat(timespec="seconds"))
                self._emit({"type": "wiki", "state": "done", "found": found, "quiet": not force,
                            "pending": len(self._db.get_meta("wiki_updates") or {})})

        self._run("wiki", work)
        return True

    def _wiki_recent(self, force: bool) -> dict:
        try:
            return feed.fetch_wiki()
        except feed.FeedError:
            if not self._direct_allowed():
                raise
        if not force and not _older_than(self._db.get_meta("wiki_at"), WIKI_DIRECT_EVERY):
            return {"made_at": "", "updated": [], "new": []}
        return {"made_at": feed.utc_now(), **wiki_api.fetch_recent(100)}

    def _wiki_apply(self, games: list[dict]) -> int:
        """Record updates for catalog games; return how many are new since the last check."""
        by_wiki: dict[int, list[dict]] = {}
        for row in self._db.owned_wiki():
            by_wiki.setdefault(int(row["wiki_id"]), []).append(row)
        updates = self._db.get_meta("wiki_updates") or {}
        acked = self._db.get_meta("wiki_ack") or {}
        found = 0
        for game in games:
            changed = wiki_api.parse_time(game["updated_at"])
            if changed is None:
                continue
            for row in by_wiki.get(game["id"], ()):
                key = str(row["id"])
                seen = wiki_api.parse_time(acked.get(key)) or _local_to_utc(row.get("added_at"))
                if seen is not None and changed <= seen:
                    continue
                if updates.get(key, {}).get("updated_at") == game["updated_at"]:
                    continue
                note = wiki_api.latest_note(game["remark"])
                updates[key] = {"wiki_id": game["id"], "name": game["name"], "url": game["url"],
                                "broken_link": game["broken_link"], "updated_at": game["updated_at"],
                                "note_date": note["date"], "note": note["text"],
                                "page": wiki_api.game_page_url(game["id"])}
                found += 1
        self._db.set_meta("wiki_updates", updates)
        return found

    def _wiki_after_download(self, owned_id: int, file_date: datetime | None) -> None:
        """A downloaded copy is only as new as the file on the server, not today: Fangame Archive
        keeps the version it once stored. Compare the wiki against the file's date, so a version
        newer than the downloaded one is announced at once."""
        if file_date is None:
            return
        key = str(int(owned_id))
        acked = self._db.get_meta("wiki_ack") or {}
        acked[key] = file_date.strftime("%Y-%m-%dT%H:%M:%SZ")
        self._db.set_meta("wiki_ack", acked)
        row = next((r for r in self._db.owned_wiki() if r["id"] == owned_id), None)
        if row is None:
            return
        try:
            game = wiki_api.fetch_game(int(row["wiki_id"]))
        except wiki_api.WikiError:
            return  # the regular check will see it
        with self._wiki_lock:
            found = self._wiki_apply([game])
        if found:
            self._emit({"type": "wiki", "state": "done", "found": found, "quiet": False, "downloaded": True,
                        "pending": len(self._db.get_meta("wiki_updates") or {})})

    def wiki_dismiss(self, owned_id: int) -> None:
        """The person has dealt with the update (or does not want it): forget it until the next one."""
        key = str(int(owned_id))
        updates = self._db.get_meta("wiki_updates") or {}
        entry = updates.pop(key, None)
        if entry:
            acked = self._db.get_meta("wiki_ack") or {}
            acked[key] = entry["updated_at"]
            self._db.set_meta("wiki_ack", acked)
        self._db.set_meta("wiki_updates", updates)

    def _version_dirs(self, item: dict) -> tuple[Path, Path]:
        """(the game's catalog folder, the folder of the version that starts now)."""
        game_root = Path(item["folder"])
        parts = Path(item["exe"]).parts if item.get("exe") else ()
        old = game_root / parts[0] if len(parts) > 1 else game_root
        return game_root, old

    def choose_update_source(self, folder: bool = False) -> str | None:
        if self._window is None:
            return None
        if folder:
            result = self._window.create_file_dialog(webview.FileDialog.FOLDER)
        else:
            exts = ";".join(f"*{e}" for e in library.ARCHIVE_EXTS)
            result = self._window.create_file_dialog(
                webview.FileDialog.OPEN, file_types=(self._tr("圧縮ファイル") + f" ({exts})", self._tr("すべてのファイル") + " (*.*)"))
        return (result[0] if isinstance(result, (list, tuple)) else result) if result else None

    def update_prepare(self, owned_id: int, path: str) -> dict:
        """Unpack the new version to a staging folder and list the save files to carry over.
        Nothing in the catalog changes until update_commit."""
        item = self._db.owned(int(owned_id))
        if item is None:
            raise ValueError("ゲームが見つかりません")
        source = Path(path)
        if not source.exists():
            raise FileNotFoundError("ファイルが見つかりません")
        for token in list(self._updates):  # one install at a time: drop one left unfinished
            self.update_cancel(token)
        game_root, old = self._version_dirs(item)
        if not game_root.is_dir():
            raise FileNotFoundError("ゲームのフォルダが見つかりません")
        if not self._catalog_root().is_dir():
            raise FileNotFoundError("カタログフォルダが見つかりません")
        self._staging().mkdir(exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="upd-", dir=self._staging()))
        try:
            if source.is_dir():
                if library._is_within(source, game_root) or library._is_within(game_root, source):
                    raise ValueError("カタログの中のフォルダは選べません")
                staged = work / library.safe_folder_name(source.name)
                shutil.copytree(source, staged)
            elif source.suffix.lower() in library.ARCHIVE_EXTS:
                staged = work / library.safe_folder_name(source.stem or "game")
                library.extract_archive(source, staged)
                staged = library.extracted_root(staged)
            else:
                raise ValueError("圧縮ファイルかフォルダを選んでください")
            exes = library.find_exes(staged, item["title"])
            if not exes:
                raise ValueError("新しい版の中に exe が見つかりません")
            added = _local_to_utc(item.get("added_at"))
            saves = library.find_save_files(old, staged, added.timestamp() if added else None,
                                            library.other_versions(old) if old == game_root else []) if old.is_dir() else []
        except BaseException:
            shutil.rmtree(work, ignore_errors=True)
            raise
        token = work.name
        self._updates[token] = {"owned_id": int(owned_id), "work": work, "staged": staged}
        name = staged.name if staged != work else library.safe_folder_name(source.stem or "game")
        return {"token": token, "folder": library.version_dir(game_root, name).name, "old": old.name,
                "exe": exes[0], "saves": saves}

    def update_cancel(self, token: str) -> None:
        pending = self._updates.pop(str(token), None)
        if pending:
            shutil.rmtree(pending["work"], ignore_errors=True)

    def update_commit(self, token: str, saves: list[str]) -> dict:
        pending = self._updates.pop(str(token), None)
        if pending is None:
            raise ValueError("準備した更新が見つかりません。もう一度選んでください")
        try:
            item = self._db.owned(pending["owned_id"])
            if item is None:
                raise ValueError("ゲームが見つかりません")
            game_root, old = self._version_dirs(item)
            dest = library.version_dir(game_root, pending["staged"].name)
            shutil.move(str(pending["staged"]), str(dest))
            copied = 0
            if saves and old.is_dir():
                stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                backup = data_dir() / "save-backups" / library.safe_folder_name(game_root.name) / stamp
                copied = library.copy_saves(old, dest, [str(s) for s in saves], backup)
            exes = library.find_exes(dest, item["title"])
            exe = str((dest / exes[0]).relative_to(game_root)) if exes else None
            self._db.update_owned(item["id"], exe=exe, patched=None)
            self.wiki_dismiss(item["id"])
            return {"folder": dest.name, "old": old.name, "copied": copied}
        finally:
            shutil.rmtree(pending["work"], ignore_errors=True)
            try:
                self._staging().rmdir()  # only when empty
            except OSError:
                pass

    # ---- registering games -------------------------------------------------

    def _candidate_info(self, candidate: dict) -> dict:
        game = self._db.df_game(candidate["id"]) or {"name": candidate.get("name", ""), "authors": []}
        namesake = bool(self._db.df_namesakes(candidate["id"]))
        return {
            "id": candidate["id"],
            "name": game["name"],
            "authors": game.get("authors") or [],
            "date": game.get("release") or "",
            "rating": game.get("rating"),
            "difficulty": game.get("difficulty"),
            "score": candidate.get("score"),
            "folder": library.catalog_folder_name(game["name"], game.get("authors") or [], namesake),
        }

    def analyze_paths(self, paths: list[str]) -> dict:
        """Turn dropped or chosen folders into registration rows for the review screen."""
        sources, skipped = [], []
        for raw in paths or []:
            path = Path(raw)
            if not path.is_dir():
                skipped.append({"path": raw, "reason": "フォルダではありません（zip などは今後対応）"})
                continue
            kind = library.classify(path)
            if kind == "collection":
                sources += library.collection_members(path)
            elif kind == "game":
                sources.append(path)
            else:
                skipped.append({"path": raw, "reason": "exe が見つかりません"})

        matcher = self._matcher("df")
        rows, seen = [], set()
        for source in sources:
            key = str(source.resolve()).lower()
            if key in seen:
                continue
            seen.add(key)
            exes = library.find_exes(source, source.name)
            queries = [source.name] + [Path(exe).stem for exe in exes[:3]] + [Path(exe).parent.name for exe in exes[:1]]
            candidates = [self._candidate_info(c) for c in matcher.candidates(queries)]
            status, reason = judge(candidates)
            rows.append({
                "source": str(source),
                "name": source.name,
                "exes": exes,
                "candidates": candidates,
                "status": status,
                "reason": reason,
                "df_id": candidates[0]["id"] if status != "none" else None,
                "unmatched_folder": library.safe_folder_name(source.name),
                "folder_name": library.safe_folder_name(source.name),
            })
        return {"rows": rows, "skipped": skipped, "df_count": self._db.df_count()}

    def df_lookup(self, query: str) -> list[dict]:
        """Manual search used in the review screen."""
        query = (query or "").strip()
        if query.isdigit():
            game = self._db.df_game(int(query))
            return [self._candidate_info({"id": game["id"]})] if game else []
        # Closest titles first, then anything containing the words (most rated first).
        ids = [c["id"] for c in self._matcher("df").candidates([query], limit=8) if c["score"] >= 0.8]
        games, _total = self._db.search_df({"query": query}, "count", "desc", 0, 20)
        ids += [game["id"] for game in games if game["id"] not in ids]
        return [self._candidate_info({"id": game_id}) for game_id in ids[:20]]

    def register(self, rows: list[dict], mode: str) -> bool:
        if self._register_lock.locked():
            return False
        mode = "copy" if mode == "copy" else "move"

        def work():
            with self._register_lock:
                root = self._catalog_root()
                root.mkdir(parents=True, exist_ok=True)
                done, failed = [], []
                for index, row in enumerate(rows):
                    source = Path(row["source"])
                    self._emit({"type": "register", "state": "progress", "index": index,
                                "total": len(rows), "name": source.name})
                    try:
                        done.append(self._register_one(source, row.get("df_id"), root, mode))
                    except Exception as exc:
                        traceback.print_exc()
                        failed.append({"name": source.name, "reason": str(exc)})
                self._emit({"type": "register", "state": "done", "done": done, "failed": failed})

        self._run("register", work)
        return True

    def _register_one(self, source: Path, df_id, root: Path, mode: str) -> dict:
        game = self._db.df_game(int(df_id)) if df_id else None
        if game:
            folder_name = library.catalog_folder_name(
                game["name"], game["authors"], bool(self._db.df_namesakes(game["id"])))
            title = game["name"]
        else:
            folder_name = library.safe_folder_name(source.name)
            title = source.name
        placed = library.place_game(source, root, folder_name, mode)
        game_root = root / folder_name
        exes = library.find_exes(placed, title)
        exe = str((placed / exes[0]).relative_to(game_root)) if exes else None
        existing = self._db.owned_by_folder(str(game_root))
        if existing:
            # Another version of a game already in the catalog: start the newly added one.
            self._db.update_owned(existing["id"], df_id=game["id"] if game else existing["df_id"],
                                  exe=exe or existing["exe"], patched=None)
            owned_id = existing["id"]
        else:
            owned_id = self._db.add_owned(game["id"] if game else None, title, str(game_root), exe)
        return {"id": owned_id, "title": title, "folder": str(placed)}

    # ---- the catalog -------------------------------------------------------

    def _shots_root(self) -> Path:
        return app_dir() / "Screenshots"

    def _shots_dir(self, item: dict) -> Path:
        return self._shots_root() / Path(item["folder"]).name

    def _owned_summary(self, item: dict) -> dict:
        """The catalog shows the user's own title screenshot. Until there is one, the archive's
        picture (Fangame Archive first, then DF) stands in and the page greys it out."""
        folder = Path(item["folder"])
        exe = folder / item["exe"] if item.get("exe") else None
        fa_shots = item.get("fa_screenshots") or []
        stock = fa_shots[0] if fa_shots else (item.get("df_thumb") or self._other_shot(item.get("df_id")))
        own = ""
        if item.get("thumb"):
            own = screenshots.preview_uri(self._shots_dir(item) / item["thumb"])
        return {**{k: v for k, v in item.items() if k not in ("fa_screenshots", "thumb")},
                "exists": folder.is_dir(), "exe_ok": bool(exe and exe.is_file()),
                "thumb": own or stock, "thumb_own": bool(own)}

    def _fill_df_thumbs(self, items: list[dict]) -> None:
        """Catalog games without an archive picture: look up their DF screenshots once."""
        todo = [i["df_id"] for i in items
                if i.get("df_id") and not i.get("fa_screenshots") and i.get("df_thumb") is None]
        if self._thumb_fill or not todo:
            return
        self._thumb_fill = True

        def work():
            for df_id in todo:
                try:
                    self.df_detail(df_id)
                except Exception:
                    self._db.set_df_thumb(df_id, "")
                time.sleep(0.3)
            self._thumb_fill = False
            self._emit({"type": "thumbs"})

        self._run("thumbs", work)

    def list_owned(self) -> dict:
        rows = self._db.list_owned()
        self._fill_df_thumbs(rows)
        items = [self._owned_summary(item) for item in rows]
        marks = self._db.user_marks([i["df_id"] for i in items if i.get("df_id")])
        mine = self._db.get_meta("my_reviews") or {}
        updates = self._db.get_meta("wiki_updates") or {}
        records = self._db.records()
        for item in items:
            item["update"] = bool(updates.get(str(item["id"])))
            record = records.get(self._db.record_key(item)) or {}
            # a clear recorded here counts like the one on Delicious Fruit
            own_clear = {"clear"} if record.get("cleared_at") else set()
            item["marks"] = sorted(set(marks.get(item.get("df_id"), ())) | own_clear)
            item["memo"] = bool(record.get("memo"))
            own = mine.get(str(item.get("df_id"))) or [None, None]
            item["my_rating"], item["my_difficulty"] = own[0], own[1]
        return {"items": items, "groups": self._db.groups()}

    def owned_detail(self, owned_id: int) -> dict | None:
        item = self._db.owned(int(owned_id))
        if item is None:
            return None
        folder = Path(item["folder"])
        result = self._owned_summary(item)
        result["exes"] = library.find_exes(folder, item["title"]) if folder.is_dir() else []
        result["readmes"] = library.readme_files(folder) if folder.is_dir() else []
        df = self._db.df_game(item["df_id"]) if item.get("df_id") else None
        if df:
            shots = df.pop("fa_screenshots", []) or []
            df["thumb"] = shots[0] if shots else (df.get("df_thumb") or self._other_shot(df["id"]))
            df["shots"] = shots[:8] or ([df["thumb"]] if df["thumb"] else [])
            # most used first once DF's counts are known (owned_tags reads them), until then as listed
            result["tags_counted"] = df["df_tags"] != [] or df["id"] in self._detail_cache
            df["tags"] = [t[0] for t in df.pop("df_tags")] or \
                [t for t in df.pop("fa_tags", None) or [] if t not in ("x", "archive")]
            df["tags"] = df["tags"][:40]
            mates = [g for g in self._db.games_by_authors(self._aliases_of(df["authors"])) if g["id"] != df["id"]]
            result["author_count"] = len(mates)
            result["author_games"] = self._decorate(sorted(mates, key=lambda g: -(g.get("rating_count") or 0))[:6])
            if not result["thumb_own"]:
                result["thumb"] = df["thumb"]
        result["df"] = df
        result["shots"] = [{"name": name, "thumb": name == item.get("thumb")}
                           for name in screenshots.list_shots(self._shots_dir(item))]
        result["marks"] = sorted(self._db.user_marks([item.get("df_id")]).get(item.get("df_id"), ()))
        result["logged_in"] = bool(self._db.get_meta("df_auth"))
        result["update"] = (self._db.get_meta("wiki_updates") or {}).get(str(item["id"]))
        wiki = next((r for r in self._db.owned_wiki() if r["id"] == item["id"]), None)
        result["record"] = self._db.record(self._db.record_key(item))
        mine = (self._db.get_meta("my_reviews") or {}).get(str(item.get("df_id"))) or [None, None]
        result["my_rating"], result["my_difficulty"] = mine[0], mine[1]
        result["wiki_page"] = wiki_api.game_page_url(wiki["wiki_id"]) if wiki else ""
        return result

    def owned_tags(self, owned_id: int) -> list[str]:
        """The game's tags, most used first. DF is asked once per game; the answer is kept."""
        item = self._db.owned(int(owned_id))
        if not item or not item.get("df_id"):
            return []
        try:
            return [t["name"] for t in self.df_detail(item["df_id"])["tags"]]
        except Exception:  # offline: the plain list stays on screen
            return []

    def set_deaths_total(self, owned_id: int, total: int) -> None:
        """The person corrects the total (deaths from before Cherry Shelf, or counted wrongly)."""
        self._db.update_owned(int(owned_id), deaths_total=max(0, min(int(total), 99_999_999)))

    def set_exe(self, owned_id: int, exe: str) -> None:
        item = self._db.owned(int(owned_id))
        if item and exe in library.find_exes(Path(item["folder"]), item["title"]):
            self._db.update_owned(item["id"], exe=exe, patched=None)

    def reset_play_record(self, owned_id: int) -> None:
        """Launch count and play time back to zero; the page asks first."""
        if self._db.owned(int(owned_id)) is not None:
            self._db.reset_play_record(int(owned_id))

    def set_group(self, owned_ids: list[int], group_id: int | None) -> None:
        for owned_id in owned_ids or []:
            self._db.update_owned(int(owned_id), group_id=int(group_id) if group_id else None)

    def add_group(self, name: str, color: str) -> int:
        return self._db.add_group((name or "").strip() or self._tr("新しいフォルダ"), color or "#d7263d")

    def update_group(self, group_id: int, name: str | None = None, color: str | None = None) -> None:
        self._db.update_group(int(group_id), (name or "").strip() or None, color)

    def delete_group(self, group_id: int) -> None:
        self._db.delete_group(int(group_id))

    def move_group(self, group_id: int, offset: int) -> None:
        self._db.move_group(int(group_id), int(offset))

    def launch(self, owned_id: int) -> dict:
        item = self._db.owned(int(owned_id))
        if not item or not item.get("exe"):
            raise ValueError("起動する exe が設定されていません")
        settings = self._db.settings()
        exe = Path(item["folder"]) / item["exe"]
        if not exe.is_file():
            raise FileNotFoundError(f"exe が見つかりません: {exe}")
        place = self._save_place(item)
        if place["ask"]:  # shares its save folder with other games: the person decides once
            return {"ask": place["ask"]}
        self._backup_saves(item, "before")
        note = ""
        if settings["patch_before_launch"] and not item.get("patched"):
            result = self._patch(item, exe, settings)
            exe = Path(result["exe"])
            note = result["message"]
        if settings["startup_with_game"]:
            self._launch_startup_apps()
        own = place["own"] if place["mode"] == "own" else None
        if own is not None:
            own.mkdir(parents=True, exist_ok=True)
        process = library.launch(exe, env={"LOCALAPPDATA": str(own.parent)} if own is not None else None)
        self._db.record_launch(item["id"])
        self._playing.add(item["id"])
        started, started_at, started_clock = time.monotonic(), _now(), time.time()

        def track():
            counter = DeathCounter(self._db, item["id"], exe.parent)
            live = (item, counter)
            self._live.append(live)
            while True:
                try:
                    process.wait(timeout=1)
                    break
                except subprocess.TimeoutExpired:
                    try:
                        counter.look(winutil.window_titles_under(item["folder"]))
                    except Exception:
                        pass
            try:
                counter.finish()
            except Exception:
                traceback.print_exc()
            seconds = int(time.monotonic() - started)
            self._db.add_play_time(item["id"], seconds)
            self._db.add_play(item, started_at, seconds, counter.session_deaths())
            self._playing.discard(item["id"])
            self._live.remove(live)
            if own is not None and not saves.written_since(own, started_clock) \
                    and saves.written_since(place["shared"], started_clock):
                # the game did not take the folder of its own: say so instead of pretending
                self._db.update_owned(item["id"], save_mode="shared")
                self._emit({"type": "save_split_failed", "title": item["title"]})
            try:
                self._backup_saves(item, "played")
            except Exception:
                traceback.print_exc()
            self._emit({"type": "played", "owned_id": item["id"]})

        threading.Thread(target=track, daemon=True).start()
        return {"patched": note}

    # ---- the overlay for OBS (obs.py) ------------------------------------------------

    def _overlay_data(self) -> dict:
        """The game started last, with the numbers of the save data that is loaded."""
        config, shown = self._db.settings()["obs"], None
        if self._live:
            item, counter = self._live[-1]
            row = self._db.owned(item["id"]) or item
            game = self._db.df_game(row["df_id"]) if row.get("df_id") else None
            # what the title bar says now; until it says something, the last known numbers
            deaths, clock = counter.stats if counter.stats != (None, "") else (row.get("deaths"), row.get("game_time"))
            shown = {"title": (game or row).get("name") or row["title"], "deaths": deaths, "time": clock or ""}
        elif time.monotonic() < self._overlay_sample:
            shown = {**obs.SAMPLE, "title": config["sample"] or obs.SAMPLE["title"]}
        return {"config": config, "labels": obs.LABELS, "game": shown}

    def obs_state(self) -> dict:
        """For the settings window, which asks again and again while it is open: until then OBS shows a sample."""
        self._overlay_sample = time.monotonic() + 6
        return {**self._overlay_data(), "sample": obs.SAMPLE, "url": obs.URL,
                "defaults": obs.DEFAULTS, "running": self._overlay.running, "error": self._overlay.error}

    # ---- the maintainer's tab (maintain.py, corrections.py) ----------------------------

    def _maintainer(self) -> Path:
        if not self._direct_allowed():
            raise ValueError("管理者用の機能です")
        return app_dir()

    def admin_state(self) -> dict:
        root = self._maintainer()
        done = {r["id"]: r.get("date") or "" for r in corrections.date_rows(root / corrections.DATES)}
        games = {g["id"]: g for g in self._db.undated_games([int(i) for i in done if i.isdigit()])}
        return {"dates": [{**g, "date": done.get(str(g["id"]), "")} for g in games.values()],
                "links": corrections.link_rows(root / corrections.LINKS), "unsent": maintain.unsent(root)}

    def admin_feed(self) -> dict:
        return maintain.feed_status(self._maintainer())

    def admin_rebuild(self) -> None:
        maintain.rebuild(self._maintainer())

    def admin_publish(self) -> bool:
        return maintain.publish(self._maintainer())

    def admin_set_date(self, df_id: int, text: str) -> str:
        root, game = self._maintainer(), self._db.df_game(int(df_id))
        if game is None:
            raise ValueError("Delicious Fruitのゲームが見つかりません")
        date = corrections.set_date(root / corrections.DATES, game, text)
        self._db.set_release_dates({game["id"]: date})
        return date

    def admin_fa(self, query: str) -> list[dict]:
        self._maintainer()
        return self._db.search_fa(str(query or ""))

    def admin_set_link(self, fa_id: int, df_id: int | None) -> None:
        root, entry = self._maintainer(), self._db.fa_game(int(fa_id))
        game = self._db.df_game(int(df_id)) if df_id else None
        if entry is None or (df_id and game is None):
            raise ValueError("作品が見つかりません")
        corrections.set_link(root / corrections.LINKS, entry, game)
        self._db.set_fa_links({entry["id"]: game["id"] if game else None})
        self._detail_cache.clear()

    def admin_undo_link(self, fa_id: int) -> None:
        was = corrections.drop_link(self._maintainer() / corrections.LINKS, int(fa_id))
        self._db.set_fa_links({int(fa_id): was})
        self._detail_cache.clear()

    # ---- save data (saves.py) --------------------------------------------------------

    def _save_place(self, item: dict) -> dict:
        """Where a game's saves are. ask is set when a Studio game's folder is shared and nobody
        decided yet what to do about it."""
        exe_dir = (Path(item["folder"]) / (item.get("exe") or "x")).parent
        name = saves.studio_name(exe_dir)
        place = {"dir": exe_dir, "name": name, "mode": "", "shared": None, "own": None, "others": [], "ask": None}
        if name is None:
            return place
        place["mode"] = item.get("save_mode") or "shared"
        place["shared"] = saves.local_root() / name
        place["own"] = data_dir() / "game-saves" / self._save_key(item) / name
        for other in self._db.list_owned():
            if other["id"] != item["id"] and other.get("exe") and \
                    (saves.studio_name((Path(other["folder"]) / other["exe"]).parent) or "").lower() == name.lower():
                place["others"].append(other["df_name"] or other["title"])
        if not item.get("save_mode") and (place["others"] or saves.is_generic(name)):
            place["ask"] = {"name": name, "others": place["others"], "has_saves": saves.has_files(place["shared"])}
        return place

    @staticmethod
    def _save_key(item: dict) -> str:
        return library.safe_folder_name(Path(item["folder"]).name)

    def _save_history(self, item: dict) -> Path:
        return data_dir() / "save-history" / self._save_key(item)

    def _backup_saves(self, item: dict, why: str) -> str | None:
        place = self._save_place(item)
        local = place["own"] if place["mode"] == "own" else place["shared"]
        added = _local_to_utc(item.get("added_at"))
        files = saves.collect(place["dir"], local, added.timestamp() if added else None)
        now = self._db.owned(item["id"]) or item
        return saves.backup(self._save_history(item), files, why, {"deaths": now.get("deaths"), "time": now.get("game_time") or ""})

    def _owned_or_fail(self, owned_id: int) -> dict:
        item = self._db.owned(int(owned_id))
        if item is None:
            raise ValueError("カタログに見つかりません")
        return item

    def saves_info(self, owned_id: int) -> dict:
        item = self._owned_or_fail(owned_id)
        place = self._save_place(item)
        folder = place["dir"] if place["name"] is None else place["own"] if place["mode"] == "own" else place["shared"]
        return {"studio": place["name"], "mode": place["mode"], "others": place["others"], "folder": str(folder),
                "exists": folder.is_dir(), "own_exists": bool(place["own"] and saves.has_files(place["own"])),
                "shared_exists": bool(place["shared"] and saves.has_files(place["shared"])),
                "backups": saves.listing(self._save_history(item)), "keep": saves.KEEP, "running": item["id"] in self._playing}

    def set_save_mode(self, owned_id: int, mode: str, bring: bool = False) -> None:
        """Give a Studio game a save folder of its own, or let it use the shared one. The saves that
        are there are copied when asked; none is moved or deleted."""
        item = self._owned_or_fail(owned_id)
        if item["id"] in self._playing:
            raise ValueError("ゲームを閉じてから変えてください")
        place = self._save_place(item)
        if place["name"] is None:
            raise ValueError("このゲームはexeの隣にセーブを書くので、分ける必要はありません")
        if mode == "own":
            place["own"].mkdir(parents=True, exist_ok=True)
            if bring:
                saves.copy_missing(place["shared"], place["own"])
        self._db.update_owned(item["id"], save_mode="own" if mode == "own" else "shared")

    def save_backup_now(self, owned_id: int) -> bool:
        return self._backup_saves(self._owned_or_fail(owned_id), "manual") is not None

    def save_restore(self, owned_id: int, name: str) -> int:
        item = self._owned_or_fail(owned_id)
        if item["id"] in self._playing:
            raise ValueError("ゲームを閉じてから戻してください")
        place = self._save_place(item)
        history = self._save_history(item)
        if not (history / f"{Path(str(name)).name}.zip").is_file():
            raise ValueError("バックアップが見つかりません")
        keep = (history / f"{Path(str(name)).name}.zip").read_bytes()
        self._backup_saves(item, "restore")  # so that this can be undone as well
        if not (history / f"{Path(str(name)).name}.zip").is_file():  # the oldest one, dropped just now
            (history / f"{Path(str(name)).name}.zip").write_bytes(keep)
        return saves.restore(history, name, place["dir"], place["own"] if place["mode"] == "own" else place["shared"])

    def open_save_folder(self, owned_id: int, history: bool = False) -> None:
        item = self._owned_or_fail(owned_id)
        folder = self._save_history(item) if history else Path(self.saves_info(owned_id)["folder"])
        if not folder.is_dir():
            raise FileNotFoundError("フォルダがまだありません")
        library.open_in_explorer(folder)

    # ---- statistics --------------------------------------------------------------------

    def stats(self, year: int = 0) -> dict:
        return stats.build(self._db, int(year or 0))

    # ---- clear records and notes ------------------------------------------------

    def save_record(self, owned_id: int, changes: dict) -> dict:
        item = self._db.owned(int(owned_id))
        if item is None:
            raise ValueError("カタログに見つかりません")
        clean: dict = {}
        for key, value in (changes or {}).items():
            if key == "deaths":
                clean[key] = max(0, int(value)) if str(value if value is not None else "").strip() else None
            elif key == "video":
                value = str(value or "").strip()
                if value and not re.match(r"https?://\S+$", value, re.I):
                    raise ValueError("動画のURLは http:// か https:// で始まるものを入れてください")
                clean[key] = value
            elif key == "shot":
                clean[key] = Path(str(value)).name if value else ""
            elif key in ("cleared_at", "time", "memo"):
                clean[key] = str(value or "").strip() if key != "memo" else str(value or "")[:20000]
        return self._db.save_record(self._db.record_key(item), **clean)

    # ---- author pages -----------------------------------------------------------------

    def _aliases_of(self, names) -> list[str]:
        """The names plus every name the person said is the same author."""
        names = [n for n in names or [] if n]
        folded = {n.casefold() for n in names}
        for group in self._db.get_meta("author_aliases") or []:
            if any(n.casefold() in folded for n in group):
                names += [n for n in group if n not in names]
        return names

    def author_page(self, name: str) -> dict:
        names = self._aliases_of([name])
        games = self._decorate(self._db.games_by_authors(names))
        items = {}
        for item in self._db.list_owned():
            items.setdefault(item.get("df_id"), item["id"])
        records = self._db.records()
        for game in games:
            game["owned_id"] = items.get(game["id"])
            if (records.get(f"df:{game['id']}") or {}).get("cleared_at") and "clear" not in game["marks"]:
                game["marks"].append("clear")
        followed = {n.casefold() for n in self._follows()["authors"]}
        return {"name": name, "names": names, "games": games, "following": name.casefold() in followed}

    def author_search(self, query: str) -> list[dict]:
        return self._db.author_names(query)

    def author_merge(self, name: str, other: str) -> None:
        """Treat two names as one author (both groups of names join)."""
        merged = list(dict.fromkeys(self._aliases_of([name]) + self._aliases_of([other])))
        folded = {n.casefold() for n in merged}
        groups = [g for g in self._db.get_meta("author_aliases") or [] if not any(n.casefold() in folded for n in g)]
        self._db.set_meta("author_aliases", groups + ([merged] if len(merged) > 1 else []))

    def author_split(self, name: str) -> None:
        groups = [[n for n in g if n.casefold() != name.casefold()] for g in self._db.get_meta("author_aliases") or []]
        self._db.set_meta("author_aliases", [g for g in groups if len(g) > 1])

    # ---- backup -------------------------------------------------------------------------

    def _backups(self) -> Path:
        return data_dir() / "backups"

    def _write_backup(self, path: Path, ui: dict | None, shots: bool) -> int:
        catalog = {"app": "cherryshelf", "format": backup.FORMAT, "version": APP_VERSION,
                   "created": datetime.now().isoformat(timespec="seconds"),
                   "catalog_root": str(self._catalog_root()), "ui": ui or {}, **self._db.export_catalog()}
        return backup.write(path, catalog, self._wallpapers(), self._shots_root() if shots else None)

    def backup_auto(self, ui: dict | None = None) -> bool:
        """Once a day on start, without the screenshots; the newest ones are kept."""
        if not _older_than(self._db.get_meta("backup_at"), timedelta(days=1)) or not self._db.list_owned():
            return False
        self._write_backup(self._backups() / f"auto-{datetime.now():%Y%m%d-%H%M%S}.zip", ui, False)
        backup.prune(self._backups())
        self._db.set_meta("backup_at", datetime.now().isoformat(timespec="seconds"))
        return True

    def backup_save(self, ui: dict | None = None, shots: bool = True) -> dict | None:
        if self._window is None:
            return None
        result = self._window.create_file_dialog(
            webview.FileDialog.SAVE, save_filename=f"CherryShelf-backup-{datetime.now():%Y%m%d}.zip",
            file_types=(self._tr("Cherry Shelfのバックアップ") + " (*.zip)",))
        if not result:
            return None
        path = Path(result if isinstance(result, str) else result[0])
        return {"path": str(path), "size": self._write_backup(path, ui, bool(shots))}

    def backup_list(self) -> dict:
        return {"items": backup.list_auto(self._backups()), "folder": str(self._backups())}

    def backup_choose(self) -> str | None:
        if self._window is None:
            return None
        result = self._window.create_file_dialog(
            webview.FileDialog.OPEN, file_types=(self._tr("Cherry Shelfのバックアップ") + " (*.zip)",))
        return result[0] if result else None

    def backup_info(self, path: str) -> dict:
        data = backup.read(Path(path))
        return {"path": path, "created": data.get("created") or "", "version": data.get("version") or "",
                "owned": len(data["owned"]), "groups": len(data.get("groups") or []),
                "records": len(data.get("records") or []), "shots": data["shot_count"]}

    def backup_restore(self, path: str, ui: dict | None = None) -> dict:
        """Put a backup's catalog back. The present one is backed up first; game files are not touched."""
        data = backup.read(Path(path))
        saved = self._backups() / f"before-restore-{datetime.now():%Y%m%d-%H%M%S}.zip"
        self._write_backup(saved, ui, False)
        old_root, root = Path(data.get("catalog_root") or ""), self._catalog_root()
        settings = (data.get("meta") or {}).get("settings")
        if isinstance(settings, dict):
            # the folder of another PC, or one that is gone: stay with the present one
            settings["catalog_root"] = str(old_root) if old_root.is_dir() else str(root)
        missing = 0
        for row in data["owned"]:
            folder = Path(row["folder"])
            if not folder.is_dir():
                try:
                    moved = root / folder.relative_to(old_root)
                except ValueError:
                    moved = root / folder.name
                if moved.is_dir():
                    row["folder"] = str(moved)
                else:
                    missing += 1
        self._db.import_catalog(data)
        shots = backup.restore_files(Path(path), self._wallpapers(), self._shots_root())
        backup.prune(self._backups())
        self._hotkey.start(self._db.settings()["shot_hotkey"])
        return {"owned": len(data["owned"]), "missing": missing, "files": shots, "ui": data.get("ui") or {},
                "saved": saved.name}

    def open_backups(self) -> None:
        self._backups().mkdir(parents=True, exist_ok=True)
        library.open_in_explorer(self._backups())

    def _patch(self, item: dict, exe: Path, settings: dict) -> dict:
        from . import patcher

        result = patcher.patch(exe, vpatch=settings["patch_vpatch"], backup=settings["patch_backup"])
        new_exe = Path(result["exe"])
        rel = str(new_exe.relative_to(item["folder"])) if new_exe != exe else item["exe"]
        stamp = f"{result['kind']}: {result['message']}"
        self._db.update_owned(item["id"], exe=rel, patched=stamp)
        return result

    def open_folder(self, owned_id: int, rel: str = "") -> None:
        item = self._db.owned(int(owned_id))
        if not item:
            return
        folder = Path(item["folder"])
        target = (folder / rel) if rel else folder
        if library._is_within(target, folder):
            library.open_in_explorer(target)

    def read_file(self, owned_id: int, rel: str) -> dict:
        item = self._db.owned(int(owned_id))
        if not item:
            raise ValueError("カタログに見つかりません")
        folder = Path(item["folder"])
        path = folder / rel
        if not library._is_within(path, folder) or not path.is_file():
            raise FileNotFoundError(rel)
        return {"name": rel, "text": library.read_text(path)}

    def list_tree(self, rel: str = "") -> dict:
        """Entries of a folder under the catalog root, for the real-folder view."""
        root = self._catalog_root()
        folder = root / rel if rel else root
        if not library._is_within(folder, root):
            raise ValueError("カタログフォルダの外は表示できません")
        entries = [e for e in library.list_dir(folder) if not e["name"].startswith(".cherryshelf")]
        known = {Path(o["folder"]).resolve(): o["id"] for o in self._db.list_owned()}
        for entry in entries:
            entry["owned_id"] = known.get((folder / entry["name"]).resolve()) if entry["dir"] else None
        return {"root": str(root), "rel": rel, "entries": entries}

    def open_tree_path(self, rel: str) -> None:
        root = self._catalog_root()
        target = root / rel
        if library._is_within(target, root):
            library.open_in_explorer(target)

    def relink(self, owned_id: int, df_id: int | None) -> dict:
        """Point a catalog entry at another DF game and rename its folder to match."""
        item = self._db.owned(int(owned_id))
        if item is None:
            raise ValueError("カタログに見つかりません")
        folder = Path(item["folder"])
        if df_id:
            game = self._db.df_game(int(df_id))
            if game is None:
                raise ValueError("Delicious Fruitのゲームが見つかりません")
            name = library.catalog_folder_name(game["name"], game["authors"], bool(self._db.df_namesakes(game["id"])))
            title = game["name"]
        else:
            name, title = folder.name, item["title"]
        target = folder.with_name(name)
        if target != folder:
            if target.exists():
                raise ValueError(f"同じ名前のフォルダがすでにあります: {target}")
            folder.rename(target)
        self._db.update_owned(item["id"], df_id=int(df_id) if df_id else None, title=title, folder=str(target))
        self._db.move_record(self._db.record_key(item), self._db.record_key({"id": item["id"], "df_id": df_id}))
        return self.owned_detail(item["id"])

    def remove_from_catalog(self, owned_ids) -> None:
        """Forget catalog entries. Files on disk are left untouched."""
        for owned_id in owned_ids if isinstance(owned_ids, list) else [owned_ids]:
            self._db.remove_owned(int(owned_id))

    def check_catalog(self) -> dict:
        """Entries whose folder is gone, and folders in the catalog root that are not registered."""
        root = self._catalog_root()
        owned = self._db.list_owned()
        missing = [{"id": o["id"], "title": o["title"], "folder": o["folder"]}
                   for o in owned if not Path(o["folder"]).is_dir()]
        known = {os.path.normcase(str(Path(o["folder"]).resolve())) for o in owned}
        untracked = []
        if root.is_dir():
            for entry in sorted(os.scandir(root), key=lambda e: e.name.lower()):
                if entry.is_dir() and not entry.name.startswith(".") \
                        and os.path.normcase(str(Path(entry.path).resolve())) not in known:
                    untracked.append(entry.path)
        return {"missing": missing, "untracked": untracked, "root_exists": root.is_dir()}

    # ---- screenshots ---------------------------------------------------------

    def _on_hotkey(self) -> None:
        hwnd, exe, _title = screenshots.foreground_window()
        item = next((o for o in self._db.list_owned() if screenshots.is_under(exe, o["folder"])), None)
        if item is None:
            winutil.beep(error=True)
            self._emit({"type": "shot", "state": "nogame"})
            return
        try:
            image = screenshots.capture_client(hwnd)
            name = screenshots.save_shot(image, self._shots_dir(item))
        except Exception as exc:
            winutil.beep(error=True)
            self._emit({"type": "shot", "state": "failed", "message": str(exc)})
            return
        first = not item.get("thumb")
        if first:
            self._db.update_owned(item["id"], thumb=name)
        winutil.beep()
        self._emit({"type": "shot", "state": "saved", "owned_id": item["id"], "title": item["title"],
                    "name": name, "thumb": first})

    def shot_preview(self, owned_id: int, name: str, full: bool = False, width: int = 320) -> str:
        item = self._db.owned(int(owned_id))
        if not item:
            return ""
        path = self._shots_dir(item) / Path(name).name
        if not path.is_file():
            return ""
        return screenshots.full_uri(path) if full else screenshots.preview_uri(path, max(160, min(int(width), 1280)))

    def set_thumb(self, owned_id: int, name: str | None) -> None:
        item = self._db.owned(int(owned_id))
        if item:
            self._db.update_owned(item["id"], thumb=Path(name).name if name else None)

    def open_shots(self, owned_id: int | None = None, name: str = "") -> None:
        if owned_id:
            item = self._db.owned(int(owned_id))
            folder = self._shots_dir(item) if item else self._shots_root()
        else:
            folder = self._shots_root()
        folder.mkdir(parents=True, exist_ok=True)
        library.open_in_explorer(folder / Path(name).name if name else folder)

    def copy_shot(self, owned_id: int, name: str) -> None:
        item = self._db.owned(int(owned_id))
        path = self._shots_dir(item) / Path(name).name
        winutil.copy_image(path.read_bytes())

    def save_youtube(self, owned_id: int, name: str) -> str:
        """Write the 16:9 cut of one shot to the game's YouTube folder and show it."""
        path = self._shots_dir(self._db.owned(int(owned_id))) / Path(name).name
        data = screenshots.youtube_png(path)
        target = path.parent / "YouTube" / path.name
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(data)
        library.open_in_explorer(target)
        return str(target)

    def delete_shot(self, owned_id: int, name: str) -> None:
        """A shot and its 16:9 cut go to the recycle bin; nothing keeps pointing at them."""
        item = self._db.owned(int(owned_id))
        if item is None:
            raise ValueError("カタログに見つかりません")
        name = Path(name).name
        path = self._shots_dir(item) / name
        for file in (path, path.parent / "YouTube" / name):
            if file.is_file():
                winutil.recycle(file)
        if item.get("thumb") == name:
            left = screenshots.list_shots(path.parent)
            self._db.update_owned(item["id"], thumb=left[-1] if left else None)
        key = self._db.record_key(item)
        if self._db.record(key)["shot"] == name:
            self._db.save_record(key, shot="")

    # ---- programs started together with the games ---------------------------

    def _launch_startup_apps(self) -> dict:
        apps = [a for a in self._db.settings()["startup_apps"] if a.get("enabled")]
        running = winutil.running_programs([a["path"] for a in apps]) if apps else set()
        if any(Path(a["path"]).suffix.lower() == ".ahk" for a in apps):
            scripts = winutil.running_ahk_scripts()
            running |= {a["path"] for a in apps if os.path.normcase(a["path"]) in scripts}
        started, skipped, failed = [], [], []
        for app in apps:
            path = Path(app["path"])
            name = path.stem
            if app["path"] in running:
                skipped.append(name)
                continue
            try:
                if not path.exists():
                    raise FileNotFoundError(self._tr("ファイルが見つかりません"))
                if path.suffix.lower() == ".ahk":
                    # opened by whatever AutoHotkey the person installed (v1 or v2), in its own folder
                    with library.clean_dll_path():
                        os.startfile(str(path), "open", app.get("args") or "", str(path.parent))
                elif path.suffix.lower() in (".lnk", ".bat", ".cmd", ".url"):
                    with library.clean_dll_path():
                        os.startfile(str(path))
                else:
                    library.launch(path, app.get("args") or "")
                started.append(name)
            except OSError as exc:
                if path.suffix.lower() == ".ahk" and getattr(exc, "winerror", None) in (1155, 31):
                    failed.append(f"{name}: " + self._tr("AutoHotkeyがインストールされていません"))
                else:
                    failed.append(f"{name}: {exc}")
            except Exception as exc:
                failed.append(f"{name}: {exc}")
        return {"started": started, "skipped": skipped, "failed": failed}

    def startup_icons(self) -> dict[str, str]:
        """The icon Explorer shows for each program in the start-up set, as data: URIs."""
        icons = {}
        for app in self._db.settings()["startup_apps"]:
            try:
                png = winutil.file_icon(app["path"]) if os.path.exists(app["path"]) else None
            except OSError:
                png = None
            if png:
                icons[app["path"]] = "data:image/png;base64," + base64.b64encode(png).decode()
        return icons

    def launch_startup_apps(self) -> dict:
        return self._launch_startup_apps()
