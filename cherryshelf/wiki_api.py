"""Read-only client for I Wanna Wiki (https://www.iwannawiki.com).

The site's own pages read https://api.iwannawiki.com/api/v1. The tool uses the
recently updated games (newest first, up to 100, which covers well over a year of updates), read
every 3 hours by one machine for everybody (feed.py), and one entry right after its game was downloaded. updated_at moves with any edit of the entry (a new download link, a fixed typo),
so an "update" is shown with the entry's own note for the person to judge.
"""

import json
import re
import time
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from . import USER_AGENT

API = "https://api.iwannawiki.com/api/v1"
SITE = "https://www.iwannawiki.com"


class WikiError(RuntimeError):
    pass


def game_page_url(wiki_id: int) -> str:
    return f"{SITE}/games/{int(wiki_id)}"


def _get(path: str, timeout: float = 20.0, retries: int = 2):
    request = Request(f"{API}{path}", headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    for attempt in range(retries + 1):
        try:
            with urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except HTTPError as exc:
            exc.close()
            if (exc.code == 429 or exc.code >= 500) and attempt < retries:
                time.sleep(5 * (attempt + 1))
                continue
            raise WikiError(f"I Wanna Wiki error {exc.code}") from exc
        except (OSError, ValueError) as exc:
            if attempt < retries:
                time.sleep(2 ** attempt)
                continue
            raise WikiError("ネットの接続を確かめてください") from exc
    raise WikiError("I Wanna Wiki request failed.")


def parse_time(stamp: str | None) -> datetime | None:
    """The API's UTC time ("2026-12-10T18:47:53.083947Z") as an aware datetime."""
    if not stamp:
        return None
    try:
        return datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


# "- 2026/12/11 -", "2026/12/03 ...", "2026-12-03:" at the start of a line: an update note
_NOTE_DATE = re.compile(r"^[\s\-–—・*＊【\[(（]*(20\d\d)[/.\-年](\d{1,2})[/.\-月](\d{1,2})日?[\s\-–—】\])）:：]*", re.M)


def latest_note(remark: str) -> dict:
    """The newest dated note in an entry's description: {"date": "2026-12-11", "text": ...}."""
    remark = (remark or "").replace("\r\n", "\n")
    found = list(_NOTE_DATE.finditer(remark))
    if not found:
        return {"date": "", "text": ""}
    last = max(found, key=lambda m: (int(m.group(1)), int(m.group(2)), int(m.group(3)), m.start()))
    following = [m.start() for m in found if m.start() > last.start()]
    text = remark[last.end():following[0] if following else len(remark)].strip()
    date = f"{int(last.group(1)):04d}-{int(last.group(2)):02d}-{int(last.group(3)):02d}"
    return {"date": date, "text": text[:1200]}


def clean_game(item: dict) -> dict:
    return {
        "id": int(item["id"]),
        "name": " ".join(str(item.get("name") or "").split()),
        "creator": str(item.get("creator") or "").strip(),
        "url": str(item.get("url") or "").strip(),
        "broken_link": bool(item.get("broken_link")),
        "remark": str(item.get("remark") or ""),
        "created_at": str(item.get("created_at") or ""),
        "updated_at": str(item.get("updated_at") or ""),
    }


def fetch_recent(limit: int = 100) -> dict:
    """{"updated": [...], "new": [...]}, newest first."""
    data = _get(f"/games/recent?limit={int(limit)}")
    if not isinstance(data, dict):
        raise WikiError("Unexpected answer from I Wanna Wiki")
    return {
        "updated": [clean_game(g) for g in data.get("updated_games") or [] if isinstance(g, dict) and g.get("id")],
        "new": [clean_game(g) for g in data.get("new_games") or [] if isinstance(g, dict) and g.get("id")],
    }


def fetch_game(wiki_id: int) -> dict:
    data = _get(f"/games/{int(wiki_id)}")
    if not isinstance(data, dict) or not data.get("id"):
        raise WikiError("Unexpected answer from I Wanna Wiki")
    return clean_game(data)
