"""Windows bits of the screenshot helper (ctypes only, no extra packages): DPI awareness, monitors,
the foreground window, a global hotkey and a tray icon with a menu, a clipboard picture."""
from __future__ import annotations

import ctypes
import os
import queue
import sys
import threading
from ctypes import wintypes
from typing import Any, Dict, List, Optional

from .geometry import Monitor

IS_WINDOWS = sys.platform == "win32"

if IS_WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    LRESULT = ctypes.c_ssize_t
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                    ctypes.POINTER(wintypes.DWORD)]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.TrackPopupMenu.argtypes = [wintypes.HANDLE, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                      wintypes.HWND, ctypes.c_void_p]
    user32.AppendMenuW.argtypes = [wintypes.HANDLE, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
    user32.CreatePopupMenu.restype = wintypes.HANDLE
    user32.DestroyMenu.argtypes = [wintypes.HANDLE]
    user32.GetParent.restype = wintypes.HWND
    user32.GetParent.argtypes = [wintypes.HWND]


def set_dpi_aware() -> None:
    """Per-monitor DPI awareness, before any window exists: coordinates become physical pixels."""
    if not IS_WINDOWS:
        return
    try:
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # PER_MONITOR_AWARE_V2
            return
    except (AttributeError, OSError):
        pass
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        try:
            user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


def virtual_screen() -> tuple:
    """(x, y, w, h) of all monitors together; x and y are negative when a monitor sits left of or above the primary."""
    if not IS_WINDOWS:
        return (0, 0, 0, 0)
    gm = user32.GetSystemMetrics
    return (gm(76), gm(77), gm(78), gm(79))


def list_monitors() -> List[Monitor]:
    if not IS_WINDOWS:
        return []

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD)]

    found: List[Monitor] = []
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def callback(handle, _hdc, _rect, _param):
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        user32.GetMonitorInfoW(handle, ctypes.byref(info))
        scale = 1.0
        try:
            dx, dy = ctypes.c_uint(), ctypes.c_uint()
            if ctypes.WinDLL("shcore").GetDpiForMonitor(handle, 0, ctypes.byref(dx), ctypes.byref(dy)) == 0:
                scale = round(dx.value / 96.0, 2)
        except (AttributeError, OSError):
            pass
        r = info.rcMonitor
        found.append(Monitor(0, r.left, r.top, r.right - r.left, r.bottom - r.top, scale, bool(info.dwFlags & 1)))
        return True

    user32.EnumDisplayMonitors(None, None, proto(callback), 0)
    found.sort(key=lambda m: (not m.primary, m.x, m.y))
    return [Monitor(i + 1, m.x, m.y, m.w, m.h, m.scale, m.primary) for i, m in enumerate(found)]


def _exe_of(pid: int) -> Optional[str]:
    handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        size = wintypes.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        return buf.value if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)) else None
    finally:
        kernel32.CloseHandle(handle)


def _frame_rect(hwnd) -> tuple:
    rect = wintypes.RECT()
    try:  # DWMWA_EXTENDED_FRAME_BOUNDS: the visible frame, without the invisible resize border
        if ctypes.WinDLL("dwmapi").DwmGetWindowAttribute(hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect)) == 0:
            return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)
    except (AttributeError, OSError):
        pass
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)


def _window_info(hwnd) -> Dict[str, Any]:
    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    exe = _exe_of(pid.value)
    info: Dict[str, Any] = {"hwnd": int(hwnd or 0), "title": buf.value, "pid": pid.value, "rect": _frame_rect(hwnd)}
    if exe:
        info["exe"] = exe
        info["process"] = os.path.basename(exe)
    return info


def foreground_window() -> Dict[str, Any]:
    """The window that is active right now: process name, exe path, title, frame."""
    if not IS_WINDOWS:
        return {}
    hwnd = user32.GetForegroundWindow()
    return _window_info(hwnd) if hwnd else {}


