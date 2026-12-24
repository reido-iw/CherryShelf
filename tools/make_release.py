"""Pack the zip people download: dist/CherryShelf-<version>.zip.

    python tools/make_release.py

Build the exe first (tools/build_exe.py). Only the files named here go in, so the catalog, the
Delicious Fruit login (data/) and screenshots cannot slip into it.
"""

import sys
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cherryshelf import APP_VERSION  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
FILES = ["CherryShelf.exe"]
FOLDERS = ["runtime"]
PRIVATE = ("data", "catalog", "screenshots", "webview2", ".claude")


def main() -> int:
    paths = [ROOT / name for name in FILES]
    for folder in FOLDERS:
        paths += sorted(p for p in (ROOT / folder).rglob("*") if p.is_file())
    out = ROOT / "dist" / f"CherryShelf-{APP_VERSION}.zip"
    out.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for path in paths:
            rel = path.relative_to(ROOT)
            if rel.parts[0].lower() in PRIVATE or path.suffix in (".sqlite3", ".log"):
                raise SystemExit(f"should not be in the release: {rel}")
            z.write(path, Path("CherryShelf") / rel)
    print(f"{out} ({out.stat().st_size / 2**20:.1f} MB, {len(paths)} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
