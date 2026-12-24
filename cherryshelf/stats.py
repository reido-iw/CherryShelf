"""Numbers for the statistics page: play time, deaths and clears, by month, day and game.

Sessions carry a date since v0.6 (table plays). Play time and deaths from before have none, so they
are part of the all-time totals only."""

from collections import defaultdict
from datetime import date, datetime

TOP = 8


def _months(year: int, today: date) -> list[str]:
    if year:
        return [f"{year}-{m:02d}" for m in range(1, 13)]
    first = today.year * 12 + today.month - 12
    return [f"{n // 12}-{n % 12 + 1:02d}" for n in range(first, first + 12)]


def build(db, year: int = 0, today: date | None = None) -> dict:
    today = today or datetime.now().date()
    owned = {o["id"]: o for o in db.list_owned()}
    every = db.plays()
    clears = []
    marked = db.cleared_ids()

    for key, record in db.records().items():
        if not record["cleared_at"]:
            continue
        kind, _, number = key.partition(":")
        game = db.df_game(int(number)) if kind == "df" else None
        own = next((o for o in owned.values() if o["id"] == int(number)), None) if kind == "own" else \
            next((o for o in owned.values() if o.get("df_id") == int(number)), None)
        clears.append({"date": record["cleared_at"][:10], "title": (game or {}).get("name") or (own or {}).get("title") or "?",
                       "df_id": int(number) if kind == "df" else None, "owned_id": (own or {}).get("id"),
                       "difficulty": (game or {}).get("difficulty")})

    years = sorted({int(p["started_at"][:4]) for p in every} | {int(c["date"][:4]) for c in clears} | {today.year}, reverse=True)
    prefix = f"{year}-" if year else ""
    plays = [p for p in every if p["started_at"].startswith(prefix)]
    dated = [c for c in clears if c["date"].startswith(prefix)]

    def key_of(p):
        return ("df", p["df_id"]) if p["df_id"] else ("own", p["owned_id"])

    games: dict = {}
    months = {m: {"month": m, "seconds": 0, "deaths": 0, "clears": 0} for m in _months(year, today)}
    days: dict = defaultdict(lambda: {"seconds": 0, "deaths": 0, "games": {}, "clears": []})
    for p in plays:
        title = p["df_name"] or p["title"]
        day = days[p["started_at"][:10]]
        for box in (games.setdefault(key_of(p), {"title": title, "df_id": p["df_id"], "owned_id": p["owned_id"], "seconds": 0, "deaths": 0}),
                    day["games"].setdefault(key_of(p), {"title": title, "df_id": p["df_id"], "owned_id": p["owned_id"], "seconds": 0, "deaths": 0}),
                    day, months.get(p["started_at"][:7])):
            if box is not None:
                box["seconds"] += p["seconds"]
                box["deaths"] += p["deaths"]
    for c in dated:
        days[c["date"]]["clears"].append(c["title"])
        if c["date"][:7] in months:
            months[c["date"][:7]]["clears"] += 1
    if not year:  # the counters of the catalog know more than the diary
        for o in owned.values():
            key = ("df", o["df_id"]) if o.get("df_id") else ("own", o["id"])
            box = games.setdefault(key, {"title": o["df_name"] or o["title"], "df_id": o.get("df_id"), "owned_id": o["id"], "seconds": 0, "deaths": 0})
            box["seconds"] = max(box["seconds"], o.get("play_seconds") or 0)
            box["deaths"] = max(box["deaths"], o.get("deaths_total") or 0)
    for box in games.values():
        box["owned_id"] = box["owned_id"] if box["owned_id"] in owned else None

    difficulties = [c["difficulty"] for c in dated if c["difficulty"] is not None]
    cleared = len(dated)
    if not year:
        known = {c["df_id"] for c in clears if c["df_id"]}
        extra = marked - known
        cleared += len(extra)
        difficulties += [g["difficulty"] for g in map(db.df_game, extra) if g and g["difficulty"] is not None]
    buckets = [0] * 10
    for d in difficulties:
        buckets[min(9, max(0, int(d // 10)))] += 1
    hardest = max((c for c in dated if c["difficulty"] is not None), key=lambda c: c["difficulty"], default=None)
    played = [g for g in games.values() if g["seconds"] or g["deaths"]]
    return {
        "year": year, "years": years, "since": every[0]["started_at"][:10] if every else "",
        "seconds": sum(g["seconds"] for g in games.values()), "deaths": sum(g["deaths"] for g in games.values()),
        "clears": cleared, "undated_clears": cleared - len(dated), "days": sum(1 for d in days.values() if d["games"]),
        "games": len(played), "months": list(months.values()),
        "calendar": {k: {**v, "games": sorted(v["games"].values(), key=lambda g: -g["seconds"])} for k, v in days.items()},
        "by_time": sorted((g for g in played if g["seconds"]), key=lambda g: -g["seconds"])[:TOP],
        "by_deaths": sorted((g for g in played if g["deaths"]), key=lambda g: -g["deaths"])[:TOP],
        "difficulty": buckets, "hardest": hardest,
    }
