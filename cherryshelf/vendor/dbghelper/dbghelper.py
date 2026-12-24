"""Improved Debugger Helper (Python port)

Port of renex's Debugger Helper v0.6 (GM8.2 tool) that drives the same patchers:
  - GM Studio: DBGHELP.dll (scheduler fix) + sleep margin patch (samiboule)
  - GM 7/8/8.1: gm8x_fix (Floogle) + VPatch (renex)

Differences from the GM version:
  - never opens the output folder after patching a Studio cabinet
  - patches several games at once (one worker per game)
  - no music / window; paths with any characters work (non-ASCII paths are
    staged in a private temp folder per job, because the patchers can't open them)
  - bin/data/indexdjs (VPatch) fixed: detects an existing VPatch instead of stacking
    it again, and renumbers its extension function ids when they collide with the
    game's own GM8.2 extensions (gm82core/gm82snd -> "Wrong number of arguments")
    and finds the GM8.1 runner's integrity check by pattern instead of a fixed offset
    (older 8.1 runners like I Wanna be the Hidden quit at start otherwise)
    (original/indexdjs.orig is the untouched original)
  - existing .bak backups are never overwritten

Usage:
  dbghelper.py [options] <game.exe | folder> ...
    -lag           don't apply VPatch (input lag / frame pacing patch)
    --no-backup    don't keep .bak backups
    -j N           number of games to patch at once (default: CPU count, max 8)

Settings: config.ini next to the script/exe (created on first run):
  vpatch=1 backup=1 openfolder=0 (open the extracted folder of Studio games)
  autoclose=0 (GUI: close the window when patching is done)
Command line options override it.
"""

import argparse
import configparser
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

FROZEN = getattr(sys, "frozen", False)  # built with PyInstaller (bin/ is bundled inside)
HERE = os.path.dirname(sys.executable if FROZEN else os.path.abspath(__file__))
# bin/ sits next to this file when it is embedded (also inside Cherry Shelf's exe);
# the standalone PyInstaller build unpacks it into _MEIPASS instead
_MODULE_BIN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bin")
BIN = _MODULE_BIN if os.path.isdir(_MODULE_BIN) else os.path.join(getattr(sys, "_MEIPASS", HERE), "bin")
INI = os.path.join(HERE, "config.ini")
# config.ini keys (0/1); autoclose: close the GUI window when patching is done
DEFAULTS = {"vpatch": 1, "backup": 1, "openfolder": 0, "autoclose": 0}
SEVENZIP = os.path.join(BIN, "7za.dll")
DBGHELP = os.path.join(BIN, "DBGHELP.dll")
GM8X_FIX = os.path.join(BIN, "gm8x_fix.dll")
VPATCHER = os.path.join(BIN, "vpatcher.dll")
SAMIBOULE = os.path.join(BIN, "samiboule.dll")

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


TOOL_TIMEOUT = 120  # seconds; the patchers normally need a few


def run(exe, *args):
    """Run a patcher and return its output. One that hangs is ended together with the programs it
    started (VPatch runs Node.js), so nothing keeps using the CPU in the background."""
    proc = subprocess.Popen([exe, *args], cwd=BIN, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
    try:
        return proc.communicate(timeout=TOOL_TIMEOUT)[0]
    except BaseException as exc:
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        proc.communicate()
        if isinstance(exc, subprocess.TimeoutExpired):
            return b""
        raise


def safe_path(path):
    """True if the external patchers can open this path."""
    return path.isascii()


class Job:
    def __init__(self, fn, opts):
        self.fn = os.path.abspath(fn)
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

    def patch_sleep(self, folder):
        data = os.path.join(folder, "data.win")
        if not os.path.exists(data):
            return
        if safe_path(data):
            run(SAMIBOULE, data)
        else:
            t = os.path.join(self.work, "data.win")
            shutil.copyfile(data, t)
            run(SAMIBOULE, t)
            copy_back(t, data)
            os.remove(t)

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
        self.patch_sleep(wdir)
        os.replace(os.path.join(wdir, runners[0]), os.path.join(wdir, name + ".exe"))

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
            notes.append("gm8x_fix not applied (already patched?)")
            kind = SKIP
        if old_bak:
            os.replace(old_bak, bak)  # the older backup wins
        fixed = kind == OK  # gm8x_fix made a backup of the original

        # bin/data/indexdjs is fixed to detect an existing VPatch (the original stacked it again)
        # and to renumber its function ids when they collide with the game's GM8.2 extensions
        if self.opts.vpatch and vpatch_ok:
            log = run(VPATCHER, "-q", t).decode("utf-8", "replace")
            vfix = os.path.splitext(t)[0] + "_vfix.exe"
            if os.path.exists(vfix):
                if not fixed:
                    self.backup(fn)  # back up only when the exe is really about to change
                os.replace(vfix, t)
                notes.append("VPatch (ids moved)" if "collide" in log else "VPatch")
                kind = OK
            elif "already vpatched" in log:
                notes.append("VPatch already applied")
            else:
                notes.append("VPatch not applied")

        if staged:
            copy_back(t, fn)
        return kind, "GM8: " + ", ".join(notes)

    # --- detection (same checks/offsets as patch.gml) -------------------------
    def patch(self):
        fn = self.fn
        size = os.path.getsize(fn)
        with open(fn, "rb") as f:
            b = f.read(min(size, 3 * MEG))
            f.seek(max(0, size - MEG))
            tail = f.read()

        if b.find(b"CABINET", 0, 4096 + 7) >= 0:
            return self.patch_cabinet()

        folder = os.path.dirname(fn)
        t0 = len(tail)
        if tail.find(b"Maker.Runner", max(0, t0 - 2048)) >= 0:
            with dir_lock(folder):
                self.patch_sleep(folder)
                self.put_dbghelp(folder)
            return OK, "GM Studio runner"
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
            return self.patch_gm8(False)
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
        if "not applied" in low or "already" in low:
            parts.append(c(YELLOW, part))
        elif low.startswith(("error", "not a", "cabinet but", "extraction failed", "multimedia")):
            parts.append(c(RED, part))
        else:
            parts.append(c(GREEN, part))
    return c(GRAY, ", ").join(parts)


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


def work(fn, opts):
    job = Job(fn, opts)
    try:
        return job.patch()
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
    ap = argparse.ArgumentParser(description="Improved Debugger Helper")
    ap.add_argument("paths", nargs="*")
    ap.add_argument("-lag", dest="vpatch", action="store_false", default=vpatch,
                    help="don't apply VPatch")
    ap.add_argument("--no-backup", dest="backup", action="store_false", default=backup)
    ap.add_argument("-j", type=int, default=workers if workers > 0 else min(8, os.cpu_count() or 4))
    opts = ap.parse_args()
    opts.openfolder = openfolder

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
            log.write("Improved Debugger Helper batch patch log\n")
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
