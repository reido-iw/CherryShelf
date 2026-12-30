"""Development only: bring the bundled Improved Debugger Helper up to date.

    python tools/update_helper.py C:/dev/ImprovedDebuggerHelper/python

Copies the modules and patchers Cherry Shelf uses into cherryshelf/vendor/dbghelper. The tool is
written to run on its own, so three things change on the way: its modules import each other as parts
of a package, bin/ is looked for beside them, and a patcher that hangs is stopped. A text that is no
longer there stops the update before anything is written.
"""

import re
import sys
from pathlib import Path

TARGET = Path(__file__).resolve().parent.parent / "cherryshelf" / "vendor" / "dbghelper"
MODULES = ("dbghelper", "bundle", "gm8", "gms2", "sleepfix", "songs", "upx", "vpatch")
BIN = ("7za.dll", "DBGHELP.dll", "gm8x_fix.dll", "gm8crypt.dll", "stutterfix")

CHANGES = {
    "dbghelper": [
        ('BIN = os.path.join(getattr(sys, "_MEIPASS", HERE), "bin")',
         'BIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bin")'),
        ("                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,\n"
         "                   creationflags=NO_WINDOW)",
         "                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,\n"
         "                   creationflags=NO_WINDOW, timeout=120)"),
    ],
    "vpatch": [
        ('base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))',
         "base = os.path.dirname(os.path.abspath(__file__))"),
    ],
}


def convert(name: str, text: str) -> str:
    for old, new in CHANGES.get(name, ()):
        if text.count(old) != 1:
            raise SystemExit(f"{name}.py: 置き換える部分が見つかりません:\n{old}")
        text = text.replace(old, new)
    names = "|".join(MODULES)
    text = re.sub(rf"^import ({names})\b", r"from . import \1", text, flags=re.M)
    return re.sub(rf"^from ({names}) import", r"from .\1 import", text, flags=re.M)


def main() -> None:
    source = Path(sys.argv[1])
    texts = {name: convert(name, (source / f"{name}.py").read_text(encoding="utf-8")) for name in MODULES}
    files = {name: (source / "bin" / name).read_bytes() for name in BIN}
    (TARGET / "bin").mkdir(parents=True, exist_ok=True)
    for name, text in texts.items():
        (TARGET / f"{name}.py").write_text(text, encoding="utf-8", newline="\n")
    for name, data in files.items():
        (TARGET / "bin" / name).write_bytes(data)
    extra = [p for p in (TARGET / "bin").rglob("*") if p.is_file() and p.name not in BIN]
    print("更新しました。" + (f"使わなくなったファイル：{', '.join(str(p) for p in extra)}" if extra else ""))


if __name__ == "__main__":
    main()
