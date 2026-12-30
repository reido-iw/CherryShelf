"""Windows helpers: clipboard, the frameless window, running processes."""

import ctypes
import io
import os
import subprocess
import uuid
from ctypes import wintypes
from pathlib import Path

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

user32.OpenClipboard.argtypes = [wintypes.HWND]
user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
user32.SetClipboardData.restype = wintypes.HANDLE
kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]

CF_UNICODETEXT = 13
CF_DIB = 8
GMEM_MOVEABLE = 0x0002


def _set_clipboard(fmt: int, data: bytes) -> None:
    handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not handle:
        raise OSError("クリップボード用のメモリを確保できませんでした")
    pointer = kernel32.GlobalLock(handle)
    ctypes.memmove(pointer, data, len(data))
    kernel32.GlobalUnlock(handle)
    for _ in range(10):
        if user32.OpenClipboard(None):
            break
        import time
        time.sleep(0.05)
    else:
        raise OSError("クリップボードを開けませんでした")
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(fmt, handle):
            raise OSError("クリップボードに書き込めませんでした")
    finally:
        user32.CloseClipboard()


def copy_text(text: str) -> None:
    _set_clipboard(CF_UNICODETEXT, (text + "\0").encode("utf-16-le"))


def copy_image(image_bytes: bytes) -> None:
    from PIL import Image

    image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    buffer = io.BytesIO()
    image.save(buffer, "BMP")
    _set_clipboard(CF_DIB, buffer.getvalue()[14:])  # a DIB is a BMP without its file header


def to_png(image_bytes: bytes) -> bytes:
    from PIL import Image

    image = Image.open(io.BytesIO(image_bytes))
    if image.format == "PNG":
        return image_bytes
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def downloads_dir() -> Path:
    """The user's Downloads folder, wherever it was moved to."""
    known, path = (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID("374DE290-123F-4565-9164-39C4925E467B").bytes_le), ctypes.c_wchar_p()
    shell = ctypes.WinDLL("shell32")
    shell.SHGetKnownFolderPath.argtypes = [ctypes.c_void_p, wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
    if shell.SHGetKnownFolderPath(ctypes.byref(known), 0, None, ctypes.byref(path)) or not path.value:
        return Path.home() / "Downloads"
    try:
        return Path(path.value)
    finally:
        free = ctypes.WinDLL("ole32").CoTaskMemFree
        free.argtypes = [ctypes.c_void_p]
        free(path)


# ---- frameless window ---------------------------------------------------------

SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wintypes.UINT]
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]


def on_ui_thread(form, func) -> None:
    from System import Action  # pythonnet, loaded by pywebview on Windows

    if form.InvokeRequired:
        form.BeginInvoke(Action(func))
    else:
        func()


def in_front(hwnd: int) -> bool:
    return user32.GetForegroundWindow() == hwnd


def page_memory(form, low: bool) -> None:
    """Ask WebView2 to give back what memory it can, or to work as usual. Only on the window's thread."""
    try:
        from Microsoft.Web.WebView2.Core import CoreWebView2MemoryUsageTargetLevel as Level

        core, level = form.browser.webview.CoreWebView2, Level.Low if low else Level.Normal
        if core is not None and core.MemoryUsageTargetLevel != level:
            core.MemoryUsageTargetLevel = level
    except Exception:  # a WebView2 from before 2023 does not know it
        pass


def hwnd_of(form) -> int:
    return int(form.Handle.ToInt64())


def window_rect(hwnd: int) -> dict:
    rect = wintypes.RECT()
    user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rect))
    return {"x": rect.left, "y": rect.top, "w": rect.right - rect.left, "h": rect.bottom - rect.top}


def set_window_rect(hwnd: int, x: int, y: int, w: int, h: int) -> None:
    """Resize the borderless window from the page's own edge handles (physical pixels)."""
    user32.SetWindowPos(wintypes.HWND(hwnd), None, int(x), int(y), int(w), int(h), SWP_NOZORDER | SWP_NOACTIVATE)


def fit_maximize_to_work_area(form) -> None:
    """A borderless WinForms window would cover the taskbar when maximized."""
    def run():
        from System.Drawing import Rectangle
        from System.Windows.Forms import Screen

        # Windows counts this position from the corner of the window's own monitor. With the
        # desktop position, the window left the screen when maximized on a second monitor.
        screen = Screen.FromControl(form)
        area, full = screen.WorkingArea, screen.Bounds
        form.MaximizedBounds = Rectangle(area.X - full.X, area.Y - full.Y, area.Width, area.Height)

    on_ui_thread(form, run)


def maximize(form) -> None:
    def run():
        from System.Windows.Forms import FormWindowState

        form.WindowState = FormWindowState.Maximized

    fit_maximize_to_work_area(form)
    on_ui_thread(form, run)
    fill_monitor(form)


