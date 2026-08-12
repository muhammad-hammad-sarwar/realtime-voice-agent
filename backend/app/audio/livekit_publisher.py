"""Explicit LiveKit room lifecycle and bounded PCM publisher."""
from __future__ import annotations

import asyncio
import contextlib
import secrets
from dataclasses import dataclass
from datetime import timedelta

from livekit import api, rtc
from livekit.protocol import room as room_proto

from app.audio.pcm import FRAME_BYTES, SAMPLES_PER_FRAME
from app.audio.protocols import AudioSink, PCM_COMPLETED
from app.core.config import Settings
from app.core.logging import log_event

ASSISTANT_TRACK_NAME = "assistant-audio"

@dataclass(frozen=True)
class LiveKitMetadata:
    room_name: str
    browser_identity: str
    assistant_identity: str
    track_name: str
    browser_token: str
    livekit_url: str

class LiveKitPublisher(AudioSink):
    def __init__(self, settings: Settings, api_client: api.LiveKitAPI) -> None:
        self.settings, self.api_client = settings, api_client
        self.metadata: LiveKitMetadata | None = None
        self._room: rtc.Room | None = None
        self._source: rtc.AudioSource | None = None
        self._queue: asyncio.Queue[tuple[int, bytes | object]] = asyncio.Queue(maxsize=settings.PCM_QUEUE_FRAMES)
        self._generation_id: int | None = None
        self._worker: asyncio.Task[None] | None = None
        self._worker_error: BaseException | None = None
        self._created_room = False
        self._closed = False

    async def create_and_publish(self) -> LiveKitMetadata:
        room_name = f"voice-{secrets.token_urlsafe(18)}"
        browser_identity = f"browser-{secrets.token_urlsafe(12)}"
        assistant_identity = f"assistant-{secrets.token_urlsafe(12)}"
        await self.api_client.room.create_room(room_proto.CreateRoomRequest(name=room_name))
        self._created_room = True
        browser_token = self._token(browser_identity, room_name, publish=False, subscribe=True)
        assistant_token = self._token(assistant_identity, room_name, publish=True, subscribe=False)
        self.metadata = LiveKitMetadata(room_name, browser_identity, assistant_identity, ASSISTANT_TRACK_NAME,
                                        browser_token, self.settings.LIVEKIT_URL)
        self._room = rtc.Room()
        self._source = rtc.AudioSource(24_000, 1, queue_size_ms=self.settings.LIVEKIT_SOURCE_QUEUE_MS)
        try:
            await self._room.connect(self.settings.LIVEKIT_URL, assistant_token)
            track = rtc.LocalAudioTrack.create_audio_track(ASSISTANT_TRACK_NAME, self._source)
            await self._room.local_participant.publish_track(track)
        except BaseException:
            await self.close()
            raise
        return self.metadata

    def _token(self, identity: str, room_name: str, *, publish: bool, subscribe: bool) -> str:
        return (api.AccessToken(self.settings.LIVEKIT_API_KEY.get_secret_value(), self.settings.LIVEKIT_API_SECRET.get_secret_value())
                .with_identity(identity).with_ttl(timedelta(seconds=self.settings.LIVEKIT_TOKEN_TTL_SECONDS))
                .with_grants(api.VideoGrants(room_join=True, room=room_name, can_publish=publish,
                    can_subscribe=subscribe, can_publish_data=False)).to_jwt())

    def _observe_worker(self, task: asyncio.Task[None]) -> None:
        if task.cancelled():
            return
        error = task.exception()
        if error is not None:
            self._worker_error = error
            generation_id = self._generation_id
            if generation_id is not None:
                self.hard_cut(generation_id)
            log_event("livekit.publisher_failed", generation_id=generation_id, error_type=type(error).__name__)

    def _raise_worker_error(self) -> None:
        if self._worker_error is not None:
            raise RuntimeError("LiveKit audio publishing failed") from self._worker_error

    async def start_generation(self, generation_id: int) -> None:
        if self._closed or self._source is None:
            raise RuntimeError("LiveKit publisher is unavailable")
        self._raise_worker_error()
        old_generation = self._generation_id
        if old_generation is not None:
            # Never clear a new generation when replacing an old one.
            self.hard_cut(old_generation)
        self._generation_id = generation_id
        self._worker_error = None
        self._worker = asyncio.create_task(self._consume(generation_id))
        self._worker.add_done_callback(self._observe_worker)

    async def write(self, generation_id: int, frame: bytes) -> None:
        await asyncio.sleep(0)
        self._raise_worker_error()
        if generation_id != self._generation_id:
            log_event("pcm.stale_dropped", generation_id=generation_id, reason="generation_invalid")
            return
        if len(frame) != FRAME_BYTES:
            raise ValueError("PCM frame must be exactly 480 bytes")
        try:
            await asyncio.wait_for(self._queue.put((generation_id, frame)), self.settings.PCM_QUEUE_PROGRESS_TIMEOUT_SECONDS)
        except TimeoutError as exc:
            raise TimeoutError("PCM queue made no progress") from exc

    async def finish(self, generation_id: int) -> None:
        self._raise_worker_error()
        if generation_id != self._generation_id:
            return
        await asyncio.wait_for(self._queue.put((generation_id, PCM_COMPLETED)), self.settings.PCM_QUEUE_PROGRESS_TIMEOUT_SECONDS)
        worker = self._worker
        if worker:
            try:
                await worker
            except asyncio.CancelledError:
                raise
            except Exception:
                # The callback recorded the original failure and hard-cut synchronously.
                pass
        self._raise_worker_error()

    def hard_cut(self, generation_id: int) -> None:
        if generation_id != self._generation_id:
            return
        self._generation_id = None
        while True:
            try:
                self._queue.get_nowait()
            except asyncio.QueueEmpty:
                break
            self._queue.task_done()
        if self._worker and not self._worker.done():
            self._worker.cancel()
        if self._source:
            self._source.clear_queue()
        log_event("audio.hard_cut", generation_id=generation_id)

    async def _consume(self, generation_id: int) -> None:
        while not self._closed:
            queued_generation, item = await self._queue.get()
            try:
                if queued_generation != self._generation_id or queued_generation != generation_id:
                    log_event("pcm.stale_dropped", generation_id=queued_generation, reason="worker_generation_invalid")
                    continue
                if item is PCM_COMPLETED:
                    await asyncio.wait_for(self._source.wait_for_playout(), self.settings.PCM_QUEUE_PROGRESS_TIMEOUT_SECONDS)  # type: ignore[union-attr]
                    log_event("audio.playout_drained", generation_id=generation_id)
                    self._generation_id = None
                    return
                frame = rtc.AudioFrame(item, 24_000, 1, SAMPLES_PER_FRAME)  # type: ignore[arg-type]
                await asyncio.wait_for(self._source.capture_frame(frame), self.settings.PCM_QUEUE_PROGRESS_TIMEOUT_SECONDS)  # type: ignore[union-attr]
            finally:
                self._queue.task_done()

    async def close(self) -> None:
        if self._closed:
            return
        if self._generation_id is not None:
            self.hard_cut(self._generation_id)
        self._closed = True
        if self._worker:
            with contextlib.suppress(asyncio.CancelledError, RuntimeError):
                await self._worker
        if self._room:
            with contextlib.suppress(Exception):
                await self._room.disconnect()
        if self._created_room and self.metadata:
            try:
                await self.api_client.room.delete_room(room_proto.DeleteRoomRequest(room=self.metadata.room_name))
            except Exception as exc:
                if "not found" not in str(exc).lower():
                    raise
            finally:
                self._created_room = False
