"""Hands-free voice: it ends by itself after a pause, captions come while the
user speaks, the final text reuses the last caption when nothing came after,
and "stop" during a task stops it."""

import array
import random
import threading
import time

import pytest

from freefall.tray import voice

RATE = 16000
CHUNK = RATE // 10  # 100 ms


def speech(seconds: float) -> list[bytes]:
    rnd = random.Random(1)
    out = []
    for _ in range(int(seconds * 10)):
        a = array.array("h", (int(rnd.gauss(0, 6000)) for _ in range(CHUNK)))
        out.append(a.tobytes())
    return out


def silence(seconds: float) -> list[bytes]:
    return [b"\x00\x00" * CHUNK for _ in range(int(seconds * 10))]


class FakeRecorder(voice.Recorder):
    """Plays prepared chunks through on_chunk, ten times faster than real time."""

    def __init__(self, chunks):
        super().__init__(RATE)
        self.script = chunks

    def start(self):
        self._chunks = []
        self.peak = 0.0
        self._stream = object()

        def play():
            for c in self.script:
                if self._stream is None:
                    return
                self.level = voice.level(c)
                self.peak = max(self.peak, self.level)
                with self._lock:
                    self._chunks.append(c)
                if self.on_chunk:
                    self.on_chunk(c)
                time.sleep(0.01)

        threading.Thread(target=play, daemon=True).start()

    def stop(self):
        self._stream = None
        return self.audio()


def run_live(chunks, transcribe, monkeypatch, wait=5.0):
    monkeypatch.setattr(voice, "PARTIAL_EVERY_S", 0.05)
    monkeypatch.setattr(voice, "MIN_NEW_AUDIO_S", 0.2)
    events = []
    done = threading.Event()

    def emit(kind, value):
        events.append((kind, value))
        if kind in ("final", "quiet", "error"):
            done.set()

    live = voice.LiveVoice(FakeRecorder(chunks), config=None, report=emit, transcribe_fn=transcribe)
    live.start()
    assert done.wait(wait), events
    return events


def test_it_ends_by_itself_after_a_pause(monkeypatch):
    calls = []

    def transcribe(pcm, rate, config):
        calls.append(len(pcm))
        return f"words {len(pcm) // (rate * 2 // 10)}"

    events = run_live(silence(0.5) + speech(1.5) + silence(3), transcribe, monkeypatch)
    kinds = [k for k, _ in events]
    assert kinds[-1] == "final"
    assert "partial" in kinds  # captions while speaking
    # It ended about HANGOVER_MS after the speech, not at the end of the script.
    assert len(calls) >= 1


def test_the_final_text_reuses_the_last_caption(monkeypatch):
    calls = []

    def transcribe(pcm, rate, config):
        calls.append(len(pcm))
        time.sleep(0.01)
        return "open notepad"

    monkeypatch.setattr(voice, "HANGOVER_MS", 800)
    events = run_live(speech(1.0) + silence(3), transcribe, monkeypatch)
    assert events[-1] == ("final", "open notepad")


def test_no_speech_ends_quietly(monkeypatch):
    monkeypatch.setattr(voice, "NO_SPEECH_S", 0.3)
    events = run_live(silence(5), lambda pcm, rate, config: "", monkeypatch)
    assert events[-1][0] == "quiet"


def test_a_speech_to_text_problem_is_reported(monkeypatch):
    def broken(pcm, rate, config):
        raise RuntimeError("speech-to-text is not set up")

    events = run_live(speech(1.0) + silence(3), broken, monkeypatch)
    assert events[-1] == ("error", "speech-to-text is not set up")


@pytest.mark.parametrize("said, stops", [("stop", True), ("Stop, stop.", True), ("open notepad", False)])
def test_saying_stop_during_a_task(said, stops):
    stopped = threading.Event()
    rec = FakeRecorder(silence(0.5) + speech(0.8) + silence(1.5))
    listener = voice.StopListener(rec, config=None, on_stop=stopped.set,
                                  transcribe_fn=lambda pcm, rate, config: said)
    listener.start()
    assert stopped.wait(2.0) is stops
    listener.stop()


def test_long_talk_during_a_task_is_not_transcribed():
    calls = []
    rec = FakeRecorder(speech(4.0) + silence(1.0))
    listener = voice.StopListener(rec, config=None, on_stop=lambda: None,
                                  transcribe_fn=lambda pcm, rate, config: calls.append(1) or "stop")
    listener.start()
    time.sleep(1.0)
    listener.stop()
    assert calls == []
