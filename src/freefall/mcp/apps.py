"""Which apps are open, and opening one by name (Windows).

For an agent that drives Freefall (`freefall_attach` wants an executable
name): `running()` lists the apps with a visible top-level window, with each
window's title (app text: untrusted), and `open_app` starts an app the way
Win+R does, by a bare name Windows knows (an App Paths registration such as
chrome, msedge, excel, winword, or a program on PATH such as notepad).
"""

from __future__ import annotations

import os
import re
import sys

MAX_TITLE = 120
MAX_WINDOWS = 60
# A bare program name: no folder, no switches, no shell characters.
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,63}$")
# Hosts that draw other apps' windows or the shell itself.
_SKIP = {"applicationframehost", "textinputhost", "shellexperiencehost", "searchhost", "startmenuexperiencehost"}


def running() -> list[dict]:
    """Apps with a visible, titled top-level window: {app, title} with `app`
    the executable name without .exe (what freefall_attach takes), one entry
    per window, at most MAX_WINDOWS; "minimized": true for a minimized one."""
    out = []
    for _, app, title, minimized in _windows():
        entry = {"app": app, "title": title}
        if minimized:
            entry["minimized"] = True
        out.append(entry)
    return out


def restore_minimized(app: str) -> int:
    """When every window of `app` is minimized, restore them without taking
    the focus (Freefall acts only in windows it can see). Returns how many
    were restored; 0 when one is already showing or the app has none."""
    import ctypes

    wins = [(hwnd, minimized) for hwnd, name, _, minimized in _windows() if name.lower() == app.lower()]
    if not wins or not all(minimized for _, minimized in wins):
        return 0
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    sw_shownoactivate = 4
    for hwnd, _ in wins:
        user32.ShowWindow(hwnd, sw_shownoactivate)
    return len(wins)


def _windows() -> list[tuple[int, str, str, bool]]:
    """(hwnd, app, title, minimized) for each visible, titled, unowned
    top-level window, at most MAX_WINDOWS."""
    if sys.platform != "win32":
        raise ValueError("listing apps works on Windows only")
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindow.restype = wintypes.HWND
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.IsIconic.argtypes = [wintypes.HWND]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    query_limited = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION
    gw_owner = 4

    def exe_of(pid: int) -> str:
        h = kernel32.OpenProcess(query_limited, False, pid)
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(len(buf))
            if not kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return ""
            name = os.path.basename(buf.value)
            return name[:-4] if name.lower().endswith(".exe") else name
        finally:
            kernel32.CloseHandle(h)

    out: list[tuple[int, str, str, bool]] = []
    proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    @proc
    def visit(hwnd, _):
        if len(out) >= MAX_WINDOWS:
            return False
        # Top-level app windows only: visible, titled, not owned by another window.
        if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, gw_owner):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        app = exe_of(pid.value)
        if app and app.lower() not in _SKIP and buf.value.strip() not in ("Program Manager",):
            out.append((hwnd, app, buf.value[:MAX_TITLE], bool(user32.IsIconic(hwnd))))
        return True

    user32.EnumWindows(visit, 0)
    return out


def open_app(name: str) -> str:
    """Start an app by a bare name Windows resolves (App Paths, then PATH),
    like Win+R. No folders, arguments or shell characters."""
    if sys.platform != "win32":
        raise ValueError("opening apps works on Windows only")
    name = name.strip()
    if name.lower().endswith(".exe"):
        name = name[:-4]
    if not _NAME.match(name):
        raise ValueError("name one app by its program name, e.g. notepad, chrome, msedge, excel, winword")
    # os.startfile goes through ShellExecute, which resolves App Paths
    # registrations and PATH the way Win+R does; nothing is parsed by a shell.
    try:
        os.startfile(name)  # type: ignore[attr-defined]
    except OSError as exc:
        raise ValueError(f"Windows could not open {name!r}: {exc.strerror or exc}") from exc
    return name

