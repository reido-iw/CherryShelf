"""Files on disk: folder naming, exe discovery, registering and launching games.

Catalog layout:

    <catalog root>/<DF title>/...                         downloaded folder named like the title
    <catalog root>/<DF title>/<original folder name>/...  any other name, and every later version

The top folder always carries the Delicious Fruit title (with the author added
when DF has several games of that name). A downloaded folder of exactly that name
would only repeat it, so its contents go straight into the top folder.
"""

import contextlib
import ctypes
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from .opened import FILES

_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
_SKIP_EXE = re.compile(
    r"unins|uninstall|setup|install|vcredist|vc_redist|dxsetup|dxwebsetup|directx|crashhandler|crashpad"
    r"|notification_helper|config(?:urator)?|7z|winrar|unrar|update(?:r)?$|patcher",
    re.I,
)
MAX_DEPTH = 4


def safe_folder_name(name: str) -> str:
    name = _INVALID.sub("_", " ".join((name or "").split()))
    name = name.rstrip(" .")
    if not name:
        name = "_"
    if name.split(".")[0].upper() in _RESERVED:
        name += "_"
    return name[:120].rstrip(" .") or "_"


def catalog_folder_name(df_name: str, authors: list[str], has_namesake: bool) -> str:
    title = df_name
    if has_namesake and authors:
        credit = ", ".join(authors) if len(authors) <= 2 else f"{authors[0]} ほか"
        title = f"{df_name} ({credit})"
    return safe_folder_name(title)


def _walk(folder: Path, depth: int = 0, ends=(".exe",)):
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return
    for entry in entries:
        try:
            if entry.is_symlink():
                continue
            if entry.is_dir():
                if depth < MAX_DEPTH:
                    yield from _walk(Path(entry.path), depth + 1, ends)
            elif entry.name.lower().endswith(ends):
                yield Path(entry.path), depth
        except OSError:
            continue


def find_exes(folder: Path, title_hint: str = "") -> list[str]:
    """Return exe paths relative to folder, most likely game exe first."""
    from .matcher import normalize

    hint = normalize(title_hint)
    found = []
    for path, depth in _walk(folder):
        if _SKIP_EXE.search(path.stem):
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        has_gms_data = (path.parent / "data.win").exists()
        named_like_title = bool(hint) and (normalize(path.stem) in hint or hint in normalize(path.stem))
        found.append(((-int(has_gms_data), -int(named_like_title), depth, -size), path))
    found.sort(key=lambda item: item[0])
    return [str(path.relative_to(folder)) for _rank, path in found]


_FLASH_PLAYER = re.compile(r"flash.?player|^flash|^sa(fp)?_?\d", re.I)


def flash_player(folder: Path) -> Path | None:
    """A Flash player that came with the game."""
    return next((path for path, _ in _walk(folder) if _FLASH_PLAYER.search(path.stem)), None)


def find_games(folder: Path, title_hint: str = "") -> list[str]:
    """What can be started here, the likeliest first: programs, and files another program opens (opened.py).
    Beside a program a web page is a manual, and a link is only a game in a folder made for it."""
    exes = find_exes(folder, title_hint)
    files = sorted(((depth, path.stem.lower() != "index", str(path).lower(), path) for path, depth in _walk(folder, 0, FILES)
                    if not exes or path.suffix.lower() not in (".html", ".htm")), key=lambda x: x[:3])
    rest = [str(path.relative_to(folder)) for *_, path in files]
    if not exes and not rest:
        try:
            alone = [entry.name for entry in os.scandir(folder)]
        except OSError:
            alone = []
        return alone if len(alone) == 1 and alone[0].lower().endswith(".url") else []
    player = flash_player(folder) if any(r.lower().endswith(".swf") for r in rest) else None
    if player:  # the player alone would start empty
        return rest + [e for e in exes if folder / e != player]
    return exes + rest


def has_exe(folder: Path, max_depth: int = MAX_DEPTH) -> bool:
    for path, depth in _walk(folder):
        if depth <= max_depth and not _SKIP_EXE.search(path.stem):
            return True
    return False


