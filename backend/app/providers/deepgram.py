"""Deepgram Flux callback adapter with observed listening-task failures."""
from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

from deepgram import AsyncDeepgramClient
from deepgram.core.events import EventType

class DeepgramFlux:
    def __init__(self, client: AsyncDeepgramClient) -> None: self.client = client

    async def connect(self, on_event: Callable[[dict[str, Any]], None]) -> "_Connection":
        context = self.client.listen.v2.connect(model="flux-general-en", eot_threshold="0.5", eot_timeout_ms="500")
        connection = await context.__aenter__()
        connection.on(EventType.MESSAGE, lambda message: on_event(message if isinstance(message, dict) else message.model_dump()))
        return _Connection(context, connection, asyncio.create_task(connection.start_listening()))

class _Connection:
    def __init__(self, context: Any, connection: Any, listening_task: asyncio.Task[None]) -> None:
        self.context, self.connection, self.listening_task = context, connection, listening_task

    def _raise_listening_error(self) -> None:
        if self.listening_task.done() and not self.listening_task.cancelled():
            error = self.listening_task.exception()
            if error is not None: raise RuntimeError("Deepgram listening failed") from error

    async def send_media(self, data: bytes) -> None:
        self._raise_listening_error()
        await self.connection.send_media(data)
        self._raise_listening_error()

    async def wait_failure(self) -> None:
        try:
            await asyncio.shield(self.listening_task)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            raise RuntimeError("Deepgram listening failed") from exc
        raise RuntimeError("Deepgram listening stopped")

    async def close(self) -> None:
        if not self.listening_task.done(): self.listening_task.cancel()
        await asyncio.gather(self.listening_task, return_exceptions=True)
        await self.context.__aexit__(None, None, None)
