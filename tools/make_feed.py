"""Make the shared game list every Cherry Shelf downloads (see cherryshelf/feed.py).

    python tools/make_feed.py --out OUT [--prev FOLDER]     daily, on GitHub (.github/workflows/data.yml)
    python tools/make_feed.py --out OUT --from-db FILE      from an existing database, without any request

The daily run reads the games DF added in the last 45 days (a few requests), DF's picture list and
Fangame Library's catalog (one request each). Once a week it reads all of DF (about 300 requests).
Needs only Python's standard library.
"""

import argparse
import shutil
import sqlite3
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cherryshelf import corrections, df_api, fa_api, feed  # noqa: E402
from cherryshelf.db import Database  # noqa: E402

FULL_EVERY = timedelta(days=7)
ROOT = Path(__file__).resolve().parent.parent  # dates.csv and links.csv are here
COUNTED = 1500  # games a day whose reviews are counted, one request after the other, until every game was
MAX_LOSS = 0.02  # a list that shrinks more than this is taken for a broken answer


def correct(db: Database) -> None:
    links = corrections.read_links(ROOT / corrections.LINKS)
    db.set_fa_links(links)
    print(f"dates.csv: {db.set_release_dates(corrections.read_dates(ROOT / corrections.DATES))} dates, links.csv: {len(links)} links")


def from_db(source: Path, out: Path, work: Path) -> dict:
    copy = work / "copy.sqlite3"
    reader = sqlite3.connect(f"file:{source.resolve().as_posix()}?mode=ro", uri=True)
    writer = sqlite3.connect(copy)
    reader.backup(writer)
    reader.close()
    writer.close()
    db = Database(copy)
    try:
        full = db.get_meta("df_full_synced_at")
        made = db.get_meta("feed_at") or _utc(db.get_meta("df_synced_at")) or feed.utc_now()
        correct(db)
        return feed.write(db, out, made, _utc(full))
    finally:
        db.close()


def count_reviews(db: Database, limit: int = COUNTED) -> None:
    """The number DF's list of games gives is higher than the reviews a game has. The difference stays the same, so once is enough."""
    done, left = 0, db.uncounted(limit)
    for game_id in left:
        try:
            db.count_reviews(game_id, len(df_api.fetch_all_reviews(game_id)))
        except df_api.DFError as exc:
            print("reviews not counted:", game_id, exc)
            break
        done += 1
        time.sleep(0.5)
    print(f"reviews counted: {done}")


def _utc(local: str | None) -> str | None:
    return datetime.fromisoformat(local).astimezone(timezone.utc).isoformat(timespec="seconds") if local else None


def refresh(prev: Path | None, out: Path, work: Path) -> dict:
    db = Database(work / "feed.sqlite3")
    try:
        full_at = None
        if prev and (prev / feed.DATA).is_file():
            old = feed.unpack((prev / feed.DATA).read_bytes())
            db.apply_feed(old["df"], old["fa"])
            db.set_hidden_counts(old.get("hidden") or {})
            full_at = old.get("df_full_at")
        before = db.df_count(), db.fa_count()
        full = not full_at or datetime.now(timezone.utc) - datetime.fromisoformat(full_at) > FULL_EVERY
        now = feed.utc_now()
        games = fa_api.fetch_all()
        if len(games) < before[1] * (1 - MAX_LOSS):
            raise SystemExit(f"Fangame Library answered {len(games)} games, before {before[1]}: not published")
        db.replace_fa_games(games)
        read = df_api.sync_games(db, full=full)
        if full and read < before[0] * (1 - MAX_LOSS):
            raise SystemExit(f"Delicious Fruit answered {read} games, before {before[0]}: not published")
        db.set_df_thumbs(df_api.fetch_screenshot_index())
        count_reviews(db)
        correct(db)
        print(f"DF {'all' if full else 'new'}: {read} read, {before[0]} -> {db.df_count()}; FA {before[1]} -> {db.fa_count()}")
        return feed.write(db, out, now, now if full else full_at)
    finally:
        db.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--prev", type=Path)
    parser.add_argument("--from-db", type=Path)
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix="cherryshelf-feed-"))
    try:
        info = from_db(args.from_db, args.out, work) if args.from_db else refresh(args.prev, args.out, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    print(info)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
