"""Match a local folder or exe name to a Delicious Fruit title.

Downloaded folders are often named differently from the DF page:
"IwannaA", "I WANNA A", "I wanna A v1.0", "IWBT_A_ver1.02"... Each query is
normalized into a few variants (with and without version suffixes, IWBT
expanded) and compared with the DF titles; the best score per game wins.
"""

import re
import unicodedata
from difflib import SequenceMatcher

_NON_WORD = re.compile(r"[\W_]+", re.UNICODE)
_SUFFIXES = [
    # bracketed trailers: "(v1.0)", "[fixed]", "【1.02】"
    re.compile(r"\s*[\(\[\{（【][^\)\]\}）】]*[\)\]\}）】]\s*$"),
    # "v1.0", "ver1.2", "ver.1.1.00", "version 2"
    re.compile(r"(?:^|[\s_\-.])(?:ver(?:sion)?|v)[\s._]*\d+(?:[._]\d+)*[a-z]?\s*$", re.I),
    # bare dotted version numbers: "1.02", "1.1.00"
    re.compile(r"[\s_\-]+\d+(?:\.\d+)+[a-z]?\s*$", re.I),
    # trailing release words
    re.compile(r"[\s_\-]+(?:fixed|fix|update[d]?|final|release|patch(?:ed)?|eng(?:lish)?|jp|jpn|full)\s*$", re.I),
]
# a word right after a title that makes it a different game
_SEQUEL = re.compile(r"^(?:\d+\S*|[ivx]+|\+|plus|remake|remastered|dx|ex|returns?|reborn|zero|again|another|true|gaiden|side|sequel|2nd|3rd|neo|new|super|ultra)$", re.I)
_GENERIC_EXE = {
    "game", "play", "start", "launcher", "launch", "run", "main", "iwanna", "iwannabethe", "fangame",
    "runner", "project", "game1", "data",
}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").casefold()
    text = text.replace("'", "").replace("’", "")
    return _NON_WORD.sub("", text)


def strip_suffixes(text: str) -> str:
    text = text.strip()
    changed = True
    while changed and text:
        changed = False
        for pattern in _SUFFIXES:
            stripped = pattern.sub("", text).strip()
            if stripped and stripped != text:
                text, changed = stripped, True
    return text


def variants(text: str) -> set[str]:
    out = set()
    for candidate in (text, strip_suffixes(text)):
        norm = normalize(candidate)
        if not norm:
            continue
        out.add(norm)
        if norm.startswith("iwbtg"):
            out.add("iwannabetheguy" + norm[5:])
        if norm.startswith("iwbt"):
            out.add("iwannabethe" + norm[4:])
        elif norm.startswith("iw") and not norm.startswith("iwanna"):
            out.add("iwanna" + norm[2:])
    return out


def loose(text: str) -> str:
    """Case- and width-insensitive form that still keeps symbols ("3" vs "3+")."""
    return " ".join(unicodedata.normalize("NFKC", text or "").casefold().replace("_", " ").split())


def is_generic_name(text: str) -> bool:
    return normalize(text) in _GENERIC_EXE or len(normalize(text)) < 3


class Matcher:
    """Holds a title list (DF or Fangame Archive) in memory for repeated lookups.

    Each title is indexed under its own variants too, so "I wanna A v1.0.0 (Old version)"
    in the list matches a query "I wanna A" fully, not only the other way round.
    """

    def __init__(self, games: list[tuple[int, str, str]]):
        self.games = games  # (id, name, norm)
        self.by_norm: dict[str, list[int]] = {}
        self.keys: list[tuple[int, str]] = []  # (id, indexed form) for fuzzy comparison
        for game_id, name, norm in games:
            forms = {norm} | variants(name) if norm else variants(name)
            for form in forms:
                if form:
                    self.by_norm.setdefault(form, []).append(game_id)
                    self.keys.append((game_id, form))
        self.names = {game_id: name for game_id, name, _norm in games}

    def extended(self, name: str, limit: int = 8) -> list[int]:
        """Titles that are `name` plus more words: "I wanna A old version but with boss" for "I wanna A".

        A following number or sequel word ("I wanna A 2", "I wanna A II", "I wanna A Remake")
        means another game, so those are left out.
        """
        base = loose(strip_suffixes(name))
        if len(normalize(base)) < 4:
            return []
        prefix = base + " "
        out = []
        for game_id, title in self.names.items():
            text = loose(title)
            if not text.startswith(prefix):
                continue
            rest = text[len(prefix):].lstrip(" :-~–—")
            first = rest.split(" ", 1)[0] if rest else ""
            if not first or _SEQUEL.match(first):
                continue
            out.append(game_id)
            if len(out) >= limit:
                break
        return out

    def candidates(self, queries: list[str], limit: int = 6) -> list[dict]:
        keys = set()
        for query in queries:
            if query and not is_generic_name(query):
                keys |= variants(query)
        if not keys:
            return []
        scores: dict[int, float] = {}
        for key in keys:
            for game_id in self.by_norm.get(key, ()):
                scores[game_id] = 1.0
        for key in keys:
            # seq2 is the side SequenceMatcher indexes, so index the query once.
            matcher = SequenceMatcher(None, autojunk=False)
            matcher.set_seq2(key)
            for game_id, form in self.keys:
                if scores.get(game_id) == 1.0:
                    continue
                matcher.set_seq1(form)
                if matcher.real_quick_ratio() < 0.6 or matcher.quick_ratio() < 0.6:
                    continue
                score = matcher.ratio()
                if score >= 0.6 and score > scores.get(game_id, 0.0):
                    scores[game_id] = score
        literal = {loose(q) for q in queries if q} | {loose(strip_suffixes(q)) for q in queries if q}
        exact = {game_id for game_id in scores if loose(self.names[game_id]) in literal}
        ranked = sorted(scores.items(), key=lambda item: (-item[1], item[0] not in exact, item[0]))[:limit]
        return [{"id": game_id, "name": self.names[game_id], "score": round(score, 3),
                 "exact": game_id in exact}
                for game_id, score in ranked]


def judge(candidates: list[dict]) -> tuple[str, str]:
    """Return ("auto" | "check" | "none", reason) for a candidate list."""
    if not candidates:
        return "none", "Delicious Fruitに該当する作品が見つかりませんでした"
    top = candidates[0]["score"]
    second = candidates[1]["score"] if len(candidates) > 1 else 0.0
    if top >= 1.0 and second >= 1.0:
        exact = [c for c in candidates if c.get("exact")]
        if len(exact) == 1 and exact[0] is candidates[0]:
            return "auto", ""
        return "check", "同じ名前の作品がDelicious Fruitに複数あります"
    if top >= 1.0:
        # The only title that matches once case, spacing and versions are ignored.
        # ("I wanna Love the Winter 2" vs "I wanna Love the Winter" is 0.96 alike, yet not a contender.)
        return "auto", ""
    if top >= 0.93 and top - second >= 0.05:
        return "auto", ""
    if top < 0.8:
        return "none", "似た名前の作品はありますが、一致するものは見つかりませんでした"
    return "check", "名前が完全には一致しません"