def classify(folder: Path) -> str:
    """"game" for a game folder, "collection" for a folder holding several game folders."""
    try:
        if any(entry.is_file() and entry.name.lower().endswith(".exe") for entry in os.scandir(folder)):
            return "game"
        subfolders = [Path(entry.path) for entry in os.scandir(folder) if entry.is_dir() and not entry.is_symlink()]
    except OSError:
        return "none"
    with_games = [sub for sub in subfolders if has_exe(sub, 2)]
    if len(with_games) >= 2:
        return "collection"
    return "game" if has_exe(folder) or find_games(folder) else "none"


def collection_members(folder: Path) -> list[Path]:
    members = []
    for entry in sorted(os.scandir(folder), key=lambda e: e.name.lower()):
        if entry.is_dir() and not entry.is_symlink() and has_exe(Path(entry.path)):
            members.append(Path(entry.path))
    return members


def unique_child(parent: Path, name: str) -> Path:
    child = parent / name
    number = 2
    while child.exists():
        child = parent / f"{name} ({number})"
        number += 1
    return child


def _is_within(path: Path, other: Path) -> bool:
    try:
        path.resolve().relative_to(other.resolve())
        return True
    except ValueError:
        return False


def _is_empty(folder: Path) -> bool:
    return not any(folder.iterdir())


def version_dir(game_root: Path, name: str) -> Path:
    """A free folder for one more version inside the game's folder, never "A/A"."""
    if name != game_root.name:
        return unique_child(game_root, name)
    number = 2
    while (game_root / f"{name} ({number})").exists():
        number += 1
    return game_root / f"{name} ({number})"


def repeats_title(source: Path, title_folder: str) -> Path | None:
    """The folder whose contents belong straight in the title folder, when source is named exactly
    like it ("I wanna A", also "I wanna A/I wanna A"); None when source has a name of its own."""
    if safe_folder_name(source.name) != title_folder:
        return None
    for _ in range(MAX_DEPTH):
        entries = list(source.iterdir())
        if len(entries) != 1 or not entries[0].is_dir() or entries[0].name != source.name:
            break
        source = entries[0]
    return source


def place_game(source: Path, catalog_root: Path, title_folder: str, mode: str) -> Path:
    """Move or copy source into <catalog_root>/<title_folder> (see the top of this file for the
    layout) and return the folder that now holds it."""
    source = source.resolve()
    if not source.is_dir():
        raise FileNotFoundError(f"フォルダが見つかりません: {source}")
    game_root = catalog_root / title_folder
    if _is_within(source, game_root):
        return source  # already in place (also when it is the game's folder itself)
    if _is_within(game_root, source):
        raise ValueError("登録しようとしたフォルダの中に、カタログフォルダが入っています")
    inner = repeats_title(source, title_folder)
    if inner is not None and (not game_root.exists() or _is_empty(game_root)):
        catalog_root.mkdir(parents=True, exist_ok=True)
        if game_root.exists():
            game_root.rmdir()
        if mode == "copy":
            shutil.copytree(inner, game_root)
        else:
            shutil.move(str(inner), str(game_root))
            while inner != source:  # the wrapping folders are empty now
                inner = inner.parent
                inner.rmdir()
        return game_root
    game_root.mkdir(parents=True, exist_ok=True)
    dest = version_dir(game_root, safe_folder_name(source.name))
    if mode == "copy":
        shutil.copytree(source, dest)
    else:
        shutil.move(str(source), str(dest))
    return dest


# "Deaths: 12", "Death[1]:12" (the number in brackets is the save slot), "Death -- [12]", "D[12]"
_DEATHS = re.compile(r"(?:deaths?|死亡(?:回)?数?|デス数?)(?:\s*\[\d+\]\s*[:：=]|[\s:：=\[(\-]*)\s*(\d{1,7})"
                     r"|\bD\[(\d{1,7})\]"
                     r"|\b(\d{1,7}) deaths?\b(?!\s*[\[:：=(\-]|\s+\d)", re.I)  # "4 Deaths/", not "Data 1 Deaths: 4"
_TIME = re.compile(r"(?:time|時間|タイム)(?:\s*\[\d+\]\s*[:：=]|\s*[:：=\[(]?)\s*(\d{1,4}:\d{1,2}(?::\d{1,2})?)", re.I)
_TIME_HMS = re.compile(r"\b(\d{1,4})H\s*(\d{1,2})M\s*(\d{1,2})S\b", re.I)  # "0H 12M 3S"


