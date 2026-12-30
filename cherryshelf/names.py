"""Names a game cannot open itself under.

A Game Maker 8 game gets its own path in the code page of this PC ("修" becomes "?" on a Japanese
Windows) and stops at the start when that path does not exist. Such characters are taken out of the
names of the exe and of the folders above it, up to the catalog folder. GM Studio games read Unicode
paths, so their names stay as they are.
"""

import re
from pathlib import Path

from .vendor.dbghelper import dbghelper, gms2

_EMPTY = re.compile(r"[(\[（【「][\s_,、.・-]*[)\]）】」]")


def supported(name: str) -> bool:
    return dbghelper.supported(name) == name


def plain_folder(name: str) -> str:
    """The folder name without those characters (nor the brackets they leave empty)."""
    if supported(name):
        return name
    text = _EMPTY.sub(" ", dbghelper.supported(dbghelper.compose(name)))
    text = " ".join(text.split()).strip(" .")
    return text if any(ch.isalnum() for ch in text) else "game"


def reads_unicode(exe: Path) -> bool:
    """A GM Studio game (its runner, or the installer-like exe it comes packed in)."""
    if (exe.parent / "data.win").is_file():
        return True
    with open(exe, "rb") as file:
        head = file.read(4096 + 7)
        file.seek(0, 2)
        file.seek(max(0, file.tell() - 1024 * 1024))
        tail = file.read()
    return b"CABINET" in head or b"Maker.Runner" in tail or gms2.is_x64(head)


def _free(target: Path) -> Path:
    number, found = 2, target
    while found.exists():
        found = target.with_name(f"{target.stem} ({number}){target.suffix}" if target.suffix.lower() == ".exe"
                                 else f"{target.name} ({number})")
        number += 1
    return found


def fit(folder: Path, exe: str) -> tuple[Path, str]:
    """Rename what is needed on the way to folder/exe; return both as they are afterwards.
    Either everything is renamed or (OSError) nothing."""
    if not exe.lower().endswith(".exe") or (supported(folder.name) and supported(exe)) or reads_unicode(folder / exe):
        return folder, exe
    done: list[tuple[Path, Path]] = []

    def rename(path: Path, name: str) -> Path:
        target = _free(path.with_name(name))
        path.rename(target)
        done.append((path, target))
        return target

    parts = list(Path(exe).parts)
    try:
        for i in reversed(range(len(parts))):  # the deepest first: what is above still has its old name
            if not supported(parts[i]):
                name = dbghelper.clean_name(parts[i]) if i == len(parts) - 1 else plain_folder(parts[i])
                parts[i] = rename(folder.joinpath(*parts[:i + 1]), name).name
        if not supported(folder.name):
            folder = rename(folder, plain_folder(folder.name))
    except OSError:
        for old, new in reversed(done):
            new.rename(old)
        raise
    return folder, str(Path(*parts))
