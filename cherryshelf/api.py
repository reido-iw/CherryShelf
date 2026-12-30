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
import sys
import tempfile
import threading
import time
import traceback
import webbrowser
from collections import deque
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote_plus, urlsplit
from urllib.request import Request, urlopen

import webview

from . import app_update
from . import APP_NAME, APP_VERSION, USER_AGENT, backup, df_api, downloader, fa_api, feed, library, names, obs, opened, packs, ruffle, saves, screenshots, sheet, stats, wiki_api, winutil
from .db import Database
from .matcher import variants, Matcher, judge, loose
from .net import install as install_net
from .paths import app_dir, data_dir, default_catalog_dir

install_net()

FEED_CHECK_EVERY = timedelta(hours=20)   # the shared game list is made once a day
LAUNCH_WAIT = 12.0  # seconds the page shows a started game as loading at most (its window ends it earlier)
MARK_AGAIN = 10.0  # seconds before the same mark is sent to Delicious Fruit again
LIKES_AGAIN, LIKES_WITHIN = 2, 30.0  # changes of one like, per seconds
FOLDER_COLORS = ("#d7263d", "#e08a1e", "#3d9a50", "#2f7fd1", "#8a4fd3", "#d14f9a")
NEWS_DAYS = 60                           # games added to DF this recently can be "new"
REVIEW_PAGE = 20
WIKI_CHECK_EVERY = timedelta(hours=6)    # I Wanna Wiki's recent updates, read from GitHub (made there once a day)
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


_FILL_SHOT = r"""
(() => {
  const fill = __FILL__;
  let tries = 0;
  const step = () => {
    const file = document.querySelector('form input[type="file"]'), text = document.getElementById("description");
    if (!file || !text) { if (++tries < 80) setTimeout(step, 250); return; }
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(text, fill.description);
    text.dispatchEvent(new Event("input", { bubbles: true }));
    const bytes = Uint8Array.from(atob(fill.data), (c) => c.charCodeAt(0)), box = new DataTransfer();
    box.items.add(new File([bytes], fill.name, { type: fill.type }));
    file.files = box.files;
    file.dispatchEvent(new Event("change", { bubbles: true }));
    file.scrollIntoView({ behavior: "smooth", block: "center" });
  };
  step();
})();
"""

_FILL_REPORT = r"""
(() => {
  const text = __FILL__;
  let tries = 0;
  const step = () => {
    const box = document.querySelector('form textarea[name="report"]');
    if (!box) { if (++tries < 80) setTimeout(step, 250); return; }
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(box, text);
    box.dispatchEvent(new Event("input", { bubbles: true }));
    box.scrollIntoView({ behavior: "smooth", block: "center" });
  };
  step();
})();
"""


_NATIVE_TEXT = {
    "ja": {},
    "en": {"プログラム": "Programs", "すべてのファイル": "All files", "画像": "Images", "PNG 画像": "PNG image",
           "Delicious Fruit にログイン": "Log in to Delicious Fruit", "新しいタグ": "New tag", "圧縮ファイル": "Archives",
           "Cherry Shelfのバックアップ": "Cherry Shelf backup", "パスワードが必要なファイルです": "needs a password"},
}


def _local_to_utc(stamp: str | None) -> datetime | None:
    """A local time this app stored ("2026-12-21T09:54:45") as an aware UTC datetime."""
    if not stamp:
        return None
    try:
        return datetime.fromisoformat(stamp).astimezone(timezone.utc)
    except ValueError:
        return None


ARCHIVE_HOSTS = (fa_api.ARCHIVE_FILE_HOST, urlsplit(packs.OLD_STORAGE).hostname)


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
        # the game's own clock, from the title bar or else from the file
        self.clock = {"total": row.get("clock_total"), "max": row.get("clock_max") or 0, "last": None}
        self.clock_slots = library.death_slots(game_dir, clock=True)
        self.clock_title = False
        self.played: int | None = None  # seconds of this session by that clock
        # deaths of this session = total at the end - begin. A game seen for the first time may load
        # an old save: its deaths are not from today
        self.begin = None if self.fresh else self.state["total"]
        self.at = self.file_at = self.clock_at = time.monotonic()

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
        shown = library.clock_seconds(stats[1]) if stats else None
        if shown is not None:
            self._look_clock(shown, now)
        if stats and stats != self.stats:
            self.stats = stats
            self._save(deaths=stats[0], game_time=stats[1])
        if now - self.file_at >= 5 and not (self.from_title and self.clock_title):
            self.file_at = now
            self._look_files()

    def _look_files(self) -> None:
        if not self.clock_title:
            self._look_clock_file()
        if not self.from_title:
            self._look_file()

    def _look_clock(self, shown: int, now: float) -> None:
        last, self.clock_title = self.clock["last"], self.clock_title or shown > 0
        if shown == last:
            return
        step = library.clock_step(last, shown, now - self.clock_at)
        self.clock["last"], self.clock_at = shown, now
        if shown:
            self._add_clock(step or 0, max(0, shown - self.clock["max"]) if step is None else step, shown)

    def _look_clock_file(self) -> None:
        slots, before = library.death_slots(self.dir, clock=True), self.clock_slots
        if slots is None or not any(slots) or (slots == before and self.clock["total"] is not None):
            return
        old = before if before and len(before) == len(slots) else [0] * len(slots)
        grown = sum(max(0, new - was) for new, was in zip(slots, old))
        self.clock_slots = slots
        self._add_clock(grown, sum(slots) if self.clock["total"] is None else grown, max(slots))
        self._save()

    def _add_clock(self, played: int, more: int, shown: int) -> None:
        self.played = (self.played or 0) + played
        self.clock["total"] = (self.clock["total"] or 0) + more
        self.clock["max"] = max(self.clock["max"], shown)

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
        if self.clock["total"] is not None:
            changes.update(clock_total=self.clock["total"], clock_max=self.clock["max"])
        if changes:
            self.db.update_owned(self.owned_id, **changes)

    def finish(self) -> None:
        self._look_files()  # what was written while the game closed
        self.state = library.leave_deaths(self.state)
        self._save()

    def session_deaths(self) -> int:
        return max(0, self.state["total"] - self.begin) if self.begin is not None else 0


