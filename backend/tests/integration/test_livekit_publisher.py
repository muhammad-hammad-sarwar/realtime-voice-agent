import asyncio
from types import SimpleNamespace
import pytest

from app.audio.livekit_publisher import LiveKitPublisher
from app.audio.pcm import FRAME_BYTES
from app.core.config import Settings

class FakeRoomService:
    def __init__(self): self.created=[]; self.deleted=[]
    async def create_room(self, request): self.created.append(request.name)
    async def delete_room(self, request): self.deleted.append(request.room)
class FakeAPI:
    def __init__(self): self.room=FakeRoomService()
class FakeSource:
    def __init__(self,*args,**kwargs): self.args=args;self.kwargs=kwargs;self.clears=0;self.frames=[]
    async def capture_frame(self, frame): self.frames.append(frame)
    async def wait_for_playout(self): return None
    def clear_queue(self): self.clears += 1
class FakeParticipant:
    async def publish_track(self, track): self.track=track
class FakeRoom:
    def __init__(self): self.local_participant=FakeParticipant(); self.connected=[]; self.disconnected=False
    async def connect(self,url,token): self.connected.append((url,token))
    async def disconnect(self): self.disconnected=True

def settings():
    return Settings(DEEPGRAM_API_KEY='x',GROQ_API_KEY='x',ELEVENLABS_API_KEY='x',ELEVENLABS_VOICE_ID='voice',LIVEKIT_URL='ws://localhost:7880',LIVEKIT_API_KEY='key',LIVEKIT_API_SECRET='secret')

@pytest.mark.asyncio
async def test_room_create_publish_finish_and_delete_use_bounded_source(monkeypatch):
    import app.audio.livekit_publisher as module
    source=FakeSource(24000, 1, queue_size_ms=100); room=FakeRoom()
    monkeypatch.setattr(module.rtc, 'AudioSource', lambda *a,**kw: source)
    monkeypatch.setattr(module.rtc, 'Room', lambda: room)
    monkeypatch.setattr(module.rtc.LocalAudioTrack, 'create_audio_track', lambda name, _: (name, 'track'))
    publisher=LiveKitPublisher(settings(), FakeAPI())
    metadata=await publisher.create_and_publish()
    assert metadata.room_name.startswith('voice-') and metadata.browser_identity != metadata.assistant_identity
    assert source.args == (24000, 1) and source.kwargs['queue_size_ms'] == 100
    assert publisher._queue.maxsize == 2500
    await publisher.start_generation(1)
    await publisher.write(1, b'\x00' * FRAME_BYTES)
    await publisher.finish(1)
    await publisher._queue.join()
    assert source.frames
    await publisher.close()
    assert publisher.api_client.room.deleted == [metadata.room_name]

@pytest.mark.asyncio
async def test_hard_cut_is_synchronous_invalidates_and_clears(monkeypatch):
    import app.audio.livekit_publisher as module
    source=FakeSource()
    publisher=LiveKitPublisher(settings(), FakeAPI())
    publisher._source=source
    await publisher.start_generation(8)
    publisher._queue.put_nowait((8, b'x' * FRAME_BYTES))
    publisher.hard_cut(8)
    assert publisher._generation_id is None
    assert publisher._queue.empty() and source.clears == 1

@pytest.mark.asyncio
async def test_starting_replacement_generation_hard_cuts_the_old_generation(monkeypatch):
    import app.audio.livekit_publisher as module
    source=FakeSource()
    publisher=LiveKitPublisher(settings(), FakeAPI())
    publisher._source=source
    await publisher.start_generation(1)
    await publisher.start_generation(2)
    assert publisher._generation_id == 2
    assert source.clears == 1
    await publisher.close()

@pytest.mark.asyncio
async def test_capture_worker_failure_is_observed_by_next_publisher_operation(monkeypatch):
    import app.audio.livekit_publisher as module
    class BrokenSource(FakeSource):
        async def capture_frame(self, frame):
            raise RuntimeError('capture failed')
    publisher=LiveKitPublisher(settings(), FakeAPI())
    publisher._source=BrokenSource()
    await publisher.start_generation(1)
    await publisher.write(1, b'x' * FRAME_BYTES)
    await asyncio.sleep(0)
    with pytest.raises(RuntimeError, match='LiveKit audio publishing failed'):
        await publisher.write(1, b'x' * FRAME_BYTES)
    assert publisher._generation_id is None
    await publisher.close()

@pytest.mark.asyncio
async def test_finish_waits_for_worker_and_propagates_capture_failure():
    class BrokenSource(FakeSource):
        async def capture_frame(self, frame):
            raise RuntimeError('capture failed')
    publisher=LiveKitPublisher(settings(), FakeAPI())
    publisher._source=BrokenSource()
    await publisher.start_generation(1)
    await publisher.write(1, b'x' * FRAME_BYTES)
    with pytest.raises(RuntimeError, match='LiveKit audio publishing failed'):
        await publisher.finish(1)
    assert publisher._generation_id is None
    await publisher.close()
