import asyncio
import pytest
from app.core.turn_manager import TurnManager

@pytest.mark.asyncio
async def test_turn_manager_emits_only_current_transcript_and_clears_it():
    emitted = []
    manager = TurnManager(debounce_ms=1)
    manager.set_callback(emitted.append)
    manager.on_update("first")
    manager.on_update("second")
    await asyncio.sleep(.02)
    assert emitted == ["second"]
    assert manager.transcript == ""
    assert manager.pending_task is None

@pytest.mark.asyncio
async def test_cancel_and_close_are_idempotent():
    manager = TurnManager(debounce_ms=100)
    manager.on_update("speech")
    manager.cancel_pending(); manager.cancel_pending()
    await manager.close(); await manager.close()
    assert manager.pending_task is None
