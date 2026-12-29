"""Whole calls through the real server, with Sarvam replaced by a fake."""

from __future__ import annotations

import json
import math
import re
import struct
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from convox import numbers
from convox.app import create_app
from convox.audio import FRAME_BYTES, RATE, TurnDetector
from convox.partner import MAX_LINES
from convox.room import Room
from convox.sarvam import IN_ENGLISH, LANGUAGES, SCRIPT, VOICES, Sarvam, split
from convox.settings import Settings, load
from convox.stories import STORIES, Story

TONE = b"".join(
    struct.pack("<h", int(8000 * math.sin(2 * math.pi * 300 * i / RATE))) for i in range(RATE)
)
SILENCE = bytes(RATE * 2)


class FakeSarvam:
    def __init__(self) -> None:
        self.spoken: list[tuple[str, str, str, str]] = []
        self.heard = 0
        self.fail_next = False
        self.feeling_down = False
        self.replies: list[list[tuple[str, str]]] = []
        self.reply_down = False

    async def transcribe(self, pcm: bytes, lang: str) -> str:
        self.heard += 1
        if self.fail_next:
            self.fail_next = False
            raise RuntimeError("Sarvam is down")
        return "किराया 15,000 है"

    async def translate(self, text: str, src: str, tgt: str, voice: str) -> tuple[str, str]:
        return f"{tgt}: rent is 50,000", "numbers"

    async def feeling(self, text: str) -> str:
        if self.feeling_down:
            raise RuntimeError("Prism is down")
        return "happy"

    async def reply(self, story: Story, history: list[tuple[str, str]]) -> str:
        self.replies.append(list(history))
        if self.reply_down:
            raise RuntimeError("105B is down")
        return "ಸರಿ, ಬರ್ತೀನಿ"

    async def speak(
        self, text: str, lang: str, voice: str, feeling: str, rate: int = 24_000
    ) -> AsyncIterator[bytes]:
        self.spoken.append((text, lang, voice, feeling))
        if rate == RATE:  # the AI partner's own voice, which has to sound like speech
            yield TONE
            return
        yield b"\1\0"
        yield b"\2\0"


@pytest.fixture
def fake() -> FakeSarvam:
    return FakeSarvam()


@pytest.fixture
def client(fake: FakeSarvam) -> Iterator[TestClient]:
    settings = Settings(sarvam_key="test", max_rooms=2, max_daily=3)
    with TestClient(create_app(settings, fake)) as c:
        yield c


def until(ws: Any, kind: str) -> dict[str, Any]:
    """The next message of this kind, skipping any others and any audio on the way."""
    while True:
        raw = ws.receive()
        assert raw["type"] == "websocket.send", raw
        message = json.loads(raw.get("text") or "{}")
        if message.get("type") == kind:
            return dict(message)


def hello(ws: Any, lang: str, voice: str = "woman") -> None:
    ws.send_text(json.dumps({"lang": lang, "voice": voice}))


def say_something(ws: Any) -> None:
    ws.send_bytes(TONE)
    ws.send_bytes(SILENCE)


def test_each_person_hears_the_other_in_their_own_language(
    client: TestClient, fake: FakeSarvam
) -> None:
    room = client.post("/call/rooms").json()["id"]
    with (
        client.websocket_connect(f"/call/ws/{room}") as a,
        client.websocket_connect(f"/call/ws/{room}") as b,
    ):
        hello(a, "hi-IN", "man")
        assert until(a, "room")["other"] is None
        hello(b, "kn-IN")
        assert until(b, "room")["other"] == "hi-IN"
        assert until(a, "room")["other"] == "kn-IN"

        say_something(a)
        caption = until(b, "caption")
        assert caption["translated"] == "kn-IN: rent is 50,000"
        assert caption["mine"] is False
        assert caption["doubt"] == "numbers"
        assert b.receive_bytes() + b.receive_bytes() == b"\1\0\2\0"
        assert until(a, "caption")["mine"] is True

        say_something(b)
        assert until(a, "caption")["translated"].startswith("hi-IN")
    assert [s[1:] for s in fake.spoken] == [("kn-IN", "man", "happy"), ("hi-IN", "woman", "happy")]


