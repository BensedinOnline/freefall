"""A Windows tray icon and global hotkeys, with plain ctypes (no extra packages).

`Tray` runs a hidden window on its own thread: it owns the notification-area
icon, registers the hotkeys and shows the right-click menu. Everything the
user does arrives as an event string through `on_event`, from that thread;
the caller hands it to its own UI thread.
"""

from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes as w
from typing import Callable

user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

WM_DESTROY, WM_CLOSE, WM_COMMAND, WM_NULL = 0x0002, 0x0010, 0x0111, 0x0000
WM_HOTKEY, WM_APP = 0x0312, 0x8000
WM_LBUTTONUP, WM_RBUTTONUP = 0x0202, 0x0205
WM_TRAY = WM_APP + 1
WM_NOTIFY_USER = WM_APP + 2  # a balloon queued from another thread
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP, NIF_INFO = 0x1, 0x2, 0x4, 0x10
MF_STRING, MF_CHECKED, MF_SEPARATOR, MF_GRAYED = 0x0, 0x8, 0x800, 0x1
TPM_RIGHTBUTTON, TPM_RETURNCMD = 0x2, 0x100
IMAGE_ICON, LR_LOADFROMFILE, LR_DEFAULTSIZE = 1, 0x10, 0x40
IDI_APPLICATION = 32512

MODS = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}
MOD_NOREPEAT = 0x4000
NAMED_KEYS = {
    "space": 0x20, "enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B,
    "backspace": 0x08, "insert": 0x2D, "delete": 0x2E, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "pause": 0x13, "scrolllock": 0x91,
}


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", w.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
        ("hInstance", w.HINSTANCE), ("hIcon", w.HICON), ("hCursor", w.HANDLE), ("hbrBackground", w.HBRUSH),
        ("lpszMenuName", w.LPCWSTR), ("lpszClassName", w.LPCWSTR),
    ]


class GUID(ctypes.Structure):
    _fields_ = [("Data1", w.DWORD), ("Data2", w.WORD), ("Data3", w.WORD), ("Data4", ctypes.c_ubyte * 8)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", w.DWORD), ("hWnd", w.HWND), ("uID", w.UINT), ("uFlags", w.UINT), ("uCallbackMessage", w.UINT),
        ("hIcon", w.HICON), ("szTip", w.WCHAR * 128), ("dwState", w.DWORD), ("dwStateMask", w.DWORD),
        ("szInfo", w.WCHAR * 256), ("uVersion", w.UINT), ("szInfoTitle", w.WCHAR * 64), ("dwInfoFlags", w.DWORD),
        ("guidItem", GUID), ("hBalloonIcon", w.HICON),
    ]


user32.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_int, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
user32.CreateWindowExW.restype = w.HWND
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
user32.RegisterClassW.restype = w.ATOM
user32.RegisterHotKey.argtypes = [w.HWND, ctypes.c_int, w.UINT, w.UINT]
user32.UnregisterHotKey.argtypes = [w.HWND, ctypes.c_int]
user32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
user32.LoadImageW.argtypes = [w.HINSTANCE, w.LPCWSTR, w.UINT, ctypes.c_int, ctypes.c_int, w.UINT]
user32.LoadImageW.restype = w.HANDLE
user32.LoadIconW.argtypes = [w.HINSTANCE, w.LPVOID]
user32.LoadIconW.restype = w.HICON
user32.CreatePopupMenu.restype = w.HMENU
user32.AppendMenuW.argtypes = [w.HMENU, w.UINT, ctypes.c_size_t, w.LPCWSTR]
user32.TrackPopupMenu.argtypes = [w.HMENU, w.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, w.HWND, w.LPVOID]
user32.DestroyMenu.argtypes = [w.HMENU]
user32.SetForegroundWindow.argtypes = [w.HWND]
user32.DestroyWindow.argtypes = [w.HWND]
user32.RegisterWindowMessageW.argtypes = [w.LPCWSTR]
user32.RegisterWindowMessageW.restype = w.UINT
user32.GetMessageW.argtypes = [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT]
user32.TranslateMessage.argtypes = [ctypes.POINTER(w.MSG)]
user32.DispatchMessageW.argtypes = [ctypes.POINTER(w.MSG)]
shell32.Shell_NotifyIconW.argtypes = [w.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
kernel32.GetModuleHandleW.argtypes = [w.LPCWSTR]
kernel32.GetModuleHandleW.restype = w.HMODULE


user32.GetForegroundWindow.restype = w.HWND
user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
user32.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
kernel32.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
kernel32.OpenProcess.restype = w.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD)]
kernel32.CloseHandle.argtypes = [w.HANDLE]
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
# The desktop and taskbar are not an app to work in.
SHELL_CLASSES = {"Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Progman", "WorkerW", "NotifyIconOverflowWindow"}


