"""Run one task with Freefall's own planner on Windows (`freefall ask --engine chatgpt`).

Starts a brain for this task alone, planning with a provider (by default
`chatgpt:`, the user's own Codex CLI on their ChatGPT plan), and a Windows
client that does the task in Drive mode and then ends. The user answers the
client's dialogs: sharing the screen, Drive, and each confirmation. Esc twice
stops it.

Like `freefall_attach`, the brain gets a fresh owner token (Drive needs an
owner session) and listens on a free loopback port.
"""

from __future__ import annotations

import os
import secrets
import socket
import subprocess
import sys
import threading
import time
from typing import Callable, TextIO

from .mcp.attach import _hidden, client_path, free_port

DEFAULT_PROVIDER = "chatgpt:"


def _say(out: TextIO | None) -> Callable[[str], None]:
    out = out or sys.stdout

    def say(line: str) -> None:
        print(line, file=out, flush=True)

    return say


def brain_argv(port: int, provider: str) -> list[str]:
    return [
        sys.executable, "-I", "-m", "freefall.cli", "serve", "--port", str(port),
        "--provider", provider, "--decider", "local", "--only-named-hosted",
    ]


def client_argv(client: str, url: str, task: str, seconds: int, app: str | None = None) -> list[str]:
    argv = [client, "--brain", url, "--text", task, "--mode", "drive", "--popups", "--seconds", str(seconds)]
    if app:
        argv += ["--private", app]
    return argv


def _wait_listening(brain: subprocess.Popen, port: int, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if brain.poll() is not None:
            return False
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def run(
    task: str,
    provider: str = DEFAULT_PROVIDER,
    minutes: float = 10,
    out: TextIO | None = None,
    app: str | None = None,
    client: str | None = None,
) -> int:
    """Do `task` with the planner; print progress. 0 done, 1 failed, 2 could not start."""
    say = _say(out)
    task = task.strip()
    if not task:
        say("Say what to do.")
        return 2
    try:
        client = client or client_path()
    except ValueError as exc:
        say(f"Freefall's Windows client is missing ({exc}). Run scripts\\install-enhanced.ps1.")
        return 2
    port = free_port()
    url = f"ws://127.0.0.1:{port}/v1/session"
    token = secrets.token_hex(32)
    env = {k: v for k, v in os.environ.items() if k not in ("FREEFALL_OWNER_TOKEN", "FREEFALL_OWNER_BRAIN")}
    env["PYTHONIOENCODING"] = "utf-8"
    brain_log: list[str] = []
    brain = subprocess.Popen(
        brain_argv(port, provider),
        env=dict(env, FREEFALL_OWNER_TOKEN=token, PYTHONUNBUFFERED="1"),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        **_hidden(),
    )

    def keep_brain_lines():
        for raw in brain.stdout:
            line = raw.rstrip()
            if line:
                brain_log.append(line)
                del brain_log[:-40]

    threading.Thread(target=keep_brain_lines, daemon=True).start()
    proc = None
    try:
        if not _wait_listening(brain, port, 30):
            say("Freefall's planner did not start: " + (" | ".join(brain_log[-3:]) or "no output"))
            return 2
        say(f"Planning with {provider}; answer Freefall's dialogs (Esc twice stops it).")
        seconds = max(30, int(minutes * 60))
        proc = subprocess.Popen(
            client_argv(client, url, task, seconds, app),
            env=dict(env, FREEFALL_OWNER_TOKEN=token, FREEFALL_OWNER_BRAIN=url),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            **_hidden(),
        )
        for raw in proc.stdout:
            line = raw.rstrip()
            if line:
                say(line)
        code = proc.wait()
        if code != 0:
            errors = [x for x in brain_log if "error" in x.lower() or "codex" in x.lower()]
            if errors:
                say("planner: " + errors[-1])
        return 0 if code == 0 else 1
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
        brain.terminate()
        try:
            brain.wait(5)
        except subprocess.TimeoutExpired:
            brain.kill()
