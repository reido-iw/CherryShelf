"""The shared game list: made once a day by one machine, downloaded by every Cherry Shelf.

Without it every user would read the whole of Delicious Fruit and Fangame Archive themselves.
tools/make_feed.py writes two files, a GitHub workflow puts them on the "data" release:

    feed.json      {"format", "made_at", "size", "sha256", "df", "fa"}: small, read first
    feed.json.gz   the lists themselves

A third file, wiki.json, holds I Wanna Wiki's list of recent updates. It is made every 3 hours by
tools/make_wiki.py.

It holds only what the two sites show publicly. Nothing about the user is in it, and nothing is
sent when it is downloaded.
"""

import gzip
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from . import USER_AGENT, wiki_api

FORMAT = 1
BASE = "https://github.com/reido-iw/CherryShelf/releases/download/data"
INFO, DATA, WIKI = "feed.json", "feed.json.gz", "wiki.json"
SEED = Path(__file__).resolve().parent / "seed" / DATA  # comes with the program, for the first start
MAX_BYTES = 60_000_000


class FeedError(RuntimeError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def to_local(stamp: str) -> str:
    """A feed time (UTC) in the form the rest of the app stores: local, without a zone."""
    return datetime.fromisoformat(stamp).astimezone().replace(tzinfo=None).isoformat(timespec="seconds")


def write(db, out: Path, made_at: str, df_full_at: str | None) -> dict:
    """Write both files from a database. The order of rows is fixed, so equal data gives equal files."""
    lists = {"format": FORMAT, "made_at": made_at, "df_full_at": df_full_at, **db.feed_rows()}
    packed = gzip.compress(json.dumps(lists, ensure_ascii=False, separators=(",", ":")).encode(), 9, mtime=0)
    info = {"format": FORMAT, "made_at": made_at, "size": len(packed), "sha256": hashlib.sha256(packed).hexdigest(),
            "df": len(lists["df"]), "fa": len(lists["fa"])}
    out.mkdir(parents=True, exist_ok=True)
    (out / DATA).write_bytes(packed)
    (out / INFO).write_text(json.dumps(info), encoding="utf-8")
    return info


def unpack(packed: bytes) -> dict:
    try:
        lists = json.loads(gzip.decompress(packed))
    except (OSError, EOFError, ValueError) as exc:
        raise FeedError("配布データを読めませんでした") from exc
    if not isinstance(lists, dict) or lists.get("format") != FORMAT or not lists.get("df") or not lists.get("fa"):
        raise FeedError("配布データの形式が違います（Cherry Shelfを新しくしてください）")
    return lists


def _get(name: str, limit: int, timeout: float) -> bytes:
    try:
        with urlopen(Request(f"{BASE}/{name}", headers={"User-Agent": USER_AGENT}), timeout=timeout) as response:
            body = response.read(limit + 1)
    except HTTPError as exc:
        exc.close()
        raise FeedError(f"配布データを取得できませんでした（{exc.code}）") from None
    except OSError as exc:
        raise FeedError("配布データを取得できませんでした。ネットの接続を確かめてください") from exc
    if len(body) > limit:
        raise FeedError("配布データが大きすぎます")
    return body


def fetch_info() -> dict:
    try:
        info = json.loads(_get(INFO, 10_000, 20))
        datetime.fromisoformat(info["made_at"])
    except (ValueError, KeyError, TypeError) as exc:
        raise FeedError("配布データの情報を読めませんでした") from exc
    return info


def fetch(info: dict) -> dict:
    packed = _get(DATA, MAX_BYTES, 180)
    if hashlib.sha256(packed).hexdigest() != info.get("sha256"):
        raise FeedError("配布データが途中で入れ替わりました（あとでもう一度試します）")
    return unpack(packed)


def write_wiki(recent: dict, out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    path = out / WIKI
    path.write_text(json.dumps({"format": FORMAT, "made_at": utc_now(), **recent}, ensure_ascii=False, separators=(",", ":")),
                    encoding="utf-8")
    return path


def fetch_wiki() -> dict:
    """{"made_at", "updated", "new"}: I Wanna Wiki's recent updates as the site gave them at made_at."""
    try:
        data = json.loads(_get(WIKI, 5_000_000, 30))
        if data["format"] != FORMAT:
            raise FeedError("配布データの形式が違います（Cherry Shelfを新しくしてください）")
        datetime.fromisoformat(data["made_at"])
        return {"made_at": data["made_at"], **{k: [wiki_api.clean_game(g) for g in data[k]] for k in ("updated", "new")}}
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise FeedError("配布データを読めませんでした") from exc


def seed_key() -> str:
    """Changes with the list that came with the program, so a new version's list is looked at once."""
    return f"{SEED.stat().st_size}-{int(SEED.stat().st_mtime)}" if SEED.is_file() else ""


def seed() -> dict | None:
    return unpack(SEED.read_bytes()) if SEED.is_file() else None
