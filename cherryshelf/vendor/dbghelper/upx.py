"""Unpacks GameMaker runners compressed with UPX (32-bit PE), so that they can be patched.

The game data follows the packed runner, at an offset that is a constant in the runner's
code. The unpacked runner is larger, so the data moves back and the constant with it.
Format: a PackHeader ("UPX!"), then the compressed image. Behind the image UPX stores the
original PE headers, a compact import list and the number of icons.
"""

import re
import struct
import zlib

NRV2E_LE32, LZMA = 8, 14
CALL_FILTER = 0x26  # x86 e8/e9 with a marker byte
PE32_FORMAT = 9
RVA_MIN = 0x1000
PE_AT = 0x100  # where GM runners have their PE header; VPatch reads the date in it at 0x108


class UpxError(Exception):
    pass


# mov [ebp-10h], data offset (GM8.1); GM8.0 keeps it in a variable at a fixed place
OFFSET_81 = re.compile(rb"\xC7\x45\xF0(....)\x33\xC0\x55\x68", re.S)
OFFSET_80 = 0x144AC0


def _u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def _u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def _put32(b, o, v):
    struct.pack_into("<I", b, o, v & 0xFFFFFFFF)


def _cstr(b, o):
    return bytes(b[o:b.index(b"\0", o)])


