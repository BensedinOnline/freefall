"""`freefall tray`: a tray icon and hotkeys that open a box to type or say a task.

- Ctrl+Alt+Space (or a click on the tray icon) opens the task box; type the
  task and press Enter. Ctrl+Alt+V opens it and starts listening at once;
  press Enter (or the mic button) when you are done speaking.
- The task goes to `freefall ask`: your Claude Code drives Freefall (engine
  "claude"), or Freefall's own planner runs on your ChatGPT plan through the
  Codex CLI (engine "chatgpt"). Pick the engine in the tray menu.
- A small window shows the progress; Stop ends the task. Freefall's own
  dialogs (sharing the screen, Drive, confirmations) still ask you, and Esc
  twice stops Freefall at once.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import ttk

from ..config import load_config
from . import shortcut, voice
from .win import Tray, first_instance, open_running

DEFAULT_HOTKEY = "ctrl+alt+space"
DEFAULT_VOICE_HOTKEY = "ctrl+alt+v"
ENGINES = {"claude": "Claude Code", "chatgpt": "ChatGPT plan (Codex)"}
def is_own_app(app: str) -> bool:
    """The task box itself (python.exe, python3.13.exe, pythonw.exe, freefall.exe)."""
    name = app.lower()
    return name.startswith("python") or name in {"py", "pyw", "freefall"}
AUTO_HIDE_MS = 10_000
QUIET = 0.02  # a recording whose loudest moment stays under this heard no voice
NO_WINDOW = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


# --------------------------------------------------------------- settings
def settings_path(data_dir: str) -> Path:
    return Path(data_dir) / "tray.json"


def load_settings(data_dir: str) -> dict:
    try:
        data = json.loads(settings_path(data_dir).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(data_dir: str, settings: dict) -> None:
    path = settings_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=2), encoding="utf-8")


def task_argv(task: str, engine: str, app: str | None = None) -> list[str]:
    """The command that does one task: `freefall ask` in this Python. With
    `app`, the planner sees and acts in that app's windows only (chatgpt), or
    Claude Code is told which app to work in (claude)."""
    # -X utf8: -I ignores PYTHONIOENCODING, and the output pipe would be the
    # ANSI code page, which cannot hold every character an app shows.
    argv = [sys.executable, "-I", "-X", "utf8", "-m", "freefall.cli", "ask", "--engine", engine]
    if app and engine == "chatgpt":
        argv += ["--app", app]
    elif app:
        task = f"In {app}: {task}"
    return argv + ["--", task]


def make_icon(data_dir: str) -> str | None:
    """A small round Freefall mark as an .ico in the data folder."""
    try:
        from PIL import Image, ImageDraw

        path = Path(data_dir) / "tray.ico"
        path.parent.mkdir(parents=True, exist_ok=True)
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((2, 2, 62, 62), fill=(32, 96, 224, 255))
        d.polygon([(32, 50), (16, 26), (26, 26), (26, 12), (38, 12), (38, 26), (48, 26)], fill="white")
        img.save(path, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64)])
        return str(path)
    except Exception:
        return None


def _short(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


# --------------------------------------------------------------- the task
class Task:
    """One running `freefall ask`, its output going to `lines`."""

    def __init__(self, task: str, engine: str, lines: "queue.Queue[tuple[str, str]]", app: str | None = None):
        self.task, self.engine, self.lines = task, engine, lines
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1")
        self.proc = subprocess.Popen(
            task_argv(task, engine, app),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            creationflags=NO_WINDOW,
        )
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        for raw in self.proc.stdout:
            if raw.strip():
                self.lines.put(("line", raw.rstrip()))
        self.lines.put(("exit", str(self.proc.wait())))

    def running(self) -> bool:
        return self.proc.poll() is None

    def stop(self) -> None:
        """End the task and everything it started (Claude Code, the MCP
        server, the brain and the client)."""
        if not self.running():
            return
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(self.proc.pid)],
                       capture_output=True, creationflags=NO_WINDOW)


# --------------------------------------------------------------- the app
class App:
    def __init__(self, hotkey: str | None = None, engine: str | None = None):
        self.config = load_config()
        self.data_dir = self.config.data_dir
        self.settings = load_settings(self.data_dir)
        if engine:
            self.settings["engine"] = engine
        if hotkey:
            self.settings["hotkey"] = hotkey
        self.settings.setdefault("engine", "claude")
        self.settings.setdefault("hotkey", DEFAULT_HOTKEY)
        self.settings.setdefault("voice_hotkey", DEFAULT_VOICE_HOTKEY)
        save_settings(self.data_dir, self.settings)

        self.events: queue.Queue[str] = queue.Queue()
        self.lines: queue.Queue[tuple[str, str]] = queue.Queue()
        self.task: Task | None = None
        self.recorder = voice.Recorder()
        self.recorder.device = self.settings.get("microphone") or None
        self.app_in_front: str | None = None
        self.title_in_front = ""

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("Freefall")
        self._build_box()
        self._build_progress()
        self.icon_path = make_icon(self.data_dir)
        self.tray = Tray(
            tip="Freefall: " + self.settings["hotkey"].title() + " to ask",
            icon_path=self.icon_path,
            hotkeys={"open": self.settings["hotkey"], "voice": self.settings["voice_hotkey"]},
            menu=self._menu,
            on_event=self.events.put,
        )

    # -- windows -----------------------------------------------------------

    def _build_box(self) -> None:
        box = self.box = tk.Toplevel(self.root)
        box.withdraw()
        box.title("Freefall")
        box.attributes("-topmost", True)
        box.resizable(False, False)
        box.protocol("WM_DELETE_WINDOW", self.hide_box)
        frame = ttk.Frame(box, padding=12)
        frame.pack(fill="both", expand=True)
        self.engine_label = ttk.Label(frame, foreground="#555")
        self.engine_label.grid(row=0, column=0, columnspan=3, sticky="w")
        self.entry = ttk.Entry(frame, width=58, font=("Segoe UI", 13))
        self.entry.grid(row=1, column=0, sticky="we", pady=(6, 0))
        self.mic = ttk.Button(frame, text="🎤", width=3, command=self.toggle_voice)
        self.mic.grid(row=1, column=1, padx=(6, 0), pady=(6, 0))
        ttk.Button(frame, text="Go", width=5, command=self.submit).grid(row=1, column=2, padx=(6, 0), pady=(6, 0))
        self.scope = tk.BooleanVar(value=True)
        self.scope_check = ttk.Checkbutton(frame, variable=self.scope)
        self.scope_check.grid(row=2, column=0, columnspan=3, sticky="w", pady=(6, 0))
        self.hint = ttk.Label(frame, foreground="#555", wraplength=560, justify="left")
        self.hint.grid(row=3, column=0, columnspan=3, sticky="w", pady=(6, 0))
        self.entry.bind("<Return>", lambda e: self.submit())
        box.bind("<Escape>", lambda e: self.hide_box())

    def _build_progress(self) -> None:
        win = self.progress = tk.Toplevel(self.root)
        win.withdraw()
        win.title("Freefall")
        win.attributes("-topmost", True)
        win.protocol("WM_DELETE_WINDOW", win.withdraw)
        self.status = ttk.Label(win, padding=(10, 8, 10, 0), font=("Segoe UI", 10, "bold"), wraplength=440)
        self.status.pack(fill="x")
        self.log = tk.Text(win, width=64, height=14, wrap="word", font=("Consolas", 9), relief="flat",
                           background="#f6f6f6", state="disabled")
        self.log.pack(fill="both", expand=True, padx=10, pady=6)
        bar = ttk.Frame(win, padding=(10, 0, 10, 10))
        bar.pack(fill="x")
        self.stop_button = ttk.Button(bar, text="Stop", command=self.stop_task)
        self.stop_button.pack(side="right")
        ttk.Button(bar, text="Hide", command=win.withdraw).pack(side="right", padx=6)

    def _place(self, win: tk.Toplevel, where: str) -> None:
        win.update_idletasks()
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        ww, wh = win.winfo_reqwidth(), win.winfo_reqheight()
        if where == "top":
            x, y = (sw - ww) // 2, sh // 4
        else:  # bottom right, above the taskbar
            x, y = sw - ww - 24, sh - wh - 72
        win.geometry(f"+{x}+{y}")

    # -- the task box --------------------------------------------------------

    def open_box(self, listen: bool = False, app: str | None = None, title: str = "") -> None:
        if app and not is_own_app(app):  # the box itself in front: keep the app from before
            self.app_in_front, self.title_in_front = app, title
        elif app == "":
            self.app_in_front, self.title_in_front = None, ""
        engine = self.settings["engine"]
        if self.app_in_front:
            what = "Share and act only" if engine == "chatgpt" else "Work only"
            window = _short(self.title_in_front, 60)
            self.scope_check.config(text=f"{what} in {self.app_in_front}" + (f" ({window})" if window else ""))
            # ChatGPT engine: on, so only that app is shared with the planner.
            # Claude Code finds the right app itself.
            self.scope.set(engine == "chatgpt")
            self.scope_check.grid()
        else:
            self.scope_check.grid_remove()
        busy = self.task is not None and self.task.running()
        self.engine_label.config(text=f"Ask {ENGINES[engine]} to do something on this PC"
                                 + ("  (a task is running)" if busy else ""))
        self.hint.config(text="Enter: go    Esc: close    🎤 or Ctrl+Alt+V: speak")
        self._place(self.box, "top")
        self.box.deiconify()
        self.box.lift()
        self.box.focus_force()
        self.entry.focus_set()
        if listen and not self.recorder.recording:
            self.toggle_voice()

    def hide_box(self) -> None:
        if self.recorder.recording:
            self.recorder.stop()
            self.mic.config(text="🎤")
        self.box.withdraw()

    def toggle_voice(self) -> None:
        if not self.recorder.recording:
            try:
                self.recorder.start()
            except Exception as exc:
                self.hint.config(text=f"The microphone did not start: {exc}")
                return
            self.mic.config(text="■")
            self._show_level()
            return
        pcm = self.recorder.stop()
        peak = self.recorder.peak
        self.mic.config(text="…")
        self.hint.config(text="Turning speech into text…")

        def work():
            try:
                text = voice.transcribe(pcm, self.recorder.rate, self.config)
                if not text and peak < QUIET:
                    text = ""
                    self.events.put(f"voice-quiet:{peak:.3f}")
                    return
                self.events.put("voice-text:" + text)
            except RuntimeError as exc:
                self.events.put("voice-error:" + str(exc))

        threading.Thread(target=work, daemon=True).start()

    def _mic_name(self) -> str:
        return self.recorder.device or voice.default_microphone()

    def _show_level(self) -> None:
        """A live level bar while listening, so a silent mic shows at once."""
        if not self.recorder.recording:
            return
        bars = int(min(1.0, self.recorder.level * 4) * 20)
        self.hint.config(text=f"Listening on {self._mic_name()}  {'█' * bars}{'·' * (20 - bars)}\n"
                         "Press Enter or ■ when you are done. Not moving? Pick the mic in the tray menu.")
        self.root.after(100, self._show_level)

    def submit(self) -> None:
        if self.recorder.recording:  # Enter while listening: finish speaking first
            self._submit_after_voice = True
            self.toggle_voice()
            return
        text = self.entry.get().strip()
        if not text:
            return
        if self.task is not None and self.task.running():
            self.hint.config(text="A task is still running: stop it first (the Freefall window, Stop).")
            return
        self.entry.delete(0, "end")
        self.hide_box()
        self.start_task(text, self.app_in_front if self.scope.get() else None)

    # -- running a task -------------------------------------------------------

    def start_task(self, text: str, app: str | None = None) -> None:
        engine = self.settings["engine"]
        self._set_log("")
        self.status.config(text=f"{ENGINES[engine]}{' in ' + app if app else ''}: {text}")
        self.stop_button.state(["!disabled"])
        self._place(self.progress, "bottom")
        self.progress.deiconify()
        try:
            self.task = Task(text, engine, self.lines, app)
        except OSError as exc:
            self._append(f"Could not start: {exc}")

    def stop_task(self) -> None:
        if self.task is not None and self.task.running():
            self._append("Stopping…")
            self.task.stop()

    def _auto_hide(self, task) -> None:
        """Hide the progress window after a task finished, unless another
        task started or the pointer is over it (the user is reading it)."""
        if task is not self.task:
            return
        x, y = self.progress.winfo_pointerxy()
        if self.progress.winfo_containing(x, y) is not None:
            self.root.after(AUTO_HIDE_MS // 2, lambda: self._auto_hide(task))
            return
        self.progress.withdraw()

    def _set_log(self, text: str) -> None:
        self.log.config(state="normal")
        self.log.delete("1.0", "end")
        self.log.insert("end", text)
        self.log.config(state="disabled")

    def _append(self, line: str) -> None:
        self.log.config(state="normal")
        self.log.insert("end", line + "\n")
        self.log.see("end")
        self.log.config(state="disabled")

    # -- the tray menu ---------------------------------------------------------

    def _menu(self) -> list:
        engine = self.settings["engine"]
        running = self.task is not None and self.task.running()
        return [
            ("open", f"Ask…\t{self.settings['hotkey'].title()}", False),
            ("voice", f"Speak…\t{self.settings['voice_hotkey'].title()}", False),
            ("show-progress", "Show the last task", False),
            ("stop", "Stop the task", False) if running else (None, "Stop the task", False),
            None,
            (None, "Who does the task:", False),
            ("engine:claude", "   " + ENGINES["claude"], engine == "claude"),
            ("engine:chatgpt", "   " + ENGINES["chatgpt"], engine == "chatgpt"),
            None,
            ("startup", "Start with Windows", shortcut.starts_with_windows()),
            None,
            (None, "Microphone:", False),
            ("mic:", "   Windows default (" + _short(voice.default_microphone(), 40) + ")", not self.recorder.device),
            *[("mic:" + name, "   " + name, self.recorder.device == name) for name in self._microphones()],
            ("quit", "Quit Freefall tray", False),
        ]

    # -- events from the tray thread and the workers ----------------------------

    def _poll(self) -> None:
        try:
            while True:
                self._event(self.events.get_nowait())
        except queue.Empty:
            pass
        try:
            while True:
                kind, value = self.lines.get_nowait()
                if kind == "line":
                    self._append(value)
                else:
                    ok = value == "0"
                    self.status.config(text=("Done: " if ok else "Stopped: ") + self.status.cget("text").split(": ", 1)[-1])
                    self.stop_button.state(["disabled"])
                    last = self.log.get("end-2l", "end-1c").strip()
                    self.tray.notify("Freefall: done" if ok else "Freefall: did not finish", last or "")
                    if ok:  # a finished task gets out of the way; a failed one stays to be read
                        task = self.task
                        self.root.after(AUTO_HIDE_MS, lambda: self._auto_hide(task))
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    def _event(self, event: str) -> None:
        name, app, title = event, None, ""
        if not event.startswith(("voice-", "hotkey-", "mic:")) and "|" in event:
            name, app, title = (event.split("|", 2) + ["", ""])[:3]
        if name == "open":
            self.open_box(app=app, title=title)
        elif name == "voice":
            self.open_box(listen=True, app=app, title=title)
        elif event == "show-progress":
            self._place(self.progress, "bottom")
            self.progress.deiconify()
        elif event == "stop":
            self.stop_task()
        elif event.startswith("engine:"):
            self.settings["engine"] = event.split(":", 1)[1]
            save_settings(self.data_dir, self.settings)
        elif event.startswith("mic:"):
            self.recorder.device = event[4:] or None
            self.settings["microphone"] = self.recorder.device or ""
            save_settings(self.data_dir, self.settings)
            self.tray.notify("Freefall", f"Listening on {self._mic_name()}.")
        elif event == "startup":
            on = not shortcut.starts_with_windows()
            try:
                shortcut.set_start_with_windows(on, self.icon_path)
                self.tray.notify("Freefall", "Starts with Windows." if on else "No longer starts with Windows.")
            except (OSError, subprocess.SubprocessError) as exc:
                self.tray.notify("Freefall", f"Could not change it: {exc}")
        elif event == "quit":
            self.quit()
        elif event.startswith("hotkey-taken:"):
            name = event.split(":", 1)[1]
            combo = self.settings["hotkey" if name == "open" else "voice_hotkey"]
            self.tray.notify("Freefall", f"{combo} is used by another app. Start with --hotkey to pick another.")
        elif event.startswith("voice-text:"):
            text = event.split(":", 1)[1]
            self.mic.config(text="🎤")
            if text:
                current = self.entry.get().strip()
                self.entry.delete(0, "end")
                self.entry.insert(0, (current + " " + text).strip())
            self.hint.config(text="" if text else f"No words came through from {self._mic_name()}. Try again, "
                             "or pick the microphone you speak into in the tray menu.")
            if getattr(self, "_submit_after_voice", False):
                self._submit_after_voice = False
                if text:
                    self.submit()
        elif event.startswith("voice-quiet:"):
            self._submit_after_voice = False
            self.mic.config(text="🎤")
            self.hint.config(text=f"I heard nothing: {self._mic_name()} stayed silent. "
                             "Pick the microphone you speak into in the tray menu (right-click the icon).")
        elif event.startswith("voice-error:"):
            self._submit_after_voice = False
            self.mic.config(text="🎤")
            self.hint.config(text=event.split(":", 1)[1])

    def _microphones(self) -> list[str]:
        try:
            return voice.microphones()
        except Exception:
            return []

    def quit(self) -> None:
        if self.task is not None:
            self.task.stop()
        self.tray.stop()
        self.root.destroy()

    def run(self) -> int:
        self.tray.start()
        threading.Thread(target=voice.warm_up, args=(self.config,), daemon=True).start()
        self.tray.notify("Freefall is in the tray", f"{self.settings['hotkey'].title()} to ask, "
                         f"{self.settings['voice_hotkey'].title()} to speak.")
        self.root.after(100, self._poll)
        try:
            self.root.mainloop()
        except KeyboardInterrupt:
            self.quit()
        return 0


def main(hotkey: str | None = None, engine: str | None = None) -> int:
    if not first_instance():
        # A tray is already running: open its box instead of starting another.
        if open_running():
            return 0
        print("Freefall tray is already running.", file=sys.stderr)
        return 1
    return App(hotkey=hotkey, engine=engine).run()
