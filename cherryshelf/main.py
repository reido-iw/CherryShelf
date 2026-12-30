"""Start the Cherry Shelf window."""

import hashlib
import http.client
import json
import shutil
import socket
import sys
import urllib.request
from importlib.util import find_spec

import bottle
import webview
from webview.dom import DOMEventHandler

from . import APP_NAME, winutil
from .api import Api
from .paths import data_dir, ui_dir

PAGE_PORT = 42001  # pywebview's own default; the page's settings are stored under it


def own_api() -> type:
    """The class behind the page. Whoever has an extension of their own (admin.py, not part of the project) gets that one."""
    if find_spec("cherryshelf.admin") is None:
        return Api
    from .admin import Api as more
    return more


def _on_drop(api: Api, event: dict) -> None:
    files = (event.get("dataTransfer") or {}).get("files") or []
    paths = [item.get("pywebviewFullPath") for item in files if item.get("pywebviewFullPath")]
    if paths:
        api._emit({"type": "drop", "paths": paths})


def _bind(window, api: Api) -> None:
    # Only the drop goes to Python (that is where the full paths are added). dragover fires
    # every few milliseconds while dragging; sending each one over the bridge froze the
    # window, so the page itself accepts file drags (see initInput in app.js).
    window.dom.document.events.drop += DOMEventHandler(lambda e: _on_drop(api, e), False, False)


def _placement_file():
    return data_dir() / "window.json"


def _load_placement() -> dict | None:
    try:
        saved = json.loads(_placement_file().read_text(encoding="utf-8"))
        return saved if all(isinstance(saved.get(k), int) for k in ("x", "y", "w", "h")) else None
    except (OSError, ValueError, AttributeError):
        return None


def save_placement(window) -> None:
    """Remember where the window was, to open it there next time."""
    try:
        place = winutil.get_placement(winutil.hwnd_of(window.native))
        if place["w"] > 200 and place["h"] > 200:
            _placement_file().write_text(json.dumps(place), encoding="utf-8")
    except Exception:
        pass


def _before_show(window, saved: dict | None) -> None:
    hwnd = winutil.hwnd_of(window.native)
    winutil.enable_taskbar_minimize(hwnd)
    if saved and winutil.rect_on_screen(saved["x"], saved["y"], saved["w"], saved["h"]):
        winutil.set_window_rect(hwnd, saved["x"], saved["y"], max(saved["w"], 960), max(saved["h"], 620))
    # first run, or closed while maximized: open maximized (inside the taskbar's work area)
    if saved is None or saved.get("max"):
        winutil.maximize(window.native)


def _watch_front(window, api: Api) -> None:
    window.native.Deactivate += lambda *_: api.save_memory()
    window.native.Activated += lambda *_: winutil.page_memory(window.native, low=False)


def _ui_bg() -> str:
    try:
        color = json.loads((data_dir() / "ui.json").read_text(encoding="utf-8")).get("bg", "")
        return color if isinstance(color, str) and len(color) == 7 and color.startswith("#") else "#1d1013"
    except (OSError, ValueError, AttributeError):
        return "#1d1013"


def _no_cache_static_files() -> None:
    """Make the page files uncacheable.

    pywebview sets "Cache-Control: no-store" on bottle's global response and then returns
    bottle.static_file(), which is a new response without those headers. WebView2 then kept
    index.html / app.js / style.css by their Last-Modified date and showed the old screen
    after an update. Here the headers are put on the response that is actually sent."""
    original = bottle.static_file

    def static_file(*args, **kwargs):
        response = original(*args, **kwargs)
        response.set_header("Cache-Control", "no-cache, no-store, must-revalidate")
        response.set_header("Pragma", "no-cache")
        response.set_header("Expires", "0")
        return response

    bottle.static_file = static_file


def _drop_stale_page_cache() -> None:
    """When the page files changed since the last start, empty WebView2's file caches.

    Only the caches go: the login (cookies) and the page's settings (local storage) stay."""
    digest = hashlib.sha1()
    for path in sorted(ui_dir().rglob("*")):
        if path.is_file():
            digest.update(path.relative_to(ui_dir()).as_posix().encode())
            digest.update(path.read_bytes())
    stamp = data_dir() / "ui-stamp.txt"
    current = digest.hexdigest()
    try:
        if stamp.read_text(encoding="utf-8").strip() == current:
            return
    except OSError:
        pass
    profile = data_dir() / "webview" / "EBWebView" / "Default"
    for name in ("Cache", "Code Cache"):
        shutil.rmtree(profile / name, ignore_errors=True)
    try:
        stamp.write_text(current, encoding="utf-8")
    except OSError:
        pass


def _is_free(port: int) -> bool:
    with socket.socket() as sock:
        try:
            sock.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def _same_pages(port: int) -> bool:
    """Whether the program on that port serves exactly our page files."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        for path in sorted(p for p in ui_dir().iterdir() if p.suffix in (".html", ".js", ".css")):
            with opener.open(f"http://127.0.0.1:{port}/{path.name}", timeout=2) as answer:
                if answer.read() != path.read_bytes():
                    return False
        return True
    except (OSError, ValueError, http.client.HTTPException):
        return False


def _page_port() -> int:
    """The port for the page. Normally always the same one: the page's settings belong to it.

    Windows lets two programs listen on one port, so with two different Cherry Shelf versions
    open, the second showed the first one's pages. Only then another port is used. A folder that
    is started for the first time like that keeps its port, so that its settings stay too."""
    note = data_dir() / "port.txt"
    try:
        port = int(note.read_text(encoding="utf-8"))
        port = port if PAGE_PORT <= port < PAGE_PORT + 50 else PAGE_PORT
    except (OSError, ValueError):
        port = PAGE_PORT
    if _is_free(port) or _same_pages(port):
        return port
    other = next((n for n in range(PAGE_PORT + 1, PAGE_PORT + 50) if n != port and _is_free(n)), port)
    if not (data_dir() / "webview").exists():
        try:
            note.write_text(str(other), encoding="utf-8")
        except OSError:
            pass
    return other


def main() -> int:
    _no_cache_static_files()
    _drop_stale_page_cache()
    api = own_api()()
    window = webview.create_window(
        APP_NAME,
        url=str(ui_dir() / "index.html"),
        js_api=api,
        width=1320,
        height=860,
        min_size=(960, 620),
        background_color=_ui_bg(),  # the theme's frame colour, saved by the page
        frameless=True,      # the page draws its own title bar
        easy_drag=False,     # only the title bar (.pywebview-drag-region) moves the window
        shadow=True,
        text_select=True,
    )
    api._attach(window)
    saved = _load_placement()
    window.events.before_show += lambda: _before_show(window, saved)
    window.events.before_show += lambda: _watch_front(window, api)
    window.events.minimized += lambda: winutil.on_ui_thread(window.native, lambda: api.save_memory(True))
    window.events.shown += lambda: winutil.fill_monitor(window.native)
    # the page draws the title bar, so it has to hear from Windows whether the window is maximized
    window.events.maximized += lambda: api.win_tell_state()
    window.events.restored += lambda: api.win_tell_state()
    window.events.closing += lambda: save_placement(window)
    window.events.loaded += lambda: _bind(window, api)
    webview.start(
        debug="--debug" in sys.argv,
        http_port=_page_port(),
        private_mode=False,  # keep the Delicious Fruit login between runs
        storage_path=str(data_dir() / "webview"),
    )
    api.finish_opened()  # after the window is gone: nothing may wait for its thread any more
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
