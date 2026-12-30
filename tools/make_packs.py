"""Write packs.json: the games of the five Fangame Skill Rating trackers and of seven other lists.

    python tools/make_packs.py <cherryshelf.sqlite3>       writes cherryshelf/packs.json; the database is only read
    python tools/make_packs.py --feed FOLDER --out OUT     daily, on GitHub (.github/workflows/data.yml), with the list just made there

Only the lists that still change (CHANGING) are read again there; in the others only what the maintainer said yes to (packs.csv) is filled in. A list that cannot be read, or that lost many games, stays as it was in cherryshelf/packs.json. A new title that is not
clearly one game of Delicious Fruit is left out and printed: it goes into pack_titles.json by hand.

Only which games are listed is taken: section by section, the title, the Delicious Fruit id and,
for a game that has none, the entry of Fangame Library or the address in the tracker.
"""

import argparse
import csv
import html
import io
import json
import re
import sqlite3
import sys
import tempfile
import traceback
from concurrent.futures import ThreadPoolExecutor
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cherryshelf import corrections, feed, packs as shelf  # noqa: E402
from cherryshelf.db import Database  # noqa: E402
from cherryshelf.matcher import Matcher, loose, normalize  # noqa: E402

TRACKERS = [  # id, name, name in the catalog, spreadsheet, [(name of the part, sheet)]
    ("clear", "FSR Adventure", "FSR Adventure", "1-d42GSX25GAf13w_wzHhl8ZTEVyTr_Eb6YKoTf0WBM0",
     [("A-Side", 1748451526), ("B-Side", 878000129), ("EX", 287970969), ("Holiday Events", 886034101)]),
    ("needle", "FSR Needle", "FSR Needle", "1fDIgzCFMtIQs-YLTHHUCnWxILLQsLYRlNUtc5N5Vspw",
     [("A-Side", 0), ("B-Side", 837830406), ("EX", 132677559), ("Heroic", 1552529979), ("Legacy", 312722314)]),
    ("avoidance", "FSR Avoidance", "FSR Avoidance", "1fPTmvJyfHAWNG6oKOZB_9yEPBOsV3wPk6E5i54jeYwg", [("Main", 0), ("Razzor", 1774461141)]),
    ("sudoku", "FSR Sudoku", "FSR Sudoku", "1l_6A6xrS1RCrBaufTfVNwB5No9XHKgYlpMCTXHzi-Ak", [("Main", 0), ("DLC", 1434270876)]),
    ("precision", "FSR Precision", "FSR Precision", "1UywAIqTBLRqtYn-qmxCZAszXMvgh3WuqfLMs0wu7GQk", [("Main", 0)]),
]
FIRST = re.compile(r"^(Bronze Challenges|EX Pack One|Holiday Hero|Heroic Challenges|DLC 1 |Razzor Tier|Heres the GAMES)")
# Lists that only name the games
AHOF = "https://ttbbaiwana.github.io/Avoidance-Hall-of-Fame/"
NHOF, VOCALOID, MONTHLY = ("1xUM8U5BJYg6mf82FBGa2JHe9iaPr9fqckEBMhNctUMM", "1U0aehK3OeGS_VKYYb3eZwJ7gYtgQTrZc94iBK9oe_zw",
                           "1MMSliOlPRb2tbUZMx9yZv7kbL9qXAHsR5adfqukFQOw")
