"""Independent Groq browser-text and sentence-safe spoken-output fan-out."""
from __future__ import annotations

import asyncio
import contextlib
import inspect
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import TypeAlias

from app.audio.pcm import PCMFramer
from app.audio.protocols import AudioSink
from app.audio.text_buffer import SentenceBuffer
from app.core.logging import log_event, monotonic_ms

TextEmitResult: TypeAlias = bool | None | Awaitable[bool | None]
TextEmitter = Callable[[str], TextEmitResult]
_SEGMENT_END = object()


class BoundedSegmentQueue:
    """A single-producer/single-consumer TTS queue bounded by count and UTF-8 bytes."""

    def __init__(self, *, max_segments: int, max_bytes: int) -> None:
        self.max_segments, self.max_bytes = max_segments, max_bytes
        self._items: deque[str | object] = deque()
        self._bytes = 0
        self._aborted = False
        self._changed = asyncio.Condition()

    @property
    def queued_bytes(self) -> int:
        return self._bytes

    async def put(self, item: str | object, timeout: float) -> None:
        size = len(item.encode("utf-8")) if isinstance(item, str) else 0
        if isinstance(item, str) and size > self.max_bytes:
            raise TimeoutError("TTS text segment exceeds byte capacity")
        async with self._changed:
            def accepted() -> bool:
                return self._aborted or (len(self._items) < self.max_segments and self._bytes + size <= self.max_bytes)
            try:
                await asyncio.wait_for(self._changed.wait_for(accepted), timeout)
            except TimeoutError as exc:
                raise TimeoutError("TTS text queue made no progress") from exc
            if self._aborted:
                raise RuntimeError("TTS text queue was aborted")
            self._items.append(item)
            self._bytes += size
            self._changed.notify_all()

    async def get(self) -> str | object:
        async with self._changed:
            await self._changed.wait_for(lambda: self._aborted or bool(self._items))
            if self._aborted:
                raise RuntimeError("TTS text queue was aborted")
            item = self._items.popleft()
            if isinstance(item, str):
                self._bytes -= len(item.encode("utf-8"))
            self._changed.notify_all()
            return item

    async def abort(self) -> None:
        async with self._changed:
            self._aborted = True
            self._items.clear()
            self._bytes = 0
            self._changed.notify_all()


@dataclass(frozen=True)
class GenerationRequest:
    session_id: str
    turn_id: str
    generation_id: int
    utterance: str


class GenerationRunner:
    def __init__(self, groq: object, elevenlabs_factory: Callable[[], object], *,
                 is_current: Callable[[int], bool], text_budget_bytes: int = 64 * 1024,
                 tts_segments: int = 32, tts_budget_bytes: int = 32 * 1024,
                 queue_progress_timeout: float = 2) -> None:
        self.groq, self.elevenlabs_factory, self.is_current = groq, elevenlabs_factory, is_current
        # text_budget_bytes is enforced by the caller-owned bounded text emitter.
        self.text_budget_bytes = text_budget_bytes
        self.tts_segments, self.tts_budget_bytes = tts_segments, tts_budget_bytes
        self.queue_progress_timeout = queue_progress_timeout
        self._cancelled = False

    async def run(self, request: GenerationRequest, audio_sink: AudioSink, text_emitter: TextEmitter) -> bool:
        self._cancelled = False
        framer = PCMFramer()
        segments = BoundedSegmentQueue(max_segments=self.tts_segments, max_bytes=self.tts_budget_bytes)
        sentence_buffer = SentenceBuffer()
        started_at = monotonic_ms()
        text_truncated = False
        tts_failed = asyncio.Event()
        tts_task: asyncio.Task[bool] | None = None

        async def emit_text(value: str) -> None:
            """Offer text independently of spoken output; budget rejection emits one marker."""
            nonlocal text_truncated
            if not value:
                return
            result = text_emitter(value)
            accepted = await result if inspect.isawaitable(result) else result
            if accepted is False and not text_truncated:
                text_truncated = True
                marker = text_emitter("[assistant text truncated]")
                if inspect.isawaitable(marker):
                    await marker
                log_event("browser_text.truncated", session_id=request.session_id, generation_id=request.generation_id)

        async def fail_tts(exc: Exception) -> None:
            if tts_failed.is_set():
                return
            tts_failed.set()
            await segments.abort()
            audio_sink.hard_cut(request.generation_id)
            if tts_task and tts_task is not asyncio.current_task() and not tts_task.done():
                tts_task.cancel()
            log_event("spoken_output.error", session_id=request.session_id, generation_id=request.generation_id,
                      error_type=type(exc).__name__)

        async def tts_worker() -> bool:
            stream = self.elevenlabs_factory()
            sender: asyncio.Task[None] | None = None
            try:
                async with stream:
                    async def send_segments() -> None:
                        while True:
                            item = await segments.get()
                            if item is _SEGMENT_END:
                                await stream.flush("")  # exactly one terminal flush
                                return
                            if not self.is_current(request.generation_id):
                                return
                            await stream.send_text(item)  # type: ignore[arg-type]

                    sender = asyncio.create_task(send_segments())
                    async for pcm in stream.audio():
                        if not self.is_current(request.generation_id):
                            return False
                        for frame in framer.push(pcm):
                            await audio_sink.write(request.generation_id, frame)
                    for frame in framer.finalize():
                        await audio_sink.write(request.generation_id, frame)
                    await sender
                    return True
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await fail_tts(exc)
                return False
            finally:
                if sender and not sender.done():
                    sender.cancel()
                    with contextlib.suppress(asyncio.CancelledError, RuntimeError):
                        await sender

        await audio_sink.start_generation(request.generation_id)
        tts_task = asyncio.create_task(tts_worker())
        try:
            async for delta in self.groq.stream(request.utterance):
                if self._cancelled or not self.is_current(request.generation_id):
                    return False
                # Text is always offered first and continues after spoken output fails.
                await emit_text(delta)
                if tts_failed.is_set():
                    continue
                for segment in sentence_buffer.push(delta):
                    try:
                        await segments.put(segment, self.queue_progress_timeout)
                    except (TimeoutError, RuntimeError) as exc:
                        await fail_tts(exc)
                        break
            if not tts_failed.is_set():
                for segment in sentence_buffer.flush():
                    try:
                        await segments.put(segment, self.queue_progress_timeout)
                    except (TimeoutError, RuntimeError) as exc:
                        await fail_tts(exc)
                        break
            if not tts_failed.is_set():
                try:
                    await segments.put(_SEGMENT_END, self.queue_progress_timeout)
                except (TimeoutError, RuntimeError) as exc:
                    await fail_tts(exc)
            completed_result = await asyncio.gather(tts_task, return_exceptions=True)
            completed_tts = completed_result[0] is True
            if completed_tts and not tts_failed.is_set() and self.is_current(request.generation_id):
                await audio_sink.finish(request.generation_id)
                log_event("generation.completed", session_id=request.session_id, generation_id=request.generation_id,
                          duration_ms=monotonic_ms() - started_at)
                return True
            return False
        except asyncio.CancelledError:
            audio_sink.hard_cut(request.generation_id)
            raise
        finally:
            if not tts_task.done():
                tts_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await tts_task
            await segments.abort()

    def cancel(self) -> None:
        # The route owns and cancels the task it created. This flag is retained for cooperative checks.
        self._cancelled = True
