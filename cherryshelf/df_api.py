"""Read-only client for the public Delicious Fruit API (https://api.delicious-fruit.com).

Scores: the API reports rating on a 0-100 scale (the site shows it divided by 10)
and difficulty on 0-100.
"""

import json
import threading
import time
from datetime import datetime, timedelta
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from . import USER_AGENT

API = "https://api.delicious-fruit.com"
SITE = "https://delicious-fruit.com"
SCREENSHOT_HOST = "https://delicious-fruit.sfo3.digitaloceanspaces.com"
# How DF writes its usual tags. (It keeps one tag whatever the case it is typed in; Fangame Library
# lists them in lower case.)
TAG_NAMES = (
    "Needle Avoidance Adventure Boss Trap Short Gimmick Special Puzzle Medley Meme L_Game Long "
    "Visual_Challenge Sudoku Secrets Barrage Trigger Extra x_Floor Impossible SourPls Collab RNG One_jump "
    "Engine Miku Story Beginner_Friendly Different_Engine Secret Taisa HP Dank 100_Floor Art Horror NSFW "
    "JC Cycle FTFA-like Secret_Santa Mouse BossRush Funny Troll Luck Bosses Quiz Jumpscare Dotkid Trials "
    "Original Nasrano-like Practice Sideways_Gravity Happil Destination Outline Epilepsy_Warning Trash "
    "Beginner Uhuhu_Needle Traps Neon Masterpiece Goner_Game Minigame Required_secrets Pathing_Puzzle "
    "NoMusic Secret_Santa_2022 PP_(maker) Game_Pack FreeTrigger_Users Rose_Gear_Guy Unity Joke Crimson "
    "Remake Touhou Triple_Jump Cloud_I_Wanna Copyright VVVVVV Lumo Chase Pathing Online Line_Needle "
    "Collectathon Classic Happilous Yakisoban Boshy Mashing NoBoss Jump_Refreshers Backtrack Undertale "
    "Kamilia Experimental Precision Difficulty_Selection Christmas Sudoku_Jam Multiplayer Easy Halloween "
    "Atmosphere Legend Piano Killer_Cursor Clickteam Spherical_projection Spherical_Gravity "
    "Humanly_Impossible Yumenikki Very_Long Difficult Boshy-like  Music Hard "
    "Death_Grips "
).split()
PAGE_SIZE = 50  # the API caps one page at 50 games


DOWN = "Delicious Fruitのサーバーが一時的に応答していません。少し待ってからもう一度試してください"
OFFLINE = "Delicious Fruitに接続できませんでした。ネットの接続を確認してください"


class DFError(RuntimeError):
    status = 0  # the HTTP status, when there was one


class DFUnreachable(DFError):
    """No connection, or the site is down or busy: the same request can work later."""


def game_page_url(game_id: int) -> str:
    return f"{SITE}/game/{int(game_id)}"


def screenshot_url(game_id: int, screenshot_id: int) -> str:
    return f"{SCREENSHOT_HOST}/{int(game_id)}_{int(screenshot_id):08x}"


class _Pace:
    """However fast somebody clicks, one program sends Delicious Fruit at most BURST requests at once
    and PER_SECOND after that; the rest wait their turn."""
    BURST, PER_SECOND = 30, 3.0

    def __init__(self):
        self.lock, self.free, self.at = threading.Lock(), float(self.BURST), time.monotonic()

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            self.free = min(self.BURST, self.free + (now - self.at) * self.PER_SECOND) - 1
            self.at = now
            pause = max(0.0, -self.free / self.PER_SECOND)
        if pause:
            time.sleep(pause)


_pace = _Pace()