NHOF_EX = "1iG3qlSLIpUVRuL6WHPk1lT2mvIFiOkYRV9FbPYY3Aaw"
BFF = "https://iwbff.neocities.org/"
CHANGING = ("ahof", "nhof", "vocaloid", "monthly")
# Challenges that are over (k2.fangam.es, k3.fangam.es): each title with its DF id, stage by stage as on their pages
FIXED = json.loads((Path(__file__).resolve().parent / "pack_fixed.json").read_text(encoding="utf-8"))
# Titles the lists write differently, or that several games have: the DF id, and the entry of Fangame Library when it is not
# tied to that game. Where there are namesakes, the file the tracker links to was compared by its size.
KNOWN = json.loads((Path(__file__).resolve().parent / "pack_titles.json").read_text(encoding="utf-8"))
# Other versions of a game, by its DF id: ports, translations and fixes the trackers and the list of Studio ports
# (docs.google.com/spreadsheets/d/1p8cKbqIbIxNSsVz0T7U3DmiKqSSlsZbvIzSMGHmwokU) link to. Each address was looked at before it was put in.
VERSIONS = json.loads((Path(__file__).resolve().parent / "pack_versions.json").read_text(encoding="utf-8"))
PORTS = "1p8cKbqIbIxNSsVz0T7U3DmiKqSSlsZbvIzSMGHmwokU"  # the list of Studio ports, read every day
PORT_PAGES = ("mediafire.com", "mega.nz", "drive.google.com", "archive.dappermink.me", "dropbox.com", "delicious-fruit.com", "fangame-archive.com")
STUDIO = re.compile(r"\s*[(\[]\s*studio(?:\s*(?:port|ver(?:sion)?\.?))?\s*[)\]]$", re.I)
# games whose own entry in Fangame Library has only a link, while the file lies under another entry of the same game
FILES = {19908: 21356, 23878: 21364, 21666: 21397, 10517: 18447, 22871: 18809, 20987: 4980, 21770: 18797, 23138: 15647, 17323: 20048,
         19177: 10845, 22086: 21451, 20531: 11932, 10470: 18623, 23531: 18224, 24130: 19305,
         16394: 3575, 11184: 18293, 21742: 19111, 19303: 21508}
GONE = {27826}  # what the pages of these link to is not there any more
NOT_A_GAME = re.compile(r"Total \(|Challenge Clears \(|^Total |^clear\W*$", re.I)


class Table(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self.cell = [], None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self.rows.append([])
        elif tag == "td":
            self.cell = ["", ""]
        elif tag == "br" and self.cell:
            self.cell[0] += " "
        elif tag == "a" and self.cell and not self.cell[1]:
            url = dict(attrs).get("href") or ""
            asked = parse_qs(urlsplit(url).query).get("q")
            self.cell[1] = asked[0] if asked and "google.com/url" in url else url

    def handle_endtag(self, tag):
        if tag == "td" and self.cell is not None:
            self.rows[-1].append((" ".join(self.cell[0].split()), self.cell[1]))
            self.cell = None

    def handle_data(self, data):
        if self.cell is not None:
            self.cell[0] += data


def table(key: str, gid: int) -> list:
    url = f"https://docs.google.com/spreadsheets/d/{key}/htmlview/sheet?headers=true&gid={gid}"
    with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60) as response:
        reader = Table()
        reader.feed(response.read().decode("utf-8"))
    return reader.rows


def sections(rows: list, tracker: str, part: str) -> list[tuple[str, list]]:
    """[(name, [(title, address)])]. A heading is what follows an empty row or the total of the section before."""
    out, heading, started = [], True, False
    wide = 3 if tracker == "sudoku" else 1  # there the games are in three columns, elsewhere the others are players
    if part == "DLC":
        return [("DLC", [c for c in rows[3][1:] if c[1] and len(c[0]) > 1])]
    for row in rows:
        cells = [c for c in row[:wide] if c[0]]
        if not started:
            started = bool(cells and FIRST.match(cells[0][0]))
        if not started:
            continue
        if not cells or NOT_A_GAME.search(cells[0][0]):
            heading = True
            continue
        if cells[0][0].startswith("DLC, Now Included"):  # the end: these are in the B-Side
            break
        if heading:
            name = re.sub(r"\s*(?:-\s*Clear any.*|\(Clear any.*\)|Challenges(?=\s*(?:-|$)).*)", "", cells[0][0], flags=re.I).strip()
            out.append((name, []))
            heading = False
            continue
        out[-1][1].extend(cells)
    return [s for s in out if s[1]]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("database", type=Path, nargs="?")
    parser.add_argument("--feed", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / "cherryshelf")
    args = parser.parse_args()
    if args.feed:
        lists = feed.unpack((args.feed / feed.DATA).read_bytes())
        args.database = Path(tempfile.mkdtemp(prefix="cherryshelf-packs-")) / "feed.sqlite3"
        made = Database(args.database)
        made.apply_feed(lists["df"], lists["fa"])
        made.close()
    write(*make(sqlite3.connect(f"file:{args.database.as_posix()}?mode=ro", uri=True), CHANGING if args.feed else None), args.out)


