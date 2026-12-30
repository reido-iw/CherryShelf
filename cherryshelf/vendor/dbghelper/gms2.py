"""Input and display lag fixes for GameMaker runners (GMS2 and later, 32-bit at the end).

Input lag. A frame is: wait -> step -> draw -> message pump. Runners up to at least Sep 2024
also pump messages (= receive key presses) in the loop that spins at the end of the
wait. A runner from May 2026 doesn't, so a key pressed during the wait is only seen
one frame later. The fix puts the pump call back in that loop.

The call replaces the loop's "is QueryPerformanceCounter available" test, which is
always true on Windows XP and later. It fits in place, so nothing moves and the
function's unwind data stays right.

Display lag. When the refresh rate is a multiple of the game's speed (60 fps at 60/120/
240 Hz, 50 fps at 100 Hz...) the runner paces itself with WaitForVBlank instead of
sleeping, and it waits between drawing and Present: every frame is finished, then held
for a whole frame before it is shown. The fix does the same wait right after Present, so
pacing stays the same. The calls before Present become "mov al, 1" (= waited), and the
end of the flip function calls a small stub, in the unused end of .text, that waits
under the conditions the runner itself checks.

Everything is found by pattern; code with any other shape is left alone.
"""

import re
import struct

NOT_X64, PUMPS, NEEDS_FIX, FIXED, UNKNOWN = (
    "not 64-bit", "not needed", "needs fix", "already applied", "unknown runner")

# spin loop: now = (QPC - start) * 1000000 / freq; while start <= now < end
_TIME = (rb"\x48\x8d\x4c\x24(.)\xff\x15(....)\x48\x8b\x44\x24\2\x48\x2b\x05....\x48\x69\xc0\x40\x42\x0f\x00"
         rb"\x48\x99\x48\xf7\x3d....\xeb.\xff\x15....\x48?\x69\xc0\xe8\x03\x00\x00\x48\x2b\x05...."
         rb"\x48\x3b\xc6\x7c\x05\x48\x3b\xc5\x7c(.)")
# cmp [freq], 0; mov [rsp+X], 0; je  (the register holding the 0 differs: rdi, rbx, rsi, rbp)
_TEST = rb"\x48\x39[\x3d\x1d\x35\x2d]....\x48\x89[\x7c\x5c\x74\x6c]\x24.\x74."
_DONE = rb"\xe8(....)\x48\x89[\x7c\x5c\x74\x6c]\x24.\x0f\x1f\x40\x00"  # call pump; the mov; nop
LOOP_RE = re.compile(rb"(?:" + _TEST + rb"|" + _DONE + rb")" + _TIME, re.S)
# message pump: sub rsp, N; call [GetCurrentThreadId]; cmp eax, [window thread]; jne
PUMP_RE = re.compile(rb"\x48\x83\xec.\xff\x15(....)\x3b\x05....\x0f?[\x75\x85]", re.S)

# flip function: if (present) { t = now(); present(); time = now() - waited - t; }
#                else { vsync_wait(); time = 0; }  ...; return true
FLIP_RE = re.compile(
    rb"\x84\xdb\x74.\xe8(?P<now>....)\x48\x8b\xf8\xe8....\x48\x8b\x1d....\xe8(?P<now2>....)"
    rb"\x48\x2b\xc3\x48\x2b\xc7\xeb.(?P<call>\xe8....|\x0f\x1f\x44\x00\x00)\x33\xc0\x48\x89\x05...."
    rb"\x80\x3d....\x00\x74(?:\x05|\x0d\x48\x8d\x0d....)\xe8....\x90?"
    rb"(?P<end>\xb0\x01\x48\x8b\x5c\x24\x40|\xe8....\x66\x90)\x48\x83\xc4\x30\x5f\xc3", re.S)
# the checks in front of a vsync_wait() call: two bytes that must be 0 (older runners),
# or timing mode == 1 and a byte that must be 0
GUARD_RE = re.compile(
    rb"(?:\x80\x3d(?P<a1>....)\x00\x75.|\x40\x38[\x35\x2d](?P<a2>....)\x75.|\x83\x3d(?P<m1>....)\x01\x75."
    rb"|(?P<m2>)\xff\xc8\xa9\xfd\xff\xff\xff(?:\x0f\x85....|\x75.))"
    rb"(?:\x80\x3d(?P<b1>....)\x00\x75.|\x40\x38[\x35\x2d](?P<b2>....)\x75.|\x40\x38\x3d(?P<b3>....)\x0f\x85....)"
    rb"(?:\x48\x89.\x24.|\x48\x89\xbc\x24....){1,2}\xe8(?P<now>....)\x48\x8b\xd8\Z", re.S)
