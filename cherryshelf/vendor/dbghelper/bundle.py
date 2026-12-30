"""Games packed with "exebundler" (a small Rust launcher with the game's files appended).

The launcher unpacks them to %LOCALAPPDATA%\\<exe name>\\ and starts the game there each
time, so the exe inside has to be patched. Layout after the launcher's last section:
  name of the exe to start, then per file: name, u32 size, data; last u32: size of all that
(names: length + UTF-8)
"""

import struct


def _name(b, o):
    n = shift = 0
    while True:
        c = b[o]
        o += 1
        n |= (c & 0x7F) << shift
        shift += 7
        if c < 0x80:
            return bytes(b[o:o + n]).decode("utf-8"), o + n


def overlay_start(b):
    """End of the last PE section (b: at least the headers), or None."""
    try:
        pe = struct.unpack_from("<I", b, 0x3C)[0]
        if b[:2] != b"MZ" or b[pe:pe + 4] != b"PE\0\0":
            return None
        count = struct.unpack_from("<H", b, pe + 6)[0]
        table = pe + 24 + struct.unpack_from("<H", b, pe + 20)[0]
        return max(sum(struct.unpack_from("<2I", b, table + 40 * i + 16)) for i in range(count))
    except (struct.error, ValueError):
        return None


def is_bundle(head, tail, size):
    """Quick check: the file ends with the size of what follows the launcher."""
    start = overlay_start(head)
    return bool(start and size - start > 8
                and struct.unpack("<I", tail[-4:])[0] == size - start - 4)


def files(b):
    """(main exe name, [(name, offset of the u32 size, data offset, size)]), or None if the
    layout doesn't match to the byte."""
    try:
        o, end = overlay_start(b), len(b) - 4
        main, o = _name(b, o)
        out = []
        while o < end:
            name, at = _name(b, o)
            size = struct.unpack_from("<I", b, at)[0]
            out.append((name, at, at + 4, size))
            o = at + 4 + size
    except (struct.error, IndexError, TypeError, UnicodeDecodeError):
        return None
    return (main, out) if o == end and any(f[0] == main for f in out) else None


def _packed_name(name):
    raw = name.encode("utf-8")
    n, out = len(raw), bytearray()
    while n > 0x7F:
        out.append(n & 0x7F | 0x80)
        n >>= 7
    return bytes(out) + bytes((n,)) + raw


def replace(b, entries, new, added=()):
    """The bundle with the data of some entries replaced (new: {entry index: bytes}) and
    files added at the end (added: [(name, bytes)])."""
    out, pos = [], 0
    for i, (_, at, data, size) in enumerate(entries):
        if i in new:
            out += [b[pos:at], struct.pack("<I", len(new[i])), new[i]]
            pos = data + size
    out.append(b[pos:-4])
    for name, data in added:
        out += [_packed_name(name), struct.pack("<I", len(data)), data]
    total = sum(map(len, out)) - overlay_start(b)
    return b"".join(out) + struct.pack("<I", total)
