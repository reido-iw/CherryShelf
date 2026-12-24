"""Patch a game with the bundled Improved Debugger Helper before it is launched.

GM8 games get gm8x_fix (+ VPatch); GM Studio games get DBGHELP.dll and the sleep
fix. A single-file GM Studio exe is extracted to "<exe name>\\<exe name>.exe"
next to the original, so the exe to launch moves; patch() reports the new one.
"""

import threading
from pathlib import Path
from types import SimpleNamespace

_lock = threading.Lock()


def patch(exe: Path, *, vpatch: bool = True, backup: bool = True) -> dict:
    """Return {"kind": ok/skip/fail, "message": str, "exe": path to launch afterwards}."""
    from .vendor.dbghelper import dbghelper

    opts = SimpleNamespace(vpatch=vpatch, backup=backup, openfolder=False, j=1)
    with _lock:  # the patchers share bin/ and temp folders
        kind, message = dbghelper.work(str(exe), opts)
    launch = exe
    if kind == dbghelper.OK and "extracted to" in message:
        extracted = exe.parent / exe.stem / exe.name
        if extracted.is_file():
            launch = extracted
    return {"kind": kind, "message": message, "exe": str(launch)}
