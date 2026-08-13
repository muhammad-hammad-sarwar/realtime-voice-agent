import asyncio
import pytest
from app.services.voice_session import VoiceSession

class Sink:
    def __init__(self): self.cuts=[]
    async def start_generation(self, _): pass
    async def write(self, _, __): pass
    async def finish(self, _): pass
    def hard_cut(self, generation_id): self.cuts.append(generation_id)
    async def close(self): pass

@pytest.mark.asyncio
async def test_qualified_interrupt_invalidates_then_clears_and_schedules_teardown():
    sink, calls = Sink(), []
    clock = [1.0]
    session = VoiceSession(sink, clock=lambda: clock[0])
    generation = session.start_generation()
    session.on_turn_signal()
    clock[0] += .5
    interrupt = session.on_update("interrupt", teardown=lambda gid: calls.append(("teardown", gid)),
                                  emit_interrupt=lambda gid, _: calls.append(("priority", gid)))
    assert interrupt and interrupt.generation_id == generation
    assert not session.is_current(generation)
    assert sink.cuts == [generation]
    await asyncio.sleep(0)
    assert calls == [("priority", generation), ("teardown", generation)]

@pytest.mark.asyncio
async def test_bare_or_late_update_does_not_interrupt_and_close_is_idempotent():
    sink = Sink(); clock=[0.0]
    session=VoiceSession(sink, clock=lambda:clock[0])
    session.start_generation()
    assert session.on_update("bare", teardown=lambda _: None, emit_interrupt=lambda *_: None) is None
    session.on_turn_signal(); clock[0]=1
    assert session.on_update("late", teardown=lambda _: None, emit_interrupt=lambda *_: None) is None
    await session.close(); await session.close()
    assert sink.cuts == [1]

@pytest.mark.asyncio
async def test_close_cancels_and_awaits_pending_interrupt_control_task():
    sink=Sink(); started=asyncio.Event(); cancelled=asyncio.Event()
    session=VoiceSession(sink)
    session.start_generation(); session.on_turn_signal()
    async def emit(*_):
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise
    session.on_update('interrupt', teardown=lambda _: None, emit_interrupt=emit)
    await started.wait()
    await session.close()
    assert cancelled.is_set()

@pytest.mark.asyncio
async def test_interrupt_carries_owning_turn_id_and_uses_configured_tail_threshold(caplog):
    sink=Sink(); clock=[0.0]; emitted=[]
    session=VoiceSession(sink, clock=lambda: clock[0], hard_cut_target_seconds=.1)
    generation=session.start_generation('turn-real')
    session.on_turn_signal(); clock[0] = .05
    session.on_update('new speech', teardown=lambda _: None,
                      emit_interrupt=lambda gid, at, turn_id: emitted.append((gid, at, turn_id)))
    assert emitted[0][2] == 'turn-real'
    clock[0] = .2
    assert session.playback_hard_cut(generation) == pytest.approx(.15)
    assert '"above_target":true' in caplog.text

@pytest.mark.asyncio
async def test_close_owns_audio_sink_cleanup_after_teardown_tasks():
    class ClosingSink(Sink):
        def __init__(self):
            super().__init__()
            self.closed = False
        async def close(self):
            self.closed = True
    sink=ClosingSink()
    session=VoiceSession(sink)
    await session.close()
    assert sink.closed is True