# vsync_wait() of the newest runners: mode in eax, 2 = no wait
MODE_RE = re.compile(rb"\x40\x57\x48\x83\xec\x40\x8b\x05(....)\x40\x32\xff\x83\xf8\x02", re.S)
# newest: present() has the wait of mode 1 inlined and calls the one of mode 3
# if (mode is 1 or 3 && !flag) { ...; if (mode == 3) waited = wait3(); else { inlined } ... }
INLINE_RE = re.compile(
    rb"\x8b\x05(?P<mode>....)\x83\xf8\x02\x0f\x85....(?:(?!\xff\xc8\xa9).){1,500}?"
    rb"\xff\xc8\xa9\xfd\xff\xff\xff\x0f\x85....\x38\x1d(?P<flag>....)\x0f\x85...."
    rb"(?:\x48\x89.\x24.|\x4c\x89.\x24.){1,4}\xe8(?P<now>....)\x8b\x0d(?P<mode2>....)"
    rb"\x40\x32\xf6\x4c\x8b\xf0\x83\xf9\x02\x75.(?:(?!\x83\xf9\x03).){1,60}?"
    rb"(?P<skip>\x83\xf9\x03\x75\x0d)(?P<call>\xe8....)\x0f\xb6\xf0\xe9....", re.S)

CALL_RE = re.compile(rb"\xff\x15(....)", re.S)  # call [rip+disp]


def _u16(b, o):
    return struct.unpack_from("<H", b, o)[0]


def _u32(b, o):
    return struct.unpack_from("<I", b, o)[0]


def _i32(b):
    return struct.unpack("<i", b)[0]


def is_x64(head):
    """head: the first few KB of an exe."""
    if head[:2] != b"MZ" or len(head) < 0x40:
        return False
    pe = _u32(head, 0x3C)
    return head[pe:pe + 6] == b"PE\0\0\x64\x86"


def is_runner(b):
    """A GameMaker runner without the version info the normal check looks for."""
    return all(t.encode("utf-16-le") in b for t in ("YYGameMakerYY", "data.win"))


class _PE64:
    def __init__(self, b):
        self.b = b
        pe = _u32(b, 0x3C)
        opt = pe + 24
        sec = opt + _u16(b, pe + 20)
        self.sections = [struct.unpack_from("<4I", b, sec + 40 * i + 8) for i in range(_u16(b, pe + 6))]
        size, rva, raw, off = next(
            s for i, s in enumerate(self.sections) if b[sec + 40 * i:sec + 40 * i + 6] == b".text\0")
        self.text_off, self.text_end, self.delta = off, off + min(raw, size), rva - off
        self.text_raw_end = off + raw
        self.imports = {}
        p = self.off(_u32(b, opt + 112 + 8))
        while _u32(b, p + 12):
            names, iat = self.off(_u32(b, p) or _u32(b, p + 16)), _u32(b, p + 16)
            for k in range(100000):
                v = struct.unpack_from("<Q", b, names + 8 * k)[0]
                if not v:
                    break
                if not v >> 63:
                    n = self.off(v) + 2
                    self.imports[iat + 8 * k] = bytes(b[n:b.index(0, n)])
            p += 20

    def off(self, rva):
        for size, va, raw, off in self.sections:
            if va <= rva < va + raw:
                return rva - va + off
        raise ValueError("rva")

    def imported(self, at, disp):
        """Name behind a 'call [rip+disp]' whose disp field is at file offset at."""
        return self.imports.get(at + self.delta + 4 + _i32(disp))

    def find_pump(self):
        found = []
        for m in PUMP_RE.finditer(self.b, self.text_off, self.text_end):
            if self.imported(m.start(1), m.group(1)) != b"GetCurrentThreadId":
                continue
            names = {self.imported(c.start(1), c.group(1)) for c in
                     CALL_RE.finditer(self.b, m.start(), m.start() + 0x100)}
            if {b"PeekMessageW", b"DispatchMessageW"} <= names:
                found.append(m.start())
        return found[0] if len(found) == 1 else None


