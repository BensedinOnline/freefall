"""`freefall tray`: a tray icon and hotkeys that open a box to type or say a task.

- Ctrl+Alt+Space (or a click on the tray icon) opens the Freefall bar; type
  the task and press Enter. Ctrl+Alt+V opens it and listens: speak, and it
  ends by itself after a pause and sends the words a moment later (a key
  first lets you edit them). Saying "stop" during that task stops it.
- The task goes to `freefall ask`: your Claude Code drives Freefall (engine
  "claude"), or Freefall's own planner runs on your ChatGPT plan through the
  Codex CLI (engine "chatgpt"). Pick the engine in the tray menu.
- The bar shows each step and then the answer; ■ stops the task. Freefall's own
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

from ..config import load_config
from . import shortcut, steps, voice
from .bar import Bar
from .win import Tray, first_instance, give_focus_back, open_running

DEFAULT_HOTKEY = "ctrl+alt+space"
DEFAULT_VOICE_HOTKEY = "ctrl+alt+v"
ENGINES = {"claude": "Claude Code", "chatgpt": "ChatGPT plan (Codex)"}
MODELS = [("", "Default (your Claude Code setting)"), ("sonnet", "Sonnet: faster"), ("haiku", "Haiku: fastest")]
def is_own_app(app: str) -> bool:
    """The task box itself (python.exe, python3.13.exe, pythonw.exe, freefall.exe)."""
    name = app.lower()
    return name.startswith("python") or name in {"py", "pyw", "freefall"}


AUTO_HIDE_MS = 10_000
UPDATE_EVERY_S = 24 * 3600
AUTO_SEND_MS = 1500  # after speaking, the words are sent this long later unless a key is pressed
IDLE_CLOSE_S = 15 * 60  # the warm Claude Code session closes after this long without a task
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


def drive_file() -> Path:
    """Where the Windows client keeps the apps Drive mode may use without
    asking (popup.rs DriveMemory): beside its screen consent."""
    return Path(os.environ.get("USERPROFILE") or Path.home()) / ".freefall" / "drive-allowed.txt"


def remembered_drive() -> list[str]:
    try:
        return [x.strip() for x in drive_file().read_text(encoding="utf-8").splitlines() if x.strip()]
    except OSError:
        return []


def forget_drive() -> list[str]:
    apps = remembered_drive()
    try:
        drive_file().unlink()
    except FileNotFoundError:
        pass
    return apps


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


class WarmTask:
    """A Claude Code task in the tray's warm session (ask.WarmClaude): no
    start-up per task, the app stays attached, follow-ups keep context."""

    def __init__(self, warm, task: str, lines: "queue.Queue[tuple[str, str]]", app: str | None = None):
        self.warm, self.lines = warm, lines
        self.task = f"In {app}: {task}" if app else task
        self._done = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        try:
            code = self.warm.run(self.task, lambda line: self.lines.put(("line", line)))
        except Exception as exc:  # the tray must survive a broken session
            self.lines.put(("line", f"error: {exc}"))
            code = 1
        self._done.set()
        self.lines.put(("exit", str(code)))

    def running(self) -> bool:
        return not self._done.is_set()

    def stop(self) -> None:
        if self.running():
            self.warm.stop()  # ends the session; the next task starts a new one


class ReplayTask:
    """A recorded task run again without a model (freefall.replay). Same
    interface as Task; it reports exit "0" when every step ran, "3" when an
    element was missing (the tray then hands the task to the agent)."""

    def __init__(self, routine: dict, lines: "queue.Queue[tuple[str, str]]"):
        self.routine, self.lines = routine, lines
        self._done = threading.Event()
        self._stop = threading.Event()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self) -> None:
        import asyncio

        from ..mcp import Bridge
        from ..replay import replay

        say = lambda line: self.lines.put(("line", line))  # noqa: E731
        code = "1"
        try:
            ok = asyncio.run(replay(self.routine, Bridge(), say))
            code = "0" if ok else "3"
            if ok:
                say(f"claude: Replayed in {self.routine['app']}, without a model.")
        except Exception as exc:  # the tray must survive a broken replay
            say(f"error: the replay failed: {exc}")
        self._done.set()
        self.lines.put(("exit", code))

    def running(self) -> bool:
        return not self._done.is_set()

    def stop(self) -> None:
        pass  # each step is short; Esc twice stops Freefall itself at once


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
        self.settings.setdefault("listen_for_stop", True)
        save_settings(self.data_dir, self.settings)

        self.events: queue.Queue = queue.Queue()
        self.lines: queue.Queue[tuple[str, str]] = queue.Queue()
        self.task: Task | WarmTask | None = None
        self.warm = None  # the warm Claude Code session, started by the first task
        self.recorder = voice.Recorder()
        self.recorder.device = self.settings.get("microphone") or None
        self.live = voice.LiveVoice(self.recorder, self.config, lambda kind, value: self.events.put(("voice", kind, value)))
        self.stop_recorder = voice.Recorder()
        self.stop_recorder.device = self.recorder.device
        self.stop_listener = voice.StopListener(self.stop_recorder, self.config, lambda: self.events.put("voice-stop"))
        self.app_in_front: str | None = None
        self.title_in_front = ""
        self.scoped = False
        self._send_after_voice = False
        self._auto_send = None  # the pending send after speaking (cancelled by a key)
        self._last_say = ""
        self._by_voice = False
        self._task_text = ""
        self._task_started = 0.0
        self._recording: dict | None = None  # the last finished task's steps, for "again"
        self._fallback_text = ""  # what the agent does when a replay cannot
        self._update = None  # git_update.Status of the last check

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("Freefall")
        self.bar = Bar(
            self.root,
            on_submit=self.submit,
            on_mic=self.toggle_voice,
            on_stop=self.stop_task,
            on_hide=self.hide_box,
            on_scope_clear=self.toggle_scope,
        )
        self.bar.entry.bind("<Key>", lambda e: self._cancel_auto_send(), add="+")
        self.icon_path = make_icon(self.data_dir)
        self.tray = Tray(
            tip="Freefall: " + self.settings["hotkey"].title() + " to ask",
            icon_path=self.icon_path,
            hotkeys={"open": self.settings["hotkey"], "voice": self.settings["voice_hotkey"]},
            menu=self._menu,
            on_event=self.events.put,
        )

    # -- the bar -------------------------------------------------------------

    def busy(self) -> bool:
        return self.task is not None and self.task.running()

    def open_box(self, listen: bool = False, app: str | None = None, title: str = "") -> None:
        if app and not is_own_app(app):  # the bar itself in front: keep the app from before
            if app != self.app_in_front:
                # ChatGPT engine: on, so only that app is shared with the planner.
                # Claude Code finds the right app itself: offered, not on.
                self.scoped = self.settings["engine"] == "chatgpt"
            self.app_in_front, self.title_in_front = app, title
        elif app == "":
            self.app_in_front, self.title_in_front = None, ""
        engine = self.settings["engine"]
        self.bar.set_placeholder(f"Ask {ENGINES[engine]} to do something…")
        self._show_scope()
        if not self.busy() and self.bar.mode not in ("listening", "thinking"):
            self.bar.state("idle")
        self.bar.show(focus=True)
        if listen and not self.live.listening and not self.busy():
            self.toggle_voice()

    def _show_scope(self) -> None:
        if not self.app_in_front:
            self.bar.set_scope(None)
        else:
            self.bar.set_scope(self.app_in_front, active=self.scoped)

    def toggle_scope(self) -> None:
        self.scoped = not self.scoped
        self._show_scope()

    def hide_box(self) -> None:
        self._cancel_auto_send()
        if self.live.listening:
            self.live.cancel()
            self.bar.state("idle")
        self.bar.hide()

    # -- voice ---------------------------------------------------------------

    def toggle_voice(self) -> None:
        if self.busy():
            return
        if self.live.listening:
            self.live.stop()  # the final text arrives as an event
            self.bar.state("thinking", "Turning speech into text…")
            return
        self._cancel_auto_send()
        try:
            self.live.start()
        except Exception as exc:
            self.bar.notice(f"The microphone did not start: {exc}")
            return
        self.bar.set_text("")
        self.bar.state("listening")
        self.bar.notice("")
        self._show_level()

    def _show_level(self) -> None:
        if self.live.listening:
            self.bar.level(min(1.0, self.recorder.level * 4))
            self.root.after(50, self._show_level)
        else:
            self.bar.level(0.0)

    def _voice_event(self, kind: str, value) -> None:
        if kind == "partial":
            if self.bar.mode == "listening":
                self.bar.caption(value)
            return
        self.bar.state("idle")
        if kind == "final":
            self.bar.set_text(value)
            if value and not self.busy():
                self.bar.notice("Sending… press any key to edit first.")
                self._auto_send = self.root.after(AUTO_SEND_MS, lambda: self._send_spoken(value))
            elif not value:
                self.bar.notice(f"No words came through from {self._mic_name()}. Try again, or pick the "
                                "microphone you speak into in the tray menu.")
        elif kind == "quiet":
            self.bar.notice(f"I heard nothing: {self._mic_name()} stayed silent. Pick the microphone you speak "
                            "into in the tray menu (right-click the Freefall icon).")
        elif kind == "error":
            self.bar.notice(str(value))

    def _send_spoken(self, text: str) -> None:
        self._auto_send = None
        if self.bar.text() == text and not self.busy():
            self._by_voice = True
            self.submit(text)

    def _cancel_auto_send(self) -> None:
        if self._auto_send is not None:
            self.root.after_cancel(self._auto_send)
            self._auto_send = None
            self.bar.notice("")

    def _mic_name(self) -> str:
        return self.recorder.device or voice.default_microphone()

    # -- running a task -------------------------------------------------------

    def submit(self, text: str | None = None) -> None:
        if self.live.listening:  # Enter while listening: finish speaking, then it sends
            self.toggle_voice()
            return
        self._cancel_auto_send()
        text = (text if text is not None else self.bar.text()).strip()
        if not text:
            return
        if self.busy():
            self.bar.notice("A task is still running: the ■ button stops it.")
            return
        self.bar.set_text("")
        from .. import replay

        routine = None
        if replay.is_again(text) and self._recording:
            routine, self._fallback_text = self._recording, self._task_text
        elif (saved := replay.find_routine(self.data_dir, text)) is not None:
            routine, self._fallback_text = saved, text
        if routine is not None:
            self.start_replay(routine)
            return
        self.start_task(text, self.app_in_front if self.scoped else None)

    def start_replay(self, routine: dict) -> None:
        self._last_say = ""
        self.bar.state("working", "Replaying…")
        self.bar.notice("Replaying the recorded steps, without a model.")
        self.bar.show(focus=False)
        self.bar.dock()
        if self.warm is not None and self.warm.alive():
            # One app at a time: the warm session lets go of its app first.
            old, self.warm = self.warm, None
            old.close()
        self.task = ReplayTask(routine, self.lines)

    def start_task(self, text: str, app: str | None = None) -> None:
        import time

        engine = self.settings["engine"]
        self._last_say = ""
        self._task_text, self._task_started = text, time.time()
        self.bar.state("working", "Starting…")
        self.bar.notice("")
        self.bar.show(focus=False)
        self.bar.dock()
        give_focus_back()  # the app the user was in, not the bar, takes the keys
        try:
            if engine == "claude":
                from ..ask import WarmClaude

                if self.warm is None:
                    self.warm = WarmClaude(config=self.config, model=self.settings.get("model") or None)
                self.task = WarmTask(self.warm, text, self.lines, app)
            else:
                if app is None:
                    # No scope chip, but the task names an open app ("draw a
                    # santa in Brave"): bind the task to it, so Freefall sees
                    # and drives only that app and Drive asks for it alone
                    # (an answer the client can remember), not the screen.
                    from ..mcp.apps import named_app

                    named = named_app(text)
                    app = None if named is None or is_own_app(named) else named
                self.task = Task(text, engine, self.lines, app)
        except OSError as exc:
            self.bar.answer(f"Could not start: {exc}", ok=False)
            return
        if self._by_voice and self.settings.get("listen_for_stop", True):
            try:
                self.stop_listener.start()
                self.bar.notice('Say "stop" to stop it.')
            except Exception:
                pass
        self._by_voice = False

    def stop_task(self) -> None:
        if self.busy():
            self.bar.add_step("Stopping")
            self.task.stop()

    def _task_line(self, line: str) -> None:
        described = steps.describe(line)
        if described is None:
            return
        kind, text = described
        if kind == "step":
            self.bar.add_step(text)
        elif kind == "say":
            self._last_say = text
        elif kind == "error":
            self.bar.add_step("⚠ " + _short(text, 90))
            self._last_error = text

    def _task_done(self, code: str) -> None:
        if self.stop_listener.running:
            self.stop_listener.stop()
        if code == "3" and self._fallback_text:  # a replay could not find a step: the agent does it
            text, self._fallback_text = self._fallback_text, ""
            self.start_task(text, None)
            self.bar.notice("The screen changed since it was recorded: Claude Code does it instead.")
            return
        ok = code == "0"
        text = self._last_say or ("Done." if ok else getattr(self, "_last_error", "") or "It did not finish.")
        self._last_error = ""
        self.bar.answer(text, ok=ok)
        if ok and isinstance(self.task, (Task, WarmTask)):
            from .. import replay

            self._recording = replay.last_recording(self.data_dir, since=self._task_started)
            if self._recording:
                task_text = self._task_text
                self.bar.offer("Save as replay", lambda: self._save_replay(task_text))
        if not self.bar.visible or not self.bar.hovered():
            self.tray.notify("Freefall: done" if ok else "Freefall: did not finish", _short(text, 200))
        task = self.task
        self.root.after(AUTO_HIDE_MS if ok else AUTO_HIDE_MS * 3, lambda: self._auto_hide(task))

    def _save_replay(self, text: str) -> None:
        from .. import replay

        if self._recording:
            replay.save_routine(self.data_dir, text, self._recording)
            self.bar.notice(f'Saved. Type "{_short(text, 50)}" (or say "again" now) to run it instantly.')

    def _auto_hide(self, task) -> None:
        """Hide the bar after a task finished, unless another task started,
        the user is typing in it, or the pointer is over it (reading)."""
        if task is not self.task or self.bar.mode not in ("done", "failed"):
            return
        if self.bar.hovered():
            self.root.after(AUTO_HIDE_MS // 2, lambda: self._auto_hide(task))
            return
        self.bar.hide()

    # -- the tray menu ---------------------------------------------------------

    def _menu(self) -> list:
        engine = self.settings["engine"]
        running = self.busy()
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
            (None, "Claude Code model:", False),
            *[("model:" + key, "   " + label, (self.settings.get("model") or "") == key) for key, label in MODELS],
            None,
            ("update-now", f"Update now ({self._update.behind} new)", False) if self._update_ready()
            else ("update-check", "Check for updates", False),
            ("startup", "Start with Windows", shortcut.starts_with_windows()),
            ("listen-stop", 'Listen for "stop" during spoken tasks', bool(self.settings.get("listen_for_stop", True))),
            ("forget-drive", "Forget Drive permissions" + (f" ({', '.join(remembered_drive())})"
                                                           if remembered_drive() else ""), False)
            if remembered_drive() else (None, "Forget Drive permissions (none kept)", False),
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
                event = self.events.get_nowait()
                if isinstance(event, tuple):
                    self._voice_event(event[1], event[2])
                else:
                    self._event(event)
        except queue.Empty:
            pass
        try:
            while True:
                kind, value = self.lines.get_nowait()
                if kind == "line":
                    self._task_line(value)
                else:
                    self._task_done(value)
        except queue.Empty:
            pass
        self.root.after(80, self._poll)

    def _event(self, event: str) -> None:
        name, app, title = event, None, ""
        if not event.startswith(("voice-", "hotkey-", "mic:", "model:", "update-")) and "|" in event:
            name, app, title = (event.split("|", 2) + ["", ""])[:3]
        if name == "open":
            self.open_box(app=app, title=title)
        elif name == "voice":
            self.open_box(listen=True, app=app, title=title)
        elif event == "show-progress":
            self.bar.show(focus=False)
        elif event == "stop":
            self.stop_task()
        elif event == "voice-stop":
            if self.busy():
                self.stop_task()
                self.bar.notice('Stopped: you said "stop".')
        elif event.startswith("engine:"):
            self.settings["engine"] = event.split(":", 1)[1]
            save_settings(self.data_dir, self.settings)
        elif event.startswith("model:"):
            self.settings["model"] = event[6:]
            save_settings(self.data_dir, self.settings)
            if self.warm is not None:  # the next task starts a session on the new model
                old, self.warm = self.warm, None
                threading.Thread(target=old.close, daemon=True).start()
        elif event == "listen-stop":
            self.settings["listen_for_stop"] = not self.settings.get("listen_for_stop", True)
            save_settings(self.data_dir, self.settings)
        elif event.startswith("mic:"):
            self.recorder.device = event[4:] or None
            self.stop_recorder.device = self.recorder.device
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
        elif event == "forget-drive":
            apps = forget_drive()
            self.tray.notify("Freefall", f"Drive mode asks again in {', '.join(apps)}." if apps else "Nothing kept.")
        elif event == "update-check":
            self.check_updates(quiet=False)
        elif event == "update-now":
            self.apply_update()
        elif event.startswith("update-result:"):
            self._update_result(event.split(":", 1)[1])
        elif event == "quit":
            self.quit()
        elif event.startswith("hotkey-taken:"):
            name = event.split(":", 1)[1]
            combo = self.settings["hotkey" if name == "open" else "voice_hotkey"]
            self.tray.notify("Freefall", f"{combo} is used by another app. Start with --hotkey to pick another.")

    # -- updates ---------------------------------------------------------------

    def _update_ready(self) -> bool:
        return getattr(self, "_update", None) is not None and self._update.available

    def check_updates(self, quiet: bool = True) -> None:
        """Fetch the branch this checkout follows (git_update) on a worker
        thread. Quiet: say something only when there is an update."""
        from .. import git_update

        def work():
            self._update = git_update.check()
            self.settings["update_checked"] = __import__("time").time()
            save_settings(self.data_dir, self.settings)
            if self._update.error:
                if not quiet:
                    self.events.put("update-result:Could not check for updates: " + self._update.error)
            elif self._update.available:
                n = self._update.behind
                self.events.put(f"update-result:An update is ready ({n} new change{'s' if n != 1 else ''}). "
                                "Tray menu: Update now.")
            elif not quiet:
                self.events.put("update-result:Freefall is up to date.")

        threading.Thread(target=work, daemon=True).start()

    def apply_update(self) -> None:
        if self.busy():
            self.tray.notify("Freefall", "A task is running: update after it ends.")
            return
        from .. import git_update

        self.tray.notify("Freefall", "Updating…")

        def work():
            try:
                report = git_update.apply()
                self.events.put("update-result:restart:" + report)
            except RuntimeError as exc:
                self.events.put(f"update-result:The update did not finish: {exc}")

        threading.Thread(target=work, daemon=True).start()

    def _update_result(self, message: str) -> None:
        restart = message.startswith("restart:")
        message = message.removeprefix("restart:")
        self.tray.notify("Freefall", message + (" Restarting the tray…" if restart else ""))
        if restart:
            self._update = None
            self.root.after(1500, self.restart)

    def restart(self) -> None:
        """Start a new tray on the updated code once this one has quit."""
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        exe = str(pythonw if pythonw.exists() else sys.executable)
        command = f"Start-Sleep -Seconds 2; & '{exe}' -I -X utf8 -m freefall.cli tray"
        subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", command],
                         creationflags=NO_WINDOW | getattr(subprocess, "DETACHED_PROCESS", 0), close_fds=True)
        self.quit()

    def _microphones(self) -> list[str]:
        try:
            return voice.microphones()
        except Exception:
            return []

    def _close_idle_session(self) -> None:
        """Close the warm session after a while without tasks (it holds an app
        attachment and a Claude Code process)."""
        busy = self.task is not None and self.task.running()
        if self.warm is not None and not busy and self.warm.alive():
            import time

            if time.monotonic() - self.warm.last_used > IDLE_CLOSE_S:
                threading.Thread(target=self.warm.close, daemon=True).start()
        self.root.after(30_000, self._close_idle_session)

    def quit(self) -> None:
        if self.task is not None:
            self.task.stop()
        if self.warm is not None:
            self.warm.close()
        self.tray.stop()
        self.root.destroy()

    def run(self) -> int:
        self.tray.start()
        threading.Thread(target=voice.warm_up, args=(self.config,), daemon=True).start()
        self.tray.notify("Freefall is in the tray", f"{self.settings['hotkey'].title()} to ask, "
                         f"{self.settings['voice_hotkey'].title()} to speak.")
        self.root.after(100, self._poll)
        self.root.after(30_000, self._close_idle_session)
        import time

        if time.time() - float(self.settings.get("update_checked") or 0) > UPDATE_EVERY_S:
            self.root.after(20_000, self.check_updates)  # once a day, quietly, after start-up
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
