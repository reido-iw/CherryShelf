"""Write old_files.json: files that only the older storage of Fangame Library still has.

    python tools/make_old_files.py <cherryshelf.sqlite3>       writes cherryshelf/old_files.json; the database is only read
    python tools/make_old_files.py --feed FOLDER --out OUT     daily, on GitHub (.github/workflows/data.yml), with the lists just made there

The library's former storage (Backblaze) is listed in a public spreadsheet. Most of it moved to the library itself;
what is taken here are the games of Delicious Fruit for which neither site has a file, when exactly one game and one
file carry the name, and the games of the packs that no site has ("name:<title>"). Each file is asked for once (HEAD),
for its size: one the list had already is not asked for again.
"""

import argparse
import csv
import io
import json
import re
import sqlite3
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cherryshelf import USER_AGENT, fa_api, feed  # noqa: E402
from cherryshelf.db import Database  # noqa: E402
from cherryshelf.matcher import loose  # noqa: E402
from cherryshelf.packs import address  # noqa: E402

LIST = "https://docs.google.com/spreadsheets/d/18U0Rt-7J2_T5krHpf3O3sn1teyqz0LprNtQht86Sui8/export?format=csv&gid=73169169"
# told apart from its namesakes by hand; a link that no longer answers; an address that is a file though it does not look like one
KNOWN = {22485: "Depression.zip", 11343: "I wanna be the ドS.zip", 20536: "https://cwpat.me/i-wanna-be-the-ps-download",
         24884: "ChungosGauntlet.zip", 26190: "BONK.zip"}


def size(name: str) -> int:
    try:
        with urlopen(Request(address(name), method="HEAD", headers={"User-Agent": USER_AGENT}), timeout=40) as answer:
            return int(answer.headers.get("Content-Length") or 0)
    except OSError:
        return 0


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("database", type=Path, nargs="?")
    parser.add_argument("--feed", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "cherryshelf")
    args = parser.parse_args()
    if args.feed:
        lists = feed.unpack((args.feed / feed.DATA).read_bytes())
        args.database = Path(tempfile.mkdtemp(prefix="cherryshelf-old-")) / "feed.sqlite3"
        made = Database(args.database)
        made.apply_feed(lists["df"], lists["fa"])
        made.close()
    with urlopen(LIST, timeout=60) as answer:
        rows = list(csv.DictReader(io.StringIO(answer.read().decode("utf-8-sig"))))
    packs = next(p for p in (args.out / "packs.json", ROOT / "cherryshelf" / "packs.json") if p.is_file())
    nowhere = [g["title"] for p in json.loads(packs.read_text(encoding="utf-8"))["packs"] for part in p["parts"] for t in part["tiers"] for g in t["games"]
               if not g.get("df") and not g.get("fa")]
    before = json.loads((ROOT / "cherryshelf" / "old_files.json").read_text(encoding="utf-8"))
    out = find(sqlite3.connect(f"file:{args.database.as_posix()}?mode=ro", uri=True), rows, nowhere, before)
    if len(out) < (len(before) - 1) * 0.8:
        raise SystemExit(f"only {len(out)} files, before {len(before) - 1}: not written")
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / "old_files.json"
    path.write_text(json.dumps({"made_at": feed.utc_now(), **out}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(len(out), "written,", path.stat().st_size, "bytes; new:", [k for k in out if k not in before], "gone:", [k for k in before if k not in out and k != "made_at"])


def find(db, rows: list[dict], nowhere: list[str], before: dict, ask=size) -> dict[str, list]:
    """rows: the list of the storage, {"name"}. nowhere: titles of games no site has. before: the file as it was."""
    stored: dict[str, list[str]] = {}
    for row in rows:
        stored.setdefault(loose(re.sub(r"\.(zip|rar|7z|exe|lzh)$", "", row["name"].strip(), flags=re.I)), []).append(row["name"])
    links: dict[int, list[str]] = {}
    for df_id, url in db.execute("SELECT df_id, url FROM fa_games WHERE df_id IS NOT NULL"):
        links.setdefault(df_id, []).append(url)
    games = list(db.execute("SELECT id, name, url FROM df_games"))
    named: dict[str, int] = {}
    for _, name, _ in games:
        named[loose(name)] = named.get(loose(name), 0) + 1
    found: dict = dict(KNOWN)
    for title in nowhere:
        if len(stored.get(loose(title), ())) == 1:
            found[f"name:{loose(title)}"] = stored[loose(title)][0]
    for df_id, name, url in games:
        key = loose(name)
        if len(key) > 2 and named[key] == 1 and len(stored.get(key, ())) == 1 \
                and not any(fa_api.link_kind(u or "") == "direct" for u in [*links.get(df_id, []), url]):
            found[df_id] = stored[key][0]
    sizes = {i: before[str(i)][1] for i, name in found.items() if before.get(str(i), [""])[0] == name}
    new = [i for i in found if i not in sizes]
    with ThreadPoolExecutor(4) as pool:
        sizes.update(zip(new, pool.map(lambda i: ask(found[i]), new)))
    return {str(i): [found[i], sizes[i]] for i in sorted(found, key=str) if sizes[i]}


if __name__ == "__main__":
    main()
