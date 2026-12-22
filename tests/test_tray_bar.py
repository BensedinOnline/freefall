"""The Freefall bar: progress lines in words, and every state drawn without errors."""

import os
import sys

import pytest

from freefall.tray import steps


@pytest.mark.parametrize("line, expected", [
    ('  > freefall_attach {"app":"CalculatorApp"}', ("step", "Connecting to CalculatorApp")),
    ('  > freefall_open_app {"name":"calc"}', ("step", "Opening calc")),
    ("  > freefall_apps {}", ("step", "Looking at your open apps")),
    ('  > freefall_act {"lines":["type #3 \\"hello world\\"","press enter"]}', ("step", 'Typing "hello world", Pressing Enter')),
    ('  > freefall_act {"lines":["press #16","press #39","press #40"],"screenshot":false}', ("step", "Pressing 3 buttons")),
    ('  > freefall_act {"lines":["press ctrl+t"]}', ("step", "Pressing Ctrl+T")),
    ("  > freefall_detach {}", ("step", "Letting go of the app")),
    ("claude: 1234 × 5678 = 7,006,652.", ("say", "1234 × 5678 = 7,006,652.")),
    ("  ! Freefall did not attach", ("error", "Freefall did not attach")),
    ("(5 turns, 12 s)", ("info", "5 turns, 12 s")),
    ("some other output", None),
])
def test_progress_lines_in_words(line, expected):
    assert steps.describe(line) == expected


def test_a_cut_act_line_still_reads():
    # Progress cuts long tool input with an ellipsis: not JSON any more.
    line = '  > freefall_act {"lines":["press #16","press #39","press #40","press #41","press #34","press #3…'
    kind, text = steps.describe(line)
    assert kind == "step" and text.startswith("Pressing") and "buttons" in text


def test_many_lines_are_summed_up():
    text = steps.summarize_act(['type "a"', 'type "b"', 'type "c"', "press #1", "press #2"])
    assert text == 'Typing "a", Typing "b", Pressing 2 buttons (+1 more)'


@pytest.mark.skipif(sys.platform != "win32" and not os.environ.get("DISPLAY"), reason="needs a display")
def test_the_bar_goes_through_every_state():
    import tkinter as tk

    from freefall.tray.bar import Bar

    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    root.withdraw()
    sent = []
    bar = Bar(root, on_submit=sent.append, on_mic=lambda: None, on_stop=lambda: None, on_hide=lambda: None,
              on_scope_clear=lambda: None)
    try:
        bar.set_placeholder("Ask Claude Code to do something…")
        assert bar.text() == ""  # the placeholder is not the task
        bar.show(focus=False)
        bar.set_scope("Brave")
        bar.set_scope("Brave", active=False)
        bar.set_scope(None)
        bar.state("listening")
        bar.level(0.7)
        bar.caption("open calculator")
        assert bar.text() == "open calculator"
        bar._submit()
        assert sent == ["open calculator"]
        bar.state("thinking", "Turning speech into text…")
        bar.state("working", "Starting…")
        for s in ("Connecting to Notepad", "Typing \"hi\"", "Typing \"hi\""):
            bar.add_step(s)
        assert bar._steps == ["Connecting to Notepad", "Typing \"hi\""]  # repeats are not listed twice
        bar.toggle_panel()
        root.update()
        tall = bar.win.winfo_height()
        bar.answer("Done: Notepad shows hi.")
        taken = []
        bar.offer("Save as replay", lambda: taken.append(1))
        bar._take_offer(bar._offer[1])
        assert taken == [1] and bar._offer is None
        bar.notice("Copied.")
        root.update()
        assert bar.mode == "done" and bar.win.winfo_height() >= tall
        bar.answer("It did not finish.", ok=False)
        assert bar.mode == "failed"
        bar.hide()
        assert not bar.visible
    finally:
        root.destroy()


def test_the_overlay_finds_where_a_line_lands():
    from freefall.tray import overlay

    table = overlay.element_table(['#3 button "Equals" @120,340', '#7 edit "Search" @400,40', "garbage"])
    assert table[3] == ("button", "Equals", 120, 340)
    assert overlay.target("press #3", table) == (120, 340, "Press Equals")
    assert overlay.target('type #7 "news"', table) == (400, 40, "Type into Search")
    assert overlay.target("click 10 20", table) == (10, 20, "Click")
    assert overlay.target("press enter", table) is None
    assert overlay.target("press #99", table) is None
    # A half-size screenshot of a monitor at (1920, 0).
    assert overlay.to_screen(100, 50, 960, 540, [1920, 0, 1920, 1080]) == (2120, 100)


def test_act_marks_its_target_on_screen(monkeypatch):
    import asyncio

    from mcp.shared.memory import create_connected_server_and_client_session

    from freefall.mcp import build
    from freefall.tray import overlay

    marks = []
    monkeypatch.setattr(overlay.shared(), "mark", lambda x, y, label="": marks.append((x, y, label)))

    class Attached:
        app, mode = "Calculator", "background"

        def alive(self):
            return True

        def status(self):
            return {"app": self.app, "attached": True}

    class FakeBridge:
        attached = Attached()

        async def call(self, op, **args):
            if op == "observe":
                return {"jpeg": "AAAA", "width": 1000, "height": 500, "screen": [0, 0, 2000, 1000],
                        "elements": ['#5 button "Five" @100,200']}
            return ["ok"]

        async def close(self):
            pass

    async def run():
        async with create_connected_server_and_client_session(build(FakeBridge())) as c:
            await c.call_tool("freefall_observe", {})
            await c.call_tool("freefall_act", {"lines": ["wait 10", "press #5"]})

    asyncio.run(run())
    assert marks == [(200, 400, "Press Five")]
