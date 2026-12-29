"""One call: two people, each heard by the other in the other's language."""

from __future__ import annotations

import asyncio
import base64
import logging
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Any, Protocol

from convox.audio import FRAME_BYTES, RATE, TurnDetector
from convox.stories import Story

log = logging.getLogger("convox")

MAX_WAITING_TURNS = 4  # if Sarvam is that far behind, dropping speech beats a growing delay
EMPTY_SECONDS = 120
SOLO_EMPTY_SECONDS = 5  # nobody else is waiting in a solo call


class Services(Protocol):
    async def transcribe(self, pcm: bytes, lang: str) -> str: ...
    async def translate(self, text: str, src: str, tgt: str, voice: str) -> tuple[str, str]: ...
    async def feeling(self, text: str) -> str: ...
    async def reply(self, story: Story, history: list[tuple[str, str]]) -> str: ...
    def speak(
        self, text: str, lang: str, voice: str, feeling: str, rate: int = ...
    ) -> AsyncIterator[bytes]: ...


class Phone(Protocol):
    """The browser at the other end of a websocket."""

    async def send_json(self, data: Any) -> None: ...
    async def send_bytes(self, data: bytes) -> None: ...


@dataclass(eq=False)
class Member:
    phone: Phone
    lang: str
    voice: str
    detector: TurnDetector
    turns: asyncio.Queue[tuple[float, bytes]] = field(
        default_factory=lambda: asyncio.Queue(maxsize=MAX_WAITING_TURNS)
    )
    buffer: bytes = b""
    received: int = 0

    async def tell(self, **message: Any) -> None:
        try:
            await self.phone.send_json(message)
        except Exception:  # the phone went away; its own handler cleans up
            log.info("could not reach a phone")

    async def play(self, audio: bytes) -> None:
        try:
            await self.phone.send_bytes(audio)
        except Exception:
            log.info("could not reach a phone")

    async def overhear(self, who: str, audio: bytes, rate: int) -> None:
        """Let a solo visitor hear the partner's side: their own voice, or yours as they hear it."""
        data = base64.b64encode(audio).decode()
        await self.tell(type="overheard", who=who, rate=rate, audio=data)


class Room:
    def __init__(
        self,
        services: Services,
        max_seconds: int,
        pause_ms: int = 700,
        story: Story | None = None,
    ) -> None:
        self.story = story  # set when the other person is played by AI
        self._services = services
        self._pause_ms = pause_ms
        self._max_seconds = max_seconds
        self._last_moment = time.monotonic() + max_seconds
        self.ends_at = self._last_moment
        self.hold_briefly()
        self.members: list[Member] = []

    def hold_briefly(self, seconds: float = EMPTY_SECONDS) -> None:
        """Nobody is here: keep the call long enough to arrive or refresh, then free the line."""
        self.ends_at = min(self._last_moment, time.monotonic() + seconds)

    @property
    def expired(self) -> bool:
        return time.monotonic() >= self.ends_at

    @property
    def full(self) -> bool:
        return len(self.members) >= (1 if self.story else 2)

    def other(self, me: Member) -> Member | None:
        return next((m for m in self.members if m is not me), None)

    async def join(self, phone: Phone, lang: str, voice: str) -> Member:
        me = Member(phone, lang, voice, TurnDetector(self._pause_ms))
        self.members = [*self.members, me]
        self.ends_at = self._last_moment
        await self._announce()
        return me

    async def leave(self, me: Member) -> None:
        self.members = [m for m in self.members if m is not me]
        if not self.members:
            self.hold_briefly(SOLO_EMPTY_SECONDS if self.story else EMPTY_SECONDS)
        await self._announce()

    async def _announce(self) -> None:
        for m in self.members:
            other = self.other(m)
            await m.tell(type="room", other=other.lang if other else None)

    async def hear(self, me: Member, data: bytes) -> bool:
        """Take microphone audio. False means this phone sent more than a call can hold."""
        me.received += len(data)
        if me.received > (self._max_seconds + 30) * RATE * 2:
            return False
        me.buffer += data
        while len(me.buffer) >= FRAME_BYTES:
            frame, me.buffer = me.buffer[:FRAME_BYTES], me.buffer[FRAME_BYTES:]
            was_active = me.detector.active
            utterance = me.detector.push(frame)
            if self.other(me) is None:
                continue  # nobody to translate for, so spend nothing
            if utterance:
                try:
                    me.turns.put_nowait((time.monotonic(), utterance))
                except asyncio.QueueFull:
                    await me.tell(type="missed")
            if me.detector.active != was_active:
                await self._speaking(me, me.detector.active)
        return True

    async def _speaking(self, me: Member, active: bool) -> None:
        if other := self.other(me):
            await other.tell(type="speaking", active=active)

    async def interpret(self, me: Member) -> None:
        """Work through one person's turns in order, for as long as they are in the call."""
        while True:
            ended, utterance = await me.turns.get()
            try:
                await self._interpret_turn(me, utterance, ended)
            except Exception:  # one failed turn must not end the call
                log.exception("a turn failed")
                await me.tell(type="missed")

    async def _interpret_turn(self, me: Member, utterance: bytes, ended: float) -> None:
        other = self.other(me)
        if other is None:
            return
        said = await self._services.transcribe(utterance, me.lang)
        if not said:
            return
        await me.tell(type="heard", text=said)
        (translated, doubt), feeling = await asyncio.gather(
            self._services.translate(said, me.lang, other.lang, me.voice),
            self._feeling(said),
        )
        caption = {
            "said": said,
            "translated": translated,
            "feeling": feeling,
            "doubt": doubt,
        }
        await me.tell(type="caption", mine=True, **caption)
        await other.tell(type="caption", mine=False, **caption)
        first = True
        async for audio in self._services.speak(translated, other.lang, me.voice, feeling):
            if first:
                first = False
                waited = time.monotonic() - ended
                log.info("turn: voice after %.2f s", waited)
                # what the speaker lived through, so the pause that ended the turn counts too
                await me.tell(type="voice", seconds=round(waited + self._pause_ms / 1000, 1))
            await other.play(audio)
        await other.tell(type="spoken")

    async def _feeling(self, text: str) -> str:
        try:
            return await self._services.feeling(text)
        except Exception:  # a nice extra; never hold up the call for it
            log.exception("could not read the feeling")
            return "neutral"
