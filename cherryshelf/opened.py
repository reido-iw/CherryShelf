"""Games that are no program of their own: a web page, a Flash or Scratch file, a Roblox place.

Windows opens them with whatever the person uses for such files, so there is no process to wait for.
What counts as played is the time their window is in front. In a browser the window is shared with
other pages: there the title has to be the game's too. Numbers in a title are ignored, many games
count something up in it."""

import ctypes
import os
import re
import urllib.parse
from ctypes import wintypes
from pathlib import Path

FILES = (".swf", ".sb3", ".sb2", ".sb", ".html", ".htm", ".jar", ".love")
BROWSERS = {"chrome", "msedge", "firefox", "brave", "opera", "opera_gx", "vivaldi", "iexplore", "waterfox", "floorp",
            "librewolf", "zen", "arc", "sleipnir", "chromium", "thorium", "tor", "palemoon", "browser"}
# in front now and then without being the game
_NEVER = {"explorer", "openwith", "searchhost", "searchapp", "searchui", "shellexperiencehost", "startmenuexperiencehost",
          "applicationframehost", "textinputhost", "lockapp", "cherryshelf", "taskmgr", "snippingtool"}
_EMPTY = {"", "about:blank", "untitled", "new tab", "新しいタブ", "無題", "loading"}
SETTLE = 3.5         # seconds in which the page that was just opened gets its final title
LEARN = 10.0         # seconds after a browser came to the front in which its page is still loading
ANY_AFTER = 20.0     # the expected program did not come: whatever is in front then is the game
GIVE_UP = 90.0       # nothing came at all
AWAY = 30 * 60.0     # nobody looked at the page for this long: it is over


def stem(exe: str) -> str:
    return Path(exe).stem.lower() if exe else ""


def web_url(text: str) -> str:
    """The address, when the text is one of a web page; otherwise nothing."""
    text = str(text or "").strip()
    try:
        parts = urllib.parse.urlsplit(text)
    except ValueError:
        return ""
    return text if parts.scheme.lower() in ("http", "https") and parts.hostname and not re.search(r"\s", text) else ""


def write_link(path: Path, url: str) -> None:
    path.write_text(f"[InternetShortcut]\nURL={url}\n", encoding="utf-8")


def read_link(path: Path) -> str:
    try:
        text = path.read_bytes()[:65536].decode("utf-8", "replace")
    except OSError:
        return ""
    found = re.search(r"^URL=(.+)$", text, re.M | re.I)
    return web_url(found.group(1)) if found else ""


def name_of(url: str) -> str:
    """A first guess at the title, from the address alone."""
    parts = urllib.parse.urlsplit(url)
    words = [w for w in urllib.parse.unquote(parts.path).split("/") if w and not w.isdigit()]
    word = re.sub(r"\.(html?|php|aspx?)$", "", words[-1], flags=re.I) if words else ""
    return " ".join(re.sub(r"[-_+]+", " ", word).split()) if word and word.lower() not in ("index", "projects", "games", "game", "play") else parts.hostname or url


def program_for(kind: str) -> str:
    """The program Windows opens this with: ".swf", or "https"."""
    size, buf = wintypes.DWORD(1024), ctypes.create_unicode_buffer(1024)
    try:
        bad = ctypes.WinDLL("shlwapi").AssocQueryStringW(0, 2, kind, "open", buf, ctypes.byref(size))
    except OSError:
        return ""
    return "" if bad else buf.value


def open_it(target: str) -> None:
    """Like a double click. Windows asks which program to use when it knows none."""
    try:
        os.startfile(target)
    except OSError as exc:
        if getattr(exc, "winerror", 0) != 1155:
            raise
        os.startfile(target, "openas")


def plain(title: str) -> str:
    return " ".join(re.sub(r"\d+", " ", title or "").lower().split())


def _is_address(title: str) -> bool:
    """What a browser shows until the page has a title."""
    return bool(re.match(r"(https?://)?[^\s/]+\.[^\s/]+/\S*(\s+[-–—]\s|$)", (title or "").strip()))


def _is_empty(title: str) -> bool:
    return re.split(r"\s+[-–—]\s+", (title or "").strip().lower())[0] in _EMPTY


class Watch:
    """Tells, look by look, whether the game is in front."""

    def __init__(self, title: str, expected: str, url: str = "", ignore=(), before=(), now: float = 0.0):
        self.name, self.expected = plain(title), stem(expected)
        self.roblox = (urllib.parse.urlsplit(url).hostname or "").endswith("roblox.com") if url else False
        self.ignore = _NEVER | {stem(p) for p in ignore}
        self.before = {plain(t) for t in before}  # titles of the pages that were open already
        self.start = self.seen = now
        self.windows: dict[int, dict] = {}  # hwnd -> {"browser", "since", "titles", "last"}
        self.front = 0  # the window that counts right now
        self.seconds, self._last = 0.0, None

    def _adopt(self, hwnd: int, exe: str, now: float) -> bool:
        program = stem(exe)
        if not hwnd or program in self.ignore or not program:
            return False
        if self.roblox and program.startswith("robloxplayer"):
            pass
        elif self.windows:  # a second window of the same player is the game's as well
            if program in BROWSERS or program not in {w["program"] for w in self.windows.values()}:
                return False
        elif self.expected and program != self.expected and now - self.start < ANY_AFTER:
            return False
        self.windows[hwnd] = {"program": program, "browser": program in BROWSERS, "since": now, "titles": set(), "last": ""}
        return True

    def _is_game(self, window: dict, title: str, now: float) -> bool:
        if not window["browser"]:
            return True
        text = plain(title)
        if text in window["titles"] or (len(self.name) > 3 and self.name in text):
            return True
        if _is_empty(title):
            return False
        if now - window["since"] < LEARN:
            changed, window["last"] = window["last"] not in ("", text), text
            if _is_address(title):
                return True
            if text in self.before and not (changed and now - window["since"] < SETTLE):
                # another page, once the game's own has shown itself. Right after the start it is the game's: the
                # page its address was copied from is often still open, under the same title
                return not window["titles"]
            window["titles"].add(text)
            return True
        if not window["titles"] and text == window["last"]:  # the page was open already: that is the one
            window["titles"].add(text)
            return True
        return False

    def look(self, hwnd: int, exe: str, title: str, now: float) -> bool:
        window = self.windows.get(hwnd)
        if window is None and self._adopt(hwnd, exe, now):
            window = self.windows[hwnd]
        here = window is not None and self._is_game(window, title, now)
        if here:
            if self._last is not None:
                self.seconds += min(2.0, max(0.0, now - self._last))  # never the hours the computer slept
            self.seen = now
        self._last, self.front = (now, hwnd) if here else (None, 0)
        return here

    def claim(self, hwnd: int, exe: str, title: str, now: float) -> bool:
        """The person took a picture of this window while the game runs: it is the game, whatever its title says now."""
        program = stem(exe)
        if not hwnd or not program or program in self.ignore or (self.windows and hwnd not in self.windows and program not in BROWSERS):
            return False
        window = self.windows.setdefault(hwnd, {"program": program, "browser": program in BROWSERS, "since": now, "titles": set(), "last": ""})
        if window["browser"] and not _is_empty(title):
            window["titles"].add(plain(title))
        self.front, self.seen = hwnd, now
        return True

    def over(self, alive, now: float) -> bool:
        """alive(hwnd): whether that window still exists."""
        if not self.windows:
            return now - self.start > GIVE_UP
        for hwnd in [h for h in self.windows if not alive(h)]:
            del self.windows[hwnd]
        return not self.windows or now - self.seen > AWAY
