"""Sleep margin 1 for GameMaker: Studio games (replaces samiboule).

The sleep margin is how long the frame wait spins instead of sleeping; with the
1 ms timer from DBGHELP.dll, 1 is enough.
  - runners from ~2016 on read the @@SleepMargin constant from data.win (OPTN chunk)
  - older ones with the setting read SleepMargin from options.ini [Windows]

data.win: the constant's value is a pointer to a string. Strings are shared, so
the value string itself is never changed (samiboule rewrote it in place, which also
changed the same literal wherever the game used it, e.g. "20" -> "1"): the
constant is pointed at the game's existing "1" string instead. Nothing moves, so
the file keeps its size and every other byte.
"""

import os
import re
import struct

ALREADY, PATCHED, NO_ONE, NO_CONSTANT = "already", "patched", "no '1' string", "no constant"
INI_KEYS = b"SleepMargin\x00AlternateSyncMethod"  # runners that read options.ini


def _u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def _chunks(b, form):
    """{name: (start, end)} of the FORM at offset form, or None."""
    if b[form:form + 4] != b"FORM" or form + 8 > len(b):
        return None
    end = form + 8 + _u32(b, form + 4)
    if end > len(b):
        return None
    p, out = form + 8, {}
    while p + 8 <= end:
        size = _u32(b, p + 4)
        out[b[p:p + 4].decode("latin-1")] = (p + 8, p + 8 + size)
        p += 8 + size
    return out


def _strings(b, base, ch):
    """{pointer value: content} of the STRG chunk. Pointers are relative to base."""
    s, e = ch["STRG"]
    n = _u32(b, s)
    out = {}
    for i in range(n):
        ptr = _u32(b, s + 4 + 4 * i)
        at = base + ptr
        if at + 4 > len(b):
            continue
        ln = _u32(b, at)
        out[ptr + 4] = bytes(b[at + 4:at + 4 + ln])
    return out


def set_sleep_margin(b, form=0):
    """Point @@SleepMargin of the data.win FORM at offset form (in bytearray b) at '1'."""
    ch = _chunks(b, form)
    if not ch or "OPTN" not in ch or "STRG" not in ch:
        return NO_CONSTANT
    strs = _strings(b, form, ch)
    name = [p for p, s in strs.items() if s == b"@@SleepMargin"]
    if not name:
        return NO_CONSTANT
    s, e = ch["OPTN"]
    for p in range(s, e - 7, 4):  # the constants are (name, value) pointer pairs
        if _u32(b, p) == name[0] and _u32(b, p + 4) in strs:
            value = _u32(b, p + 4)
            if strs[value] == b"1":
                return ALREADY
            ones = sorted(q for q, t in strs.items() if t == b"1")
            if not ones:
                return NO_ONE
            struct.pack_into("<I", b, p + 4, ones[0])
            return PATCHED
    return NO_CONSTANT


def embedded_form(exe):
    """Offset of a data.win FORM stored inside a runner exe, or None."""
    for m in re.finditer(b"FORM", exe):
        o = m.start()
        if exe[o + 8:o + 12] == b"GEN8" and _chunks(exe, o):
            return o
    return None


def set_ini(path):
    """SleepMargin=1 in [Windows] of options.ini (created if missing). True if changed."""
    try:
        with open(path, "rb") as f:
            text = f.read().decode("latin-1")
    except FileNotFoundError:
        text = ""
    nl = "\r\n" if "\r\n" in text or not text else "\n"
    lines = text.splitlines()
    sec = next((i for i, l in enumerate(lines) if l.strip().lower() == "[windows]"), None)
    if sec is None:
        lines += ["[Windows]", "SleepMargin=1"]
    else:
        end = sec + 1  # end of the [Windows] section
        while end < len(lines) and not lines[end].strip().startswith("["):
            end += 1
        key = next((i for i in range(sec + 1, end)
                    if lines[i].split("=", 1)[0].strip().lower() == "sleepmargin"), None)
        if key is not None:
            if lines[key].split("=", 1)[-1].strip() == "1":
                return False
            lines[key] = "SleepMargin=1"
        else:
            while end > sec + 1 and not lines[end - 1].strip():
                end -= 1
            lines.insert(end, "SleepMargin=1")
    with open(path, "wb") as f:
        f.write((nl.join(lines) + nl).encode("latin-1"))
    return True


def patch_folder(folder, runner, backup):
    """Sleep margin for the Studio runner exe in folder. backup(path) is called before
    a game file is changed. Returns (changed, note)."""
    data = os.path.join(folder, "data.win")
    if os.path.isfile(data):
        with open(data, "rb") as f:
            b = bytearray(f.read())
        r = set_sleep_margin(b)
        if r == PATCHED:
            backup(data)
            with open(data, "r+b") as f:
                f.write(b)
            return True, "sleep margin 1"
        if r == ALREADY:
            return False, "sleep margin already 1"
        if r == NO_ONE:
            return False, "sleep margin not changed (no \"1\" string)"
    else:
        with open(runner, "rb") as f:
            b = bytearray(f.read())
        form = embedded_form(b)
        if form is not None:
            r = set_sleep_margin(b, form)
            if r == PATCHED:
                backup(runner)
                with open(runner, "r+b") as f:
                    f.write(b)
                return True, "sleep margin 1 (data.win inside the exe)"
            if r == ALREADY:
                return False, "sleep margin already 1"
            if r == NO_ONE:
                return False, "sleep margin not changed (no \"1\" string)"
    # no constant: runners from late 2015 to 2016 read options.ini
    with open(runner, "rb") as f:
        if INI_KEYS not in f.read():
            return False, "no sleep margin setting in this runner"
    ini = os.path.join(folder, "options.ini")
    if set_ini(ini):
        return True, "sleep margin 1 (options.ini)"
    return False, "sleep margin already 1 (options.ini)"