def fill_monitor(form) -> None:
    """Make a maximized window fill its monitor exactly: Windows changes the size it was
    given when the monitors differ in size."""
    def run():
        from System.Windows.Forms import Screen

        if not form.Visible or str(form.WindowState) != "Maximized":
            return
        area = Screen.FromControl(form).WorkingArea
        want = {"x": area.X, "y": area.Y, "w": area.Width, "h": area.Height}
        if window_rect(hwnd_of(form)) != want:
            set_window_rect(hwnd_of(form), **want)

    on_ui_thread(form, run)


GWL_STYLE = -16
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_SYSMENU = 0x00080000
SWP_NOMOVE, SWP_NOSIZE, SWP_FRAMECHANGED = 0x0002, 0x0001, 0x0020
SW_SHOWMINIMIZED, SW_SHOWMAXIMIZED = 2, 3
WPF_RESTORETOMAXIMIZED = 2
MONITOR_DEFAULTTONULL = 0


class WINDOWPLACEMENT(ctypes.Structure):
    _fields_ = [("length", wintypes.UINT), ("flags", wintypes.UINT), ("showCmd", wintypes.UINT),
                ("ptMinPosition", wintypes.POINT), ("ptMaxPosition", wintypes.POINT),
                ("rcNormalPosition", wintypes.RECT)]


user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
user32.MonitorFromRect.argtypes = [ctypes.POINTER(wintypes.RECT), wintypes.DWORD]
user32.MonitorFromRect.restype = wintypes.HANDLE


def enable_taskbar_minimize(hwnd: int) -> None:
    """A borderless WinForms window has no minimize box, so clicking its taskbar button
    does nothing. Adding the box (and the system menu) gives it the normal behaviour
    without drawing a frame."""
    h = wintypes.HWND(hwnd)
    style = user32.GetWindowLongW(h, GWL_STYLE)
    user32.SetWindowLongW(h, GWL_STYLE, style | WS_MINIMIZEBOX | WS_SYSMENU)
    user32.SetWindowPos(h, None, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)


def get_placement(hwnd: int) -> dict:
    """The window's restored rectangle (even while maximized) and whether it is maximized."""
    wp = WINDOWPLACEMENT()
    wp.length = ctypes.sizeof(WINDOWPLACEMENT)
    user32.GetWindowPlacement(wintypes.HWND(hwnd), ctypes.byref(wp))
    r = wp.rcNormalPosition
    return {"x": r.left, "y": r.top, "w": r.right - r.left, "h": r.bottom - r.top,
            # closed from the taskbar while minimized: what it would have come back as
            "max": wp.showCmd == SW_SHOWMAXIMIZED or (wp.showCmd == SW_SHOWMINIMIZED and bool(wp.flags & WPF_RESTORETOMAXIMIZED))}


def rect_on_screen(x: int, y: int, w: int, h: int) -> bool:
    """True when a good part of the rectangle is on a connected monitor."""
    rect = wintypes.RECT(x + 40, y + 10, x + w - 40, y + 60)  # the title bar must be reachable
    return bool(user32.MonitorFromRect(ctypes.byref(rect), MONITOR_DEFAULTTONULL))


# ---- processes ----------------------------------------------------------------

_PROCESSES = """[Console]::OutputEncoding = [Text.Encoding]::UTF8
Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath } | ForEach-Object {
  $_.ExecutablePath
  if ($_.Name -match '^javaw?\\.exe$') { 'java|' + $_.CommandLine } }
if ($env:CS_LINKS) { $sh = New-Object -ComObject WScript.Shell
  foreach ($l in $env:CS_LINKS.Split('|')) { 'link|' + $l + '|' + $sh.CreateShortcut($l).TargetPath } }"""


def running_programs(paths: list[str]) -> set[str]:
    """Which of these programs run already (the paths as given).

    A Java program packed as an exe (KeysPerSecond) starts javaw.exe and ends at once, so it is
    found by its path in Java's command line. A shortcut counts when the program it opens runs."""
    links = [p for p in paths if p.lower().endswith(".lnk") and "|" not in p]
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", _PROCESSES], capture_output=True, timeout=20,
                             creationflags=0x08000000, env={**os.environ, "CS_LINKS": "|".join(links)})
    except (OSError, subprocess.SubprocessError):
        return set()
    return _match_programs(paths, out.stdout.decode("utf-8", "replace").splitlines())


def _match_programs(paths: list[str], lines: list[str]) -> set[str]:
    exes, java, targets = set(), [], {}
    for line in (raw.strip() for raw in lines):
        if line.startswith("java|"):
            java.append(line[5:].lower())
        elif line.startswith("link|"):
            link, _, target = line[5:].partition("|")
            targets[link.lower()] = target
        elif line:
            exes.add(os.path.normcase(line))
    found = set()
    for path in paths:
        program = targets.get(path.lower()) or path
        if os.path.normcase(program) in exes or (
                program.lower().endswith((".exe", ".jar")) and any(program.lower() in command for command in java)):
            found.add(path)
    return found