def title_stats(title: str) -> tuple[int | None, str]:
    """(deaths, time) from a title bar such as "I wanna be the X - Deaths: 120 Time: 1:02:33"."""
    deaths, clock, hms = (pattern.search(title or "") for pattern in (_DEATHS, _TIME, _TIME_HMS))
    time = clock.group(1) if clock else "{}:{:0>2}:{:0>2}".format(*hms.groups()) if hms else ""
    return int(next(filter(None, deaths.groups()))) if deaths else None, time


def clock_seconds(text: str | None) -> int | None:
    """A time as games show it ("1:02:33", "0:05") in seconds."""
    parts = re.findall(r"\d+", re.split(r"[.,]", text or "")[0])
    if not 2 <= len(parts) <= 3:
        return None
    total = 0
    for part in parts:
        total = total * 60 + int(part)
    return total


def clock_step(last: int | None, shown: int, seconds: float) -> int | None:
    """How far a game's own clock went on since the last reading, seconds of real time ago. None: another
    save is shown now. After 0, the title screen, only the first seconds of a new save count as playing."""
    if last is None or shown < last or shown - last > (3 if last == 0 else seconds * 1.5 + 5):
        return None
    return shown - last


# ---- total deaths ----------------------------------------------------------------
# A game counts deaths per save data, so its number falls back to 0 with new data. The total adds up
# the deaths themselves: small steps up are deaths, anything else is another save being shown.

DEATHS_PER_SECOND = 3
DEATHS_KEPT = 20


def count_deaths(state: dict, shown: int, seconds: float) -> dict:
    """Take one reading of the game's death count. state: {"total", "max", "ends", "last"}.

    last is the previous reading of this play session (None at its start), ends the counts at which
    saves were left, max the highest count ever read. A count above max that did not grow step by
    step (first reading, or deaths from play this app did not see) adds only what is beyond max."""
    total, high, last = state["total"], state["max"], state["last"]
    ends = list(state["ends"])
    step = shown - last if last is not None else None
    if last == 0 and shown in ends:
        step = None  # the title screen showed 0 and a known save was loaded
    if step is None or step < 0 or step > max(1.0, seconds) * DEATHS_PER_SECOND:
        if last and last != shown:
            ends = [e for e in ends if e != last] + [last]
        total += max(0, shown - high)
    else:
        total += step
    return {"total": total, "max": max(high, shown), "ends": ends[-DEATHS_KEPT:], "last": shown}


def leave_deaths(state: dict) -> dict:
    """End of a play session: remember where the save was left."""
    last = state["last"]
    ends = [e for e in state["ends"] if e != last] + ([last] if last else [])
    return {**state, "ends": ends[-DEATHS_KEPT:], "last": None}


def death_slots(folder: Path, clock: bool = False) -> list[int] | None:
    """Deaths (clock: seconds played) of every save slot from the DeathTime file most Game Maker 8 engines
    write, or None.

    Big-endian 4-byte numbers: one slot of (deaths, seconds) or (deaths, seconds, fraction), or
    three slots of (deaths, seconds)."""
    for path, _stat in _all_files(folder):
        if path.name.lower() != "deathtime":
            continue
        try:
            data = path.read_bytes()
        except OSError:
            continue
        starts = {8: (0,), 12: (0,), 24: (0, 8, 16)}.get(len(data))
        if starts is None:
            continue
        slots = [int.from_bytes(data[i:i + 4], "big") for i in (n + 4 * clock for n in starts)]
        if all(n < 10_000_000 for n in slots):
            return slots
    return None


_dll_lock = threading.Lock()


@contextlib.contextmanager
def clean_dll_path():
    """Start other programs without this app's DLL folder.

    The packed exe points Windows' DLL search at its runtime folder, and programs it starts
    inherit that: OBS took VCRUNTIME140.dll from there. A game could get a wrong DLL, and the
    files stay locked while the program runs."""
    folder = getattr(sys, "_MEIPASS", None)
    if not folder:
        yield
        return
    set_dir = ctypes.windll.kernel32.SetDllDirectoryW
    with _dll_lock:
        set_dir(None)
        try:
            yield
        finally:
            set_dir(ctypes.c_wchar_p(folder))


