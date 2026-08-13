from app.api.audio_ws import build_session_ready
from app.audio.livekit_publisher import LiveKitMetadata


def test_session_ready_identifies_the_remote_assistant_publisher() -> None:
    metadata = LiveKitMetadata(
        room_name="room-1",
        browser_identity="browser-only",
        assistant_identity="assistant-remote",
        track_name="assistant-audio",
        browser_token="browser-subscribe-token",
        livekit_url="ws://localhost:7880",
    )

    event = build_session_ready("session-1", metadata)

    assert event.participant_identity == "assistant-remote"
    assert event.participant_identity != metadata.browser_identity
    assert event.track_name == "assistant-audio"
    assert event.token == "browser-subscribe-token"