def _get(path: str, params: dict | None = None, timeout: float = 20.0, retries: int = 3):
    url = f"{API}{path}" + (f"?{urlencode(params)}" if params else "")
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    for attempt in range(retries + 1):
        _pace.wait()
        try:
            with urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except HTTPError as exc:
            if exc.code == 429 and attempt < retries:
                wait = exc.headers.get("Retry-After") or exc.headers.get("RateLimit-Reset") or "30"
                exc.close()
                time.sleep(min(max(float(wait), 1.0), 300.0))
                continue
            if exc.code >= 500 and attempt < retries:
                exc.close()
                time.sleep(2 ** attempt)
                continue
            if exc.code >= 500:
                raise DFError(DOWN) from exc
            raise DFError(f"Delicious Fruitから取得できませんでした（{exc.code} {path}）") from exc
        except (OSError, ValueError) as exc:
            if attempt < retries:
                time.sleep(2 ** attempt)
                continue
            raise DFError(OFFLINE) from exc
    raise DFError(DOWN)


def _number(value, divisor: float = 1.0):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return round(number / divisor, 2) if 0 <= number <= 100 else None


def _authors(value) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    return [name.strip() for name in value if isinstance(name, str) and name.strip()]


def normalize_game(item: dict) -> dict:
    return {
        "id": int(item["id"]),
        "name": " ".join((item.get("name") or "").split()),
        "sortname": (item.get("sortname") or "").strip(),
        "authors": _authors(item.get("author")),
        "url": (item.get("url") or "").strip(),
        "speedrun_url": (item.get("url_spdrn") or item.get("urlSpdrn") or "").strip(),
        "rating": _number(item.get("rating"), 10),
        "difficulty": _number(item.get("difficulty")),
        "rating_count": int(item.get("rating_count") or 0),
        "date_created": (item.get("date_created") or item.get("dateCreated") or "")[:10],
    }


def fetch_games_page(page: int, *, order_col: str = "date_created", order_dir: str = "DESC",
                     created_from: str = "", created_to: str = "") -> list[dict]:
    params = {"limit": PAGE_SIZE, "page": page, "orderCol": order_col, "orderDir": order_dir}
    if created_from:
        params["createdFrom"] = created_from
    if created_to:
        params["createdTo"] = created_to
    rows = _get("/games", params, timeout=60.0)
    if not isinstance(rows, list):
        raise DFError("Unexpected game list from Delicious Fruit.")
    return [normalize_game(row) for row in rows if isinstance(row, dict) and row.get("id") is not None]


def game_count() -> int:
    data = _get("/games/count")
    return int(data.get("count") or 0) if isinstance(data, dict) else 0


def fetch_detail(game_id: int) -> dict:
    data = _get(f"/composite/games/{int(game_id)}/all", retries=1)  # someone is waiting for the page
    if not isinstance(data, dict) or data.get("id") is None:
        raise DFError("Unexpected game detail from Delicious Fruit.")
    game = normalize_game(data)
    summary = data.get("ratings") if isinstance(data.get("ratings"), dict) else {}
    if game["rating"] is None:
        game["rating"] = _number(summary.get("rating"), 10)
    if game["difficulty"] is None:
        game["difficulty"] = _number(summary.get("difficulty"))
    game["collab"] = bool(data.get("collab"))
    # The creator's own remark is a review flagged owner_review; the composite answer
    # carries it as ownerBio (an object) and leaves owner_bio empty, and the
    # reviews list skips it. Older games may still have a plain owner_bio text.
    bio = data.get("ownerBio")
    owner = _reviews([bio])[0] if isinstance(bio, dict) and not bio.get("removed") else None
    plain = data.get("owner_bio") if isinstance(data.get("owner_bio"), str) else ""
    if owner is None and plain.strip():
        owner = {"tags": [], "id": None, "user": "", "rating": None, "difficulty": None,
                 "comment": plain.strip(), "date": "", "likes": 0, "owner": True}
    game["owner_comment"] = owner
    game["tags"] = [
        {"name": tag.get("name"), "count": int(tag.get("count") or 0)}
        for tag in data.get("tags") or [] if isinstance(tag, dict) and tag.get("name")
    ]
    game["screenshots"] = [
        {"url": screenshot_url(game["id"], shot["id"]), "by": shot.get("user_name") or "",
         "description": shot.get("description") or ""}
        for shot in data.get("screenshots") or []
        if isinstance(shot, dict) and shot.get("id") is not None
        and shot.get("approved") and not shot.get("removed")
    ]
    # The composite answer only carries the latest few reviews; fetch_reviews pages through the rest.
    game["reviews"] = _reviews(data.get("reviews"))
    game.pop("rating_count")  # not part of this answer; the cached list value is kept
    game["page_url"] = game_page_url(game["id"])
    return game