def launch(exe: Path, args: str = "", env: dict | None = None, file: Path | None = None) -> subprocess.Popen:
    if not exe.is_file():
        raise FileNotFoundError(f"exe が見つかりません: {exe}")
    command = [str(exe)] + (shlex_split(args) if args else []) + ([str(file)] if file else [])
    with clean_dll_path():
        return subprocess.Popen(command, cwd=str(exe.parent), close_fds=True,
                                env={**os.environ, **env} if env else None)


def shlex_split(args: str) -> list[str]:
    import shlex
    return shlex.split(args, posix=False)


# ---- archives ---------------------------------------------------------------------

ARCHIVE_EXTS = (".zip", ".rar", ".7z", ".lzh", ".tar", ".gz")
_WIN_TAR = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "tar.exe"
_NO_WINDOW = 0x08000000


def _zip_names(infos) -> list[str]:
    """Names in a zip. Without the UTF-8 flag they are bytes of the packer's code page: usually
    Shift_JIS, else Chinese or Korean. One code page has to fit all of them, or the files of one
    folder would end up in two."""
    raw = [None if info.flag_bits & 0x800 else info.filename.encode("cp437", errors="replace") for info in infos]
    for encoding in ("utf-8", "cp932", "gbk", "cp949", "big5"):
        try:
            return [info.filename if name is None else name.decode(encoding) for info, name in zip(infos, raw)]
        except UnicodeDecodeError:
            continue
    return [info.filename for info in infos]


def _safe_member(dest: Path, name: str) -> Path | None:
    parts = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts) or ":" in parts[0]:
        return None
    target = dest.joinpath(*[safe_folder_name(p) if i < len(parts) - 1 else _INVALID.sub("_", p)
                             for i, p in enumerate(parts)])
    return target if _is_within(target, dest) else None


# 7-Zip's console program comes with Improved Debugger Helper (under this name). Windows 10's
# tar.exe cannot read the LZMA compression nearly every .7z uses.
_SEVENZIP = Path(__file__).resolve().parent / "vendor" / "dbghelper" / "bin" / "7za.dll"


def _is_7z(archive: Path) -> bool:
    with open(archive, "rb") as file:
        return file.read(6) == b"7z\xbc\xaf\x27\x1c"


def _run_unpacker(command: list[str], cancel) -> tuple[int, str]:
    process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.PIPE, creationflags=_NO_WINDOW)
    while True:
        try:
            _out, err = process.communicate(timeout=0.3)
            return process.returncode, err.decode("utf-8", "replace").strip()
        except subprocess.TimeoutExpired:
            if cancel is not None and cancel.is_set():
                process.kill()
                process.communicate()
                raise InterruptedError("cancelled")


class PasswordNeeded(RuntimeError):
    """The archive has a password that is not known."""


_PASSWORD = re.compile(r"(?<![a-z])pass(?:word)?\s*(?:[=:：]|\bis\b)\s*([^\s()\[\]/]+)", re.I)


def published_passwords(*texts: str) -> list[str]:
    """Passwords that makers write into the name or the link of their file: "(password=companion)Game.zip", "NAPG - password = napg.zip"."""
    from urllib.parse import unquote_plus
    out = []
    for text in texts:
        for found in _PASSWORD.findall(unquote_plus(text or "")):
            out += [re.sub(r"\.(?:zip|7z|rar)$", "", found, flags=re.I), found]
    return list(dict.fromkeys(out))


def _unpack_with_password(archive: Path, dest: Path, passwords: list[str], cancel) -> None:
    with open(archive, "rb") as file:
        if file.read(2) == b"Ra":  # what is bundled cannot open these
            raise RuntimeError("パスワード付きのrarには対応していません。7-Zipなどで展開してから追加してください")
    for password in passwords if _SEVENZIP.is_file() else []:
        code, message = _run_unpacker([str(_SEVENZIP), "x", "-y", "-bd", f"-p{password}", "-sccUTF-8", f"-o{dest}", str(archive)], cancel)
        if code in (0, 1):
            return
        if "password" not in message.lower():
            raise RuntimeError(" ".join(message.split())[:300] or "展開に失敗しました")
    raise PasswordNeeded("パスワードが必要なファイルです")


