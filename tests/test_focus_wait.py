"""A direct line that goes where focus is waits for a focus report it can trust
(after a click moved focus) instead of asking the user straight away."""

import asyncio
import threading
import time
from types import SimpleNamespace

from freefall.commands import parse_line
from freefall.server.dispatch import SessionBrain, needs_focus


def test_lines_that_land_on_focus():
    line = lambda s: parse_line(s, width=800, height=600)  # noqa: E731
    assert needs_focus(line("press return"))
    assert needs_focus(line("press space"))
    assert needs_focus(line('type "hello"'))
    assert not needs_focus(line("press ctrl+s"))
    assert not needs_focus(line("click 10 10"))


def _brain(report_after: float | None, moved: bool = True):
    s = SimpleNamespace(local=False, focus_moved_serial=3 if moved else 0)
    t0 = time.monotonic()
    fake = SimpleNamespace(
        executor=SimpleNamespace(s=s),
        interrupted=threading.Event(),
        client_focus=lambda: (
            {"role": "Edit"} if report_after is not None and time.monotonic() - t0 >= report_after else None
        ),
    )
    return fake


def test_it_waits_for_the_fresh_report():
    fake = _brain(report_after=0.3)
    t = time.monotonic()
    assert asyncio.run(SessionBrain._await_focus_report(fake, timeout=2.0)) is True
    assert 0.25 <= time.monotonic() - t < 1.5


def test_it_gives_up_and_lets_the_gate_ask():
    fake = _brain(report_after=None)
    t = time.monotonic()
    assert asyncio.run(SessionBrain._await_focus_report(fake, timeout=0.3)) is False
    assert time.monotonic() - t < 1.0


def test_nothing_to_wait_for_without_a_focus_move():
    fake = _brain(report_after=None, moved=False)
    t = time.monotonic()
    assert asyncio.run(SessionBrain._await_focus_report(fake, timeout=2.0)) is False
    assert time.monotonic() - t < 0.2


def test_a_stop_ends_the_wait():
    fake = _brain(report_after=None)
    fake.interrupted.set()
    t = time.monotonic()
    assert asyncio.run(SessionBrain._await_focus_report(fake, timeout=2.0)) is False
    assert time.monotonic() - t < 0.2
