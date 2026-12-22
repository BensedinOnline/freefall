"""freefall tray: hotkeys, the command a task runs, settings, the icon, and voice."""

import struct
import sys

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the tray runs on Windows")


def test_hotkeys_parse_and_bad_ones_are_refused():
    from freefall.tray.win import MOD_NOREPEAT, parse_hotkey

    assert parse_hotkey("ctrl+alt+space") == (0x2 | 0x1 | MOD_NOREPEAT, 0x20)
    assert parse_hotkey("Win+Shift+F") == (0x8 | 0x4 | MOD_NOREPEAT, ord("F"))
    assert parse_hotkey("ctrl-alt-f9") == (0x2 | 0x1 | MOD_NOREPEAT, 0x78)
    for bad in ("", "space", "ctrl+", "hyper+a", "ctrl+f25", "ctrl+nope"):
        with pytest.raises(ValueError):
            parse_hotkey(bad)


def test_a_task_runs_freefall_ask_scoped_to_the_app_in_front():
    from freefall.tray.app import task_argv

    a = task_argv("write -h in it", "chatgpt", "Notepad")
    assert a[0] == sys.executable and a[1:7] == ["-I", "-X", "utf8", "-m", "freefall.cli", "ask"]
    assert a[a.index("--engine") + 1] == "chatgpt" and a[a.index("--app") + 1] == "Notepad"
    assert a[-2:] == ["--", "write -h in it"]  # a task that starts like an option stays the task
    c = task_argv("add a line", "claude", "Notepad")
    assert "--app" not in c and c[-1] == "In Notepad: add a line"
    assert task_argv("x", "claude")[-1] == "x"


def test_settings_survive_a_restart_and_bad_files_are_ignored(tmp_path):
    from freefall.tray.app import load_settings, save_settings, settings_path

    assert load_settings(str(tmp_path)) == {}
    save_settings(str(tmp_path), {"engine": "chatgpt"})
    assert load_settings(str(tmp_path)) == {"engine": "chatgpt"}
    settings_path(str(tmp_path)).write_text("[1, 2", encoding="utf-8")
    assert load_settings(str(tmp_path)) == {}


def test_the_icon_is_a_real_ico(tmp_path):
    from freefall.tray.app import make_icon

    path = make_icon(str(tmp_path))
    data = open(path, "rb").read()
    reserved, kind, count = struct.unpack("<HHH", data[:6])
    assert (reserved, kind) == (0, 1) and count >= 3


def test_voice_uses_the_configured_speech_to_text_and_explains_a_missing_one(monkeypatch):
    from freefall.tray import voice

    class Cfg:
        stt = "fake:open notepad and write hello"
        stt_language = ""

    pcm = b"\x00\x01" * 16000 * 2  # two seconds
    assert voice.transcribe(pcm, 16000, Cfg()) == "open notepad and write hello"
    assert voice.transcribe(b"\x00\x00" * 100, 16000, Cfg()) == ""  # a click, not speech

    class NoKey:
        stt = "openai:gpt-4o-mini-transcribe"
        stt_language = ""

        def api_key(self, vendor):
            return None

        def base_url(self, vendor):
            return "https://api.openai.com/v1"

    with pytest.raises(RuntimeError, match="parakeet:v3"):
        voice.transcribe(pcm, 16000, NoKey())


def test_the_app_in_front_is_named_without_exe():
    from freefall.tray.win import foreground_app

    app = foreground_app()
    assert app is None or (app and not app.lower().endswith(".exe") and "\\" not in app)


def test_the_task_box_itself_is_not_the_app_to_work_in():
    from freefall.tray.app import is_own_app

    assert is_own_app("python3.13") and is_own_app("pythonw") and is_own_app("freefall")
    assert not is_own_app("Notepad") and not is_own_app("claude")


def test_only_the_first_tray_runs():
    import uuid

    from freefall.tray.win import first_instance

    name = f"Local\\FreefallTrayTest-{uuid.uuid4().hex}"
    assert first_instance(name) is True
    assert first_instance(name) is False  # a second tray hands over to the first


def test_warming_up_a_hosted_speech_to_text_does_nothing():
    from freefall.tray import voice

    class Cfg:
        stt = "openai:gpt-4o-mini-transcribe"

    voice.warm_up(Cfg())  # no key, no network, no error


def test_the_shortcut_starts_the_tray_without_a_console(tmp_path):
    import subprocess

    from freefall.tray import shortcut

    path = shortcut.create(tmp_path, None)
    target = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{path}'); $s.TargetPath + '|' + $s.Arguments"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    exe, args = target.split("|")
    assert exe.lower().endswith("pythonw.exe") and args == "-I -m freefall.cli tray"


def test_levels_and_microphones():
    import array

    from freefall.tray import voice

    assert voice.level(b"") == 0
    assert voice.level(array.array("h", [0, 100, -16384, 50]).tobytes()) == 0.5
    mics = voice.microphones()
    assert all(isinstance(m, str) and "Sound Mapper" not in m for m in mics)
    assert voice.device_index(None) is None and voice.device_index("") is None
    if mics:
        assert voice.device_index(mics[0]) is not None
        assert voice.device_index(mics[0] + " (a longer name than MME keeps)") is not None
    assert voice.device_index("no such microphone at all") is None


def test_a_task_prints_any_language_through_the_pipe():
    """The tray reads `freefall ask` through a pipe: text in any language
    (here Slovenian) must come through, not crash on the ANSI code page."""
    import subprocess

    text = "Novice: \u010crni vrh, \u017ei\u010dni \u0161port"
    out = subprocess.run([sys.executable, "-I", "-X", "utf8", "-c", f"print({text!r})"], capture_output=True)
    assert out.returncode == 0 and out.stdout.decode("utf-8").strip() == text


def test_drive_permissions_can_be_listed_and_forgotten(tmp_path, monkeypatch):
    from freefall.tray import app

    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert app.remembered_drive() == []
    (tmp_path / ".freefall").mkdir()
    (tmp_path / ".freefall" / "drive-allowed.txt").write_text("brave\ncalculatorapp\n")
    assert app.remembered_drive() == ["brave", "calculatorapp"]
    assert app.forget_drive() == ["brave", "calculatorapp"]
    assert app.remembered_drive() == [] and app.forget_drive() == []