def _reviews(entries) -> list[dict]:
    reviews = []
    for review in entries or []:
        if not isinstance(review, dict) or review.get("removed"):
            continue
        tags = [tag.get("name") for tag in review.get("tags") or []
                if isinstance(tag, dict) and tag.get("name")]
        reviews.append({
            "tags": tags,
            "id": review.get("id"),
            "game_id": review.get("game_id"),
            "user_id": review.get("user_id"),
            "user": review.get("user_name") or "Anonymous",
            "rating": _number(review.get("rating"), 10),
            "difficulty": _number(review.get("difficulty")),
            "comment": (review.get("comment") or "").strip(),
            "date": (review.get("date_created") or "")[:10],
            "likes": int(review.get("like_count") or 0),
            "owner": bool(review.get("owner_review")),
        })
    return reviews


REVIEW_PAGE = 50
REVIEW_PAGES_MAX = 40  # 2,000 reviews; the most reviewed games have about 1,500


def fetch_reviews(game_id: int, page: int = 0) -> list[dict]:
    rows = _get(f"/games/{int(game_id)}/reviews",
                {"limit": REVIEW_PAGE, "page": max(0, int(page)), "textReviewsFirst": "true",
                 "includeOwnerReview": "false"})
    return _reviews(rows if isinstance(rows, list) else [])


def fetch_user_reviews(user_id: int) -> list[dict]:
    """Every review a user has posted (public, 50 a page)."""
    reviews = []
    for page in range(400):
        rows = _get(f"/users/{int(user_id)}/reviews", {"page": page}, timeout=60.0)
        rows = rows if isinstance(rows, list) else []
        reviews += _reviews(rows)
        if len(rows) < REVIEW_PAGE:
            break
        time.sleep(0.2)
    return reviews


def fetch_screenshot_index() -> dict[int, str]:
    """The picture of every game that has an approved screenshot, in one call.

    The game list has no pictures; without this a game shows one only after its page was opened.
    The newest screenshot is used, as the game page lists them newest first.
    """
    rows = _get("/screenshots", timeout=120.0)
    best: dict[int, int] = {}
    for shot in rows if isinstance(rows, list) else []:
        if not isinstance(shot, dict) or shot.get("approved") is not True or shot.get("removed"):
            continue
        game_id, shot_id = shot.get("game_id"), shot.get("id")
        if game_id is None or shot_id is None:
            continue
        if int(shot_id) > best.get(int(game_id), -1):
            best[int(game_id)] = int(shot_id)
    return {game_id: screenshot_url(game_id, shot_id) for game_id, shot_id in best.items()}


def fetch_all_reviews(game_id: int) -> list[dict]:
    """Every review, most liked first. The API has no like order, so all pages are read."""
    reviews = []
    for page in range(REVIEW_PAGES_MAX):
        rows = fetch_reviews(game_id, page)
        reviews += rows
        if len(rows) < REVIEW_PAGE:
            break
    seen, unique = set(), []
    for review in reviews:
        key = review["id"] if review["id"] is not None else id(review)
        if key not in seen:
            seen.add(key)
            unique.append(review)
    # most likes first; among equal likes, written reviews first, then newer first
    unique.sort(key=lambda r: r["date"], reverse=True)
    unique.sort(key=lambda r: (-r["likes"], not r["comment"]))
    return unique


def _year_windows(first_year: int = 2008) -> list[tuple[str, str]]:
    # DF answers deep pages slowly (a page offset of several thousand takes ~20 s),
    # so a full sync walks one creation year at a time to keep every offset small.
    # Very old entries carry placeholder dates such as 2000-01-01, hence the first window.
    # createdTo is a moment, not a day: "2015-12-31" stops at midnight and drops games
    # created later that day, so each window runs to the next window's first instant
    # (games exactly at midnight come twice and are merged by id).
    windows = [("1900-01-01", f"{first_year}-01-01")]
    windows += [(f"{year}-01-01", f"{year + 1}-01-01") for year in range(first_year, datetime.now().year + 2)]
    return windows