def fix_input_lag(b, write=True):
    """Checks the runner in bytearray b, patches it if needed. Returns the status found."""
    if not is_x64(b[:4096]):
        return NOT_X64
    try:
        pe = _PE64(b)
    except (ValueError, StopIteration, struct.error):
        return UNKNOWN
    loops = [m for m in LOOP_RE.finditer(b, pe.text_off, pe.text_end)
             if pe.imported(m.start(3), m.group(3)) == b"QueryPerformanceCounter"]
    if len(loops) != 1:
        return UNKNOWN
    m = loops[0]
    s, top = m.start(), m.end() + struct.unpack("b", m.group(4))[0]
    pump = pe.find_pump()
    if pump is None:
        return UNKNOWN
    if m.group(1) is not None:  # our call
        return FIXED if top == s and s + 5 + _i32(m.group(1)) == pump else UNKNOWN
    if top == s - 5 and b[top] == 0xE8 and s + _i32(b[top + 1:s]) == pump:
        return PUMPS
    if top != s:
        return UNKNOWN
    if write:
        b[s:s + 14] = (b"\xe8" + struct.pack("<i", pump - (s + 5))  # call pump
                       + b[s + 7:s + 12] + b"\x0f\x1f\x40\x00")     # mov [rsp+X], rdi; nop
    return NEEDS_FIX


def _calls_to(b, pe, target):
    """File offsets of every 'call target' in .text."""
    found, at = [], b.find(b"\xe8", pe.text_off, pe.text_end - 4)
    while at >= 0:
        if at + 5 + _i32(b[at + 1:at + 5]) == target:
            found.append(at)
        at = b.find(b"\xe8", at + 1, pe.text_end - 4)
    return found


def _guards(b, pe, call, now):
    """(kind, rva, rva) of the two variables checked before the vsync_wait() call at call."""
    m = GUARD_RE.search(b, call - 60, call)
    if not m or m.end("now") + _i32(m.group("now")) != now:
        return None

    def rva(name, extra):  # extra: bytes of the instruction after its disp32
        return m.end(name) + extra + _i32(m.group(name)) + pe.delta

    if m.group("m2") is not None:
        first = ("mode", None)
    elif m.group("m1"):
        first = ("mode", rva("m1", 1))
    else:
        first = ("flag", rva("a1", 1) if m.group("a1") else rva("a2", 0))
    name = next(n for n in ("b1", "b2", "b3") if m.group(n))
    return first + (rva(name, 1 if name == "b1" else 0),)


