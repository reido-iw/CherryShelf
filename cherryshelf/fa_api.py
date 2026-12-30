"""Client for the Fangame Library API at fangame-archive.com.

One request returns the whole catalog (about 21,000 games, ~14 MB). Every entry
names its Delicious Fruit id in "source" when it has one, so DF pages link to
their archive copy without guessing by name.
"""

import json
import re
from functools import lru_cache
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from . import USER_AGENT

API = "https://fangame-archive.com/api"
ARCHIVE_FILE_HOST = "file.fangame-archive.com"
ARCHIVE_START = "2025-04-01"  # the files were collected from then on
# In these days every file was moved to another server: the date the server gives them says nothing about their age
MOVED = ("2026-05-20", "2026-06-05")
_PAGES = re.compile(r"(^|\.)(mediafire\.com|mega\.nz|getuploader\.com|axfc\.net)$", re.I)  # a name ending in .zip there is a page with a button
_FILES = re.compile(r"^download\d+\.mediafire\.com$", re.I)
_ARCHIVE_EXT = re.compile(r"\.(zip|rar|7z|lzh|exe|gmk|tar|gz)$", re.I)


class FAError(RuntimeError):
    pass


@lru_cache(maxsize=16384)  # the pack page asks for thousands of the same addresses each time
def link_kind(url: str) -> str:
    """"direct" when the URL downloads the game itself, "external" for a page, "" for none."""
    url = (url or "").strip()
    if not url:
        return ""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "external"
    if parts.scheme not in ("http", "https"):
        return "external"
    host = (parts.hostname or "").lower()
    if _PAGES.search(host) and not _FILES.match(host):
        return "external"
    if host == ARCHIVE_FILE_HOST or _ARCHIVE_EXT.search(parts.path):
        return "direct"
    return "external"


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def normalize_game(item: dict) -> dict:
    df_id = wiki_id = None
    for source in item.get("source") or []:
        if not isinstance(source, dict):
            continue
        if source.get("type") == "df" and df_id is None:
            df_id = _int(source.get("id"))
        elif source.get("type") == "wiki" and wiki_id is None:
            wiki_id = _int(source.get("id"))
    return {
        "id": int(item["id"]),
        "df_id": df_id,
        "wiki_id": wiki_id,
        "title": " ".join(str(item.get("title") or "").split()),
        "creator": str(item.get("creator") or "").strip(),
        "url": str(item.get("url") or "").strip(),
        "tags": [str(tag) for tag in item.get("tags") or [] if tag],
        "engine": str(item.get("engine") or "").strip(),
        "release_date": str(item.get("release_date") or "")[:10],
        "file_size": int(item.get("file_size") or 0),
        "screenshots": [str(s) for s in item.get("screenshots") or [] if isinstance(s, str) and s.startswith("http")],
        "page_url": str(item.get("page_url") or "").strip(),
    }


def fetch_all(timeout: float = 180.0) -> list[dict]:
    request = Request(f"{API}/all?limit=100000&offset=0",
                      headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with urlopen(request, timeout=timeout) as response:
            data = json.load(response)
    except HTTPError as exc:
        exc.close()
        raise FAError(f"Fangame Library error {exc.code}") from None
    except (OSError, ValueError) as exc:
        raise FAError(f"Fangame Library に接続できませんでした: {exc}") from exc
    rows = data.get("results") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise FAError("Fangame Library から想定外の応答がありました")
    return [normalize_game(row) for row in rows if isinstance(row, dict) and row.get("id") is not None
            and (row.get("title") or "").strip()]
