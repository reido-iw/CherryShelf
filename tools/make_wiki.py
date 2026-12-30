"""Read I Wanna Wiki's updates for every Cherry Shelf (see cherryshelf/feed.py).

    python tools/make_wiki.py --out OUT [--prev FOLDER]     once a day, on GitHub (.github/workflows/wiki.yml)

One request a day for the recent updates, which are put into the list of every update. Only when there is no such list yet, or
the recent updates do not reach back to it, the whole site is read (about 15 requests). Needs only Python's standard library.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cherryshelf import feed, wiki_api  # noqa: E402
from cherryshelf.fa_api import ARCHIVE_START  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--prev", type=Path)
    args = parser.parse_args()
    out = args.out
    recent = wiki_api.fetch_recent(100)
    if not recent["updated"]:
        raise SystemExit("I Wanna Wiki answered an empty list: not published")
    all_at, games = "", None
    try:
        before = feed.read_wiki_all((args.prev / feed.WIKI_ALL).read_bytes())
        if wiki_api.reaches_back(recent["updated"], before["made_at"]):
            games = wiki_api.merged(before["games"], recent["updated"], ARCHIVE_START)
    except (OSError, TypeError, feed.FeedError) as exc:
        print("no list from before:", exc)
    try:
        if games is None:
            games = wiki_api.fetch_all(ARCHIVE_START)
        all_at = feed.write_wiki_all(games, out)
        print(f"{len(games)} updates since {ARCHIVE_START}")
    except wiki_api.WikiError as exc:
        print("the whole list was not read:", exc)
    path = feed.write_wiki({**recent, "all_at": all_at}, out)
    print(f"{len(recent['updated'])} updated, {len(recent['new'])} new, {path.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
