import asyncio
import pytest
from app.services.generation import GenerationRequest, GenerationRunner

class Groq:
    async def stream(self, _):
        for token in ('Hello ', 'world. ', 'More text.'):
            yield token

class Sink:
    def __init__(self): self.started=[]; self.frames=[]; self.finished=[]; self.cuts=[]
    async def start_generation(self, gid): self.started.append(gid)
    async def write(self,gid,frame): self.frames.append((gid,frame))
    async def finish(self,gid): self.finished.append(gid)
    def hard_cut(self,gid): self.cuts.append(gid)
    async def close(self): pass

class Eleven:
    def __init__(self): self.sent=[]; self.flushed=[]; self._flush=asyncio.Event()
    async def __aenter__(self): return self
    async def __aexit__(self,*_): pass
    async def send_text(self,text): self.sent.append(text)
    async def flush(self,text): self.flushed.append(text); self._flush.set()
    async def audio(self):
        await self._flush.wait()
        yield b'\x01\x02' * 240
        return

@pytest.mark.asyncio
async def test_generation_fans_out_text_and_sends_one_final_flush_then_pcm_sentinel():
    eleven=Eleven(); sink=Sink(); text=[]
    runner=GenerationRunner(Groq(), lambda: eleven, is_current=lambda gid: gid == 1)
    await runner.run(GenerationRequest('s','t',1,'question'), sink, text.append)
    assert ''.join(text) == 'Hello world. More text.'
    assert eleven.sent == ['Hello world.', ' More text.']
    assert eleven.flushed == ['']
    assert sink.started == [1] and sink.finished == [1]
    assert sink.frames and len(sink.frames[0][1]) == 480

@pytest.mark.asyncio
async def test_stale_generation_does_not_write_or_finish():
    eleven=Eleven(); sink=Sink()
    runner=GenerationRunner(Groq(), lambda: eleven, is_current=lambda _: False)
    await runner.run(GenerationRequest('s','t',1,'question'), sink, lambda _: None)
    assert sink.started == [1] and sink.frames == [] and sink.finished == []

class FailingEleven(Eleven):
    async def audio(self):
        await self._flush.wait()
        raise RuntimeError('provider failed')
        yield b''

class LongGroq:
    async def stream(self, _):
        for token in ('One. ', 'Two. ', 'Three.'):
            yield token

@pytest.mark.asyncio
async def test_tts_failure_is_recoverable_for_text_but_never_finishes_audio():
    sink=Sink(); text=[]; eleven=FailingEleven()
    runner=GenerationRunner(LongGroq(), lambda: eleven, is_current=lambda gid: gid == 1)
    await runner.run(GenerationRequest('s','t',1,'question'), sink, text.append)
    assert ''.join(text) == 'One. Two. Three.'
    assert sink.finished == []
    assert sink.cuts == [1]

@pytest.mark.asyncio
async def test_tts_segment_byte_capacity_is_released_when_consumer_dequeues():
    from app.services.generation import BoundedSegmentQueue
    queue=BoundedSegmentQueue(max_segments=1, max_bytes=3)
    await queue.put('abc', .01)
    assert queue.queued_bytes == 3
    assert await queue.get() == 'abc'
    assert queue.queued_bytes == 0
    await queue.put('xyz', .01)
    assert queue.queued_bytes == 3
    await queue.abort()
    assert queue.queued_bytes == 0

@pytest.mark.asyncio
async def test_generation_reports_false_for_spoken_output_failure_after_text_drains():
    sink=Sink(); text=[]
    completed = await GenerationRunner(LongGroq(), lambda: FailingEleven(), is_current=lambda _: True).run(
        GenerationRequest('s', 'turn-1', 1, 'question'), sink, text.append)
    assert completed is False
    assert ''.join(text) == 'One. Two. Three.'
    assert sink.finished == []

@pytest.mark.asyncio
async def test_generation_reports_true_only_after_audio_finish():
    sink=Sink()
    completed = await GenerationRunner(Groq(), Eleven, is_current=lambda _: True).run(
        GenerationRequest('s', 'turn-1', 1, 'question'), sink, lambda _: True)
    assert completed is True
    assert sink.finished == [1]
