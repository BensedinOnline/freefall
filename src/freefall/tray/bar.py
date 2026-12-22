"""The Freefall bar: one floating glass bar for typing or saying a task and
watching it run. States:

- idle: a glowing orb, the task field ("Ask Claude Code to do something…").
- listening: the orb pulses with the voice, captions appear while speaking.
- thinking: turning speech into text.
- working: a spinner around the orb and the current step in words; the mic
  button becomes a stop button. The steps so far open below on demand.
- done / failed: a check or a cross; the answer opens below with Copy, and
  the bar hides by itself a while later unless the pointer is on it.

Drawn on black over Windows 11 acrylic glass (glass.make_glass). Esc hides,
Enter sends, the bar can be dragged anywhere and remembers nothing else.
"""

from __future__ import annotations

import math
import time
import tkinter as tk

from . import glass
from .glass import ACCENT, ACCENT_2, BAD, CHIP, CHIP_HOVER, FONT, FONT_DISPLAY, GOOD, TEXT, TEXT_DIM, blend, round_rect

W = 720  # bar width
H = 68  # bar height without the panel
PAD = 22
ORB_X, ORB_R = 38, 11
MAX_STEPS_SHOWN = 6
PANEL_WRAP = W - 2 * PAD


class Bar:
    def __init__(self, root: tk.Tk, *, on_submit, on_mic, on_stop, on_hide, on_scope_clear):
        self.root = root
        self.on_submit, self.on_mic, self.on_stop = on_submit, on_mic, on_stop
        self.on_hide, self.on_scope_clear = on_hide, on_scope_clear
        self.mode = "idle"
        self.visible = False
        self._level = 0.0
        self._shown_level = 0.0
        self._t0 = time.monotonic()
        self._steps: list[str] = []
        self._answer = ""
        self._notice = ""
        self._panel_open = False
        self._offer: tuple[str, object] | None = None
        self._placeholder = "Ask Freefall to do something…"
        self._placeholder_on = False
        self._scope: str | None = None
        self._drag: tuple[int, int] | None = None
        self._pos: tuple[int, int] | None = None
        self._anim = None

        win = self.win = tk.Toplevel(root)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg="black")
        self.canvas = tk.Canvas(win, width=W, height=H, bg="black", highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.entry = tk.Entry(
            win, bg="black", fg=TEXT, insertbackground=TEXT, relief="flat", bd=0, highlightthickness=0,
            font=(FONT_DISPLAY, 14), selectbackground="#2b3a66", selectforeground=TEXT, disabledbackground="black",
        )
        self._entry_item = self.canvas.create_window(ORB_X + ORB_R + 18, H // 2, anchor="w", window=self.entry,
                                                     width=W - 230, height=30)
        self._build_static()
        self.entry.bind("<Return>", lambda e: self._submit())
        self.entry.bind("<Escape>", lambda e: self.on_hide())
        self.entry.bind("<Key>", self._typing, add="+")
        self.entry.bind("<FocusIn>", lambda e: self._clear_placeholder_if_idle())
        win.bind("<Escape>", lambda e: self.on_hide())
        for seq, fn in (("<ButtonPress-1>", self._drag_start), ("<B1-Motion>", self._drag_move),
                        ("<ButtonRelease-1>", lambda e: setattr(self, "_drag", None))):
            self.canvas.tag_bind("bg", seq, fn)
        self._glass_kind = "none"

    # ------------------------------------------------------------ building
    def _build_static(self) -> None:
        c = self.canvas
        c.create_rectangle(0, 0, W, 2000, fill="black", outline="", tags=("bg",))
        # Orb (redrawn each tick).
        self._orb = [c.create_oval(0, 0, 0, 0, outline="", tags="orb") for _ in range(3)]
        self._spin = c.create_arc(0, 0, 0, 0, start=0, extent=110, style="arc", outline=ACCENT, width=2.5,
                                  state="hidden")
        self._mark = c.create_text(ORB_X, H // 2, text="", fill="black", font=(FONT, 10, "bold"))
        # Headline (working / done), in place of the field.
        self._headline = c.create_text(ORB_X + ORB_R + 20, H // 2, anchor="w", text="", fill=TEXT,
                                       font=(FONT_DISPLAY, 13), width=W - 250, state="hidden", tags=("bg",))
        # Right side: scope chip, details chevron, mic / stop button.
        self._btn_cx = W - 38
        self._btn = c.create_oval(self._btn_cx - 18, H // 2 - 18, self._btn_cx + 18, H // 2 + 18, fill=CHIP,
                                  outline="", tags=("btn",))
        self._btn_icon = c.create_text(self._btn_cx, H // 2, text="🎙", fill=TEXT, font=("Segoe UI Emoji", 12),
                                       tags=("btn",))
        self._ring = c.create_oval(0, 0, 0, 0, outline=BAD, width=2, state="hidden")
        c.tag_bind("btn", "<Button-1>", lambda e: self._button())
        c.tag_bind("btn", "<Enter>", lambda e: c.itemconfig(self._btn, fill=self._btn_fill(hover=True)))
        c.tag_bind("btn", "<Leave>", lambda e: c.itemconfig(self._btn, fill=self._btn_fill()))
        self._chev = c.create_text(W - 76, H // 2, text="⌄", fill=TEXT_DIM, font=(FONT, 14), state="hidden",
                                   tags=("chev",))
        c.tag_bind("chev", "<Button-1>", lambda e: self.toggle_panel())
        self._chip_bg = round_rect(c, 0, 0, 0, 0, 12, fill=CHIP, outline="", state="hidden", tags=("chip",))
        self._chip_text = c.create_text(0, H // 2, anchor="e", text="", fill=TEXT_DIM, font=(FONT, 9),
                                        state="hidden", tags=("chip",))
        c.tag_bind("chip", "<Button-1>", lambda e: self.on_scope_clear())
        # Panel (below the bar).
        self._sep = c.create_line(PAD, H, W - PAD, H, fill="#262b3d", state="hidden")
        self._panel_items: list[int] = []

    def _btn_fill(self, hover: bool = False) -> str:
        if self.mode == "listening":
            return blend(BAD, "#000000", 0.35 if hover else 0.5)
        if self.mode == "working":
            return CHIP_HOVER if hover else CHIP
        return CHIP_HOVER if hover else CHIP

    # ------------------------------------------------------------ showing
    def show(self, focus: bool = True) -> None:
        if not self.visible:
            x, y = self._pos or self._home()
            self.win.geometry(f"{W}x{self._height()}+{x}+{y - 10}")
            self.win.deiconify()
            if self._glass_kind == "none":
                self._glass_kind = glass.make_glass(self.win)
                glass.tool_window(self.win)
                glass.exclude_from_capture(self.win)  # never in Freefall's own screenshots
            self.visible = True
            self._slide(y - 10, y)
            self._tick()
        self.win.lift()
        if focus:
            self.win.focus_force()
            self.entry.focus_set()

    def hide(self) -> None:
        if self.visible:
            self.visible = False
            if getattr(self, "_dragged", False):  # only a place the user chose is kept
                self._pos = (self.win.winfo_x(), self.win.winfo_y())
            self.win.withdraw()

    def _home(self) -> tuple[int, int]:
        left, top, right, bottom = glass.work_area()
        return left + (right - left - W) // 2, top + int((bottom - top) * 0.16)

    def _slide(self, y: int, target: int) -> None:
        if not self.visible:
            return
        y = y + max(1, (target - y) // 2) if y < target else target
        self.win.geometry(f"+{self.win.winfo_x()}+{y}")
        if y < target:
            self.root.after(16, lambda: self._slide(y, target))

    def hovered(self) -> bool:
        if not self.visible:
            return False
        x, y = self.win.winfo_pointerxy()
        wx, wy = self.win.winfo_rootx(), self.win.winfo_rooty()
        return wx <= x < wx + self.win.winfo_width() and wy <= y < wy + self.win.winfo_height()

    # ------------------------------------------------------------ public state
    def set_placeholder(self, text: str) -> None:
        self._placeholder = text
        if self._placeholder_on or not self.entry.get():
            self._show_placeholder()

    def set_scope(self, label: str | None, active: bool = True) -> None:
        """A chip on the right: "in Brave  ✕" while the task is limited to that
        app, "+ Brave" to offer it; None removes it. A click toggles it."""
        self._scope = label
        c = self.canvas
        entry_x = ORB_X + ORB_R + 18
        if not label:
            c.itemconfig("chip", state="hidden")
            c.itemconfig(self._entry_item, width=W - 100 - entry_x)
            c.itemconfig(self._headline, width=W - 100 - entry_x)
            return
        right = W - 100
        c.itemconfig(self._chip_text, text=f"in {label}   ✕" if active else f"+  {label}", state="normal",
                     fill=TEXT if active else TEXT_DIM)
        c.itemconfig(self._chip_bg, fill=CHIP_HOVER if active else CHIP)
        c.coords(self._chip_text, right - 10, H // 2)
        x1, _, x2, _ = c.bbox(self._chip_text)
        c.coords(self._chip_bg, *self._rr(x1 - 10, H // 2 - 12, right, H // 2 + 12))
        c.itemconfig(self._chip_bg, state="normal")
        c.itemconfig(self._entry_item, width=max(120, x1 - 22 - entry_x))
        c.itemconfig(self._headline, width=max(120, x1 - 22 - entry_x))
        c.tag_raise(self._chip_text)

    def _rr(self, x1, y1, x2, y2, r=12):
        r = min(r, (x2 - x1) / 2, (y2 - y1) / 2)
        return [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
                x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]

    def state(self, mode: str, headline: str = "") -> None:
        """idle | listening | thinking | working | done | failed."""
        self.mode = mode
        c = self.canvas
        typing = mode in ("idle", "listening")
        c.itemconfig(self._entry_item, state="normal" if typing else "hidden")
        c.itemconfig(self._headline, state="hidden" if typing else "normal", text=headline)
        c.itemconfig(self._spin, state="normal" if mode in ("working", "thinking") else "hidden")
        c.itemconfig(self._ring, state="normal" if mode == "listening" else "hidden")
        icon = {"working": "■", "listening": "■"}.get(mode, "🎙")
        c.itemconfig(self._btn_icon, text=icon, font=(FONT, 11) if icon == "■" else ("Segoe UI Emoji", 12),
                     fill=TEXT)
        c.itemconfig(self._btn, fill=self._btn_fill())
        c.itemconfig(self._mark, text={"done": "✓", "failed": "✕"}.get(mode, ""))
        if mode == "working":
            self._steps, self._answer, self._notice = [], "", ""
            self._render_panel()
        if mode == "idle":
            self.entry.config(state="normal")
            if not self.entry.get():
                self._show_placeholder()
        if mode == "listening":
            self._clear_placeholder()
            self.entry.config(fg=TEXT)
        c.itemconfig(self._chev, state="normal" if (self._steps or self._answer) and not typing else "hidden")
        self._tick()

    def headline(self, text: str) -> None:
        self.canvas.itemconfig(self._headline, text=text)

    def caption(self, text: str) -> None:
        """Live words while the user speaks."""
        self._clear_placeholder()
        self.entry.delete(0, "end")
        self.entry.insert(0, text)
        self.entry.icursor("end")
        self.entry.xview_moveto(1.0)

    def level(self, value: float) -> None:
        self._level = max(0.0, min(1.0, value))

    def add_step(self, text: str) -> None:
        if self._steps and self._steps[-1] == text:
            return
        self._steps.append(text)
        self.headline(text + "…")
        self.canvas.itemconfig(self._chev, state="normal")
        if self._panel_open:
            self._render_panel()

    def offer(self, label: str, action) -> None:
        """A button under the answer ("Save as replay"); gone with the next task."""
        self._offer = (label, action)
        self._render_panel()

    def answer(self, text: str, ok: bool = True) -> None:
        self._offer = None
        self._answer = text
        self._panel_open = bool(text)
        self.state("done" if ok else "failed", headline=("Done" if ok else "Did not finish"))
        self._render_panel()

    def notice(self, text: str) -> None:
        """A short dim note under the bar (a hint, a problem with the mic)."""
        self._notice = text
        self._panel_open = bool(text) or self._panel_open
        self._render_panel()

    def text(self) -> str:
        return "" if self._placeholder_on else self.entry.get().strip()

    def set_text(self, text: str) -> None:
        self._clear_placeholder()
        self.entry.delete(0, "end")
        self.entry.insert(0, text)
        if not text:
            self._show_placeholder()

    def toggle_panel(self) -> None:
        self._panel_open = not self._panel_open
        self._render_panel()

    # ------------------------------------------------------------ the panel
    def _height(self) -> int:
        if not self._panel_open:
            return H
        bottom = H
        for item in self._panel_items:
            box = self.canvas.bbox(item)
            if box:
                bottom = max(bottom, box[3])
        return bottom + 16

    def _render_panel(self) -> None:
        c = self.canvas
        for item in self._panel_items:
            c.delete(item)
        self._panel_items = []
        if self._panel_open and (self._steps or self._answer or self._notice):
            y = H + 14
            if self._notice:
                item = c.create_text(PAD, y, anchor="nw", text=self._notice, fill=TEXT_DIM, font=(FONT, 10),
                                     width=PANEL_WRAP)
                self._panel_items.append(item)
                y = c.bbox(item)[3] + 10
            steps = self._steps[-MAX_STEPS_SHOWN:]
            if len(self._steps) > len(steps):
                item = c.create_text(PAD + 14, y, anchor="nw", text=f"{len(self._steps) - len(steps)} earlier steps",
                                     fill=blend(TEXT_DIM, "#000000", 0.3), font=(FONT, 9))
                self._panel_items.append(item)
                y = c.bbox(item)[3] + 4
            for i, step in enumerate(steps):
                last = i == len(steps) - 1 and self.mode == "working"
                dot = c.create_oval(PAD + 2, y + 6, PAD + 8, y + 12, outline="",
                                    fill=ACCENT if last else blend(TEXT_DIM, "#000000", 0.2))
                item = c.create_text(PAD + 16, y, anchor="nw", text=step, fill=TEXT if last else TEXT_DIM,
                                     font=(FONT, 10), width=PANEL_WRAP - 16)
                self._panel_items += [dot, item]
                y = c.bbox(item)[3] + 5
            if self._answer:
                y += 6
                item = c.create_text(PAD, y, anchor="nw", text=self._answer, fill=TEXT, font=(FONT, 12),
                                     width=PANEL_WRAP)
                self._panel_items.append(item)
                y = c.bbox(item)[3] + 12
                copy_bg = round_rect(c, W - PAD - 64, y, W - PAD, y + 26, 13, fill=CHIP, outline="",
                                     tags=("copy",))
                copy = c.create_text(W - PAD - 32, y + 13, text="Copy", fill=TEXT_DIM, font=(FONT, 9),
                                     tags=("copy",))
                c.tag_bind("copy", "<Button-1>", lambda e: self._copy())
                self._panel_items += [copy_bg, copy]
                if self._offer:
                    label, action = self._offer
                    text_item = c.create_text(0, y + 13, anchor="e", text=label, fill=TEXT, font=(FONT, 9),
                                              tags=("offer",))
                    x2 = W - PAD - 76
                    c.coords(text_item, x2 - 14, y + 13)
                    x1 = c.bbox(text_item)[0] - 14
                    bg = round_rect(c, x1, y, x2, y + 26, 13, fill=CHIP_HOVER, outline="", tags=("offer",))
                    c.tag_lower(bg, text_item)
                    c.tag_bind("offer", "<Button-1>", lambda e, a=action: self._take_offer(a))
                    self._panel_items += [bg, text_item]
            line = c.create_line(PAD, H, W - PAD, H, fill="#262b3d")
            self._panel_items.append(line)
        height = self._height()
        c.config(height=height)
        if self.visible:
            self.win.geometry(f"{W}x{height}")
        c.itemconfig(self._chev, text="⌃" if self._panel_open else "⌄")

    def _take_offer(self, action) -> None:
        self._offer = None
        action()
        self._render_panel()

    def _copy(self) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(self._answer)
        self.notice("Copied.")

    # ------------------------------------------------------------ input
    def _submit(self) -> None:
        self.on_submit(self.text())

    def _button(self) -> None:
        if self.mode == "working":
            self.on_stop()
        else:
            self.on_mic()

    def _typing(self, event) -> None:
        if self._placeholder_on and event.keysym not in ("Return", "Escape", "Tab"):
            self._clear_placeholder()

    def _show_placeholder(self) -> None:
        self.entry.delete(0, "end")
        self.entry.insert(0, self._placeholder)
        self.entry.config(fg=TEXT_DIM)
        self.entry.icursor(0)
        self._placeholder_on = True

    def _clear_placeholder(self) -> None:
        if self._placeholder_on:
            self.entry.delete(0, "end")
            self.entry.config(fg=TEXT)
            self._placeholder_on = False

    def _clear_placeholder_if_idle(self) -> None:
        if self._placeholder_on:
            self.entry.icursor(0)

    def _drag_start(self, event) -> None:
        self._drag = (event.x_root - self.win.winfo_x(), event.y_root - self.win.winfo_y())

    def _drag_move(self, event) -> None:
        if self._drag:
            self._dragged = True
            self.win.geometry(f"+{event.x_root - self._drag[0]}+{event.y_root - self._drag[1]}")

    def dock(self) -> None:
        """While a task runs: move to the bottom of the screen, out of the way
        of what Freefall clicks (a real click on the bar would hit the bar)."""
        if not self.visible or getattr(self, "_dragged", False):
            return
        left, top, right, bottom = glass.work_area()
        self.win.geometry(f"+{left + (right - left - W) // 2}+{bottom - max(self._height(), 180) - 16}")

    # ------------------------------------------------------------ animation
    def _tick(self) -> None:
        if self._anim is not None:
            self.root.after_cancel(self._anim)
            self._anim = None
        if not self.visible:
            return
        c = self.canvas
        t = time.monotonic() - self._t0
        cy = H // 2
        self._shown_level += (self._level - self._shown_level) * 0.35
        if self.mode == "listening":
            r = ORB_R + 2 + self._shown_level * 9
            colors = (blend(BAD, "#000000", 0.75), blend("#ff8a8a", "#000000", 0.35), "#ffb4b4")
        elif self.mode == "done":
            r, colors = ORB_R, (blend(GOOD, "#000000", 0.7), blend(GOOD, "#000000", 0.25), GOOD)
        elif self.mode == "failed":
            r, colors = ORB_R, (blend(BAD, "#000000", 0.7), blend(BAD, "#000000", 0.25), BAD)
        else:
            breath = 0.5 + 0.5 * math.sin(t * 2.2)
            r = ORB_R + (1.5 * breath if self.mode in ("working", "thinking") else 0.6 * breath)
            colors = (blend(ACCENT, "#000000", 0.72), blend(ACCENT_2, ACCENT, 0.55), blend(ACCENT, "#ffffff", 0.35))
        for item, (scale, color) in zip(self._orb, ((1.9, colors[0]), (1.25, colors[1]), (0.7, colors[2]))):
            rr = r * scale
            c.coords(item, ORB_X - rr, cy - rr, ORB_X + rr, cy + rr)
            c.itemconfig(item, fill=color)
        if self.mode in ("working", "thinking"):
            sr = ORB_R + 9
            c.coords(self._spin, ORB_X - sr, cy - sr, ORB_X + sr, cy + sr)
            c.itemconfig(self._spin, start=(-t * 280) % 360, outline=blend(ACCENT, ACCENT_2, 0.5 + 0.5 * math.sin(t)))
        if self.mode == "listening":
            pr = 18 + 4 * self._shown_level + 3 * (0.5 + 0.5 * math.sin(t * 6))
            c.coords(self._ring, self._btn_cx - pr, cy - pr, self._btn_cx + pr, cy + pr)
            c.itemconfig(self._ring, outline=blend(BAD, "#000000", 0.3 + 0.4 * (0.5 + 0.5 * math.sin(t * 6))))
        c.tag_raise(self._mark)
        animating = self.mode in ("listening", "working", "thinking", "idle")
        if animating:
            self._anim = self.root.after(33, self._tick)
