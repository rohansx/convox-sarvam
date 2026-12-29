"""A real rider and customer call without microphones: speaks lines into a running server.

    uv run python simulate.py [http://localhost:8000]

Uses SARVAM_API_KEY to make the speech, so it spends a few credits.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time

import httpx
import websockets

from convox.audio import FRAME_BYTES, RATE
from convox.sarvam import API, VOICES

LINES = [
    ("hi-IN", "नमस्ते, मैं आपका ऑर्डर लेकर गेट नंबर दो पर खड़ा हूँ। कौन सी मंज़िल पर आना है?"),
    ("kn-IN", "ಮೂರನೇ ಮಹಡಿ, ಮನೆ ನಂಬರ್ 304. ಲಿಫ್ಟ್ ನಂಬರ್ 2."),
    ("hi-IN", "ठीक है, पाँच मिनट में आता हूँ। बहुत शुक्रिया!"),
]


async def speech(http: httpx.AsyncClient, lang: str, text: str) -> bytes:
    r = await http.post(
        f"{API}/text-to-speech/stream",
        headers={"api-subscription-key": os.environ["SARVAM_API_KEY"]},
        json={
            "text": text,
            "language_code": lang,
            "model": "bulbul:v4-flash",
            "speaker": VOICES[lang, "man"],
            "speech_sample_rate": RATE,
            "output_audio_codec": "linear16",
        },
    )
    r.raise_for_status()
    return r.content


async def listen(ws: websockets.ClientConnection, voice_at: list[float]) -> None:
    """Print captions as they arrive and note when each stretch of speech begins."""
    last = 0.0
    async for message in ws:
        now = time.monotonic()
        if isinstance(message, bytes):
            if now - last > 1:
                voice_at.append(now)
            last = now
            continue
        m = json.loads(message)
        if m["type"] == "caption" and not m["mine"]:
            print(f"{m['said']}\n  -> {m['translated']}")
            print(f"  feeling: {m['feeling']}, doubt: {m['doubt'] or 'none'}")


async def main(base: str) -> None:
    async with httpx.AsyncClient(timeout=30) as http:
        pcms = await asyncio.gather(*(speech(http, lang, text) for lang, text in LINES))
        r = await http.post(f"{base}/call/rooms")
        r.raise_for_status()
    url = f"{base.replace('http', 'ws', 1)}/call/ws/{r.json()['id']}"
    async with websockets.connect(url) as hindi, websockets.connect(url) as kannada:
        people = {"hi-IN": hindi, "kn-IN": kannada}
        voice_at: list[float] = []
        async with asyncio.TaskGroup() as tasks:
            for lang, ws in people.items():
                await ws.send(json.dumps({"lang": lang, "voice": "woman"}))
                tasks.create_task(listen(ws, voice_at))
            for (lang, _), pcm in zip(LINES, pcms, strict=True):
                voice_at.clear()
                for i in range(0, len(pcm), FRAME_BYTES):  # in real time, like a microphone
                    await people[lang].send(pcm[i : i + FRAME_BYTES])
                    await asyncio.sleep(0.02)
                stopped = time.monotonic()
                for _ in range(300):  # six seconds of silence: time to translate and speak
                    await people[lang].send(bytes(FRAME_BYTES))
                    await asyncio.sleep(0.02)
                after = [f"{t - stopped:.1f} s" for t in voice_at]
                print(f"  voice started, counted from the end of the line: {after}")
            for ws in people.values():
                await ws.close()


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000"))
