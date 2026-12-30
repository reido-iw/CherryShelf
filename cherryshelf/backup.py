"""Backups of the catalog: what the person made in the app, not what can be downloaded again.

A backup is a zip with catalog.json (games, folders, clear records, notes, settings), the wallpapers
and, if wanted, the screenshots. The games themselves and the Delicious Fruit login are never in it.
"""

import json
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath

FORMAT = 1
KEEP_AUTO = 14


def write(path: Path, catalog: dict, wallpapers: Path, shots: Path | None) -> int:
    """Write the zip next to path first, so a failure never leaves half a backup. Return its size."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("catalog.json", json.dumps(catalog, ensure_ascii=False, indent=1))
            for name, folder in (("wallpapers", wallpapers), ("Screenshots", shots)):
                if folder is None or not folder.is_dir():
                    continue
                for file in sorted(folder.rglob("*")):
                    if file.is_file():
                        # pictures are compressed already
                        zf.write(file, f"{name}/{file.relative_to(folder).as_posix()}", zipfile.ZIP_STORED)
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)
    return path.stat().st_size


def read(path: Path) -> dict:
    """The catalog in a backup; ValueError when the file is not one."""
    try:
        with zipfile.ZipFile(path) as zf:
            catalog = json.loads(zf.read("catalog.json").decode("utf-8"))
            names = zf.namelist()
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as exc:
        raise ValueError("Cherry Shelfのバックアップではありません") from exc
    if not isinstance(catalog, dict) or catalog.get("app") != "cherryshelf" or not isinstance(catalog.get("owned"), list):
        raise ValueError("Cherry Shelfのバックアップではありません")
    if int(catalog.get("format") or 0) > FORMAT:
        raise ValueError("新しいバージョンのCherry Shelfで作られたバックアップです")
    catalog["shot_count"] = sum(n.startswith("Screenshots/") and n.count("/") == 2 for n in names)
    return catalog


def restore_files(path: Path, wallpapers: Path, shots: Path) -> int:
    """Put back pictures that are missing. Files that exist are never overwritten."""
    count = 0
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            parts = PurePosixPath(info.filename.replace("\\", "/")).parts
            if info.is_dir() or len(parts) < 2 or parts[0] not in ("wallpapers", "Screenshots"):
                continue
            base = wallpapers if parts[0] == "wallpapers" else shots
            if any(p in ("..", ".") or ":" in p for p in parts):
                continue
            target = base.joinpath(*parts[1:])
            if target.exists():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(zf.read(info))
            count += 1
    return count


def list_auto(folder: Path) -> list[dict]:
    if not folder.is_dir():
        return []
    files = sorted(folder.glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)
    return [{"path": str(p), "name": p.name, "size": p.stat().st_size,
             "date": datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds"),
             "before_restore": p.name.startswith("before-restore")} for p in files]


def prune(folder: Path) -> None:
    """Keep the newest automatic backups. Only files this app named are touched."""
    for prefix in ("auto-", "before-restore-"):
        for old in sorted(folder.glob(f"{prefix}*.zip"), key=lambda p: p.name, reverse=True)[KEEP_AUTO:]:
            old.unlink(missing_ok=True)
