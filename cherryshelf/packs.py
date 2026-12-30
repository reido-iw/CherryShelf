"""The packs: which games well-known lists hold, to be downloaded together.

An entry is {"df"}: a game of Delicious Fruit; {"fa", "title"}: one that only Fangame Library has; or {"title"}, with the
"url" the list gives, if any: one that neither has. "or": [other versions of it, {"title", "label", and "fa", "df" or "url"}];
"apart": that one is a game of its own, and with "same" to have it is as good. "prefer": the first of them is what the list means.
"label": the name of the game's own version. Beside the packs, "ports" has the Studio ports of all games: {"<DF id>": such another version}.

packs.json comes with the program and is made by tools/make_packs.py. Some of the lists keep growing, so the machine that
makes the shared game list (feed.py) reads them again and a newer packs.json is downloaded with it. So is old_files.json:
{"made_at", "<DF id>" or "name:<title>": [file, size]}, what only the older storage of Fangame Library has.
"""

import json
import re
from functools import lru_cache
from pathlib import Path
from urllib.parse import quote, unquote_plus

from .matcher import loose

HERE = Path(__file__).resolve().parent
OLD_STORAGE = "https://f005.backblazeb2.com/file/fangame-archive/"
_newer: Path | None = None  # the downloaded one; old_files.json lies beside it


def _read(path: Path | None) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path and path.is_file() else {}
        return check(data) if data else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def check(data: dict) -> dict:
    """The same data; ValueError when it is not a list of packs as this version reads it."""
    if data.get("format") != 1 or not data["packs"] or not isinstance(data["made_at"], str):
        raise ValueError("packs")
    for pack in data["packs"]:
        if not all(isinstance(pack[k], str) for k in ("id", "name", "short", "page")) \
                or not all(isinstance(g, dict) and (g.get("df") or isinstance(g.get("title"), str)) for p in pack["parts"] for t in p["tiers"] for g in t["games"]):
            raise ValueError("packs")
    if not all(n.isdigit() and isinstance(p["title"], str) and isinstance(p["label"], str) and (isinstance(p.get("fa"), int) or str(p.get("url")).startswith("https://"))
               for n, p in (data.get("ports") or {}).items()):
        raise ValueError("ports")
    return data


def check_old(data: dict) -> dict:
    """The same data; an error when it is not a list of files."""
    if not isinstance(data["made_at"], str) or not all(isinstance(v[0], str) and isinstance(v[1], int) for k, v in data.items() if k != "made_at"):
        raise ValueError("old files")
    return data


def use(path: Path) -> None:
    """Where a downloaded packs.json lies. The newer of that one and the program's own is taken."""
    global _newer
    _newer = path
    for made in (_all, every, tiers, extra_files, other_versions, choices, private, twins, versions, _old):
        made.cache_clear()


@lru_cache(maxsize=1)
def _all() -> dict:
    own, newer = _read(HERE / "packs.json"), _read(_newer)
    if newer.get("made_at", "") <= own.get("made_at", ""):
        return own
    read = {p["id"]: p for p in newer["packs"]}  # a pack this version came with stays when the other list does not have it yet
    return {**newer, "packs": [read.pop(p["id"], p) for p in own.get("packs", [])] + list(read.values())}


@lru_cache(maxsize=1)
def every() -> list[dict]:
    return _all().get("packs", [])


def key(entry: dict) -> str:
    """"df:<id>" or "fa:<id>", which is also what is asked for when it is downloaded."""
    return f"df:{entry['df']}" if entry.get("df") else f"fa:{entry['fa']}" if entry.get("fa") else ""


def ref(entry: dict) -> str:
    """Its key, or "name:<title>" of a game that no site has."""
    return key(entry) or f"name:{loose(entry['title'])}"


def unlisted() -> list[dict]:
    """The entries that Delicious Fruit does not have. One with other versions is meant as it stands."""
    return [g for p in every() for part in p["parts"] for t in part["tiers"] for g in t["games"] if not g.get("df") and not g.get("or")]


def now_there(entry: dict, found: list[int], there: list[tuple]) -> str:
    """The game that has the title of such an entry by now: "df:<id>", or "fa:<id>" of one no site had. "" when it is none, or not clearly one.
    found: the DF ids of that title. there: [(Fangame Library id, DF id)] of that title."""
    tied = {df_id for _, df_id in there if df_id} or set(found)
    if len(tied) == 1:
        return f"df:{tied.pop()}"
    return f"fa:{there[0][0]}" if not entry.get("fa") and len(there) == 1 else ""


@lru_cache(maxsize=1)
def tiers() -> dict[str, list[str]]:
    """{"clear/A-Side/Bronze": [keys]}. A game that no site has is "name:<title>"."""
    return {f"{p['id']}/{part['name']}/{t['name']}": list(dict.fromkeys(ref(g) for g in t["games"]))
            for p in every() for part in p["parts"] for t in part["tiers"]}


