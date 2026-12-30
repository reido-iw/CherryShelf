"""Songs (and other files) a GM8 game can't open on this PC because of their names.

GM8 games keep file names as bytes in their author's code page; on a PC with another one
"曲.ogg" is looked for under garbled characters. Each such file gets a second, ASCII name
(m01.ogg; a hard link, or a copy where links don't work) and the exe is pointed at it.
The original files stay, so putting the .bak back is enough to undo it.
"""
import codecs
import ctypes
import os
import re
import shutil

from . import gm8

MEDIA = {".ogg", ".mp3", ".wav", ".wma", ".mid", ".midi", ".flac", ".aac", ".m4a", ".mod", ".xm", ".it", ".s3m",
         ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".cur", ".tga",
         ".avi", ".wmv", ".mp4", ".mpg", ".mpeg", ".webm", ".swf",
         ".dat", ".bin", ".gmk", ".gmspr", ".gmbck", ".ttf", ".otf", ".fx", ".dll"}
TEXT = {".txt", ".ini", ".csv"}  # changed when the game loads them, but no reason to open the exe
# gbk, cp932, cp949, big5, utf-8 first; then what else a zip or an old Windows may have made of them
CODEPAGES = [936, 932, 949, 950, 65001, 1252, 1250, 1251, 437, 850, 866, 874]
# comments are matched so that quotes in them are not taken for strings
TOKEN = re.compile(rb"//[^\r\n]*|/\*.*?(?:\*/|\Z)|\"[^\"]*\"|'[^']*'", re.S)


class Problem(Exception):
    pass


def decode(cp, b):
    """As Windows itself does it: bytes the code page lacks become some other character, and
    unpacked files carry the same ones in their names."""
    out = ctypes.create_unicode_buffer(len(b) + 1)
    n = ctypes.windll.kernel32.MultiByteToWideChar(cp, 0, b, len(b), out, len(b))
    return out[:n] if n > 0 else None


def split(name):
    return re.split(r"[\\/]", name)


def ext(name):
    return os.path.splitext(name)[1].lower()


def read(path):
    with open(path, "rb") as f:
        return f.read()


# --- the exe --------------------------------------------------------------------------------
def code_names(s, kind, found):
    """Calls found(bytes) -> bytes for the content of every string in a piece of code."""
    def one(m):
        t = m[0]
        if t[:1] not in b"\"'" or t.isascii():
            return t
        q, x = t[:1], t[1:-1]
        new = found(x)
        if new == x and (b"'" in x or b'"' in x):  # code in a string: execute_string("...('a.ogg')")
            new = TOKEN.sub(one, x)
        return q + new + q
    if s.isascii():
        return s
    new = TOKEN.sub(one, s)
    if new == s and kind == "arg":  # an action's argument without quotes
        new = found(s)
    return new


def edit_names(game, found):
    return gm8.walk(game, lambda s, kind: s if kind == "file" else code_names(s, kind, found))


def exe_strings(game):
    seen = {}

    def found(x):
        seen.setdefault(x)
        return x
    edit_names(game, found)
    return [x for x in seen if not x.isascii() and len(x) < 1000 and b"\n" not in x]


# --- the folder ---------------------------------------------------------------------------
class Folder:
    """Files and folders below the exe's folder; the non-ASCII ones by lower-case name."""

    def __init__(self, root):
        self.root, self.entries, self.taken, exes = root, {}, set(), []
        self.worth = False  # any name that could need fixing?
        for d, dirs, files in os.walk(root):
            rel = os.path.relpath(d, root)
            for i, name in enumerate(dirs + files):
                path = name if rel == "." else os.path.join(rel, name)
                self.taken.add(name.lower())
                if i >= len(dirs) and ext(name) == ".exe":
                    exes.append(path)
                elif not name.isascii():
                    self.entries.setdefault(name.lower(), []).append(path)
                    self.worth = self.worth or i < len(dirs) or ext(name) in MEDIA
        self.own = {os.path.dirname(e).lower() for e in exes} - {""}  # other games below this one

    def find(self, name):
        found = self.entries.get(name.lower(), [])
        mine = [p for p in found if not any(p.lower().startswith(o + os.sep) for o in self.own)]
        return mine or found

    def match(self, text):
        r"""Relative paths of the non-ASCII parts of a name, e.g. Data\\Music\\曲.ogg, or None.
        Only a name with a file extension or a \ counts: a title may equal a file's name."""
        parts = split(text)
        if ext(parts[-1]) not in MEDIA | TEXT and len(parts) < 2:
            return None
        hits = []
        for i, p in enumerate(parts):
            if p.isascii():
                continue
            fits = self.find(p)
            # the folders written in front of it must fit too
            before = [x.lower() for x in parts[:i] if x not in ("", ".", "..") and ":" not in x]
            if before:
                fits = [q for q in fits if [y.lower() for y in split(q)[:-1]][-len(before):] == before]
            if not fits:
                return None
            hits += fits
        return hits or None

    def same(self, a, b):
        """Is b (a relative path, like a) already a second name or a copy of a?"""
        a, b = os.path.join(self.root, a), os.path.join(self.root, b)
        if os.path.isdir(a):
            return os.path.isdir(b) and all(
                self.same(os.path.join(a, x), os.path.join(b, x)) for x in os.listdir(a))
        return os.path.isfile(b) and (os.path.samefile(a, b) or (
            os.path.getsize(a) == os.path.getsize(b) and read(a) == read(b)))


