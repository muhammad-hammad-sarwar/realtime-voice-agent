import pytest
from starlette.datastructures import Headers
from app.core.config import Settings
from app.services.admission import AdmissionController, AdmissionRejected, CLOSE_ORIGIN_REJECTED, CLOSE_OVERLOADED

class Socket:
    def __init__(self, origin=None, forwarded=None, host="10.0.0.1"):
        values={}
        if origin: values['origin']=origin
        if forwarded: values['x-forwarded-for']=forwarded
        self.headers=Headers(values)
        self.client=type('Client', (), {'host':host})()

def settings(**extra):
    return Settings(DEEPGRAM_API_KEY='x',GROQ_API_KEY='x',ELEVENLABS_API_KEY='x',ELEVENLABS_VOICE_ID='x',LIVEKIT_URL='ws://localhost:7880',LIVEKIT_API_KEY='x',LIVEKIT_API_SECRET='x', **extra)

@pytest.mark.asyncio
async def test_origin_and_capacity_and_release():
    controller=AdmissionController(settings(MAX_ACTIVE_SESSIONS=1, MAX_SESSIONS_PER_IP=1))
    with pytest.raises(AdmissionRejected) as missing: await controller.acquire(Socket())
    assert missing.value.code == CLOSE_ORIGIN_REJECTED
    lease=await controller.acquire(Socket('http://localhost:3000'))
    with pytest.raises(AdmissionRejected) as capacity: await controller.acquire(Socket('http://localhost:3000', host='10.0.0.2'))
    assert capacity.value.code == CLOSE_OVERLOADED
    await lease.release()
    assert controller.active_total == 0

@pytest.mark.asyncio
async def test_forwarded_headers_are_spoof_ignored_unless_explicitly_trusted():
    sock=Socket('http://localhost:3000', forwarded='203.0.113.7', host='10.0.0.1')
    assert AdmissionController(settings()).client_ip(sock) == '10.0.0.1'
    assert AdmissionController(settings(TRUST_PROXY_HEADERS=True)).client_ip(sock) == '203.0.113.7'
