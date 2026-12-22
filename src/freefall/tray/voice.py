"""Push-to-talk for the tray's task box: record the microphone, then turn it
into text with the speech-to-text Freefall is set up with (`stt` in the
config, FREEFALL_STT, or on this computer with a downloaded speech model)."""

from __future__ import annotations

import asyncio
import threading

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
        self._chunks: list[bytes] = []
        self._lock = threading.Lock()
        self._stream = None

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
