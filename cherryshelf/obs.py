"""The overlay for OBS: a small page on this computer that shows the running game.

OBS adds it as a browser source. The server listens on 127.0.0.1 only, answers nothing but its own
page and the numbers on it, and refuses requests that came in under another host name, so neither
other computers nor web pages can read it. It runs only while the person has switched it on."""

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .paths import ui_dir

PORT = 28642
URL = f"http://127.0.0.1:{PORT}/"
DEFAULTS = {"on": False, "title": True, "deaths": True, "time": True, "labels": True,
            "layout": "row", "align": "center", "width": 480, "size": 28, "back": 85, "sample": "",
            "style": "simple", "palette": {}, "density": {}, "theme": "#d7263d", "date": False, "format": "ymd", "place": "bottom"}
_CHOICES = {"layout": ("row", "column"), "align": ("left", "center", "right"),  # the looks and date formats are in ui/overlay.js
            "style": ("simple", "text", "ribbon", "pill", "score",
                      "slant", "retro", "mincho", "frame",
                      "stitch", "bubble", "hand"),
            "format": ("ymd", "ymdw", "ymde", "md", "mdw", "jp", "en"), "place": ("top", "bottom", "inline")}
_LIMITS = {"width": (200, 1920), "size": (14, 80), "back": (0, 100)}
LABELS = ["Death", "Time"]  # the same in every language, as on most streams
SAMPLE = {"title": "I wanna be the Sample", "deaths": 1284, "time": "3:42:15"}
PAGE = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>Cherry Shelf OBS</title>
<style>html,body{margin:0;background:transparent;overflow:hidden}</style></head><body><div id="ov"></div>
<script src="overlay.js"></script><script>
const box = document.getElementById("ov");
let last = "";
async function tick() {
  let text = "";
  try { text = await (await fetch("data", { cache: "no-store" })).text(); } catch (_) { /* Cherry Shelf is closed */ }
  const key = text + new Date().toDateString();  // the date changes at midnight
  if (key !== last) { last = key; const d = text ? JSON.parse(text) : {}; drawOverlay(box, d.config, d.game, d.labels); }
  setTimeout(tick, 1000);
}
tick();
</script></body></html>"""


def clean(config) -> dict:
    """Settings as they may be used: known names, right types, inside the limits."""
    config = config if isinstance(config, dict) else {}
    out = dict(DEFAULTS)
    for key, value in config.items():
        if key in _CHOICES and value in _CHOICES[key]:
            out[key] = value
        elif key == "width" and value == 0:
            pass  # "as wide as the text" (0.7.0): the source in OBS needs a fixed size
        elif key in _LIMITS and isinstance(value, (int, float)) and not isinstance(value, bool):
            out[key] = int(max(_LIMITS[key][0], min(_LIMITS[key][1], value)))
        elif isinstance(DEFAULTS.get(key), bool):
            out[key] = bool(value)
        elif key == "sample" and isinstance(value, str):
            out[key] = " ".join(value.split())[:100]
        elif key == "theme" and isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value):  # the accent of the app's theme
            out[key] = value
        elif key == "density" and isinstance(value, dict):  # how much of the background shows, for each look: {look: 0 to 100}
            out[key] = {k: int(max(0, min(100, v))) for k, v in value.items()
                        if k in _CHOICES["style"] and isinstance(v, (int, float)) and not isinstance(v, bool)}
        elif key == "palette" and isinstance(value, dict):  # the person's own colours: {look: [background, accent]}, "" for the usual one
            out[key] = {k: [x if isinstance(x, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", x) else "" for x in v]
                        for k, v in value.items() if k in _CHOICES["style"] and isinstance(v, list) and len(v) == 2}
    return out


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # on Windows it would let two programs share the port


class Overlay:
    def __init__(self, read, port: int = PORT):
        """read() gives what the page shows: {"config", "labels", "game"}."""
        self._read, self._port, self._server, self.error = read, port, None, ""
        self._lock = threading.Lock()

    @property
    def running(self) -> bool:
        return self._server is not None

    def set(self, on: bool) -> None:
        with self._lock:
            if on and self._server is None:
                try:
                    self._server = _Server(("127.0.0.1", self._port), self._handler())
                except OSError:
                    self.error = "ほかのプログラム（またはもう1つのCherry Shelf）が同じポートを使っています"
                    return
                self.error = ""
                threading.Thread(target=self._server.serve_forever, name="obs", daemon=True).start()
            elif not on:
                self.error = ""
                if self._server is not None:
                    self._server.shutdown()
                    self._server.server_close()
                    self._server = None

    def _handler(self):
        read, hosts = self._read, {f"127.0.0.1:{self._port}", f"localhost:{self._port}"}

        class Handler(BaseHTTPRequestHandler):
            timeout = 5

            def log_message(self, *_args):
                pass

            def do_GET(self):
                if self.headers.get("Host") not in hosts:
                    return self._send(b"", "text/plain", 403)
                if self.path.split("?")[0] == "/":
                    return self._send(PAGE.encode(), "text/html")
                if self.path == "/overlay.js":
                    return self._send((ui_dir() / "overlay.js").read_bytes(), "text/javascript")
                if self.path == "/data":
                    return self._send(json.dumps(read(), ensure_ascii=False).encode(), "application/json")
                return self._send(b"", "text/plain", 404)

            def _send(self, body: bytes, kind: str, status: int = 200):
                self.send_response(status)
                self.send_header("Content-Type", f"{kind}; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()
                self.wfile.write(body)

        return Handler