# ---- icons and the recycle bin --------------------------------------------------

class _SHFILEINFO(ctypes.Structure):
    _fields_ = [("hIcon", wintypes.HANDLE), ("iIcon", ctypes.c_int), ("dwAttributes", wintypes.DWORD),
                ("szDisplayName", wintypes.WCHAR * 260), ("szTypeName", wintypes.WCHAR * 80)]


class _ICONINFO(ctypes.Structure):
    _fields_ = [("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD), ("yHotspot", wintypes.DWORD),
                ("hbmMask", wintypes.HANDLE), ("hbmColor", wintypes.HANDLE)]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD), ("colors", wintypes.DWORD * 3)]


def file_icon(path: str) -> bytes | None:
    """The icon Explorer shows for a file (exe, lnk, ahk...), as PNG bytes."""
    import io
    from PIL import Image

    shell32, user32 = ctypes.WinDLL("shell32"), ctypes.WinDLL("user32")
    gdi32, ole32 = ctypes.WinDLL("gdi32"), ctypes.WinDLL("ole32")
    shell32.SHGetFileInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p, wintypes.UINT, wintypes.UINT]
    shell32.SHGetFileInfoW.restype = ctypes.c_void_p
    user32.GetIconInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    user32.DestroyIcon.argtypes = [wintypes.HANDLE]
    user32.GetDC.argtypes, user32.GetDC.restype = [wintypes.HWND], wintypes.HANDLE
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HANDLE]
    gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
    gdi32.GetDIBits.argtypes = [wintypes.HANDLE, wintypes.HANDLE, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                                ctypes.c_void_p, wintypes.UINT]
    com = ole32.CoInitialize(None) >= 0  # shortcuts are resolved through COM
    try:
        info = _SHFILEINFO()
        if not shell32.SHGetFileInfoW(path, 0, ctypes.byref(info), ctypes.sizeof(info), 0x100) or not info.hIcon:
            return None
        parts, dc = _ICONINFO(), user32.GetDC(None)
        try:
            if not user32.GetIconInfo(info.hIcon, ctypes.byref(parts)) or not parts.hbmColor:
                return None

            def pixels(bitmap):
                head = _BITMAPINFO(biSize=40)
                gdi32.GetDIBits(dc, bitmap, 0, 0, None, ctypes.byref(head), 0)
                width, height = head.biWidth, abs(head.biHeight)
                head = _BITMAPINFO(biSize=40, biWidth=width, biHeight=-height, biPlanes=1, biBitCount=32)
                data = ctypes.create_string_buffer(width * height * 4)
                gdi32.GetDIBits(dc, bitmap, 0, height, data, ctypes.byref(head), 0)
                return Image.frombuffer("RGBA", (width, height), data.raw, "raw", "BGRA", 0, 1)

            image = pixels(parts.hbmColor)
            if not image.getchannel("A").getbbox():  # an old icon: its shape is in the mask (black = drawn)
                image.putalpha(pixels(parts.hbmMask).convert("L").point(lambda v: 0 if v else 255))
            out = io.BytesIO()
            image.save(out, "PNG")
            return out.getvalue()
        finally:
            user32.ReleaseDC(None, dc)
            for handle in (parts.hbmMask, parts.hbmColor):
                if handle:
                    gdi32.DeleteObject(handle)
            user32.DestroyIcon(info.hIcon)
    finally:
        if com:
            ole32.CoUninitialize()


class _SHFILEOP(ctypes.Structure):
    _fields_ = [("hwnd", wintypes.HWND), ("wFunc", wintypes.UINT), ("pFrom", wintypes.LPCWSTR),
                ("pTo", wintypes.LPCWSTR), ("fFlags", ctypes.c_ushort), ("fAnyOperationsAborted", wintypes.BOOL),
                ("hNameMappings", ctypes.c_void_p), ("lpszProgressTitle", wintypes.LPCWSTR)]


def recycle(path) -> None:
    """Move a file or folder to the recycle bin. Windows asks first when it does not fit in there
    (or the drive has none) and would be deleted for good."""
    source = ctypes.create_unicode_buffer(str(path) + "\0")  # the list of files ends with two zeros
    job = _SHFILEOP(wFunc=3, pFrom=ctypes.cast(source, wintypes.LPCWSTR), fFlags=0x40 | 0x10 | 0x4 | 0x400 | 0x4000)
    if ctypes.WinDLL("shell32").SHFileOperationW(ctypes.byref(job)) or os.path.exists(path):
        raise OSError("ごみ箱に移せませんでした")


