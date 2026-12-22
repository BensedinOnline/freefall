"""Attach Freefall to one app from an agent's MCP server (Windows).

`freefall_attach` starts a brain for this MCP server alone and a Windows
client that stays connected to it (`freefall-windows --stay --popups`),
bound to one app. The agent then plans: `freefall_observe` shows the app
(screenshot and accessibility elements) and `freefall_act` sends command
lines through the brain's safety gate to that client. Nothing is planned by
a model here, so no model key is needed and nothing leaves this computer.

- The brain gets a fresh owner token and serves this client only; the client
  proves the token before anything is captured. Drive mode needs that owner
  session plus the user's yes in a dialog.
- The user is asked in dialogs: before the first frame (once per set of
  recipients), before Drive, and before every confirmation (sends,
  deletes, payments). Esc twice ends the session at once.
- Detach stops the brain first, so the client ends its session the normal
  way and lets go of any key or button it holds; it is killed only if it
  does not exit.
"""

from __future__ import annotations

import collections
import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

CLIENT_ENV = "FREEFALL_WINDOWS_CLIENT"
MODES = ("background", "drive", "dry-run", "guide")
READY = "staying:"
KEEP_LINES = 200


def client_path() -> str:
    """The Windows client with `--stay`: $FREEFALL_WINDOWS_CLIENT, then
    ~/freefall-enhanced/bin, then freefall-windows on PATH."""
    named = os.environ.get(CLIENT_ENV)
    if named:
        if not Path(named).is_file():
            raise ValueError(f"{CLIENT_ENV} names no file: {named}")
        return named
    home = Path.home() / "freefall-enhanced" / "bin" / "freefall-windows.exe"
    if home.is_file():
        return str(home)
    found = shutil.which("freefall-windows")
    if not found:
        raise ValueError(f"no freefall-windows client found: set {CLIENT_ENV}")
    return found


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _hidden() -> dict:
    """No console window for the brain and the client on Windows."""
    if sys.platform != "win32":
        return {}
    return {"creationflags": subprocess.CREATE_NO_WINDOW}


class Attachment:
    """One brain plus one client bound to one app, owned by this MCP server."""

    def __init__(self, app: str, mode: str):
        if mode not in MODES:
            raise ValueError(f"mode is one of {', '.join(MODES)}")
        if not app.strip():
            raise ValueError("name the app's executable, e.g. Notepad, chrome or EXCEL")
        self.app, self.mode = app.strip(), mode
        self.port = free_port()
        self.url = f"ws://127.0.0.1:{self.port}/v1/session"
        self.lines: collections.deque[str] = collections.deque(maxlen=KEEP_LINES)
        self.ready = threading.Event()
        self.brain: subprocess.Popen | None = None
        self.client: subprocess.Popen | None = None

    # -- start -----------------------------------------------------------

    def start(self, timeout: float = 90.0) -> None:
        """Start the brain, then the client; wait until the client stays
        (the user may be answering the consent dialogs meanwhile)."""
        if sys.platform == "win32":
            from .apps import restore_minimized

            try:
                restore_minimized(self.app)  # Freefall sees and acts only in windows on screen
            except (OSError, ValueError):
                pass
        token = secrets.token_hex(32)
        env = dict(os.environ)
        env.pop("FREEFALL_OWNER_TOKEN", None)
        brain_env = dict(env, FREEFALL_OWNER_TOKEN=token, PYTHONUNBUFFERED="1")
        # fake:demo plans nothing here (the agent sends the lines) and names no
        # hosted service; local: the offline safety checker.
        self.brain = subprocess.Popen(
            [sys.executable, "-I", "-m", "freefall.cli", "serve", "--port", str(self.port),
             "--provider", "fake:demo", "--decider", "local", "--only-named-hosted"],
            env=brain_env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            **_hidden(),
        )
        self._pump(self.brain, "brain")
        self._wait_listening(20.0)
        # Private mode always: the client captures, reads and acts on this one
        # app's windows only.
        args = [client_path(), "--brain", self.url, "--mode", self.mode, "--private", self.app, "--stay", "--popups"]
        client_env = dict(env, FREEFALL_OWNER_TOKEN=token, FREEFALL_OWNER_BRAIN=self.url)
        self.client = subprocess.Popen(
            args,
            env=client_env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            **_hidden(),
        )
        self._pump(self.client, "client")
        deadline = time.monotonic() + timeout
        while not self.ready.wait(0.1):
            if self.client.poll() is not None:
                self.stop()
                raise ValueError(f"Freefall did not attach to {self.app}: {self.reason()}")
            if time.monotonic() > deadline:
                self.stop()
                raise ValueError(f"Freefall did not attach to {self.app} within {timeout:.0f} s: {self.reason()}")

    def _pump(self, proc: subprocess.Popen, who: str) -> None:
        def read():
            for raw in proc.stdout:
                line = raw.rstrip()
                if not line:
                    continue
                self.lines.append(f"{who}: {line}")
                if who == "client" and line.startswith(READY):
                    self.ready.set()

        threading.Thread(target=read, name=f"freefall-{who}-output", daemon=True).start()

    def _wait_listening(self, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.brain.poll() is not None:
                raise ValueError(f"the brain exited: {self.reason()}")
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.2):
                    return
            except OSError:
                time.sleep(0.1)
        self.stop()
        raise ValueError("the brain did not start listening")

    # -- state -----------------------------------------------------------

    def alive(self) -> bool:
        return bool(self.client and self.client.poll() is None and self.brain and self.brain.poll() is None)

    def reason(self) -> str:
        """The last lines that say why something ended (errors first)."""
        # The client's own "error:" line says it in one sentence; the window
        # list it prints after it only explains it.
        stated = [line for line in self.lines if line.startswith("client: error:")]
        if stated:
            first = stated[-1].removeprefix("client: error: ")
            return first.split(" Windows considered")[0]
        recent = list(self.lines)[-12:]
        errors = [line for line in recent if "error" in line.lower() or "refused" in line.lower()]
        return " | ".join(errors[-3:] or recent[-4:]) or "no output"

    def status(self) -> dict:
        return dict(
            app=self.app,
            mode=self.mode,
            attached=self.alive(),
            client_exit=None if self.client is None else self.client.poll(),
            recent=list(self.lines)[-8:],
        )

    # -- stop ------------------------------------------------------------

    def stop(self, ended: bool = False) -> None:
        """Stop the brain; the client then ends its session and lets go of
        held input. `ended`: the brain was already asked to close the session
        (control op "end"), so give the client a moment to exit on its own
        first. Kill whatever is still running after a few seconds."""
        if ended and self.client is not None:
            try:
                self.client.wait(3.0)
            except subprocess.TimeoutExpired:
                pass
        for proc, wait in ((self.brain, 3.0), (self.client, 3.0)):
            if proc is None or proc.poll() is not None:
                continue
            if proc is self.brain:
                proc.terminate()
            try:
                proc.wait(wait)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(2.0)
                except subprocess.TimeoutExpired:
                    pass
