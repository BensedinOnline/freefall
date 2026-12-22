"""freefall ask: the claude CLI lookup, the locked-down argv, progress lines, and one run with a stand-in CLI."""

import io
import json
import sys
import textwrap
from pathlib import Path

import pytest

from freefall import ask
from freefall.mcp import apps


def test_argv_locks_claude_code_to_freefalls_tools():
    a = ask.argv("C:/x/claude.exe", model="sonnet", python="C:/py/python.exe")
    assert a[:2] == ["C:/x/claude.exe", "-p"]
    assert "--strict-mcp-config" in a and a[a.index("--permission-mode") + 1] == "dontAsk"
    cfg = json.loads(a[a.index("--mcp-config") + 1])
    assert list(cfg["mcpServers"]) == ["freefall"]
    assert cfg["mcpServers"]["freefall"]["args"] == ["-I", "-m", "freefall.cli", "mcp"]
    # The list options come last, so nothing after them is taken as a tool name.
    assert a[-4:] == ["--allowedTools", "mcp__freefall", "--tools", ""]
    assert a[a.index("--model") + 1] == "sonnet"
    assert "Never type passwords" in a[a.index("--append-system-prompt") + 1]


@pytest.mark.skipif(sys.platform != "win32", reason="the Windows trust rule")
def test_only_an_exe_under_the_profile_or_program_files_is_trusted(tmp_path):
    profile, other = tmp_path / "home", tmp_path / "shared"
    for d in (profile, other):
        d.mkdir()
        (d / "claude.exe").write_bytes(b"MZ")
        (d / "claude.cmd").write_text("@echo off")
    env = {"USERPROFILE": str(profile)}
    assert ask.trusted(profile / "claude.exe", env) == str(profile / "claude.exe")
    assert ask.trusted(other / "claude.exe", env) is None  # a folder anyone may write to
    assert ask.trusted(profile / "claude.cmd", env) is None
    assert ask.trusted("claude.exe", env) is None  # relative
    # An explicit path must pass too; PATH folders are searched after the usual ones.
    assert ask.find_claude(env={**env, "FREEFALL_CLAUDE_BIN": str(other / "claude.exe")}) is None
    assert ask.find_claude(env={**env, "PATH": f"{other};{profile}"}, home=tmp_path / "none") == str(
        profile / "claude.exe"
    )


def test_progress_lines_and_a_sign_in_failure():
    lines: list[str] = []
    p = ask.Progress(lines.append)
    p.feed(
        json.dumps(e)
        for e in [
            {
                "type": "system",
                "subtype": "init",
                "model": "claude-sonnet-5-5",
                "tools": ["mcp__freefall__freefall_observe", "mcp__freefall__freefall_act"],
                "mcp_servers": [{"name": "freefall", "status": "connected"}],
            },
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {"type": "text", "text": "Looking at Notepad."},
                        {"type": "tool_use", "name": "mcp__freefall__freefall_act", "input": {"lines": ["press #3"]}},
                    ]
                },
            },
            {
                "type": "user",
                "message": {"content": [{"type": "tool_result", "is_error": True, "content": [{"type": "text", "text": "stale_target"}]}]},
            },
            {"type": "result", "is_error": True, "result": "Failed to authenticate: OAuth session expired"},
        ]
    )
    assert lines[0] == "Claude Code started (claude-sonnet-5-5), 2 Freefall tools"
    assert "claude: Looking at Notepad." in lines
    assert '  > freefall_act {"lines":["press #3"]}' in lines
    assert "  ! stale_target" in lines
    assert p.freefall_ok and p.auth_failed


def test_progress_warns_when_claude_code_has_other_tools():
    lines: list[str] = []
    ask.Progress(lines.append).event(
        {"type": "system", "subtype": "init", "tools": ["Bash", "mcp__freefall__freefall_act"], "mcp_servers": []}
    )
    assert any("Freefall MCP server is missing" in line for line in lines)
    assert any("also has Bash" in line for line in lines)