def test_a_failed_turn_does_not_end_the_call(client: TestClient, fake: FakeSarvam) -> None:
    room = client.post("/call/rooms").json()["id"]
    with (
        client.websocket_connect(f"/call/ws/{room}") as a,
        client.websocket_connect(f"/call/ws/{room}") as b,
    ):
        hello(a, "hi-IN")
        hello(b, "en-IN")
        until(b, "room")
        fake.fail_next = True
        say_something(a)
        until(a, "missed")
        fake.feeling_down = True
        say_something(a)
        assert until(b, "caption")["feeling"] == "neutral"


def test_nothing_is_sent_to_sarvam_while_someone_waits_alone(
    client: TestClient, fake: FakeSarvam
) -> None:
    room = client.post("/call/rooms").json()["id"]
    with client.websocket_connect(f"/call/ws/{room}") as a:
        hello(a, "hi-IN")
        say_something(a)
        with client.websocket_connect(f"/call/ws/{room}") as b:
            hello(b, "en-IN")
            until(b, "room")
    assert fake.heard == 0


def closed_with(ws: Any) -> int:
    with pytest.raises(WebSocketDisconnect) as closed:
        while True:
            ws.receive_json()
    return closed.value.code


def test_who_is_turned_away(client: TestClient) -> None:
    with client.websocket_connect("/call/ws/nope") as ws:
        assert closed_with(ws) == 4404
    room = client.post("/call/rooms").json()["id"]
    for bad in ("not json", "[]", '{"lang":"xx","voice":"woman"}', '{"lang":[],"voice":"woman"}'):
        with client.websocket_connect(f"/call/ws/{room}") as ws:
            ws.send_text(bad)
            assert closed_with(ws) == 4400
    with (
        client.websocket_connect(f"/call/ws/{room}") as a,
        client.websocket_connect(f"/call/ws/{room}") as b,
    ):
        hello(a, "hi-IN")
        hello(b, "en-IN")
        until(b, "room")
        with client.websocket_connect(f"/call/ws/{room}") as third:
            hello(third, "en-IN")
            assert closed_with(third) == 4409


def test_a_solo_call_is_answered_through_the_interpreter(
    client: TestClient, fake: FakeSarvam
) -> None:
    room = client.post("/call/rooms", json={"story": "bike"}).json()["id"]
    with client.websocket_connect(f"/call/ws/{room}") as me:
        hello(me, "hi-IN")
        assert until(me, "room")["other"] is None
        assert until(me, "room")["other"] == "kn-IN"
        assert until(me, "overheard")["who"] == "them"  # the driver, in Kannada
        caption = until(me, "caption")  # and what Convox made of it
        assert (caption["mine"], caption["translated"][:5]) == (False, "hi-IN")
        with client.websocket_connect(f"/call/ws/{room}") as stranger:
            hello(stranger, "hi-IN")
            assert closed_with(stranger) == 4409

        say_something(me)
        assert until(me, "caption")["mine"] is True
        assert until(me, "voice")["seconds"] >= 0.7
        assert until(me, "overheard")["who"] == "me"  # my line, as the driver hears it
        assert until(me, "caption")["mine"] is False  # the driver answered
        # the partner is told only the translation, never what I really said
        assert fake.replies[0][-1] == ("them", "kn-IN: rent is 50,000")

        fake.reply_down = True
        say_something(me)
        until(me, "missed")
        for _ in range(MAX_LINES - 3):
            say_something(me)
            until(me, "missed")
        until(me, "done")


