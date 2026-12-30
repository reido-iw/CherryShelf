"""ImprovedDebuggerHelper (Python port)

Port of renex's Debugger Helper v0.6 (GM8.2 tool):
  - GM Studio: DBGHELP.dll (scheduler fix) + sleep margin 1 (sleepfix.py, in place
    of samiboule: data.win constant, or options.ini on older runners)
  - GMS2 64-bit: sleep margin 1 + input and display lag fixes (gms2.py)
  - GM 7/8/8.1: gm8x_fix (Floogle) + VPatch (renex; vpatch.py, a port of the fixed
    Node.js version, so no Node.js runtime is bundled)
  - GM8 games packed with exebundler: the exe inside is patched (bundle.py)
  - GM8 games with a UPX-compressed runner: unpacked first (upx.py)

Differences from the GM version:
  - patches several games at once (one worker per game)
  - no music / window; paths with any characters work (non-ASCII paths are
    staged in a private temp folder per job, because gm8x_fix can't open them)
  - VPatch fixed: detects an existing VPatch instead of stacking it again,
    renumbers its extension function ids when they collide with the game's own
    GM8.2 extensions (gm82core/gm82snd -> "Wrong number of arguments") and finds the
    GM8.1 runner's integrity check by pattern instead of a fixed offset
    (older 8.1 runners like I Wanna be the Hidden quit at start otherwise)
  - sleep margin: the constant is pointed at the game's "1" string instead of
    rewriting the shared value string (samiboule also changed every "20" literal)
  - existing .bak backups are never overwritten

Usage:
  dbghelper.py [options] <game.exe | folder> ...
    -lag           don't apply VPatch (input lag / frame pacing patch)
    --no-backup    don't keep .bak backups
    -j N           number of games to patch at once (default: CPU count, max 8)

Settings: config.ini next to the script/exe (created on first run):
  vpatch=1 backup=1 openfolder=0 (open the extracted folder of Studio games)
  autoclose=0 (GUI: close the window when patching is done)
  fixname=0 (GM8 games: remove characters this PC's code page lacks from the exe name, and
    give songs etc. whose names it lacks a second name the game can open; songs.py)
Command line options override it.
"""

import argparse
import codecs
import configparser
import ctypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from types import SimpleNamespace

from . import bundle
from . import gms2
from . import sleepfix
from . import songs
from . import upx
from . import vpatch

FROZEN = getattr(sys, "frozen", False)  # built with PyInstaller (bin/ is bundled inside)
HERE = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
BIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bin")
INI = os.path.join(HERE, "config.ini")
# config.ini keys (0/1); autoclose: close the GUI window when patching is done
DEFAULTS = {"vpatch": 1, "backup": 1, "fixname": 0, "openfolder": 0, "autoclose": 0}
SEVENZIP = os.path.join(BIN, "7za.dll")
DBGHELP = os.path.join(BIN, "DBGHELP.dll")
GM8X_FIX = os.path.join(BIN, "gm8x_fix.dll")
with open(os.path.join(BIN, "stutterfix"), "rb") as _f:
    STUTTERFIX = _f.read()  # renex's VPatch extension, inserted as is

MEG = 1024 * 1024
NO_WINDOW = 0x08000000  # CREATE_NO_WINDOW

OK, SKIP, FAIL = "ok", "skip", "fail"  # result kinds
INTERACTIVE = False  # started without files: prompt loop

_dir_locks = {}
_dir_locks_guard = threading.Lock()


def dir_lock(path):
    """One lock per game folder, so two jobs never touch the same data.win/DBGHELP.dll."""
    key = os.path.normcase(os.path.abspath(path))
    with _dir_locks_guard:
        return _dir_locks.setdefault(key, threading.Lock())


def run(exe, *args):
    subprocess.run([exe, *args], cwd=BIN, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   creationflags=NO_WINDOW, timeout=120)


def safe_path(path):
    """True if the external patchers can open this path."""
    return path.isascii()