def test_a_run_with_a_stand_in_cli(tmp_path, monkeypatch):
    fake = tmp_path / "fake_claude.py"
    fake.write_text(
        textwrap.dedent(
            """
            import json, sys
            task = sys.stdin.read()
            def say(e): print(json.dumps(e), flush=True)
            say({"type": "system", "subtype": "init", "model": "m", "tools": ["mcp__freefall__freefall_apps"],
                 "mcp_servers": [{"name": "freefall", "status": "connected"}]})
            say({"type": "assistant", "message": {"content": [{"type": "text", "text": "task: " + task}]}})
            say({"type": "result", "is_error": False, "result": "Done: wrote the list.", "num_turns": 3, "duration_ms": 4200})
            """
        )
    )
    monkeypatch.setattr(ask, "argv", lambda claude, model=None, python=None: [sys.executable, str(fake)])

    class Cfg:
        data_dir = str(tmp_path / "data")

    out = io.StringIO()
    code = ask.ask("write a shopping list", config=Cfg(), out=out, claude="unused")
    text = out.getvalue()
    assert code == 0, text
    assert "claude: task: write a shopping list" in text
    assert "Done: wrote the list." in text and "(3 turns, 4 s)" in text
    assert (Path(Cfg.data_dir) / "ask-workdir").is_dir()


def test_ask_without_a_cli_says_how_to_install(monkeypatch):
    monkeypatch.setattr(ask, "find_claude", lambda config=None: None)
    out = io.StringIO()
    assert ask.ask("anything", out=out) == 2
    assert "FREEFALL_CLAUDE_BIN" in out.getvalue()


@pytest.mark.skipif(sys.platform != "win32", reason="opening apps works on Windows only")
@pytest.mark.parametrize("name", ["C:\\Windows\\notepad", "notepad /c", "notepad & calc", "..\\x", "", "-x"])
def test_open_app_takes_a_bare_program_name_only(name):
    with pytest.raises(ValueError):
        apps.open_app(name)


def test_the_result_is_not_printed_twice(tmp_path, monkeypatch):
    fake = tmp_path / "fake_claude.py"
    fake.write_text(
        "import json\n"
        "say = lambda e: print(json.dumps(e), flush=True)\n"
        "say({'type': 'system', 'subtype': 'init', 'tools': ['mcp__freefall__freefall_apps'],"
        " 'mcp_servers': [{'name': 'freefall', 'status': 'connected'}]})\n"
        "say({'type': 'assistant', 'message': {'content': [{'type': 'text', 'text': 'Added the line.'}]}})\n"
        "say({'type': 'result', 'is_error': False, 'result': 'Added the line.', 'num_turns': 2, 'duration_ms': 1000})\n"
    )
    monkeypatch.setattr(ask, "argv", lambda claude, model=None, python=None: [sys.executable, str(fake)])

    class Cfg:
        data_dir = str(tmp_path / "data")

    out = io.StringIO()
    assert ask.ask("x", config=Cfg(), out=out, claude="unused") == 0
    assert out.getvalue().count("Added the line.") == 1


def test_a_warm_session_answers_task_after_task_in_one_process(tmp_path, monkeypatch):
    fake = tmp_path / "warm_claude.py"
    fake.write_text(
        "import json, os, sys\n"
        "say = lambda e: print(json.dumps(e), flush=True)\n"
        "say({'type': 'system', 'subtype': 'init', 'tools': ['mcp__freefall__freefall_act'],"
        " 'mcp_servers': [{'name': 'freefall', 'status': 'connected'}]})\n"
        "for n, line in enumerate(sys.stdin, start=1):\n"
        "    text = json.loads(line)['message']['content'][0]['text']\n"
        "    say({'type': 'result', 'is_error': False, 'result': f'{os.getpid()} task {n}: {text}',"
        " 'num_turns': 1, 'duration_ms': 10})\n"
    )
    seen = {}

    def fake_argv(claude, model=None, python=None, warm=False):
        seen["warm"] = warm
        return [sys.executable, str(fake)]

    monkeypatch.setattr(ask, "argv", fake_argv)

    class Cfg:
        data_dir = str(tmp_path / "data")

    w = ask.WarmClaude(config=Cfg(), claude="unused")
    lines: list[str] = []
    assert w.run("open notepad", lines.append) == 0
    assert w.run("now type hello", lines.append) == 0
    results = [line for line in lines if " task " in line]
    assert [r.split(" ", 1)[1] for r in results] == ["task 1: open notepad", "task 2: now type hello"]
    assert len({r.split()[0] for r in results}) == 1  # the same process answered both
    assert seen["warm"] is True
    w.close()
    assert not w.alive()


def test_the_warm_prompt_keeps_the_app_attached():
    a = ask.argv("claude.exe", warm=True)
    assert a[a.index("--input-format") + 1] == "stream-json"
    assert "stay attached" in a[a.index("--append-system-prompt") + 1]
    assert "--input-format" not in ask.argv("claude.exe")
