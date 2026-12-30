"""Download a game archive and unpack it into a staging folder."""

import re
import shutil
import tempfile
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen

from . import USER_AGENT, library

CHUNK = 256 * 1024


def _filename(url: str, headers) -> str:
    disposition = headers.get("Content-Disposition") or ""
    match = re.search(r"filename\*=UTF-8''([^;]+)", disposition, re.I) or re.search(r'filename="?([^";]+)"?', disposition, re.I)
    name = unquote(match.group(1)) if match else unquote(urlsplit(url).path.rsplit("/", 1)[-1])
    name = library._INVALID.sub("_", name).strip(" .")
    return name or "download.zip"


def _server_date(headers) -> datetime | None:
    """When the server says the file was last changed (Last-Modified), in UTC."""
    try:
        when = parsedate_to_datetime(headers.get("Last-Modified") or "")
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    return (when if when.tzinfo else when.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def download(url: str, folder: Path, progress=None, cancel=None, timeout: float = 60.0) -> tuple[Path, datetime | None]:
    """Stream url into folder; progress(received, total, bytes_per_second).
    Return the file and when the server last changed it (Last-Modified), if it says."""
    folder.mkdir(parents=True, exist_ok=True)
    if (urlsplit(url).hostname or "").endswith("dropbox.com"):  # dl=0 is the page around the file
        url = re.sub(r"([?&])dl=0\b", r"\1dl=1", url) if re.search(r"[?&]dl=", url) else url + ("&" if "?" in url else "?") + "dl=1"
    request = Request(url, headers={"User-Agent": USER_AGENT})
    with urlopen(request, timeout=timeout) as response:
        if (response.headers.get("Content-Type") or "").startswith("text/html"):
            raise IOError("配布元がファイルではなくページを返しました")
        total = int(response.headers.get("Content-Length") or 0) or None
        target = folder / _filename(response.geturl() or url, response.headers)
        server_date = _server_date(response.headers)
        part = target.with_name(target.name + ".part")
        received, started, last = 0, time.monotonic(), 0.0
        with open(part, "wb") as out:
            while True:
                if cancel is not None and cancel.is_set():
                    raise InterruptedError("ダウンロードを中止しました")
                chunk = response.read(CHUNK)
                if not chunk:
                    break
                out.write(chunk)
                received += len(chunk)
                now = time.monotonic()
                if progress and now - last > 0.15:
                    last = now
                    progress(received, total, received / max(now - started, 0.001))
        if total and received < total:
            raise IOError("ダウンロードが途中で切れました")
    part.replace(target)
    return target, server_date


def unpack(file: Path, work: Path, cancel=None, passwords=None) -> Path:
    """The game folder that comes out of a downloaded file."""
    unpacked = work / (Path(file.name).stem or "game")
    if file.suffix.lower() in library.ARCHIVE_EXTS:
        library.extract_archive(file, unpacked, cancel=cancel, passwords=passwords)
    else:
        unpacked.mkdir(parents=True, exist_ok=True)
        shutil.move(str(file), str(unpacked / file.name))
    return library.extracted_root(unpacked)  # named after the archive's wrapper folder when it has one


def fetch_and_unpack(url: str, staging_root: Path, progress=None, cancel=None, passwords=None, keep=False) -> tuple[Path, Path, datetime | None]:
    """Download url and unpack it. Return (temporary folder to delete later, game folder inside it,
    when the server last changed the file, if it says).
    keep: an archive whose password is not known stays, so that it is not fetched again: it is in the error (work, file, date)."""
    staging_root.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="dl-", dir=staging_root))
    try:
        file, server_date = download(url, work / "file", progress=progress, cancel=cancel)
        if progress:
            progress(-1, None, 0)  # unpacking
        try:
            return work, unpack(file, work, cancel, passwords), server_date
        except library.PasswordNeeded as exc:
            if not keep:
                raise
            exc.work, exc.file, exc.date = work, file, server_date
            held = exc
        raise held
    except BaseException as exc:
        if getattr(exc, "work", None):
            raise
        shutil.rmtree(work, ignore_errors=True)
        raise
