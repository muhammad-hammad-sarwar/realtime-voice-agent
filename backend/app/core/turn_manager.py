"""One-debounce, current-transcript turn boundary detector."""
from __future__ import annotations

import asyncio
import inspect
import time
from collections.abc import Awaitable, Callable

TurnCallback = Callable[[str], Awaitable[None] | None]

class TurnManager:
    def __init__(self, debounce_ms: int = 2000, *, clock: Callable[[], float] = time.monotonic) -> None:
        self.debounce_seconds = debounce_ms / 1000
        self._clock = clock
        self._transcript = ""
        self._last_voice_at = 0.0
        self._pending_task: asyncio.Task[None] | None = None
        self._callback: TurnCallback | None = None
        self._closed = False

    @property
    def transcript(self) -> str:
        return self._transcript

    @property
    def pending_task(self) -> asyncio.Task[None] | None:
        return self._pending_task

    def set_callback(self, callback: TurnCallback) -> None:
        self._callback = callback

    def on_update(self, text: str) -> None:
        if self._closed:
            return
        transcript = text.strip()
        if not transcript:
            return
        self._transcript = transcript
        self._last_voice_at = self._clock()
        self._schedule()

    def on_resume(self) -> None:
        self.cancel_pending()

    def on_end_of_turn(self) -> None:
        if not self._closed and self._transcript:
            self._schedule()

    def _schedule(self) -> None:
        self.cancel_pending()
        self._pending_task = asyncio.create_task(self._wait_and_emit())

    async def _wait_and_emit(self) -> None:
        try:
            await asyncio.sleep(self.debounce_seconds)
            remaining = self.debounce_seconds - (self._clock() - self._last_voice_at)
            if remaining > 0:
                await asyncio.sleep(remaining)
            transcript = self._transcript
            if self._closed or not transcript:
                return
            self._transcript = ""
            if self._callback:
                result = self._callback(transcript)
                if inspect.isawaitable(result):
                    await result
        except asyncio.CancelledError:
            raise
        finally:
            if asyncio.current_task() is self._pending_task:
                self._pending_task = None

    def cancel_pending(self) -> None:
        task, self._pending_task = self._pending_task, None
        if task and not task.done():
            task.cancel()

    async def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.cancel_pending()
