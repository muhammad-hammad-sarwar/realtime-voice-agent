"""Validated runtime configuration for the voice pipeline.

Only the names declared here are accepted for credentials.  In particular, the
old DEEPGRAM_API/GROQ_API aliases are deliberately not supported.
"""
from __future__ import annotations

from functools import lru_cache
from urllib.parse import urlparse
from typing import Annotated

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=True, env_ignore_empty=True)

    DEEPGRAM_API_KEY: SecretStr
    GROQ_API_KEY: SecretStr
    ELEVENLABS_API_KEY: SecretStr
    ELEVENLABS_VOICE_ID: str = Field(min_length=1)
    LIVEKIT_URL: str = Field(min_length=1)
    LIVEKIT_API_KEY: SecretStr
    LIVEKIT_API_SECRET: SecretStr

    def __init__(self, **values: object) -> None:
        # Pydantic's default errors echo input; startup errors must name variables, never values.
        try:
            # Explicit construction is deterministic and must not inherit developer .env values.
            if values:
                super().__init__(_env_file=None, **values)
            else:
                super().__init__()
        except ValidationError as exc:
            names = sorted({str(error["loc"][0]) for error in exc.errors() if error.get("loc")})
            raise ValueError("Invalid settings: " + ", ".join(names)) from None

    MODEL_NAME: str = "llama-3.3-70b-versatile"
    AUDIO_SAMPLE_RATE: int = 24_000
    AUDIO_CHANNELS: int = 1
    AUDIO_FRAME_MS: int = 10
    LIVEKIT_TOKEN_TTL_SECONDS: int = Field(default=600, ge=60, le=3600)
    ALLOWED_ORIGINS: Annotated[tuple[str, ...], NoDecode] = ("http://localhost:3000",)
    ALLOW_MISSING_ORIGIN_IN_DEVELOPMENT: bool = False
    DEVELOPMENT_MODE: bool = False
    MAX_ACTIVE_SESSIONS: int = Field(default=100, ge=1)
    MAX_SESSIONS_PER_IP: int = Field(default=3, ge=1)
    TRUST_PROXY_HEADERS: bool = False
    DEEPGRAM_MEDIA_QUEUE_CHUNKS: int = Field(default=16, ge=1)
    MAX_AUDIO_CHUNK_BYTES: int = Field(default=256 * 1024, ge=1)
    CONTROL_QUEUE_CAPACITY: int = Field(default=32, ge=1)
    CONTROL_SEND_TIMEOUT_SECONDS: float = Field(default=0.2, gt=0)
    TEXT_BUFFER_BYTES: int = Field(default=64 * 1024, ge=1)
    TEXT_QUEUE_EVENTS: int = Field(default=32, ge=1)
    TEXT_SEND_TIMEOUT_SECONDS: float = Field(default=2, gt=0)
    TTS_QUEUE_SEGMENTS: int = Field(default=32, ge=1)
    TTS_QUEUE_BYTES: int = Field(default=32 * 1024, ge=1)
    TTS_QUEUE_PROGRESS_TIMEOUT_SECONDS: float = Field(default=2, gt=0)
    ELEVENLABS_MAX_QUEUE: int = Field(default=8, ge=1)
    ELEVENLABS_MAX_SIZE_BYTES: int = Field(default=2 * 1024 * 1024, ge=1)
    ELEVENLABS_FIRST_AUDIO_TIMEOUT_SECONDS: float = Field(default=5, gt=0)
    ELEVENLABS_MESSAGE_TIMEOUT_SECONDS: float = Field(default=10, gt=0)
    ELEVENLABS_INACTIVITY_TIMEOUT_SECONDS: int = Field(default=20, ge=1)
    PCM_QUEUE_FRAMES: int = Field(default=2500, ge=1)
    PCM_QUEUE_PROGRESS_TIMEOUT_SECONDS: float = Field(default=2, gt=0)
    LIVEKIT_SOURCE_QUEUE_MS: int = Field(default=100, ge=1)
    BARGE_IN_WINDOW_SECONDS: float = Field(default=0.75, gt=0)
    PLAYBACK_HARD_CUT_TARGET_SECONDS: float = Field(default=0.25, gt=0)

    @field_validator("ALLOWED_ORIGINS", mode="before")
    @classmethod
    def split_origins(cls, value: object) -> tuple[str, ...]:
        if isinstance(value, str):
            return tuple(origin.strip() for origin in value.split(",") if origin.strip())
        return tuple(value)  # type: ignore[arg-type]

    @field_validator("ALLOWED_ORIGINS")
    @classmethod
    def validate_origins(cls, origins: tuple[str, ...]) -> tuple[str, ...]:
        if not origins:
            raise ValueError("ALLOWED_ORIGINS must not be empty")
        for origin in origins:
            parsed = urlparse(origin)
            if parsed.scheme not in {"http", "https"} or not parsed.netloc or origin.endswith("/"):
                raise ValueError("ALLOWED_ORIGINS must contain exact http(s) origins without a trailing slash")
        return origins

    @model_validator(mode="after")
    def validate_audio_limits(self) -> "Settings":
        expected_frame_bytes = self.AUDIO_SAMPLE_RATE * self.AUDIO_CHANNELS * 2 * self.AUDIO_FRAME_MS // 1000
        if (self.AUDIO_SAMPLE_RATE, self.AUDIO_CHANNELS, self.AUDIO_FRAME_MS) != (24_000, 1, 10):
            raise ValueError("AUDIO_SAMPLE_RATE, AUDIO_CHANNELS, and AUDIO_FRAME_MS must be 24000, 1, and 10")
        if self.PCM_QUEUE_FRAMES * expected_frame_bytes != 1_200_000:
            raise ValueError("PCM_QUEUE_FRAMES must provide exactly 1,200,000 bytes of 10 ms PCM")
        if self.ALLOW_MISSING_ORIGIN_IN_DEVELOPMENT and not self.DEVELOPMENT_MODE:
            raise ValueError("ALLOW_MISSING_ORIGIN_IN_DEVELOPMENT requires DEVELOPMENT_MODE")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
