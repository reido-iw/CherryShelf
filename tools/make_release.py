"""Pack the zip people download: dist/CherryShelf-<version>.zip.

    python tools/make_release.py [--from FOLDER]

Build the exe first (tools/build_exe.py --public; --from is its --out folder). Only the files named here go in, so the catalog, the
Delicious Fruit login (data/) and screenshots cannot slip into it.
"""

import argparse
import sys
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cherryshelf import APP_VERSION  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FILES = ["CherryShelf.exe"]
FOLDERS = ["runtime"]
PRIVATE = ("data", "catalog", "screenshots", "webview2", ".claude")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--from", dest="source", type=Path, default=ROOT)
    source = parser.parse_args().source.resolve()
    paths = [source / name for name in FILES]
    for folder in FOLDERS:
        paths += sorted(p for p in (source / folder).rglob("*") if p.is_file())
    if b"cherryshelf.admin" in (source / "CherryShelf.exe").read_bytes() or any(p.stem == "admin" for p in paths):
        raise SystemExit("this is the maintainer's own build: make it with tools/build_exe.py --public")
    out = ROOT / "dist" / f"CherryShelf-{APP_VERSION}.zip"
    out.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for path in paths:
            rel = path.relative_to(source)
            if rel.parts[0].lower() in PRIVATE or path.suffix in (".sqlite3", ".log"):
                raise SystemExit(f"should not be in the release: {rel}")
            # The times are stored in UTC, so that the zip does not tell the time zone of this PC.
            info = zipfile.ZipInfo.from_file(path, Path("CherryShelf") / rel)
            info.date_time = time.gmtime(path.stat().st_mtime)[:6]
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, path.read_bytes(), compresslevel=9)
    print(f"{out} ({out.stat().st_size / 2**20:.1f} MB, {len(paths)} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
