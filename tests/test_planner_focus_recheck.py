"""The planner streams `press ctrl+l`, `type "kleki.com"`, `press return`: each
line is assessed as it arrives, before the earlier ones ran, so Return found no
known focus and asked. It now waits for the client's focus report after the
earlier lines ran and checks Return again against it. Unknown focus still asks,
and so does Return where it may send."""

import asyncio
import json

from freefall.providers.fake import FakeProvider

from brain_host import as_brain_host
from test_elements import client
from test_server import send

LOW = 0.1 * 4
SCRIPT = 'press ctrl+l\ntype "kleki.com"\npress return\ndone "ok"\n'


async def replay(monkeypatch, focus, report=True):
    monkeypatch.setenv("FREEFALL_FAKE_ANSWERS", json.dumps({"risk": LOW, "step_done": 1.0}))
    monkeypatch.setattr("freefall.server.dispatch.FOCUS_REPORT_LAG_S", 0.2)
    planner = FakeProvider(script=[SCRIPT])
    monkeypatch.setattr("freefall.server.session.get_provider", lambda *_: planner)
    ran, asked, pending = [], [], []
    state = dict(held=[], frontmost_app="FixtureApp", pointer=dict(x=1, y=1))
    as_brain_host(monkeypatch, "macos")

    async def report_later(ws, cmd_id):
        # The client reads focus again after each line, a moment later.
        await asyncio.sleep(0.3)
        await send(ws, "client.state", **state, ax_focus={**focus, "after_cmd": cmd_id})

    async with client(decider="fake", platform="macos") as (ws, s):
        await asyncio.sleep(0.05)
        await send(ws, "input.text.append", text="Open kleki.com in the browser.")
        async with asyncio.timeout(10):
            while True:
                event = json.loads(await ws.recv())
                kind, data = event["type"], event["data"]
                if kind == "computer.commands":
                    for c in data["cmds"]:
                        ran.append(c["line"])
                        await send(ws, "computer.command.results", results=[dict(cmd_id=c["cmd_id"], at=1, ok=True)])
                        if report:
                            pending.append(asyncio.create_task(report_later(ws, c["cmd_id"])))
                elif kind == "confirm.request":
                    asked.append(data["summary"])
                    await send(ws, "confirm.reply", confirm_id=data["confirm_id"], approved=False)
                elif kind == "task.updated" and data.get("state") in ("done", "failed", "stopped", "cancelled"):
                    for t in pending:
                        t.cancel()
                    return ran, asked


def run(monkeypatch, *a, **kw):
    return asyncio.run(replay(monkeypatch, *a, **kw))


def test_return_in_the_address_bar_runs_once_focus_is_reported(monkeypatch):
    ran, asked = run(monkeypatch, dict(role="AXTextField", title="Address and search bar", subrole="AXSearchField"))
    assert asked == [] and "press return" in ran


def test_return_with_no_focus_report_still_asks(monkeypatch):
    ran, asked = run(monkeypatch, dict(role="AXTextField", title="Address and search bar"), report=False)
    assert asked == ["press return (the focused element is unknown)"] and "press return" not in ran


def test_return_in_a_message_box_still_asks(monkeypatch):
    ran, asked = run(monkeypatch, dict(role="AXTextArea", title="Message"))
    assert len(asked) == 1 and asked[0].startswith("press return") and "press return" not in ran
