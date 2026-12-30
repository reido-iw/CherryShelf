"""Screenshots of the running game, taken with a global hotkey.

Shots go to Screenshots\\<game folder name>\\ as the window shows them. For the ones
the person picks, YouTube\\ gets a 16:9 frame of the part they chose (for video
thumbnails). The first shot of a game becomes its catalog thumbnail.
"""

import base64
import ctypes
import io
import os
import threading
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

from PIL import Image, ImageChops, ImageGrab, ImageOps

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)

HOTKEY_CHOICES = ["F11", "F12", "F10", "F9", "F8", "F7", "F6", "PrintScreen", "Pause",
                  "Ctrl+F12", "Ctrl+Shift+S", "Alt+F12"]
_NAMED_KEYS = {"printscreen": 0x2C, "pause": 0x13, "insert": 0x2D, "home": 0x24, "end": 0x23}


def parse_hotkey(text: str) -> tuple[int, int]:
    """"Ctrl+Shift+S" -> (modifiers, virtual key)."""
    mods, vk = 0, 0
    for part in (text or "").replace(" ", "").split("+"):
        low = part.lower()
        if low in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif low == "alt":
            mods |= MOD_ALT
        elif low == "shift":
            mods |= MOD_SHIFT
        elif low == "win":
            mods |= MOD_WIN
        elif low in _NAMED_KEYS:
            vk = _NAMED_KEYS[low]
        elif low.startswith("f") and low[1:].isdigit() and 1 <= int(low[1:]) <= 24:
            vk = 0x70 + int(low[1:]) - 1
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
    if not vk:
        raise ValueError(f"キーを読み取れません: {text}")
    return mods, vk


class HotkeyListener:
    """Runs RegisterHotKey on its own thread with a message loop; restart() changes the key."""

    def __init__(self, callback):
        self.callback = callback
        self.thread = None
        self.thread_id = None
        self.key = ""
        self.ok = False
        self.error = ""

    def start(self, key: str) -> bool:
        self.stop()
        self.key = key
        ready = threading.Event()

        def loop():
            self.thread_id = kernel32.GetCurrentThreadId()
            try:
                mods, vk = parse_hotkey(key)
            except ValueError as exc:
                self.ok, self.error = False, str(exc)
                ready.set()
                return
            if not user32.RegisterHotKey(None, 1, mods | MOD_NOREPEAT, vk):
                self.ok = False
                self.error = f"{key} は他のアプリが使っています。別のキーを選んでください。"
                ready.set()
                return
            self.ok, self.error = True, ""
            ready.set()
            msg = wintypes.MSG()
            try:
                while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                    if msg.message == WM_HOTKEY:
                        threading.Thread(target=self.callback, daemon=True).start()
            finally:
                user32.UnregisterHotKey(None, 1)

        self.thread = threading.Thread(target=loop, name="hotkey", daemon=True)
        self.thread.start()
        ready.wait(3)
        return self.ok

    def stop(self) -> None:
        if self.thread and self.thread.is_alive() and self.thread_id:
            user32.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)
            self.thread.join(2)
        self.thread = None
        self.ok = False


def foreground_window() -> tuple[int, str, str]:
    """(hwnd, exe path, window title) of the window in front."""
    hwnd = user32.GetForegroundWindow()
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    exe = ""
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if handle:
        try:
            size = wintypes.DWORD(1024)
            buf = ctypes.create_unicode_buffer(size.value)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                exe = buf.value
        finally:
            kernel32.CloseHandle(handle)
    length = user32.GetWindowTextLengthW(hwnd)
    title = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, title, length + 1)
    return hwnd, exe, title.value


def page_window(hwnd: int) -> int:
    """The part of a browser (or an app made like one) that shows the page, without tabs and address; else the window itself."""
    found: list[tuple[int, int]] = []

    def each(child, _):
        name = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(wintypes.HWND(child), name, 64)
        if name.value == "Chrome_RenderWidgetHostHWND" and user32.IsWindowVisible(wintypes.HWND(child)):
            rect = wintypes.RECT()
            user32.GetClientRect(wintypes.HWND(child), ctypes.byref(rect))
            found.append((rect.right * rect.bottom, child))
        return True

    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(each)
    user32.EnumChildWindows(wintypes.HWND(hwnd), proc, 0)
    area, child = max(found, default=(0, 0))
    return child if area > 200 * 150 else hwnd


def capture_client(hwnd: int) -> Image.Image:
    """The window's client area (the game picture without the frame), in real pixels."""
    try:
        old = user32.SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
    except AttributeError:
        old = None
    try:
        rect = wintypes.RECT()
        user32.GetClientRect(hwnd, ctypes.byref(rect))
        origin = wintypes.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(origin))
        width, height = rect.right - rect.left, rect.bottom - rect.top
    finally:
        if old:
            user32.SetThreadDpiAwarenessContext(old)
    if width < 16 or height < 16:
        raise RuntimeError("ゲームの画面を取得できませんでした")
    bbox = (origin.x, origin.y, origin.x + width, origin.y + height)
    return ImageGrab.grab(bbox=bbox, all_screens=True).convert("RGB")