def list_windows() -> List[Dict[str, Any]]:
    """Visible top-level windows in z-order (top first), for "click a window to capture it"."""
    if not IS_WINDOWS:
        return []
    out: List[Dict[str, Any]] = []
    proto = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _param):
        if not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        if user32.GetWindowLongW(hwnd, -20) & 0x80:  # WS_EX_TOOLWINDOW
            return True
        cloaked = ctypes.c_int()
        try:
            ctypes.WinDLL("dwmapi").DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), 4)  # DWMWA_CLOAKED
        except (AttributeError, OSError):
            pass
        if cloaked.value:
            return True
        rect = _frame_rect(hwnd)
        if rect[2] < 20 or rect[3] < 20:
            return True
        title = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, title, 256)
        if not title.value:
            return True
        out.append({"hwnd": int(hwnd), "title": title.value, "rect": rect})
        return True

    user32.EnumWindows(proto(callback), 0)
    return out


def force_foreground(tk_window_id: int) -> None:
    """Bring a Tk window to the front and give it the keyboard (the hotkey press came from another program)."""
    if not IS_WINDOWS:
        return
    hwnd = user32.GetParent(tk_window_id) or tk_window_id
    foreground = user32.GetForegroundWindow()
    mine, theirs = kernel32.GetCurrentThreadId(), user32.GetWindowThreadProcessId(foreground, None)
    if theirs and theirs != mine:
        user32.AttachThreadInput(mine, theirs, True)
    user32.SetForegroundWindow(hwnd)
    user32.BringWindowToTop(hwnd)
    if theirs and theirs != mine:
        user32.AttachThreadInput(mine, theirs, False)


def dark_title_bar(tk_window_id: int) -> None:
    """Ask Windows 10/11 for a dark title bar, so the window frame matches the dark sheet. Best effort."""
    if not IS_WINDOWS:
        return
    hwnd = user32.GetParent(tk_window_id) or tk_window_id
    on = ctypes.c_int(1)
    dwm = ctypes.WinDLL("dwmapi")
    for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE; 19 on Windows 10 before 20H1
        if dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), attribute, ctypes.byref(on), ctypes.sizeof(on)) == 0:
            return


def copy_image_to_clipboard(image) -> bool:
    """Put a PIL image on the clipboard as a bitmap (what Snipping Tool does). Best effort."""
    if not IS_WINDOWS:
        return False
    import io
    out = io.BytesIO()
    image.convert("RGB").save(out, "BMP")
    dib = out.getvalue()[14:]  # a clipboard DIB is a BMP without the 14-byte file header
    kernel32.GlobalAlloc.restype = wintypes.HANDLE
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [wintypes.HANDLE]
    kernel32.GlobalUnlock.argtypes = [wintypes.HANDLE]
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    handle = kernel32.GlobalAlloc(0x0042, len(dib))  # GMEM_MOVEABLE | GMEM_ZEROINIT
    if not handle:
        return False
    ptr = kernel32.GlobalLock(handle)
    ctypes.memmove(ptr, dib, len(dib))
    kernel32.GlobalUnlock(handle)
    if not user32.OpenClipboard(None):
        return False
    try:
        user32.EmptyClipboard()
        return bool(user32.SetClipboardData(8, handle))  # CF_DIB; the system owns the memory now
    finally:
        user32.CloseClipboard()


# --------------------------------------------------------------------------- hotkey and tray

WM_HOTKEY, WM_COMMAND, WM_CLOSE, WM_DESTROY, WM_APP = 0x0312, 0x0111, 0x0010, 0x0002, 0x8000
WM_TRAY = WM_APP + 1
WM_RBUTTONUP, WM_LBUTTONUP, WM_LBUTTONDBLCLK = 0x0205, 0x0202, 0x0203
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 1, 2, 4, 0x10


if IS_WINDOWS:
    class NOTIFYICONDATA(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                    ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
                    ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                    ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT),
                    ("szInfoTitle", wintypes.WCHAR * 64), ("dwInfoFlags", wintypes.DWORD)]

    class WNDCLASS(ctypes.Structure):
        _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", ctypes.c_void_p), ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                    ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                    ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]


