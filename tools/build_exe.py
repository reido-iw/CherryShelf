"""Build CherryShelf.exe with PyInstaller.

    python tools/build_exe.py [--out FOLDER] [--public]

The result is CherryShelf.exe plus a "runtime" folder, put next to data/ and Catalog/
in the project folder, so the exe uses the same data as run.py. Data is never touched.
--out puts them in another folder instead (a copy to test with).
--public is for a release: an extension of one's own (cherryshelf/admin.py and ui/admin.*) stays out.

Antivirus: Windows Defender's machine-learning check ("Trojan:Win32/Bearfoos.*!ml") flags exes
made with PyInstaller's stock bootloader, which malware uses too. The build therefore runs in
.build-venv, whose PyInstaller was installed with a bootloader compiled on this machine:

    python -m venv .build-venv
    .build-venv\Scripts\pip install pywebview pythonnet bottle proxy_tools pillow pyinstaller-hooks-contrib
    (in "x64 Native Tools Command Prompt for VS 2022")
    set PYINSTALLER_COMPILE_BOOTLOADER=1
    .build-venv\Scripts\pip install --no-binary pyinstaller pyinstaller

The exe also carries version information (product, company, description), and no UPX.
"""

import argparse
import filecmp
import gzip
import lzma
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from cherryshelf import APP_NAME, APP_VERSION  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
PKG = ROOT / "cherryshelf"
ICON_PNG = PKG / "ui" / "assets" / "app-icon.png"
RUNTIME = "runtime"
# brought along by pywebview and pythonnet, but never used here. (webview/lib/runtimes/win-x86 and
# win-arm64 must stay: pywebview does not start without them.)
UNUSED = ("webview/lib/pywebview-android.jar", "pythonnet/runtime/*.xml")
BUILD_PYTHON = ROOT / ".build-venv" / "Scripts" / "python.exe"


