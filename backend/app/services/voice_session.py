"""Session-owned generation epoch, barge-in gate, and non-blocking teardown."""
from __future__ import annotations

import asyncio
import inspect
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from app.audio.protocols import AudioSink
from app.core.logging import log_event

Teardown = Callable[[int], Awaitable[None] | None]
InterruptEmitter = Callable[[int, int, str], Awaitable[None] | None]

@dataclass(frozen=True)
class Interrupt:
    generation_id: int
    turn_id: str
    qualified_at_ms: int

class VoiceSession:
    def __init__(self, audio_sink: AudioSink, *, session_id: str | None = None,
                 qualification_window_seconds: float = .75, hard_cut_target_seconds: float = .25,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.session_id = session_id or str(uuid.uuid4())
        self.audio_sink = audio_sink
        self.qualification_window_seconds, self.hard_cut_target_seconds = qualification_window_seconds, hard_cut_target_seconds
        self._clock = clock
        self._generation_id = 0
        self._active_generation: int | None = None
        self._turn_ids: dict[int, str] = {}
        self._armed_at: float | None = None
        self._teardown_tasks: set[asyncio.Task[None]] = set()
        self._interrupt_tasks: set[asyncio.Task[object]] = set()
        self._closed = False
        self._interrupt_at: dict[int, float] = {}

    @property
    def generation_id(self) -> int: return self._generation_id
    @property
    def active_generation_id(self) -> int | None: return self._active_generation
    @property
    def closed(self) -> bool: return self._closed

    def start_generation(self, turn_id: str | None = None) -> int:
        if self._closed: raise RuntimeError("session is closed")
        self._generation_id += 1
        self._active_generation = self._generation_id
        self._turn_ids[self._generation_id] = turn_id or str(uuid.uuid4())
        return self._generation_id

    def turn_id(self, generation_id: int) -> str:
        return self._turn_ids[generation_id]

    def is_current(self, generation_id: int) -> bool:
        return not self._closed and self._active_generation == generation_id

    def on_turn_signal(self) -> None:
        if self._active_generation is not None and not self._closed: self._armed_at = self._clock()

    def on_update(self, transcript: str, *, teardown: Teardown, emit_interrupt: InterruptEmitter) -> Interrupt | None:
        if not transcript.strip() or self._armed_at is None or self._active_generation is None or self._closed: return None
        if self._clock() - self._armed_at > self.qualification_window_seconds:
            self._armed_at = None
            return None
        generation_id = self._active_generation
        self._armed_at = None
        self._generation_id += 1
        self._active_generation = None
        qualified_at = self._clock()
        self._interrupt_at[generation_id] = qualified_at
        self.audio_sink.hard_cut(generation_id)
        interrupt = Interrupt(generation_id, self.turn_id(generation_id), int(qualified_at * 1000))
        try:
            emitted = emit_interrupt(interrupt.generation_id, interrupt.qualified_at_ms, interrupt.turn_id)
        except TypeError:
            # Compatibility for internal two-argument callbacks; route callbacks receive turn_id.
            emitted = emit_interrupt(interrupt.generation_id, interrupt.qualified_at_ms)  # type: ignore[call-arg]
        if inspect.isawaitable(emitted):
            task = asyncio.create_task(emitted); self._interrupt_tasks.add(task); task.add_done_callback(self._interrupt_tasks.discard)
        self._schedule_teardown(generation_id, teardown)
        return interrupt

    def _schedule_teardown(self, generation_id: int, teardown: Teardown) -> None:
        async def run() -> None:
            result = teardown(generation_id)
            if inspect.isawaitable(result): await result
        task = asyncio.create_task(run()); self._teardown_tasks.add(task); task.add_done_callback(self._teardown_tasks.discard)

    def playback_hard_cut(self, generation_id: int) -> float | None:
        started = self._interrupt_at.pop(generation_id, None)
        if started is None: return None
        elapsed = self._clock() - started
        log_event("playback.hard_cut", session_id=self.session_id, generation_id=generation_id,
                  tail_ms=round(elapsed * 1000, 2), above_target=elapsed > self.hard_cut_target_seconds)
        return elapsed

    async def close(self) -> None:
        if self._closed: return
        self._closed = True
        if self._active_generation is not None:
            self.audio_sink.hard_cut(self._active_generation); self._active_generation = None
        tasks = [*self._interrupt_tasks, *self._teardown_tasks]
        for task in tasks: task.cancel()
        if tasks: await asyncio.gather(*tasks, return_exceptions=True)
        # Session owns the room publisher so lifespan shutdown deletes rooms before its API client closes.
        await self.audio_sink.close()