def own_ports() -> dict[str, dict]:
    path = ROOT / "cherryshelf" / "packs.json"
    return json.loads(path.read_text(encoding="utf-8")).get("ports") or {} if path.is_file() else {}


def read_ports() -> list[dict]:
    with urlopen(Request(f"https://docs.google.com/spreadsheets/d/{PORTS}/export?format=csv&gid=0", headers={"User-Agent": "Mozilla/5.0"}), timeout=60) as response:
        return list(csv.DictReader(io.StringIO(response.read().decode("utf-8-sig"))))


def find_ports(rows: list[dict], games: dict[int, tuple], archive: list[tuple], key) -> dict[str, dict]:
    """{DF id: the Studio port of the game}, from the list and from what Fangame Library calls "(Studio port)".
    games: {DF id: (name, authors, address)}. archive: [(id, DF id, title, address)]. A file of the archive comes by itself, so it goes first."""
    by_name, stored, unlisted, out = {}, {}, set(), {}
    for number, (name, _, _) in games.items():
        by_name.setdefault(loose(name), []).append(number)
    for number, df_id, title, url in archive:
        if not df_id and url and loose(title) not in by_name:
            stored.setdefault(loose(title), number)
            if STUDIO.search(title) and len(found := by_name.get(loose(STUDIO.sub("", title)), [])) == 1:
                out[str(found[0])] = {"fa": number}
    for row in rows:
        name, url, note = ((row.get(k) or "").strip() for k in ("Name", "Link", "Notes"))
        found = by_name.get(loose(name), []) if name else []
        if len(found) > 1:
            by = {loose(a) for a in re.split(r"[,&]", row.get("Author") or "") if a.strip()}
            found = [n for n in found if by & {loose(a) for a in games[n][1]}]
        if len(found) != 1:
            print("  PORT OF WHICH GAME?", name, found) if name else None
            continue
        number, host = found[0], (urlsplit(url).hostname or "").removeprefix("www.")
        if note.lower().startswith("impossible"):  # cannot be cleared
            unlisted.add(str(number))
        elif archived := stored.get(loose(name + " studio")):
            out.setdefault(str(number), {"fa": archived})
        elif url.startswith("https://") and host in PORT_PAGES:
            if key(url) != key(games[number][2]):  # else what Delicious Fruit links to is the port already
                out.setdefault(str(number), {"url": url})
        elif url:
            print("  PORT NOT TAKEN", name, url)
    return {n: {"title": f"{games[int(n)][0]} (Studio port)", "label": "Studio版", **out[n]} for n in sorted(out, key=int) if n not in unlisted}


def with_port(entry: dict, ports: dict[str, dict]) -> None:
    """The Studio port as another version of a game of a pack. One that was looked at by hand stays, with the address the list gives now."""
    others = [o for o in entry.get("or") or [] if not o.get("port")]
    port = ports.get(str(entry.get("df")))
    if port and not any(o.get("apart") for o in others):
        plain = next((o for o in others if o["label"] == port["label"]), None)
        if plain and plain.get("url") and port.get("url"):
            others[others.index(plain)] = {**plain, "url": port["url"]}
        elif not any("Studio" in o["label"] for o in others):
            others.append({**port, "port": 1})
    if others:
        entry["or"] = others
    else:
        entry.pop("or", None)