@lru_cache(maxsize=8192)
def _host(url: str) -> str:
    return re.sub(r"^www\.", "", urlsplit(url).hostname or "")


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
        self._password: dict | None = None  # the question for a password that a download waits for
        self._wiki_lock = threading.Lock()
        self._images: deque = deque(maxlen=4)  # pictures of the web read for copying or saving: (url, bytes)
        self._adds: dict[Path, dict] = {}  # archives unpacked for the dialog that adds games: where to -> the file, its games
        self._updates: dict[str, dict] = {}  # new versions unpacked and waiting for the person's OK
        self._detail_cache: dict[int, dict] = {}
        self._review_cache: dict[int, list] = {}
        self._thumb_fill = False
        self._playing: set[int] = set()  # owned ids of games that run now
        self._closing = False
        self._ruffle_cancel = threading.Event()
        self._flash: dict[int, subprocess.Popen] = {}  # Flash games in the player that comes along: owned id -> its process
        self._opened: dict[int, tuple] = {}  # the ones another program opened (opened.py): their watch, a flag to stop, the thread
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
        self._measuring = False
        self._sheet_lock = threading.Lock()
        self._sheet_timer: threading.Timer | None = None
        self._sheet_games: list[dict] = []  # for the example in its window
        self._db.clears_changed = self._sheet_soon
        packs.use(self._packs_file())
        self._hotkey = screenshots.HotkeyListener(self._on_hotkey)
        if not self._db.settings()["catalog_root"]:
            self._db.save_settings({"catalog_root": str(default_catalog_dir())})

    # ---- plumbing ----------------------------------------------------------

    def _attach(self, window) -> None:
        self._window = window
        self._hotkey.start(self._db.settings()["shot_hotkey"])
        self._overlay.set(self._db.settings()["obs"]["on"])
        self._sheet_soon(60)  # what could not be written last time

    def _emit(self, event: dict) -> None:
        if self._window is not None:
            if event["type"] == "launched" and event["ok"]:
                winutil.on_ui_thread(self._window.native, lambda: winutil.in_front(self._hwnd) or self.save_memory())
            try:
                self._window.evaluate_js(f"window.csEvent && window.csEvent({json.dumps(event, ensure_ascii=False)})")
            except Exception:  # the window may be closing
                pass

    def save_memory(self, minimized: bool = False) -> None:
        """The window went to the back: while a game runs (or nobody can see it) the page needs less memory.
        Called by the window's own events, on its thread."""
        if minimized or self._playing:
            winutil.page_memory(self._window.native, low=True)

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
            "update": self._app_update(),
            "news": sum(1 for e in self._db.get_meta("news") or [] if e["unread"])
            + sum(1 for u in self._game_updates() if u["unread"]),
            "owned_count": len(self._db.list_owned()),
            "reviewed": [int(i) for i in self._db.get_meta("my_reviews") or {}],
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
        if "date_format" in (changes or {}):
            self._sheet_soon()
        return saved

    def choose_folders(self, multiple: bool = True) -> list[str]:
        if self._window is None:
            return []
        result = self._window.create_file_dialog(webview.FileDialog.FOLDER, allow_multiple=bool(multiple))
        return list(result or [])

    def choose_archives(self) -> list[str]:
        if self._window is None:
            return []
        exts = ";".join(f"*{e}" for e in library.ARCHIVE_EXTS)
        return list(self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True, file_types=(
            self._tr("圧縮ファイル") + f" ({exts})",)) or [])

    def choose_files(self) -> list[str]:
        if self._window is None:
            return []
        exts = ";".join(f"*{e}" for e in opened.FILES)
        return list(self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True, file_types=(
            self._tr("exe以外のゲーム") + f" ({exts})",)) or [])

    def choose_program(self) -> str | None:
        if self._window is None:
            return None
        result = self._window.create_file_dialog(
            webview.FileDialog.OPEN, file_types=(
                self._tr("プログラム・スクリプト") + " (*.exe;*.ahk;*.lnk;*.bat;*.cmd)",
                "AutoHotkey (*.ahk)", self._tr("すべてのファイル") + " (*.*)"))
        return result[0] if result else None

    def set_obs_theme(self, color: str) -> None:
        """The accent of the app's theme: the looks for OBS use it until the person picks their own."""
        saved = self._db.settings()["obs"]
        if obs.clean({"theme": color})["theme"] == color != saved["theme"]:
            self._db.save_settings({"obs": {**saved, "theme": color}})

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
            image.thumbnail((2560, 1600), Image.BICUBIC)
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
        for known, data in self._images:
            if known == url:
                return data
        with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=30) as response:
            data = response.read(20 * 1024 * 1024)
        self._images.append((url, data))  # copied, then saved: read once
        return data

    def copy_image(self, url: str) -> None:
        winutil.copy_image(self._image_bytes(url))

    def save_image(self, url: str, name: str) -> str:
        """Straight into the Downloads folder, like a browser does."""
        data = winutil.to_png(self._image_bytes(url))
        folder = winutil.downloads_dir()
        folder.mkdir(parents=True, exist_ok=True)
        stem, n = library.safe_folder_name(name or "screenshot"), 1
        while True:
            path = folder / f"{stem}{f' ({n})' if n > 1 else ''}.png"
            try:
                with open(path, "xb") as file:
                    file.write(data)
                return str(path)
            except FileExistsError:
                n += 1

    # ---- syncing the DF and FA caches -------------------------------------------

    def sync(self, auto: bool = False) -> bool:
        """Bring the game lists up to date from the shared list (feed.py), which one machine makes
        once a day. Nobody's copy reads the lists from Delicious Fruit itself.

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
                    changed += self._read_lists(auto)
                    if not empty:
                        self._find_news()
                    self._emit({"type": "sync", "state": "done", "count": self._db.df_count(),
                                "fa_count": self._db.fa_count(), "auto": auto, "changed": changed})
                except Exception:
                    self._emit({"type": "sync", "state": "failed"})
                    raise
            if auto and self._db.get_meta("df_auth"):  # the own marks, once a day; the button is for the game list alone
                self._refresh_account(quiet=True)

        self._run("sync", work)
        return True

    def _read_lists(self, auto: bool) -> int:
        """The shared lists, when there are newer ones: how many games changed."""
        changed = 0
        try:
            changed = self._read_feed()
        except feed.FeedError:
            traceback.print_exc()
            if self._db.df_count() == 0 or not auto:
                raise
        self._db.set_meta("feed_checked_at", _now())
        self._read_packs()
        return changed

    def _newer_list(self, made_at: str) -> bool:
        return made_at > (self._db.get_meta("feed_at") or "") and \
            feed.to_local(made_at) > (self._db.get_meta("df_synced_at") or "")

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
            raise ValueError("名前を入力してください")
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
                            "date": update["note_date"] or update["updated_at"], "at": update["updated_at"], "note": update["note"], **self._update_versions(item, update),
                            "unread": not update.get("read")})
        return sorted(out, key=lambda u: u["at"], reverse=True)

    @staticmethod
    def _update_versions(item: dict, update: dict) -> dict:
        """The numbers of the installed and the new version ("" when a name does not tell)."""
        return {"old": wiki_api.installed_version(item.get("exe")),
                "new": update.get("version") or wiki_api.new_version(update.get("url") or "", update.get("note") or "", update.get("name") or "")}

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
        self._db.set_meta("feed_at", lists["made_at"])
        made = feed.to_local(lists["made_at"])
        self._db.set_hidden_counts(lists.get("hidden") or {})
        for owned_id, df_id in self._db.now_on_df():
            self._now_on_df(owned_id, df_id)
        self._db.set_meta("fa_synced_at", made)
        self._db.set_meta("df_synced_at", max(made, self._db.get_meta("df_synced_at") or ""))
        if changed:
            self._reset_matchers()
        return changed

    def _packs_file(self) -> Path:
        return data_dir() / "packs.json"

    def _read_packs(self) -> None:
        """The lists of the packs as they are now. What a list has gained is shown for two weeks."""
        try:
            text = feed.fetch_packs()
        except feed.FeedError:
            return
        before = self._pack_games()
        target = self._packs_file()
        files = {target: text}
        try:
            files[target.with_name(feed.OLD_FILES)] = feed.fetch_old_files()
        except feed.FeedError:
            pass  # the ones known so far stay
        for path, content in files.items():
            part = path.with_name(path.name + ".part")
            part.write_text(content, encoding="utf-8")
            part.replace(path)
        packs.use(target)
        paged = {loose(g["title"]): g["df"] for p in packs.every() for part in p["parts"] for t in part["tiers"] for g in t["games"] if g.get("df") and g.get("title")}
        for item in self._db.list_owned():  # a game that no site had when it came
            if not item.get("df_id") and loose(item["title"]) in paged:
                self._now_on_df(item["id"], paged[loose(item["title"])])
        now, day = self._pack_games(), datetime.now().date()
        added = {p: {i if ":" in i else f"df:{i}": at for i, at in games.items() if (day - datetime.fromisoformat(at).date()).days < 14}
                 for p, games in (self._db.get_meta("packs_added") or {}).items()}
        for number, games in now.items():
            if number in before:
                known = {i for i, other in games.items() if not before[number].keys().isdisjoint((i, *other))}  # also one that only got a page since
                added.setdefault(number, {}).update({i: day.isoformat() for i in games.keys() - known})
        self._db.set_meta("packs_added", {p: games for p, games in added.items() if games})

    @staticmethod
    def _pack_games() -> dict[str, dict]:
        """{pack: {key of a game: the keys it had before a site had it}}"""
        return {p["id"]: {packs.ref(g): (*([f"fa:{g['fa']}"] if g.get("fa") else []), *([f"name:{loose(g['title'])}"] if g.get("title") else []))
                          for part in p["parts"] for t in part["tiers"] for g in t["games"]} for p in packs.every()}

    def _now_on_df(self, owned_id: int, df_id: int) -> None:
        """A game that only Fangame Library had when it came has a page on DF now. Its folder stays as it is."""
        item, game = self._db.owned(owned_id), self._db.df_game(df_id)
        if item and game:
            self._db.update_owned(owned_id, df_id=df_id, title=game["name"])
            self._db.move_record(self._db.record_key(item), self._db.record_key({"id": owned_id, "df_id": df_id}))

    # ---- Delicious Fruit ---------------------------------------------------

    def _decorate(self, games: list[dict]) -> list[dict]:
        owned = self._db.owned_df_ids()
        marks = self._db.user_marks([g["id"] for g in games])
        for game in games:
            game["owned"] = game["id"] in owned
            game["marks"] = sorted(marks.get(game["id"], ()))
            hidden = game.pop("hidden_count", None)  # not counted yet: the site's number is too high, so none is shown
            game["rating_count"] = None if hidden is None else max(0, (game.get("rating_count") or 0) - hidden)
            shots = game.pop("fa_screenshots", None) or []
            game["thumb"] = shots[0] if shots else (game.get("df_thumb") or self._other_shot(game["id"]))
            fa_kind = fa_api.link_kind(game.get("fa_url") or "")
            df_kind = fa_api.link_kind(game.get("url") or "")
            game["link"] = "direct" if "direct" in (fa_kind, df_kind) else (fa_kind or df_kind)
            game["link_url"] = self._page_of([game.get("fa_url") or "", game.get("url") or ""]) if game["link"] == "external" else ""
            game["versions"] = game["link"] != "direct" and bool(packs.beside(game["id"]))
            game.pop("fa_tags", None)
            game.pop("df_tags", None)
        return games

    @staticmethod
    def _page_of(urls: list[str]) -> str:
        """Of the addresses of a game without a direct link, the page that is opened."""
        return next((url for url in reversed(urls) if fa_api.link_kind(url) == "external" and url.startswith("http")), "")

    def _other_shot(self, df_id: int | None) -> str:
        """The archive can hold a game more than once: the picture of another copy, as on the game's page."""
        return next((shot for entry in self._db.fa_for_df(df_id) for shot in entry["screenshots"]), "") if df_id else ""

    def df_search(self, filters: dict | None = None, sort: str = "date", direction: str = "desc",
                  page: int = 0) -> dict:
        games, total = self._db.search_df(filters or {}, sort, direction, int(page), 50)
        return {"games": self._decorate(games), "total": total, "page": int(page), "page_size": 50}

    def df_tags(self) -> list[str]:
        """The tags in use, most used first, as DF writes them."""
        names = {n.lower(): n for n in [*self._db.df_tag_names(), *df_api.TAG_NAMES]}
        return [names.get(tag, tag) for tag in self._db.all_tags() if tag not in ("x", "archive")]

    def df_years(self) -> list[int]:
        return self._db.release_years()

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
        detail["on_df"] = [] if detail.get("problem") else detail["screenshots"]  # to see what need not be sent again
        detail["screenshots"] = ([{"url": url, "by": "Fangame Library"} for url in dict.fromkeys(fa_shots)]
                                 or detail["screenshots"])
        detail["date_created"] = detail.get("date_created") or cached.get("date_created") or ""
        detail["release"] = cached.get("release") or ""
        primary = fa_entries[0] if fa_entries else {}
        detail["size"] = primary.get("file_size") or 0
        detail["engine"] = primary.get("engine") or ""
        detail["fa_page"] = primary.get("page_url") or ""
        detail["url_kind"] = fa_api.link_kind(detail.get("url") or "")
        detail["direct_available"] = any(fa_api.link_kind(e["url"]) == "direct" for e in fa_entries) \
            or detail["url_kind"] == "direct"
        detail["link_page"] = not detail["direct_available"] and "external" in (
            detail["url_kind"], *(fa_api.link_kind(e["url"]) for e in fa_entries))
        detail["link_url"] = self._page_of([*(e["url"] for e in fa_entries), detail.get("url") or ""]) if detail["link_page"] else ""
        detail["versions"] = not detail["direct_available"] and bool(packs.beside(game_id))
        detail["owned"] = [{**self._owned_summary(item), "shot_count": len(screenshots.list_shots(self._shots_dir(item)))}
                           for item in self._db.owned_by_df(game_id)]
        if detail.get("owner_comment"):
            liked = set(self._db.get_meta("df_liked") or [])
            detail["owner_comment"] = {**detail["owner_comment"], "liked": detail["owner_comment"].get("id") in liked}
        detail["marks"] = sorted(self._db.user_marks([game_id]).get(game_id, ()))
        detail["draft"] = self._has_draft(game_id)
        detail["logged_in"] = bool(self._db.get_meta("df_auth"))
        return detail

    def df_reviews(self, game_id: int, page: int = 0) -> dict:
        """Reviews most liked first, REVIEW_PAGE at a time (all pages are read once, then cached)."""
        game_id, page = int(game_id), max(0, int(page))
        if game_id not in self._review_cache:
            self._review_cache[game_id] = df_api.fetch_all_reviews(game_id)
            self._db.count_reviews(game_id, len(self._review_cache[game_id]))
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
            raise ValueError("いいねを何度も切り替えすぎです。少し待ってからもう一度押してください")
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

    def _has_draft(self, game_id: int | None) -> bool:
        """An unfinished review: one already taken to DF's page does not count."""
        draft = (self._db.get_meta("review_drafts") or {}).get(str(game_id))
        return bool(draft) and not draft.get("sent")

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
        drafts = self._db.get_meta("review_drafts") or {}
        drafts[str(int(game_id))]["sent"] = True
        self._db.set_meta("review_drafts", drafts)
        self._df_window(df_api.game_page_url(int(game_id)), _FILL_REVIEW.replace("__DRAFT__", json.dumps(drafts[str(int(game_id))], ensure_ascii=False)),
                        self._read_my_reviews)

    def _read_my_reviews(self) -> None:
        """After DF's review page was closed: was it sent?"""
        auth = self._db.get_meta("df_auth") or {}
        if auth.get("id") is None or self._closing:
            return

        def work():
            mine = df_api.fetch_user_reviews(auth["id"])
            self._db.set_meta("my_reviews", {str(r["game_id"]): [r["rating"], r["difficulty"]] for r in mine if r.get("game_id") is not None})
            self._review_cache.clear()
            self._emit({"type": "reviewed"})

        self._run("reviews", work)

    # Pictures and reports are sent the same way as reviews: DF's own form, filled in; its captcha
    # and its button stay with the person.

    def shot_on_df(self, owned_id: int, name: str, description: str = "") -> None:
        """Open DF's upload page for this game with one of the user's screenshots chosen."""
        item = self._db.owned(int(owned_id))
        if not item or not item.get("df_id"):
            raise ValueError("カタログに見つかりません")
        path = self._shots_dir(item) / Path(name).name
        data, kind = screenshots.df_upload(path)
        fill = {"data": base64.b64encode(data).decode(), "type": f"image/{kind}", "description": str(description or "").strip()[:100],
                "name": f"screenshot.{'jpg' if kind == 'jpeg' else kind}"}  # not the file's own name: it is nobody's business
        self._df_window(f"{df_api.SITE}/screenshot/upload/{int(item['df_id'])}", _FILL_SHOT.replace("__FILL__", json.dumps(fill, ensure_ascii=False)))

    def report_on_df(self, game_id: int, text: str) -> None:
        """Open DF's page for reporting a game or suggesting an edit, with the text filled in."""
        text = str(text or "").strip()[:2000]
        if not text:
            raise ValueError("内容を入力してください")
        self._df_window(f"{df_api.SITE}/report/game/{int(game_id)}", _FILL_REPORT.replace("__FILL__", json.dumps(text, ensure_ascii=False)))

    def _df_window(self, url: str, script: str, then=None) -> None:
        # DF keeps its login only in a cookie that ends with the window ("session"), so a new
        # window starts signed out. The tool's own login is handed to the page once.
        token = (self._db.get_meta("df_auth") or {}).get("token") or ""
        window = webview.create_window("Delicious Fruit", url, width=1100, height=860)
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
                if not state.get("filled"):
                    state["filled"] = True
                    window.evaluate_js(script)
            except Exception:
                traceback.print_exc()

        window.events.loaded += loaded
        if then:
            window.events.closed += then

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
                        "counts": {k: len(v) for k, v in lists.items()}, "quiet": quiet})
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
            dated = self._date_clear(game_id, on) if kind == "clear" else ""
            self._db.toggle_user_list(kind, game_id, on)
            self._marks_done[(kind, game_id)] = (on, time.monotonic())
        if queued:
            self._watch_marks(first=30)
        elif held:
            self._send_held_later()
        elif rest:
            self._marks_wake.set()
        return {"marks": sorted(self._db.user_marks([game_id]).get(game_id, ())), "queued": queued, "dated": dated}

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
                            if item["kind"] == "clear" and item["on"]:
                                self._date_clear(item["game_id"], False)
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
        if (extra := self._db.fa_game(packs.extra_files().get(df_id, 0))) and extra["id"] not in {e["id"] for e in tied}:
            tied.append(extra)
        old = packs.old_file(df_id)
        listed = packs.choices().get(f"df:{df_id}") or {}
        links = [entry["url"] for entry in tied] + [game.get("url") or ""] + ([old[0]] if old else [])
        others = packs.beside(df_id)
        if page := "" if any(fa_api.link_kind(url) == "direct" for url in links) else self._page_of(links):
            if not others:
                return {"game": {"id": df_id, "name": game["name"]}, "page": page, "options": []}
        for entry in tied:
            add(entry, 1.0, True)
        for other in others:
            if other.get("fa") and (entry := self._db.fa_game(other["fa"])):
                add({**entry, "title": other["title"], "creator": "" if entry["creator"].lower() in ("unknown", "studio port") else entry["creator"]}, .9, True)
                options[-1].update(version=True, label=other["label"])
        df_matcher = self._matcher("df")

        def free(entry) -> bool:
            # not a file Fangame Library ties to another DF game, nor a title that is another DF game
            if not entry or entry.get("df_id") not in (None, df_id):
                return False
            return not {i for form in variants(entry["title"]) for i in df_matcher.by_norm.get(form, ())} - {df_id}

        for candidate in [] if page else self._matcher("fa").candidates([game["name"]], limit=8):
            entry = self._db.fa_game(candidate["id"])
            if candidate["score"] >= 1 and free(entry):
                add(entry, candidate["score"], False)
        for fa_id in [] if page else self._matcher("fa").extended(game["name"], limit=30):
            entry = self._db.fa_game(fa_id)
            if entry and entry["id"] not in seen and fa_api.link_kind(entry["url"]) and free(entry):
                add(entry, None, False)
                options[-1]["extended"] = True
        if old:
            options.append({"source": "old", "fa_id": None, "title": game["name"], "creator": ", ".join(game["authors"]), "url": old[0],
                            "kind": "direct", "size": old[1], "date": "", "score": None, "linked": True, "page": ""})
        if game.get("url"):
            options.append({"source": "df", "fa_id": None, "title": game["name"], "creator": ", ".join(game["authors"]),
                            "url": game["url"], "kind": fa_api.link_kind(game["url"]), "size": 0, "date": "",
                            "score": None, "linked": True, "page": game["url"]})
        for other in others:  # what only a list links to
            if other.get("url"):
                options.append({"source": "list", "fa_id": None, "title": other["title"], "creator": ", ".join(game["authors"]), "url": other["url"], "kind": fa_api.link_kind(other["url"]),
                                "size": 0, "date": "", "score": None, "linked": True, "newer": bool(listed.get("prefer")), "version": True, "label": other["label"], "page": ""})
        options.sort(key=lambda o: (not o["linked"], not o.get("newer"), bool(o.get("version")), o["kind"] != "direct", -(o["score"] or 0)))
        return {"game": {"id": df_id, "name": game["name"]}, "page": "", "options": options}

    def download_start(self, df_id: int, url: str, title: str = "") -> bool:
        if self._download_lock.locked():
            return False
        if fa_api.link_kind(url) != "direct" and url != (packs.old_file(int(df_id)) or [""])[0]:
            raise ValueError("直接ダウンロードできるリンクではありません")
        df_id = int(df_id)
        game = self._db.df_game(df_id)
        if game is None:
            raise ValueError("Delicious Fruitのゲームが見つかりません")
        self._download_cancel.clear()

        def work():
            with self._download_lock:
                name = game["name"]
                self._emit({"type": "download", "state": "start", "df_id": df_id, "name": name})
                try:
                    owned_id, file_date = self._download_one({"df_id": df_id, "name": name, "url": url, "title": title, "author": ""})
                    self._wiki_after_download(owned_id, file_date, url)
                    self._emit({"type": "download", "state": "done", "df_id": df_id, "name": name, "owned_id": owned_id, "choose": self._to_choose([owned_id])})
                    self.wiki_check(downloaded=True)
                except InterruptedError:
                    self._emit({"type": "download", "state": "cancelled", "df_id": df_id, "name": name})
                except Exception as exc:
                    traceback.print_exc()
                    self._emit({"type": "download", "state": "failed", "df_id": df_id, "name": name, "message": str(exc)})

        self._run("download", work)
        return True

    def _put_download(self, file: dict, work_dir: Path, folder: Path) -> int:
        # Archive files are named by id ("1200.zip"): name the version folder after the title.
        if file["title"] and folder.parent == work_dir and re.fullmatch(r"\d+", folder.name):
            renamed = folder.with_name(library.safe_folder_name(file["title"]))
            folder.rename(renamed)
            folder = renamed
        entry = self._register_one(folder, file["df_id"], self._catalog_root(), "move",
                                   *(() if file["df_id"] else (file["name"], file["author"])))
        if file.get("fa_id"):
            self._db.update_owned(entry["id"], fa_id=file["fa_id"])
        return entry["id"]

    def _ask_password(self, name: str, wrong: bool) -> str:
        """The person's answer, or "" when they do not give one. The download waits for it."""
        ask = {"token": os.urandom(6).hex(), "name": name, "wrong": wrong}
        self._password = {**ask, "text": "", "answered": threading.Event()}
        self._emit({"type": "password", **ask})
        try:
            while not self._password["answered"].wait(.3):
                if self._download_cancel.is_set():
                    self._emit({"type": "password", "token": ask["token"], "gone": True})
                    raise InterruptedError("cancelled")
            return self._password["text"]
        finally:
            self._password = None

    def password_give(self, token: str, text: str) -> None:
        ask = self._password
        if ask and ask["token"] == token:
            ask["text"] = str(text or "").strip()
            ask["answered"].set()

    def password_asked(self) -> dict | None:
        """A question that still waits, for a window that was loaded again meanwhile."""
        return {k: self._password[k] for k in ("token", "name", "wrong")} if self._password else None

    def _unlock(self, file: dict, held, **more) -> tuple[int, datetime | None]:
        """A downloaded archive with a password: asked for until it opens or the person gives up."""
        wrong = False
        while text := self._ask_password(file["name"], wrong):
            self._emit({"type": "download", "state": "unpack", "df_id": file["df_id"], "name": file["name"], **more})
            try:
                folder = downloader.unpack(held.file, held.work, self._download_cancel, [text])
                return self._put_download(file, held.work, folder), held.date
            except library.PasswordNeeded:
                wrong = True
        raise library.PasswordNeeded(str(held))

    def _download_one(self, file: dict, hold: bool = False, **more) -> tuple[int, datetime | None]:
        """Fetch one archive and put the game into the catalog: its id there, and the date of the file.
        hold: one that needs a password is raised with what was downloaded, for _unlock; otherwise it is asked for now."""
        work_dir, game = None, (self._db.df_game(file["df_id"]) if file["df_id"] else None) or {}
        told = [file["url"], file["name"], file["title"], game.get("url") or "", *(e["title"] for e in (self._db.fa_for_df(file["df_id"]) if file["df_id"] else []))]
        try:
            work_dir, folder, file_date = downloader.fetch_and_unpack(
                file["url"], self._staging(), cancel=self._download_cancel, passwords=library.published_passwords(*told), keep=True,
                progress=lambda got, total, speed: self._emit(
                    {"type": "download", "state": "unpack" if got < 0 else "progress", "df_id": file["df_id"], "name": file["name"],
                     "received": got, "total": total, "speed": speed, **more}))
            return self._put_download(file, work_dir, folder), file_date
        except library.PasswordNeeded as held:
            if hold:
                raise
            work_dir = getattr(held, "work", None)
            return self._unlock(file, held, **more)
        finally:
            if work_dir is not None:
                shutil.rmtree(work_dir, ignore_errors=True)
            try:
                self._staging().rmdir()  # only when empty
            except OSError:
                pass

    # many at once: a pack, all games of an author

    def _bulk(self, keys: list[str], again: list[str] | None = None) -> dict:
        """Which of these games ("df:<id>", "fa:<id>": not on DF, "name:<title>": on neither site) are here, come by themselves, or have only a page.
        As in the dialog for one game, a file that merely has the same name is not taken without asking.
        again: games that are here in one version and are wanted in another as well."""
        here, out, have = self._here().keys() - set(again or []), {"files": [], "pages": []}, 0
        keys = [k for k in dict.fromkeys(str(k) for k in keys or []) if re.fullmatch(r"(df|fa):\d+|name:.+", k)]
        nowhere = {packs.ref(g): g["title"] for p in packs.every() for part in p["parts"] for t in part["tiers"] for g in t["games"] if not packs.key(g)}
        games = self._db.df_games_by_id([int(k[3:]) for k in keys if k.startswith("df:")])
        for key in keys:
            if key.startswith("name:"):  # only the older storage can have it
                if key in here:
                    have += 1
                elif key in nowhere and (old := packs.old_file(key)):
                    out["files"].append({"key": key, "df_id": None, "fa_id": None, "name": nowhere[key], "title": nowhere[key], "size": old[1], "author": "", "urls": [old[0]]})
                continue
            number = int(key[3:])
            entry = self._db.fa_game(number) if key.startswith("fa:") else None
            if entry and number in packs.versions():  # another version of a DF game
                df_id, title = packs.versions()[number]
                game = self._db.df_game(df_id)
                if game and f"df:{df_id}" not in here and fa_api.link_kind(entry["url"]) == "direct":
                    out["files"].append({"key": key, "df_id": df_id, "fa_id": None, "name": title, "title": title, "size": entry["file_size"] or 0, "author": "", "urls": [entry["url"]]})
                continue
            game = {"id": None, "name": self._fa_name(entry)} if entry else games.get(number)
            if game is None:
                continue
            if key in here:
                have += 1
                continue
            files, page = self._files_of(game, [entry] if entry else self._db.fa_for_df(number))
            if files:
                author = entry["creator"] if entry and entry["creator"] != "Unknown" else ""
                out["files"].append({"key": key, "df_id": game["id"], "fa_id": number if entry else None, "name": game["name"], "title": files[0][1],
                                     "size": files[0][2] or 0, "author": author, "urls": [f[0] for f in files]})
            else:
                out["pages"].append(self._page_row(game["id"], game["name"], "" if key in packs.private() and page == game.get("url") else page))
        return {**out, "have": have}

    def _here(self, read: dict | None = None) -> dict[str, int]:
        """{key (packs.key) of a game in the catalog: its id there}, and "name:<title>" for those that are not on DF."""
        out, read = {}, read or self._read_for_packs()
        for item in read["owned"]:
            for key in [*([f"fa:{item['fa_id']}"] if item.get("fa_id") else []), f"df:{item['df_id']}" if item.get("df_id") else f"name:{loose(item['title'])}"]:
                out.setdefault(key, item["id"])
        for key, entry in read["fa_only"].items():
            if there := out.get(f"name:{loose(self._fa_name(entry))}"):  # added by hand
                out.setdefault(key, there)
        return out

    def _read_for_packs(self) -> dict:
        """What several steps of one answer look at: read once and handed on."""
        return {"owned": self._db.list_owned(), "fa_only": self._fa_only()}

    def _fa_only(self) -> dict[str, dict]:
        """{"fa:<id>": entry} of the games in the packs that only Fangame Library has."""
        ids = {k for keys in packs.tiers().values() for k in keys if k.startswith("fa:")} | {k for k in packs.twins() if k.startswith("fa:") and int(k[3:]) not in packs.versions()}
        return {k: entry for k in ids if (entry := self._db.fa_game(int(k[3:])))}

    @staticmethod
    def _fa_name(entry: dict) -> str:
        """An entry's title, without the version in it."""
        return re.sub(r"\s+v(?:er)?\.?\s*\d[\d.]*$", "", entry["title"], flags=re.I) or entry["title"]

    def _files_of(self, game: dict, tied: list[dict]) -> tuple[list[tuple], str]:
        """[(address, title, size)] of the files that come by themselves, the best first, and the page there is otherwise."""
        extra = self._db.fa_game(packs.extra_files().get(game["id"], 0)) if game["id"] else None
        links = [(e["url"], e["title"], e["file_size"]) for e in [*tied, *([extra] if extra else [])] if e["url"]]
        files = [f for f in links if fa_api.link_kind(f[0]) == "direct"]
        if old := game["id"] and packs.old_file(game["id"]):
            files.append((old[0], game["name"], old[1]))
        links.append((game.get("url") or "", game["name"], 0))
        if fa_api.link_kind(links[-1][0]) == "direct" and links[-1][0] not in [f[0] for f in files]:
            files.append(links[-1])
        return files, next((f[0] for f in links if str(f[0]).startswith("http")), "")

    @staticmethod
    def _page_row(df_id: int | None, name: str, page: str) -> dict:
        """why: "discord" (the address works only when it is pasted there), "page" or "none"."""
        host = _host(page)
        return {"df_id": df_id, "name": name, "url": page, "why": "discord" if host == "cdn.discordapp.com" else "page" if page else "none", "host": host}

    def _pack_rows(self, read: dict | None = None) -> dict[str, list[dict]]:
        """{pack: the rows (_rows) of its list}. The pack page and the dialog that downloads both count from this."""
        return self._rows({p["id"]: [(f"{p['id']}/{part['name']}/{t['name']}", g) for part in p["parts"] for t in part["tiers"] for g in t["games"]] for p in packs.every()}, read)

    def _author_rows(self, name: str) -> list[dict]:
        """The same for every game of an author, as if they were a pack."""
        choices = packs.choices()
        entries = [choices.get(f"df:{g['id']}") or {"df": g["id"]} for g in self._db.games_by_authors(self._aliases_of([name]))]
        return self._rows({"": [("", e) for e in entries]})[""]

    def _rows(self, lists: dict[str, list[tuple[str, dict]]], read: dict | None = None) -> dict[str, list[dict]]:
        """For lists of (place, entry of packs.py) every entry once, with whether it is here ("owned"), comes by itself ("auto") and the page
        there is otherwise. "url": what a click opens. "tiers": the places in the list where it stands."""
        read = read or self._read_for_packs()
        links, here = self._db.fa_links(), self._here(read)
        here = {**{main: here[other] for other, main in packs.twins().items() if other in here}, **here}
        games = read["games"] if "games" in read else self._db.df_games_by_id({e["df"] for entries in lists.values() for _, e in entries if e.get("df")}, tags=False)
        direct = lambda urls: any(fa_api.link_kind(u) == "direct" for u in urls)
        page = lambda urls: next((u for u in urls if u.startswith("http")), "")
        out = {}
        for which, entries in lists.items():
            rows = {}
            for place, entry in entries:
                key = packs.ref(entry)
                if key in rows:
                    rows[key]["tiers"].append(place)
                    continue
                urls, auto, name, title, about = [entry.get("url") or ""], False, entry.get("title") or "", "", ""
                if key.startswith("df:"):
                    game = games.get(entry["df"])
                    if game is None:
                        continue
                    name, auto = game["name"], bool(packs.old_file(game["id"]) or game["id"] in packs.extra_files())
                    urls = [*links.get(game["id"], ()), "" if entry.get("gone") else game.get("url") or "", *urls]
                elif key.startswith("fa:"):
                    there = read["fa_only"].get(key) or self._db.fa_game(entry["fa"])
                    urls, title, about = [there["url"] if there else "", *urls], self._fa_name(there) if there else "", (there or {}).get("page_url") or ""
                else:
                    auto = bool(packs.old_file(key))
                auto = auto or (not key.startswith("name:") and direct(urls))
                rows[key] = {**self._page_row(entry.get("df"), name, page(urls)), "key": key, "title": title or name, "about": about,
                             "tiers": [place], "auto": auto, "owned": key in here, "owned_id": here.get(key), "versions": bool(entry.get("or"))}
            out[which] = list(rows.values())
        return out

    @staticmethod
    def _to_get(rows: list[dict]) -> dict:
        """What a click on "download" asks for, what is left to do by hand, what nobody can get any more, and what is here and has other versions."""
        todo = [r for r in rows if not r["owned"]]
        return {"keys": [r["key"] for r in todo if r["auto"]], "left": [r["key"] for r in todo if not r["auto"] and r["why"] != "none"],
                "more": [r["key"] for r in rows if r["owned"] and r["versions"]], "gone": [r["key"] for r in todo if not r["auto"] and r["why"] == "none"]}

    def _catalog_room(self) -> int:
        root = self._catalog_root()
        return shutil.disk_usage(next(p for p in (root, *root.parents) if p.exists())).free

    def bulk_plan(self, keys: list[str], tiers: list[str] | None = None, author: str = "") -> dict:
        """tiers: the parts of a pack the keys come from, or author: whose games they are. Then what cannot be downloaded is told from the
        list itself, which also names games that no site has."""
        found, choices = self._bulk(keys), []
        if tiers or author:
            rows = self._author_rows(author) if author else \
                list({r["key"]: r for rows in self._pack_rows().values() for r in rows if not set(tiers).isdisjoint(r["tiers"])}.values())
            left = {r["key"]: r for r in rows if not r["auto"] and not r["owned"]}
            entries = [packs.choices().get(r["key"], {}) for r in rows] if author else \
                [g for p in packs.every() for part in p["parts"] for t in part["tiers"] if f"{p['id']}/{part['name']}/{t['name']}" in tiers for g in t["games"]]
            choices = self._choices(found, entries, {r["key"]: r for r in rows})
            found["pages"] = [r for r in left.values() if r["key"] not in {c["key"] for c in choices}]
            found["have"] = sum(r["owned"] for r in rows)
        return {"count": len(found["files"]), "size": sum(f["size"] for f in found["files"]), "unknown": sum(not f["size"] for f in found["files"]),
                "need": self._room_for(sum(f["size"] for f in found["files"])), "have": found["have"], "pages": found["pages"], "choices": choices,
                "all": len(rows) if tiers or author else len(found["files"]) + found["have"] + len(found["pages"]),
                "free": self._catalog_room(), "busy": self._download_lock.locked()}

    def _choices(self, found: dict, entries: list[dict], rows: dict[str, dict]) -> list[dict]:
        """The games of these entries where another version can be downloaded instead or as well. An option without a key has only a page.
        rows: the list, by key. "apart": the options are games of their own; "counts": to have it is to have the entry.
        Of a game that is here already the other versions can still be had: "have", with "had" at those known to be here."""
        files, here = {f["key"]: f for f in found["files"]}, self._here()
        owned, got, out = lambda key: bool((rows.get(key) or {}).get("owned")), self._versions_here(), []
        listed = {packs.ref(g): g for g in entries if g.get("or")}  # what one list means, another may not
        again = [k for k in listed if owned(k)]
        files.update({f["key"]: f for f in self._bulk(again, again)["files"]})
        for key, entry in listed.items():
            apart, have, url = any(o.get("apart") for o in entry["or"]), owned(key), (rows.get(key) or {}).get("url") or ""
            if key in files:
                file, first = files[key], {"key": key, "size": files[key]["size"], "url": ""}
            elif have or (apart and url):
                file, first = {"name": rows[key]["name"], "df_id": entry.get("df")}, {"key": "", "size": 0, "url": url}
            else:
                continue
            options = [{**first, "label": entry.get("label") or "通常版", "name": file["name"], "df_id": file["df_id"], "counts": True,
                        "done": apart and key in here, "had": key in got}] if first["key"] or url or (apart and key in here) else []
            for other in entry["or"]:
                ref = packs.key(other)
                one, done = self._bulk([ref], [key])["files"] if ref else [], bool(ref) and apart and ref in here
                if one or done or other.get("url"):
                    options.append({"key": one[0]["key"] if one else "", "label": other["label"], "name": other["title"], "size": one[0]["size"] if one else 0, "url": other.get("url") or "",
                                    "df_id": other.get("df") if apart else entry["df"], "counts": not apart or bool(other.get("same")), "done": done, "had": (ref or other.get("url")) in got})
            if len(options) > (0 if have else 1) and not all(o["done"] for o in options):
                out.append({"key": key, "have": have, "name": entry["or"][0]["title"] if apart else file["name"], "apart": apart, "df_id": file["df_id"], "options": options})
        return sorted(out, key=lambda c: c["name"].lower())

    def _versions_here(self) -> set[str]:
        """The versions of the games in the packs that were put into the catalog as such: the key or the address of each."""
        ids = {item["id"] for item in self._db.list_owned()}
        return {which for which, owned_id in (self._db.get_meta("versions_here") or {}).items() if owned_id in ids}

    def version_here(self, which: str, owned_id: int) -> None:
        self._db.set_meta("versions_here", {**(self._db.get_meta("versions_here") or {}), str(which): int(owned_id)})

    @staticmethod
    def _room_for(size: int) -> int:
        """An archive and what comes out of it, and a gigabyte that is always left on the disk."""
        return size * 2 + 1024 ** 3

    def bulk_start(self, keys: list[str], name: str, tiers: list[str] | None = None, again: list[str] | None = None, author: str = "") -> bool:
        """One after the other, never several at the same time: the files come from a site run by volunteers.
        tiers: the parts of a pack (packs.py) that the catalog shows from now on. author: the same for all games of an author."""
        if self._download_lock.locked():
            return False
        files = self._bulk(keys, again)["files"]
        if not files:
            return False
        if tiers:
            self.show_packs(tiers)
        if author:
            self.show_author(author)
        self._download_cancel.clear()

        def work():
            with self._download_lock:
                done, failed, in_a_row, end, came, locked = 0, [], 0, "done", [], []

                def arrived(file, owned_id, file_date, url):
                    self._wiki_after_download(owned_id, file_date, url)
                    came.append(owned_id)
                    self.version_here(file["key"], owned_id)
                for at, file in enumerate(files, 1):
                    more = {"batch": {"name": name, "at": at, "of": len(files)}}
                    if self._catalog_room() < self._room_for(file["size"]):
                        end = "full"
                        break
                    self._emit({"type": "download", "state": "start", "df_id": file["df_id"], "name": file["name"], "total": file["size"], **more})
                    try:
                        for n, url in enumerate(file["urls"], 1):  # another place when the first does not answer
                            try:
                                owned_id, file_date = self._download_one({**file, "url": url}, hold=True, **more)
                                break
                            except (InterruptedError, library.PasswordNeeded):
                                raise
                            except Exception:
                                if n == len(file["urls"]):
                                    raise
                                traceback.print_exc()
                        arrived(file, owned_id, file_date, url)
                        done, in_a_row = done + 1, 0
                        self._emit({"type": "download", "state": "added", "df_id": file["df_id"], "name": file["name"], **more})
                    except InterruptedError:
                        end = "cancelled"
                        break
                    except library.PasswordNeeded as exc:  # asked for at the end: the others do not wait for the answer
                        locked.append(({**file, "url": url}, exc, more))
                    except Exception:
                        traceback.print_exc()
                        failed.append(file["name"])
                        in_a_row += 1
                        if in_a_row == 5:  # no connection, or the site is down
                            end = "failed"
                            break
                    if at < len(files) and self._download_cancel.wait(1):
                        end = "cancelled"
                        break
                for file, held, more in locked:
                    try:
                        if end == "cancelled":
                            raise held
                        arrived(file, *self._unlock(file, held, **more), file["url"])
                        done += 1
                        self._emit({"type": "download", "state": "added", "df_id": file["df_id"], "name": file["name"], **more})
                    except InterruptedError:
                        end = "cancelled"
                    except Exception as exc:
                        failed.append(f"{file['name']}（{self._tr(str(exc))}）" if isinstance(exc, library.PasswordNeeded) else file["name"])
                    finally:
                        shutil.rmtree(held.work, ignore_errors=True)
                self._emit({"type": "download", "state": "batch", "end": end, "name": name, "done": done, "of": len(files), "failed": failed,
                            "choose": self._to_choose(came)})

        self._run("download", work)
        return True

    def _to_choose(self, owned_ids: list[int]) -> list[dict]:
        """New games with several programs in them: which one, or which ones, the person starts is asked."""
        out = []
        for item in filter(None, map(self._db.owned, dict.fromkeys(owned_ids))):
            exes = library.find_exes(Path(item["folder"]), item["title"])
            if len(exes) > 1:
                game = self._db.df_game(item["df_id"]) if item.get("df_id") else None
                out.append({"id": item["id"], "title": game["name"] if game else item["title"], "exes": exes[:20], "now": item["exe"]})
        return out

    def choose_starts(self, owned_id: int, exes: list[str]) -> None:
        """The files the person ticked, the first of them started when nothing is chosen."""
        item = self._owned_or_fail(owned_id)
        there = [e for e in library.find_games(Path(item["folder"]), item["title"]) if e in (exes or [])]
        if there:
            known = {e: p for e, p in self._starts(item)}
            self._save_starts(item, [[e, known.get(e)] for e in there], item["exe"] if item["exe"] in there else there[0])

    def show_packs(self, tiers: list[str], on: bool = True) -> None:
        """Which parts of the packs stand in the catalog among the tags. The tags a game has stay as they are."""
        now, ours = self._packs_shown(), [t for key in tiers or [] for t in packs.under(str(key))]
        self._db.set_meta("catalog_packs", [*now, *(t for t in ours if t not in now)] if on else [t for t in now if t not in ours])

    def show_author(self, name: str, on: bool = True) -> None:
        """The games of an author stand in the catalog like a pack. New ones come to it by themselves."""
        names = {n.casefold() for n in self._aliases_of([str(name)])}
        others = [n for n in self._db.get_meta("author_packs") or [] if n.casefold() not in names]
        self._db.set_meta("author_packs", [*others, str(name)] if on else others)

    def _author_nodes(self) -> list[dict]:
        """The authors shown in the catalog, like packs.nodes. Two names that were joined since are one."""
        out, seen = [], set()
        for name in self._db.get_meta("author_packs") or []:
            names = {n.casefold() for n in self._aliases_of([name])}
            if seen.isdisjoint(names):
                out.append({"key": f"au:{name}", "name": name, "parent": None, "depth": 0, "games": [f"df:{g['id']}" for g in self._db.games_by_authors(self._aliases_of([name]))]})
            seen |= names
        return out

    def _packs_shown(self) -> list[str]:
        """The keys of the tiers, by their names of now."""
        was = {"nhof/Consistency/HoF": "nhof/Consistency/All", "nhof/Consistency/EX": "nhof/Consistency +/All", "vocaloid/Bounties/Bounties": "vocaloid/All/Bounties",
               "avoidance/Main/DLC": "avoidance/DLC/DLC", "vocaloid/Main List/100-90": "vocaloid/All/90-100", "vocaloid/All/100-90": "vocaloid/All/90-100",
               "vocaloid/Main List/60-0": "vocaloid/All/50-59.99", "vocaloid/All/59.99-50": "vocaloid/All/50-59.99",
               **{old: f"vocaloid/All/{n - 5}-{n - .01:.2f}" for n in range(90, 60, -5) for old in (f"vocaloid/Main List/{n}-{n - 5}", f"vocaloid/All/{n - .01:.2f}-{n - 5}")}}
        return list(dict.fromkeys(was.get(t, t) for t in self._db.get_meta("catalog_packs") or []))

    def _catalog_packs(self, items: list[dict]) -> list[dict]:
        """The packs shown in the catalog (packs.nodes), each with its games of the catalog, and how many of the list are here and cleared."""
        nodes = packs.nodes(self._packs_shown()) + self._author_nodes()
        self._db.keep_pack_groups({n["key"]: (n["name"], FOLDER_COLORS[i % len(FOLDER_COLORS)]) for i, n in enumerate(n for n in nodes if not n["parent"])})
        here, fa_only = {}, {loose(self._fa_name(e)): k for k, e in self._fa_only().items()} if nodes else {}
        for item in items:
            key = f"df:{item['df_id']}" if item.get("df_id") else f"fa:{item['fa_id']}" if item.get("fa_id") else fa_only.get(loose(item["title"])) or f"name:{loose(item['title'])}"
            keys = {key, f"fa:{item.get('fa_id')}"}  # the pack may still know it as the game of Fangame Library
            for one in keys | {packs.twins()[k] for k in keys if k in packs.twins()}:
                here.setdefault(one, []).append(item["id"])
        cleared = self._cleared_of({g for n in nodes for g in n["games"]}) if nodes else set()
        return [{**n, "of": len(n["games"]), "have": sum(g in here for g in n["games"]), "cleared": sum(g in cleared for g in n["games"]),
                 "games": [i for g in n["games"] for i in here.get(g, ())]} for n in nodes]

    def _cleared_of(self, keys: set[str], read: dict | None = None) -> set[str]:
        """Those of these games (keys as in packs.tiers) that are cleared, here or on Delicious Fruit."""
        ours, keys = keys, keys | {k for k, main in packs.twins().items() if main in keys}
        records, df_ids = self._db.records(), [int(k[3:]) for k in keys if k.startswith("df:")]
        owned = read["owned"] if read else self._db.list_owned()
        tied = [item["df_id"] for item in owned if item.get("df_id") and item.get("fa_id")]
        done = {k for k, r in records.items() if r.get("cleared_at")} | {f"df:{i}" for i, marks in self._db.user_marks(tied).items() if "clear" in marks}
        out = {k for k in keys if (records.get(k) or {}).get("cleared_at")} | {f"df:{i}" for i, marks in self._db.user_marks(df_ids).items() if "clear" in marks}
        for item in owned:
            if item.get("fa_id") and f"df:{item.get('df_id')}" in done:
                out.add(f"fa:{item['fa_id']}")
            if not item.get("df_id") and (records.get(self._db.record_key(item)) or {}).get("cleared_at"):
                own = {f"fa:{item.get('fa_id')}", f"name:{loose(item['title'])}", *(k for k, e in (read["fa_only"] if read else self._fa_only()).items() if loose(self._fa_name(e)) == loose(item["title"]))}
                out |= own
        return (out | {packs.twins()[k] for k in out if k in packs.twins()}) & ours

    def download_cancel(self) -> None:
        self._download_cancel.set()

    # ---- updates from I Wanna Wiki --------------------------------------------
    # The wiki's list of recently updated games comes from GitHub (feed.py). A catalog game whose
    # wiki entry changed after the game was added (or after the person last dealt with it) gets
    # an update notice. Installing puts the new version next to the old one (which is kept) and
    # copies the save files over, after the person has seen and ticked them.

    def wiki_check(self, downloaded: bool = False) -> bool:
        if not downloaded and not _older_than(self._db.get_meta("wiki_checked_at"), WIKI_CHECK_EVERY):
            return False
        if self._wiki_lock.locked():
            return False

        def work():
            with self._wiki_lock:
                try:
                    recent = feed.fetch_wiki()
                except feed.FeedError as exc:
                    self._emit({"type": "wiki", "state": "failed", "message": str(exc), "quiet": True})
                    return
                older = []
                if recent["all_at"] and (downloaded or not wiki_api.reaches_back(recent["updated"], self._db.get_meta("wiki_seen_at"))):
                    try:  # every update there was: the first time, after a long while, and for a game that just came
                        older = feed.fetch_wiki_all()
                    except feed.FeedError:
                        traceback.print_exc()
                        recent["made_at"] = ""
                new = {g["id"] for g in recent["updated"] + recent["new"]}
                found = self._wiki_apply([g for g in older if g["id"] not in new] + recent["updated"] + recent["new"])
                if recent["made_at"]:
                    self._db.set_meta("wiki_seen_at", recent["made_at"])
                    self._db.set_meta("wiki_at", feed.to_local(recent["made_at"]))
                self._db.set_meta("wiki_checked_at", datetime.now().isoformat(timespec="seconds"))
                self._emit({"type": "wiki", "state": "done", "found": found, "quiet": True, "downloaded": downloaded and bool(found),
                            "pending": len(self._db.get_meta("wiki_updates") or {})})

        self._run("wiki", work)
        return True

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
                version = wiki_api.new_version(game["url"], note["text"], game["name"])
                if version and version == wiki_api.installed_version(row.get("exe")) and seen and seen.date().isoformat() == fa_api.ARCHIVE_START:
                    continue  # the date of that file is only a guess (_wiki_after_download); its number tells
                updates[key] = {"wiki_id": game["id"], "name": game["name"], "url": game["url"],
                                "broken_link": game["broken_link"], "updated_at": game["updated_at"],
                                "note_date": note["date"], "note": note["text"],
                                "page": wiki_api.game_page_url(game["id"]), "version": version}
                found += 1
        self._db.set_meta("wiki_updates", updates)
        return found

    def _wiki_after_download(self, owned_id: int, file_date: datetime | None, url: str = "") -> None:
        """A downloaded copy is only as new as the file on the server, not today: Fangame Library
        keeps the version it once stored. From now on the wiki's entry is compared with that date.
        The list made on GitHub is looked at again; the wiki itself is never asked."""
        host = (urlsplit(url).hostname or "").lower()
        if host in ARCHIVE_HOSTS and (file_date is None or fa_api.MOVED[0] <= file_date.date().isoformat() <= fa_api.MOVED[1]):
            file_date = datetime.fromisoformat(fa_api.ARCHIVE_START).replace(tzinfo=timezone.utc)
        if file_date is None:
            return
        acked = self._db.get_meta("wiki_ack") or {}
        acked[str(int(owned_id))] = file_date.strftime("%Y-%m-%dT%H:%M:%SZ")
        self._db.set_meta("wiki_ack", acked)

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

    def update_prepare(self, owned_id: int, path: str, password: str = "") -> dict:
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
                try:
                    library.extract_archive(source, staged, passwords=[password] if password else None)
                except library.PasswordNeeded:  # the page asks for it and comes again
                    shutil.rmtree(work, ignore_errors=True)
                    return {"locked": True}
                staged = library.extracted_root(staged)
            else:
                raise ValueError("圧縮ファイルかフォルダを選んでください")
            exes = library.find_exes(staged, item["title"])
            if not exes:
                raise ValueError("新しいバージョンの中に exe が見つかりません")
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
            raise ValueError("選んだファイルが見つかりません。もう一度選んでください")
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
            # the other files of the list, as the new version has them
            new = [str(p.relative_to(game_root)) for p in (dest / e for e in library.find_games(dest, item["title"]))]
            same = [next((n for n in new if Path(n).name.lower() == Path(e).name.lower() and n != exe), None)
                    for e, _ in self._starts(item) if e != item["exe"]]
            starts = [[e, None] for e in dict.fromkeys([exe, *same]) if e]
            self._db.update_owned(item["id"], exe=exe, patched=None, disk=None, starts=json.dumps(starts, ensure_ascii=False) if len(starts) > 1 else None)
            self._fit_names_later(item["id"])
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

    def analyze_paths(self, paths: list[str], password: str = "") -> dict:
        """Turn dropped or chosen folders and archives into registration rows for the review screen.
        Archives are unpacked here: add_cancel or register clears that away again."""
        sources, skipped, works, urls = [], [], [], {}  # sources: (folder, name to show, from an archive)
        if not self._adds:  # left behind when the app was closed in the middle
            for left in self._staging().glob("add-*"):
                shutil.rmtree(left, ignore_errors=True)
        for raw in paths or []:
            path, work = Path(raw), None
            url = opened.web_url(raw) or (opened.read_link(path) if path.suffix.lower() == ".url" else "")
            packed = not url and path.is_file() and path.suffix.lower() in library.ARCHIVE_EXTS
            if url or (path.is_file() and path.suffix.lower() in opened.FILES):  # gets a folder of its own
                name = opened.name_of(url) if url else path.stem
                try:
                    self._staging().mkdir(parents=True, exist_ok=True)
                    work = Path(tempfile.mkdtemp(prefix="add-", dir=self._staging()))
                    self._adds[work] = {"file": None if url else path, "games": 1, "single": True}
                    own = work / library.safe_folder_name(name)
                    own.mkdir()
                    if url:
                        opened.write_link(own / f"{own.name}.url", url)
                    else:
                        shutil.copy2(path, own / path.name)
                except OSError as exc:
                    skipped.append({"path": raw, "reason": str(exc)})
                    self.add_cancel([work.name] if work else [])
                    continue
                sources.append((own, name, "link" if url else True))
                urls[str(own)] = url
                works.append(work.name)
                continue
            if not packed and not path.is_dir():
                skipped.append({"path": raw, "reason": "この種類のファイルは追加できません"})
                continue
            if packed:
                try:
                    self._staging().mkdir(parents=True, exist_ok=True)
                    work = Path(tempfile.mkdtemp(prefix="add-", dir=self._staging()))
                    self._adds[work] = {"file": Path(raw), "games": 0}
                    path = work / library.safe_folder_name(path.stem or "game")
                    library.extract_archive(Path(raw), path, passwords=[password] if password else None)
                    path = library.extracted_root(path)
                    named = path.with_name(library.safe_folder_name(Path(raw).stem))  # the archive's name says more than a folder in it
                    if not Path(raw).stem.isdigit() and not named.exists():
                        path = path.rename(named)
                except Exception as exc:
                    traceback.print_exc()
                    locked = isinstance(exc, library.PasswordNeeded)  # the page asks for it and comes again
                    skipped.append({"path": raw, "reason": str(exc) if locked else f"展開できませんでした：{exc}", "locked": locked})
                    self.add_cancel([work.name] if work else [])
                    continue
            kind = library.classify(path)
            if kind == "collection":
                sources += [(member, member.name, packed) for member in library.collection_members(path)]
            elif kind == "game":
                sources.append((path, Path(raw).stem if packed else path.name, packed))
            else:
                skipped.append({"path": raw, "reason": "遊べるファイル（exe・html・swf・sb3など）が見つかりません"})
                self.add_cancel([work.name] if work else [])
                continue
            if work:
                works.append(work.name)
                self._adds[work]["games"] = len(library.collection_members(path)) if kind == "collection" else 1

        matcher = self._matcher("df")
        rows, seen = [], set()
        for source, name, packed in sources:
            key = str(source.resolve()).lower()
            if key in seen:
                continue
            seen.add(key)
            exes = library.find_games(source, source.name)
            queries = list(dict.fromkeys([name, source.name])) + [Path(exe).stem for exe in exes[:3]] + [Path(exe).parent.name for exe in exes[:1]]
            candidates = [self._candidate_info(c) for c in matcher.candidates(queries)]
            url = urls.get(str(source), "")
            known = [self._candidate_info({"id": i, "score": 1.0}) for i in self._df_of_url(url)] if url else []
            if known:
                candidates = known + [c for c in candidates if c["id"] not in {k["id"] for k in known}]
                if name.lower() == opened.urllib.parse.urlsplit(url).hostname:
                    name = known[0]["name"]
            special = packs.other_versions().get(loose(name))  # the file a list links to for a version of its own
            if special and not special["df"] and not known:  # a game of its own that is not on DF
                name, candidates = special["note"], []
            elif special and not known:
                known = [self._candidate_info({"id": special["df"], "score": 1.0})]
                candidates = known + [c for c in candidates if c["id"] != special["df"]]
            status, reason = ("auto", "") if len(known) == 1 else judge(candidates)
            rows.append({
                "source": str(source),
                "name": name,
                "packed": packed is True,
                "single": str(source) in urls,
                "url": url,
                "note": special["note"] if special and special["df"] else "",
                "exes": exes,
                "candidates": candidates,
                "status": status,
                "reason": reason,
                "df_id": candidates[0]["id"] if status != "none" else None,
                "folder_name": library.safe_folder_name(source.name),
            })
        return {"rows": rows, "skipped": skipped, "works": works, "df_count": self._db.df_count()}

    def _df_of_url(self, url: str) -> list[int]:
        """The DF games that lead to this page, however the address is written."""
        parts = opened.urllib.parse.urlsplit(url)
        host, path = parts.hostname.removeprefix("www."), parts.path.rstrip("/")
        on_df = re.match(r"/game/(\d+)", path) if host == "delicious-fruit.com" else None
        if on_df:
            return [int(on_df[1])] if self._db.df_game(int(on_df[1])) else []
        place = re.match(r"/games/(\d+)", path) if host == "roblox.com" else None
        if len(path) < 2:
            path = ""
        text = re.sub(r"([\\%_])", r"\\\1", host + (place.group(0) if place else path))
        ends = ("", "/", "?%", "/?%", "#%") + (("/%",) if place else ())
        found = [i for end in ends for www in ("", "www.") for i in self._db.df_by_url(f"http%://{www}{text}{end}")]
        return list(dict.fromkeys(found))[:6]

    def add_cancel(self, works: list[str]) -> None:
        """Clear away what analyze_paths unpacked (not the archives themselves)."""
        for work in [w for w in self._adds if w.name in (works or [])]:
            self._adds.pop(work, None)
            shutil.rmtree(work, ignore_errors=True)
        try:
            self._staging().rmdir()  # only when empty
        except OSError:
            pass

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

    def register(self, rows: list[dict], mode: str, works: list[str] | None = None) -> bool:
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
                                "total": len(rows), "name": row.get("name") or source.name})
                    try:
                        unpacked = next((w for w in self._adds if library._is_within(source, w)), None)
                        if unpacked and self._adds[unpacked].get("single"):
                            source = self._name_single(source, row)
                        done.append(self._register_one(source, row.get("df_id"), root, "move" if unpacked else mode,
                                                       str(row.get("title") or "").strip(), str(row.get("author") or "").strip()))
                        note, item = str(row.get("note") or "").strip(), self._db.owned(done[-1]["id"])
                        if note and not self._db.record(self._db.record_key(item))["memo"]:
                            self._db.save_record(self._db.record_key(item), memo=note)
                        if unpacked:
                            self._adds[unpacked]["games"] -= 1
                    except Exception as exc:
                        traceback.print_exc()
                        failed.append({"name": row.get("name") or source.name, "reason": str(exc)})
                for work, archive in list(self._adds.items()):
                    if mode == "move" and work.name in (works or []) and not archive["games"] and archive["file"]:  # every game of it is in the catalog
                        try:
                            winutil.recycle(archive["file"])
                        except OSError as exc:
                            failed.append({"name": archive["file"].name, "reason": str(exc)})
                self.add_cancel(works or [])
                self._emit({"type": "register", "state": "done", "done": done, "failed": failed, "choose": self._to_choose([d["id"] for d in done])})

        self._run("register", work)
        return True

    def _name_single(self, source: Path, row: dict) -> Path:
        """The folder made around a single file takes the game's name, so that it becomes the game's folder."""
        game = self._db.df_game(int(row["df_id"])) if row.get("df_id") else None
        name = library.catalog_folder_name(game["name"], game["authors"], bool(self._db.df_namesakes(game["id"]))) if game else \
            self._own_folder_name(str(row.get("title") or "").strip() or source.name, str(row.get("author") or "").strip())
        target = source.with_name(name)
        return source if target == source or target.exists() else source.rename(target)

    def _own_folder_name(self, title: str, author: str) -> str:
        """The folder of a game that is not on DF. One of the same name that DF has keeps its own folder."""
        name = library.safe_folder_name(title)
        there = self._db.owned_by_folder(str(self._catalog_root() / name))
        if there and author and (there["df_id"] or (there["author"] or "") != author):
            name = library.catalog_folder_name(title, [author], True)
        return name

    def _register_one(self, source: Path, df_id, root: Path, mode: str, title: str = "", author: str = "") -> dict:
        """title and author: for a game that is not on DF."""
        game = self._db.df_game(int(df_id)) if df_id else None
        if game:
            folder_name = library.catalog_folder_name(
                game["name"], game["authors"], bool(self._db.df_namesakes(game["id"])))
            title = game["name"]
        else:
            title = title or source.name
            folder_name = self._own_folder_name(title, author)
        if game and not (root / folder_name).exists():
            # the game may be here under a name without the characters it cannot read (names.py)
            plain = names.plain_folder(folder_name)
            for item in self._db.owned_by_df(game["id"]):
                known = Path(item["folder"])
                if known.parent == root and re.fullmatch(re.escape(plain) + r"( \(\d+\))?", known.name):
                    folder_name = known.name
        placed = library.place_game(source, root, folder_name, mode)
        game_root = root / folder_name
        exes = library.find_games(placed, title)
        exe = str((placed / exes[0]).relative_to(game_root)) if exes else None
        existing = self._db.owned_by_folder(str(game_root))
        if existing:
            # Another version of a game already in the catalog: start the newly added one.
            self._db.update_owned(existing["id"], df_id=game["id"] if game else existing["df_id"],
                                  exe=exe or existing["exe"], patched=None, disk=None, **({"starts": None} if exe else {}))
            owned_id = existing["id"]
        else:
            owned_id = self._db.add_owned(game["id"] if game else None, title, str(game_root), exe)
            if author and not game:
                self._db.update_owned(owned_id, author=author)
        self._fit_names_later(owned_id)
        return {"id": owned_id, "title": title, "folder": str(placed)}

    def _fit_names(self, item: dict) -> dict:
        """Take the characters the game cannot read out of its folder and exe names (names.py)."""
        folder = Path(item["folder"])
        if not item.get("exe") or not (folder / item["exe"]).is_file():
            return item
        new_folder, exe = names.fit(folder, item["exe"])
        if new_folder == folder and exe == item["exe"]:
            return item
        self._db.update_owned(item["id"], folder=str(new_folder), exe=exe)
        self._renamed_start(item, item["exe"], exe)
        self._carry_files(folder, new_folder)
        return self._db.owned(item["id"])

    def _fit_names_later(self, owned_id: int) -> None:
        """The same after a game was put in place; in use now, it is done at the first start."""
        try:
            self._fit_names(self._db.owned(owned_id))
        except OSError:
            traceback.print_exc()

    def _carry_files(self, old: Path, new: Path) -> None:
        """Screenshots and saves are kept under the name of the game's folder: they follow a new name."""
        if old.name == new.name:
            return
        keys = [library.safe_folder_name(p.name) for p in (old, new)]
        for base, was, name in ((self._shots_root(), old.name, new.name), (data_dir() / "save-history", *keys),
                                (data_dir() / "game-saves", *keys)):
            source, target = base / was, base / name
            if not source.is_dir():
                continue
            try:
                if target.exists():
                    saves.copy_missing(source, target)
                else:
                    source.rename(target)
            except OSError:
                saves.copy_missing(source, target)  # something in it is open: a copy, the old one stays

    # ---- the catalog -------------------------------------------------------

    def _shots_root(self) -> Path:
        return app_dir() / "Screenshots"

    def _shots_dir(self, item: dict) -> Path:
        return self._shots_root() / Path(item["folder"]).name

    def _owned_summary(self, item: dict) -> dict:
        """The catalog shows the user's own title screenshot. Until there is one, the archive's
        picture (Fangame Library first, then DF) stands in and the page greys it out."""
        folder = Path(item["folder"])
        exe = folder / item["exe"] if item.get("exe") else None
        flash = "" if exe is None or exe.suffix.lower() != ".swf" else "player" if library.flash_player(folder) else \
            "ruffle"
        fa_shots = item.get("fa_screenshots") or []
        stock = fa_shots[0] if fa_shots else (item.get("df_thumb") or self._other_shot(item.get("df_id")))
        own = ""
        if item.get("thumb"):
            own = screenshots.preview_uri(self._shots_dir(item) / item["thumb"])
        return {**{k: v for k, v in item.items() if k not in ("fa_screenshots", "thumb")},
                "starts": [e for e, _ in self._starts(item)],
                "exists": folder.is_dir(), "exe_ok": bool(exe and exe.is_file()),
                "opens": bool(exe and exe.suffix.lower() != ".exe" and not flash), "flash": flash,
                "thumb": own or stock, "thumb_own": bool(own), "thumb_name": item["thumb"] if own else ""}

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
        records, running = self._db.records(), self._running_ids(rows)
        for item in items:
            item["running"] = item["id"] in running
            item["update"] = bool(updates.get(str(item["id"])))
            record = records.get(self._db.record_key(item)) or {}
            # a clear recorded here counts like the one on Delicious Fruit
            own_clear = {"clear"} if record.get("cleared_at") else set()
            item["marks"] = sorted(set(marks.get(item.get("df_id"), ())) | own_clear)
            item["memo"] = bool(record.get("memo"))
            own = (mine.get(str(item["df_id"])) if item.get("df_id") else [record.get("rating"), record.get("difficulty")]) or [None, None]
            item["my_rating"], item["my_difficulty"] = own[0], own[1]
        self._measure()
        shown = self._catalog_packs(items)
        return {"items": items, "packs": shown, "groups": self._db.groups()}

    def _measure(self) -> None:
        """How much room the games take, measured one after the other in the background and kept (owned.disk)."""
        if self._measuring or not any(o["disk"] is None for o in self._db.list_owned()):
            return
        self._measuring = True

        def work():
            try:
                for item in self._db.list_owned():
                    if item["disk"] is None and Path(item["folder"]).is_dir():
                        self._db.update_owned(item["id"], disk=library.folder_size(Path(item["folder"])))
                        time.sleep(0.002)
            finally:
                self._measuring = False
            self._emit({"type": "disk", "sizes": {str(o["id"]): o["disk"] for o in self._db.list_owned()}})

        self._run("measure", work)

    def owned_detail(self, owned_id: int) -> dict | None:
        item = self._db.owned(int(owned_id))
        if item is None:
            return None
        folder = Path(item["folder"])
        result = self._owned_summary(item)
        result["exes"] = library.find_games(folder, item["title"]) if folder.is_dir() else []
        if result["exe"] and result["exe"] not in result["exes"] and result["exe_ok"]:
            result["exes"].insert(0, result["exe"])  # a link stays the game when notes were put beside it
        result["url"] = opened.read_link(folder / item["exe"]) if (item.get("exe") or "").lower().endswith(".url") else ""
        result["readmes"] = library.readme_files(folder) if folder.is_dir() else []
        df = self._db.df_game(item["df_id"]) if item.get("df_id") else None
        if df:
            shots = df.pop("fa_screenshots", []) or []
            df["thumb"] = shots[0] if shots else (df.get("df_thumb") or self._other_shot(df["id"]))
            df["shots"] = shots[:8] or ([df["thumb"]] if df["thumb"] else [])
            # most used first once DF's counts are known (owned_tags reads them), until then as listed
            result["tags_counted"] = df["df_tags"] != [] or df["id"] in self._detail_cache
            df["tags"] = [{"name": name, "count": count} for name, count in df.pop("df_tags")] or \
                [{"name": t, "count": ""} for t in df.pop("fa_tags", None) or [] if t not in ("x", "archive")]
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
        result["draft"] = self._has_draft(item.get("df_id"))
        update = (self._db.get_meta("wiki_updates") or {}).get(str(item["id"]))
        result["update"] = update and {**update, **self._update_versions(item, update)}
        wiki = next((r for r in self._db.owned_wiki() if r["id"] == item["id"]), None)
        result["record"] = self._db.record(self._db.record_key(item))
        mine = (self._db.get_meta("my_reviews") or {}).get(str(item.get("df_id"))) or [None, None]
        result["my_rating"], result["my_difficulty"] = mine[0], mine[1]
        result["wiki_page"] = wiki_api.game_page_url(wiki["wiki_id"]) if wiki else ""
        return result

    def owned_tags(self, owned_id: int) -> list[dict]:
        """The game's tags, most used first. DF is asked once per game; the answer is kept."""
        item = self._db.owned(int(owned_id))
        if not item or not item.get("df_id"):
            return []
        try:
            return self.df_detail(item["df_id"])["tags"]
        except Exception:  # offline: the plain list stays on screen
            return []

    def set_own_score(self, owned_id: int, rating: float | None, difficulty: float | None) -> None:
        """The person's rating and difficulty of a game that is not on DF. They stay on this computer."""
        item = self._owned_or_fail(owned_id)
        if item["df_id"]:
            raise ValueError("Delicious Fruitの作品はレビューで評価します")
        self._db.save_record(self._db.record_key(item),
                             rating=None if rating is None else round(max(0.0, min(float(rating), 10.0)), 1),
                             difficulty=None if difficulty is None else round(max(0.0, min(float(difficulty), 100.0))))

    # A game can come with an easy version beside it: "starts" lists what can be started, in the order the
    # person gave, "exe" and "patched" are the one started last. Everything else works with that one.

    @staticmethod
    def _starts(item: dict) -> list[list]:
        """[[file, patched]], at least the one file of a game that has no list."""
        now = [item["exe"], item.get("patched")] if item.get("exe") else None
        starts = json.loads(item.get("starts") or "[]")
        return [now if e == item["exe"] else [e, p] for e, p in starts] if any(e == item["exe"] for e, _ in starts) else [now] if now else []

    def _save_starts(self, item: dict, starts: list[list], exe: str) -> None:
        self._db.update_owned(item["id"], exe=exe, patched=next(p for e, p in starts if e == exe),
                              starts=json.dumps(starts, ensure_ascii=False) if len(starts) > 1 else None)

    def _use_start(self, item: dict, exe: str) -> dict:
        """The file that is to be started now."""
        starts = self._starts(item)
        if exe == item["exe"] or exe not in [e for e, _ in starts]:
            return item
        self._save_starts(item, starts, exe)
        return self._db.owned(item["id"])

    def _renamed_start(self, item: dict, old: str, new: str) -> None:
        """A file of the list has another name now (names.py, the patch)."""
        if item.get("starts") and old != new:
            folder = Path(self._db.owned(item["id"])["folder"])
            top, now = Path(old).parts[:-1], Path(new).parts[:-1]  # its folders may have been renamed for the others too
            moved = lambda e: new if e == old else e if (folder / e).exists() or Path(e).parts[:len(top)] != top \
                else str(Path(*now, *Path(e).parts[len(top):]))
            self._db.update_owned(item["id"], starts=json.dumps([[moved(e), p] for e, p in self._starts(item)], ensure_ascii=False))

    def set_exe(self, owned_id: int, exe: str, old: str = "") -> None:
        """old: the file of the list this one takes the place of."""
        item = self._db.owned(int(owned_id))
        if item and exe in library.find_games(Path(item["folder"]), item["title"]):
            starts, old = self._starts(item), old or item["exe"]
            if exe in [e for e, _ in starts]:
                return
            starts = [[exe, None] if e == old else [e, p] for e, p in starts] or [[exe, None]]
            self._save_starts(item, starts, exe if old == item["exe"] or not item["exe"] else item["exe"])

    def add_exe(self, owned_id: int, exe: str) -> None:
        item = self._owned_or_fail(owned_id)
        starts = self._starts(item)
        if exe in library.find_games(Path(item["folder"]), item["title"]) and exe not in [e for e, _ in starts]:
            self._save_starts(item, [*starts, [exe, None]], item["exe"] or exe)

    def remove_exe(self, owned_id: int, exe: str) -> None:
        """Out of the list; the file stays."""
        item = self._owned_or_fail(owned_id)
        starts = [[e, p] for e, p in self._starts(item) if e != exe]
        if starts:
            self._save_starts(item, starts, item["exe"] if item["exe"] != exe else starts[0][0])

    def reset_play_record(self, owned_id: int) -> None:
        """Launch count and play time back to zero; the page asks first."""
        if self._db.owned(int(owned_id)) is not None:
            self._db.reset_play_record(int(owned_id))

    def tag_games(self, owned_ids: list[int], group_id: int, on: bool = True) -> None:
        self._db.tag([int(i) for i in owned_ids or []], int(group_id), bool(on))

    def untag_games(self, owned_ids: list[int]) -> None:
        self._db.untag([int(i) for i in owned_ids or []])

    def add_group(self, name: str, color: str, parent: int | None = None) -> int:
        return self._db.add_group((name or "").strip() or self._tr("新しいタグ"), color or "#d7263d",
                                  int(parent) if parent else None)

    def add_set(self, name: str, color: str, folders: list[int] | None = None) -> int:
        return self._db.add_set((name or "").strip() or self._tr("新しいグループ"), color or "#d7263d", [int(f) for f in folders or []])

    def update_group(self, group_id: int, name: str | None = None, color: str | None = None) -> None:
        self._db.update_group(int(group_id), (name or "").strip() or None, color)

    def delete_group(self, group_id: int) -> None:
        self._db.delete_group(int(group_id))

    def place_group(self, group_id: int, parent: int | None, before: int | None = None) -> bool:
        return self._db.place_group(int(group_id), int(parent) if parent else None, int(before) if before else None)

    def _running_ids(self, items) -> set[int]:
        """Games that run now: started here, or from Explorer or before Cherry Shelf was opened again."""
        exes = winutil.running_exes()
        return {i["id"] for i in items if i["id"] in self._playing or (
            any(os.path.normcase(os.path.abspath(os.path.join(i["folder"], e))) in exes for e, _ in self._starts(i)))}

    def _is_running(self, item: dict) -> bool:
        return bool(self._running_ids([item]))

    def show_game(self, owned_id: int) -> dict:
        """Bring a running game to the front."""
        item = self._owned_or_fail(owned_id)
        running = self._is_running(item)
        return {"running": running, "shown": running and self._show_window(item)}

    def _show_window(self, item: dict) -> bool:
        flash = self._flash.get(item["id"])
        if flash:
            return any(winutil.show_window(hwnd) for hwnd in winutil.windows_of(flash.pid))
        live = self._opened.get(item["id"])
        if not live:
            return winutil.show_window_under(item["folder"])
        return any(winutil.show_window(hwnd) for hwnd in reversed(list(live[0].windows)))

    def _end_game(self, item: dict) -> None:
        if item["id"] in self._opened:
            self.stop_opened(item["id"])
            return
        flash = self._flash.get(item["id"])
        if flash:
            for hwnd in winutil.windows_of(flash.pid):
                winutil.close_window(hwnd)  # the player writes the saves when it closes
            try:
                flash.wait(4)
            except subprocess.TimeoutExpired:
                flash.terminate()
            until = time.monotonic() + 6
            while item["id"] in self._flash and time.monotonic() < until:
                time.sleep(0.05)
            return
        player = library.flash_player(Path(item["folder"])) if item["exe"].lower().endswith(".swf") else None
        winutil.end_program(str(player or os.path.join(item["folder"], item["exe"])))
        until = time.monotonic() + 6
        while self._is_running(item):
            if time.monotonic() > until:
                raise OSError("ゲームを終了できませんでした。タスクマネージャーから終了してください")
            time.sleep(0.1)

    def stop_opened(self, owned_id: int) -> None:
        """The person says that the game is over. Its page or player stays open."""
        live = self._opened.get(int(owned_id))
        if live:
            live[1].set()
            live[2].join(3)

    def finish_opened(self) -> None:
        """Cherry Shelf closes: keep what was played until now. The page is told nothing any more: it waits for this."""
        live = list(self._opened.values())
        self._closing = True
        for _watch, stop, _thread in live:
            stop.set()
        for _watch, _stop, thread in live:
            thread.join(2)

    def _open_game(self, item: dict, path: Path, settings: dict) -> dict:
        """A game that another program opens (opened.py)."""
        url = opened.read_link(path) if path.suffix.lower() == ".url" else ""
        if path.suffix.lower() == ".url" and not url:
            raise ValueError("URLが正しくありません")
        if settings["startup_with_game"]:
            self._launch_startup_apps()
        row = next((o for o in self._db.list_owned() if o["id"] == item["id"]), item)
        watch = opened.Watch(row.get("df_name") or item["title"], opened.program_for("https" if url else path.suffix.lower()), url,
                             [a["path"] for a in settings["startup_apps"]] + [sys.executable], winutil.window_titles(), time.monotonic())
        opened.open_it(url or str(path))
        self._db.record_launch(item["id"])
        self._playing.add(item["id"])
        started_at, stop = _now(), threading.Event()
        live = (item, SimpleNamespace(stats=(None, "")))
        self._live.append(live)

        def track():
            told = False
            try:
                while not stop.wait(0.5):
                    now = time.monotonic()
                    watch.look(*screenshots.foreground_window(), now)
                    if not told and (watch.windows or now - watch.start > LAUNCH_WAIT):
                        told = True
                        self._emit({"type": "launched", "owned_id": item["id"], "ok": True, "patched": ""})
                    if watch.over(winutil.is_window, now):
                        break
            except Exception:
                traceback.print_exc()
            seconds = int(watch.seconds)
            self._db.add_play_time(item["id"], seconds)
            self._db.add_play(item, started_at, seconds, 0)
            self._sheet_soon()
            self._playing.discard(item["id"])
            self._live.remove(live)
            self._opened.pop(item["id"], None)
            if not self._closing:
                self._emit({"type": "played", "owned_id": item["id"]})

        thread = threading.Thread(target=track, daemon=True)
        self._opened[item["id"]] = (watch, stop, thread)
        thread.start()
        return {"patched": ""}

    def cancel_ruffle(self) -> None:
        self._ruffle_cancel.set()

    def _play_flash(self, item: dict, path: Path, settings: dict) -> dict:
        """A Flash game in Ruffle (ruffle.py), fetched the first time. The saves lie in the game's folder."""
        own = data_dir() / "ruffle"
        player = ruffle.exe(own)
        if not player.is_file():
            self._ruffle_cancel.clear()
            try:
                player = ruffle.fetch(own, lambda got, total, _speed: self._emit({"type": "ruffle", "got": got, "total": total}), self._ruffle_cancel)
            except InterruptedError:
                return {"cancelled": True}
            except Exception as exc:
                traceback.print_exc()
                raise OSError("Flashの再生に使うRuffleをダウンロードできませんでした。インターネットの接続を確認して、もう一度起動してください") from exc
            finally:
                self._emit({"type": "ruffle", "done": True})
        self._backup_saves(item, "before")
        if settings["startup_with_game"]:
            self._launch_startup_apps()
        with library.clean_dll_path():
            process = subprocess.Popen(ruffle.command(player, path, Path(item["folder"]) / "ruffle-saves", own), cwd=str(path.parent),
                                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                       close_fds=True, creationflags=subprocess.CREATE_NO_WINDOW)
        self._flash[item["id"]] = process
        self._db.record_launch(item["id"])
        self._playing.add(item["id"])
        started, started_at = time.monotonic(), _now()
        live = (item, SimpleNamespace(stats=(None, "")))
        self._live.append(live)

        def track():
            told = False
            while True:
                try:
                    process.wait(1 if told else 0.2)
                    break
                except subprocess.TimeoutExpired:
                    pass
                if not told and (winutil.windows_of(process.pid) or time.monotonic() - started > LAUNCH_WAIT):
                    told = True
                    self._emit({"type": "launched", "owned_id": item["id"], "ok": True, "patched": ""})
            if not told:
                self._emit({"type": "launched", "owned_id": item["id"], "ok": process.returncode == 0, "patched": ""})
            seconds = int(time.monotonic() - started)
            self._db.add_play_time(item["id"], seconds)
            self._db.add_play(item, started_at, seconds, 0)
            self._sheet_soon()
            self._live.remove(live)
            try:
                self._backup_saves(item, "played")
            except Exception:
                traceback.print_exc()
            self._playing.discard(item["id"])
            self._flash.pop(item["id"], None)
            self._emit({"type": "played", "owned_id": item["id"]})

        threading.Thread(target=track, daemon=True).start()
        return {"patched": ""}

    def launch(self, owned_id: int, restart: bool = False, exe: str = "") -> dict:
        item = self._db.owned(int(owned_id))
        if not item or not item.get("exe"):
            raise ValueError("起動するファイルが設定されていません")
        settings = self._db.settings()
        if not Path(item["folder"]).is_dir():
            raise FileNotFoundError("ゲームのフォルダが見つかりません")
        if not exe and not (Path(item["folder"]) / item["exe"]).is_file():
            raise FileNotFoundError(f"ファイルが見つかりません: {item['exe']}")
        if self._is_running(item):  # never twice: both would write the same saves
            if not restart:
                return {"running": True, "shown": self._show_window(item)}
            self._end_game(item)
        if exe:
            item = self._use_start(item, exe)
            if not (Path(item["folder"]) / item["exe"]).is_file():
                raise FileNotFoundError(f"ファイルが見つかりません: {item['exe']}")
        file = Path(item["folder"]) / item["exe"]
        if file.suffix.lower() != ".exe":
            player = library.flash_player(Path(item["folder"])) if file.suffix.lower() == ".swf" else None
            if not player and file.suffix.lower() == ".swf":
                return self._play_flash(item, file, settings)
            if not player:
                return self._open_game(item, file, settings)
        else:
            file = player = None
        try:
            item = self._fit_names(item)
        except OSError:
            traceback.print_exc()
            raise OSError("ゲームが読めない文字がフォルダ名かexe名にありますが、使用中のため変更できませんでした。"
                          "フォルダを開いているアプリを閉じてから、もう一度起動してください")
        exe = player or Path(item["folder"]) / item["exe"]
        place = self._save_place(item)
        if place["ask"]:  # shares its save folder with other games: the person decides once
            return {"ask": place["ask"]}
        self._backup_saves(item, "before")
        note = ""
        if settings["patch_before_launch"] and not item.get("patched") and not player:
            result = self._patch(item, exe, settings)
            exe = Path(result["exe"])
            note = result["message"]
        if settings["startup_with_game"]:
            self._launch_startup_apps()
        own = place["own"] if place["mode"] == "own" else None
        if own is not None:
            own.mkdir(parents=True, exist_ok=True)
        process = library.launch(exe, env={"LOCALAPPDATA": str(own.parent)} if own is not None else None, file=file)
        self._db.record_launch(item["id"])
        self._playing.add(item["id"])
        started, started_at, started_clock = time.monotonic(), _now(), time.time()

        def track():
            counter = DeathCounter(self._db, item["id"], exe.parent)
            live = (item, counter)
            self._live.append(live)
            waiting = True  # the page shows that the game is loading until its window is there

            def arrived(ok=True):
                self._emit({"type": "launched", "owned_id": item["id"], "ok": ok, "patched": note})

            ended = None  # when the started program ended before a window came: maybe it was a launcher
            while True:
                if ended is None:
                    try:
                        process.wait(timeout=0.2 if waiting else 1)
                        if not waiting:
                            break
                        ended = time.monotonic()
                    except subprocess.TimeoutExpired:
                        pass
                else:
                    time.sleep(0.2 if waiting else 1)
                try:
                    titles = winutil.window_titles_under(item["folder"])
                    counter.look(titles)
                except Exception:
                    titles = []
                if waiting and titles:
                    waiting = False
                    arrived()
                elif waiting and ended is not None and (process.returncode or time.monotonic() - ended > 3):
                    arrived(process.returncode == 0)
                    break
                elif waiting and time.monotonic() - started > LAUNCH_WAIT:
                    waiting = False
                    arrived()
                elif ended is not None and not titles and not waiting:
                    break  # the game the launcher opened was closed
            try:
                counter.finish()
            except Exception:
                traceback.print_exc()
            seconds = int(time.monotonic() - started)
            self._db.add_play_time(item["id"], seconds)
            self._db.add_play(item, started_at, seconds, counter.session_deaths(), counter.played)
            self._sheet_soon()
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
                "backups": saves.listing(self._save_history(item)), "keep": saves.KEEP, "running": self._is_running(item)}

    def set_save_mode(self, owned_id: int, mode: str, bring: bool = False) -> None:
        """Give a Studio game a save folder of its own, or let it use the shared one. The saves that
        are there are copied when asked; none is moved or deleted."""
        item = self._owned_or_fail(owned_id)
        if self._is_running(item):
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
        if self._is_running(item):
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

    def stats(self, year: int = 0, mine: bool = False) -> dict:
        out = stats.build(self._db, int(year or 0), mine=(self._db.get_meta("my_reviews") or {}) if mine else None)
        # cleared and played games need not be in the catalog, which has the pictures of the others
        have, shown = {o["df_id"] for o in self._db.list_owned()}, {}
        listed = [*out["cleared"], *out["by_time"], *out["by_deaths"],
                  *(g for day in out["calendar"].values() for g in (*day["clears"], *day["games"]))]
        known = {g["id"]: g for g in self._decorate(list(self._db.df_games_by_id({g["df_id"] for g in listed if g["df_id"]} - have).values()))}
        for game in listed:
            df_id = game["df_id"]
            if df_id and df_id not in have:
                if df_id not in shown:
                    shown[df_id] = known.get(df_id, {}).get("thumb") or ""
                game["thumb"] = shown[df_id]
        return out

    def set_clear_date(self, df_id: int | None, owned_id: int | None, day: str) -> None:
        """The date of a clear, for a game that need not be in the catalog. Empty: no date."""
        if day:
            datetime.strptime(day, "%Y-%m-%d")
        self._db.save_record(f"df:{int(df_id)}" if df_id else f"own:{int(owned_id)}", cleared_at=day or "")

    # ---- packs ---------------------------------------------------------------------------------
    # Lists that come with the program (packs.py), there to be downloaded together.

    def _cards(self, lists: list[list[dict]], read: dict) -> list[list[dict]]:
        """For lists of entries (packs.py) what is shown of each game."""
        owned, records = read["owned"], self._db.records()
        by_key, by_title = {}, {}
        for o in owned:
            by_key.setdefault(f"df:{o['df_id']}" if o.get("df_id") else f"fa:{o.get('fa_id')}", o)
            if o.get("df_id") and o.get("fa_id"):
                by_key.setdefault(f"fa:{o['fa_id']}", o)
            if not o.get("df_id"):
                by_title.setdefault(loose(o["title"]), o)
        known = read["games"] = self._db.df_games_by_id({e["df"] for entries in lists for e in entries if e.get("df")}, tags=False)
        self._decorate(list(known.values()))
        fa_only, out = read["fa_only"], []
        for entries in lists:
            games = {}
            for entry in entries:
                key, df_id = packs.ref(entry), entry.get("df")
                if key in games:
                    continue
                there = fa_only.get(key) or {}
                name = known.get(df_id, {}).get("name") or (self._fa_name(there) if there else entry.get("title") or "?")
                item = by_key.get(key) or (None if df_id else by_title.get(loose(name)))
                record = records.get(self._db.record_key(item) if item else key) or {}
                game = known.get(df_id) or {}
                mine = game if df_id else record
                games[key] = {"key": key, "df_id": df_id, "owned_id": (item or {}).get("id"), "title": name,
                              "authors": game.get("authors") or ([there["creator"]] if there.get("creator", "Unknown") != "Unknown" else []),
                              "thumb": game.get("thumb") or next(iter(there.get("screenshots") or []), ""), "page": there.get("page_url") or "",
                              "rating": mine.get("rating"), "difficulty": mine.get("difficulty"), "date": record.get("cleared_at") or "",
                              "marks": sorted({*game.get("marks", ()), *(["clear"] if record.get("cleared_at") else [])})}
            out.append(list(games.values()))
        return out

    def packs(self) -> list[dict]:
        """Every game of a list has a card, also one that no site has."""
        tiers = [t for p in packs.every() for part in p["parts"] for t in part["tiers"]]
        read = self._read_for_packs()
        cards = iter(self._cards([t["games"] for t in tiers], read))  # leaves the games of the lists in read
        rows, added, shown = self._pack_rows(read), self._db.get_meta("packs_added") or {}, set(self._packs_shown())
        cleared, out = self._cleared_of({k for keys in packs.tiers().values() for k in keys}, read), []
        for p in packs.every():
            mine, parts = rows[p["id"]], []
            by_key = {r["key"]: r for r in mine}
            for part in p["parts"]:
                made = []
                for t in part["tiers"]:
                    key = f"{p['id']}/{part['name']}/{t['name']}"
                    there = [r for r in mine if key in r["tiers"]]
                    games = next(cards)
                    for g in games:  # the row knows more: another version that counts as the game, and the page of one that no site has
                        row = by_key.get(g["key"]) or {}
                        g["owned_id"] = g["owned_id"] or row.get("owned_id")
                        if g["key"] in cleared and "clear" not in g["marks"]:
                            g["marks"] = sorted([*g["marks"], "clear"])
                        if not g["df_id"]:
                            g.update(url=row.get("url") or "", why=row.get("why") or "none")
                    made.append({"name": t["name"], "key": key, "games": games, "of": len(there), "shown": key in shown, **self._to_get(there)})
                keys = {t["key"] for t in made}
                parts.append({"name": part["name"], "tiers": made, "of": sum(not keys.isdisjoint(r["tiers"]) for r in mine)})
            new = {i if ":" in i else f"df:{i}" for i in added.get(p["id"], {})}
            out.append({"id": p["id"], "name": p["name"], "short": p["short"], "page": p["page"], "parts": parts,
                        "of": len(mine), "have": sum(r["owned"] for r in mine), "cleared": sum(r["key"] in cleared for r in mine), "added": [r["name"] for r in mine if r["key"] in new]})
        return out

    def packs_seen(self, pack_id: str) -> None:
        """The person looked at the pack: what is new in it is not told again."""
        added = self._db.get_meta("packs_added") or {}
        if added.pop(str(pack_id), None):
            self._db.set_meta("packs_added", added)

    # ---- the clears in a Google spreadsheet (sheet.py) -----------------------------------

    def _sheet_config(self) -> dict:
        config = self._db.settings()["sheet"]
        if not config["key"] or not config["app"]:
            config = self._db.save_settings({"sheet": {**config, **sheet.keys()}})["sheet"]
        return config

    def _sheet_set(self, **changes) -> dict:
        return self._db.save_settings({"sheet": {**self._db.settings()["sheet"], **changes}})["sheet"]

    def _sheet_sent(self) -> dict:
        """What was written last: where the columns were ("cols"), a digest of each row ("rows")."""
        sent = self._db.get_meta("sheet_sent") or {}
        if sent.get("heads") and "cols" not in sent:  # by the first form of the script: the same columns, by letter
            config = self._sheet_config()
            sent = {**sent, "cols": sheet.placed(config), "place": [config["tab"], config["head"]]}
            del sent["heads"]
            self._db.set_meta("sheet_sent", sent)
        return sent

    def sheet_state(self) -> dict:
        config, sent = self._sheet_config(), self._sheet_sent()
        self._sheet_games = stats.build(self._db)["cleared"]
        return {"config": config, "fields": sheet.FIELDS, "sorts": sheet.SORTS, "script": sheet.script(config), "at": sent.get("at") or "",
                "count": len(sent.get("rows") or {}), "error": sent.get("error") or "", "old": bool(config["url"]) and sent.get("v") != sheet.VERSION}

    def sheet_connect(self, url: str) -> dict:
        """Ask the script in the spreadsheet for its name. Nothing is written yet."""
        config = {**self._sheet_config(), "url": str(url or "").strip()}
        found = sheet.check(config)
        self._sheet_set(url=config["url"], name=found.get("name") or "", link=found.get("link") or "", on=False)
        self._db.set_meta("sheet_sent", {"v": sheet.VERSION})
        return {**self.sheet_state(), "tabs": found.get("tabs") or []}

    def sheet_renewed(self) -> dict:
        """The code in the spreadsheet was replaced by the new one: look whether it answers."""
        found = sheet.check(self._sheet_config())
        self._db.set_meta("sheet_sent", {**self._sheet_sent(), "v": sheet.VERSION, "error": ""})
        return {**self.sheet_state(), "tabs": found.get("tabs") or []}

    def sheet_leave(self) -> None:
        self._sheet_set(url="", on=False)
        self._db.set_meta("sheet_sent", None)

    def sheet_preview(self, changes: dict) -> list[dict]:
        """The first rows as they would be written, {column: text}; a link is [text, address]."""
        config, settings = sheet.clean({**self._sheet_config(), **(changes or {})}), self._db.settings()
        dated = [g for g in self._sheet_games if g["date"]]  # they have more to show
        lines = sheet.rows(config, dated if len(dated) > 3 else self._sheet_games, self._db.get_meta("my_reviews") or {}, settings["date_format"])
        names = [c["key"] for c in sheet.fields(config)]
        return [{"id": line[0], **dict(zip(names, line[2]))} for line in lines[:4]]

    def sheet_save(self, changes: dict) -> dict:
        """Keep the choices of the window and write every clear once."""
        self._sheet_sent()  # knows the columns by the choices made so far
        allowed = {k: v for k, v in (changes or {}).items() if k in ("on", "tab", "head", "sort", "up", "undated", "nodf", "columns")}
        self._sheet_set(**sheet.checked({**self._sheet_config(), **allowed}))
        return self._sheet_send(everything=True)

    def _sheet_soon(self, delay: float = 20) -> None:
        """Something changed: written a little later, together with what else changes until then."""
        if not self._db.settings()["sheet"]["on"]:
            return
        if self._sheet_timer:
            self._sheet_timer.cancel()
        self._sheet_timer = threading.Timer(delay, self._sheet_quietly)
        self._sheet_timer.daemon = True
        self._sheet_timer.start()

    def _sheet_quietly(self) -> None:
        if not self._db.settings()["sheet"]["on"]:
            return
        known = (self._db.get_meta("sheet_sent") or {}).get("error")
        try:
            self._sheet_send()
        except sheet.SheetOffline:
            self._sheet_soon(600)
        except sheet.SheetError as exc:
            if str(exc) != known:  # said once, not after every change
                self._emit({"type": "error", "message": f"スプレッドシートに書き込めませんでした: {exc}"})
        except Exception:
            traceback.print_exc()

    def _sheet_send(self, everything: bool = False) -> dict:
        """Write the clears that changed since the last time, or all of them."""
        with self._sheet_lock:
            config, sent, dates = self._sheet_config(), self._sheet_sent(), self._db.settings()["date_format"]
            place, same = [config["tab"], config["head"]], sent.get("layout") == sheet.layout(config, dates)
            before = sent.get("rows") or {} if same else {}
            lines = sheet.rows(config, stats.build(self._db)["cleared"], self._db.get_meta("my_reviews") or {}, dates)
            now = {line[0]: sheet.digest(line) for line in lines}
            changed = [line for line in lines if everything or before.get(line[0]) != now[line[0]]]
            if not changed and not everything:
                return {"added": 0, "written": 0}
            was = sent.get("cols") or [] if sent.get("place") == place else []
            try:
                out = sheet.write(config, changed, [line[0] for line in lines], was, not same)
            except sheet.SheetError as exc:
                self._db.set_meta("sheet_sent", {**sent, "error": str(exc)})
                raise
            config = self._sheet_set(name=out.get("name") or config["name"], link=out.get("link") or config["link"], columns=sheet.found(config, out))
            self._db.set_meta("sheet_sent", {"v": sheet.VERSION, "layout": sheet.layout(config, dates), "place": place, "cols": sheet.placed(config), "rows": {**before, **now},
                                             "at": datetime.now().isoformat(timespec="seconds"), "error": ""})
            return {"added": out.get("added", 0), "written": out.get("written", 0)}

    def _date_clear(self, game_id: int, on: bool) -> str:
        """A game marked as cleared here was cleared today, unless its record says otherwise: without a date it
        would be missing in the diary. Taking the mark off takes such a date with it, but nothing the user wrote."""
        key, today = f"df:{game_id}", datetime.now().strftime("%Y-%m-%d")
        record, dates = self._db.record(key), self._db.get_meta("mark_dates") or {}
        if on:
            if record["cleared_at"] or game_id in self._db.cleared_ids():
                return ""
            self._db.save_record(key, cleared_at=today)
            self._db.set_meta("mark_dates", {**dates, str(game_id): today})
            return today
        given = dates.pop(str(game_id), None)
        if given:
            self._db.set_meta("mark_dates", dates)
            if record["cleared_at"] == given and record["deaths"] is None and not (record["time"] or record["video"] or record["shot"]):
                self._db.save_record(key, cleared_at="")
        return ""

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
                    raise ValueError("動画のURLは http:// か https:// で始まるものを入力してください")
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
        rows = self._author_rows(name)
        items, cleared = {r["df_id"]: r["owned_id"] for r in rows}, self._cleared_of({r["key"] for r in rows})
        for game in games:
            game["owned_id"] = items.get(game["id"])
            game["owned"] = game["owned_id"] is not None
            if f"df:{game['id']}" in cleared and "clear" not in game["marks"]:
                game["marks"].append("clear")
        followed, folded = {n.casefold() for n in self._follows()["authors"]}, {n.casefold() for n in names}
        return {"name": name, "names": names, "games": games, "following": name.casefold() in followed, "get": self._to_get(rows),
                "shown": any(n.casefold() in folded for n in self._db.get_meta("author_packs") or [])}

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
        self._renamed_start(item, item["exe"], rel)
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
        target = self._rename_folder(folder, name)
        self._db.update_owned(item["id"], df_id=int(df_id) if df_id else None, title=title, folder=str(target))
        self._fit_names_later(item["id"])
        self._db.move_record(self._db.record_key(item), self._db.record_key({"id": item["id"], "df_id": df_id}))
        return self.owned_detail(item["id"])

    def set_own_info(self, owned_id: int, title: str, author: str) -> None:
        """Title and author of a game that is not on DF. Its folder takes the title."""
        item, title, author = self._owned_or_fail(owned_id), str(title or "").strip(), str(author or "").strip()
        if item["df_id"] or not title:
            raise ValueError("作品名を入力してください")
        folder = Path(item["folder"])
        target = folder if title == item["title"] else self._rename_folder(folder, self._own_folder_name(title, author))
        self._db.update_owned(item["id"], title=title, author=author, folder=str(target))
        self._fit_names_later(item["id"])

    def _rename_folder(self, folder: Path, name: str) -> Path:
        target = folder.with_name(name)
        if target != folder and folder.is_dir():
            if target.exists():
                raise ValueError(f"同じ名前のフォルダがすでにあります: {target}")
            folder.rename(target)
            self._carry_files(folder, target)
            return target
        return folder

    def recycle_games(self, owned_ids: list[int]) -> None:
        """Move the folders of catalog games to the recycle bin and take the games out of the catalog.
        Their saves are backed up first, like before a start."""
        items = [self._owned_or_fail(i) for i in owned_ids or []]
        others = [Path(o["folder"]) for o in self._db.list_owned() if o["id"] not in {i["id"] for i in items}]
        for item in items:
            self.stop_opened(item["id"])
            folder = Path(item["folder"])
            if self._is_running(item) or (folder.is_dir() and winutil.window_titles_under(str(folder))):
                raise ValueError("ゲームが起動しています。終了してからやり直してください")
            keep = [app_dir(), data_dir(), self._catalog_root(), *others]
            if folder.is_dir() and any(library._is_within(path, folder) for path in keep):
                raise ValueError(f"ほかのファイルも入っているフォルダなので、ごみ箱に入れられません: {folder}")
        for item in items:
            if Path(item["folder"]).is_dir():
                try:
                    self._backup_saves(item, "recycle")
                except Exception:
                    traceback.print_exc()
                winutil.recycle(item["folder"])
            self._db.remove_owned(item["id"])

    def folders_state(self) -> dict[str, list[bool]]:
        """{id: [folder is there, exe is there, game runs]}: asked when the window comes back to the front."""
        items = self._db.list_owned()
        running = self._running_ids(items)
        return {str(o["id"]): [Path(o["folder"]).is_dir(), bool(o["exe"]) and (Path(o["folder"]) / o["exe"]).is_file(),
                               o["id"] in running] for o in items}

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
        hwnd, exe, title = screenshots.foreground_window()
        item = next((o for o in self._db.list_owned() if screenshots.is_under(exe, o["folder"])), None)
        if item is None:
            flash = next((i for i, process in list(self._flash.items()) if hwnd in winutil.windows_of(process.pid)), None)
            item = self._db.owned(flash) if flash else None
        area = hwnd
        if item is None:  # opened by another program: the one whose page is in front, else the one started last
            running = list(self._opened.items())[::-1]
            mine = next((i for i, (watch, *_) in running if watch.front == hwnd), None) or \
                next((i for i, (watch, *_) in running if watch.claim(hwnd, exe, title, time.monotonic())), None)
            item, area = self._db.owned(mine) if mine else None, screenshots.page_window(hwnd)
        if item is None:
            winutil.beep(error=True)
            self._emit({"type": "shot", "state": "nogame"})
            return
        try:
            image = screenshots.capture_client(area)
            if screenshots.is_turbowarp(exe, title):
                image = screenshots.stage_only(image)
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

    def choose_shots(self) -> list[str]:
        if self._window is None:
            return []
        kinds = ";".join(f"*{e}" for e in screenshots.IMPORTS)
        return list(self._window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True, file_types=(self._tr("画像") + f" ({kinds})",)) or [])

    def import_shots(self, owned_id: int, paths: list[str]) -> dict:
        """Pictures from elsewhere become screenshots of the game. The originals stay where they are."""
        item, done, failed = self._owned_or_fail(owned_id), [], []
        for path in map(Path, paths or []):
            try:
                done.append(screenshots.import_shot(path, self._shots_dir(item)))
            except (OSError, ValueError):
                failed.append(path.name)
        if done and not item.get("thumb"):
            self._db.update_owned(item["id"], thumb=done[0])
        return {"added": len(done), "failed": failed}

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

    def save_youtube(self, owned_id: int, name: str, frame: list[float] | None = None) -> str:
        """Write the 16:9 cut (screenshots.crop_16x9) of one shot to the game's YouTube folder and show it."""
        path = self._shots_dir(self._db.owned(int(owned_id))) / Path(name).name
        data = screenshots.youtube_png(path, frame)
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