def _nrv2e(src, size):
    out = bytearray()
    ip = bits = left = 0
    last = 1

    def bit():
        nonlocal ip, bits, left
        if not left:
            bits = _u32(src, ip)
            ip += 4
            left = 32
        left -= 1
        return bits >> left & 1

    while len(out) <= size:
        while bit():
            out.append(src[ip])
            ip += 1
        m = 1
        while True:
            m = m * 2 + bit()
            if bit():
                break
            m = (m - 1) * 2 + bit()
        if m == 2:
            off, n = last, bit()
        else:
            m = (m - 3) * 256 + src[ip]
            ip += 1
            if m == 0xFFFFFFFF:
                return bytes(out)
            n = ~m & 1
            off = last = (m >> 1) + 1
        if n:
            n = 1 + bit()
        elif bit():
            n = 3 + bit()
        else:
            n = 1
            while True:
                n = n * 2 + bit()
                if bit():
                    break
            n += 3
        n += 1 + (off > 0x500)
        p = len(out) - off
        if p < 0:
            break
        if off >= n:
            out += out[p:p + n]
        else:
            out += (out[p:] * (n // off + 1))[:n]
    raise UpxError("bad data")


def _lzma(src, size):
    import lzma
    f = {"id": lzma.FILTER_LZMA1, "dict_size": 1 << 26,
         "pb": src[0] & 7, "lp": src[1] >> 4, "lc": src[1] & 15}
    return lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[f]).decompress(src[2:], size)


def _sections(b, pe):
    t = pe + 24 + _u16(b, pe + 20)
    return [struct.unpack_from("<4I", b, t + 40 * i + 8) for i in range(_u16(b, pe + 6))]


def is_upx(b):
    """UPX-packed 32-bit exe (b: at least the first few KB)."""
    pe = _u32(b, 0x3C) if b[:2] == b"MZ" and len(b) >= 0x40 else len(b)
    return b[pe:pe + 6] == b"PE\0\0\x4C\x01" and b.find(b"UPX0", pe, pe + 1024) >= 0


def _unfilter(img, start, size, marker):
    ic, end = start, start + size - 5
    while ic <= end:
        if img[ic] in (0xE8, 0xE9) and img[ic + 1] == marker:
            v = int.from_bytes(img[ic + 2:ic + 5], "big")
            _put32(img, ic + 1, v - (ic - start) - 1)
            ic += 5
        else:
            ic += 1


def _imports(img, b, off, pe, orig, info):
    """info: offset of (compact list, position for the names; 0 = still in place)."""
    lst, names = _u32(img, info), _u32(img, info + 4)
    dlls = off(_u32(b, pe + 24 + 96 + 8))  # the packed exe's own import table
    desc = _u32(img, orig + 24 + 96 + 8) - RVA_MIN
    p, found = lst, []
    while _u32(img, p):
        dll, iat = _cstr(b, dlls + _u32(img, p)), _u32(img, p + 4)
        p += 8
        funcs = []
        while img[p]:
            if img[p] == 1:
                s = _cstr(img, p + 1)
                funcs.append(s)
                p += 2 + len(s)
            elif img[p] == 0xFF:
                funcs.append(0x80000000 | _u16(img, p + 1))
                p += 3
            else:
                funcs.append(_u32(b, dlls + _u32(img, p + 1)))
                p += 5
        p += 1
        found.append((dll, iat, funcs))
    if names:  # dll names, then hint + function names
        at = names - RVA_MIN
        start = at
    for i, (dll, iat, funcs) in enumerate(found):
        d = desc + 20 * i
        if names:
            img[at:at + len(dll) + 1] = dll + b"\0"
            _put32(img, d + 12, at + RVA_MIN)
            at += len(dll) + 1
        else:
            q = _u32(img, d + 12) - RVA_MIN
            img[q:q + len(dll) + 1] = dll + b"\0"
        _put32(img, d + 16, iat + RVA_MIN)
        found[i] = (iat, funcs)
    for iat, funcs in found:
        for f in funcs:
            if isinstance(f, int):
                _put32(img, iat, f)
            elif names:
                at += at - start & 1
                img[at:at + 3 + len(f)] = b"\0\0" + f + b"\0"
                _put32(img, iat, at + RVA_MIN)
                at += 3 + len(f)
            else:
                q = _u32(img, iat) - RVA_MIN + 2
                img[q:q + len(f) + 1] = f + b"\0"
            iat += 4
        _put32(img, iat, 0)
    if names and at > desc + _u32(img, orig + 24 + 96 + 12) + 0x1000:
        raise UpxError("import names don't fit")


def _resources(img, b, off, pe, orig, icons):
    """The directory and some resources (icon, version, manifest) are kept unpacked."""
    rva = _u32(b, pe + 24 + 96 + 16)
    if not rva:
        return
    base = off(rva)
    leaves, extent = [], 0

    def walk(o, depth, kind):
        nonlocal extent
        n = _u16(b, base + o + 12) + _u16(b, base + o + 14)
        extent = max(extent, o + 16 + 8 * n)
        for i in range(n):
            name, to = struct.unpack_from("<2I", b, base + o + 16 + 8 * i)
            if name >> 31:
                s = name & 0x7FFFFFFF
                extent = max(extent, s + 2 + 2 * _u16(b, base + s))
            if to >> 31:
                if depth > 3:
                    raise UpxError("resources")
                walk(to & 0x7FFFFFFF, depth + 1, name if not depth else kind)
            else:
                leaves.append((to, kind))
                extent = max(extent, to + 16)

    walk(0, 0, None)
    tree = bytearray(b[base:base + extent])
    for leaf, kind in leaves:
        at, size = struct.unpack_from("<2I", tree, leaf)
        if at > rva:
            data = bytearray(b[off(at):off(at) + size])
            if kind == 14 and icons:  # UPX keeps only one icon in the visible group
                struct.pack_into("<H", data, 4, icons)
                icons = 0
            old = _u32(b, off(at) - 4)
            img[old - RVA_MIN:old - RVA_MIN + size] = data
            _put32(tree, leaf, old)
    to = _u32(img, orig + 24 + 96 + 16) - RVA_MIN
    img[to:to + extent] = tree


def _data_offset(run, start, size):
    """Places in the runner that hold the offset of the game data (start: end of the packed
    runner, size: of the whole game exe)."""
    ok = lambda at: start <= _u32(run, at) < size
    found = [m.start(1) for m in OFFSET_81.finditer(run) if ok(m.start(1))]
    if len(found) == 1:
        # a protected runner also subtracts it: sub edx, offset
        val = run[found[0]:found[0] + 4]
        return found + [m.start() + 2 for m in re.finditer(re.escape(b"\x81\xEA" + val), run)]
    if not found and len(run) > OFFSET_80 + 4 and ok(OFFSET_80):
        return [OFFSET_80]
    raise UpxError("data offset")


def is_gm82(b):
    """Runner of a GM8.2 game: that was the size of the exe without the game data."""
    h = b.find(b"UPX!", 0, 8192)
    return h >= 0 and _u32(b, h + 24) == 3560004


def unpack(b):
    """The game exe with its runner unpacked and its data moved behind it."""
    h = b.find(b"UPX!", 0, 8192)
    if h < 0 or not is_upx(b):
        raise UpxError("not UPX")
    pe = _u32(b, 0x3C)
    fmt, method = b[h + 5], b[h + 6]
    raw_sum, _, size, packed = struct.unpack_from("<4I", b, h + 8)
    filt, marker = b[h + 28], b[h + 29]
    if fmt != PE32_FORMAT or method not in (NRV2E_LE32, LZMA) or filt not in (0, CALL_FILTER):
        raise UpxError("unknown method")
    src = b[h + 32:h + 32 + packed]
    img = bytearray((_nrv2e if method == NRV2E_LE32 else _lzma)(src, size))
    if len(img) != size or zlib.adler32(img) != raw_sum:
        raise UpxError("checksum")

    secs = _sections(b, pe)

    def off(rva):
        for _, va, rsize, raw in secs:
            if va <= rva < va + rsize:
                return raw + rva - va
        raise UpxError("rva")

    orig = _u32(img, size - 4)  # original PE header
    if img[orig:orig + 4] != b"PE\0\0":
        raise UpxError("header")
    if _u32(img, orig + 24 + 96 + 44):  # relocations
        if not b[pe + 22] & 1:
            raise UpxError("relocations")
        img[orig + 22] |= 1  # UPX dropped them: the exe always loads at its base address
        img[orig + 24 + 96 + 40:orig + 24 + 96 + 48] = bytes(8)
    if _u32(img, orig + 24 + 96):
        raise UpxError("exports")
    count = _u16(img, orig + 6)
    table = 24 + _u16(img, orig + 20)
    info = orig + table + 40 * count
    if filt:
        _unfilter(img, _u32(img, orig + 44) - RVA_MIN, _u32(img, orig + 28), marker)
    header = bytes(img[orig:info])
    new = _sections(img, orig)
    _imports(img, b, off, pe, orig, info)
    _resources(img, b, off, pe, orig, _u16(img, info + 8))

    end = max(raw + rsize for _, _, rsize, raw in new)
    first = min(raw for _, _, rsize, raw in new if rsize)
    if PE_AT + len(header) > first:
        raise UpxError("header size")
    run = bytearray(end)
    dos = min(pe, PE_AT, h & ~15)
    run[:dos] = b[:dos]
    _put32(run, 0x3C, PE_AT)
    run[PE_AT:PE_AT + len(header)] = header
    run[PE_AT + 22] |= b[pe + 22] & 0x20  # large address aware, set after packing (big games need it)
    for _, va, rsize, raw in new:
        part = img[va - RVA_MIN:va - RVA_MIN + rsize]
        run[raw:raw + len(part)] = part

    start = max(raw + rsize for _, _, rsize, raw in secs)  # end of the packed runner
    for at in _data_offset(run, start, len(b)):
        _put32(run, at, _u32(run, at) + end - start)
    return bytes(run) + b[start:]