class Job:
    def __init__(self, fn, opts, inner=False):
        self.fn = os.path.abspath(fn)
        self.inner = inner  # an exe taken out of a bundle: only GM8 games
        self.opts = opts
        self._work = None

    # --- per-job staging folder (ASCII path) ---------------------------------
    @property
    def work(self):
        if self._work is None:
            base = tempfile.gettempdir()
            if not safe_path(base):
                base = os.path.join(os.environ.get("SystemDrive", "C:") + "\\", "Temp")
                os.makedirs(base, exist_ok=True)
            self._work = tempfile.mkdtemp(prefix="dbgh_", dir=base)
        return self._work

    def cleanup(self):
        if self._work:
            shutil.rmtree(self._work, ignore_errors=True)

    def backup(self, path):
        bak = os.path.splitext(path)[0] + ".bak"
        if self.opts.backup and not os.path.exists(bak):  # never replace an older backup
            shutil.copyfile(path, bak)

    # --- patchers ------------------------------------------------------------
    def put_dbghelp(self, folder):
        dst = os.path.join(folder, "DBGHELP.dll")
        if os.path.exists(dst):
            return False
        shutil.copyfile(DBGHELP, dst)
        return True

    def patch_sleep(self, folder, runner):
        """Sleep margin 1 (sleepfix.py). Returns (changed, note)."""
        return sleepfix.patch_folder(folder, runner, self.backup)

    def patch_x64(self, folder):
        """64-bit runner (GMS2 2022 and later): sleep margin + lag fixes (gms2.py). DBGHELP.dll
        is 32-bit and not needed, these runners set the 1 ms timer themselves."""
        with dir_lock(folder):
            changed, note = self.patch_sleep(folder, self.fn)
            with open(self.fn, "rb") as f:
                b = bytearray(f.read())
            lags = [("input lag fix", gms2.fix_input_lag(b)), ("display lag fix", gms2.fix_display_lag(b))]
            fixed = any(lag == gms2.NEEDS_FIX for _, lag in lags)
            if fixed:
                self.backup(self.fn)
                with open(self.fn, "r+b") as f:
                    f.write(b)
        notes = [note]
        for name, lag in lags:
            notes.append(name if lag == gms2.NEEDS_FIX else name + " " + (
                "not applied (unknown runner)" if lag == gms2.UNKNOWN else lag))
        return (OK if changed or fixed else SKIP), "GMS2 (64-bit): " + ", ".join(notes)

    def patch_studio(self, folder):
        with dir_lock(folder):
            changed, note = self.patch_sleep(folder, self.fn)
            added = self.put_dbghelp(folder)
            lag = self.patch_lag86(self.fn, self.backup)
        notes = ["DBGHELP.dll added" if added else "DBGHELP.dll already there", note]
        if lag != gms2.PUMPS:
            notes.append("display lag fix" if lag == gms2.NEEDS_FIX else "display lag fix " + (
                "not applied (unknown runner)" if lag == gms2.UNKNOWN else lag))
        fixed = lag == gms2.NEEDS_FIX
        return (OK if changed or added or fixed else SKIP), "GM Studio runner: " + ", ".join(notes)

    @staticmethod
    def patch_lag86(exe, backup):
        """Display lag fix of 32-bit GMS2 runners; GM Studio 1 runners don't need it."""
        with open(exe, "rb") as f:
            b = bytearray(f.read())
        lag = gms2.fix_display_lag86(b)
        if lag == gms2.NEEDS_FIX:
            backup(exe)
            with open(exe, "r+b") as f:
                f.write(b)
        return lag

    def cab_contents(self, src):
        out = subprocess.run([SEVENZIP, "l", "-ba", "-slt", src], cwd=BIN, stdin=subprocess.DEVNULL,
                             capture_output=True, creationflags=NO_WINDOW)
        names = set()
        for line in out.stdout.decode("utf-8", "replace").splitlines():
            if line.startswith("Path = "):
                names.add(os.path.basename(line[7:].strip()).lower())
        return names

    def patch_cabinet(self):
        fn = self.fn
        src = fn
        if not safe_path(fn):
            src = os.path.join(self.work, "cab.exe")
            shutil.copyfile(fn, src)
        names = self.cab_contents(src)
        if "options.ini" not in names and "data.win" not in names:
            return FAIL, "cabinet but not a GM Studio game"

        folder = os.path.dirname(fn)
        name = os.path.splitext(os.path.basename(fn))[0]
        out = os.path.join(folder, name)
        wdir = out if safe_path(out) else os.path.join(self.work, "cab")
        os.makedirs(wdir, exist_ok=True)

        run(SEVENZIP, "x", "-y", "-o" + wdir, src)
        runners = [f for f in os.listdir(wdir) if f.lower().endswith(".exe")]
        if not runners:
            return FAIL, "extraction failed"
        shutil.copyfile(DBGHELP, os.path.join(wdir, "DBGHELP.dll"))
        ini = os.path.join(wdir, "options.ini")
        if os.path.exists(ini):
            os.remove(ini)
        runner = os.path.join(wdir, name + ".exe")
        os.replace(os.path.join(wdir, runners[0]), runner)
        sleepfix.patch_folder(wdir, runner, lambda path: None)  # fresh files: no backup
        self.patch_lag86(runner, lambda path: None)

        if wdir != out:
            shutil.copytree(wdir, out, dirs_exist_ok=True)
        if src != fn:
            os.remove(src)
        self.backup(fn)
        os.remove(fn)
        if self.opts.openfolder:
            os.startfile(out)
        return OK, "GM Studio (extracted to \"%s\\\")" % name

    def patch_gm8(self, vpatch_ok):
        fn = self.fn
        staged = not safe_path(fn)
        t = os.path.join(self.work, "game.exe") if staged else fn
        if staged:
            shutil.copyfile(fn, t)

        # gm8x_fix writes its backup to <exe>.bak: keep an existing one (the original) aside
        bak = t + ".bak"
        old_bak = None
        if os.path.exists(bak):
            old_bak = bak + ".dhkeep"
            os.replace(bak, old_bak)
        args = ["-s"] + ([] if self.opts.vpatch else ["-ni"]) + [t]
        run(GM8X_FIX, *args)
        notes = []
        if os.path.exists(bak):
            if not self.opts.backup:
                os.remove(bak)
            elif staged and not os.path.exists(fn + ".bak"):
                shutil.copyfile(bak, fn + ".bak")
            notes.append("gm8x_fix")
            kind = OK
        else:
            # nothing to apply (so it doesn't ask or change anything): let it say why
            out = subprocess.run([GM8X_FIX] + args[1:], cwd=BIN, stdin=subprocess.DEVNULL,
                                 capture_output=True, creationflags=NO_WINDOW).stdout
            notes.append("gm8x_fix already applied" if b"already applied" in out else
                         "gm8x_fix not applied (unsupported GM version)" if b"cannot be patched" in out
                         else "gm8x_fix not applied")
            kind = SKIP
        if old_bak:
            os.replace(old_bak, bak)  # the older backup wins
        fixed = kind == OK  # gm8x_fix made a backup of the original

        # VPatch (vpatch.py, a port of the fixed Node.js version): detects an existing
        # VPatch and moves its function ids past the game's own extension ids
        if self.opts.vpatch and vpatch_ok:
            with open(t, "rb") as f:
                data = f.read()
            try:
                out, moved = vpatch.vpatch(data, STUTTERFIX)
            except vpatch.AlreadyPatched:
                notes.append("VPatch already applied")
            except Exception:
                notes.append("VPatch not applied")
            else:
                if not fixed:
                    self.backup(fn)  # back up only when the exe is really about to change
                with open(t, "wb") as f:
                    f.write(out)
                notes.append("VPatch (ids moved)" if moved else "VPatch")
                kind = OK

        if staged:
            copy_back(t, fn)
        return kind, "GM8: " + ", ".join(notes)

    def patch_upx(self):
        """GM8 game with a UPX-compressed runner: the patchers need it unpacked."""
        with open(self.fn, "rb") as f:
            b = f.read()
        if upx.is_gm82(b):
            return SKIP, "GM 8.2 (patches already present)"
        try:
            b = upx.unpack(b)
        except Exception:
            return FAIL, "not patchable (UPX-compressed exe)"
        t = os.path.join(self.work, "unpacked.exe")
        with open(t, "wb") as f:
            f.write(b)
        opts = SimpleNamespace(vpatch=self.opts.vpatch, backup=False, openfolder=False)
        job = Job(t, opts, inner=True)
        try:
            kind, msg = job.patch_gm8(True)
        finally:
            job.cleanup()
        if kind != OK:
            return FAIL, "not patchable (UPX-compressed exe)"
        if self.opts.backup and not os.path.exists(self.fn + ".bak"):
            shutil.copyfile(self.fn, self.fn + ".bak")
        copy_back(t, self.fn)
        return kind, msg.replace("GM8: ", "GM8: UPX unpacked, ", 1)

    def patch_bundle(self):
        """Launcher with the game packed inside (bundle.py). None if it isn't one after all."""
        with open(self.fn, "rb") as f:
            b = f.read()
        found = bundle.files(b)
        if not found:
            return None
        main, entries = found
        opts = SimpleNamespace(vpatch=self.opts.vpatch, backup=False, openfolder=False)
        data = next(b[at:at + size] for name, _, at, size in entries if name == main)
        if b"GameMaker.Runner" in data or gms2.is_x64(data) and gms2.is_runner(data):
            return self.patch_studio_bundle(b, main, entries, opts)
        new, added, kinds, notes, gm8s = {}, [], [], [], []
        for i, (name, _, data, size) in enumerate(entries):
            if not name.lower().endswith(".exe"):
                continue
            t = os.path.join(self.work, "inner%d.exe" % i)
            with open(t, "wb") as f:
                f.write(b[data:data + size])
            kind, msg = work(t, opts, inner=True)
            if kind == FAIL and name != main:
                continue
            if kind != FAIL:
                gm8s.append(i)
            kinds.append(kind)
            if kind == OK:
                with open(t, "rb") as f:
                    new[i] = f.read()
            msg = msg.replace("GM8: ", "", 1)
            notes.insert(0 if name == main else len(notes), msg if name == main else name + ": " + msg)
        if gm8s and getattr(self.opts, "fixname", False) and not all(e[0].isascii() for e in entries):
            new, added, note = self.bundle_songs(b, entries, new, gm8s)
            notes += note
        if new:
            self.write_bundle(bundle.replace(b, entries, new, added))
        kind = OK if new else SKIP if SKIP in kinds else FAIL
        return kind, ", ".join(notes) if kind == FAIL else "GM8 (packed exe): " + ", ".join(notes)

    def write_bundle(self, data):
        if self.opts.backup and not os.path.exists(self.fn + ".bak"):
            shutil.copyfile(self.fn, self.fn + ".bak")
        t = os.path.join(self.work, "bundle.exe")
        with open(t, "wb") as f:
            f.write(data)
        copy_back(t, self.fn)

    def unpack_bundle(self, b, entries, new=()):
        """The packed files (new: other data for some of them) in a temp folder; their paths
        in the order of entries, None if they can't be unpacked."""
        folder = os.path.join(self.work, "bundle")
        paths = [os.path.normpath(os.path.join(folder, name)) for name, *_ in entries]
        if (not all(p.startswith(folder + os.sep) for p in paths)
                or len({os.path.normcase(p) for p in paths}) != len(paths)):
            return None
        for i, (path, (_, _, at, size)) in enumerate(zip(paths, entries)):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as f:
                f.write(new[i] if i in new else b[at:at + size])
        return paths

    def bundle_changes(self, b, entries, paths):
        """What is different in that folder now: ({entry index: data}, [(new file, data)])."""
        folder = os.path.join(self.work, "bundle")
        new, added, known = {}, [], {os.path.normcase(p): i for i, p in enumerate(paths)}
        for root, _, files in os.walk(folder):
            for name in files:
                path = os.path.join(root, name)
                with open(path, "rb") as f:
                    data = f.read()
                i = known.get(os.path.normcase(path))
                if i is None:
                    added.append((os.path.relpath(path, folder), data))
                elif data != b[entries[i][2]:entries[i][2] + entries[i][3]]:
                    new[i] = data
        return new, added

    def bundle_songs(self, b, entries, new, gm8s):
        """fix_songs for the packed GM8 games (gm8s: entry indexes). Returns new, added, notes."""
        paths = self.unpack_bundle(b, entries, new)
        if not paths:
            return new, [], ["song names not changed (packed exe)"]
        n, notes = 0, []
        for i in gm8s:
            def save(data, path=paths[i]):
                with open(path, "wb") as f:
                    f.write(data)
            try:
                n += songs.fix(paths[i], save)
            except songs.Problem as e:
                notes.append("song names not changed (%s)" % e)
        if n:
            notes.insert(0, song_note(n))
        return (*self.bundle_changes(b, entries, paths), notes)

    def patch_studio_bundle(self, b, main, entries, opts):
        """Studio game in such a launcher: patched in a temp folder, then packed again."""
        paths = self.unpack_bundle(b, entries)
        if not paths:
            return FAIL, "not patchable (packed exe)"
        exe = next(p for p, e in zip(paths, entries) if e[0] == main)
        kind, msg = work(exe, opts)
        if kind != OK:
            return kind, msg
        new, added = self.bundle_changes(b, entries, paths)
        self.write_bundle(bundle.replace(b, entries, new, added))
        return kind, "packed exe, " + msg

    def fix_songs(self):
        """Names of songs etc. the game can't open on this PC (songs.py). Returns the notes."""
        def save(data):
            baks = self.fn + ".bak", os.path.splitext(self.fn)[0] + ".bak"
            if self.opts.backup and not any(map(os.path.exists, baks)):
                shutil.copyfile(self.fn, baks[0])
            t = os.path.join(self.work, "names.exe")
            with open(t, "wb") as f:
                f.write(data)
            copy_back(t, self.fn)
        try:
            with dir_lock(os.path.dirname(self.fn)):  # several exes may share the songs
                n = songs.fix(self.fn, save)
        except songs.Problem as e:
            return ["song names not changed (%s)" % e]
        return [song_note(n)] if n else []

    # --- detection (same checks/offsets as patch.gml) -------------------------
    def patch(self):
        fn = self.fn
        size = os.path.getsize(fn)
        with open(fn, "rb") as f:
            b = f.read(min(size, 3 * MEG))
            f.seek(max(0, size - MEG))
            tail = f.read()

        if not self.inner and bundle.is_bundle(b, tail, size):
            result = self.patch_bundle()
            if result:
                return result

        if b.find(b"CABINET", 0, 4096 + 7) >= 0:
            if self.inner:
                return FAIL, "not a GM8 game (packed exe)"
            return self.patch_cabinet()

        folder = os.path.dirname(fn)
        t0 = len(tail)
        if self.inner and (b"Maker.Runner" in tail or gms2.is_x64(b)):
            return FAIL, "not a GM8 game (packed exe)"
        if tail.find(b"Maker.Runner", max(0, t0 - 2048)) >= 0:
            if gms2.is_x64(b):
                return self.patch_x64(folder)
            return self.patch_studio(folder)
        yyc = t0 - 276428
        if yyc >= 0 and tail.find(b"Maker.Runner", yyc, yyc + 2048 + 12) >= 0:
            with dir_lock(folder):
                added = self.put_dbghelp(folder)
            return (OK, "GM Studio YYC") if added else (SKIP, "GM Studio YYC (already patched)")

        def at(pos, sig):
            return b[pos:pos + len(sig)] == sig

        def u32(pos):
            return int.from_bytes(b[pos:pos + 4], "little") if pos + 4 <= len(b) else -1

        if at(243248, b"mmfs2.dll"):
            return FAIL, "Multimedia Fusion 2 game (can't patch)"
        if at(1451105, b"Version 7"):
            return self.patch_gm8(False)
        if b.find(b"UPX", 0, 4096 + 3) >= 0:
            return self.patch_upx()
        if u32(1329856) == 2000000:
            return self.patch_gm8(True)
        if b.find(b"Game Maker", 1442880, 1442880 + 1024 + 10) >= 0:
            return self.patch_gm8(True)
        if u32(2254998) == 810:
            return self.patch_gm8(True)
        region = b[1900000:2300000 + 3]
        p81 = region.find(b"\xc4\xfb\x39\x00")
        p82 = region.find(b"\x44\x52\x36\x00")
        if p81 >= 0 and (p82 < 0 or p81 < p82):
            return self.patch_gm8(True)
        if p82 >= 0:
            return SKIP, "GM 8.2 (patches already present)"
        if gms2.is_x64(b):  # e.g. YYC games: no version info where the check above looks
            with open(fn, "rb") as f:
                if gms2.is_runner(f.read()):
                    return self.patch_x64(folder)
        if b"TRunnerForm" in b and b"of GameMaker\x06G8.1." in b:  # early GM 8.1 runners
            return self.patch_gm8(True)
        if not self.inner:
            with open(fn, "rb") as f:  # Studio runner with something appended to the exe
                whole = f.read()
            if b"GameMaker.Runner" in whole and (os.path.isfile(os.path.join(folder, "data.win"))
                                                 or sleepfix.embedded_form(whole) is not None):
                return self.patch_studio(folder)
        return FAIL, "not a Game Maker game"


