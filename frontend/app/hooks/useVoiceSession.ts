"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useLiveKitAudio } from "./useLiveKitAudio";
import { useSocket } from "./useSocket";
import {
  clientReady,
  playbackHardCut,
  type ClientEvent,
  type ServerEvent,
  type SessionReadyEvent,
} from "../lib/protocol";

export type VoiceSessionState =
  | "idle"
  | "connecting"
  | "enable-sound"
  | "listening"
  | "speaking"
  | "error";

export interface VoiceSession {
  state: VoiceSessionState;
  error: string | null;
  assistantText: string;
  start: () => void;
  end: () => void;
  enableSound: () => void;
}

const mediaConstraints: MediaTrackConstraints = {
  echoCancellation: true,
  noiseSuppression: true,
  autoGainControl: true,
  channelCount: 1,
};

export function useVoiceSession(): VoiceSession {
  const [state, setState] = useState<VoiceSessionState>("idle");
  const [error, setError] = useState<string | null>(null);
  const [assistantText, setAssistantText] = useState("");
  const [readinessRevision, setReadinessRevision] = useState(0);
  const stateRef = useRef<VoiceSessionState>("idle");
  const sessionRef = useRef<SessionReadyEvent | null>(null);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const startingRef = useRef(false);
  const endedRef = useRef(false);
  const recordingRef = useRef(false);
  const cleanupPromiseRef = useRef<Promise<void> | null>(null);
  const resourcesActiveRef = useRef(false);
  const activeGenerationRef = useRef<string | null>(null);
  const interruptedGenerationRef = useRef<string | null>(null);
  const {
    subscriberReady,
    playbackBlocked,
    roomPlaybackPermitted,
    unlockAudio,
    connect: connectLiveKit,
    hardCut,
    prepareForSpeaking,
    disconnect: disconnectLiveKit,
  } = useLiveKitAudio();

  const setSessionState = useCallback((next: VoiceSessionState) => {
    stateRef.current = next;
    setState(next);
  }, []);

  const stopRecorder = useCallback(() => {
    recordingRef.current = false;
    const recorder = recorderRef.current;
    recorderRef.current = null;
    if (recorder && recorder.state !== "inactive") {
      recorder.stop();
    }
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = null;
  }, []);

  function handleEvent(event: ServerEvent, control: (event: ClientEvent) => boolean) {
    void receiveEvent(event, control);
  }

  const { connect, disconnect, sendBinary, sendControl } = useSocket({
    onEvent: handleEvent,
    onClose: onSocketClose,
    onError: onSocketError,
  });

  const cleanup = useCallback(async () => {
    if (cleanupPromiseRef.current) {
      return cleanupPromiseRef.current;
    }

    const task = (async () => {
      stopRecorder();
      sessionRef.current = null;
      if (resourcesActiveRef.current) {
        resourcesActiveRef.current = false;
        disconnect();
        await disconnectLiveKit();
      }
    })();
    cleanupPromiseRef.current = task;
    try {
      await task;
    } finally {
      cleanupPromiseRef.current = null;
    }
  }, [disconnect, disconnectLiveKit, stopRecorder]);

  const failSession = useCallback(async (message: string) => {
    await cleanup();
    if (!endedRef.current) {
      setError(message);
      setSessionState("error");
    }
  }, [cleanup, setSessionState]);

  const startMicrophone = useCallback(async (
    session: SessionReadyEvent,
    control: (event: ClientEvent) => boolean,
  ) => {
    if (recordingRef.current) {
      return;
    }

    recordingRef.current = true;
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: mediaConstraints });
      if (endedRef.current || sessionRef.current?.session_id !== session.session_id) {
        recordingRef.current = false;
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      streamRef.current = stream;
      const track = stream.getAudioTracks()[0];
      if (track) {
        console.info("Voice microphone processing", track.getSettings());
      }
      const recorder = new MediaRecorder(stream, { mimeType: "audio/webm;codecs=opus" });
      recorder.ondataavailable = (event) => {
        if (event.data.size > 0) {
          sendBinary(event.data);
        }
      };
      if (!control(clientReady(session.session_id))) {
        throw new Error("Unable to confirm voice-session readiness.");
      }
      recorder.start(250);
      recorderRef.current = recorder;
      setSessionState("listening");
    } catch (cause) {
      recordingRef.current = false;
      throw cause;
    }
  }, [sendBinary, setSessionState]);

  const advanceReadiness = useCallback(async () => {
    const session = sessionRef.current;
    if (!session || recordingRef.current || stateRef.current === "idle" || stateRef.current === "error") {
      return;
    }
    if (playbackBlocked || !roomPlaybackPermitted) {
      setSessionState("enable-sound");
      return;
    }
    if (!subscriberReady) {
      return;
    }

    try {
      await startMicrophone(session, sendControl);
    } catch (cause) {
      await failSession(cause instanceof Error ? cause.message : "Microphone access is required.");
    }
  }, [failSession, playbackBlocked, roomPlaybackPermitted, subscriberReady, sendControl, setSessionState, startMicrophone]);

  async function receiveEvent(
    event: ServerEvent,
    control: (event: ClientEvent) => boolean,
  ) {
    if (event.type === "session.ready") {
      if (sessionRef.current?.session_id === event.session_id) {
        return;
      }
      sessionRef.current = event;
      try {
        await connectLiveKit(event);
        setReadinessRevision((current) => current + 1);
      } catch (cause) {
        await failSession(cause instanceof Error ? cause.message : "Unable to connect assistant audio.");
      }
      return;
    }
    if (event.type === "turn.started") {
      activeGenerationRef.current = `${event.turn_id}:${event.generation_id}`;
      interruptedGenerationRef.current = null;
      setAssistantText("");
      return;
    }
    if (event.type === "assistant.text.delta") {
      const generation = `${event.turn_id}:${event.generation_id}`;
      if (interruptedGenerationRef.current === generation) {
        return;
      }
      if (activeGenerationRef.current !== generation) {
        activeGenerationRef.current = generation;
        setAssistantText(event.text);
      } else {
        setAssistantText((current) => current + event.text);
      }
      return;
    }
    if (event.type === "assistant.state") {
      const generation = `${event.turn_id}:${event.generation_id}`;
      if (event.state === "speaking") {
        if (activeGenerationRef.current !== generation) {
          activeGenerationRef.current = generation;
          setAssistantText("");
        }
        prepareForSpeaking();
        setSessionState("speaking");
      } else if (event.state === "completed") {
        setSessionState("listening");
      } else {
        setError("The assistant audio could not be completed.");
        setSessionState("error");
      }
      return;
    }
    if (event.type === "assistant.interrupted") {
      interruptedGenerationRef.current = `${event.turn_id}:${event.generation_id}`;
      activeGenerationRef.current = null;
      setAssistantText("");
      hardCut();
      control(playbackHardCut(event.session_id, event.generation_id));
      setSessionState("listening");
      return;
    }
    if (event.type === "error") {
      setError(event.message);
      if (!event.recoverable) {
        await failSession(event.message);
      }
    }
  }

  function onSocketError(socketError: Error) {
    if (endedRef.current || cleanupPromiseRef.current) {
      return;
    }
    void failSession(socketError.message);
  }

  function onSocketClose() {
    if (
      endedRef.current ||
      cleanupPromiseRef.current ||
      stateRef.current === "idle" ||
      stateRef.current === "error"
    ) {
      return;
    }
    void failSession("The voice session ended.");
  }

  const start = useCallback(() => {
    if (
      startingRef.current ||
      stateRef.current === "connecting" ||
      stateRef.current === "listening" ||
      stateRef.current === "speaking" ||
      stateRef.current === "enable-sound"
    ) {
      return;
    }
    startingRef.current = true;
    endedRef.current = false;
    resourcesActiveRef.current = true;
    setError(null);
    setAssistantText("");
    void unlockAudio();
    setSessionState("connecting");
    connect();
    startingRef.current = false;
  }, [connect, setSessionState, unlockAudio]);

  const end = useCallback(() => {
    if (stateRef.current === "idle") {
      return;
    }
    endedRef.current = true;
    void cleanup();
    setAssistantText("");
    setError(null);
    setSessionState("idle");
  }, [cleanup, setSessionState]);

  const enableSound = useCallback(() => {
    if (!sessionRef.current) {
      return;
    }
    void unlockAudio().then((permitted) => {
      if (!permitted && !endedRef.current) {
        setSessionState("enable-sound");
      }
    });
  }, [setSessionState, unlockAudio]);

  useEffect(() => {
    queueMicrotask(() => void advanceReadiness());
  }, [advanceReadiness, readinessRevision]);

  useEffect(() => () => {
    endedRef.current = true;
    void cleanup();
  }, [cleanup]);

  return { state, error, assistantText, start, end, enableSound };
}
