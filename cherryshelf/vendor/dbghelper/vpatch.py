"""VPatch (renex) for GameMaker 8.0 / 8.1 games, ported from Node.js to Python.

Inserts renex's "stutterfix" extension (bin/stutterfix) into the game's data.
Its first function is __gm82vpatch_time_now, not __gm82vpatch_finddevice as in the original: some games
(i wanna 24 spikes) call a dll function they never defined, number 0, and crashed in finddevice.
Same steps and output as bin/data/indexdjs (the fixed Node.js version):
  - undo the GM8.1 / antidec encryption layers and the GM8.0 swap cipher
  - set the pro flag, append the extension (moving its function ids past the
    game's own extension ids if they collide), encrypt again
  - GM8.1 runners: skip the data integrity check (found by pattern)
"""

import re
import struct
import sys
import threading
import zlib
from array import array

import ctypes
import os


def _load_native():
    """bin/gm8crypt.dll (native/gm8crypt.c): the byte loops ~50x faster. Optional."""
    base = os.path.dirname(os.path.abspath(__file__))
    try:
        lib = ctypes.CDLL(os.path.join(base, "bin", "gm8crypt.dll"))
    except OSError:
        return None
    P, I64 = ctypes.c_void_p, ctypes.c_int64
    lib.gm80_swaps.argtypes = [P, I64, ctypes.c_char_p, ctypes.c_int]
    lib.gm80_subst.argtypes = [P, I64, ctypes.c_char_p, ctypes.c_uint8]
    lib.gm81_mask.argtypes = [P, I64, ctypes.c_uint32, ctypes.c_uint32, P, I64]
    U32 = ctypes.c_uint32
    lib.antidec.argtypes = [P, I64, U32, U32, U32, ctypes.c_int]
    for f in (lib.gm80_swaps, lib.gm80_subst, lib.gm81_mask, lib.antidec):
        f.restype = None
    return lib


_native = None if os.environ.get("VPATCH_PURE") else _load_native()

VPATCH_NAME = b"Game Maker 8.2 Vpatch"
EXT_VERSION = 700
ARG_MAX = 17
M32 = 0xFFFFFFFF


class VPatchError(Exception):
    pass


class AlreadyPatched(VPatchError):
    pass


def u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def put32(b, o, v):
    struct.pack_into("<I", b, o, v & M32)


def swap32(v):
    return int.from_bytes(v.to_bytes(4, "little"), "big")


# --- antidec (GM8.0 / GM8.1 protector) -------------------------------------
def _antidec(exe, sig_off, sig, mask_at, load_at, header_at, xor_at, add_at, sub_at):
    if exe[sig_off:sig_off + len(sig)] != sig:
        return None
    m = exe[mask_at] * 0x01010101
    return {
        "load": u32(exe, load_at) ^ m,
        "header": u32(exe, header_at),
        "xor": u32(exe, xor_at) ^ m,
        "add": u32(exe, add_at) ^ m,
        "sub": u32(exe, sub_at) ^ m,
    }


def antidec_check80(exe):
    if len(exe) < 0x144AC4:
        return None
    return _antidec(exe, 0x32337, b"\xE2\xF7\xC7\x05\x2E\x2F\x43\x00", 0x32337 - 1,
                    0x322A9, 0x144AC0, 0x322D3, 0x322D8, 0x322E4)


def antidec_check81(exe):
    if len(exe) < 0x1F0C53:
        return None
    b = exe[0x462CC:0x462CC + 7]
    if b != bytes([0x80, 0x34, 0x08, b[3], 0xE2, 0xFA, 0xE9]):
        return None
    return _antidec(exe, 0x462CC, bytes(b), 0x462CF,
                    0x46255, 0x1F0C53, 0x46283, 0x46274, 0x46293)


