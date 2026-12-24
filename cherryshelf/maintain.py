"""GitHub side of the maintainer's tab: how the daily list went, and sending corrections.

Uses the git and gh programs the maintainer is logged in with, so no key is stored in the app.
Only copies with the maintainer's file (Api._direct_allowed) ever get here."""

import json
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .corrections import DATES, LINKS

REPO = "reido-iw/CherryShelf"
WORKFLOW = "data.yml"


def _run(args: list[str], cwd: Path, timeout: int = 40) -> str:
    program = shutil.which(args[0])
    if not program:
        raise RuntimeError(f"{args[0]} が見つかりません")
    try:
        done = subprocess.run([program, *args[1:]], cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout, creationflags=0x08000000,
                              env={**os.environ, "GH_PROMPT_DISABLED": "1", "GIT_TERMINAL_PROMPT": "0"})
    except subprocess.TimeoutExpired:
        raise RuntimeError("GitHubからの応答がありませんでした") from None
    if done.returncode:
        raise RuntimeError((done.stderr or done.stdout).strip()[-400:] or f"{args[0]} が失敗しました")
    return done.stdout


def feed_status(root: Path) -> dict:
    """The last runs of the daily job, and the list that is published now."""
    with ThreadPoolExecutor(2) as pool:
        runs = pool.submit(_run, ["gh", "run", "list", "-R", REPO, "--workflow", WORKFLOW, "-L", "7", "--json",
                                  "status,conclusion,createdAt,event,url"], root)
        info = pool.submit(_run, ["gh", "release", "download", "data", "-R", REPO, "-p", "feed.json", "-O", "-"], root)
        return {"runs": json.loads(runs.result()), "info": json.loads(info.result())}


def rebuild(root: Path) -> None:
    _run(["gh", "workflow", "run", WORKFLOW, "-R", REPO], root)


def _files(root: Path) -> list[str]:
    return [name for name in (DATES, LINKS) if (root / name).is_file()]


def unsent(root: Path) -> bool | None:
    """Whether the corrections here differ from the last commit; None where there is no repository."""
    if not (root / ".git").exists() or not shutil.which("git"):
        return None
    return bool(_run(["git", "status", "--porcelain", "--", DATES, LINKS], root).strip())


def publish(root: Path) -> bool:
    """Commit the two files, nothing else, and push."""
    if unsent(root) is None:
        raise RuntimeError("このフォルダはGitのリポジトリではないので送れません")
    files = _files(root)
    changed = bool(unsent(root))
    if changed:
        _run(["git", "add", "--", *files], root)
        _run(["git", "commit", "-m", "Corrections to the game list", "--", *files], root)
    _run(["git", "push"], root, timeout=60)
    return changed
