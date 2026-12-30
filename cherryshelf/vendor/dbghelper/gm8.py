"""Reads and rewrites the code strings of a GameMaker 8.0 / 8.1 exe.

open_game() undoes the encryption layers (vpatch.py) and walks the data section by section, so
strings may change their length: every length in front of them is written again.
"""
import re
import struct
import zlib

from . import vpatch as c
from .vpatch import u32


class Unsupported(Exception):
    pass


def _sections(exe):
    pe = u32(exe, 0x3C)
    n, opt = struct.unpack_from("<H", exe, pe + 6)[0], struct.unpack_from("<H", exe, pe + 20)[0]
    return [bytes(exe[pe + 24 + opt + 40 * i:pe + 24 + opt + 40 * i + 4]) for i in range(n)]


class Game:
    """exe: decrypted copy. data..end: the part inside the GM8.0 cipher."""

    def __init__(self, raw):
        exe = self.exe = bytearray(raw)
        if exe[:2] != b"MZ" or exe[u32(exe, 0x3C):u32(exe, 0x3C) + 6] != b"PE\0\0\x4C\x01":
            raise Unsupported("not a 32-bit exe")
        if b"UPX0" in _sections(exe):
            raise Unsupported("UPX")
        self.gm81, self.xor_at = False, None
        self.anti = c.antidec_check80(exe)
        if self.anti is None:
            self.anti = c.antidec_check81(exe)
            self.gm81 = self.anti is not None
        if self.anti is None:
            pos = c.gm80_check(exe)
            if pos is None:
                self.gm81 = True
                pos = self._open81()
        else:
            pos = c.antidec_decrypt(exe, self.anti)
            if self.gm81:
                r = c.seek_value(exe, pos, 0xF7140067)
                if r is None:
                    raise Unsupported("unknown format")
                self.xor_at = r[1]
                pos = c.gm81_xor(exe, self.xor_at) + 4
            pos += 16
        for _ in range(3):  # settings, DirectX dll
            pos += 4 + u32(exe, pos)
            if pos + 4 > len(exe):
                raise Unsupported("unknown format")
        self.start = pos
        p = c._gm80_tables(exe, pos)[1]
        self.data, self.end = p, p + u32(exe, p - 4)
        if self.end > len(exe):
            raise Unsupported("unknown format")
        c.gm80_decrypt(exe, pos)

    def _open81(self):
        for f in (c.gm81_check, c.gm81_check_lazy):
            pos = f(self.exe)
            if pos is not None:
                self.check81 = f
                return pos
        raise Unsupported("unknown format")

    def build(self, data):
        """The encrypted exe with other game data (what self.exe[data:end] holds)."""
        exe, tail = self.exe, bytes(self.exe[self.end:])
        exe[self.data:] = data
        c.gm80_encrypt(exe, self.start)
        exe += tail
        if self.anti is None:
            if self.gm81:
                self.check81(exe)
                c.skip_integrity_check(exe)
        else:
            if self.gm81:
                c.gm81_xor(exe, self.xor_at)
            c.antidec_encrypt(exe, self.anti)
        return bytes(exe)


class Walk:
    """Copies data while reading it; strings go through edit(bytes) -> bytes."""

    def __init__(self, b, o, edit, end=None):
        self.b, self.o, self.edit = b, o, edit
        self.end = len(b) if end is None else end
        self.out, self.kept = [], o

    def u32(self, want=None):
        if self.o + 4 > self.end:
            raise Unsupported("data layout")
        v = u32(self.b, self.o)
        self.o += 4
        if want is not None and v != want:
            raise Unsupported("data layout (%d, not %d)" % (v, want))
        return v

    def skip(self, n):
        self.o += n
        if self.o > self.end:
            raise Unsupported("data layout")

    def raw(self):
        n = self.u32()
        a = self.o
        self.skip(n)
        return bytes(self.b[a:a + n])

    def put(self, at, new):
        """Replaces the length-prefixed block that began at `at` and ends here."""
        self.out += [bytes(self.b[self.kept:at]), struct.pack("<I", len(new)), new]
        self.kept = self.o

    def text(self, kind="code"):
        at = self.o
        s = self.raw()
        if s:
            new = self.edit(s, kind)
            if new != s:
                self.put(at, new)
        return s

    def result(self):
        return b"".join(self.out) + bytes(self.b[self.kept:self.end]) if self.out else None


def _actions(w):
    w.u32(400)
    for _ in range(w.u32()):
        w.u32(440)
        w.skip(4 * 7)
        w.raw(); w.text()
        w.u32()
        types = [w.u32() for _ in range(w.u32())]
        w.skip(8)
        for i in range(w.u32()):
            w.text("code" if i < len(types) and types[i] == 0 else "arg")
        w.u32()


def _trigger(w):
    w.u32(800)
    w.raw(); w.text(); w.u32(); w.raw()


def _script(w):
    w.raw(); w.u32(800); w.text()


def _timeline(w):
    w.raw(); w.u32(500)
    for _ in range(w.u32()):
        w.u32(); _actions(w)


def _object(w):
    w.raw(); w.u32(430); w.skip(4 * 7)
    for _ in range(w.u32() + 1):
        while w.u32() != 0xFFFFFFFF:
            _actions(w)


def _room(w):
    w.raw()
    ver = w.u32()
    if ver not in (541, 810, 811):
        raise Unsupported("room version %d" % ver)
    scale = {541: 0, 810: 20, 811: 28}[ver]  # GM8.2: scale, blend, angle
    w.text("arg"); w.skip(4 * 6); w.text()
    w.skip(40 * w.u32()); w.u32(); w.skip(56 * w.u32())
    for _ in range(w.u32()):
        w.skip(16); w.text(); w.skip(scale)
    w.skip((36 + min(scale, 20)) * w.u32())


def _include(w):
    w.u32(800)
    w.raw(); w.raw(); w.u32(); w.u32()
    if w.u32():
        w.text("file")
    w.u32(); w.raw(); w.skip(12)


def walk(game, edit):
    """Calls edit(string, kind) for every string that may hold a file name; kind: code, arg
    (an action's argument, maybe without quotes), file (an included file).
    Returns the new game data, or None when nothing changed."""
    exe = game.exe
    w = Walk(exe, game.data, edit, game.end)
    w.skip(4 * w.u32())       # padding
    w.skip(4 + 4 + 16)        # pro flag, game id, guid
    w.u32(700)
    count = w.u32()
    r = c._Reader(exe, w.o)
    for _ in range(count):
        c.read_extension(r)
    w.o = r.o

    def assets(ver, parse):
        w.u32(ver)
        for _ in range(w.u32()):
            at = w.o
            blob = w.raw()
            if not parse:
                continue
            blob = zlib.decompress(blob)
            a = Walk(blob, 0, edit)
            if parse is not _include and a.u32() == 0:  # deleted
                continue
            parse(a)
            if a.o != a.end:
                raise Unsupported("data layout (%s, %d left)" % (parse.__name__, a.end - a.o))
            new = a.result()
            if new is not None:
                w.put(at, zlib.compress(new, 9))

    assets(800, _trigger)
    w.u32(800)
    for _ in range(w.u32()):  # constants
        w.raw(); w.text()
    for parse in (None, None, None, None, _script, None, _timeline, _object, _room):
        assets(800, parse)
    w.skip(8)                 # last instance and tile id
    assets(800, _include)
    return w.result()
