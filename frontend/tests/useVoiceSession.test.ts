import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

let socketOptions: {
  onEvent: (event: never, control: (event: never) => boolean) => void;
  onClose?: () => void;
  onError?: (error: Error) => void;
};
const socket = {
  connect: vi.fn(),
  disconnect: vi.fn(),
  sendBinary: vi.fn(() => true),
  sendControl: vi.fn(() => true),
  isOpen: vi.fn(() => true),
};
const liveKit = {
  subscriberReady: true,
  playbackBlocked: false,
  roomPlaybackPermitted: true,
  unlockAudio: vi.fn(),
  connect: vi.fn(async () => undefined),
  hardCut: vi.fn(),
  prepareForSpeaking: vi.fn(),
  disconnect: vi.fn(async () => undefined),
};

vi.mock("../app/hooks/useSocket", () => ({
  useSocket: (options: typeof socketOptions) => {
    socketOptions = options;
    return socket;
  },
}));
vi.mock("../app/hooks/useLiveKitAudio", () => ({
  useLiveKitAudio: () => liveKit,
}));

import { useVoiceSession } from "../app/hooks/useVoiceSession";

const sessionReady = {
  version: 1 as const,
  type: "session.ready" as const,
  session_id: "session-1",
  room_name: "room-1",
  participant_identity: "assistant-1",
  track_name: "assistant-audio",
  livekit_url: "wss://livekit.example.test",
  token: "token",
};

class MockRecorder {
  static instances: MockRecorder[] = [];
  state = "inactive";
  ondataavailable: ((event: BlobEvent) => void) | null = null;
  start = vi.fn(() => { this.state = "recording"; });
  stop = vi.fn(() => { this.state = "inactive"; });

  constructor() {
    MockRecorder.instances.push(this);
  }
}

