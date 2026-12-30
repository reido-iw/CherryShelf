"""Read-only client for I Wanna Wiki (https://www.iwannawiki.com).

The site's own pages read https://api.iwannawiki.com/api/v1. One machine reads for
everybody (feed.py): once a day the recently updated games (newest first, up to 100), once a week the whole list for what
was changed since Fangame Library began to collect. updated_at moves with any edit of the entry (a new download link, a fixed typo),
so an "update" is shown with the entry's own note for the person to judge.
"""

import json
import re
import time
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.parse import unquote, unquote_plus, urlsplit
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
            raise WikiError("ネットの接続を確認してください") from exc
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


# "Ver 0.94", "v1.02", "version_1.2.3", "バージョン1.4.0"
_VERSION = re.compile(r"(?:(?<![a-z])v(?:er(?:sion)?)?|バージョン)[ ._+\-]*(\d+(?:[._]\d+)*[a-z]?)(?![a-z0-9])", re.I)
_VERSION_END = re.compile(r"[ _+\-](\d+(?:\.\d+)+)$")  # "Octophobia_1.2"
_ARCHIVE = re.compile(r"\.(?:zip|rar|7z|exe|lzh|tar|gz)$", re.I)


def _versions(text: str) -> list[str]:
    return [v.replace("_", ".") for v in _VERSION.findall(text or "")]


def _name_version(name: str) -> str:
    """The version in a file or folder name, "" when it carries none."""
    name = _ARCHIVE.sub("", name.strip())
    found = _versions(name)
    if found:
        return found[-1]
    end = _VERSION_END.search(name)
    return end.group(1) if end else ""


def _version_key(version: str) -> list[int]:
    return [int(n) for n in re.findall(r"\d+", version)]


def new_version(url: str, note: str, name: str) -> str:
    """The version an entry offers now: from the file it links to, else its newest note, else its
    name. Older notes and engine versions in the description say nothing about it."""
    parts = [p for p in urlsplit(url or "").path.split("/") if p]
    for part in reversed(parts):
        part = unquote_plus(unquote(part))
        if _ARCHIVE.search(part) or ("folder" in parts and part == unquote_plus(unquote(parts[-1]))):
            version = _name_version(part)
            if version:
                return version
    found = _versions(note)
    return max(found, key=_version_key) if found else _name_version(name or "")


def installed_version(exe: str | None) -> str:
    """The version of the installed copy, from the names of its exe and folders (innermost first)."""
    for part in reversed(re.split(r"[\\/]", exe or "")):
        version = _name_version(part)
        if version:
            return version
    return ""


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


def _kept(item: dict, since: str) -> dict | None:
    """An entry as the list of every update keeps it, None when it was only made and not changed later."""
    made, changed = parse_time(item["created_at"]), parse_time(item["updated_at"])
    if changed is None or item["updated_at"] < since or (made and (changed - made).total_seconds() < 86400):
        return None
    note = latest_note(item["remark"])
    return {**item, "remark": f"{note['date'].replace('-', '/')} {note['text'][:600]}" if note["date"] else ""}


def reaches_back(updated: list[dict], seen_at: str | None) -> bool:
    """The recent updates go back to that time: nothing between was missed."""
    seen, times = parse_time(seen_at), [t for g in updated if (t := parse_time(g["updated_at"]))]
    return bool(seen and times) and min(times) <= seen


def merged(games: list[dict], recent: list[dict], since: str) -> list[dict]:
    """The list of every update with the recent ones put in."""
    new = {g["id"]: kept for g in recent if (kept := _kept(g, since))}
    return [g for g in games if g["id"] not in new] + list(new.values())


def fetch_all(since: str) -> list[dict]:
    """Every entry changed since then (ISO date) and at least a day after it was made, with its newest note only. The site
    gives its games by number, not by date, so the whole list is read: about 15 requests, one after the other."""
    out, page, pages = [], 1, 1
    while page <= pages:
        data = _get(f"/games?page={page}&per_page=1000", timeout=60)
        if not isinstance(data, dict) or not data.get("games"):
            raise WikiError("Unexpected answer from I Wanna Wiki")
        pages = min(int(data.get("total_pages") or 1), 60)
        for item in data["games"]:
            if kept := _kept(clean_game(item), since):
                out.append(kept)
        page += 1
        time.sleep(1)
    return out


def fetch_game(wiki_id: int) -> dict:
    data = _get(f"/games/{int(wiki_id)}")
    if not isinstance(data, dict) or not data.get("id"):
        raise WikiError("Unexpected answer from I Wanna Wiki")
    return clean_game(data)