# --- console colors (ANSI; off when redirected or NO_COLOR is set) ---------------
USE_COLOR = bool(sys.stdout) and sys.stdout.isatty() and "NO_COLOR" not in os.environ
if USE_COLOR and os.name == "nt":
    try:  # enable ANSI escape handling in the Windows console
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.GetStdHandle(-11)
        mode = ctypes.c_uint32()
        if k32.GetConsoleMode(h, ctypes.byref(mode)):
            k32.SetConsoleMode(h, mode.value | 0x0004)
    except Exception:
        USE_COLOR = False

RED, GREEN, YELLOW, CYAN, GRAY, BOLD = "91", "92", "93", "96", "90", "1"


def c(code, text):
    return "\033[%sm%s\033[0m" % (code, text) if USE_COLOR else text


def color_msg(msg):
    """Color each comma-separated part of a result message."""
    parts = []
    for part in msg.split(", "):
        low = part.lower()
        if any(k in low for k in ("not applied", "already", "not changed", "unsupported folder")):
            parts.append(c(YELLOW, part))
        elif low.startswith(("error", "not a", "not patchable", "cabinet but", "extraction failed", "multimedia")):
            parts.append(c(RED, part))
        else:
            parts.append(c(GREEN, part))
    return c(GRAY, ", ").join(parts)


