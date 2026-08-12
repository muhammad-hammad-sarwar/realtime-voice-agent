export type ProtocolVersion = 1;

export interface EventBase {
  version: ProtocolVersion;
  type: string;
}

export interface SessionReadyEvent extends EventBase {
  type: "session.ready";
  session_id: string;
  room_name: string;
  participant_identity: string;
  track_name: string;
  livekit_url: string;
  token: string;
}

export interface GenerationEvent extends EventBase {
  session_id: string;
  turn_id: string;
  generation_id: number;
}

export interface TurnStartedEvent extends GenerationEvent {
  type: "turn.started";
}

export interface AssistantTextDeltaEvent extends GenerationEvent {
  type: "assistant.text.delta";
  text: string;
}

export interface AssistantStateEvent extends GenerationEvent {
  type: "assistant.state";
  state: "speaking" | "completed" | "failed";
}

export interface AssistantInterruptedEvent extends GenerationEvent {
  type: "assistant.interrupted";
  qualified_interrupt_at_ms: number;
}

export interface ErrorEvent extends EventBase {
  type: "error";
  session_id?: string;
  turn_id?: string;
  generation_id?: number;
  code: string;
  message: string;
  recoverable: boolean;
}

export type ServerEvent =
  | SessionReadyEvent
  | TurnStartedEvent
  | AssistantTextDeltaEvent
  | AssistantStateEvent
  | AssistantInterruptedEvent
  | ErrorEvent;

export interface ClientReadyEvent extends EventBase {
  type: "client.ready";
  session_id: string;
}

export interface PlaybackHardCutEvent extends EventBase {
  type: "playback.hard_cut";
  session_id: string;
  generation_id: number;
}

export type ClientEvent = ClientReadyEvent | PlaybackHardCutEvent;

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null;

const isGenerationEvent = (value: Record<string, unknown>): boolean =>
  typeof value.session_id === "string" &&
  typeof value.turn_id === "string" &&
  typeof value.generation_id === "number";

export function parseServerEvent(payload: unknown): ServerEvent | null {
  if (!isRecord(payload) || payload.version !== 1 || typeof payload.type !== "string") {
    return null;
  }

  switch (payload.type) {
    case "session.ready":
      if (
        typeof payload.session_id === "string" &&
        typeof payload.room_name === "string" &&
        typeof payload.participant_identity === "string" &&
        typeof payload.track_name === "string" &&
        typeof payload.livekit_url === "string" &&
        typeof payload.token === "string"
      ) {
        return payload as unknown as SessionReadyEvent;
      }
      return null;
    case "turn.started":
      return isGenerationEvent(payload) ? (payload as unknown as TurnStartedEvent) : null;
    case "assistant.text.delta":
      return isGenerationEvent(payload) && typeof payload.text === "string"
        ? (payload as unknown as AssistantTextDeltaEvent)
        : null;
    case "assistant.state":
      return isGenerationEvent(payload) &&
        (payload.state === "speaking" || payload.state === "completed" || payload.state === "failed")
        ? (payload as unknown as AssistantStateEvent)
        : null;
    case "assistant.interrupted":
      return isGenerationEvent(payload) && typeof payload.qualified_interrupt_at_ms === "number"
        ? (payload as unknown as AssistantInterruptedEvent)
        : null;
    case "error":
      return typeof payload.code === "string" &&
        typeof payload.message === "string" &&
        typeof payload.recoverable === "boolean"
        ? (payload as unknown as ErrorEvent)
        : null;
    default:
      return null;
  }
}

export function clientReady(sessionId: string): ClientReadyEvent {
  return { version: 1, type: "client.ready", session_id: sessionId };
}

export function playbackHardCut(
  sessionId: string,
  generationId: number,
): PlaybackHardCutEvent {
  return {
    version: 1,
    type: "playback.hard_cut",
    session_id: sessionId,
    generation_id: generationId,
  };
}
