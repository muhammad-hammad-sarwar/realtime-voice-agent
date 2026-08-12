import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocked = vi.hoisted(() => {
  const rooms: MockRoom[] = [];

  class MockRoom {
    canPlaybackAudio = true;
    remoteParticipants = new Map<string, MockParticipant>();
    handlers = new Map<string, Set<(...args: unknown[]) => void>>();
    connect = vi.fn(async () => undefined);
    disconnect = vi.fn(async () => undefined);
    startAudio = vi.fn(async () => undefined);

    constructor() {
      rooms.push(this);
    }

    on(event: string, handler: (...args: unknown[]) => void) {
      const handlers = this.handlers.get(event) ?? new Set();
      handlers.add(handler);
      this.handlers.set(event, handlers);
    }

    off(event: string, handler: (...args: unknown[]) => void) {
      this.handlers.get(event)?.delete(handler);
    }

    emit(event: string, ...args: unknown[]) {
      this.handlers.get(event)?.forEach((handler) => handler(...args));
    }
  }

  class MockParticipant {
    constructor(
      public identity: string,
      private publication?: MockPublication,
    ) {}

    getTrackPublicationByName = vi.fn(() => this.publication);
  }

  class MockPublication {
    track?: MockTrack;
    setSubscribed = vi.fn();

    constructor(public trackName: string, track?: MockTrack) {
      this.track = track;
    }
  }

  class MockTrack {
    kind = "audio";
    attach = vi.fn();
    detach = vi.fn();
  }

  return { rooms, MockRoom, MockParticipant, MockPublication, MockTrack };
});

vi.mock("livekit-client", () => ({
  Room: mocked.MockRoom,
  RoomEvent: {
    TrackSubscribed: "trackSubscribed",
    TrackUnsubscribed: "trackUnsubscribed",
    AudioPlaybackStatusChanged: "audioPlaybackChanged",
    TrackPublished: "trackPublished",
    ParticipantConnected: "participantConnected",
  },
  Track: { Kind: { Audio: "audio" } },
}));

import { useLiveKitAudio } from "../app/hooks/useLiveKitAudio";

const session = {
  version: 1 as const,
  type: "session.ready" as const,
  session_id: "session-1",
  room_name: "room-1",
  participant_identity: "assistant-1",
  track_name: "assistant-audio",
  livekit_url: "wss://livekit.example.test",
  token: "token",
};

describe("useLiveKitAudio", () => {
  beforeEach(() => {
    mocked.rooms.length = 0;
  });

  it("unlocks playback before connection and filters for the expected assistant audio track", async () => {
    const { result } = renderHook(() => useLiveKitAudio());
    const room = mocked.rooms[0];
    const expectedTrack = new mocked.MockTrack();
    const expectedPublication = new mocked.MockPublication("assistant-audio", expectedTrack);
    const expectedParticipant = new mocked.MockParticipant("assistant-1", expectedPublication);
    room.remoteParticipants.set("assistant-1", expectedParticipant);

    await act(async () => result.current.unlockAudio());
    expect(room.startAudio).toHaveBeenCalledOnce();

    await act(async () => result.current.connect(session));
    expect(room.connect).toHaveBeenCalledWith(session.livekit_url, session.token, { autoSubscribe: false });
    expect(room.disconnect).not.toHaveBeenCalled();
    expect(expectedPublication.setSubscribed).toHaveBeenCalledWith(true);

    const otherTrack = new mocked.MockTrack();
    act(() => room.emit("trackSubscribed", otherTrack, new mocked.MockPublication("assistant-audio", otherTrack), new mocked.MockParticipant("other")));
    expect(otherTrack.attach).not.toHaveBeenCalled();

    act(() => room.emit("trackSubscribed", expectedTrack, expectedPublication, expectedParticipant));
    expect(expectedTrack.attach).toHaveBeenCalledOnce();
    expect(result.current.subscriberReady).toBe(true);
  });

  it("subscribes when the expected participant or publication arrives after connecting", async () => {
    const { result } = renderHook(() => useLiveKitAudio());
    const room = mocked.rooms[0];
    const track = new mocked.MockTrack();
    const publication = new mocked.MockPublication("assistant-audio", track);
    const participant = new mocked.MockParticipant("assistant-1", publication);

    await act(async () => result.current.connect(session));
    expect(publication.setSubscribed).not.toHaveBeenCalled();

    act(() => room.emit("participantConnected", participant));
    expect(publication.setSubscribed).toHaveBeenCalledWith(true);

    const laterTrack = new mocked.MockTrack();
    const laterPublication = new mocked.MockPublication("assistant-audio", laterTrack);
    const laterParticipant = new mocked.MockParticipant("assistant-1", laterPublication);
    act(() => room.emit("trackPublished", laterPublication, laterParticipant));
    expect(laterPublication.setSubscribed).toHaveBeenCalledWith(true);
  });

  it("keeps the stable room connected across rerenders", async () => {
    const { result, rerender, unmount } = renderHook(() => useLiveKitAudio());
    const room = mocked.rooms[0];

    await act(async () => result.current.connect(session));
    rerender();

    expect(mocked.rooms).toHaveLength(1);
    expect(room.disconnect).not.toHaveBeenCalled();
    unmount();
    expect(room.disconnect).toHaveBeenCalledOnce();
  });

  it("shows blocked playback, retries from a fresh gesture, and hard-cuts before reattaching", async () => {
    const { result } = renderHook(() => useLiveKitAudio());
    const room = mocked.rooms[0];
    const track = new mocked.MockTrack();
    const publication = new mocked.MockPublication("assistant-audio", track);
    const participant = new mocked.MockParticipant("assistant-1", publication);
    room.remoteParticipants.set("assistant-1", participant);
    await act(async () => result.current.connect(session));

    room.canPlaybackAudio = false;
    act(() => room.emit("trackSubscribed", track, publication, participant));
    expect(result.current.playbackBlocked).toBe(true);
    expect(result.current.subscriberReady).toBe(false);

    room.canPlaybackAudio = true;
    await act(async () => result.current.unlockAudio());
    expect(room.startAudio).toHaveBeenCalledOnce();

    act(() => result.current.hardCut());
    expect(track.detach).toHaveBeenCalledOnce();
    expect(result.current.subscriberReady).toBe(false);

    act(() => result.current.prepareForSpeaking());
    expect(track.attach).toHaveBeenCalledTimes(2);
  });
});
