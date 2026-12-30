"""The shared game list: made once a day by one machine, downloaded by every Cherry Shelf.

Without it every user would read the whole of Delicious Fruit and Fangame Library themselves.
tools/make_feed.py writes two files, a GitHub workflow puts them on the "data" release:

    feed.json      {"format", "made_at", "size", "sha256", "df", "fa"}: small, read first
    feed.json.gz   the lists themselves

wiki.json holds I Wanna Wiki's list of recent updates, made once a day by tools/make_wiki.py, wiki-all.json.gz
every update since Fangame Library began to collect. packs.json and old_files.json: see packs.py.

It holds only what the two sites show publicly. Nothing about the user is in it, and nothing is
sent when it is downloaded.
"""

import gzip
import hashlib
import json
import lzma
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from . import USER_AGENT, wiki_api

FORMAT = 1
BASE = "https://github.com/reido-iw/CherryShelf/releases/download/data"
INFO, DATA, WIKI, WIKI_ALL, PACKS, OLD_FILES = "feed.json", "feed.json.gz", "wiki.json", "wiki-all.json.gz", "packs.json", "old_files.json"
# comes with the program, for the first start. The build packs it tighter (.xz) than what is downloaded
SEED = next((p for p in (Path(__file__).resolve().parent / "seed" / n for n in ("feed.json.xz", DATA)) if p.is_file()),
            Path(__file__).resolve().parent / "seed" / DATA)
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
    lists = {"format": FORMAT, "made_at": made_at, "df_full_at": df_full_at, "hidden": db.hidden_counts(), **db.feed_rows()}
    packed = gzip.compress(json.dumps(lists, ensure_ascii=False, separators=(",", ":")).encode(), 9, mtime=0)
    info = {"format": FORMAT, "made_at": made_at, "size": len(packed), "sha256": hashlib.sha256(packed).hexdigest(),
            "df": len(lists["df"]), "fa": len(lists["fa"])}
    out.mkdir(parents=True, exist_ok=True)
    (out / DATA).write_bytes(packed)
    (out / INFO).write_text(json.dumps(info), encoding="utf-8")
    return info


def unpack(packed: bytes) -> dict:
    try:
        lists = json.loads(lzma.decompress(packed) if packed.startswith(b"\xfd7zXZ") else gzip.decompress(packed))
    except (OSError, EOFError, ValueError, lzma.LZMAError) as exc:
        raise FeedError("配布データを読めませんでした") from exc
    if not isinstance(lists, dict) or lists.get("format") != FORMAT or not lists.get("df") or not lists.get("fa"):
        raise FeedError("配布データの形式が違います（Cherry Shelfを更新してください）")
    return lists


def _get(name: str, limit: int, timeout: float) -> bytes:
    try:
        with urlopen(Request(f"{BASE}/{name}", headers={"User-Agent": USER_AGENT}), timeout=timeout) as response:
            body = response.read(limit + 1)
    except HTTPError as exc:
        exc.close()
        raise FeedError(f"配布データを取得できませんでした（{exc.code}）") from None
    except OSError as exc:
        raise FeedError("配布データを取得できませんでした。ネットの接続を確認してください") from exc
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


def write_wiki_all(games: list[dict], out: Path) -> str:
    """Returns when it was made: wiki.json carries it as "all_at"."""
    out.mkdir(parents=True, exist_ok=True)
    made = utc_now()
    (out / WIKI_ALL).write_bytes(gzip.compress(json.dumps({"format": FORMAT, "made_at": made, "games": games}, ensure_ascii=False, separators=(",", ":")).encode(), 9, mtime=0))
    return made


def fetch_wiki_all() -> list[dict]:
    return read_wiki_all(_get(WIKI_ALL, 5_000_000, 60))["games"]


def read_wiki_all(packed: bytes) -> dict:
    """{"made_at", "games"}"""
    try:
        data = json.loads(gzip.decompress(packed))
        if data["format"] != FORMAT:
            raise FeedError("配布データの形式が違います（Cherry Shelfを更新してください）")
        return {"made_at": data["made_at"], "games": [wiki_api.clean_game(g) for g in data["games"]]}
    except (ValueError, KeyError, TypeError, AttributeError, OSError, EOFError) as exc:
        raise FeedError("配布データを読めませんでした") from exc


def fetch_packs() -> str:
    """packs.json as text, looked over."""
    from . import packs
    try:
        text = _get(PACKS, 2_000_000, 30).decode("utf-8")
        packs.check(json.loads(text))
        return text
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise FeedError("配布データを読めませんでした") from exc


def fetch_old_files() -> str:
    """old_files.json as text, looked over."""
    from . import packs
    try:
        text = _get(OLD_FILES, 2_000_000, 30).decode("utf-8")
        packs.check_old(json.loads(text))
        return text
    except (ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
        raise FeedError("配布データを読めませんでした") from exc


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
            raise FeedError("配布データの形式が違います（Cherry Shelfを更新してください）")
        datetime.fromisoformat(data["made_at"])
        return {"made_at": data["made_at"], "all_at": str(data.get("all_at") or ""), **{k: [wiki_api.clean_game(g) for g in data[k]] for k in ("updated", "new")}}
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise FeedError("配布データを読めませんでした") from exc


def seed_key() -> str:
    """Changes with the list that came with the program, so a new version's list is looked at once."""
    return f"{SEED.stat().st_size}-{int(SEED.stat().st_mtime)}" if SEED.is_file() else ""


def seed() -> dict | None:
    return unpack(SEED.read_bytes()) if SEED.is_file() else None