def write(found: list, ports: dict, out: Path) -> None:
    """The packs as they were made now, each compared with the one the program comes with."""
    path = ROOT / "cherryshelf" / "packs.json"
    old = {p["id"]: p for p in json.loads(path.read_text(encoding="utf-8"))["packs"]} if path.is_file() else {}
    count = lambda pack: sum(len(t["games"]) for part in pack["parts"] for t in part["tiers"])  # noqa: E731
    packs, read = [], dict(found)
    for number in dict.fromkeys([*read, *old]):
        pack = read.get(number, old.get(number))
        if pack is None or (number in old and count(pack) < count(old[number]) * 0.8):
            print("KEPT AS IT WAS:", number, "not read" if pack is None else f"{count(old[number])} -> {count(pack)}")
            pack = old.get(number)
        if pack:
            packs.append(pack)
    if not packs:
        raise SystemExit("no list could be read")
    out.mkdir(parents=True, exist_ok=True)
    path = out / "packs.json"
    path.write_text(json.dumps({"format": 1, "made_at": feed.utc_now(), "packs": packs, "ports": ports}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(path, path.stat().st_size, "bytes")


def make(db, only: tuple | None = None) -> tuple[list[tuple[str, dict | None]], dict[str, dict]]:
    names = dict(db.execute("SELECT id, name FROM df_games"))
    by_name, files, addresses = {}, {}, {}
    matcher = Matcher([(i, n, normalize(n)) for i, n in names.items()])
    for number, name in names.items():
        by_name.setdefault(loose(name), []).append(number)
    for number, df_id, title in db.execute("SELECT id, df_id, title FROM fa_games"):
        files.setdefault(loose(title), []).append((number, df_id))
    same, _ = corrections.read_packs(ROOT / corrections.PACKS)
    own = ROOT / "cherryshelf" / "packs.json"
    # they had no page when they came into the packs: a game of that name is not put in their place, the maintainer is asked
    held = {loose(g["title"]): {k: g[k] for k in ("title", "fa", "url") if k in g} for p in json.loads(own.read_text(encoding="utf-8"))["packs"] for part in p["parts"] for t in part["tiers"] for g in t["games"]
            if not g.get("df")} if own.is_file() else {}
    place = lambda url: re.sub(r"^https?://(www\.)?", "", url).split("?")[0].rstrip("/").lower()  # noqa: E731
    key = lambda url: (m := re.search(r"mediafire\.com/(?:file|download)/(\w{9,})", url)) and m[1] or place(url)  # noqa: E731
    for number, url in db.execute("SELECT id, url FROM df_games WHERE url <> ''"):
        addresses.setdefault(key(url), []).append(number)

    try:
        ports = find_ports(read_ports(), {i: (n, json.loads(a), u or "") for i, n, a, u in db.execute("SELECT id, name, authors, url FROM df_games")},
                           db.execute("SELECT id, df_id, title, url FROM fa_games ORDER BY id").fetchall(), key)
        if len(ports) < len(own_ports()) * 0.8:
            raise ValueError(f"{len(own_ports())} -> {len(ports)}")
    except Exception as exc:
        print("STUDIO PORTS KEPT AS THEY WERE:", exc)
        ports = own_ports()
    print("Studio ports:", len(ports), "| file in Fangame Library:", sum("fa" in p for p in ports.values()))

    def hall(title: str) -> dict | None:
        """A title that can name a mode or a boss of the game: "I wanna A - Extra", "I wanna A (100%)"."""
        title = " ".join(title.split())
        if title in KNOWN:
            return KNOWN[title]
        if title.startswith("I Wanna Maker - "):
            return None
        plain = re.sub(r"\s*[(（《][^()（）《》]*[)）》](?:\s*Perfect)?", "", title).strip()
        for text in dict.fromkeys([title, plain, *(plain.rsplit(sep, 1)[0] for sep in (" - ", " -") if sep in plain)]):
            for find in (by_name.get(loose(text), []), sorted(set(matcher.by_norm.get(normalize(text), [])))):
                if len(find) == 1:
                    return {"df": find[0]}
                if find:
                    print("  SEVERAL", title, find)
                    return None
        print("  UNKNOWN", title, [(c["id"], c["name"], c["score"]) for c in matcher.candidates([text], 3)])
        return None

    def game(title: str, url: str) -> dict:
        if title in KNOWN:
            return {**KNOWN[title], **({"url": url} if url and "title" in KNOWN[title] else {})}
        if loose(title) in held:
            return {**held[loose(title)], **({"url": url} if url else {})}
        link = re.search(r"delicious-fruit\.com/(?:game/|ratings/game_details\.php\?id=)(\d+)", url)
        if link and int(link[1]) in names:
            return {"df": int(link[1])}
        found = addresses.get(key(url), []) if url else []
        if len(found) != 1:
            found = by_name.get(loose(re.sub(r"\s*\((?:final boss|extra|taisa|ao|first body|\w+ warp)\)$", "", title, flags=re.I)), [])
        if len(found) == 1:
            return {"df": found[0]}
        same = files.get(loose(title), [])
        out = {"title": title}
        if len(same) == 1:
            out["fa"] = same[0][0]
        if url and not link:
            out["url"] = url
        return out

    def tracker_pack(tracker, name, short, sheet, parts) -> dict:
        listed = [{"name": part, "tiers": [{"name": s, "games": [game(*g) for g in games]} for s, games in sections(table(sheet, gid), tracker, part)]}
                  for part, gid in parts]
        if tracker == "avoidance":  # its DLC stands at the end of the first sheet
            extra = [t for t in listed[0]["tiers"] if t["name"] == "DLC"]
            listed[0]["tiers"] = [t for t in listed[0]["tiers"] if t["name"] != "DLC"]
            listed[1:1] = [{"name": "DLC", "tiers": extra}] if extra else []
        return {"id": tracker, "name": name, "short": short, "page": f"https://docs.google.com/spreadsheets/d/{sheet}/", "parts": listed}

    def pack(number: str, name: str, short: str, page: str, parts: list) -> dict:
        listed = [{"name": part, "tiers": [{"name": t, "games": [g for g in games if g]} for t, games in tiers if any(games)]} for part, tiers in parts]
        return {"id": number, "name": name, "short": short, "page": page, "parts": listed}

    def ahof() -> dict:
        with urlopen(Request(AHOF + "data/ahof.json", headers={"User-Agent": "Mozilla/5.0"}), timeout=60) as response:
            rows = json.loads(response.read())["data"]
        return pack("ahof", "Avoidance Hall of Fame", "AHoF", AHOF, [("All", [("All", [hall(r[0]) for r in rows if r[0]])])])

    def nhof() -> dict:
        rows = table(NHOF, 0)
        side = lambda at: [hall(r[at + 1][0]) for r in rows if len(r) > at + 1 and r[at][0].isdigit() and r[at + 1][0]]  # noqa: E731
        return pack("nhof", "Needle Hall of Fame", "NHoF", f"https://docs.google.com/spreadsheets/d/{NHOF}/",
                    [("Consistency", [("All", side(1))]), ("Consistency +", [("All", consistency_plus())]), ("Precision", [("All", side(4))])])

    def consistency_plus() -> list:
        """The first column of the sheet beside it: whole games in one go, which its rules leave out of the list itself."""
        rows = table(NHOF_EX, 0)
        at = next(r.index(c) for r in rows for c in r if c[0] == "Consistency +")
        names_ = [r[at + 1][0] for r in rows if len(r) > at + 1 and r[at][0].isdigit() and r[at + 1][0]]
        return [hall(re.sub(r"\s+(?:Deathless|No Save|- \d+ times in a row)$", "", n, flags=re.I)) for n in names_]

    def climb(c: dict) -> dict:
        return pack(c["id"], c["name"], c["short"], c["page"], [("All", [(stage, [{"df": number} for _, number in games]) for stage, games in c["stages"]])])

    def festival() -> dict:
        with urlopen(Request(BFF, headers={"User-Agent": "Mozilla/5.0"}), timeout=60) as response:
            page = re.sub(r"<!--.*?-->", "", response.read().decode("utf-8"), flags=re.S)
        text = lambda part: " ".join(html.unescape(re.sub(r"<[^>]+>", " ", part)).split())  # noqa: E731
        weeks = []
        for m in re.finditer(r'<div class="week-header">(.*?)</div>|<div class="game-title">(.*?)</div>(.*?)<div class="game-download">(.*?)</div>', page, re.S):
            if m[1]:
                weeks.append((text(m[1]), []))
            elif weeks and "?" not in text(m[2])[:1]:
                url = re.search(r'href="(.*?)"', m[4])
                weeks[-1][1].append(game(text(re.sub(r"<em>.*?</em>", "", m[2])), html.unescape(url[1]) if url else ""))
        return pack("bff", "Beginner Fangame Festival", "BFF", BFF, [("All", weeks)])

    def vocaloid() -> dict:
        ranked, bounties = [], []
        steps = [(90, "90-100"), (85, "85-89.99"), (80, "80-84.99"), (75, "75-79.99"), (70, "70-74.99"), (65, "65-69.99"), (60, "60-64.99"), (0, "50-59.99")]  # its sheets
        for r in table(VOCALOID, 1887495357):
            if len(r) > 3 and r[1][0] and (r[0][0].isdigit() or r[0][0] == "?"):
                entry = game(*r[1])
                entry = hall(r[1][0]) if "df" not in entry else entry
                bounties.append(entry) if r[0][0] == "?" else ranked.append((float(r[3][0]), entry))
        return pack("vocaloid", "VocAvoidance", "VocA", f"https://docs.google.com/spreadsheets/d/{VOCALOID}/",
                    [("All", [*((label, [g for d, g in ranked if d >= low and (i == 0 or d < steps[i - 1][0])]) for i, (low, label) in enumerate(steps)), ("Bounties", bounties)])])

    def monthly() -> dict:
        months = []
        for r in table(MONTHLY, 0):
            text = next((c[0] for c in r if c[0]), "")
            if re.match(r"Month \d+", text):
                months.append((re.sub(r"\s*\(.*", "", text), []))
            elif text and months:
                months[-1][1].append(hall(text))
        return pack("monthly", "Monthly Avoidance Challenge", "MAC", f"https://docs.google.com/spreadsheets/d/{MONTHLY}/", [("All", months)])

    def settle(entry: dict) -> None:
        """A game no site had, or only Fangame Library: what the maintainer said it is there now."""
        if entry.get("df") or entry.get("or"):
            return
        entry.update(same.get(loose(entry["title"]), {}))
        if not entry.get("df") and (now := shelf.now_there(entry, by_name.get(loose(entry["title"]), []), files.get(loose(entry["title"]), []))):
            print("  THERE NOW?", entry["title"], now)

    def one(number: str, work) -> tuple[str, dict | None]:
        try:
            found = work()
        except Exception:
            traceback.print_exc()
            return number, None
        for entry in (g for part in found["parts"] for t in part["tiers"] for g in t["games"]):
            settle(entry)
            if entry.get("df") in FILES:
                entry["fa"] = FILES[entry["df"]]
            if entry.get("df") in GONE:
                entry["gone"] = 1
            entry.update(VERSIONS.get(str(entry.get("df")), {}))
            with_port(entry, ports)
        for part in found["parts"]:
            print(found["name"], part["name"], [(t["name"], len(t["games"])) for t in part["tiers"]],
                  "| not on DF:", [g["title"] + (" [FA]" if "fa" in g else "") for t in part["tiers"] for g in t["games"] if "df" not in g])
        return number, found

    jobs = [(t[0], lambda t=t: tracker_pack(*t)) for t in TRACKERS] + [("ahof", ahof), ("nhof", nhof), ("vocaloid", vocaloid),
                                                                     *((c["id"], lambda c=c: climb(c)) for c in FIXED), ("bff", festival), ("monthly", monthly)]
    if only is not None:  # the others are not read again, only looked at for games that have a page or a file now
        now = {p["id"]: p for p in json.loads((ROOT / "cherryshelf" / "packs.json").read_text(encoding="utf-8"))["packs"]}
        jobs = [(n, work if n in only or n in {c["id"] for c in FIXED} else lambda n=n: now[n]) for n, work in jobs if n in only or n in now or n in {c["id"] for c in FIXED}]
    with ThreadPoolExecutor(3) as pool:
        return list(pool.map(lambda job: one(*job), jobs)), ports


if __name__ == "__main__":
    main()
