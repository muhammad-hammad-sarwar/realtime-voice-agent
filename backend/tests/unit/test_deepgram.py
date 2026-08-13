import asyncio
import pytest
from app.providers.deepgram import _Connection

class Context:
    async def __aexit__(self, *_): pass
class Socket:
    async def send_media(self, _: bytes): pass

@pytest.mark.asyncio
async def test_deepgram_listening_task_failure_is_observed_before_media_send():
    async def fail():
        raise RuntimeError('listener failed')
    task=asyncio.create_task(fail())
    await asyncio.sleep(0)
    connection=_Connection(Context(), Socket(), task)
    with pytest.raises(RuntimeError, match='Deepgram listening failed'):
        await connection.send_media(b'audio')
    await connection.close()