@lru_cache(maxsize=1)
def private() -> set[str]:
    """The keys of the games whose page leads nowhere any more."""
    return {key(g) for p in every() for part in p["parts"] for t in part["tiers"] for g in t["games"] if g.get("gone")}


@lru_cache(maxsize=1)
def choices() -> dict[str, dict]:
    """{key: entry} of the games where the person chooses which version is downloaded, or several."""
    ports = {f"df:{n}": {"df": int(n), "or": [port]} for n, port in (_all().get("ports") or {}).items()}
    return {**ports, **{ref(g): g for p in every() for part in p["parts"] for t in part["tiers"] for g in t["games"] if g.get("or")}}


def beside(df_id: int) -> list[dict]:
    """The other versions of a game that are the same game on Delicious Fruit."""
    return [o for o in choices().get(f"df:{df_id}", {}).get("or", []) if not o.get("apart")]


@lru_cache(maxsize=1)
def twins() -> dict[str, str]:
    """{key of another version: key of the entry}: to have either is to have the entry."""
    return {key(o): k for k, g in choices().items() for o in g["or"] if key(o) and (o.get("same") or not o.get("apart"))}


@lru_cache(maxsize=1)
def versions() -> dict[int, tuple[int, str]]:
    """{Fangame Library id: (DF id, title)} of the other versions that are the same game on Delicious Fruit."""
    return {o["fa"]: (g["df"], o["title"]) for g in choices().values() for o in g["or"] if o.get("fa") and g.get("df") and not o.get("apart")}


@lru_cache(maxsize=1)
def extra_files() -> dict[int, int]:
    """{DF id: Fangame Library id}: the archive has a file of the game under an entry of its own."""
    return {g["df"]: g["fa"] for p in every() for part in p["parts"] for t in part["tiers"] for g in t["games"] if g.get("df") and g.get("fa")}


@lru_cache(maxsize=1)
def other_versions() -> dict[str, dict]:
    """The other versions of the games (choices) that lie elsewhere, by the name of the file: {"amaranthneedlestudio": {"df", "note"}}.
    It is the same game on Delicious Fruit; "df" is None for one that is a game of its own, with its title as "note"."""
    file = lambda url: url.rstrip("/").removesuffix("/file").rsplit("/", 1)[-1]  # noqa: E731
    return {loose(unquote_plus(file(o["url"])).rsplit(".", 1)[0]): {"df": g.get("df"), "note": o["title"]}
            for g in choices().values() for o in (g["or"] if g.get("df") else [g]) if o.get("url") and re.search(r"\.\w+$", file(o["url"]))}


@lru_cache(maxsize=1)
def _old() -> dict[str, list]:
    def read(path: Path | None) -> dict:
        try:
            return check_old(json.loads(path.read_text(encoding="utf-8"))) if path and path.is_file() else {}
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            return {}
    own, newer = read(HERE / "old_files.json"), read(_newer and _newer.with_name("old_files.json"))
    return newer if newer.get("made_at", "") > own.get("made_at", "") else own


def address(name: str) -> str:
    return name if name.startswith("https://") else OLD_STORAGE + quote(name)


def old_file(game: int | str) -> tuple[str, int] | None:
    """(address, size) of a file only the older storage of Fangame Library has. game: the DF id, or "name:<title>" (ref)."""
    found = _old().get(str(game))
    return (address(found[0]), int(found[1])) if found else None


def nodes(chosen: list[str]) -> list[dict]:
    """The packs shown in the catalog as a tree, top first: {"key", "name", "parent", "depth", "games"}.
    A level with nothing to choose (a pack of one part, a part of one tier) is left out."""
    out, chosen = [], set(chosen)
    for pack in every():
        parts = [(part, [t for t in part["tiers"] if f"{pack['id']}/{part['name']}/{t['name']}" in chosen]) for part in pack["parts"]]
        parts = [(part, some) for part, some in parts if some]
        if not parts:
            continue
        ids = lambda some, part: [i for t in some for i in tiers()[f"{pack['id']}/{part['name']}/{t['name']}"]]  # noqa: E731
        top = {"key": pack["id"], "name": pack["short"], "parent": None, "depth": 0, "games": [i for part, some in parts for i in ids(some, part)]}
        out.append(top)
        for part, some in parts:
            under = top
            if len(pack["parts"]) > 1:
                under = {"key": f"{pack['id']}/{part['name']}", "name": part["name"], "parent": top["key"], "depth": 1, "games": ids(some, part)}
                out.append(under)
            if len(part["tiers"]) > 1:
                out += [{"key": f"{pack['id']}/{part['name']}/{t['name']}", "name": t["name"], "parent": under["key"],
                         "depth": under["depth"] + 1, "games": ids([t], part)} for t in some]
    return [{**n, "games": list(dict.fromkeys(n["games"]))} for n in out]


def under(key: str) -> list[str]:
    """The keys of the tiers in a pack ("clear"), a part ("clear/A-Side") or a tier."""
    return [k for k in tiers() if k == key or k.startswith(key + "/")]