def sync_games(db, *, full: bool, progress=None, cancel=None, delay: float = 0.2) -> int:
    """Copy the DF game list into the local cache.

    Pages are ordered by name, never by date: hundreds of games share a date
    (2000-01-01 placeholders, same-day releases) and the API's order among equal
    dates changes between requests, which made date-ordered paging skip games.
    full=False only reads games created in the last 45 days.
    """
    total = game_count() if full else 0
    saved = 0
    if full:
        windows = _year_windows()
    else:
        since = (datetime.now() - timedelta(days=45)).strftime("%Y-%m-%d")
        windows = [(since, f"{datetime.now().year + 1}-12-31")]
    for created_from, created_to in windows:
        page = 0
        while True:
            if cancel is not None and cancel.is_set():
                return saved
            games = fetch_games_page(page, order_col="name", order_dir="ASC",
                                     created_from=created_from, created_to=created_to)
            if not games:
                break
            saved += db.upsert_df_games(games)
            if progress:
                progress(saved, total)
            if len(games) < PAGE_SIZE:
                break
            page += 1
            time.sleep(delay)
    return saved


# ---- account (needs the token the DF site issues at login) ---------------------

def _auth_request(method: str, path: str, token: str, timeout: float = 20.0):
    request = Request(f"{API}{path}", method=method, headers={
        "User-Agent": USER_AGENT, "Accept": "application/json", "Authorization": f"Bearer {token}"})
    _pace.wait()
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read()
    except HTTPError as exc:
        code = exc.code
        exc.close()
        if code in (401, 403):
            raise DFAuthError("Delicious Fruitのログインが切れました。もう一度ログインしてください。") from None
        if code >= 500 or code == 429:
            raise DFUnreachable(DOWN) from None
        error = DFError(f"Delicious Fruitに送れませんでした（{code} {path}）")
        error.status = code
        raise error from None
    except (OSError, HTTPException) as exc:
        raise DFUnreachable(OFFLINE) from exc
    return json.loads(body) if body.strip() else None


class DFAuthError(DFError):
    pass


def refresh_login(token: str) -> dict:
    """Validate a token and get the user with a fresh token: {"id", "name", "token"}."""
    data = _auth_request("POST", "/auth/refresh", token)
    if not isinstance(data, dict) or not data.get("token") or data.get("id") is None:
        raise DFAuthError("Delicious Fruitのログイン情報を確認できませんでした。")
    return {"id": int(data["id"]), "name": data.get("name") or "", "token": data["token"]}


LIST_PATHS = {"clear": "clear", "favorite": "favorite", "bookmark": "bookmark"}


def set_mark(token: str, kind: str, game_id: int, on: bool) -> None:
    _auth_request("PUT" if on else "DELETE", f"/lists/{LIST_PATHS[kind]}/{int(game_id)}", token)


def set_review_like(token: str, review_id: int, user_id: int, on: bool) -> None:
    """Like or unlike a review. The API cannot tell which reviews a user already liked."""
    _auth_request("PUT" if on else "DELETE", f"/reviews/{int(review_id)}/likes/{int(user_id)}", token)


def _ids(rows) -> list[int]:
    if rows is not None and not isinstance(rows, list):  # an odd answer must not empty the lists here
        raise DFError("Delicious Fruitのリストを読めませんでした")
    out = []
    for row in rows or []:
        if isinstance(row, dict):
            value = row.get("gameId", row.get("game_id", row.get("id")))
            if value is not None:
                out.append(int(value))
    return out


def user_lists(token: str, user_id: int) -> dict[str, list[int]]:
    return {
        "clear": _ids(_get(f"/lists/clears/{int(user_id)}", timeout=60.0)),
        "favorite": _ids(_get(f"/lists/favorites/{int(user_id)}", timeout=60.0)),
        "bookmark": _ids(_auth_request("GET", f"/lists/bookmarks/{int(user_id)}", token, timeout=60.0)),
    }