def find_names(game, folder):
    """{bytes in the exe: (text, [relative paths])} of the names to change."""
    strings = exe_strings(game)
    acp = ctypes.windll.kernel32.GetACP()
    tries = {}
    for cp in dict.fromkeys(CODEPAGES + [acp]) if strings else ():
        hits = tries[cp] = {}
        for x in strings:
            t = decode(cp, x)
            where = folder.match(t) if t else None
            if where:
                hits[x] = (t, where)
    top = max(map(len, tries.values()), default=0)
    if not top or len(tries[acp]) == top:  # the game itself finds them on this PC
        return {}
    best = [h for h in tries.values() if len(h) == top]
    if any({x: sorted(p) for x, (_, p) in h.items()} != {x: sorted(p) for x, (_, p) in best[0].items()}
           for h in best):
        raise Problem("unknown encoding")
    return best[0]


def new_names(hits, folder):
    """{old name (one part of a path, lower case): (new name, [relative paths])}"""
    given, used = {}, set()
    for text, where in hits.values():
        for part in split(text):
            low = part.lower()
            if part.isascii() or low in given:
                continue
            places = sorted({p for _, w in hits.values() for p in w if split(p)[-1].lower() == low})
            end = ext(part) if ext(part) in MEDIA | TEXT else ""

            def made(name):  # by an earlier run (another exe here, or the .bak was put back)
                to = [(p, os.path.join(os.path.dirname(p), name)) for p in places]
                there = [(p, t) for p, t in to if os.path.lexists(os.path.join(folder.root, t))]
                return there and all(folder.same(p, t) for p, t in there)
            old = sorted(n for n in folder.taken - used if re.fullmatch(r"m\d\d+" + re.escape(end), n))
            new = next((n for n in old if made(n)), None)
            n = 0
            while new is None:
                n += 1
                name = "m%02d%s" % (n, end)
                if name not in folder.taken and name not in used:
                    new = name
            used.add(new)
            given[low] = new, places
    return given


# --- second names ---------------------------------------------------------------------------
def link(a, b, did):
    """b: a second name for the file or folder a. Never replaces anything."""
    if os.path.isdir(a):
        os.mkdir(b)  # folders can't be linked, the files in them can
        did.append(b)
        for name in os.listdir(a):
            link(os.path.join(a, name), os.path.join(b, name), did)
        return
    try:
        os.link(a, b)
        did.append(b)
    except FileExistsError:
        raise
    except OSError:  # e.g. a USB stick with exFAT
        with open(a, "rb") as f, open(b, "xb") as g:
            did.append(b)
            shutil.copyfileobj(f, g, 1 << 20)


def undo(did):
    for path in reversed(did):  # only what link() made itself
        try:
            (os.rmdir if os.path.isdir(path) else os.remove)(path)
        except OSError:
            pass


def fix(exe, save):
    """Fixes the names in exe and its folder; save(new exe bytes) backs up and writes the exe.
    Returns the number of changed names; raises Problem when it can't be done."""
    root = os.path.dirname(os.path.abspath(exe))
    folder = Folder(root)
    if not folder.worth:
        return 0
    try:
        game = gm8.Game(read(exe))
        hits = find_names(game, folder)
        if not hits:
            return 0
        given = new_names(hits, folder)
        new = {x: "".join(given[p.lower()][0] if p.lower() in given else p
                          for p in re.split(r"([\\/])", t)).encode("ascii") for x, (t, _) in hits.items()}
        data = edit_names(game, lambda x: new.get(x, x))
        out = game.build(data)
        check = gm8.Game(out)
    except Problem:
        raise
    except Exception:  # GM7, protected or damaged games
        raise Problem("can't read the game data")
    if check.exe[check.data:check.end] != data:
        raise Problem("check failed")
    did = []
    try:
        todo = [(p, os.path.join(os.path.dirname(p), name)) for name, places in given.values() for p in places]
        for a, b in sorted(todo, key=lambda t: -t[0].count(os.sep)):  # deepest first
            if not os.path.lexists(os.path.join(root, b)):
                link(os.path.join(root, a), os.path.join(root, b), did)
        save(out)
    except OSError:
        undo(did)
        raise Problem("can't write")
    return len(given)
