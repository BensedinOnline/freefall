"""Push-to-talk for the tray's task box: record the microphone, then turn it
into text with the speech-to-text Freefall is set up with (`stt` in the
config, FREEFALL_STT, or on this computer with a downloaded speech model)."""

from __future__ import annotations

import asyncio
import threading
import time

RATE = 16_000
MAX_SECONDS = 60


def setup_hint(spec: str) -> str:
    return (
        f"Voice is not set up yet (speech-to-text: {spec}). To keep your voice on this PC, run "
        "`uv pip install -e .[local-stt]` in the Freefall folder, then "
        "`freefall speech-model install parakeet:v3`, and set FREEFALL_STT=parakeet:v3 "
        "(or stt = \"parakeet:v3\" in ~/.config/freefall/config.toml). "
        "Or set an OpenAI or Groq key for hosted speech-to-text."
    )


def microphones() -> list[str]:
    """Input device names as the Windows sound settings show them. Recording
    uses the MME device (it converts to 16 kHz itself), whose name Windows
    cuts at 31 characters, so the full WASAPI name is shown when there is one."""
    import sounddevice as sd

    apis = sd.query_hostapis()
    inputs = [(apis[d["hostapi"]]["name"], d["name"]) for d in sd.query_devices() if d["max_input_channels"] > 0]
    mme = [n for api, n in inputs if api == "MME" and "Sound Mapper" not in n]
    full = [n for api, n in inputs if api == "Windows WASAPI"]
    names = []
    for short in mme:
        name = next((f for f in full if f.startswith(short)), short)
        if name not in names:
            names.append(name)
    return names


def device_index(name: str | None) -> int | None:
    """The MME input device named `name`, or None for the Windows default.
    MME cuts names at 31 characters, so a prefix match counts."""
    if not name:
        return None
    import sounddevice as sd

    apis = sd.query_hostapis()
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0 and apis[d["hostapi"]]["name"] == "MME":
            if d["name"] == name or name.startswith(d["name"]) or d["name"].startswith(name):
                return i
    return None


def default_microphone() -> str:
    import sounddevice as sd

    try:
        return sd.query_devices(kind="input")["name"]
    except Exception:
        return "the default microphone"


