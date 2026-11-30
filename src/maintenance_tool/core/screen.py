"""Full-screen evidence: capture the whole monitor (browser window + Windows taskbar with the clock).

Customers often require the screenshot to prove *when* it was taken, so in "screen" mode the browser runs
visible and maximized, its window is brought to the front, and the monitor it is on is captured with GDI.
Pure ctypes + zlib (no extra dependency, no Qt), Windows only.
"""

from __future__ import annotations

import ctypes
import struct
import sys
import time
import zlib
from ctypes import wintypes
from pathlib import Path

from maintenance_tool.core.errors import UnexpectedUI

SCREEN = "screen"  # settings.screenshot_mode: whole monitor incl. taskbar
PAGE = "page"  # settings.screenshot_mode: web page only (Playwright)

_BROWSER_WINDOW_CLASS = "Chrome_WidgetWin_1"  # Chrome and Edge main windows


def available() -> bool:
    return sys.platform == "win32"


if sys.platform == "win32":
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    class _BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                    ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                    ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                    ("biClrImportant", wintypes.DWORD)]

    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.GetAncestor.restype = wintypes.HWND
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.BringWindowToTop.argtypes = [wintypes.HWND]
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    _user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    _user32.MonitorFromWindow.restype = wintypes.HMONITOR
    _user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]
    _user32.GetDC.argtypes = [wintypes.HWND]
    _user32.GetDC.restype = wintypes.HDC
    _user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
    _user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    _user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
    _gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    _gdi32.CreateCompatibleDC.restype = wintypes.HDC
    _gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    _gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    _gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    _gdi32.SelectObject.restype = wintypes.HGDIOBJ
    _gdi32.BitBlt.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                              wintypes.HDC, ctypes.c_int, ctypes.c_int, wintypes.DWORD]
    _gdi32.GetDIBits.argtypes = [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                                 ctypes.c_void_p, wintypes.UINT]
    _gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    _gdi32.DeleteDC.argtypes = [wintypes.HDC]


_DPI_PER_MONITOR_V2 = ctypes.c_void_p(-4)
_SW_RESTORE, _SW_MAXIMIZE, _SW_SHOWMAXIMIZED, _SW_MINIMIZE = 9, 3, 3, 6
_GA_ROOT = 2
_MONITOR_DEFAULTTONEAREST = 2
_SRCCOPY, _CAPTUREBLT = 0x00CC0020, 0x40000000


def _window_text(hwnd) -> str:
    length = _user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    _user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


def _class_name(hwnd) -> str:
    buf = ctypes.create_unicode_buffer(256)
    _user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def browser_windows(pid: int | None = None, title_prefix: str = "") -> list[int]:
    """Visible top-level Chrome/Edge windows, optionally of one process and/or starting with a title."""
    found: list[int] = []

    def callback(hwnd, _lparam):
        if not _user32.IsWindowVisible(hwnd) or _class_name(hwnd) != _BROWSER_WINDOW_CLASS:
            return True
        title = _window_text(hwnd)
        if not title:
            return True
        if pid is not None:
            owner = wintypes.DWORD()
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value != pid:
                return True
        if title_prefix and not title.startswith(title_prefix):
            return True
        found.append(hwnd)
        return True

    _user32.EnumWindows(_EnumWindowsProc(callback), 0)
    return found


def foreground_description() -> str:
    fg = _user32.GetForegroundWindow()
    if not fg:
        return "none"
    return f"'{_window_text(fg)[:60]}' [{_class_name(fg)}]"


def is_foreground(hwnd: int) -> bool:
    fg = _user32.GetForegroundWindow()
    return bool(fg) and (fg == hwnd or _user32.GetAncestor(fg, _GA_ROOT) == hwnd)


def bring_to_front(hwnd: int) -> bool:
    """Make ``hwnd`` the foreground window (works around Windows' foreground lock).

    No synthetic key presses: an Alt press would highlight the browser's menu button in the evidence."""
    if _user32.IsIconic(hwnd):
        _user32.ShowWindow(hwnd, _SW_RESTORE)
    _user32.ShowWindow(hwnd, _SW_MAXIMIZE)
    fg = _user32.GetForegroundWindow()
    fg_thread = _user32.GetWindowThreadProcessId(fg, None) if fg else 0
    this_thread = _kernel32.GetCurrentThreadId()
    attached = bool(fg_thread and fg_thread != this_thread and _user32.AttachThreadInput(this_thread, fg_thread, True))
    try:
        _user32.BringWindowToTop(hwnd)
        _user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            _user32.AttachThreadInput(this_thread, fg_thread, False)
    if is_foreground(hwnd):
        return True
    # Fallback: restoring a minimized window activates it.
    _user32.ShowWindow(hwnd, _SW_MINIMIZE)
    time.sleep(0.3)
    _user32.ShowWindow(hwnd, _SW_SHOWMAXIMIZED)
    time.sleep(0.3)
    return is_foreground(hwnd)


