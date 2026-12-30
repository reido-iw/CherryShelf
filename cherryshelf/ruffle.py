"""Ruffle (https://ruffle.rs, MIT or Apache 2.0) plays Flash games.

It is not packed with Cherry Shelf: the first Flash game that is started fetches it, always the version named
here from Ruffle's own releases, and only a file with exactly this SHA-256 is unpacked. For a newer version
change VERSION and SHA256 (GitHub shows the hash beside the file); each version has a folder of its own.
"""

import hashlib
import shutil
import tempfile
import threading
import urllib.parse
import zipfile
from pathlib import Path

from . import downloader

VERSION = "0.8.0"
SHA256 = "7833834077b76700dd69e01c0dbd8e7fce735235da555a59f9e83f27793bcf82"
URL = f"https://github.com/ruffle-rs/ruffle/releases/download/v{VERSION}/ruffle-{VERSION}-windows-x86_64.zip"
FILES = ("LICENSE.md", "ruffle.exe")
_lock = threading.Lock()  # two Flash games started at once: one download


def exe(root: Path) -> Path:
    return root / f"player-{VERSION}" / "ruffle.exe"


def fetch(root: Path, progress=None, cancel=None) -> Path:
    """The player; downloaded when it is not there yet. progress(received, total, bytes_per_second)."""
    with _lock:
        target = exe(root)
        if target.is_file():
            return target
        root.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="get-", dir=root))
        try:
            file, _date = downloader.download(URL, work, progress, cancel)
            if hashlib.sha256(file.read_bytes()).hexdigest() != SHA256:
                raise OSError("ダウンロードしたRuffleが正しいファイルではありませんでした")
            ready = work / "ready"
            ready.mkdir()
            with zipfile.ZipFile(file) as z:
                for name in FILES:
                    (ready / name).write_bytes(z.read(name))
            ready.rename(target.parent)  # there completely or not at all
        finally:
            shutil.rmtree(work, ignore_errors=True)
        return target


def command(player: Path, swf: Path, saves: Path, own: Path) -> list[str]:
    """How to play a Flash file. Ruffle files saves under the address of the movie: a short made-up one keeps
    them when the folder is moved or renamed. Its settings go into own, not into the Windows profile."""
    return [str(player), "--no-gui", "--config", str(own), "--cache-directory", str(own / "cache"), "--save-directory", str(saves),
            "--spoof-url", "file:///" + urllib.parse.quote(swf.name), str(swf)]