def fix_display_lag(b, write=True):
    """Checks the runner in bytearray b, patches it if needed. Returns the status found."""
    if not is_x64(b[:4096]):
        return NOT_X64
    try:
        pe = _PE64(b)
    except (ValueError, StopIteration, struct.error):
        return UNKNOWN
    flips = list(FLIP_RE.finditer(b, pe.text_off, pe.text_end))
    if len(flips) != 1:
        return UNKNOWN
    f = flips[0]
    now = f.end("now") + _i32(f.group("now"))
    if f.end("now2") + _i32(f.group("now2")) != now:
        return UNKNOWN
    end = f.start("end")
    if f.group("call")[0] != 0xE8 or b[end] == 0xE8:
        both = f.group("call")[0] != 0xE8 and b[end] == 0xE8
        to = end + 5 + _i32(b[end + 1:end + 5])
        ours = both and (to >= pe.text_end or b[to:to + 5] == b"\x48\x83\xec\x28\xe9")
        return FIXED if ours else UNKNOWN
    wait = f.end("call") + _i32(f.group("call")[1:])
    calls = [c for c in _calls_to(b, pe, wait) if c != f.start("call")]
    guards = {_guards(b, pe, c, now) for c in calls}
    inline = None
    if not calls:
        found = list(INLINE_RE.finditer(b, pe.text_off, pe.text_end))
        m = MODE_RE.match(b, wait)
        if len(found) != 1 or not m:
            return UNKNOWN
        inline = found[0]
        mode = m.end(1) + _i32(m.group(1))
        if (any(inline.end(n) + _i32(inline.group(n)) != mode for n in ("mode", "mode2"))
                or inline.end("now") + _i32(inline.group("now")) != now):
            return UNKNOWN
        guards = {("mode", mode + pe.delta, inline.end("flag") + _i32(inline.group("flag")) + pe.delta)}
    if len(calls) > 2 or len(guards) != 1 or None in guards:
        return UNKNOWN
    kind, first, second = guards.pop()
    if first is None:
        m = MODE_RE.match(b, wait)
        if not m:
            return UNKNOWN
        first = m.end(1) + _i32(m.group(1)) + pe.delta

    # (bytes, target of the rel32 to add, bytes after it, short jcc to "out")
    cmp1 = (b"\x83\x3d", first, b"\x00") if kind == "mode" else (b"\x80\x3d", first, b"\x00")
    parts = [
        (b"\x48\x83\xec\x28", None, b"", None),             # sub rsp, 28h
        cmp1 + (0x74 if kind == "mode" else 0x75,),          # cmp [mode], 0; je out (2: checked in vsync_wait)
        (b"\x80\x3d", second, b"\x00", 0x75),                # cmp byte [flag], 0; jne out
        (b"\xe8", wait + pe.delta, b"", None),               # call vsync_wait
        (b"\x48\x83\xc4\x28\xb0\x01", None, b"", None),     # out: add rsp, 28h; mov al, 1
        (b"\x48\x8b\x5c\x24\x48\xc3", None, b"", None),     # mov rbx, [rsp+48h]; ret
    ]
    if any(b[pe.text_end:pe.text_raw_end]):
        return UNKNOWN
    # the stub goes in the zero padding between the end of .text's code and its file size
    stub = (pe.text_end + 15) & ~15
    code = _stub_whole(parts, stub, pe.delta)
    if stub + len(code) <= pe.text_raw_end:
        blocks = [(stub, code)]
    else:
        blocks = _stub_pieces(b, pe, parts)
        if not blocks:
            return UNKNOWN
        stub = blocks[0][0]
    if write:
        for at, code in blocks:
            b[at:at + len(code)] = code
        for c in calls:
            b[c:c + 5] = b"\xb0\x01\x0f\x1f\x00"          # mov al, 1; nop
        if inline:
            b[inline.start("skip"):inline.end("skip")] = b"\x0f\x1f\x44\x00\x00"
            b[inline.start("call"):inline.end("call")] = b"\xb0\x01\x0f\x1f\x00"
        b[f.start("call"):f.end("call")] = b"\x0f\x1f\x44\x00\x00"
        b[end:end + 7] = b"\xe8" + struct.pack("<i", stub - (end + 5)) + b"\x66\x90"
    return NEEDS_FIX


def _stub_whole(parts, at, delta):
    code, outs, out = bytearray(), [], 0
    for i, (op, target, tail, jcc) in enumerate(parts):
        if i == len(parts) - 2:
            out = len(code)
        code += op
        if target is not None:
            code += struct.pack("<i", target - (at + delta + len(code) + 4 + len(tail))) + tail
        if jcc:
            code += bytes((jcc, 0))
            outs.append(len(code))
    for o in outs:
        code[o - 1] = out - o
    return code


def _stub_pieces(b, pe, parts):
    """No room for the stub in one piece: spread over the int3 padding between functions."""
    pads = []
    for m in re.finditer(rb"(?<=\xc3)\xcc{13,15}(?!\xcc)", memoryview(b)[pe.text_off:pe.text_end]):
        if (m.end() + pe.text_off + pe.delta) % 16 == 0:
            pads.append(m.start() + pe.text_off)
    todo = []  # (bytes, target, tail, jcc), a jcc in a piece of its own
    for op, target, tail, jcc in parts:
        todo.append((op, target, tail))
        if jcc:
            todo.append((bytes((0x0F, jcc + 0x10)), "out", b""))
    if len(pads) < len(todo):
        return None
    pads = pads[:len(todo)]
    out = pads[-2] + pe.delta
    blocks = []
    for i, (op, target, tail) in enumerate(todo):
        code = bytearray(op)
        if target is not None:
            to = out if target == "out" else target
            code += struct.pack("<i", to - (pads[i] + pe.delta + len(code) + 4 + len(tail))) + tail
        if i + 1 < len(todo):
            code += b"\xe9" + struct.pack("<i", pads[i + 1] - (pads[i] + len(code) + 5))
        blocks.append((pads[i], code))
    return blocks if all(len(c) <= 13 for _, c in blocks) else None


