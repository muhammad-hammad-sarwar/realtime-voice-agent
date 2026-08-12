"""Hybrid browser-mic WebSocket and native LiveKit assistant-output endpoint."""
from __future__ import annotations

import asyncio
import contextlib
import uuid
from collections.abc import Awaitable
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, WebSocket
from starlette.websockets import WebSocketDisconnect

from app.audio.livekit_publisher import LiveKitPublisher
from app.core.logging import log_event
from app.core.turn_manager import TurnManager
from app.models.events import (AssistantInterrupted, AssistantState, AssistantTextDelta, ClientReady, TurnStarted,
                               ErrorEvent, PlaybackHardCut, SessionReady, dump_event, parse_client_event)
from app.services.admission import AdmissionController, AdmissionRejected
from app.services.generation import GenerationRequest, GenerationRunner
from app.services.voice_session import VoiceSession

router = APIRouter()


class SessionLifecycleError(RuntimeError):
    """A safely reportable session failure with no provider details."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.safe_message = message


@dataclass
class _TextEntry:
    event: AssistantTextDelta
    byte_count: int

class BoundedTextSender:
    """Coalesces adjacent deltas and bounds unsent text independently of TTS."""
    def __init__(self, *, max_events: int, max_bytes: int) -> None:
        self.queue: asyncio.Queue[_TextEntry] = asyncio.Queue(maxsize=max_events)
        self.max_bytes = max_bytes
        self.queued_bytes = 0
        self._lock = asyncio.Lock()
        self._truncated_generation: set[int] = set()

    async def offer(self, event: AssistantTextDelta, *, marker: bool = False) -> bool:
        size = len(event.text.encode("utf-8"))
        async with self._lock:
            if event.generation_id in self._truncated_generation and not marker:
                return False
            if self.queued_bytes + size > self.max_bytes or self.queue.full():
                if not marker:
                    self._truncated_generation.add(event.generation_id)
                    return False
                # Preserve the fixed bound while making the one truncation marker deliverable.
                # Discarding queued deltas is permitted only after text has been explicitly truncated.
                while (self.queued_bytes + size > self.max_bytes or self.queue.full()) and not self.queue.empty():
                    removed = self.queue.get_nowait()
                    self.queued_bytes -= removed.byte_count
                    self.queue.task_done()
                if self.queued_bytes + size > self.max_bytes or self.queue.full():
                    return False
            self.queue.put_nowait(_TextEntry(event, size))
            self.queued_bytes += size
            return True

    async def get(self) -> _TextEntry:
        return await self.queue.get()

    async def done(self, entry: _TextEntry) -> None:
        async with self._lock:
            self.queued_bytes -= entry.byte_count
            self.queue.task_done()


def build_session_ready(session_id: str, metadata: object) -> SessionReady:
    """Build browser connection metadata for the assistant remote track."""
    return SessionReady(session_id=session_id, room_name=metadata.room_name,
                        participant_identity=metadata.assistant_identity, track_name=metadata.track_name,
                        livekit_url=metadata.livekit_url, token=metadata.browser_token)

async def _send_with_timeout(websocket: WebSocket, event: object, timeout: float = .2) -> None:
    await asyncio.wait_for(websocket.send_text(dump_event(event)), timeout)

@router.websocket("/ws/audio")
async def audio_websocket(websocket: WebSocket) -> None:
    settings = websocket.app.state.settings
    admission: AdmissionController = websocket.app.state.admission
    lease = None
    publisher: LiveKitPublisher | None = None
    session: VoiceSession | None = None
    turn_manager: TurnManager | None = None
    connection: Any = None
    generation_task: asyncio.Task[None] | None = None
    priority: asyncio.Queue[object] = asyncio.Queue(maxsize=settings.CONTROL_QUEUE_CAPACITY)
    text = BoundedTextSender(max_events=settings.TEXT_QUEUE_EVENTS, max_bytes=settings.TEXT_BUFFER_BYTES)
    media_queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=settings.DEEPGRAM_MEDIA_QUEUE_CHUNKS)
    sender_tasks: list[asyncio.Task[None]] = []
    media_task: asyncio.Task[None] | None = None
    worker_failure: asyncio.Future[BaseException] | None = None
    observer_tasks: list[asyncio.Task[None]] = []
    ready = False
    phase = "admission"

    async def priority_sender() -> None:
        while True:
            event = await priority.get()
            try:
                await _send_with_timeout(websocket, event, settings.CONTROL_SEND_TIMEOUT_SECONDS)
            finally:
                priority.task_done()

    async def text_sender() -> None:
        while True:
            entry = await text.get()
            try:
                await _send_with_timeout(websocket, entry.event, settings.TEXT_SEND_TIMEOUT_SECONDS)
            finally:
                await text.done(entry)

    async def media_sender() -> None:
        while True:
            data = await media_queue.get()
            try:
                await asyncio.wait_for(connection.send_media(data), 1)
            except TimeoutError as exc:
                # Wake a receive blocked on the browser immediately; do not leave a dead worker hidden.
                with contextlib.suppress(Exception):
                    await websocket.close(code=4429, reason="deepgram_media_no_progress")
                raise RuntimeError("deepgram_media_no_progress") from exc
            finally:
                media_queue.task_done()

    async def send_priority(event: object) -> None:
        try:
            priority.put_nowait(event)
        except asyncio.QueueFull as exc:
            raise RuntimeError("priority control queue is full") from exc

    async def cancel_generation() -> None:
        nonlocal generation_task
        if generation_task and not generation_task.done():
            generation_task.cancel()
            await asyncio.gather(generation_task, return_exceptions=True)
        generation_task = None

    try:
        try:
            lease = await admission.acquire(websocket)
        except AdmissionRejected as rejected:
            await admission.reject_before_accept(websocket, rejected)
            return
        await websocket.accept()
        publisher = LiveKitPublisher(settings, websocket.app.state.livekit_api)
        phase = "initializing_livekit"
        try:
            metadata = await publisher.create_and_publish()
        except Exception as exc:
            raise SessionLifecycleError(
                "livekit_setup_failed", "Assistant audio could not be prepared."
            ) from exc
        session = VoiceSession(publisher, qualification_window_seconds=settings.BARGE_IN_WINDOW_SECONDS,
                               hard_cut_target_seconds=settings.PLAYBACK_HARD_CUT_TARGET_SECONDS)
        websocket.app.state.sessions.add(session)

        async def launch_generation(utterance: str) -> None:
            nonlocal generation_task
            assert session and publisher
            await cancel_generation()
            turn_id = str(uuid.uuid4())
            generation_id = session.start_generation(turn_id)
            await send_priority(TurnStarted(session_id=session.session_id, turn_id=turn_id, generation_id=generation_id))
            await send_priority(AssistantState(session_id=session.session_id, turn_id=turn_id,
                                generation_id=generation_id, state="speaking"))
            runner = GenerationRunner(websocket.app.state.groq_factory(), websocket.app.state.elevenlabs_factory,
                is_current=session.is_current, text_budget_bytes=settings.TEXT_BUFFER_BYTES,
                tts_segments=settings.TTS_QUEUE_SEGMENTS, tts_budget_bytes=settings.TTS_QUEUE_BYTES,
                queue_progress_timeout=settings.TTS_QUEUE_PROGRESS_TIMEOUT_SECONDS)
            async def emit_text(value: str) -> bool:
                event = AssistantTextDelta(session_id=session.session_id, turn_id=turn_id,
                                           generation_id=generation_id, text=value)
                return await text.offer(event, marker=value == "[assistant text truncated]")
            async def run_generation() -> None:
                try:
                    completed = await runner.run(GenerationRequest(session.session_id, turn_id, generation_id, utterance), publisher, emit_text)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    log_event("generation.failed", session_id=session.session_id, turn_id=turn_id,
                              generation_id=generation_id, error_type=type(exc).__name__)
                    await send_priority(ErrorEvent(session_id=session.session_id, turn_id=turn_id,
                        generation_id=generation_id, code="assistant_output_failed",
                        message="Assistant audio failed; you can continue speaking.", recoverable=True))
                    await send_priority(AssistantState(session_id=session.session_id, turn_id=turn_id,
                        generation_id=generation_id, state="failed"))
                    return
                if not completed and session.is_current(generation_id):
                    await send_priority(ErrorEvent(session_id=session.session_id, turn_id=turn_id,
                        generation_id=generation_id, code="assistant_output_failed",
                        message="Assistant audio failed; you can continue speaking.", recoverable=True))
                    await send_priority(AssistantState(session_id=session.session_id, turn_id=turn_id,
                        generation_id=generation_id, state="failed"))
                elif session.is_current(generation_id):
                    await send_priority(AssistantState(session_id=session.session_id, turn_id=turn_id,
                        generation_id=generation_id, state="completed"))
            generation_task = asyncio.create_task(run_generation())

        turn_manager = TurnManager()
        turn_manager.set_callback(launch_generation)

        def on_deepgram(message: dict[str, Any]) -> None:
            event = message.get("event")
            if event in {"StartOfTurn", "TurnResumed"}:
                session.on_turn_signal()
                if event == "TurnResumed": turn_manager.on_resume()
            elif event == "Update":
                transcript = str(message.get("transcript", ""))
                interrupt = session.on_update(transcript, teardown=lambda _: cancel_generation(),
                    emit_interrupt=lambda generation_id, at, turn_id: send_priority(AssistantInterrupted(
                        session_id=session.session_id, turn_id=turn_id, generation_id=generation_id,
                        qualified_interrupt_at_ms=at)))
                # Preserve the new speaker transcript even when it interrupted assistant output.
                turn_manager.on_update(transcript)
            elif event in {"EndOfTurn", "EagerEndOfTurn"}:
                turn_manager.on_end_of_turn()

        phase = "initializing_input"
        try:
            connection = await websocket.app.state.deepgram_factory(on_deepgram)
        except Exception as exc:
            raise SessionLifecycleError(
                "speech_input_unavailable", "Speech recognition could not be started."
            ) from exc
        log_event("audio_ws.input_ready", session_id=session.session_id)
        await _send_with_timeout(websocket, build_session_ready(session.session_id, metadata))
        log_event(
            "audio_ws.session_ready",
            session_id=session.session_id,
            room_name=metadata.room_name,
            assistant_identity=metadata.assistant_identity,
            track_name=metadata.track_name,
        )
        sender_tasks = [asyncio.create_task(priority_sender()), asyncio.create_task(text_sender())]
        media_task = asyncio.create_task(media_sender())
        worker_failure = asyncio.get_running_loop().create_future()

        def observe(task: asyncio.Task[object]) -> None:
            if task.cancelled() or worker_failure.done():
                return
            error = task.exception()
            if error is not None:
                worker_failure.set_result(error)
                asyncio.create_task(websocket.close(code=1011, reason="session_worker_failed"))

        for task in [*sender_tasks, media_task]:
            task.add_done_callback(observe)
        wait_failure = getattr(connection, "wait_failure", None)
        if wait_failure:
            deepgram_observer = asyncio.create_task(wait_failure())
            observer_tasks.append(deepgram_observer)
            deepgram_observer.add_done_callback(observe)

        phase = "waiting_client_ready"
        while True:
            receive_task = asyncio.create_task(websocket.receive())
            done, _ = await asyncio.wait({receive_task, worker_failure}, return_when=asyncio.FIRST_COMPLETED)
            if worker_failure in done:
                receive_task.cancel()
                await asyncio.gather(receive_task, return_exceptions=True)
                raise SessionLifecycleError("session_worker_failed", "The voice session ended.") from worker_failure.result()
            message = receive_task.result()
            if message["type"] == "websocket.disconnect": break
            data = message.get("bytes")
            if data is not None:
                if not ready:
                    await websocket.close(code=4400, reason="client_ready_required"); break
                if len(data) > settings.MAX_AUDIO_CHUNK_BYTES:
                    await websocket.close(code=4400, reason="audio_chunk_too_large"); break
                try:
                    media_queue.put_nowait(data)
                except asyncio.QueueFull:
                    await websocket.close(code=4429, reason="deepgram_media_overloaded"); break
                if media_task.done():
                    await websocket.close(code=4429, reason="deepgram_media_no_progress"); break
                continue
            payload = message.get("text")
            if payload is None: continue
            try: event = parse_client_event(payload)
            except Exception:
                await websocket.close(code=4400, reason="invalid_control_event"); break
            if isinstance(event, ClientReady):
                if event.session_id != session.session_id:
                    await websocket.close(code=4400, reason="session_mismatch"); break
                if not ready:
                    ready = True
                    phase = "active"
                    log_event("audio_ws.client_ready", session_id=session.session_id)
            elif isinstance(event, PlaybackHardCut) and event.session_id == session.session_id:
                session.playback_hard_cut(event.generation_id)
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        error_code = exc.code if isinstance(exc, SessionLifecycleError) else "session_error"
        error_message = exc.safe_message if isinstance(exc, SessionLifecycleError) else "The voice session ended."
        log_event(
            "audio_ws.error",
            session_id=session.session_id if session else None,
            room_name=publisher.metadata.room_name if publisher and publisher.metadata else None,
            phase=phase,
            error_code=error_code,
            error_type=type(exc.__cause__ if isinstance(exc, SessionLifecycleError) and exc.__cause__ else exc).__name__,
        )
        with contextlib.suppress(Exception):
            if websocket.application_state.value == 1:
                await _send_with_timeout(
                    websocket,
                    ErrorEvent(
                        session_id=session.session_id if session else None,
                        code=error_code,
                        message=error_message,
                        recoverable=False,
                    ),
                    .2,
                )
    finally:
        await cancel_generation()
        for task in [media_task, *sender_tasks, *observer_tasks]:
            if task: task.cancel()
        await asyncio.gather(*(task for task in [media_task, *sender_tasks, *observer_tasks] if task), return_exceptions=True)
        if turn_manager: await turn_manager.close()
        if session:
            await session.close(); websocket.app.state.sessions.discard(session)
        if connection:
            close = getattr(connection, "close", None)
            if close:
                with contextlib.suppress(Exception):
                    result = close()
                    if isinstance(result, Awaitable): await result
        if publisher:
            with contextlib.suppress(Exception): await publisher.close()
        if lease: await lease.release()
        with contextlib.suppress(Exception): await websocket.close()
