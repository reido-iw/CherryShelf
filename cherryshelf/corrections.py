"""Corrections to the shared game list, kept as two small CSV files next to the program's source.

    dates.csv   release dates people looked up, for the games Delicious Fruit has no date for
    links.csv   Fangame Archive entries that belong to another (or to no) Delicious Fruit game

tools/make_feed.py applies them once a day for everybody; the maintainer's tab writes them.
"""

import csv
import re
from datetime import datetime
from pathlib import Path

DATES, LINKS = "dates.csv", "links.csv"
_DATE_FIELDS = ["id", "date", "name", "authors", "page"]
_LINK_FIELDS = ["fa_id", "df_id", "was", "title", "name"]


def parse_date(text: str) -> str:
    """"2014", "2014/5" or "2014-05-10" in the stored form; "" for nothing. ValueError for anything else."""
    text = (text or "").strip().replace("/", "-").replace(".", "-")
    if not text:
        return ""
    found = re.fullmatch(r"((?:19|20)\d\d)(?:-(\d{1,2})(?:-(\d{1,2}))?)?", text)
    if not found:
        raise ValueError("日付は 2014、2014/5、2014/5/10 のどれかの形で入れてください")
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


def _write(path: Path, fields: list[str], rows: list[dict]) -> None:
    part = path.with_suffix(".tmp")
    with part.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fields, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    part.replace(path)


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


def set_date(path: Path, game: dict, text: str) -> str:
    date = parse_date(text)
    rows = _rows(path)
    row = next((r for r in rows if r.get("id") == str(game["id"])), None)
    if row is None:
        row = {"id": str(game["id"]), "name": game["name"], "authors": ", ".join(game["authors"]),
               "page": f"https://delicious-fruit.com/game/{game['id']}"}
        rows.append(row)
    row["date"] = date
    _write(path, _DATE_FIELDS, rows)
    return date


def date_rows(path: Path) -> list[dict]:
    return _rows(path)


def read_links(path: Path) -> dict[int, int | None]:
    """{Fangame Archive id: DF id, or None for an entry that belongs to no DF game}."""
    links = {}
    for line in _rows(path):
        try:
            links[int(line["fa_id"])] = int(line["df_id"]) if (line.get("df_id") or "").strip() else None
        except (TypeError, ValueError, KeyError):
            print(f"{path.name}: skipped {line}")
    return links


def link_rows(path: Path) -> list[dict]:
    return _rows(path)


def set_link(path: Path, entry: dict, game: dict | None) -> None:
    """entry: the Fangame Archive row as it is now. Its first link is kept, to be able to go back."""
    rows = _rows(path)
    row = next((r for r in rows if r.get("fa_id") == str(entry["id"])), None)
    if row is None:
        row = {"fa_id": str(entry["id"]), "was": str(entry.get("df_id") or ""), "title": entry["title"]}
        rows.append(row)
    row.update(df_id=str(game["id"]) if game else "", name=game["name"] if game else "")
    _write(path, _LINK_FIELDS, [r for r in rows if r["df_id"] != r["was"]])


def drop_link(path: Path, fa_id: int) -> int | None:
    """Forget a correction; returns the DF id the entry had before."""
    rows = _rows(path)
    row = next((r for r in rows if r.get("fa_id") == str(fa_id)), None)
    if row is None:
        raise ValueError("直した記録が見つかりません")
    _write(path, _LINK_FIELDS, [r for r in rows if r is not row])
    return int(row["was"]) if row["was"] else None