describe("useVoiceSession", () => {
  const stop = vi.fn();
  const stream = { getAudioTracks: () => [{ getSettings: () => ({ echoCancellation: true }), stop }], getTracks: () => [{ stop }] } as unknown as MediaStream;

  beforeEach(() => {
    vi.clearAllMocks();
    MockRecorder.instances.length = 0;
    liveKit.subscriberReady = true;
    liveKit.roomPlaybackPermitted = true;
    liveKit.playbackBlocked = false;
    vi.stubGlobal("MediaRecorder", MockRecorder);
    Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia: vi.fn(async () => stream) } });
  });

  it("unlocks before the websocket, applies echo-control constraints, and sends client.ready after recording starts", async () => {
    const { result } = renderHook(() => useVoiceSession());
    act(() => result.current.start());
    expect(liveKit.unlockAudio).toHaveBeenCalledBefore(socket.connect as never);

    await act(async () => socketOptions.onEvent(sessionReady as never, socket.sendControl as never));
    await waitFor(() => expect(navigator.mediaDevices.getUserMedia).toHaveBeenCalledWith({ audio: {
      echoCancellation: true,
      noiseSuppression: true,
      autoGainControl: true,
      channelCount: 1,
    } }));
    expect(socket.sendControl).toHaveBeenCalledWith({ version: 1, type: "client.ready", session_id: "session-1" });
    expect(socket.sendControl.mock.invocationCallOrder[0]).toBeLessThan(MockRecorder.instances[0].start.mock.invocationCallOrder[0]);
    expect(result.current.state).toBe("listening");
  });

  it("cleans up instead of recording when client.ready cannot be sent", async () => {
    socket.sendControl.mockReturnValueOnce(false);
    const { result } = renderHook(() => useVoiceSession());
    act(() => result.current.start());

    await act(async () => socketOptions.onEvent(sessionReady as never, socket.sendControl as never));

    await waitFor(() => expect(result.current.state).toBe("error"));
    expect(MockRecorder.instances).toHaveLength(1);
    expect(MockRecorder.instances[0].start).not.toHaveBeenCalled();
    expect(stop).toHaveBeenCalled();
    expect(socket.disconnect).toHaveBeenCalled();
    expect(liveKit.disconnect).toHaveBeenCalled();
  });

  it("keeps Enable sound active when playback remains blocked", async () => {
    liveKit.playbackBlocked = true;
    liveKit.roomPlaybackPermitted = false;
    liveKit.unlockAudio.mockResolvedValueOnce(true).mockResolvedValueOnce(false);
    const { result } = renderHook(() => useVoiceSession());
    act(() => result.current.start());
    await act(async () => socketOptions.onEvent(sessionReady as never, socket.sendControl as never));
    await waitFor(() => expect(result.current.state).toBe("enable-sound"));

    act(() => result.current.enableSound());
    await waitFor(() => expect(result.current.state).toBe("enable-sound"));
  });

  it("starts the microphone and sends client.ready only once for repeated readiness events", async () => {
    const { result, rerender } = renderHook(() => useVoiceSession());
    act(() => result.current.start());

    await act(async () => socketOptions.onEvent(sessionReady as never, socket.sendControl as never));
    rerender();
    await act(async () => socketOptions.onEvent(sessionReady as never, socket.sendControl as never));

    await waitFor(() => expect(navigator.mediaDevices.getUserMedia).toHaveBeenCalledTimes(1));
    expect(socket.sendControl).toHaveBeenCalledTimes(1);
    expect(socket.sendControl).toHaveBeenCalledWith({ version: 1, type: "client.ready", session_id: "session-1" });
    expect(liveKit.connect).toHaveBeenCalledOnce();
  });

  it("resets assistant text for each turn and generation", async () => {
    const { result } = renderHook(() => useVoiceSession());
    act(() => result.current.start());
    await act(async () => socketOptions.onEvent(sessionReady as never, socket.sendControl as never));

    await act(async () => socketOptions.onEvent({ version: 1, type: "assistant.text.delta", session_id: "session-1", turn_id: "turn-1", generation_id: 1, text: "First response" } as never, socket.sendControl as never));
    expect(result.current.assistantText).toBe("First response");

    await act(async () => socketOptions.onEvent({ version: 1, type: "turn.started", session_id: "session-1", turn_id: "turn-2", generation_id: 2 } as never, socket.sendControl as never));
    expect(result.current.assistantText).toBe("");

    await act(async () => socketOptions.onEvent({ version: 1, type: "assistant.text.delta", session_id: "session-1", turn_id: "turn-2", generation_id: 2, text: "Second response" } as never, socket.sendControl as never));
    expect(result.current.assistantText).toBe("Second response");
  });

  it("keeps text independent and acknowledges interruption after detaching audio", async () => {
    const { result } = renderHook(() => useVoiceSession());
    act(() => result.current.start());
    await act(async () => socketOptions.onEvent(sessionReady as never, socket.sendControl as never));

    await act(async () => socketOptions.onEvent({ version: 1, type: "assistant.text.delta", session_id: "session-1", turn_id: "turn-1", generation_id: 1, text: "Hello" } as never, socket.sendControl as never));
    expect(result.current.assistantText).toBe("Hello");

    const hardCutOrder = liveKit.hardCut.mock.invocationCallOrder.length;
    const controlOrder = socket.sendControl.mock.invocationCallOrder.length;
    await act(async () => socketOptions.onEvent({ version: 1, type: "assistant.interrupted", session_id: "session-1", turn_id: "turn-1", generation_id: 1, qualified_interrupt_at_ms: 1 } as never, socket.sendControl as never));
    expect(liveKit.hardCut.mock.invocationCallOrder[hardCutOrder]).toBeLessThan(
      socket.sendControl.mock.invocationCallOrder[controlOrder],
    );
    expect(socket.sendControl).toHaveBeenLastCalledWith({ version: 1, type: "playback.hard_cut", session_id: "session-1", generation_id: 1 });
    expect(result.current.assistantText).toBe("");

    await act(async () => socketOptions.onEvent({ version: 1, type: "assistant.text.delta", session_id: "session-1", turn_id: "turn-1", generation_id: 1, text: "stale" } as never, socket.sendControl as never));
    expect(result.current.assistantText).toBe("");
  });

  it("rolls back recorder, tracks, LiveKit, and socket on end", async () => {
    const { result, unmount } = renderHook(() => useVoiceSession());
    act(() => result.current.start());
    await act(async () => socketOptions.onEvent(sessionReady as never, socket.sendControl as never));
    act(() => result.current.end());
    expect(stop).toHaveBeenCalled();
    expect(socket.disconnect).toHaveBeenCalled();
    expect(liveKit.disconnect).toHaveBeenCalled();
    unmount();
  });
});
