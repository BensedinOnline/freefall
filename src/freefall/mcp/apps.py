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


# Everyday names for apps whose program is called something else.
ALIASES = {
    "calculator": "CalculatorApp",
    "calc": "CalculatorApp",
    "word": "WINWORD",
    "excel": "EXCEL",
    "powerpoint": "POWERPNT",
    "outlook": "olk",
    "edge": "msedge",
    "microsoft edge": "msedge",
    "file explorer": "explorer",
    "files": "explorer",
    "settings": "SystemSettings",
    "teams": "ms-teams",
    "terminal": "WindowsTerminal",
    "google chrome": "chrome",
    "paint": "mspaint",
}


def resolve(name: str, windows: list[dict] | None = None) -> str:
    """The program name freefall_attach needs for `name`: an open app's
    executable name matched without case (`notepad` -> Notepad), an everyday
    name (Calculator -> CalculatorApp, Word -> WINWORD), or an app whose
    window title names it. Unknown names come back unchanged."""
    wanted = name.strip().removesuffix(".exe").removesuffix(".EXE")
    low = wanted.lower()
    windows = running() if windows is None else windows
    apps = [w["app"] for w in windows]
    for app in apps:
        if app.lower() == low:
            return app
    alias = ALIASES.get(low)
    if alias:
        for app in apps:
            if app.lower() == alias.lower():
                return app
        return alias
    for w in windows:  # "Brave" when the program is brave; "Spotify Premium" in a title
        if low and low in w["title"].lower() and len(low) >= 4:
            return w["app"]
    return wanted


# Everyday names that are also ordinary words count only after "in", "into",
# "on", "open", "using" or "with" ("in Word", not "a word").
COMMON_WORDS = {"word", "files", "settings", "paint", "terminal", "calc", "teams", "outlook"}
_LEAD = r"(?:in|into|on|open|using|with|v|u)\s+(?:the\s+)?"


def named_app(text: str, windows: list[dict] | None = None) -> str | None:
    """The open app a task names ("draw a santa in Brave" -> brave), when it
    names exactly one: an open program's name, or an everyday name of one
    (Calculator, Word). None when it names none, several, or one that is not
    open (Freefall acts only in open apps)."""
    import re

    windows = running() if windows is None else windows
    apps = {w["app"].lower(): w["app"] for w in windows if w.get("app")}
    found: dict[str, int] = {}
    low = text.lower()
    for name, app in apps.items():
        if len(name) >= 3 and (m := re.search(rf"(?<![\w.]){re.escape(name)}(?![\w])", low)):
            found.setdefault(app, m.start())
    for alias, target in ALIASES.items():
        app = apps.get(target.lower())
        if app is None:
            continue
        lead = _LEAD if alias in COMMON_WORDS else ""
        if m := re.search(rf"(?<![\w.]){lead}{re.escape(alias)}(?![\w])", low):
            found.setdefault(app, m.start())
    return next(iter(found)) if len(found) == 1 else None


def bring_to_front(app: str) -> bool:
    """Put `app`'s window in front (Drive mode sends real keys only while its
    app is in front). Joins the input of the window now in front for a
    moment, which Windows requires before it lets another process take the
    foreground; no key is pressed. True when the app is in front after it."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    mine = [w for w in _windows() if w[1].lower() == app.lower() and not w[3]]
    if not mine:
        return False
    hwnd = mine[0][0]
    fg = user32.GetForegroundWindow()
    if fg == hwnd:
        return True
    me = kernel32.GetCurrentThreadId()
    other = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    joined = bool(other and other != me and user32.AttachThreadInput(me, other, True))
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if joined:
            user32.AttachThreadInput(me, other, False)
    hwnd_t = wintypes.HWND(hwnd)
    return user32.GetForegroundWindow() == hwnd_t.value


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

    child_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumChildWindows.argtypes = [wintypes.HWND, child_proc, wintypes.LPARAM]

    def store_app(frame, frame_pid: int) -> str | None:
        found: list[str] = []

        @child_proc
        def child(hwnd, _):
            cpid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(cpid))
            if cpid.value != frame_pid:
                found.append(exe_of(cpid.value))
                return False
            return True

        user32.EnumChildWindows(frame, child, 0)
        return found[0] if found and found[0] else None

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
        if app.lower() == "applicationframehost":
            # A Store app (Calculator, Settings) draws in a CoreWindow inside
            # this frame; the app is the CoreWindow's process.
            app = store_app(hwnd, pid.value) or ""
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

