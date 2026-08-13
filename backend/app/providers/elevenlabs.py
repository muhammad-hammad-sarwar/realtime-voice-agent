"""ElevenLabs stream-input wire protocol, intentionally using auto mode only."""
from __future__ import annotations

import asyncio
import base64
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from urllib.parse import quote

from websockets.asyncio.client import connect

@dataclass(frozen=True)
class ElevenLabsOptions:
    api_key: str
    voice_id: str
    max_queue: int = 8
    max_size: int = 2 * 1024 * 1024
    first_audio_timeout: float = 5
    message_timeout: float = 10
    inactivity_timeout: int = 20
    endpoint: str = "wss://api.elevenlabs.io"

class ElevenLabsStream:
    def __init__(self, options: ElevenLabsOptions) -> None:
        self.options = options
        self._socket = None
        self._flushed = False

    @property
    def url(self) -> str:
        return (f"{self.options.endpoint.rstrip('/')}/v1/text-to-speech/{quote(self.options.voice_id)}/stream-input"
                f"?model_id=eleven_flash_v2_5&output_format=pcm_24000&auto_mode=true"
                f"&inactivity_timeout={self.options.inactivity_timeout}")

    async def __aenter__(self) -> "ElevenLabsStream":
        self._socket = await connect(self.url, additional_headers={"xi-api-key": self.options.api_key},
                                     max_queue=self.options.max_queue, max_size=self.options.max_size)
        await self._send({"text": " ", "voice_settings": {"stability": .5, "similarity_boost": .75}})
        return self

    async def __aexit__(self, *_: object) -> None:
        await self.close()

    async def _send(self, message: dict[str, object]) -> None:
        if not self._socket:
            raise RuntimeError("ElevenLabs stream is not connected")
        await self._socket.send(json.dumps(message))

    async def send_text(self, text: str) -> None:
        if self._flushed:
            raise RuntimeError("cannot send after flush")
        if text:
            await self._send({"text": text})

    async def flush(self, remainder: str = "") -> None:
        if self._flushed:
            raise RuntimeError("flush was already sent")
        self._flushed = True
        await self._send({"text": remainder, "flush": True})

    async def audio(self) -> AsyncIterator[bytes]:
        if not self._socket:
            raise RuntimeError("ElevenLabs stream is not connected")
        first = True
        while True:
            try:
                raw = await asyncio.wait_for(self._socket.recv(), self.options.first_audio_timeout if first else self.options.message_timeout)
            except TimeoutError as exc:
                raise TimeoutError("ElevenLabs made no progress") from exc
            first = False
            try:
                message = json.loads(raw)
            except (TypeError, json.JSONDecodeError) as exc:
                raise ValueError("ElevenLabs returned malformed JSON") from exc
            if message.get("error"):
                raise RuntimeError("ElevenLabs returned an error")
            audio = message.get("audio")
            if audio:
                try:
                    yield base64.b64decode(audio, validate=True)
                except (ValueError, TypeError) as exc:
                    raise ValueError("ElevenLabs returned invalid base64 audio") from exc
            if message.get("isFinal"):
                return

    async def close(self) -> None:
        if self._socket:
            socket, self._socket = self._socket, None
            await socket.close()
