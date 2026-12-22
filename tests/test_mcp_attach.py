"""freefall_attach: argument checks and the client lookup (no process is started)."""

import pytest

from freefall.mcp import attach
from freefall.mcp.attach import Attachment


def test_attach_names_an_app_and_a_known_mode():
    with pytest.raises(ValueError, match="mode is one of"):
        Attachment("Notepad", "turbo")
    with pytest.raises(ValueError, match="executable"):
        Attachment("  ", "background")
    a = Attachment(" Notepad ", "drive")
    assert (a.app, a.mode) == ("Notepad", "drive")
    assert a.url == f"ws://127.0.0.1:{a.port}/v1/session"
    assert not a.alive()


def test_the_client_comes_from_the_env_var_first(tmp_path, monkeypatch):
    exe = tmp_path / "freefall-windows.exe"
    exe.write_bytes(b"")
    monkeypatch.setenv(attach.CLIENT_ENV, str(exe))
    assert attach.client_path() == str(exe)
    monkeypatch.setenv(attach.CLIENT_ENV, str(tmp_path / "missing.exe"))
    with pytest.raises(ValueError, match="names no file"):
        attach.client_path()


def test_without_a_client_attach_says_how_to_name_one(tmp_path, monkeypatch):
    monkeypatch.delenv(attach.CLIENT_ENV, raising=False)
    monkeypatch.setattr(attach.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(attach.shutil, "which", lambda name: None)
    with pytest.raises(ValueError, match=attach.CLIENT_ENV):
        attach.client_path()


def test_reason_prefers_error_lines():
    a = Attachment("Notepad", "background")
    for line in ("client: session s_1", "client: error: drive mode: you did not allow it", "client: bye"):
        a.lines.append(line)
    assert a.reason() == "drive mode: you did not allow it"  # the client's own sentence, without the prefix
    a.stop()  # nothing started: a no-op


def test_reason_leads_with_the_clients_sentence_not_the_window_list():
    a = Attachment("Notepad", "background")
    a.lines.append('client: error: no visible window of an app named "Notepad"; start it first. '
                   "Windows considered (titles can name your files; edit them before sharing this):")
    for n in range(20):
        a.lines.append(f'client:   "window {n}" app.exe (pid {n}): zero size')
    assert a.reason() == 'no visible window of an app named "Notepad"; start it first.'


def test_everyday_app_names_resolve_to_the_program():
    from freefall.mcp.apps import resolve

    windows = [
        {"app": "CalculatorApp", "title": "Calculator"},
        {"app": "Notepad", "title": "agent.log - Notepad"},
        {"app": "brave", "title": "news - Google Search - Brave"},
        {"app": "WINWORD", "title": "Report.docx - Word"},
    ]
    assert resolve("Calculator", windows) == "CalculatorApp"
    assert resolve("notepad.exe", windows) == "Notepad"
    assert resolve("Brave", windows) == "brave"
    assert resolve("word", windows) == "WINWORD"
    assert resolve("excel", windows) == "EXCEL"  # not open: the program name to start and attach
    assert resolve("SomethingElse", windows) == "SomethingElse"
    assert resolve("doc", windows) == "doc"  # too short to match inside a title


def test_attaching_to_the_same_app_again_keeps_the_running_session(monkeypatch):
    import asyncio

    from freefall.mcp import Bridge

    class Alive:
        app, mode = "Notepad", "background"

        def alive(self):
            return True

        def status(self):
            return {"app": self.app, "attached": True, "kept": True}

    b = Bridge()
    b.attached = Alive()
    monkeypatch.setattr("freefall.mcp.apps.running", lambda: [{"app": "Notepad", "title": "x - Notepad"}])
    assert asyncio.run(b.attach("notepad", "background"))["kept"] is True
