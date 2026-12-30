"""Patch a game with the bundled Improved Debugger Helper before it is launched.

GM8 games get gm8x_fix (+ VPatch), and second names for songs this PC cannot open; GM Studio
games get DBGHELP.dll and the sleep and lag fixes. A single-file GM Studio exe is extracted to "<exe name>\\<exe name>.exe"
next to the original, so the exe to launch moves; patch() reports the new one.
"""

import re
import threading
from pathlib import Path
from types import SimpleNamespace

_lock = threading.Lock()


def patch(exe: Path, *, vpatch: bool = True, backup: bool = True) -> dict:
    """Return {"kind": ok/skip/fail, "message": str, "exe": path to launch afterwards}."""
    from .vendor.dbghelper import dbghelper

    opts = SimpleNamespace(vpatch=vpatch, backup=backup, fixname=True, openfolder=False, j=1)
    with _lock:
        kind, message = dbghelper.work(str(exe), opts)
    launch = exe
    if kind == dbghelper.OK and "extracted to" in message:
        extracted = exe.parent / exe.stem / exe.name
        if extracted.is_file():
            launch = extracted
    if not launch.is_file():  # names.py renames beforehand; if the helper still did, follow it
        renamed = re.search(r'renamed to "([^"]+)"', message)
        if renamed and exe.with_name(renamed[1]).is_file():
            launch = exe.with_name(renamed[1])
    return {"kind": kind, "message": message, "exe": str(launch)}