def extract_archive(archive: Path, dest: Path, cancel=None, passwords: list[str] | None = None) -> None:
    """passwords: tried when the archive asks for one, after those in its own name."""
    dest.mkdir(parents=True, exist_ok=True)
    passwords = list(dict.fromkeys([*published_passwords(archive.name), *(passwords or [])]))
    suffix = archive.suffix.lower()
    if suffix == ".zip":
        import zipfile
        try:
            with zipfile.ZipFile(archive) as bundle:
                infos = bundle.infolist()
                if any(info.flag_bits & 1 for info in infos):
                    _unpack_with_password(archive, dest, passwords, cancel)
                    return
                for info, name in zip(infos, _zip_names(infos)):
                    if cancel is not None and cancel.is_set():
                        raise InterruptedError("cancelled")
                    target = _safe_member(dest, name)
                    if target is None:
                        continue
                    if info.is_dir():
                        target.mkdir(parents=True, exist_ok=True)
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with bundle.open(info) as src, open(target, "wb") as out:
                        shutil.copyfileobj(src, out, 1024 * 1024)
            return
        except NotImplementedError:
            pass  # unusual compression: let bsdtar try
    if _SEVENZIP.is_file() and _is_7z(archive):
        code, message = _run_unpacker([str(_SEVENZIP), "x", "-y", "-bd", "-p", "-sccUTF-8", f"-o{dest}", str(archive)], cancel)
        if code not in (0, 1) and "password" in message.lower():
            _unpack_with_password(archive, dest, passwords, cancel)
            return
        if code not in (0, 1):  # 1: done, with a warning
            raise RuntimeError(" ".join(message.split())[:300] or "展開に失敗しました")
        return
    if not _WIN_TAR.is_file():
        raise RuntimeError("この形式を展開するための tar.exe が Windows に見つかりません")
    code, message = _run_unpacker([str(_WIN_TAR), "-xf", str(archive), "-C", str(dest)], cancel)
    if code != 0 and re.search(r"passphrase|password|encrypt", message, re.I):
        _unpack_with_password(archive, dest, passwords, cancel)
        return
    if code != 0 and not any(dest.iterdir()):
        raise RuntimeError((message or "展開に失敗しました")[:300])


def extracted_root(folder: Path) -> Path:
    """The folder holding the game: skip a single wrapping folder."""
    current = folder
    for _ in range(3):
        entries = [e for e in current.iterdir() if not e.name.startswith("__MACOSX")]
        if len(entries) == 1 and entries[0].is_dir():
            current = entries[0]
        else:
            break
    return current


# ---- reading the folder --------------------------------------------------------

_README = re.compile(r"read\s*_?me|説明|はじめに|操作|manual|howto|how_to|changelog|更新履歴", re.I)
_TEXT_EXT = (".txt", ".md", ".nfo", ".ini", ".log")


def readme_files(folder: Path, limit: int = 40) -> list[str]:
    found = []
    for root, dirs, files in os.walk(folder):
        depth = len(Path(root).relative_to(folder).parts)
        if depth >= 3:
            dirs[:] = []
        for name in files:
            lower = name.lower()
            if lower.endswith(_TEXT_EXT) and (lower.endswith((".txt", ".md", ".nfo")) or _README.search(name)):
                path = Path(root) / name
                found.append((0 if _README.search(name) else 1, depth, str(path.relative_to(folder))))
    found.sort()
    return [rel for _a, _b, rel in found[:limit]]


