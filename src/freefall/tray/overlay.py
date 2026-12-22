"""On-screen marks for what Freefall is about to do: a glowing ring around the
element an act line uses, with its name, for a second or so. The user sees a
wrong target before or as it is used.

The overlay never takes focus, lets every click through, and is left out of
screen capture, so Freefall's own screenshots never show it. It runs its own
tk loop on a daemon thread, so the MCP server (which has no window) can use it.
"""

from __future__ import annotations

import queue
import re
import sys
import threading
import time

from . import glass

RING = 26  # radius around an element's centre, in pixels
SHOW_S = 1.4
_ELEMENT = re.compile(r'^#(\d+)\s+(\S+)(?:\s+"((?:[^"\\]|\\.)*)")?.*?@(-?\d+),(-?\d+)')
_TARGET = re.compile(r'^\s*(press|type|focus)\s+#(\d+)|^\s*(click|double)\s+(-?\d+)\s+(-?\d+)')


def element_table(lines: list[str]) -> dict[int, tuple[str, str, int, int]]:
    """`#N role "name" @x,y` lines -> {N: (role, name, x, y)}."""
    out = {}
    for line in lines or []:
        m = _ELEMENT.match(line.strip())
        if m:
            out[int(m.group(1))] = (m.group(2), (m.group(3) or "").replace('\\"', '"'), int(m.group(4)), int(m.group(5)))
    return out


def target(line: str, table: dict) -> tuple[int, int, str] | None:
    """(x, y, label) in frame pixels for the element or point a line uses."""
    m = _TARGET.match(line)
    if not m:
        return None
    if m.group(1):
        el = table.get(int(m.group(2)))
        if not el:
            return None
        role, name, x, y = el
        verb = {"press": "Press", "type": "Type into", "focus": "Go to"}[m.group(1)]
        return x, y, f"{verb} {name or role}"
    return int(m.group(4)), int(m.group(5)), "Double-click" if m.group(3) == "double" else "Click"


def to_screen(x: float, y: float, frame_w: int, frame_h: int, screen: list[float]) -> tuple[int, int]:
    sx, sy, sw, sh = screen
    return round(sx + x * sw / max(1, frame_w)), round(sy + y * sh / max(1, frame_h))


class Overlay:
    """mark(x, y, label) in global screen pixels; safe from any thread."""

    def __init__(self):
        self._q: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self.enabled = sys.platform == "win32"

    def mark(self, x: int, y: int, label: str = "") -> None:
        if not self.enabled:
            return
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, name="freefall-overlay", daemon=True)
            self._thread.start()
        self._q.put((x, y, label))

    def _run(self) -> None:
        try:
            import tkinter as tk

            try:
                import ctypes

                ctypes.windll.shcore.SetProcessDpiAwareness(2)  # screen pixels, as the capture reports them
            except (OSError, AttributeError):
                pass
            root = tk.Tk()
        except Exception:
            self.enabled = False
            return
        key = "#010203"
        root.withdraw()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.configure(bg=key)
        root.attributes("-transparentcolor", key)
        w, h = 2 * RING + 360, 2 * RING + 40
        canvas = tk.Canvas(root, width=w, height=h, bg=key, highlightthickness=0)
        canvas.pack()
        state = {"until": 0.0, "t0": 0.0, "shown": False, "styled": False}

        def draw(t: float) -> None:
            canvas.delete("all")
            cx, cy = RING + 6, RING + 6
            grow = min(1.0, t / 0.18)
            fade = 1.0 if t < SHOW_S - 0.35 else max(0.0, (SHOW_S - t) / 0.35)
            r = RING * (0.6 + 0.4 * grow)
            for i, width in enumerate((7, 3)):
                color = glass.blend(key, glass.ACCENT if i else glass.ACCENT_2, (0.45 if i == 0 else 1.0) * fade)
                canvas.create_oval(cx - r, cy - r, cx + r, cy + r, outline=color, width=width)
            if state.get("label") and fade > 0.05:
                tx = cx + RING + 10
                text = canvas.create_text(tx + 10, cy, anchor="w", text=state["label"], font=(glass.FONT, 10),
                                          fill=glass.blend(key, "#ffffff", fade))
                x1, y1, x2, y2 = canvas.bbox(text)
                pill = glass.round_rect(canvas, x1 - 10, y1 - 5, x2 + 10, y2 + 5, 12,
                                        fill=glass.blend(key, "#151a2b", fade), outline="")
                canvas.tag_lower(pill, text)

        def tick() -> None:
            try:
                while True:
                    x, y, label = self._q.get_nowait()
                    state.update(label=label[:60], t0=time.monotonic(), until=time.monotonic() + SHOW_S)
                    root.geometry(f"{w}x{h}+{x - RING - 6}+{y - RING - 6}")
                    if not state["shown"]:
                        root.deiconify()
                        state["shown"] = True
                    if not state["styled"]:
                        glass.click_through(root)
                        glass.exclude_from_capture(root)
                        state["styled"] = True
                    root.lift()
            except queue.Empty:
                pass
            now = time.monotonic()
            if state["shown"]:
                if now >= state["until"]:
                    root.withdraw()
                    state["shown"] = False
                else:
                    draw(now - state["t0"])
            root.after(16 if state["shown"] else 60, tick)

        root.after(10, tick)
        root.mainloop()


_overlay: Overlay | None = None


def shared() -> Overlay:
    global _overlay
    if _overlay is None:
        _overlay = Overlay()
    return _overlay