def song_note(n):
    return "%d song name%s fixed" % (n, "s"[:n != 1])


def copy_back(src, dst):
    tmp = dst + ".dhtmp"
    shutil.copyfile(src, tmp)
    os.replace(tmp, dst)


def collect(paths, skipped=None):
    games = []
    for p in paths:
        p = p.strip().strip('"')
        if os.path.isdir(p):
            for root, _, files in os.walk(p):
                games += [os.path.join(root, f) for f in files if f.lower().endswith(".exe")]
        elif p.lower().endswith(".exe") and os.path.isfile(p):
            games.append(p)
        elif skipped is not None:
            skipped.append(p)
        else:
            print("skipping (not an .exe or folder): " + p)
    return games


def supported(text, cp=None):
    """text without the characters the code page (default: this PC's) doesn't have."""
    cp = cp or ctypes.windll.kernel32.GetACP()

    def ok(ch):
        try:
            b, _ = codecs.code_page_encode(cp, ch, "strict")
            return codecs.code_page_decode(cp, b, "strict", True)[0] == ch
        except UnicodeError:
            return False
    return "".join(ch for ch in text if ok(ch))


def compose(text):
    """Letter + separate accent -> one character (Windows' NFC; unicodedata isn't in the exe)."""
    out = ctypes.create_unicode_buffer(4 * len(text) + 16)
    n = ctypes.WinDLL("kernel32").NormalizeString(1, text, -1, out, len(out))
    return out.value if n > 0 else text