def _exe_of(pid: int) -> str:
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = wintypes.HANDLE
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        ok = kernel32.QueryFullProcessImageNameW(wintypes.HANDLE(handle), 0, buf, ctypes.byref(size))
        return buf.value if ok else ""
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(handle))


def _windows_under(folder: str) -> list[tuple[int, str]]:
    """(window, title) of visible windows whose program lies inside the folder ("": of all; a game started through
    a launcher or a patched copy is another process than the one that was started)."""
    from .screenshots import is_under

    user32 = ctypes.windll.user32
    found: list[tuple[int, str]] = []
    paths: dict[int, str] = {}
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            title = ctypes.create_unicode_buffer(512)
            user32.GetWindowTextW(hwnd, title, 512)
            if title.value:
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value not in paths:
                    paths[pid.value] = _exe_of(pid.value)
                if not folder or is_under(paths[pid.value], folder):
                    found.append((hwnd, title.value))
        return True

    user32.EnumWindows(proc(each), 0)
    return found


def windows_of(pid: int) -> list[int]:
    """The visible windows with a title that belong to this process."""
    found = []
    for hwnd, _title in _windows_under(""):
        owner = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(owner))
        if owner.value == pid:
            found.append(hwnd)
    return found


def close_window(hwnd: int) -> None:
    """Like its close button."""
    ctypes.windll.user32.PostMessageW(wintypes.HWND(hwnd), 0x0010, 0, 0)  # WM_CLOSE


def window_titles_under(folder: str) -> list[str]:
    return [title for _, title in _windows_under(folder)]


def show_window_under(folder: str) -> bool:
    """Bring the window of a program in the folder to the front; False when it has none."""
    windows = _windows_under(folder)
    return bool(windows) and show_window(windows[0][0])  # the topmost one


def is_window(hwnd: int) -> bool:
    return bool(ctypes.windll.user32.IsWindow(wintypes.HWND(hwnd)))


def window_titles() -> list[str]:
    """The titles of all windows on the screen."""
    return [title for _, title in _windows_under("")]


def show_window(window: int) -> bool:
    if not is_window(window):
        return False
    user32, hwnd = ctypes.windll.user32, wintypes.HWND(window)
    if user32.IsIconic(hwnd):
        user32.ShowWindowAsync(hwnd, 9)  # SW_RESTORE
    # Windows only lets the program in front hand the focus on: take part in its input for a moment
    here, front = ctypes.windll.kernel32.GetCurrentThreadId(), user32.GetWindowThreadProcessId(wintypes.HWND(user32.GetForegroundWindow()), None)
    joined = front and front != here and user32.AttachThreadInput(here, front, True)
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if joined:
            user32.AttachThreadInput(here, front, False)
    return True


def running_exes() -> dict[str, list[int]]:
    """{path of the program, normalized: process ids} of everything that runs."""
    size, got = 4096, wintypes.DWORD()
    pids = (wintypes.DWORD * size)()
    if not ctypes.windll.kernel32.K32EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(got)):
        return {}
    found: dict[str, list[int]] = {}
    for pid in pids[:got.value // ctypes.sizeof(wintypes.DWORD)]:
        path = _exe_of(pid) if pid else ""
        if path:
            found.setdefault(os.path.normcase(path), []).append(pid)
    return found


def end_program(path: str) -> None:
    """End every process of exactly this exe."""
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = wintypes.HANDLE
    for pid in running_exes().get(os.path.normcase(os.path.abspath(path)), []):
        handle = kernel32.OpenProcess(0x0001, False, pid)  # PROCESS_TERMINATE
        if handle:
            kernel32.TerminateProcess(wintypes.HANDLE(handle), 1)
            kernel32.CloseHandle(wintypes.HANDLE(handle))


def running_ahk_scripts() -> set[str]:
    """Lower-cased full paths of running AutoHotkey scripts.

    Every running script owns a hidden window of class "AutoHotkey" titled
    "<full script path> - AutoHotkey v…" (v1 and v2 alike)."""
    found: set[str] = set()
    user32 = ctypes.windll.user32
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def each(hwnd, _):
        cls = ctypes.create_unicode_buffer(64)
        user32.GetClassNameW(hwnd, cls, 64)
        if cls.value == "AutoHotkey":
            title = ctypes.create_unicode_buffer(1024)
            user32.GetWindowTextW(hwnd, title, 1024)
            path = title.value.rsplit(" - AutoHotkey", 1)[0].strip()
            if path:
                found.add(os.path.normcase(path))
        return True

    try:
        user32.EnumWindows(proc(each), 0)
    except OSError:
        pass
    return found


def beep(error: bool = False) -> None:
    """A short system sound so a hotkey press is noticed while a game covers the app."""
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_ICONHAND if error else winsound.MB_OK)
    except Exception:
        pass
