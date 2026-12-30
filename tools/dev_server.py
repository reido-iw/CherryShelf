"""Development only: serve the UI in an ordinary browser with the real Api behind it.

    python tools/dev_server.py [--port 8765] [--data DIR]

The page gets a stand-in for window.pywebview.api that forwards calls over HTTP,
so the UI can be checked without opening the desktop window. Native dialogs and
drag & drop of real paths are not available here.
"""

import argparse
import json
import queue
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cherryshelf.api as apimod  # noqa: E402
from cherryshelf.main import own_api  # noqa: E402
from cherryshelf.paths import ui_dir  # noqa: E402

SHIM = """
window.pywebview = { api: new Proxy({}, { get: (_t, name) => async (...args) => {
  const res = await fetch('/__api/' + name, { method: 'POST', body: JSON.stringify(args) });
  const data = await res.json();
  if (data.error) throw new Error(data.error);
  return data.result;
} }) };
(async function poll() {
  try {
    const res = await fetch('/__events');
    for (const ev of await res.json()) window.csEvent && window.csEvent(ev);
  } catch (e) {}
  setTimeout(poll, 400);
})();
window.addEventListener('load', () => window.dispatchEvent(new Event('pywebviewready')));
"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data", help="use this data folder instead of the app's")
    parser.add_argument("--public", action="store_true", help="without an extension of one's own (admin.py)")
    args = parser.parse_args()
    if args.data:
        data = Path(args.data)
        data.mkdir(parents=True, exist_ok=True)
        apimod.data_dir = lambda: data
        apimod.default_catalog_dir = lambda: data / "Catalog"
        apimod.app_dir = lambda: data  # Screenshots, dates.csv, links.csv

    api = apimod.Api() if args.public else own_api()()
    events: "queue.Queue[dict]" = queue.Queue()
    api._emit = events.put

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def _send(self, body: bytes, content_type: str, status: int = 200):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/__events":
                out = []
                while not events.empty():
                    out.append(events.get_nowait())
                return self._send(json.dumps(out, ensure_ascii=False).encode(), "application/json")
            if path == "/__shim.js":
                return self._send(SHIM.encode(), "text/javascript")
            if path.startswith("/__tools/"):  # the logo proposals and other pages in tools/
                tools = Path(__file__).resolve().parent
                file = (tools / path.removeprefix("/__tools/")).resolve()
                if tools in file.parents and file.is_file() and file.suffix in (".html", ".svg"):
                    return self._send(file.read_bytes(), ("text/html" if file.suffix == ".html" else "image/svg+xml") + "; charset=utf-8")
                return self._send(b"not found", "text/plain", 404)
            name = "index.html" if path in ("/", "") else path.lstrip("/")
            file = (ui_dir() / name).resolve()
            if ui_dir() not in file.parents or not file.is_file():
                return self._send(b"not found", "text/plain", 404)
            body = file.read_bytes()
            if file.name == "index.html":
                body = body.replace(b'<script src="app.js">', b'<script src="/__shim.js"></script><script src="app.js">')
            types = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}
            self._send(body, types.get(file.suffix, "application/octet-stream") + "; charset=utf-8")

        def do_POST(self):
            name = self.path.removeprefix("/__api/")
            length = int(self.headers.get("Content-Length") or 0)
            call_args = json.loads(self.rfile.read(length) or b"[]")
            method = getattr(api, name, None)
            if name.startswith("_") or not callable(method):
                return self._send(json.dumps({"error": f"unknown method {name}"}).encode(), "application/json", 404)
            try:
                result = {"result": method(*call_args)}
            except Exception as exc:
                result = {"error": str(exc)}
            self._send(json.dumps(result, ensure_ascii=False).encode(), "application/json")

    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"Cherry Shelf dev UI: http://127.0.0.1:{args.port}/", flush=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