def clean_name(name, cp=None):
    """The exe name with only characters of the code page; None if it is fine already."""
    if supported(name, cp) == name:
        return None
    stem, ext = os.path.splitext(compose(name))
    stem = re.sub(r"\s+", " ", supported(stem, cp)).strip(" .")
    return (stem if any(ch.isalnum() for ch in stem) else "game") + ext


FOLDER_NOTE = "unsupported folder name: "


def fix_name(fn, cp=None):
    """GM8 games get their own path in the PC's code page and can't open their exe
    ("Cannot read the game file") when it has other characters. Renames the exe; a backup
    keeps the original name. Returns the notes for the result message."""
    folder, name = os.path.split(os.path.abspath(fn))
    notes = []
    new = clean_name(name, cp)
    if new:
        stem, ext = os.path.splitext(new)
        for n in range(1, 100):
            to = stem + (" (%d)" % n if n > 1 else "") + ext
            try:
                os.rename(fn, os.path.join(folder, to))  # never replaces another file
            except FileExistsError:
                continue
            except OSError:
                notes.append("exe name not changed (in use?)")
            else:
                notes.append('renamed to "%s"' % to)
            break
    bad = [p for p in folder.split(os.sep) if supported(p, cp) != p]
    if bad:
        notes.append(FOLDER_NOTE + " / ".join('"%s"' % p for p in bad)
                     + " (rename if the game doesn't start)")
    return notes


