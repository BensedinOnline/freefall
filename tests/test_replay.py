"""Instant repeats: acts recorded by element name, replayed without a model,
and nothing recorded that could misfire or leak."""

import asyncio
import json

from freefall import replay

SCREEN = ['#16 button "One" @10,10', '#39 button "Multiply by" @20,20', '#47 button "Equals" @30,30',
          '#3 edit "Search" @40,40', '#8 button "" @50,50']


def test_numbers_become_names_and_back():
    stable = replay.stable_lines(["press #16", "press #39", 'type #3 "news"', "press enter"], SCREEN)
    assert stable == ['press @button "One"', 'press @button "Multiply by"', 'type @edit "Search" "news"', "press enter"]
    later = ['#2 edit "Search" @1,1', '#5 button "One" @2,2', '#9 button "Multiply by" @3,3']
    assert [replay.resolve(x, later) for x in stable] == ["press #5", "press #9", 'type #2 "news"', "press enter"]


def test_a_missing_or_doubled_element_stops_the_replay():
    assert replay.resolve('press @button "Equals"', ['#1 button "One" @1,1']) is None
    assert replay.resolve('press @button "OK"', ['#1 button "OK" @1,1', '#2 button "OK" @2,2']) is None


def test_lines_that_cannot_be_replayed_safely():
    assert replay.stable_lines(["click 100 200"], SCREEN) is None  # a position: the layout may move
    assert replay.stable_lines(["press #8"], SCREEN) is None  # no name to find it by
    assert replay.stable_lines(["press #99"], SCREEN) is None  # not on the screen the agent saw


def test_the_recorder_keeps_a_task_and_marks_what_cannot_replay(tmp_path):
    rec = replay.Recorder(tmp_path / "rec.json")
    rec.attached("CalculatorApp", "background")
    rec.acted(["press #16", "press #47"], SCREEN)
    data = replay.last_recording(None, since=0) if False else json.loads((tmp_path / "rec.json").read_text())
    assert data["replayable"] and data["batches"] == [['press @button "One"', 'press @button "Equals"']]
    rec.attached("CalculatorApp", "background")  # a follow-up in the same attachment keeps recording
    rec.acted(["click 5 5"], SCREEN)
    assert json.loads((tmp_path / "rec.json").read_text())["replayable"] is False


def test_saved_replays_are_found_by_their_words(tmp_path):
    rec = {"app": "CalculatorApp", "mode": "background", "batches": [['press @button "One"']]}
    replay.save_routine(str(tmp_path), "Multiply in Calculator!", rec)
    assert replay.find_routine(str(tmp_path), "multiply in calculator")["app"] == "CalculatorApp"
    assert replay.find_routine(str(tmp_path), "something else") is None
    assert replay.is_again("Do that again.") and replay.is_again("ponovi") and not replay.is_again("open notepad")


def test_a_replay_sends_the_same_batches_through_the_bridge():
    class FakeBridge:
        def __init__(self):
            self.sent = []
            self.detached = False

        async def attach(self, app, mode):
            return {"app": app}

        async def call(self, op, **args):
            if op == "observe":
                return {"elements": ['#4 button "One" @1,1', '#7 button "Equals" @2,2']}
            self.sent.append(args["lines"])
            return ["ok"]

        async def detach(self):
            self.detached = True

    b, said = FakeBridge(), []
    routine = {"app": "CalculatorApp", "mode": "background",
               "batches": [['press @button "One"', 'press @button "Equals"'], ["press escape"]]}
    assert asyncio.run(replay.replay(routine, b, said.append)) is True
    assert b.sent == [["press #4", "press #7"], ["press escape"]] and b.detached

    b2, said2 = FakeBridge(), []
    missing = {**routine, "batches": [['press @button "Clear"']]}
    assert asyncio.run(replay.replay(missing, b2, said2.append)) is False
    assert b2.sent == [] and b2.detached and "could not find" in said2[-1]


def test_only_lines_that_ran_are_recorded(tmp_path):
    rec = replay.Recorder(tmp_path / "rec.json")
    rec.attached("CalculatorApp", "drive")
    rec.acted(["press escape", 'type "12*12"'], SCREEN,
              ["press escape (error: off_target_window: the target app is not in front)",
               'type "12*12" (skipped: an earlier line was refused)'])
    rec.acted(["press #16", "press #47"], SCREEN, ["press #16 (ok)", "press #47 (ok)"])
    data = json.loads((tmp_path / "rec.json").read_text())
    assert data["replayable"] and data["batches"] == [['press @button "One"', 'press @button "Equals"']]
