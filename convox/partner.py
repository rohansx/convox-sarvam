"""The other person when you try Convox alone: played by Sarvam 105B, in one language only.

The partner is a normal member of the call whose phone happens to be this class. They hear only
Convox's translation of you, and their replies are spoken and fed in like microphone audio, so
everything you hear back went through the real interpreter.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from convox.audio import RATE
from convox.room import Member, Room, Services
from convox.sarvam import VOICE_RATE
from convox.stories import Story

log = logging.getLogger("convox")

MAX_LINES = 12
PAUSE = bytes(RATE * 2)  # a second of silence, so the interpreter knows the line is over


class Partner:
    def __init__(self, room: Room, services: Services, story: Story, visitor: Member) -> None:
        self._room = room
        self._services = services
        self._story = story
        self._visitor = visitor
        self._heard: asyncio.Queue[str] = asyncio.Queue()
        self._history: list[tuple[str, str]] = []
        self._line = ""

    async def send_json(self, data: Any) -> None:
        if data["type"] == "caption" and not data["mine"]:
            self._line = data["translated"]
        if data["type"] == "spoken":  # answer once the line was heard, not when it was written
            self._heard.put_nowait(self._line)

    async def send_bytes(self, data: bytes) -> None:
        await self._visitor.overhear("me", data, VOICE_RATE)

    async def run(self) -> None:
        me = await self._room.join(self, self._story.lang, self._story.voice)
        try:
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(self._room.interpret(me))
                tasks.create_task(self._converse(me))
        finally:
            await self._room.leave(me)

    async def _converse(self, me: Member) -> None:
        await self._say(me, self._story.opener)
        for _ in range(MAX_LINES - 1):
            lines = [await self._heard.get()]
            while not self._heard.empty():
                lines.append(self._heard.get_nowait())
            self._history.append(("them", " ".join(lines)))
            try:
                await self._say(me, await self._services.reply(self._story, self._history))
            except Exception:  # one lost reply must not end the call
                log.exception("the partner could not answer")
                await self._visitor.tell(type="missed")
        await self._visitor.tell(type="done")

    async def _say(self, me: Member, text: str) -> None:
        story = self._story
        audio = b"".join(
            [c async for c in self._services.speak(text, story.lang, story.voice, "neutral", RATE)]
        )
        self._history.append(("me", text))
        await self._visitor.overhear("them", audio, RATE)
        await self._room.hear(me, audio + PAUSE)