def work(fn, opts, inner=False):
    job = Job(fn, opts, inner)
    try:
        kind, msg = job.patch()
        if (getattr(opts, "fixname", False) and not inner and kind != FAIL
                and msg.startswith(("GM8: ", "GM 8.2"))):
            notes = job.fix_songs()
            if any(note.endswith("fixed") for note in notes):
                kind = OK
            msg = ", ".join([msg] + notes + fix_name(job.fn))
        return kind, msg
    except Exception as e:  # keep going with the other games
        return FAIL, "error: %s" % e
    finally:
        job.cleanup()


def load_config():
    """config.ini: created with the defaults when missing; keys missing from an
    existing file (e.g. added in a newer version) are appended with their defaults."""
    cfg = configparser.ConfigParser()
    try:
        cfg.read(INI, encoding="utf-8-sig")
    except configparser.Error as e:
        print(c(RED, "config.ini ignored: %s" % e))
        cfg = None
    if cfg is not None:
        if not cfg.has_section("settings"):
            cfg.add_section("settings")
        missing = [k for k in DEFAULTS if not cfg.has_option("settings", k)]
        if missing:
            try:
                text = ""
                if os.path.exists(INI):
                    with open(INI, encoding="utf-8-sig") as f:
                        text = f.read()
                if text and not text.endswith("\n"):
                    text += "\n"
                if "[settings]" not in text.lower():
                    text += "[settings]\n"
                text += "".join("%s=%d\n" % (k, DEFAULTS[k]) for k in missing)
                with open(INI, "w", encoding="utf-8") as f:
                    f.write(text)
            except OSError:
                pass

    def get(key, default):
        try:
            v = cfg.get("settings", key) if cfg else None
        except (configparser.Error, KeyError):
            v = None
        if v is None or v.strip() == "":
            return default
        if v.strip() in ("0", "1"):
            return int(v.strip())
        print(c(RED, "config.ini: bad %s value (use 0 or 1), using %d" % (key, default)))
        return default

    def workers():
        try:
            return max(0, int(cfg.get("settings", "workers", fallback="0"))) if cfg else 0
        except ValueError:
            return 0
    return {k: bool(get(k, d)) for k, d in DEFAULTS.items()}, workers()


