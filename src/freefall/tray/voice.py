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


class Recorder:
    """Records 16 kHz mono 16-bit audio between start() and stop()."""

    def __init__(self, rate: int = RATE):
        self.rate = rate
        self._chunks: list[bytes] = []
        self._lock = threading.Lock()
        self._stream = None

    @property
    def recording(self) -> bool:
        return self._stream is not None

    def start(self) -> None:
        import sounddevice as sd  # the voice extra

        self._chunks = []
        limit = self.rate * 2 * MAX_SECONDS

        def callback(data, frames, time_info, status):
            with self._lock:
                if sum(len(c) for c in self._chunks) < limit:
                    self._chunks.append(bytes(data))

        self._stream = sd.RawInputStream(samplerate=self.rate, channels=1, dtype="int16", callback=callback)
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
