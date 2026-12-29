"""The web server: one page, one endpoint to start a call, one websocket per person.

Everything lives under /call, so it can share a domain with the Convox site.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import secrets
import time
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
from fastapi import APIRouter, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from convox.partner import Partner
from convox.room import Member, Room, Services
from convox.sarvam import IN_ENGLISH, LANGUAGES, VOICES, Sarvam
from convox.settings import Settings, load
from convox.stories import STORIES, Story

STATIC = Path(__file__).parent / "static"
SOLO_SECONDS = 240
MAX_MESSAGE = 64_000  # two seconds of audio; the page sends 0.1 s at a time

CLOSE_BAD_HELLO, CLOSE_NO_ROOM, CLOSE_FULL, CLOSE_TIME_UP = 4400, 4404, 4409, 4410


class NewCall(BaseModel):
    story: str | None = None  # leave out to call a real person


class Lobby:
    """Every live call, and the limits that keep a public server from draining the credits."""

    def __init__(self, services: Services, settings: Settings) -> None:
        self._services = services
        self._settings = settings
        self._rooms: dict[str, Room] = {}
        self._day = ""
        self._today = 0

    def get(self, room_id: str) -> Room | None:
        room = self._rooms.get(room_id)
        return room if room and not room.expired else None

    def open(self, story: Story | None = None) -> str:
        self._rooms = {k: r for k, r in self._rooms.items() if not r.expired}
        day = time.strftime("%Y-%m-%d")
        if day != self._day:
            self._day, self._today = day, 0
        if len(self._rooms) >= self._settings.max_rooms or self._today >= self._settings.max_daily:
            raise HTTPException(503, "All lines are busy. Please try again in a few minutes.")
        self._today += 1
        room_id = secrets.token_urlsafe(9)
        longest = self._settings.max_seconds
        self._rooms[room_id] = Room(
            self._services,
            min(longest, SOLO_SECONDS) if story else longest,
            self._settings.pause_ms,
            story,
        )
        return room_id


async def _hello(ws: WebSocket) -> tuple[str, str] | None:
    """The first message says which language and voice this person wants."""
    try:
        async with asyncio.timeout(10):
            hello = json.loads(await ws.receive_text())
        choice = (hello["lang"], hello["voice"])
        return choice if choice in VOICES else None
    except (TimeoutError, ValueError, KeyError, TypeError):
        return None


async def _listen(ws: WebSocket, room: Room, me: Member) -> None:
    while True:
        data = await ws.receive_bytes()
        if len(data) > MAX_MESSAGE or not await room.hear(me, data):
            return


def create_app(settings: Settings | None = None, services: Services | None = None) -> FastAPI:
    logging.basicConfig(level=logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    config = settings or load()
    http = httpx.AsyncClient(timeout=20)
    sarvam = services or Sarvam(http, config.sarvam_key, config.tts_model, config.tts_feeling)
    lobby = Lobby(sarvam, config)

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await http.aclose()

    app = FastAPI(title="Convox", lifespan=lifespan, docs_url=None, redoc_url=None)

    calls = APIRouter(prefix="/call")

    @app.get("/")
    async def home() -> Response:
        return RedirectResponse("/call")

    @app.get("/healthz")
    async def health() -> dict[str, bool]:
        return {"ok": True}

    @calls.get("/stories")  # before the page, which would take it for a call id
    async def stories() -> dict[str, object]:
        shown = ("title", "headline", "stakes", "name", "role", "you", "lang")
        return {
            "languages": [
                {"code": c, "native": n, "english": IN_ENGLISH[c].removeprefix("Indian ")}
                for c, n in LANGUAGES.items()
            ],
            "stories": [
                {"key": k, **{f: getattr(s, f) for f in shown}} for k, s in STORIES.items()
            ],
        }

    @calls.get("")
    @calls.get("/{room_id}")
    async def page(room_id: str = "") -> Response:
        return FileResponse(STATIC / "index.html")

    @calls.post("/rooms")
    async def new_room(call: NewCall | None = None) -> dict[str, str]:
        key = call.story if call else None
        if key is not None and key not in STORIES:
            raise HTTPException(404, "There is no such call.")
        return {"id": lobby.open(STORIES[key] if key else None)}

    @calls.websocket("/ws/{room_id}")
    async def call(ws: WebSocket, room_id: str) -> None:
        await ws.accept()
        room = lobby.get(room_id)
        if room is None:
            return await ws.close(CLOSE_NO_ROOM)
        try:
            choice = await _hello(ws)
        except WebSocketDisconnect:
            return
        if choice is None:
            return await ws.close(CLOSE_BAD_HELLO)
        if room.full:  # checked after the hello so two people cannot both take the last place
            return await ws.close(CLOSE_FULL)

        me = await room.join(ws, *choice)
        workers = [asyncio.create_task(room.interpret(me))]
        if room.story:
            partner = Partner(room, sarvam, room.story, me)
            workers.append(asyncio.create_task(partner.run()))
        try:
            async with asyncio.timeout(max(0.0, room.ends_at - time.monotonic())):
                await _listen(ws, room, me)
            await ws.close(CLOSE_BAD_HELLO)
        except TimeoutError:
            await ws.close(CLOSE_TIME_UP)
        except (WebSocketDisconnect, KeyError):  # KeyError: a text frame where audio belongs
            pass
        finally:
            for worker in workers:
                worker.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            await room.leave(me)

    app.include_router(calls)
    app.mount("/call/static", StaticFiles(directory=STATIC))
    return app