def test_a_finished_solo_call_frees_its_line(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("convox.room.SOLO_EMPTY_SECONDS", 0)
    for _ in range(3):  # the test server has two lines
        room = client.post("/call/rooms", json={"story": "bike"}).json()["id"]
        with client.websocket_connect(f"/call/ws/{room}") as me:
            hello(me, "hi-IN")
            until(me, "room")


def test_unknown_calls_and_what_can_be_called(client: TestClient) -> None:
    assert client.post("/call/rooms", json={"story": "nope"}).status_code == 404
    listed = client.get("/call/stories").json()
    assert [s["key"] for s in listed["stories"]] == list(STORIES)
    assert "persona" not in listed["stories"][0]
    codes = {x["code"] for x in listed["languages"]}
    assert codes == set(LANGUAGES) == set(IN_ENGLISH) == set(SCRIPT) == {lang for lang, _ in VOICES}


async def test_the_partner_stays_in_their_language_and_speech_waits_its_turn(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def no_wait(_: float) -> None: ...

    monkeypatch.setattr("convox.sarvam.asyncio.sleep", no_wait)
    says, busy = ["Basavaraj: ಸರಿ\nಇನ್ನೊಂದು", "OK, coming"], [429, 429, 200, 429, 429, 429]

    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/text-to-speech/stream":
            return httpx.Response(busy.pop(0), content=b"\1\2")
        return httpx.Response(200, json={"choices": [{"message": {"content": says.pop(0)}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        sarvam = Sarvam(http, "key", "m")
        assert await sarvam.reply(STORIES["bike"], [("them", "ಗೇಟ್ 2")]) == "ಸರಿ"
        with pytest.raises(ValueError):
            await sarvam.reply(STORIES["bike"], [("them", "ಗೇಟ್ 2")])
        assert [c async for c in sarvam.speak("ಸರಿ", "kn-IN", "man", "neutral")] == [b"\1\2"]
        with pytest.raises(httpx.HTTPStatusError):
            _ = [c async for c in sarvam.speak("ಸರಿ", "kn-IN", "man", "neutral")]


def test_calls_are_limited(client: TestClient) -> None:
    assert client.post("/call/rooms").status_code == 200
    assert client.post("/call/rooms").status_code == 200
    assert client.post("/call/rooms").status_code == 503


async def test_an_empty_room_frees_its_line_but_coming_back_restores_the_time(
    fake: FakeSarvam,
) -> None:
    class Phone:
        async def send_json(self, data: Any) -> None: ...
        async def send_bytes(self, data: bytes) -> None: ...

    room = Room(fake, max_seconds=600)
    empty = room.ends_at
    me = await room.join(Phone(), "hi-IN", "man")
    joined = room.ends_at
    assert joined - empty > 400
    await room.leave(me)
    assert joined - room.ends_at > 400
    await room.join(Phone(), "hi-IN", "man")
    assert room.ends_at == joined


async def test_a_phone_cannot_send_audio_forever(fake: FakeSarvam) -> None:
    class Phone:
        async def send_json(self, data: Any) -> None: ...
        async def send_bytes(self, data: bytes) -> None: ...

    room = Room(fake, max_seconds=1)
    me = await room.join(Phone(), "hi-IN", "man")
    results = [await room.hear(me, SILENCE) for _ in range(32)]
    assert results[0] is True and results[-1] is False


def test_pages(client: TestClient) -> None:
    for path in ("/", "/call", "/call/abc", "/healthz"):
        assert client.get(path).status_code == 200
    page = client.get("/call").text
    for path in re.findall(r'"(/call/static/[^"?]+)', page) + ["/call/static/mic.js"]:
        assert client.get(path).status_code == 200, path


def test_a_click_is_not_a_turn_and_speech_is() -> None:
    def turns(pcm: bytes) -> int:
        d = TurnDetector()
        frames = (pcm[i : i + FRAME_BYTES] for i in range(0, len(pcm), FRAME_BYTES))
        return sum(d.push(f) is not None for f in frames)

    assert turns(TONE[: FRAME_BYTES * 6] + SILENCE) == 0
    assert turns(TONE + SILENCE) == 1


def test_numbers() -> None:
    assert numbers.find("₹१५,००० and 5:30, ೧೨") == ["15000", "5:30", "12"]
    assert not numbers.changed("किराया 15,000 है", "Rent is 15000")
    assert numbers.changed("Flat 4821", "Flat 421")
    assert not numbers.changed("पंद्रह हज़ार", "15,000")
    # "3rd floor" may become a word, but no other number may go missing
    assert not numbers.changed("3ನೇ ಮಹಡಿ, ಮನೆ 304", "तीसरी मंज़िल, घर 304")
    assert not numbers.changed("तीसरी मंज़िल, घर 304", "3rd floor, flat 304")
    assert numbers.changed("3ನೇ ಮಹಡಿ, ಮನೆ 304", "4थी मंज़िल, घर 304")
    assert numbers.changed("3ನೇ ಮಹಡಿ, ಮನೆ 304", "तीसरी मंज़िल")
    assert numbers.changed("5 मिनट में आता हूँ", "ನಿಮಿಷಗಳಲ್ಲಿ ಬರ್ತೀನಿ")


def test_long_text_is_split_without_losing_words() -> None:
    text = "यह एक वाक्य है। " * 60
    pieces = split(text)
    assert all(len(p) <= 450 for p in pieces)
    assert " ".join(pieces).split() == text.split()
    assert split("") == []
    assert split("a" * 1000) == ["a" * 450, "a" * 450, "a" * 100]


async def test_what_is_sent_to_sarvam() -> None:
    sent: list[tuple[str, Any]] = []

    async def odd_chunks() -> AsyncIterator[bytes]:
        for chunk in (b"\1", b"\2\3\4\5", b"\6"):
            yield chunk

    def answer(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        assert request.headers["api-subscription-key"] == "key"
        sent.append((path, None if path == "/speech-to-text" else json.loads(request.content)))
        if path == "/speech-to-text":
            return httpx.Response(200, json={"transcript": " hi "})
        if path == "/v2/systemone":
            sure = 0.9 if sent[-1][1]["state"] == "yay" else 0.4
            result = {"choice": "happy", "probabilities": {"happy": sure}}
            return httpx.Response(200, json={"answers": {"feeling": result}})
        return httpx.Response(200, content=odd_chunks())

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        plain, felt = Sarvam(http, "key", "m"), Sarvam(http, "key", "m", tts_feeling=True)
        assert await plain.transcribe(TONE, "en-IN") == "hi"
        assert await plain.feeling("yay") == "happy"
        assert await plain.feeling("hmm") == "neutral"  # not sure enough
        audio = [c async for c in felt.speak("hello", "en-IN", "man", "happy")]
        assert b"".join(audio) == bytes([1, 2, 3, 4, 5, 6])
        assert all(len(c) % 2 == 0 for c in audio)
        assert sent[-1][1]["text"] == "<happy>hello"
        _ = [c async for c in plain.speak("hello", "en-IN", "man", "happy")]
        assert sent[-1][1]["text"] == "hello"


@pytest.mark.parametrize(
    ("said", "llm", "mayura", "expected"),
    [
        ("Come at 5", "5 बजे आइए", None, ("5 बजे आइए", "")),
        ("Flat 4821", "फ्लैट 421", "फ्लैट 4821", ("फ्लैट 4821", "")),
        ("Flat 4821", "फ्लैट 421", "फ्लैट 48", ("फ्लैट 421", "numbers")),
        ("Help me", "उल्टा", "मदद कीजिए", ("मदद कीजिए", "")),
        ("Help me", "उल्टा", "उल्टा", ("उल्टा", "meaning")),
        ("Help me", "Help me", "मदद कीजिए", ("मदद कीजिए", "")),  # not translated at all
        ("Help me", 500, "मदद कीजिए", ("मदद कीजिए", "")),
        ("Help me", "उल्टा", 500, ("उल्टा", "meaning")),
        ("Help me", 500, 500, None),
    ],
)
async def test_a_translation_is_checked_before_it_is_spoken(
    said: str, llm: str | int, mayura: str | int | None, expected: tuple[str, str] | None
) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if request.url.path == "/v2/systemone":
            reversed_meaning = body["state"]["translation"] == "उल्टा"  # "upside down"
            return httpx.Response(200, json={"answers": {"ok": {"noul": 1 - reversed_meaning}}})
        if request.url.path == "/translate":
            assert body["speaker_gender"] == "Male"
            reply = mayura
        else:
            assert "A man's voice will say it" in body["messages"][0]["content"]
            reply = llm
        assert reply is not None, "Mayura should not have been asked"
        if isinstance(reply, int):
            return httpx.Response(reply)
        choices = [{"message": {"content": f"<said>{reply}</said>"}}]
        return httpx.Response(200, json={"translated_text": reply, "choices": choices})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        sarvam = Sarvam(http, "key", "m")
        assert await sarvam.translate(said, "en-IN", "en-IN", "man") == (said, "")
        if expected:
            assert await sarvam.translate(said, "en-IN", "hi-IN", "man") == expected
        else:
            with pytest.raises(RuntimeError):
                await sarvam.translate(said, "en-IN", "hi-IN", "man")


async def test_the_call_goes_on_if_the_checker_is_down() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v2/systemone":
            return httpx.Response(503)
        return httpx.Response(200, json={"choices": [{"message": {"content": "मदद कीजिए"}}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        result = await Sarvam(http, "key", "m").translate("Help me", "en-IN", "hi-IN", "man")
        assert result == ("मदद कीजिए", "")


def test_settings() -> None:
    with pytest.raises(SystemExit):
        load({})
    with pytest.raises(SystemExit):
        load({"SARVAM_API_KEY": "k", "MAX_ROOMS": "lots"})
    s = load({"SARVAM_API_KEY": "k", "MAX_ROOMS": "9", "TTS_FEELING": "1"})
    assert (s.max_rooms, s.tts_feeling, s.max_daily) == (9, True, 100)
