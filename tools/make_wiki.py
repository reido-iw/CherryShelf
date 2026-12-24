"""Read I Wanna Wiki's list of recent updates once, for every Cherry Shelf (see cherryshelf/feed.py).

    python tools/make_wiki.py --out OUT     every 3 hours, on GitHub (.github/workflows/wiki.yml)

One request. Needs only Python's standard library.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cherryshelf import feed, wiki_api  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args().out
    recent = wiki_api.fetch_recent(100)
    if not recent["updated"]:
        raise SystemExit("I Wanna Wiki answered an empty list: not published")
    path = feed.write_wiki(recent, out)
    print(f"{len(recent['updated'])} updated, {len(recent['new'])} new, {path.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