# --- 32-bit runners (GMS2, D3D11) ----------------------------------------------------
# Same display lag, same fix. All added code is position independent, so the relocation
# table stays right.
#
# present(): if (mode != 1 && !flag1 && !flag2) { t = now(); vsync_wait(); waited = now() - t; }
PRESENT86_RE = re.compile(
    rb"\x83\x3d(?P<mode>....)\x01\x0f\x57\xc0\x66\x0f\x13\x05(?P<waited>....)\x0f\x84...."
    rb"\x80\x3d(?P<f1>....)\x00\x75.\x80\x3d(?P<f2>....)\x00\x75.(?:\x53\x56\x57)?\xe8(?P<now>....)"
    rb"\x8b\xf0\x8b\xfa(?P<call>\xe8....|\xb0\x01\x0f\x1f\x00)\x8a\xd8\xe8(?P<now2>....)\x2b\xc6"
    rb"\xa3(?P<waited2>....)\x1b\xd7(?:\x89\x15....)?\x84\xdb", re.S)
# flip: if (present) { ...; time = now() - waited - t; goto next; }
#       vsync_wait(); time = 0; next:
FLIP86_RE = re.compile(
    rb"\x2b\xc7\x5f\x1b\xd6\x2b\xc3\x5e\x1b(?:\xd5|\x55.)\xa3(?P<time>....)\x5d?\x89\x15....\x5b"
    rb"\xeb(?P<jump>.)(?P<wait>\xe8....)\x0f\x57\xc0\x66\x0f\x13\x05(?P<time2>....)", re.S)

# the same without the pops in between
FLIP86C_RE = re.compile(
    rb"\x2b\xc7\x1b\xd6\x2b\xc3\xa3(?P<time>....)\x1b\x55.\x89\x15...."
    rb"\xeb(?P<jump>.)(?P<wait>\xe8....)\x0f\x57\xc0\x66\x0f\x13\x05(?P<time2>....)", re.S)
# the same with the time kept in edx:eax until "next"
FLIP86B_RE = re.compile(
    rb"\x2b\xc6\x1b\xd7\x2b\xc3\x5f\x1b\x55(?P<hi>.)\x5e\x5b\xeb(?P<jump>.)(?P<wait>\xe8....)"
    rb"\x0f\x57\xc0\x66\x0f\x13\x45.\x8b\x55(?P<hi2>.)\x8b\x45.(?P<next>\xa3....\x89\x15....)", re.S)


def _is_x86(head):
    pe = _u32(head, 0x3C) if head[:2] == b"MZ" and len(head) >= 0x40 else len(head)
    return head[pe:pe + 6] == b"PE\0\0\x4C\x01"


def fix_display_lag86(b, write=True):
    """fix_display_lag() for 32-bit runners. PUMPS ("not needed"): no such wait in it."""
    if not _is_x86(b[:4096]):
        return PUMPS
    pe = _u32(b, 0x3C)
    base = _u32(b, pe + 52)
    s = pe + 24 + _u16(b, pe + 20)
    if b[s:s + 6] != b".text\0":
        return PUMPS
    vsize, rva, rsize, raw = struct.unpack_from("<4I", b, s + 8)
    end, raw_end = raw + min(vsize, rsize), raw + rsize
    if raw_end > len(b):
        return UNKNOWN
    presents = list(PRESENT86_RE.finditer(b, raw, end))
    if not presents:
        return PUMPS
    flips = list(FLIP86_RE.finditer(b, raw, end)) + list(FLIP86C_RE.finditer(b, raw, end))
    late = not flips
    if late:
        flips = list(FLIP86B_RE.finditer(b, raw, end))
    # some have a second copy of the code in present()
    names = ("mode", "f1", "f2", "waited", "waited2")
    if len(presents) > 2 or len({p.group(*names) for p in presents}) != 1 or len(flips) != 1:
        return UNKNOWN
    p, f = presents[0], flips[0]

    def target(m, name):  # of a call; name: its disp32
        return m.end(name) + _i32(m.group(name))

    if (p.group("waited") != p.group("waited2")
            or (f.group("hi") != f.group("hi2") if late else f.group("time") != f.group("time2"))
            or len({target(q, n) for q in presents for n in ("now", "now2")}) != 1):
        return UNKNOWN
    wait = f.end("wait") + _i32(f.group("wait")[1:])
    back = f.start("next") if late else f.end("time2")  # "next"
    jump = f.end("jump")
    cave = jump + f.group("jump")[0]
    if p.group("call")[0] != 0xE8:
        return FIXED if cave != back and b[cave] == 0xE8 else UNKNOWN
    if cave != back or any(q.group("call")[0] != 0xE8 or q.end("call") + _i32(q.group("call")[1:]) != wait
                           for q in presents):
        return UNKNOWN
    if _calls_count(b, raw, end, wait) != 1 + len(presents):
        return UNKNOWN
    # 7 bytes of padding after the function, in reach of the short jump
    cave = b.find(b"\xc3" + b"\xcc" * 7, back, jump + 127) + 1
    stub = (end + 15) & ~15
    if not cave or cave > jump + 127:
        return UNKNOWN

    if stub + 80 > raw_end:
        blocks = _stub86_pieces(b, raw, end, base + rva - raw, cave, late, wait,
                                [_u32(p.group(n), 0) for n in ("mode", "f1", "f2")])
        if not blocks:
            return UNKNOWN
        if write:
            for at, code in blocks:
                b[at:at + len(code)] = code
            _hook86(b, presents, cave, jump, back, blocks[0][0])
        return NEEDS_FIX

    code = bytearray(b"\x50\x52" if late else b"")  # push eax; push edx
    code += b"\xe8\0\0\0\0\x59"  # call next; next: pop ecx
    here = base + rva + stub - raw + len(code) - 1
    out = []
    for op, name, value, jcc in ((b"\x83\xb9", "mode", 1, 0x74), (b"\x80\xb9", "f1", 0, 0x75),
                                 (b"\x80\xb9", "f2", 0, 0x75)):
        # cmp [ecx + (variable - next)], value; jcc out
        code += op + struct.pack("<I", (_u32(p.group(name), 0) - here) & 0xFFFFFFFF) + bytes((value, jcc, 0))
        out.append(len(code))
    code += b"\xe8" + struct.pack("<i", wait - (stub + len(code) + 5))
    for o in out:
        code[o - 1] = len(code) - o
    code += b"\x5a\x58\xc3" if late else b"\xc3"
    if stub + len(code) > raw_end or any(b[end:raw_end]):
        return UNKNOWN
    if write:
        b[stub:stub + len(code)] = code
        _hook86(b, presents, cave, jump, back, stub)
        if stub + len(code) > raw + vsize:  # the loader maps whole pages, keep the size honest
            struct.pack_into("<I", b, s + 8, stub + len(code) - raw)
    return NEEDS_FIX


