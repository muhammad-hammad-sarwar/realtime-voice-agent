"use client";

import {
  Room,
  RoomEvent,
  Track,
  type RemoteAudioTrack,
  type RemoteParticipant,
  type RemoteTrack,
  type RemoteTrackPublication,
} from "livekit-client";
import { useCallback, useEffect, useRef, useState } from "react";
import type { SessionReadyEvent } from "../lib/protocol";

export interface LiveKitAudio {
  subscriberReady: boolean;
  playbackBlocked: boolean;
  roomPlaybackPermitted: boolean;
  unlockAudio: () => Promise<boolean>;
  connect: (session: SessionReadyEvent) => Promise<void>;
  hardCut: () => void;
  prepareForSpeaking: () => void;
  disconnect: () => Promise<void>;
}

export function useLiveKitAudio(): LiveKitAudio {
  const roomRef = useRef<Room | null>(null);
  const audioElementRef = useRef<HTMLAudioElement | null>(null);
  const attachedTrackRef = useRef<RemoteAudioTrack | null>(null);
  const expectedRef = useRef<Pick<SessionReadyEvent, "participant_identity" | "track_name"> | null>(null);
  const attachExpectedTrackRef = useRef<(track: RemoteTrack, publication: RemoteTrackPublication, participant: RemoteParticipant) => void>(() => {});
  const subscribeExpectedPublicationRef = useRef<(participant: RemoteParticipant) => void>(() => {});
  const detachAudioRef = useRef<() => void>(() => {});
  const [subscriberReady, setSubscriberReady] = useState(false);
  const [playbackBlocked, setPlaybackBlocked] = useState(false);
  const [roomPlaybackPermitted, setRoomPlaybackPermitted] = useState(false);

  const getRoom = useCallback(() => {
    if (!roomRef.current) {
      roomRef.current = new Room();
    }
    if (!audioElementRef.current) {
      const element = document.createElement("audio");
      element.autoplay = true;
      audioElementRef.current = element;
    }
    return roomRef.current;
  }, []);

  const detachAudio = useCallback(() => {
    const element = audioElementRef.current;
    if (element) {
      element.pause();
      element.muted = true;
    }
    if (attachedTrackRef.current && element) {
      attachedTrackRef.current.detach(element);
    }
    attachedTrackRef.current = null;
    setSubscriberReady(false);
  }, []);

  const subscribeExpectedPublication = useCallback((participant: RemoteParticipant) => {
    const expected = expectedRef.current;
    if (participant.identity !== expected?.participant_identity) {
      return;
    }
    participant.getTrackPublicationByName(expected.track_name)?.setSubscribed(true);
  }, []);

  const attachExpectedTrack = useCallback(
    (
      track: RemoteTrack,
      publication: RemoteTrackPublication,
      participant: RemoteParticipant,
    ) => {
      const expected = expectedRef.current;
      if (
        !expected ||
        participant.identity !== expected.participant_identity ||
        publication.trackName !== expected.track_name ||
        track.kind !== Track.Kind.Audio
      ) {
        return;
      }

      const element = audioElementRef.current;
      const room = roomRef.current;
      if (!element || !room) {
        return;
      }

      detachAudio();
      const audioTrack = track as RemoteAudioTrack;
      audioTrack.attach(element);
      element.muted = false;
      attachedTrackRef.current = audioTrack;
      setPlaybackBlocked(!room.canPlaybackAudio);
      setRoomPlaybackPermitted(room.canPlaybackAudio);
      setSubscriberReady(room.canPlaybackAudio);
    },
    [detachAudio],
  );

  const unlockAudio = useCallback(async () => {
    const room = getRoom();
    try {
      await room.startAudio();
    } catch {
      // The playback-status event and canPlaybackAudio remain the authority.
    }
    const permitted = room.canPlaybackAudio;
    setPlaybackBlocked(!permitted);
    setRoomPlaybackPermitted(permitted);
    setSubscriberReady(Boolean(attachedTrackRef.current) && permitted);
    return permitted;
  }, [getRoom]);

  const connect = useCallback(
    async (session: SessionReadyEvent) => {
      const room = getRoom();
      expectedRef.current = {
        participant_identity: session.participant_identity,
        track_name: session.track_name,
      };
      await room.connect(session.livekit_url, session.token, { autoSubscribe: false });

      const participant = room.remoteParticipants.get(session.participant_identity);
      if (participant) {
        subscribeExpectedPublication(participant);
      }
      setPlaybackBlocked(!room.canPlaybackAudio);
      setRoomPlaybackPermitted(room.canPlaybackAudio);
    },
    [getRoom, subscribeExpectedPublication],
  );

  const hardCut = useCallback(() => {
    detachAudio();
  }, [detachAudio]);

  const prepareForSpeaking = useCallback(() => {
    const room = roomRef.current;
    const expected = expectedRef.current;
    if (!room || !expected || attachedTrackRef.current) {
      return;
    }
    const participant = room.remoteParticipants.get(expected.participant_identity);
    const publication = participant?.getTrackPublicationByName(expected.track_name);
    if (participant && publication?.track && publication.track.kind === Track.Kind.Audio) {
      attachExpectedTrack(publication.track, publication, participant);
    } else {
      publication?.setSubscribed(true);
    }
  }, [attachExpectedTrack]);

  const disconnect = useCallback(async () => {
    detachAudio();
    expectedRef.current = null;
    const room = roomRef.current;
    if (room) {
      await room.disconnect();
    }
    setPlaybackBlocked(false);
    setRoomPlaybackPermitted(false);
  }, [detachAudio]);

  useEffect(() => {
    attachExpectedTrackRef.current = attachExpectedTrack;
    subscribeExpectedPublicationRef.current = subscribeExpectedPublication;
    detachAudioRef.current = detachAudio;
  }, [attachExpectedTrack, detachAudio, subscribeExpectedPublication]);

  useEffect(() => {
    const room = getRoom();
    const onTrackSubscribed = (
      track: RemoteTrack,
      publication: RemoteTrackPublication,
      participant: RemoteParticipant,
    ) => attachExpectedTrackRef.current(track, publication, participant);
    const onTrackPublished = (publication: RemoteTrackPublication, participant: RemoteParticipant) => {
      subscribeExpectedPublicationRef.current(participant);
    };
    const onParticipantConnected = (participant: RemoteParticipant) => {
      subscribeExpectedPublicationRef.current(participant);
    };
    const onTrackUnsubscribed = () => detachAudioRef.current();
    const onPlaybackStatusChanged = () => {
      const permitted = room.canPlaybackAudio;
      setPlaybackBlocked(!permitted);
      setRoomPlaybackPermitted(permitted);
      setSubscriberReady(Boolean(attachedTrackRef.current) && permitted);
    };

    room.on(RoomEvent.TrackSubscribed, onTrackSubscribed);
    room.on(RoomEvent.TrackPublished, onTrackPublished);
    room.on(RoomEvent.ParticipantConnected, onParticipantConnected);
    room.on(RoomEvent.TrackUnsubscribed, onTrackUnsubscribed);
    room.on(RoomEvent.AudioPlaybackStatusChanged, onPlaybackStatusChanged);
    return () => {
      room.off(RoomEvent.TrackSubscribed, onTrackSubscribed);
      room.off(RoomEvent.TrackPublished, onTrackPublished);
      room.off(RoomEvent.ParticipantConnected, onParticipantConnected);
      room.off(RoomEvent.TrackUnsubscribed, onTrackUnsubscribed);
      room.off(RoomEvent.AudioPlaybackStatusChanged, onPlaybackStatusChanged);
      void disconnect();
    };
  }, [disconnect, getRoom]);

  return {
    subscriberReady,
    playbackBlocked,
    roomPlaybackPermitted,
    unlockAudio,
    connect,
    hardCut,
    prepareForSpeaking,
    disconnect,
  };
}
