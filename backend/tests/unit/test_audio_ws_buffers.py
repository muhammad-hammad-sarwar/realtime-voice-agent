import pytest
from app.api.audio_ws import BoundedTextSender
from app.models.events import AssistantTextDelta

def event(text: str, generation_id: int = 1) -> AssistantTextDelta:
    return AssistantTextDelta(session_id='s', turn_id='t', generation_id=generation_id, text=text)

@pytest.mark.asyncio
async def test_text_sender_enforces_utf8_byte_budget_and_releases_after_send():
    sender=BoundedTextSender(max_events=2, max_bytes=4)
    assert await sender.offer(event('éé'))
    assert not await sender.offer(event('x'))
    entry=await sender.get()
    await sender.done(entry)
    assert sender.queued_bytes == 0
    assert await sender.offer(event('abc', generation_id=2))

@pytest.mark.asyncio
async def test_text_sender_stops_accepting_after_truncation_without_tts_coupling():
    sender=BoundedTextSender(max_events=1, max_bytes=8)
    assert await sender.offer(event('first'))
    assert not await sender.offer(event('second'))
    entry=await sender.get(); await sender.done(entry)
    assert not await sender.offer(event('later'))

@pytest.mark.asyncio
async def test_text_sender_makes_one_truncation_marker_deliverable_within_bound():
    sender=BoundedTextSender(max_events=1, max_bytes=64)
    assert await sender.offer(event('queued delta'))
    assert not await sender.offer(event('would overflow'))
    marker='[assistant text truncated]'
    assert await sender.offer(event(marker), marker=True)
    entry=await sender.get()
    assert entry.event.text == marker
    await sender.done(entry)
    assert sender.queued_bytes == 0