def park_cursor(hwnd: int) -> None:
    """Move the mouse pointer to the window's right edge so it hovers nothing on the page
    (the pointer itself is not part of the capture)."""
    rect = wintypes.RECT()
    if _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        _user32.SetCursorPos(rect.right - 1, (rect.top + rect.bottom) // 2)


def monitor_rect(hwnd: int) -> tuple[int, int, int, int]:
    """(left, top, width, height) of the whole monitor (taskbar included) that shows ``hwnd``."""
    info = _MONITORINFO()
    info.cbSize = ctypes.sizeof(_MONITORINFO)
    _user32.GetMonitorInfoW(_user32.MonitorFromWindow(hwnd, _MONITOR_DEFAULTTONEAREST), ctypes.byref(info))
    r = info.rcMonitor
    return r.left, r.top, r.right - r.left, r.bottom - r.top


def grab(left: int, top: int, width: int, height: int) -> bytes:
    """BGRA pixels of a screen rectangle, top-down rows."""
    screen_dc = _user32.GetDC(None)
    mem_dc = _gdi32.CreateCompatibleDC(screen_dc)
    bitmap = _gdi32.CreateCompatibleBitmap(screen_dc, width, height)
    old = _gdi32.SelectObject(mem_dc, bitmap)
    try:
        if not _gdi32.BitBlt(mem_dc, 0, 0, width, height, screen_dc, left, top, _SRCCOPY | _CAPTUREBLT):
            raise UnexpectedUI(f"screen capture failed (BitBlt error {ctypes.get_last_error()})")
        header = _BITMAPINFOHEADER()
        header.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
        header.biWidth, header.biHeight = width, -height  # negative height = top-down rows
        header.biPlanes, header.biBitCount = 1, 32
        buffer = ctypes.create_string_buffer(width * height * 4)
        if _gdi32.GetDIBits(mem_dc, bitmap, 0, height, buffer, ctypes.byref(header), 0) != height:
            raise UnexpectedUI("screen capture failed (GetDIBits)")
        return buffer.raw
    finally:
        _gdi32.SelectObject(mem_dc, old)
        _gdi32.DeleteObject(bitmap)
        _gdi32.DeleteDC(mem_dc)
        _user32.ReleaseDC(None, screen_dc)


def bgra_to_rgb(bgra: bytes) -> bytes:
    rgb = bytearray(len(bgra) // 4 * 3)
    rgb[0::3] = bgra[2::4]
    rgb[1::3] = bgra[1::4]
    rgb[2::3] = bgra[0::4]
    return bytes(rgb)


def write_png(path: Path, width: int, height: int, rgb: bytes) -> None:
    """Minimal RGB PNG writer (filter type 0 on every row)."""
    stride = width * 3
    raw = b"".join(b"\x00" + rgb[y * stride:(y + 1) * stride] for y in range(height))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw, 6))
           + chunk(b"IEND", b""))
    path.write_bytes(png)


def capture_window_screen(hwnd: int, path: Path, attempts: int = 3, settle_s: float = 0.8) -> None:
    """Bring the browser window to the front and save its whole monitor (taskbar + clock) as PNG."""
    previous = _user32.SetThreadDpiAwarenessContext(_DPI_PER_MONITOR_V2)  # physical pixels on scaled displays
    try:
        for attempt in range(attempts):
            if bring_to_front(hwnd):
                park_cursor(hwnd)
                time.sleep(settle_s)  # let Windows finish the activation/maximize animation
                if is_foreground(hwnd):
                    break
            time.sleep(0.5 * (attempt + 1))
        else:
            raise UnexpectedUI(f"the browser window could not stay in front for the screen capture "
                               f"(foreground: {foreground_description()})")
        left, top, width, height = monitor_rect(hwnd)
        rgb = bgra_to_rgb(grab(left, top, width, height))
        if rgb.count(0) == len(rgb):
            raise UnexpectedUI("the screen is black - is the PC locked or the screen saver running?")
        write_png(path, width, height, rgb)
    finally:
        if previous:
            _user32.SetThreadDpiAwarenessContext(previous)
