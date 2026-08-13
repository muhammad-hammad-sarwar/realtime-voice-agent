"""Deterministic route-level coverage for session.ready/client.ready lifecycle."""
from __future__ import annotations

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from app.api.audio_ws import router
from app.audio.livekit_publisher import LiveKitMetadata
from app.core.config import Settings
from app.services.admission import AdmissionController


class FakePublisher:
    instances: list["FakePublisher"] = []

    def __init__(self, settings: Settings, api_client: object) -> None:
        del settings, api_client
        self.closed = False
        self.metadata = LiveKitMetadata(
            room_name="room-route-test",
            browser_identity="browser-route-test",
            assistant_identity="assistant-route-test",
            track_name="assistant-audio",
            browser_token="subscribe-only-token",
            livekit_url="ws://livekit.test:7880",
        )
        self.instances.append(self)

    async def create_and_publish(self) -> LiveKitMetadata:
        return self.metadata

    def hard_cut(self, generation_id: int) -> None:
        del generation_id

    async def close(self) -> None:
        self.closed = True


class FailingPublisher(FakePublisher):
    async def create_and_publish(self) -> LiveKitMetadata:
        raise RuntimeError("RTC setup detail must not reach the browser")


class FakeDeepgramConnection:
    def __init__(self) -> None:
        self.media: list[bytes] = []
        self.closed = False

    async def send_media(self, data: bytes) -> None:
        self.media.append(data)

    async def close(self) -> None:
        self.closed = True


def settings() -> Settings:
    return Settings(
        DEEPGRAM_API_KEY="x",
        GROQ_API_KEY="x",
        ELEVENLABS_API_KEY="x",
        ELEVENLABS_VOICE_ID="voice",
        LIVEKIT_URL="ws://livekit.test:7880",
        LIVEKIT_API_KEY="key",
        LIVEKIT_API_SECRET="secret",
        ALLOWED_ORIGINS=("http://frontend.test",),
    )


def app_with(deepgram_factory: object) -> FastAPI:
    configured = settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = configured
        app.state.admission = AdmissionController(configured)
        app.state.sessions = set()
        app.state.livekit_api = object()
        app.state.deepgram_factory = deepgram_factory
        app.state.groq_factory = lambda: object()
        app.state.elevenlabs_factory = lambda: object()
        yield

    app = FastAPI(lifespan=lifespan)
    app.include_router(router)
    return app


def test_ready_then_client_ready_gates_binary_audio_and_cleans_up(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.api.audio_ws as module

    FakePublisher.instances.clear()
    connection = FakeDeepgramConnection()

    async def connect_deepgram(callback: object) -> FakeDeepgramConnection:
        del callback
        return connection

    monkeypatch.setattr(module, "LiveKitPublisher", FakePublisher)
    with TestClient(app_with(connect_deepgram)) as client:
        with client.websocket_connect(
            "/ws/audio", headers={"origin": "http://frontend.test"}
        ) as websocket:
            ready = json.loads(websocket.receive_text())
            assert ready == {
                "version": 1,
                "type": "session.ready",
                "session_id": ready["session_id"],
                "room_name": "room-route-test",
                "participant_identity": "assistant-route-test",
                "track_name": "assistant-audio",
                "livekit_url": "ws://livekit.test:7880",
                "token": "subscribe-only-token",
            }
            websocket.send_text(
                json.dumps(
                    {
                        "version": 1,
                        "type": "client.ready",
                        "session_id": ready["session_id"],
                    }
                )
            )
            websocket.send_bytes(b"unchanged-webm-opus")

    assert connection.media == [b"unchanged-webm-opus"]
    assert connection.closed
    assert FakePublisher.instances[-1].closed


def test_binary_audio_before_client_ready_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.api.audio_ws as module

    connection = FakeDeepgramConnection()

    async def connect_deepgram(callback: object) -> FakeDeepgramConnection:
        del callback
        return connection

    monkeypatch.setattr(module, "LiveKitPublisher", FakePublisher)
    with TestClient(app_with(connect_deepgram)) as client:
        with pytest.raises(Exception) as closed:
            with client.websocket_connect(
                "/ws/audio", headers={"origin": "http://frontend.test"}
            ) as websocket:
                websocket.receive_text()
                websocket.send_bytes(b"too-early")
                websocket.receive_text()

    assert getattr(closed.value, "code", None) == 4400
    assert connection.media == []


def test_livekit_setup_failure_has_safe_details(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.api.audio_ws as module

    async def unused_deepgram(callback: object) -> object:
        del callback
        raise AssertionError("input must not start when LiveKit setup fails")

    monkeypatch.setattr(module, "LiveKitPublisher", FailingPublisher)
    with TestClient(app_with(unused_deepgram)) as client:
        with client.websocket_connect(
            "/ws/audio", headers={"origin": "http://frontend.test"}
        ) as websocket:
            error = json.loads(websocket.receive_text())

    assert error == {
        "version": 1,
        "type": "error",
        "code": "livekit_setup_failed",
        "message": "Assistant audio could not be prepared.",
        "recoverable": False,
    }


def test_deepgram_start_failure_has_correlated_safe_details(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    import app.api.audio_ws as module

    async def fail_deepgram(callback: object) -> object:
        del callback
        raise RuntimeError("provider detail must not reach the browser")

    monkeypatch.setattr(module, "LiveKitPublisher", FakePublisher)
    with caplog.at_level("INFO", logger="voice_agent"):
        with TestClient(app_with(fail_deepgram)) as client:
            with client.websocket_connect(
                "/ws/audio", headers={"origin": "http://frontend.test"}
            ) as websocket:
                error = json.loads(websocket.receive_text())

    assert error["version"] == 1
    assert error["type"] == "error"
    assert error["session_id"]
    assert error["code"] == "speech_input_unavailable"
    assert error["message"] == "Speech recognition could not be started."
    assert error["recoverable"] is False
    record = next(json.loads(message) for message in caplog.messages if '"event":"audio_ws.error"' in message)
    assert record["session_id"] == error["session_id"]
    assert record["room_name"] == "room-route-test"
    assert record["phase"] == "initializing_input"
    assert record["error_code"] == "speech_input_unavailable"
    assert record["error_type"] == "RuntimeError"
    assert "provider detail" not in json.dumps(record)