def read_text(path: Path, max_bytes: int = 512 * 1024) -> str:
    data = path.read_bytes()[:max_bytes]
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    for encoding in ("utf-8-sig", "cp932"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1", errors="replace")


def list_dir(folder: Path) -> list[dict]:
    entries = []
    try:
        items = list(os.scandir(folder))
    except OSError:
        return []
    for entry in items:
        try:
            is_dir = entry.is_dir()
            size = 0 if is_dir else entry.stat().st_size
        except OSError:
            continue
        entries.append({"name": entry.name, "dir": is_dir, "size": size})
    entries.sort(key=lambda e: (not e["dir"], e["name"].lower()))
    return entries


def open_in_explorer(path: Path) -> None:
    with clean_dll_path():
        if path.is_file():
            subprocess.Popen(["explorer", "/select,", str(path)])
        else:
            os.startfile(str(path))


# ---- carrying save data to a new version ---------------------------------------

# names games give their saves (GM8 fangames mostly write "save1", "Data\save2", "deathtime" ...)
_SAVE_NAME = re.compile(r"sav(e|edata)?|data\d|^(death|time|deathtime|clear|record|progress|slot)|\.(sav|save|sv\d?|sol)$", re.I)
_NEVER_SAVE = (".exe", ".dll", ".ogg", ".mp3", ".wav", ".mid", ".midi", ".png", ".bmp", ".jpg", ".jpeg", ".gif",
               ".txt", ".md", ".pdf", ".html", ".url", ".lnk", ".gmk", ".gm81", ".gmx", ".win", ".ttf", ".otf",
               ".bak", ".zip", ".rar", ".7z")
SAVE_MAX_BYTES = 20 * 1024 * 1024


def _all_files(folder: Path, skip: Path | None = None, depth: int = 0):
    try:
        entries = list(os.scandir(folder))
    except OSError:
        return
    for entry in entries:
        try:
            if entry.is_symlink():
                continue
            path = Path(entry.path)
            if entry.is_dir():
                if depth < MAX_DEPTH and not (skip and path == skip):
                    yield from _all_files(path, skip, depth + 1)
            else:
                yield path, entry.stat()
        except OSError:
            continue


def folder_size(folder: Path) -> int:
    size, todo = 0, [str(folder)]
    while todo:
        try:
            with os.scandir(todo.pop()) as entries:
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False):
                        todo.append(entry.path)
                    else:
                        size += entry.stat(follow_symlinks=False).st_size
        except OSError:
            continue
    return size


def other_versions(game_root: Path) -> list[Path]:
    """Folders of other versions beside a version that lies straight in the game's folder."""
    return [Path(e.path) for e in os.scandir(game_root) if e.is_dir() and not e.is_symlink() and has_exe(Path(e.path))]


def find_save_files(old: Path, new: Path, played_since: float | None, skip: list[Path] = ()) -> list[dict]:
    """Files in the old version that look like save data, to copy into the new version.

    A file counts when the game wrote it after it was added to the catalog (its time is newer
    than played_since, a timestamp) or when its name looks like a save. Program, music, picture
    and text files never count. "exists" says the new version already has a file there."""
    found = []
    for path, stat in _all_files(old, skip=new):
        if any(path.is_relative_to(other) for other in skip):
            continue
        rel = path.relative_to(old)
        name = path.name.lower()
        if name.endswith(_NEVER_SAVE) or stat.st_size > SAVE_MAX_BYTES:
            continue
        written = played_since is not None and stat.st_mtime > played_since + 60
        named = bool(_SAVE_NAME.search(name))
        if not (written or named):
            continue
        found.append({"path": str(rel), "size": stat.st_size, "exists": (new / rel).exists(),
                      "why": "written" if written else "name"})
    found.sort(key=lambda f: f["path"].lower())
    return found


def _inside(base: Path, rel: str) -> Path | None:
    """base/rel, or None when rel would leave base."""
    parts = Path(rel).parts
    if not parts or Path(rel).is_absolute() or Path(rel).drive or ".." in parts:
        return None
    target = base.joinpath(*parts)
    return target if _is_within(target, base) else None


def copy_saves(old: Path, new: Path, rels: list[str], backup: Path) -> int:
    """Back up the chosen files (and anything they replace in the new version) into backup,
    then copy them from old into new. The old version is left as it is."""
    count = 0
    for rel in rels:
        source, dest = _inside(old, rel), _inside(new, rel)
        if source is None or dest is None or not source.is_file():
            continue
        saved = backup / "old" / rel
        saved.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, saved)
        if dest.exists():
            replaced = backup / "new-before" / rel
            replaced.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dest, replaced)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, dest)
        count += 1
    return count