class HotkeyTray:
    """A hidden window on its own thread: it owns the global hotkey and a tray icon. What happens is
    put on ``events`` as ``("snap", None)`` (the hotkey or a click on the icon), ``("menu", id)``; the owner's
    thread reads them. ``icon`` is an .ico file; without it the icon is the system's own."""

    def __init__(self, hotkey: Optional[tuple], menu: List[tuple], tip: str = "BuildBible: снимок экрана", icon: str = "") -> None:
        self.hotkey, self.menu, self.tip, self.icon = hotkey, menu, tip, icon
        self.events: "queue.Queue[tuple]" = queue.Queue()
        self.error: Optional[str] = None
        self._ready = threading.Event()
        self._hwnd = None
        self._thread = threading.Thread(target=self._run, daemon=True, name="bb-snip-tray")

    def start(self, timeout: float = 5.0) -> Optional[str]:
        """Returns None when the hotkey is registered, else a message for the person."""
        self._thread.start()
        self._ready.wait(timeout)
        return self.error

    def _run(self) -> None:
        proc_type = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        icon_data = NOTIFYICONDATA()
        icon_data.cbSize = ctypes.sizeof(NOTIFYICONDATA)
        shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATA)]

        def show_menu(hwnd):
            popup = user32.CreatePopupMenu()
            for ident, label in self.menu:
                user32.AppendMenuW(popup, 0, ident, label)
            point = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(point))
            user32.SetForegroundWindow(hwnd)  # otherwise the menu does not close on an outside click
            user32.TrackPopupMenu(popup, 0, point.x, point.y, 0, hwnd, None)
            user32.DestroyMenu(popup)

        def wnd_proc(hwnd, msg, wparam, lparam):
            if msg == WM_HOTKEY:
                self.events.put(("snap", None))
                return 0
            if msg == WM_TRAY and lparam in (WM_RBUTTONUP, WM_LBUTTONUP):
                if lparam == WM_RBUTTONUP:
                    show_menu(hwnd)
                else:
                    self.events.put(("snap", None))
                return 0
            if msg == WM_COMMAND:
                self.events.put(("menu", int(wparam) & 0xFFFF))
                return 0
            if msg == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(icon_data))
                user32.PostQuitMessage(0)
                return 0
            if msg == WM_APP + 2:  # balloon request; text was stored before posting
                icon_data.uFlags = NIF_INFO
                icon_data.szInfoTitle, icon_data.szInfo = self._balloon
                icon_data.dwInfoFlags = 1
                shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(icon_data))
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._proc = proc_type(wnd_proc)  # keep a reference: the callback must outlive this scope
        wc = WNDCLASS()
        wc.lpfnWndProc = ctypes.cast(self._proc, ctypes.c_void_p)
        wc.hInstance = kernel32.GetModuleHandleW(None)
        wc.lpszClassName = f"BuildBibleSnip{os.getpid()}"
        user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASS)]
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                           ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                           wintypes.HANDLE, wintypes.HINSTANCE, wintypes.LPVOID]
        user32.RegisterClassW(ctypes.byref(wc))
        hwnd = user32.CreateWindowExW(0, wc.lpszClassName, "BuildBibleSnip", 0, 0, 0, 0, 0, None, None, wc.hInstance, None)
        self._hwnd = hwnd
        if self.hotkey is not None:
            mods, vk = self.hotkey
            user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
            if not user32.RegisterHotKey(hwnd, 1, mods | 0x4000, vk):  # MOD_NOREPEAT
                code = ctypes.get_last_error()
                self.error = ("Это сочетание клавиш уже занято другой программой. Выбери другое: --hotkey Ctrl+Alt+Shift+S"
                              if code == 1409 else f"Не удалось занять сочетание клавиш (код {code})")
        user32.LoadIconW.restype = wintypes.HICON
        user32.LoadIconW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
        icon_data.hWnd, icon_data.uID = hwnd, 1
        icon_data.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        icon_data.uCallbackMessage = WM_TRAY
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.LoadImageW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int, wintypes.UINT]
        own = user32.LoadImageW(None, self.icon, 1, 0, 0, 0x50) if self.icon else None  # IMAGE_ICON; from a file, default size
        icon_data.hIcon = own or user32.LoadIconW(None, ctypes.c_void_p(32516))  # IDI_INFORMATION
        icon_data.szTip = self.tip[:127]
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(icon_data))
        self._ready.set()
        msg = wintypes.MSG()
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        if self.hotkey is not None:
            user32.UnregisterHotKey(hwnd, 1)

    _balloon = ("", "")

    def balloon(self, title: str, text: str) -> None:
        if self._hwnd:
            self._balloon = (title[:63], text[:255])
            user32.PostMessageW(self._hwnd, WM_APP + 2, 0, 0)

    def stop(self) -> None:
        if self._hwnd:
            user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)
            self._thread.join(2.0)
