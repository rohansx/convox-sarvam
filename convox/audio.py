"""Microphone audio: WAV wrapping, and finding where a turn starts and ends.

Browsers send 16-bit little-endian mono PCM at 16 kHz in 20 ms frames (640 bytes).
"""

from __future__ import annotations

import array
import io
import math
import sys
import wave
from collections import deque

RATE = 16_000
FRAME_MS = 20
FRAME_BYTES = RATE * FRAME_MS // 1000 * 2


def rms(pcm: bytes) -> float:
    samples = array.array("h", pcm)
    if not samples:
        return 0.0
    if sys.byteorder == "big":
        samples.byteswap()
    return math.sqrt(sum(s * s for s in samples) / len(samples))


def to_wav(pcm: bytes) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return out.getvalue()


class TurnDetector:
    """Feed it 20 ms frames; push() returns a whole utterance when the speaker pauses.

    ponytail: loudness against a running noise floor, not a speech model. Fine in a quiet
    room, will trigger on loud traffic; swap in Silero VAD if that matters.
    """

    START_FRAMES = 5  # loud frames out of the last 8 that count as speech starting
    MIN_LOUD_FRAMES = 10  # less than 200 ms of sound is a click or a cough
    PREROLL_FRAMES = 15  # audio kept from before speech was detected
    MAX_FRAMES = 15_000 // FRAME_MS  # cut a monologue so the listener is not left waiting

    def __init__(self, pause_ms: int = 700, min_level: float = 350.0) -> None:
        self.pause_frames = pause_ms // FRAME_MS
        self.min_level = min_level
        self.noise = min_level / 3
        self._reset()

    def _reset(self) -> None:
        self.active = False
        self._loud_frames = 0
        self._quiet = 0
        self._recent: deque[bool] = deque(maxlen=8)
        self._audio: deque[bytes] = deque(maxlen=self.PREROLL_FRAMES)

    def push(self, frame: bytes) -> bytes | None:
        level = rms(frame)
        loud = level > max(self.min_level, self.noise * 3)
        self._audio.append(frame)

        if not self.active:
            if not loud:
                self.noise += (level - self.noise) * 0.05
            self._recent.append(loud)
            if sum(self._recent) >= self.START_FRAMES:
                self.active = True
                self._loud_frames = sum(self._recent)
                self._audio = deque(self._audio)  # keep everything from here on
            return None

        self._loud_frames += loud
        self._quiet = 0 if loud else self._quiet + 1
        if self._quiet < self.pause_frames and len(self._audio) < self.MAX_FRAMES:
            return None
        utterance = b"".join(self._audio) if self._loud_frames >= self.MIN_LOUD_FRAMES else None
        self._reset()
        return utterance
