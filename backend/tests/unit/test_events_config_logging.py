import json
import logging
import pytest
from pydantic import ValidationError
from app.core.config import Settings
from app.core.logging import log_event
from app.models.events import parse_client_event

def values(**more):
    base=dict(DEEPGRAM_API_KEY='deepgram-secret', GROQ_API_KEY='groq-secret', ELEVENLABS_API_KEY='eleven-secret', ELEVENLABS_VOICE_ID='voice', LIVEKIT_URL='ws://localhost:7880', LIVEKIT_API_KEY='key-secret', LIVEKIT_API_SECRET='secret-secret')
    base.update(more); return base

def test_required_settings_use_exact_names_and_do_not_leak_values():
    with pytest.raises(ValueError) as error:
        Settings(GROQ_API='old', DEEPGRAM_API='old')
    text=str(error.value)
    assert 'DEEPGRAM_API_KEY' in text and 'GROQ_API_KEY' in text
    assert 'old' not in text
    assert Settings(**values()).PCM_QUEUE_FRAMES == 2500

def test_cross_field_validation_and_event_protocol_are_strict():
    with pytest.raises(ValueError): Settings(**values(ALLOW_MISSING_ORIGIN_IN_DEVELOPMENT=True))
    assert parse_client_event('{"version":1,"type":"playback.hard_cut","session_id":"s","generation_id":2}').generation_id == 2
    with pytest.raises(ValidationError): parse_client_event('{"type":"client.ready","session_id":"s","extra":1}')

def test_logging_redacts_fields_named_key_or_secret(caplog):
    with caplog.at_level(logging.INFO, logger='voice_agent'):
        log_event('provider', api_key='never-log', api_secret='also-never', session_id='safe')
    payload=json.loads(caplog.messages[-1])
    assert payload == {'event':'provider', 'session_id':'safe'}
