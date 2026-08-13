"""Versioned JSON control protocol. Binary WebSocket messages are microphone audio."""
from __future__ import annotations

from typing import Any, Literal, TypeAlias
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

PROTOCOL_VERSION = 1

class Event(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = PROTOCOL_VERSION
    type: str

class GenerationEvent(Event):
    session_id: str
    turn_id: str
    generation_id: int

class SessionReady(Event):
    type: Literal["session.ready"] = "session.ready"
    session_id: str
    room_name: str
    participant_identity: str
    track_name: str
    livekit_url: str
    token: str

class TurnStarted(GenerationEvent):
    type: Literal["turn.started"] = "turn.started"

class AssistantTextDelta(GenerationEvent):
    type: Literal["assistant.text.delta"] = "assistant.text.delta"
    text: str

class AssistantState(GenerationEvent):
    type: Literal["assistant.state"] = "assistant.state"
    state: Literal["speaking", "completed", "failed"]

class AssistantInterrupted(GenerationEvent):
    type: Literal["assistant.interrupted"] = "assistant.interrupted"
    qualified_interrupt_at_ms: int

class ErrorEvent(Event):
    type: Literal["error"] = "error"
    session_id: str | None = None
    turn_id: str | None = None
    generation_id: int | None = None
    code: str
    message: str
    recoverable: bool = False

class ClientReady(Event):
    type: Literal["client.ready"] = "client.ready"
    session_id: str

class PlaybackHardCut(Event):
    type: Literal["playback.hard_cut"] = "playback.hard_cut"
    session_id: str
    generation_id: int

ServerEvent: TypeAlias = SessionReady | TurnStarted | AssistantTextDelta | AssistantState | AssistantInterrupted | ErrorEvent
ClientEvent: TypeAlias = ClientReady | PlaybackHardCut
_CLIENT_ADAPTER = TypeAdapter(ClientReady | PlaybackHardCut)
_SERVER_ADAPTER = TypeAdapter(ServerEvent)

def parse_client_event(payload: str | bytes | dict[str, Any]) -> ClientEvent:
    return _CLIENT_ADAPTER.validate_json(payload) if not isinstance(payload, dict) else _CLIENT_ADAPTER.validate_python(payload)

def dump_event(event: Event) -> str:
    return event.model_dump_json(exclude_none=True)