def is_turbowarp(exe: str, title: str) -> bool:
    return Path(exe).name.lower() == "turbowarp.exe" or title.endswith("TurboWarp Desktop")


def stage_only(image: Image.Image) -> Image.Image:
    """The Scratch stage in TurboWarp's window, without the flag and buttons above it and the empty edges. The stage stands
    in the middle on one flat colour. The picture stays whole when it does not look like that."""
    width, height = image.size
    back = image.getpixel((2, height // 2))
    # what differs from the colour around it; one step of 255 can come from the screen's colours
    away = ImageChops.difference(image, Image.new("RGB", image.size, back)).convert("L").point(lambda v: 255 if v > 2 else 0)
    if away.crop((0, 0, 2, height)).getbbox():
        return image
    # The buttons are apart from the stage: the lowest empty strip above it is where it begins
    rows = [away.crop((0, y, width, y + 1)).getbbox() is not None for y in range(min(height, 160))]
    if True not in rows or False not in rows[rows.index(True):]:
        return image
    top = rows.index(False, rows.index(True))
    box = away.crop((0, top, width, height)).getbbox()
    if not box:
        return image
    left, right = box[0], box[2]
    upper, lower = top + box[1], top + box[3]
    if right - left > width * .4 and lower - upper > height * .4 and abs(left + right - width) <= 6:
        return image.crop((left + 1, upper + 1, right - 1, lower - 1))  # the stage has a thin line around it
    return image


def crop_16x9(image: Image.Image, frame: list[float] | None = None) -> Image.Image:
    """An exact 16:9 frame of the picture. frame: [left, top, width] as shares of the picture's size;
    without it the largest one that fits, from the centre."""
    width, height = image.size
    k = most = min(width // 16, height // 9)
    if frame:
        k = max(1, min(most, round(float(frame[2]) * width / 16)))
    w, h = 16 * k, 9 * k
    left, top = (width - w) // 2, (height - h) // 2
    if frame:
        left = max(0, min(width - w, round(float(frame[0]) * width)))
        top = max(0, min(height - h, round(float(frame[1]) * height)))
    return image.crop((left, top, left + w, top + h))


def save_shot(image: Image.Image, folder: Path, when: datetime | None = None) -> str:
    folder.mkdir(parents=True, exist_ok=True)
    stamp = (when or datetime.now()).strftime("%Y-%m-%d_%H-%M-%S")
    name, n = f"{stamp}.png", 2
    while (folder / name).exists():
        name, n = f"{stamp}_{n}.png", n + 1
    image.save(folder / name)
    return name


IMPORTS = (".png", ".jpg", ".jpeg", ".bmp", ".webp", ".gif")


def import_shot(path: Path, folder: Path) -> str:
    """A picture from elsewhere among the shots, as PNG like the others and named after the day it was made."""
    if path.suffix.lower() not in IMPORTS:
        raise ValueError(path.name)
    with Image.open(path) as img:
        image = ImageOps.exif_transpose(img).convert("RGB")
    return save_shot(image, folder, datetime.fromtimestamp(path.stat().st_mtime))


def youtube_png(path: Path, frame: list[float] | None = None) -> bytes:
    """The 16:9 cut of a saved shot, as PNG bytes."""
    with Image.open(path) as img:
        out = io.BytesIO()
        crop_16x9(img.convert("RGB"), frame).save(out, "PNG")
    return out.getvalue()


def list_shots(folder: Path) -> list[str]:
    if not folder.is_dir():
        return []
    return sorted((p.name for p in folder.iterdir() if p.suffix.lower() == ".png" and p.is_file()), reverse=True)


_preview_cache: dict[tuple[str, float, int], str] = {}


def df_upload(path: Path) -> tuple[bytes, str]:
    """A screenshot as Delicious Fruit takes it: at most 1024x768 and 1 MB, PNG while it fits, else JPEG."""
    with Image.open(path) as img:
        img = img.convert("RGB")
        img.thumbnail((1024, 768), Image.BICUBIC)
        out = io.BytesIO()
        img.save(out, "PNG", optimize=True)
        for quality in (94, 88, 80, 70, 55):
            if out.tell() <= 1024 * 1024:
                break
            out = io.BytesIO()
            img.save(out, "JPEG", quality=quality)
            if out.tell() <= 1024 * 1024:
                return out.getvalue(), "jpeg"
    return out.getvalue(), "png"


def preview_uri(path: Path, width: int = 360) -> str:
    """A small JPEG of the picture as a data: URI (the page cannot read files outside its folder)."""
    try:
        stamp = path.stat().st_mtime
    except OSError:
        return ""
    key = (str(path), stamp, width)
    if key not in _preview_cache:
        with Image.open(path) as img:
            img = img.convert("RGB")
            if img.width > width:
                img = img.resize((width, max(1, round(img.height * width / img.width))), Image.BICUBIC)
            out = io.BytesIO()
            img.save(out, "JPEG", quality=88)
        _preview_cache[key] = "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()
    return _preview_cache[key]


def full_uri(path: Path) -> str:
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()


def is_under(path: str, folder: str) -> bool:
    if not path or not folder:
        return False
    p, f = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(folder))
    return p == f or p.startswith(f.rstrip("\\/") + os.sep)
