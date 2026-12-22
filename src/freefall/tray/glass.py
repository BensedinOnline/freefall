"""Windows 11 glass for tk windows: acrylic blur behind a borderless window,
rounded corners, dark mode, and click-through for overlays. Pure ctypes.

tk paints with GDI, whose pixels carry no alpha: on a window with an acrylic
accent, black shows the glass and other colours are added on top of it, so
the window draws on a black background and light text and shapes read well.
"""

from __future__ import annotations

import ctypes
import sys

WINDOWS = sys.platform == "win32"

# Colours of the bar, as drawn on black over the glass (added to it).
TINT = 0x8C1A120E  # AABBGGRR: a deep blue-black, a little over half opaque
TEXT = "#eef0f7"
TEXT_DIM = "#8f95a8"
ACCENT = "#5b8cff"
ACCENT_2 = "#a46bff"
GOOD = "#3ccf8e"
BAD = "#ff6b6b"
CHIP = "#1c2030"
CHIP_HOVER = "#2a3045"
FONT = "Segoe UI Variable Text"
FONT_DISPLAY = "Segoe UI Variable Display"


class _Accent(ctypes.Structure):
    _fields_ = [("AccentState", ctypes.c_int), ("AccentFlags", ctypes.c_int),
                ("GradientColor", ctypes.c_uint), ("AnimationId", ctypes.c_int)]


class _WCAData(ctypes.Structure):
    _fields_ = [("Attribute", ctypes.c_int), ("Data", ctypes.c_void_p), ("SizeOfData", ctypes.c_size_t)]


class _Margins(ctypes.Structure):
    _fields_ = [("l", ctypes.c_int), ("r", ctypes.c_int), ("t", ctypes.c_int), ("b", ctypes.c_int)]


def hwnd_of(win) -> int:
    """The top-level window handle of a tk Toplevel or Tk."""
    win.update_idletasks()
    return ctypes.windll.user32.GetParent(win.winfo_id()) or win.winfo_id()


def _dwm_int(hwnd: int, attribute: int, value: int) -> bool:
    v = ctypes.c_int(value)
    return ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attribute, ctypes.byref(v), 4) == 0


def make_glass(win, tint: int = TINT, corners: bool = True) -> str:
    """Put acrylic glass behind `win` (drawn on black). Returns what it used:
    "acrylic", "backdrop" (Windows 11 system backdrop), or "none" (not
    Windows, or neither worked: the window stays solid black)."""
    if not WINDOWS:
        return "none"
    try:
        hwnd = hwnd_of(win)
        _dwm_int(hwnd, 20, 1)  # DWMWA_USE_IMMERSIVE_DARK_MODE
        if corners:
            _dwm_int(hwnd, 33, 2)  # DWMWA_WINDOW_CORNER_PREFERENCE: round
        accent = _Accent(4, 2, tint, 0)  # ACCENT_ENABLE_ACRYLICBLURBEHIND, tint from GradientColor
        data = _WCAData(19, ctypes.cast(ctypes.pointer(accent), ctypes.c_void_p), ctypes.sizeof(accent))
        if ctypes.windll.user32.SetWindowCompositionAttribute(hwnd, ctypes.byref(data)):
            return "acrylic"
        ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(hwnd, ctypes.byref(_Margins(-1, -1, -1, -1)))
        if _dwm_int(hwnd, 38, 3):  # DWMWA_SYSTEMBACKDROP_TYPE: transient (acrylic)
            return "backdrop"
    except (OSError, AttributeError):
        pass
    return "none"


GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOPMOST = 0x00000008


def click_through(win) -> None:
    """Let mouse clicks pass through `win` to whatever is under it, keep it
    out of the taskbar and Alt+Tab, and never let it take focus (overlays)."""
    if not WINDOWS:
        return
    user32 = ctypes.windll.user32
    hwnd = hwnd_of(win)
    get = user32.GetWindowLongPtrW if hasattr(user32, "GetWindowLongPtrW") else user32.GetWindowLongW
    set_ = user32.SetWindowLongPtrW if hasattr(user32, "SetWindowLongPtrW") else user32.SetWindowLongW
    get.restype = ctypes.c_ssize_t
    set_.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
    style = get(hwnd, GWL_EXSTYLE)
    set_(hwnd, GWL_EXSTYLE, style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)


def tool_window(win) -> None:
    """Keep `win` out of the taskbar and Alt+Tab (the bar)."""
    if not WINDOWS:
        return
    user32 = ctypes.windll.user32
    hwnd = hwnd_of(win)
    get = user32.GetWindowLongPtrW if hasattr(user32, "GetWindowLongPtrW") else user32.GetWindowLongW
    set_ = user32.SetWindowLongPtrW if hasattr(user32, "SetWindowLongPtrW") else user32.SetWindowLongW
    get.restype = ctypes.c_ssize_t
    set_.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
    set_(hwnd, GWL_EXSTYLE, get(hwnd, GWL_EXSTYLE) | WS_EX_TOOLWINDOW)


def work_area() -> tuple[int, int, int, int]:
    """The primary screen minus the taskbar: (left, top, right, bottom)."""
    if WINDOWS:
        from ctypes import wintypes

        r = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0):  # SPI_GETWORKAREA
            return r.left, r.top, r.right, r.bottom
    return 0, 0, 1920, 1040


def blend(c1: str, c2: str, t: float) -> str:
    """Mix two #rrggbb colours, t from 0 (c1) to 1 (c2)."""
    t = max(0.0, min(1.0, t))
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02x}" for x, y in zip(a, b))


def round_rect(canvas, x1, y1, x2, y2, r, **kw):
    """A rounded rectangle on a tk Canvas (a smoothed polygon)."""
    r = max(0, min(r, (x2 - x1) / 2, (y2 - y1) / 2))
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(pts, smooth=True, splinesteps=12, **kw)


def exclude_from_capture(win) -> bool:
    """Keep `win` out of screenshots and screen sharing (Freefall's own
    capture included), so the bar and the overlay never reach the model and
    never cover what it reads. Windows 10 2004 and later."""
    if not WINDOWS:
        return False
    try:
        return bool(ctypes.windll.user32.SetWindowDisplayAffinity(hwnd_of(win), 0x11))  # WDA_EXCLUDEFROMCAPTURE
    except (OSError, AttributeError):
        return False