def level(chunk: bytes) -> float:
    """Peak of 16-bit audio, 0..1."""
    import array

    a = array.array("h", chunk[: len(chunk) // 2 * 2])
    return max((abs(x) for x in a), default=0) / 32768


class Recorder:
    """Records 16 kHz mono 16-bit audio between start() and stop().
    `level` is the loudest moment of the last tenth of a second, 0..1, and
    `peak` the loudest of the whole recording (for "is the mic hearing me")."""

    def __init__(self, rate: int = RATE):
        self.rate = rate
        self.device: str | None = None  # None: the Windows default input
        self.level = 0.0
        self.peak = 0.0
        self.on_chunk = None  # called with each chunk on the audio thread (LiveVoice)
        self._chunks: list[bytes] = []
        self._lock = threading.Lock()
        self._stream = None

    def audio(self) -> bytes:
        """Everything recorded so far (recording or not)."""
        with self._lock:
            return b"".join(self._chunks)

    @property
    def recording(self) -> bool:
        return self._stream is not None

    def start(self) -> None:
        import sounddevice as sd  # the voice extra

        self._chunks = []
        self.level = self.peak = 0.0
        limit = self.rate * 2 * MAX_SECONDS

        def callback(data, frames, time_info, status):
            chunk = bytes(data)
            self.level = level(chunk)
            self.peak = max(self.peak, self.level)
            with self._lock:
                if sum(len(c) for c in self._chunks) < limit:
                    self._chunks.append(chunk)
            if self.on_chunk is not None:
                try:
                    self.on_chunk(chunk)
                except Exception:
                    pass  # a listener's problem must not stop the recording

        self._stream = sd.RawInputStream(
            samplerate=self.rate,
            channels=1,
            dtype="int16",
            device=device_index(self.device),
            blocksize=self.rate // 10,
            callback=callback,
        )
        self._stream.start()

    def stop(self) -> bytes:
        if self._stream is None:
            return b""
        try:
            self._stream.stop()
            self._stream.close()
        finally:
            self._stream = None
        with self._lock:
            return b"".join(self._chunks)


_cache: dict[str, object] = {}
_cache_lock = threading.Lock()


def _stt(config):
    """One speech-to-text per spec for the tray's lifetime, so an on-device
    model loads once."""
    from ..audio.stt import make_stt

    with _cache_lock:
        if config.stt not in _cache:
            _cache[config.stt] = make_stt(config.stt, config)
        return _cache[config.stt]


def warm_up(config) -> None:
    """Load an on-device model in the background at start, so the first
    recording is not slowed down by loading it. Hosted ones need nothing."""
    from ..audio.local_speech import is_local

    if not is_local(config.stt):
        return
    try:
        asyncio.run(_stt(config).transcribe(b"\x00\x00" * RATE, RATE))
    except Exception:
        pass  # transcribe() reports the problem when the user speaks


def transcribe(pcm: bytes, rate: int, config) -> str:
    """Text for the audio. Raises RuntimeError with a hint when speech-to-text
    is not set up."""
    from ..audio.stt import missing_key

    if len(pcm) < rate * 2 // 4:  # under a quarter second
        return ""
    try:
        stt = _stt(config)
    except Exception as exc:
        raise RuntimeError(f"{setup_hint(config.stt)} ({exc})") from exc
    if missing_key(stt):
        raise RuntimeError(setup_hint(config.stt))
    try:
        return asyncio.run(stt.transcribe(pcm, rate)).strip()
    except Exception as exc:
        raise RuntimeError(f"speech-to-text failed: {exc}. {setup_hint(config.stt)}") from exc


# ------------------------------------------------------------- live voice
HANGOVER_MS = 800  # silence that ends what the user says (people pause to think)
NO_SPEECH_S = 6.0  # listening this long without any speech ends it
PARTIAL_EVERY_S = 0.9  # how often captions update while the user speaks
MIN_NEW_AUDIO_S = 0.5  # and only when this much more audio came in


class LiveVoice:
    """Hands-free listening: start(), speak, and it ends by itself after a
    pause (or stop() ends it now). While the user speaks, captions of what was
    said so far come out every second or so, so the final text is usually
    ready the moment they stop. Results go to `report(kind, value)` from worker
    threads: ("partial", text), ("final", text), ("quiet", peak),
    ("error", message). One transcription runs at a time."""

    def __init__(self, recorder: Recorder, config, report, transcribe_fn=None):
        self.recorder, self.config, self.report = recorder, config, report
        self.transcribe = transcribe_fn or transcribe
        self._busy = threading.Lock()  # one transcription at a time
        self._state = threading.Lock()
        self._vad = None
        self._ended = threading.Event()
        self._spoke = False
        self._voiced_until = 0  # bytes of audio up to the last voiced chunk
        self._partial: tuple[int, str] | None = None  # (bytes covered, text)
        self._started = 0.0

    @property
    def listening(self) -> bool:
        return self.recorder.recording and not self._ended.is_set()

    def start(self) -> None:
        from ..audio.vad import EnergyVAD

        self._vad = EnergyVAD(rate=self.recorder.rate, hangover_ms=HANGOVER_MS, max_utterance_s=MAX_SECONDS)
        self._ended.clear()
        self._spoke = False
        self._voiced_until = 0
        self._partial = None
        self._received = 0
        self._started = time.monotonic()
        self.recorder.on_chunk = self._chunk
        self.recorder.start()
        threading.Thread(target=self._captions, daemon=True).start()

    def stop(self) -> None:
        """End listening now and produce the final text."""
        if self._ended.is_set():
            return
        self._ended.set()
        threading.Thread(target=self._finish, daemon=True).start()

    def cancel(self) -> None:
        """End listening and drop what was said."""
        self._ended.set()
        self.recorder.on_chunk = None
        self.recorder.stop()

    # -- audio thread
    def _chunk(self, chunk: bytes) -> None:
        with self._state:
            self._received += len(chunk)
            if self._vad is None:
                return
            from ..audio.vad import rms_dbfs

            vad = self._vad
            voiced = rms_dbfs(chunk) > max(vad.min_db, vad.noise_db + vad.margin_db)  # as EnergyVAD reads it
            events = vad.feed(chunk, emit_speech=False)
            if voiced:
                self._voiced_until = self._received
            for e in events:
                if e.kind == "start":
                    self._spoke = True
                elif e.kind == "end" and not self._ended.is_set():
                    self.stop()
            if not self._spoke and time.monotonic() - self._started > NO_SPEECH_S and not self._ended.is_set():
                self.stop()

    # -- workers
    def _captions(self) -> None:
        covered = 0
        while not self._ended.wait(PARTIAL_EVERY_S):
            if not self._spoke:
                continue
            pcm = self.recorder.audio()
            if len(pcm) - covered < MIN_NEW_AUDIO_S * self.recorder.rate * 2:
                continue
            if not self._busy.acquire(blocking=False):
                continue  # the last caption is still being worked out
            try:
                text = self.transcribe(pcm, self.recorder.rate, self.config)
            except RuntimeError:
                text = ""
            finally:
                self._busy.release()
            covered = len(pcm)
            if text and not self._ended.is_set():
                self._partial = (covered, text)
                self.report("partial", text)
            elif text:
                self._partial = (covered, text)

    def _finish(self) -> None:
        self.recorder.on_chunk = None
        pcm = self.recorder.stop()
        peak = self.recorder.peak
        with self._busy:  # waits for a caption in progress: it may already be the answer
            partial = self._partial
            if partial and partial[0] >= self._voiced_until:
                text = partial[1]  # nothing was said after the last caption
            else:
                try:
                    text = self.transcribe(pcm, self.recorder.rate, self.config)
                except RuntimeError as exc:
                    self.report("error", str(exc))
                    return
        if not text and peak < QUIET_PEAK:
            self.report("quiet", peak)
            return
        self.report("final", text)


QUIET_PEAK = 0.02  # a recording whose loudest moment stays under this heard no voice


class StopListener:
    """While a task runs, listen for "stop" (any language upstream knows:
    stop, cancel, halt, arrête, stopp, ...). Only short utterances are
    transcribed; anything else is ignored and dropped. `on_stop()` runs on a
    worker thread. The tray starts it only for tasks started by voice."""

    MAX_UTTERANCE_S = 2.5

    def __init__(self, recorder: Recorder, config, on_stop, transcribe_fn=None):
        self.recorder, self.config, self.on_stop = recorder, config, on_stop
        self.transcribe = transcribe_fn or transcribe
        self._vad = None
        self._running = False

    @property
    def running(self) -> bool:
        return self._running

    def start(self) -> None:
        from ..audio.vad import EnergyVAD

        self._vad = EnergyVAD(rate=self.recorder.rate, hangover_ms=400, max_utterance_s=self.MAX_UTTERANCE_S + 1)
        self._running = True
        self.recorder.on_chunk = self._chunk
        self.recorder.start()

    def stop(self) -> None:
        self._running = False
        self.recorder.on_chunk = None
        self.recorder.stop()

    def _chunk(self, chunk: bytes) -> None:
        for e in self._vad.feed(chunk, emit_speech=False):
            if e.kind != "end":
                continue
            if len(e.pcm) > self.MAX_UTTERANCE_S * self.recorder.rate * 2:
                self._long = True  # talk, not a command: its tail after the cut is talk too
            elif getattr(self, "_long", False):
                self._long = False
            else:
                threading.Thread(target=self._check, args=(e.pcm,), daemon=True).start()
        with self.recorder._lock:  # keep only the last few seconds: this runs for a whole task
            if len(self.recorder._chunks) > 50:
                del self.recorder._chunks[:-30]

    def _check(self, pcm: bytes) -> None:
        from ..audio.utterance import is_stop

        try:
            text = self.transcribe(pcm, self.recorder.rate, self.config)
        except RuntimeError:
            return
        if self._running and is_stop(text):
            self.on_stop()
