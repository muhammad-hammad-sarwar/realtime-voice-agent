import asyncio
import base64
import json
import pytest
import websockets
from app.providers.elevenlabs import ElevenLabsOptions, ElevenLabsStream

@pytest.mark.asyncio
async def test_stream_protocol_uses_auto_mode_header_order_and_one_flush():
    received=[]
    async def handler(websocket):
        async for raw in websocket:
            received.append(json.loads(raw))
            if received[-1].get('flush'):
                await websocket.send(json.dumps({'audio':base64.b64encode(b'\x01\x02').decode()}))
                await websocket.send(json.dumps({'isFinal':True}))
                return
    server=await websockets.serve(handler, '127.0.0.1', 0)
    port=server.sockets[0].getsockname()[1]
    options=ElevenLabsOptions('api','voice', endpoint=f'ws://127.0.0.1:{port}')
    stream=ElevenLabsStream(options)
    try:
        async with stream:
            await stream.send_text('first')
            await stream.send_text('second')
            await stream.flush()
            assert [item async for item in stream.audio()] == [b'\x01\x02']
        assert received[0]['voice_settings'] and received[1:] == [{'text':'first'}, {'text':'second'}, {'text':'','flush':True}]
    finally:
        server.close(); await server.wait_closed()