def main():
    flags, workers = load_config()
    vpatch, backup, openfolder = flags["vpatch"], flags["backup"], flags["openfolder"]
    ap = argparse.ArgumentParser(description="ImprovedDebuggerHelper")
    ap.add_argument("paths", nargs="*")
    ap.add_argument("-lag", dest="vpatch", action="store_false", default=vpatch,
                    help="don't apply VPatch")
    ap.add_argument("--no-backup", dest="backup", action="store_false", default=backup)
    ap.add_argument("-j", type=int, default=workers if workers > 0 else min(8, os.cpu_count() or 4))
    opts = ap.parse_args()
    opts.openfolder = openfolder
    opts.fixname = flags["fixname"]

    if opts.paths:
        return patch_all(collect(opts.paths), opts)

    # started without files (double-click): drop any number of games/folders onto the
    # window, press Enter to patch them, repeat; an empty line exits
    global INTERACTIVE
    INTERACTIVE = True
    code = 0
    while True:
        try:
            line = input(c(CYAN, "Drop games (.exe) or folders here and press Enter "
                                 "(empty Enter to quit): "))
        except EOFError:
            break
        if not line.strip():
            break
        code = patch_all(collect(split_paths(line)), opts)
        print()
    return code


def split_paths(line):
    """Paths dropped onto a console window: separated by spaces, quoted when they contain one."""
    line = line.strip()
    if os.path.exists(line.strip('"')):  # a single (maybe unquoted) path with spaces
        return [line.strip('"')]
    return [a or b for a, b in re.findall(r'"([^"]+)"|(\S+)', line)]


