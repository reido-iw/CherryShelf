"""Corrections to the shared game list, kept as three small CSV files next to the program's source.

    dates.csv   release dates people looked up, for games without a date or with a wrong one
    links.csv   Fangame Library entries that belong to another (or to no) Delicious Fruit game
    packs.csv   games of the packs that a site did not have: whether the one of that name there now is the same

tools/make_feed.py and make_packs.py apply them once a day for everybody.
"""

import csv
import re
from datetime import datetime
from pathlib import Path

from .matcher import loose

DATES, LINKS, PACKS = "dates.csv", "links.csv", "packs.csv"


def parse_date(text: str) -> str:
    """"2014", "2014/5" or "2014-05-10" in the stored form; "" for nothing. ValueError for anything else."""
    text = (text or "").strip().replace("/", "-").replace(".", "-")
    if not text:
        return ""
    found = re.fullmatch(r"((?:19|20)\d\d)(?:-(\d{1,2})(?:-(\d{1,2}))?)?", text)
    if not found:
        raise ValueError("日付は 2014、2014/5、2014/5/10 のどれかの形で入力してください")
    year, month, day = (int(n) if n else None for n in found.groups())
    try:
        datetime(year, month or 1, day or 1)
    except ValueError:
        raise ValueError("その日付はありません") from None
    return "-".join([f"{year}"] + [f"{n:02d}" for n in (month, day) if n])


def _rows(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def read_dates(path: Path) -> dict[int, str]:
    """{DF id: date}. A line with a mistake is reported and skipped, so one typo never stops the daily list."""
    dates = {}
    for line in _rows(path):
        try:
            if date := parse_date(line.get("date")):
                dates[int(line["id"])] = date
        except (TypeError, ValueError, KeyError):
            print(f"{path.name}: skipped {line}")
    return dates


def read_links(path: Path) -> dict[int, int | None]:
    """{Fangame Library id: DF id, or None for an entry that belongs to no DF game}."""
    links = {}
    for line in _rows(path):
        try:
            links[int(line["fa_id"])] = int(line["df_id"]) if (line.get("df_id") or "").strip() else None
        except (TypeError, ValueError, KeyError):
            print(f"{path.name}: skipped {line}")
    return links


def read_packs(path: Path) -> tuple[dict[str, dict], set[tuple[str, str]]]:
    """({title as loose() gives it: {"df": id, "fa": id}} of the games that are the same, every (title, found) that was answered)."""
    same, answered = {}, set()
    for line in _rows(path):
        try:
            title, (site, number) = loose(line["title"]), line["found"].split(":")
            if site not in ("df", "fa"):
                raise ValueError(site)
            if line.get("same") == "1":
                same.setdefault(title, {})[site] = int(number)
            answered.add((title, line["found"]))
        except (TypeError, ValueError, KeyError, AttributeError):
            print(f"{path.name}: skipped {line}")
    return same, answered
