"""Save data: where a game keeps it, dated backups of it, and a place of its own for each game.

Game Maker 8 games write beside their exe. GameMaker Studio games write to %LOCALAPPDATA%\\<name>,
where <name> is the project's name: every game made from the same engine without renaming the project
("IWBT_Studio_Engine_YoYoYo_Edition_v1_22") shares one folder and overwrites the others' saves.
Such a game can be started with LOCALAPPDATA pointing to a folder of its own.

Nothing here deletes or moves a save. Backups are zips of the files as they were:
    info.json, game/<path beside the exe>, local/<path in the Studio folder>
"""

import hashlib
import json
import os
import re
import shutil
import struct
import zipfile
from datetime import datetime
from pathlib import Path

from . import library

FORMAT = 1
KEEP = 30                       # backups kept per game
MAX_FILE = 5 * 1024 * 1024      # real saves are a few KB; bigger files are the game's own data
_GENERIC = re.compile(r"engine|template|example|^project\d*$|^untitled|^(new_?)?game\d*$", re.I)
_PICTURES = (".png", ".bmp", ".jpg", ".jpeg", ".gif", ".ogg", ".mp3", ".wav")


def studio_name(game_dir: Path) -> str | None:
    """The name of the folder a GameMaker Studio game saves to, from the header of its data.win."""
    try:
        with open(game_dir / "data.win", "rb") as file:
            head = file.read(16 + 44)
            if len(head) < 60 or head[:4] != b"FORM" or head[8:12] != b"GEN8":
                return None
            at = struct.unpack_from("<I", head, 16 + 40)[0]
            file.seek(at - 4)
            size = struct.unpack("<I", file.read(4))[0]
            if not 0 < size <= 200:
                return None
            name = file.read(size).decode("utf-8")
    except (OSError, ValueError, struct.error):
        return None
    if name.strip(". ") != name or re.search(r'[\\/:*?"<>|\x00-\x1f]', name):
        return None
    return name


def is_generic(name: str) -> bool:
    """The name of an engine or an empty project: other games surely use the same one."""
    return bool(_GENERIC.search(name))


def local_root() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")


def has_files(folder: Path) -> bool:
    return folder.is_dir() and any(True for _ in library._all_files(folder))


def written_since(folder: Path, since: float) -> bool:
    return folder.is_dir() and any(stat.st_mtime >= since for _path, stat in library._all_files(folder))


def copy_missing(source: Path, target: Path) -> int:
    """Copy files that target does not have yet. Nothing is overwritten."""
    count = 0
    for path, _stat in library._all_files(source):
        dest = target / path.relative_to(source)
        if not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, dest)
            count += 1
    return count


def collect(game_dir: Path, local: Path | None, since: float | None) -> dict[str, bytes]:
    """{name in the zip: contents} of every save file of a game."""
    found: dict[str, bytes] = {}
    if game_dir.is_dir():
        for entry in library.find_save_files(game_dir, game_dir / "\0", since, library.other_versions(game_dir)):
            if entry["size"] <= MAX_FILE:
                _take(found, "game/", game_dir, game_dir / entry["path"])
    if local is not None and local.is_dir():
        for path, stat in library._all_files(local):
            if stat.st_size <= MAX_FILE and path.suffix.lower() not in _PICTURES:
                _take(found, "local/", local, path)
    return found


def _take(found: dict, prefix: str, base: Path, path: Path) -> None:
    try:
        found[prefix + path.relative_to(base).as_posix()] = path.read_bytes()
    except OSError:
        pass  # in use: the next backup has it


def _digest(files: dict[str, bytes]) -> str:
    total = hashlib.sha256()
    for name in sorted(files):
        total.update(name.encode() + b"\0" + hashlib.sha256(files[name]).digest())
    return total.hexdigest()


def backup(folder: Path, files: dict[str, bytes], why: str, extra: dict | None = None) -> str | None:
    """Write a dated backup, unless there is nothing to save or nothing changed since the last one."""
    if not files:
        return None
    digest = _digest(files)
    known = listing(folder)
    if known and known[0].get("digest") == digest:
        return None
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    name = now.strftime("%Y%m%d-%H%M%S-%f")
    info = {"format": FORMAT, "made_at": now.isoformat(timespec="seconds"), "why": why, "digest": digest,
            "files": len(files), "size": sum(map(len, files.values())), **(extra or {})}
    part = folder / f"{name}.part"
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("info.json", json.dumps(info, ensure_ascii=False))
            for path, data in files.items():
                zf.writestr(path, data)
        part.replace(folder / f"{name}.zip")
    finally:
        part.unlink(missing_ok=True)
    for old in sorted(folder.glob("*.zip"), reverse=True)[KEEP:]:
        old.unlink(missing_ok=True)
    return name


def listing(folder: Path) -> list[dict]:
    """The backups, newest first."""
    found = []
    for path in sorted(folder.glob("*.zip"), reverse=True) if folder.is_dir() else []:
        try:
            with zipfile.ZipFile(path) as zf:
                found.append({**json.loads(zf.read("info.json")), "id": path.stem})
        except (OSError, KeyError, ValueError, zipfile.BadZipFile):
            continue
    return found


def restore(folder: Path, name: str, game_dir: Path, local: Path | None) -> int:
    """Put the files of a backup back. Files the backup does not have are left alone."""
    path = folder / f"{Path(str(name)).name}.zip"
    if not path.is_file():
        raise ValueError("バックアップが見つかりません")
    count = 0
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            where, _, rel = info.filename.partition("/")
            base = {"game": game_dir, "local": local}.get(where)
            target = library._inside(base, rel) if base is not None and rel else None
            if target is None:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            part = target.with_name(target.name + ".cs-part")
            part.write_bytes(zf.read(info))
            part.replace(target)
            count += 1
    return count