user32.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]


last_foreground = 0  # the window in front when a hotkey was pressed (give_focus_back)


def give_focus_back(hwnd: int | None = None) -> bool:
    """Put the window the user was in (before the bar) back in front, and let
    any process take the foreground after it (Freefall's Drive mode needs its
    app in front). Allowed because the bar is in front when it is called."""
    hwnd = hwnd or last_foreground
    try:
        user32.AllowSetForegroundWindow(-1)  # ASFW_ANY
        if hwnd and user32.IsWindow(hwnd):
            return bool(user32.SetForegroundWindow(hwnd))
    except OSError:
        pass
    return False


def foreground_title() -> str:
    """The title of the window in front (for showing which window is meant)."""
    hwnd = user32.GetForegroundWindow()
    buf = ctypes.create_unicode_buffer(256)
    if hwnd:
        user32.GetWindowTextW(hwnd, buf, 256)
    return buf.value.replace("|", "/").strip()


def foreground_app() -> str | None:
    """The executable name (no .exe) of the app in front, or None for the
    desktop, the taskbar or a process this user cannot read."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    cls = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, cls, 64)
    if cls.value in SHELL_CLASSES:
        return None
    pid = w.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = w.DWORD(1024)
        if not kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return None
        name = buf.value.rsplit("\\", 1)[-1]
        return name[:-4] if name.lower().endswith(".exe") else name
    finally:
        kernel32.CloseHandle(h)


CLASS_NAME = "FreefallTray"
ERROR_ALREADY_EXISTS = 183
kernel32.CreateMutexW.argtypes = [w.LPVOID, w.BOOL, w.LPCWSTR]
kernel32.CreateMutexW.restype = w.HANDLE
user32.FindWindowW.argtypes = [w.LPCWSTR, w.LPCWSTR]
user32.FindWindowW.restype = w.HWND
_instance_lock = None


def first_instance(name: str = "Local\\FreefallTray") -> bool:
    """True for the first tray of this user session; a later one should hand
    over to it (`open_running`) and exit, so two trays never fight over the
    hotkeys."""
    global _instance_lock
    _instance_lock = kernel32.CreateMutexW(None, False, name)
    return ctypes.get_last_error() != ERROR_ALREADY_EXISTS


def open_running() -> bool:
    """Ask the running tray to open its task box (as a click on its icon)."""
    hwnd = user32.FindWindowW(CLASS_NAME, None)
    return bool(hwnd) and bool(user32.PostMessageW(hwnd, WM_TRAY, 0, WM_LBUTTONUP))


def parse_hotkey(text: str) -> tuple[int, int]:
    """'ctrl+alt+space' -> (modifiers, virtual key). Raises ValueError."""
    parts = [p.strip().lower() for p in text.replace("-", "+").split("+") if p.strip()]
    if not parts:
        raise ValueError("empty hotkey")
    *mods, key = parts
    m = 0
    for name in mods:
        if name not in MODS:
            raise ValueError(f"unknown modifier {name!r} (use ctrl, alt, shift, win)")
        m |= MODS[name]
    if not m:
        raise ValueError("a global hotkey needs ctrl, alt, shift or win")
    if key in NAMED_KEYS:
        vk = NAMED_KEYS[key]
    elif len(key) == 1 and key.isalnum():
        vk = ord(key.upper())
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x70 + int(key[1:]) - 1
    else:
        raise ValueError(f"unknown key {key!r}")
    return m | MOD_NOREPEAT, vk


class Tray:
    """Tray icon, menu and hotkeys on their own thread.

    `hotkeys` maps an event name to a hotkey ('ctrl+alt+space'). `menu()`
    returns the menu as (event, label, checked) rows, None for a separator; it
    is called each time the menu opens. A left click sends "open". Events go to
    `on_event(name)`; a hotkey sends "<name>|<app in front>" and a hotkey
    that is taken sends "hotkey-taken:<name>".
    """

    def __init__(self, tip: str, icon_path: str | None, hotkeys: dict[str, str],
                 menu: Callable[[], list], on_event: Callable[[str], None]):
        self.tip, self.icon_path, self.hotkeys = tip[:127], icon_path, hotkeys
        self.menu, self.on_event = menu, on_event
        self.hwnd = None
        self.ready = threading.Event()
        self._balloon = ("", "")
        self._proc = WNDPROC(self._wndproc)  # keep a reference: Windows calls it
        self._thread = threading.Thread(target=self._run, name="freefall-tray", daemon=True)

    def start(self) -> None:
        self._thread.start()
        self.ready.wait(5)

    def stop(self) -> None:
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_CLOSE, 0, 0)
        self._thread.join(3)

    def notify(self, title: str, text: str) -> None:
        """A balloon from the tray icon (safe from any thread)."""
        self._balloon = (title[:63], text[:255])
        if self.hwnd:
            user32.PostMessageW(self.hwnd, WM_NOTIFY_USER, 0, 0)

    # -- the tray thread -------------------------------------------------

    def _icon(self):
        if self.icon_path:
            h = user32.LoadImageW(None, self.icon_path, IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE)
            if h:
                return h
        return user32.LoadIconW(None, ctypes.c_void_p(IDI_APPLICATION))

    def _nid(self, flags: int) -> NOTIFYICONDATAW:
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd, nid.uID, nid.uFlags = self.hwnd, 1, flags
        nid.uCallbackMessage = WM_TRAY
        nid.hIcon = self.hicon
        nid.szTip = self.tip
        return nid

    def _add_icon(self) -> None:
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(self._nid(NIF_MESSAGE | NIF_ICON | NIF_TIP)))

    def _run(self) -> None:
        hinst = kernel32.GetModuleHandleW(None)
        cls = WNDCLASSW()
        cls.lpfnWndProc = self._proc
        cls.hInstance = hinst
        cls.lpszClassName = CLASS_NAME
        user32.RegisterClassW(ctypes.byref(cls))
        self.hwnd = user32.CreateWindowExW(0, cls.lpszClassName, "Freefall", 0, 0, 0, 0, 0, None, None, hinst, None)
        self.taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")
        self.hicon = self._icon()
        self._add_icon()
        self._ids = {}
        for i, (name, combo) in enumerate(self.hotkeys.items(), start=1):
            try:
                mods, vk = parse_hotkey(combo)
            except ValueError:
                self.on_event(f"hotkey-taken:{name}")
                continue
            if user32.RegisterHotKey(self.hwnd, i, mods, vk):
                self._ids[i] = name
            else:
                self.on_event(f"hotkey-taken:{name}")
        self.ready.set()
        msg = w.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    def _show_menu(self) -> None:
        rows = self.menu()
        hmenu = user32.CreatePopupMenu()
        events = {}
        for n, row in enumerate(rows, start=1):
            if row is None:
                user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
                continue
            event, label, checked = row
            flags = MF_STRING | (MF_CHECKED if checked else 0) | (MF_GRAYED if event is None else 0)
            user32.AppendMenuW(hmenu, flags, n, label)
            events[n] = event
        pt = w.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        user32.SetForegroundWindow(self.hwnd)  # or the menu does not close on a click elsewhere
        chosen = user32.TrackPopupMenu(hmenu, TPM_RIGHTBUTTON | TPM_RETURNCMD, pt.x, pt.y, 0, self.hwnd, None)
        user32.PostMessageW(self.hwnd, WM_NULL, 0, 0)
        user32.DestroyMenu(hmenu)
        if chosen and events.get(chosen):
            self.on_event(events[chosen])

    def _wndproc(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_HOTKEY and wparam in self._ids:
                # The app in front when the hotkey was pressed: "open|Notepad|test.txt - Notepad".
                app = foreground_app()
                global last_foreground
                last_foreground = user32.GetForegroundWindow() if app else 0
                self.on_event(f"{self._ids[wparam]}|{app or ''}|{foreground_title() if app else ''}")
                return 0
            if msg == WM_TRAY:
                if lparam & 0xFFFF == WM_LBUTTONUP:
                    self.on_event("open")
                elif lparam & 0xFFFF == WM_RBUTTONUP:
                    self._show_menu()
                return 0
            if msg == WM_NOTIFY_USER:
                nid = self._nid(NIF_INFO)
                nid.szInfoTitle, nid.szInfo = self._balloon
                shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
                return 0
            if msg == self.taskbar_created:  # Explorer restarted: the icon is gone
                self._add_icon()
                return 0
            if msg == WM_CLOSE:
                for i in self._ids:
                    user32.UnregisterHotKey(hwnd, i)
                shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(self._nid(0)))
                user32.DestroyWindow(hwnd)
                return 0
            if msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
        except Exception:  # an exception must not cross into Windows
            pass
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)