def _hook86(b, presents, cave, jump, back, stub):
    """Move the wait: present() skips it, the flip goes through the stub."""
    for q in presents:
        b[q.start("call"):q.end("call")] = b"\xb0\x01\x0f\x1f\x00"  # mov al, 1; nop
    b[cave:cave + 7] = (b"\xe8" + struct.pack("<i", stub - (cave + 5))
                        + b"\xeb" + struct.pack("<b", back - (cave + 7)))
    b[jump - 1] = cave - jump


def _stub86_pieces(b, raw, end, delta, cave, late, wait, variables):
    """No room for the stub at the end of .text: spread over the int3 padding between
    functions, each piece jumping to the next one."""
    pads = []
    for m in re.finditer(rb"(?<=\xc3)\xcc{13,15}(?!\xcc)", memoryview(b)[raw:end]):
        at = m.start() + raw
        if (m.end() + raw + delta) % 16 == 0 and at != cave:
            pads.append(at)
            if len(pads) == 8:
                break
    if len(pads) < 8:
        return None
    first = (b"\x50\x52" if late else b"") + b"\xe8\0\0\0\0\x59"  # [push eax; push edx]; call next; next: pop ecx
    here = pads[0] + delta + len(first) - 1
    codes = [first]
    for op, at, value, jcc in ((b"\x83\xb9", variables[0], 1, 0x84), (b"\x80\xb9", variables[1], 0, 0x85),
                               (b"\x80\xb9", variables[2], 0, 0x85)):
        codes.append(op + struct.pack("<I", (at - here) & 0xFFFFFFFF) + bytes((value,)))
        codes.append(bytes((0x0F, jcc)) + struct.pack("<i", pads[7] + 5 - (pads[len(codes)] + 6)))
    codes.append(b"\xe8" + struct.pack("<i", wait - (pads[7] + 5)) + (b"\x5a\x58\xc3" if late else b"\xc3"))
    for i in range(7):
        codes[i] += b"\xe9" + struct.pack("<i", pads[i + 1] - (pads[i] + len(codes[i]) + 5))
    return list(zip(pads, codes)) if all(len(c) <= 13 for c in codes) else None


def _calls_count(b, start, end, target):
    n, at = 0, b.find(b"\xe8", start, end - 4)
    while at >= 0:
        n += at + 5 + _i32(b[at + 1:at + 5]) == target
        at = b.find(b"\xe8", at + 1, end - 4)
    return n
