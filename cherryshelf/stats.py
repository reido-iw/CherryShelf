"""Numbers for the statistics page: play time, deaths and clears, by month, day and game.

"seconds" is the time the games themselves show, or what was written down for a clear, or for a game that has
neither how long it was open. "open" is how long the games were open.

Sessions carry a date since v0.6 (table plays). Play time and deaths from before have none, so they
are part of the all-time totals only."""

from collections import defaultdict
from datetime import date, datetime

from .library import clock_seconds

TOP = 10


def _months(year: int, today: date) -> list[str]:
    if year:
        return [f"{year}-{m:02d}" for m in range(1, 13)]
    first = today.year * 12 + today.month - 12
    return [f"{n // 12}-{n % 12 + 1:02d}" for n in range(first, first + 12)]


def build(db, year: int = 0, today: date | None = None, mine: dict | None = None) -> dict:
    """mine: the user's own ratings {DF id: [rating, difficulty]}. Given, only they count: a game the user has
    not rated has no difficulty then, whatever DF says."""
    def hard(df_id, game):
        if mine is not None:
            return (mine.get(str(df_id)) or [None, None])[1]
        return (game or {}).get("difficulty")

    def liked(df_id, game):
        return (mine.get(str(df_id)) or [None, None])[0] if mine is not None else (game or {}).get("rating")

    today = today or datetime.now().date()
    owned = {o["id"]: o for o in db.list_owned()}
    every = db.plays()
    clears = []
    marked = db.cleared_ids()
    records = db.records()
    known = db.df_games_by_id(marked | {int(key[3:]) for key, record in records.items() if key.startswith("df:") and record["cleared_at"]})

    def written(record):
        return {k: record.get(k) for k in ("shot", "deaths", "time", "video", "memo", "seq")} if record else {}

    for key, record in records.items():
        if not record["cleared_at"]:
            continue
        kind, _, number = key.partition(":")
        game = known.get(int(number)) if kind == "df" else None
        own = next((o for o in owned.values() if o["id"] == int(number)), None) if kind == "own" else \
            next((o for o in owned.values() if o.get("df_id") == int(number)), None)
        clears.append({"date": record["cleared_at"][:10], "title": (game or {}).get("name") or (own or {}).get("title") or "?",
                       "authors": (game or own or {}).get("authors") or [],
                       "df_id": int(number) if kind == "df" else None, "owned_id": (own or {}).get("id"),
                       "difficulty": hard(number, game) if kind == "df" else record["difficulty"],
                       "rating": liked(number, game) if kind == "df" else record["rating"], **written(record)})

    # which clear it was, counted from the first one. Those without a date come before all others: they were
    # mostly marked on DF before there was a diary. Within a day they stay in the order they were marked.
    undated = sum(1 for n in marked - {c["df_id"] for c in clears if c["df_id"]} if n in known)
    clears.sort(key=lambda c: (c["difficulty"] is None, -(c["difficulty"] or 0), c["title"].casefold()), reverse=True)
    clears.sort(key=lambda c: (c["date"], c["seq"] or 0))
    for i, c in enumerate(clears):
        c["no"] = undated + i + 1

    years = sorted({int(p["started_at"][:4]) for p in every} | {int(c["date"][:4]) for c in clears} | {today.year}, reverse=True)
    prefix = f"{year}-" if year else ""
    plays = [p for p in every if p["started_at"].startswith(prefix)]
    dated = [c for c in clears if c["date"].startswith(prefix)]

    def key_of(p):
        return ("df", p["df_id"]) if p["df_id"] else ("own", p["owned_id"])

    clocks: dict = {}  # the games' own times, over all save data
    for o in owned.values():
        if o["clock_total"] is not None:
            key = ("df", o["df_id"]) if o.get("df_id") else ("own", o["id"])
            clocks[key] = max(clocks.get(key, 0), o["clock_total"])
    # sessions from before their time was kept share what the game's own time has beyond the others
    unread = defaultdict(list)
    for p in every:
        key = key_of(p)
        if key in clocks and p["clock"] is None:
            unread[key].append(p)
    for key, group in unread.items():
        rest, opened = clocks[key] - sum(p["seconds"] for p in every if key_of(p) == key), sum(p["open"] for p in group)
        for p in group:
            p["seconds"] = int(p["open"] * min(1, max(0, rest) / opened)) if opened else 0
    timed = set(clocks) | {key_of(p) for p in every if p["clock"]}  # the others: how long they were open
    for p in every:
        if key_of(p) not in timed:
            p["seconds"] = p["open"]

    games: dict = {}
    months = {m: {"month": m, "seconds": 0, "open": 0, "deaths": 0, "clears": 0, "days": 0} for m in _months(year, today)}
    days: dict = defaultdict(lambda: {"seconds": 0, "open": 0, "deaths": 0, "games": {}, "clears": []})
    for p in plays:
        new = {"title": p["df_name"] or p["title"], "df_id": p["df_id"], "owned_id": p["owned_id"], "seconds": 0, "open": 0, "deaths": 0}
        day = days[p["started_at"][:10]]
        for box in (games.setdefault(key_of(p), dict(new)), day["games"].setdefault(key_of(p), dict(new)),
                    day, months.get(p["started_at"][:7])):
            if box is not None:
                box["seconds"] += p["seconds"]
                box["open"] += p["open"]
                box["deaths"] += p["deaths"]
    for c in dated:
        days[c["date"]]["clears"].append(c)
        if c["date"][:7] in months:
            months[c["date"][:7]]["clears"] += 1
    for key, day in days.items():
        if day["games"] and key[:7] in months:
            months[key[:7]]["days"] += 1
    if not year:  # the counters of the catalog know more than the diary
        for o in owned.values():
            key = ("df", o["df_id"]) if o.get("df_id") else ("own", o["id"])
            box = games.setdefault(key, {"title": o["df_name"] or o["title"], "df_id": o.get("df_id"), "owned_id": o["id"], "seconds": 0, "open": 0, "deaths": 0})
            box["open"] = max(box["open"], o.get("open_seconds") or 0)
            box["seconds"] = max(clocks.get(key, 0), box["seconds"]) if key in timed else box["open"]
            box["deaths"] = max(box["deaths"], o.get("deaths_total") or 0)
    for box in games.values():
        box["owned_id"] = box["owned_id"] if box["owned_id"] in owned else None

    cleared = [dict(c) for c in dated]
    if not year:
        own_of = {o["df_id"]: o["id"] for o in owned.values() if o.get("df_id")}
        for n in marked - {c["df_id"] for c in clears if c["df_id"]}:  # marked on DF, without a date here
            game = known.get(n)
            if game:
                cleared.append({"date": "", "title": game["name"], "authors": game["authors"], "df_id": n, "owned_id": own_of.get(n), "difficulty": hard(n, game), "rating": liked(n, game),
                                **written(records.get(f"df:{n}"))})
    for c in cleared:  # a time written down counts when it is more than what was read, or nothing was
        seconds = clock_seconds(c.get("time")) or 0
        if seconds:
            key = ("df", c["df_id"]) if c["df_id"] else ("own", c["owned_id"])
            box = games.setdefault(key, {"title": c["title"], "df_id": c["df_id"], "owned_id": c["owned_id"], "seconds": 0, "open": 0, "deaths": 0})
            box["seconds"] = max(box["seconds"], seconds) if key in timed else seconds
    # for looking back: what the whole diary and the catalog know about each of them
    total, opened = defaultdict(int), defaultdict(int)
    for p in every:
        total[key_of(p)] += p["deaths"]
        opened[key_of(p)] += p["open"]
    for o in owned.values():
        key = ("df", o["df_id"]) if o.get("df_id") else ("own", o["id"])
        total[key] = max(total[key], o.get("deaths_total") or 0)
        opened[key] = max(opened[key], o.get("open_seconds") or 0)
    for c in cleared:
        key = ("df", c["df_id"]) if c["df_id"] else ("own", c["owned_id"])
        deaths = total.get(key, 0)
        if not c.get("time") and clocks.get(key):  # nothing written down: the game's own time
            c["time"] = "{}:{:02d}:{:02d}".format(clocks[key] // 3600, clocks[key] // 60 % 60, clocks[key] % 60)
        c["open"] = opened.get(key, 0)
        c["deaths"] = c["deaths"] if c.get("deaths") is not None else deaths or None
    cleared.sort(key=lambda c: (c["difficulty"] is None, -(c["difficulty"] or 0), c["title"].casefold()))
    played = [g for g in games.values() if g["seconds"] or g["open"] or g["deaths"]]
    return {
        "year": year, "years": years, "since": every[0]["started_at"][:10] if every else "",
        "seconds": sum(g["seconds"] for g in games.values()), "open": sum(g["open"] for g in games.values()), "deaths": sum(g["deaths"] for g in games.values()),
        "clears": len(cleared), "undated_clears": len(cleared) - len(dated), "days": sum(1 for d in days.values() if d["games"]),
        "games": len(played), "months": list(months.values()),
        "calendar": {k: {**v, "games": sorted(v["games"].values(), key=lambda g: (-g["seconds"], -g["open"]))} for k, v in days.items()},
        "by_time": sorted((g for g in played if g["seconds"]), key=lambda g: -g["seconds"])[:TOP],
        "by_deaths": sorted((g for g in played if g["deaths"]), key=lambda g: -g["deaths"])[:TOP],
        "cleared": cleared,  # hardest first, those without a difficulty last
    }
