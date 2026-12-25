"""Settings, read once from the environment at startup."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    sarvam_key: str
    tts_model: str = "bulbul:v4-flash"
    tts_feeling: bool = False  # only for a TTS model that understands <happy>-style tags
    pause_ms: int = 700
    max_seconds: int = 600  # one call
    max_rooms: int = 5  # at the same time
    max_daily: int = 100  # calls per day: this server is public and every call spends credits


def load(env: Mapping[str, str] = os.environ) -> Settings:
    key = env.get("SARVAM_API_KEY", "").strip()
    if not key:
        raise SystemExit("Missing SARVAM_API_KEY. See .env.example.")

    def number(name: str, default: int) -> int:
        raw = env.get(name) or str(default)
        if not raw.isdecimal() or int(raw) < 1:
            raise SystemExit(f"{name} must be a whole number above 0, not {raw!r}")
        return int(raw)

    return Settings(
        sarvam_key=key,
        tts_model=env.get("TTS_MODEL") or Settings.tts_model,
        tts_feeling=env.get("TTS_FEELING") == "1",
        pause_ms=number("PAUSE_MS", Settings.pause_ms),
        max_seconds=number("MAX_CALL_SECONDS", Settings.max_seconds),
        max_rooms=number("MAX_ROOMS", Settings.max_rooms),
        max_daily=number("MAX_DAILY_CALLS", Settings.max_daily),
    )
