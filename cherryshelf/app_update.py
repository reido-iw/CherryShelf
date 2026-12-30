"""Is there a newer Cherry Shelf? One small request to GitHub's public API; it only reports, and the
person downloads the zip from the release page."""

import json
import re
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from . import USER_AGENT

REPO = "reido-iw/CherryShelf"
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"  # never a draft or the "data" prerelease


class UpdateError(RuntimeError):
    pass


def parts(version: str) -> tuple[int, ...]:
    found = re.fullmatch(r"v?(\d+(?:\.\d+)*)", str(version or "").strip())
    numbers = [int(n) for n in found.group(1).split(".")] if found else []
    while numbers and numbers[-1] == 0:
        numbers.pop()  # 1.0 is 1
    return tuple(numbers)


def newer(version: str, than: str) -> bool:
    return parts(version) > parts(than)


def latest() -> dict:
    """{"version", "notes", "date", "url"} of the newest published release."""
    request = Request(LATEST, headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"})
    try:
        with urlopen(request, timeout=20) as response:
            release = json.loads(response.read(2_000_000))
        tag = str(release["tag_name"])
    except HTTPError as exc:
        exc.close()
        raise UpdateError("公開されているバージョンがまだありません" if exc.code == 404 else f"GitHubに確認できませんでした（{exc.code}）") from None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise UpdateError("GitHubに接続できませんでした") from exc
    if not parts(tag):
        raise UpdateError("公開されているバージョンがまだありません")
    return {"version": tag.lstrip("v"), "notes": str(release.get("body") or "")[:6000],
            "date": str(release.get("published_at") or "")[:10], "url": f"https://github.com/{REPO}/releases/tag/{tag}"}