def _antidec_run(exe, s, encrypt):
    """The dwords from the end of the file down to the data start, last one first."""
    start = s["load"] + s["header"]
    n = len(exe)
    first = n - 4
    last = first - 4 * ((first - (start - 4)) // 4)  # lowest offset the loop reaches
    count = (first - last) // 4 + 1
    if count <= 0:
        return
    if _native:
        buf = (ctypes.c_char * len(exe)).from_buffer(exe)
        try:
            _native.antidec(ctypes.byref(buf, last), count, s["xor"], s["add"], s["sub"], encrypt)
        finally:
            del buf
        return
    fmt = "<%dI" % count
    vals = list(struct.unpack_from(fmt, exe, last))
    xor, add, sub = s["xor"], s["add"], s["sub"]
    for k in range(count - 1, -1, -1):
        v = vals[k]
        vals[k] = ((swap32(v) - add) & M32) ^ xor if encrypt else swap32(((v ^ xor) + add) & M32)
        xor = (xor - sub) & M32
        add = (swap32(add) + 1) & M32
    struct.pack_into(fmt, exe, last, *vals)


def antidec_decrypt(exe, s):
    _antidec_run(exe, s, False)
    return s["load"] + s["header"]


def antidec_encrypt(exe, s):
    while len(exe) % 4:
        exe.append(0)
    _antidec_run(exe, s, True)


# --- GM8.1 xor layer -----------------------------------------------------------
def seek_value(exe, pos, value):
    """GM81.seekValue: first p >= pos where the two dwords at p interleave to value.
    Returns (xor, p + 8) or None."""
    v = value.to_bytes(4, "little")
    # value byte 1 and 3 come from the first dword, byte 0 and 2 from the second
    pat = re.compile(b"." + re.escape(v[1:2]) + b"." + re.escape(v[3:4]) + re.escape(v[0:1])
                     + b"." + re.escape(v[2:3]), re.S)
    m = pat.search(exe, pos, len(exe) - 1)  # the original stops at p + 8 >= length
    if not m:
        return None
    p = m.start()
    d1, d2 = u32(exe, p), u32(exe, p + 4)
    return ((d1 & 0x00FF00FF) | (d2 & 0xFF00FF00)), p + 8


def _keystream(seed1, seed2, it, n):
    """MaskGenerator: n dwords as little-endian bytes."""
    ks = array("I", bytes(4 * n))
    if it is None:
        for k in range(n):
            seed1 = (seed1 & 0xFFFF) * 0x9069 + (seed1 >> 16)
            seed2 = (seed2 & 0xFFFF) * 0x4650 + (seed2 >> 16)
            ks[k] = ((seed1 & 0xFFFF) << 16) | (seed2 & 0xFFFF)
    else:
        i, m = 0, len(it)
        for k in range(n):
            n1 = it[i]
            i = (i + 1) % m
            n2 = it[i]
            i = (i + 1) % m
            seed1 = (seed1 & 0xFFFF) * n1 + (seed1 >> 16)
            seed2 = (seed2 & 0xFFFF) * n2 + (seed2 >> 16)
            ks[k] = ((seed1 & 0xFFFF) << 16) | (seed2 & 0xFFFF)
    if sys.byteorder != "little":
        ks.byteswap()
    return ks.tobytes()


_ks_cache = threading.local()


def _xor_bytes(a, b):
    n = len(a)
    return (int.from_bytes(a, "little") ^ int.from_bytes(b[:n], "little")).to_bytes(n, "little")


def gm81_xor(exe, pos, sudalv=False):
    """GM81.decrypt (xor, so it also encrypts). pos: right after the seeked value."""
    magic_point = pos - 12
    key = ("_MJD%d#RWK" % u32(exe, pos)).encode("utf-16-le")
    seed1 = u32(exe, pos + 4)
    seed2 = zlib.crc32(key) ^ M32  # no final xor in the original
    start = pos + 8 + (seed2 & 0xFF) + 10
    it = None
    if sudalv:
        md = exe[:magic_point + 4]
        chunks = [(md[i], md[i + 1]) for i in range(len(md) - 2, -1, -2)]
        count = None
        for i in range(1, len(chunks)):
            if chunks[i] == (0, 0) and chunks[i - 1] == (0, 0):
                count = i - 1
                break
        if count is None:
            raise VPatchError("Unable to find the maskCount")
        it = [chunks[i][0] | (chunks[i][1] << 8) for i in range(1, count + 2)]
    n = (len(exe) - start) // 4
    if n <= 0:
        return pos + 8
    if _native:
        _mask_native(exe, start, n, seed1, seed2, it)
        return pos + 8
    # decrypt and encrypt use the same stream: keep it for the second call
    key = (seed1, seed2, tuple(it) if it else None)
    cached = getattr(_ks_cache, "v", None)
    if cached and cached[0] == key and len(cached[1]) >= 4 * n:
        ks = cached[1]
    else:
        ks = _keystream(seed1, seed2, it, n)
        _ks_cache.v = (key, ks)
    exe[start:start + 4 * n] = _xor_bytes(bytes(exe[start:start + 4 * n]), ks)
    return pos + 8


def _mask_native(exe, start, n, seed1, seed2, it):
    buf = (ctypes.c_char * len(exe)).from_buffer(exe)
    try:
        arr = (ctypes.c_uint32 * len(it))(*it) if it else None
        _native.gm81_mask(ctypes.byref(buf, start), n, seed1 & M32, seed2 & M32,
                          arr, len(it) if it else 0)
    finally:
        del buf


def gm81_check(exe):
    """GM81.check: decrypts and returns the read position, or None."""
    if len(exe) < 0x226D8A:
        return None
    if exe[0x226CF3:0x226CFB] != b"\xE8\x80\xF2\xDD\xFF\xC7\x45\xF0":
        return None
    header = u32(exe, 0x226CFB)
    o = 0x226CFB + 4 + 125
    magic = None
    if exe[o:o + 3] == b"\x81\x7D\xEC" and exe[o + 7] == 0x74:
        magic = u32(exe, o + 3)
    sudalv = exe[0x10BB83:0x10BB8B] == b"\x8B\x02\xC1\xE0\x10\x8B\x11\x81"
    pos = header
    if magic is not None:
        r = seek_value(exe, pos, magic)
        if r is None:
            return None
        pos = r[1]
    else:
        pos += 8
    return gm81_xor(exe, pos, sudalv) + 20


def gm81_check_lazy(exe):
    r = seek_value(exe, 3800004, 0xF7140067)
    if r is None:
        return None
    return gm81_xor(exe, r[1]) + 20


# --- GM8.0 swap cipher ---------------------------------------------------------
def gm80_check(exe):
    if len(exe) < 0x144AC4:
        return None
    if exe[0xA49BE:0xA49C6] != b"\x8B\x45\xF4\xE8\x2A\xBD\xFD\xFF":
        return None
    t = exe[0xA49C6]
    if t == 0x3D:
        magic = u32(exe, 0xA49C7) if exe[0xA49CB:0xA49D1] == b"\x0F\x85\x18\x01\x00\x00" else None
    elif t == 0x90:
        magic = None
    else:
        return None
    hver = None
    if exe[0xA49E2:0xA49E9] == b"\x8B\xC6\xE8\x07\xBD\xFD\xFF":
        t = exe[0xA49E9]
        if t == 0x3D:
            hver = u32(exe, 0xA49EA) if exe[0xA49EE:0xA49F4] == b"\x0F\x85\xF5\x00\x00\x00" else None
        elif t != 0x90:
            return None
    pos = u32(exe, 0x144AC0)
    if magic is None:
        pos += 4
    else:
        while True:
            if pos + 4 > len(exe):
                return None
            v = u32(exe, pos)
            pos += 4
            if v == magic:
                break
            pos += 10000 - 4
    if hver is None:
        pos += 4
    else:
        if u32(exe, pos) != hver:
            return None
        pos += 4
    return pos + 8


def _gm80_tables(exe, pos):
    g1 = u32(exe, pos) * 4
    g2 = u32(exe, pos + 4) * 4
    t = pos + 8 + g1
    swap = bytes(exe[t:t + 256])
    p = t + 256 + g2
    return swap, p + 4  # position of the data (right after its length)


def gm80_decrypt(exe, pos):
    swap, p = _gm80_tables(exe, pos)
    rev = bytearray(256)
    for i, s in enumerate(swap):
        rev[s] = i
    n = u32(exe, p - 4)
    # byte k = rev[enc k] - enc k-1 - k: every byte uses the still encrypted byte
    # before it (the original runs backwards), so it is done for all bytes at once
    # the byte before the first one counts as 0 in the runner (the original VPatch
    # used the length's top byte: games with 16 MB+ of data broke after patching)
    enc = b"\0" + bytes(exe[p:p + n])
    neg = bytes((-i) & 0xFF for i in range(256))
    ramp = (neg * (n // 256 + 1))[:n]
    exe[p:p + n] = _add_bytes(enc[1:].translate(rev), enc[:n].translate(neg), ramp)
    _swaps(exe, p, n, swap, reverse=True)
    return p


def _add_bytes(*parts):
    """Byte-wise sum mod 256 (each byte in its own 16-bit lane, so no carries)."""
    n = len(parts[0])
    total = 0
    for x in parts:
        lanes = bytearray(2 * n)
        lanes[0::2] = x
        total += int.from_bytes(lanes, "little")
    return total.to_bytes(2 * n, "little")[0::2]


def _swaps(b, p, n, swap, reverse):
    """Swap byte i with byte i - swap[(i - p) & 255] (not below p), for every i."""
    if _native:
        buf = (ctypes.c_char * len(b)).from_buffer(b)
        try:
            _native.gm80_swaps(ctypes.byref(buf, p), n, swap, 1 if reverse else 0)
        finally:
            del buf
        return
    sw = swap
    order = range(n - 1, -1, -1) if reverse else range(n)
    for k in order:
        i = p + k
        j = i - sw[k & 0xFF]
        if j < p:
            j = p
        b[i], b[j] = b[j], b[i]


def gm80_encrypt(exe, pos):
    swap, p = _gm80_tables(exe, pos)
    n = len(exe) - p
    put32(exe, p - 4, n)
    _swaps(exe, p, n, swap, reverse=False)
    if _native:
        buf = (ctypes.c_char * len(exe)).from_buffer(exe)
        try:
            _native.gm80_subst(ctypes.byref(buf, p), n, swap, 0)
        finally:
            del buf
        return p
    sw = swap
    prev = 0  # see gm80_decrypt
    out = bytearray(n)
    for k, x in enumerate(exe[p:p + n]):
        prev = sw[(x + k + prev) & 0xFF]
        out[k] = prev
    exe[p:p + n] = out
    return p


# --- extensions ----------------------------------------------------------------
class _Reader:
    def __init__(self, b, o):
        self.b, self.o = b, o

    def u32(self):
        v = u32(self.b, self.o)
        self.o += 4
        return v

    def blob(self):
        n = self.u32()
        v = bytes(self.b[self.o:self.o + n])
        self.o += n
        return v


def read_extension(r):
    """Extension.read: (name, [function ids]); r ends after the extension."""
    if r.u32() != EXT_VERSION:
        raise VPatchError("Extension version is incorrect")
    name = r.blob()
    r.blob()
    ids = []
    for _ in range(r.u32()):
        if r.u32() != EXT_VERSION:
            raise VPatchError("Extension file version is incorrect")
        r.blob(); r.u32(); r.blob(); r.blob()
        for _ in range(r.u32()):
            if r.u32() != EXT_VERSION:
                raise VPatchError("Extension file function version is incorrect")
            r.blob(); r.blob(); r.u32()
            ids.append(r.u32())
            r.u32()
            r.o += 4 * ARG_MAX
            r.u32()
        for _ in range(r.u32()):
            if r.u32() != EXT_VERSION:
                raise VPatchError("Extension file constant version is incorrect")
            r.blob(); r.blob()
    n = r.u32() - 4
    r.u32()
    r.o += n
    return name, ids


def renumber_ids(ext, used):
    """Move the extension's function ids past the game's ones if any collide."""
    r = _Reader(ext, 0)
    r.u32(); r.blob(); r.blob()
    pos = []
    for _ in range(r.u32()):
        r.u32(); r.blob(); r.u32(); r.blob(); r.blob()
        for _ in range(r.u32()):
            r.u32(); r.blob(); r.blob(); r.u32()
            pos.append(r.o)
            r.u32(); r.u32()
            r.o += 4 * ARG_MAX
            r.u32()
        for _ in range(r.u32()):
            r.u32(); r.blob(); r.blob()
    ids = [u32(ext, p) for p in pos]
    if not any(i in used for i in ids):
        return ext, None
    base = max(used) + 1
    low = min(ids)
    out = bytearray(ext)
    for p, i in zip(pos, ids):
        put32(out, p, i - low + base)
    return bytes(out), (low, base)


# --- integrity check -------------------------------------------------------------
INTEGRITY_RE = re.compile(rb"\x8B\x4D\xE8\x8B\x45\xFC\xE8....\x3B\x45\xF8\x74\x05\xE8", re.S)


def skip_integrity_check(exe):
    m = INTEGRITY_RE.search(exe, 0, min(len(exe) - 17, 0x400000) + 16)
    p = m.start() + 14 if m else 0x10BD49
    if p < len(exe) and exe[p] == 0x74:
        exe[p] = 0xEB


# --- main ----------------------------------------------------------------------------
def vpatch(data, stutterfix):
    """Returns (patched bytes, note). Raises AlreadyPatched / VPatchError."""
    exe = bytearray(data)
    if exe[:2] != b"MZ":
        raise VPatchError("Invalid exe header")
    pe = u32(exe, 0x3C)
    if exe[pe:pe + 6] != b"PE\0\0\x4C\x01":
        raise VPatchError("Invalid PE header")
    nsec = struct.unpack_from("<H", exe, pe + 6)[0]
    opt = struct.unpack_from("<H", exe, pe + 20)[0]
    for i in range(nsec):
        if exe[pe + 24 + opt + 40 * i:pe + 24 + opt + 40 * i + 4] in (b"UPX0", b"UPX1"):
            raise VPatchError("UPX packed")

    # GameData.decrypt
    gm81 = False
    anti = antidec_check80(exe)
    if anti is None:
        anti = antidec_check81(exe)
        gm81 = True
    if anti is None:
        gm81 = False
        pos = gm80_check(exe)
        if pos is None:
            gm81 = True
            pos = gm81_check(exe)
            if pos is None:
                pos = gm81_check_lazy(exe)
                if pos is None:
                    raise VPatchError("Unknown format")
    else:
        pos = antidec_decrypt(exe, anti)
        if gm81:
            r = seek_value(exe, pos, 0xF7140067)
            if r is None:
                raise VPatchError("Unknown format")
            xor_at = r[1]
            pos = gm81_xor(exe, xor_at) + 4
        pos += 16

    # settings, DirectX dll
    pos += 4 + u32(exe, pos)
    pos += 4 + u32(exe, pos)
    pos += 4 + u32(exe, pos)
    gm80_start = pos
    pos = gm80_decrypt(exe, pos)
    pos += 4 + 4 * u32(exe, pos)
    put32(exe, pos, 1)  # pro flag
    pos += 4 + 4 + 16  # pro flag, game id, guid

    if u32(exe, pos) != EXT_VERSION:
        raise VPatchError("Extensions header")
    count_pos = pos + 4
    count = u32(exe, count_pos)
    r = _Reader(exe, count_pos + 4)
    used = set()
    for _ in range(count):
        name, ids = read_extension(r)
        if name == VPATCH_NAME:
            raise AlreadyPatched("This game is already vpatched")
        used.update(ids)
    ext, moved = renumber_ids(stutterfix, used)
    exe[r.o:r.o] = ext
    put32(exe, count_pos, count + 1)
    if u32(exe, r.o + len(ext)) != 800:
        raise VPatchError("Triggers header")

    # encrypt
    gm80_encrypt(exe, gm80_start)
    if anti is None:
        if gm81:
            if gm81_check(exe) is None:
                gm81_check_lazy(exe)
            skip_integrity_check(exe)
    else:
        if gm81:
            gm81_xor(exe, xor_at)  # not searched for again: it lies before the encrypted data
        antidec_encrypt(exe, anti)
    _ks_cache.v = None
    return bytes(exe), moved