MARKS = {OK: "✔", SKIP: "－", FAIL: "❌"}


def write_log(games, results, summary):
    try:
        with open(os.path.join(HERE, "log.txt"), "w", encoding="utf-8") as log:
            log.write("ImprovedDebuggerHelper batch patch log\n")
            log.write(datetime.now().strftime("%Y/%m/%d %H:%M:%S") + "\n\n")
            for g in games:
                kind, msg = results[g]
                log.write("%s %s  [%s]\n" % (MARKS[kind], g, msg))
            log.write("\n" + summary + "\n")
    except OSError:
        pass


def patch_all(games, opts):
    if not games:
        print("No games found.")
        return 1

    print(c(CYAN, "%d exe found, patching with %d workers..." % (len(games), opts.j)))
    onoff = lambda v: "on" if v else "off"
    print(c(GRAY, "VPatch: %s / backup: %s / open folder: %s\n" % (
        onoff(opts.vpatch), onoff(opts.backup), onoff(opts.openfolder))))
    marks = {OK: "✔", SKIP: "－", FAIL: "❌"}
    colors = {OK: GREEN, SKIP: YELLOW, FAIL: RED}
    results = {}
    with ThreadPoolExecutor(max_workers=max(1, opts.j)) as pool:
        futs = {pool.submit(work, g, opts): g for g in games}
        for fut in as_completed(futs):
            g = futs[fut]
            kind, msg = fut.result()
            results[g] = (kind, msg)
            print("%s %s  %s" % (c(colors[kind], marks[kind]), c(BOLD, os.path.basename(g)),
                                 c(GRAY, "[") + color_msg(msg) + c(GRAY, "]")), flush=True)

    n = {k: sum(1 for r in results.values() if r[0] == k) for k in marks}
    summary = "%d exe found / %d patched / %d already patched / %d not patchable" % (
        len(games), n[OK], n[SKIP], n[FAIL])
    summary_c = "%d exe found / %s / %s / %s" % (
        len(games), c(GREEN, "%d patched" % n[OK]), c(YELLOW, "%d already patched" % n[SKIP]),
        c(RED if n[FAIL] else GRAY, "%d not patchable" % n[FAIL]))
    if len(games) > 1:
        write_log(games, results, summary)
    print("\n" + summary_c)
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    try:
        code = main()
    except KeyboardInterrupt:
        code = 1
    if FROZEN and not INTERACTIVE:  # keep the window open after drag and drop onto the exe
        try:
            input("\nPress Enter to exit...")
        except EOFError:
            pass
    sys.exit(code)