def version_file(work: Path) -> Path:
    numbers = [int(n) for n in APP_VERSION.split(".")[:3]] + [0]
    while len(numbers) < 4:
        numbers.insert(-1, 0)
    text = f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={tuple(numbers)}, prodvers={tuple(numbers)}, mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('041104B0', [
      StringStruct('CompanyName', 'Cherry Shelf'),
      StringStruct('FileDescription', '{APP_NAME} - I wanna fangame catalog'),
      StringStruct('FileVersion', '{APP_VERSION}'),
      StringStruct('InternalName', 'CherryShelf'),
      StringStruct('LegalCopyright', 'Cherry Shelf'),
      StringStruct('OriginalFilename', 'CherryShelf.exe'),
      StringStruct('ProductName', '{APP_NAME}'),
      StringStruct('ProductVersion', '{APP_VERSION}')])]),
    VarFileInfo([VarStruct('Translation', [0x0411, 1200])])
  ]
)
"""
    path = work / "version.txt"
    path.write_text(text, encoding="utf-8")
    return path


def make_icon(work: Path) -> Path:
    from PIL import Image

    image = Image.open(ICON_PNG).convert("RGBA")
    # pixel art: scale by whole steps without smoothing, then pad to a square
    sizes = [16, 24, 32, 48, 64, 128, 256]
    frames = []
    for size in sizes:
        step = max(1, size // max(image.size))
        art = image.resize((image.width * step, image.height * step), Image.NEAREST)
        if max(art.size) > size:
            art = image.resize((size * image.width // max(image.size), size * image.height // max(image.size)), Image.LANCZOS)
        canvas = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        canvas.paste(art, ((size - art.width) // 2, (size - art.height) // 2))
        frames.append(canvas)
    path = work / "CherryShelf.ico"
    frames[-1].save(path, sizes=[(s, s) for s in sizes], append_images=frames[:-1])
    return path


def _in_use(exe: Path) -> bool:
    if not exe.exists():
        return False
    try:
        with open(exe, "r+b"):
            return False
    except OSError:
        return True


def plan_update(new: Path, old: Path) -> tuple[list[Path], list[Path], list[Path]]:
    """(files to copy, files to drop, files that must change but are in use), relative paths."""
    fresh = {p.relative_to(new) for p in new.rglob("*") if p.is_file()}
    have = {p.relative_to(old) for p in old.rglob("*") if p.is_file()} if old.exists() else set()
    copy = [r for r in fresh if r not in have or not filecmp.cmp(new / r, old / r, shallow=False)]
    drop = [r for r in have if r not in fresh]
    return copy, drop, [r for r in copy + drop if r in have and _in_use(old / r)]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, default=ROOT)
    parser.add_argument("--public", action="store_true")
    args = parser.parse_args()
    out, public = args.out.resolve(), args.public
    out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="cherryshelf-build-"))
    try:
        icon = make_icon(work)
        sep = ";"
        python = str(BUILD_PYTHON) if BUILD_PYTHON.exists() else sys.executable
        if not BUILD_PYTHON.exists():
            print("注意：.build-venv が無いので、配布版のブートローダーでビルドします（ウイルス対策ソフトに誤検知されやすい）。")
        ui = PKG / "ui"
        if public:
            ui = Path(shutil.copytree(ui, work / "ui", ignore=shutil.ignore_patterns("admin.*")))
        args = [
            python, "-m", "PyInstaller", str(ROOT / "run.py"),
            "--name", "CherryShelf", "--noconsole", "--noconfirm", "--clean",
            "--icon", str(icon), "--contents-directory", RUNTIME, "--noupx",
            "--version-file", str(version_file(work)),
            "--distpath", str(work / "dist"), "--workpath", str(work / "build"), "--specpath", str(work),
            "--add-data", f"{ui}{sep}cherryshelf/ui",
            "--add-data", f"{PKG / 'packs.json'}{sep}cherryshelf",
            "--add-data", f"{PKG / 'old_files.json'}{sep}cherryshelf",
            "--add-data", f"{PKG / 'vendor' / 'dbghelper' / 'bin'}{sep}cherryshelf/vendor/dbghelper/bin",
            "--collect-submodules", "cherryshelf",
            "--hidden-import", "clr",
        ]
        seed = PKG / "seed" / "feed.json.gz"  # the game lists for the first start (tools/make_feed.py)
        if seed.is_file():
            tight = work / "feed.json.xz"
            tight.write_bytes(lzma.compress(gzip.decompress(seed.read_bytes()), preset=9 | lzma.PRESET_EXTREME))
            args += ["--add-data", f"{tight}{sep}cherryshelf/seed"]
        else:
            print("注意：cherryshelf/seed が無いので、初回起動時の作品データが入りません。")
        # pywebview runs on WinForms (pythonnet) here; other GUI kits and numpy only add size
        # parts of Python, pywebview and Pillow that nothing here reaches (GIF pictures need ImageMath: it stays)
        spare = ["asyncio", "multiprocessing", "distutils", "pydoc", "pydoc_data", "_pydecimal", "xml", "xmlrpc", "pyexpat",
                 "unittest", "doctest", "tracemalloc", "_osx_support", "ftplib",
                 *(f"webview.platforms.{name}" for name in ("android", "cocoa", "gtk", "qt", "cef")),
                 *(f"PIL.{name}" for name in ("ImageCms", "ImageQt", "ImageTk", "ImageShow", "PdfImagePlugin", "PdfParser")),
                 *(f"PIL.{name}ImagePlugin" for name in (
                     "Avif Blp Bufr Cur Dcx Dds Eps Fits Fli Fpx Ftex Gbr Grib Hdf5 Icns Im Imt Iptc Jpeg2K Mcidas Mic Mpeg "
                     "Msp Palm Pcd Pcx Pixar Psd Qoi Sgi Spider Sun Tga Wal Wmf XVThumb Xbm Xpm").split())]
        for module in (*spare, "PyQt5", "PyQt6", "PySide2", "PySide6", "qtpy", "gi", "cefpython3", "numpy", "tkinter", "matplotlib",
                       "setuptools", "pkg_resources", "PIL._avif", "PIL._imagingcms", "PIL._imagingtk"):
            args += ["--exclude-module", module]
        if public:
            args += ["--exclude-module", "cherryshelf.admin"]
        subprocess.run(args, check=True, cwd=work)
        built = work / "dist" / "CherryShelf"
        for pattern in UNUSED:
            for path in (built / RUNTIME).glob(pattern):
                path.unlink()
        target_runtime = out / RUNTIME
        # Touch nothing while Cherry Shelf runs from here, or while another program holds a file
        # that has to change: a file in use cannot be opened for writing. Everything is checked
        # first and only what differs is replaced, so a runtime is never left half done.
        if _in_use(out / "CherryShelf.exe"):
            print("Cherry Shelf が起動中なので入れ替えられません。閉じてからもう一度実行してください。")
            return 1
        copy, drop, busy = plan_update(built / RUNTIME, target_runtime)
        if busy:
            print("ほかのプログラムが使用中なので入れ替えられません：" + "、".join(map(str, busy)))
            return 1
        for rel in copy:
            (target_runtime / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(built / RUNTIME / rel, target_runtime / rel)
        for rel in drop:
            (target_runtime / rel).unlink()
        print(f"runtime: {len(copy)} 件を更新、{len(drop)} 件を削除")
        shutil.copy2(built / "CherryShelf.exe", out / "CherryShelf.exe")
        print(f"built {out / 'CherryShelf.exe'}")
        return 0
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
