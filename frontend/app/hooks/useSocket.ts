"use client";

import { useCallback, useEffect, useRef } from "react";
import { getAudioWebSocketUrl } from "../lib/config";
import {
  type ClientEvent,
  parseServerEvent,
  type ServerEvent,
} from "../lib/protocol";

export interface UseSocketOptions {
  onEvent: (event: ServerEvent, sendControl: (event: ClientEvent) => boolean) => void;
  onClose?: () => void;
  onError?: (error: Error) => void;
}

export interface VoiceSocket {
  connect: () => void;
  disconnect: () => void;
  sendBinary: (audio: Blob) => boolean;
  sendControl: (event: ClientEvent) => boolean;
  isOpen: () => boolean;
}

export function useSocket({ onEvent, onClose, onError }: UseSocketOptions): VoiceSocket {
  const socketRef = useRef<WebSocket | null>(null);
  const handlersRef = useRef({ onEvent, onClose, onError });

  useEffect(() => {
    handlersRef.current = { onEvent, onClose, onError };
  }, [onClose, onError, onEvent]);

  const disconnect = useCallback(() => {
    const socket = socketRef.current;
    socketRef.current = null;
    if (socket && socket.readyState !== WebSocket.CLOSED) {
      socket.close();
    }
  }, []);

  const sendControl = useCallback((event: ClientEvent) => {
    if (socketRef.current?.readyState !== WebSocket.OPEN) {
      return false;
    }
    socketRef.current.send(JSON.stringify(event));
    return true;
  }, []);

  const connect = useCallback(() => {
    if (socketRef.current && socketRef.current.readyState <= WebSocket.OPEN) {
      return;
    }

    try {
      const socket = new WebSocket(getAudioWebSocketUrl(window.location));
      socket.binaryType = "blob";
      socketRef.current = socket;

      socket.onmessage = (message) => {
        if (typeof message.data !== "string") {
          return;
        }
        try {
          const event = parseServerEvent(JSON.parse(message.data));
          if (event) {
            handlersRef.current.onEvent(event, sendControl);
          }
        } catch {
          handlersRef.current.onError?.(new Error("Received an invalid voice-session event."));
        }
      };

      socket.onerror = () => {
        handlersRef.current.onError?.(new Error("Unable to connect to the voice session."));
      };

      socket.onclose = () => {
        if (socketRef.current === socket) {
          socketRef.current = null;
          handlersRef.current.onClose?.();
        }
      };
    } catch (error) {
      handlersRef.current.onError?.(
        error instanceof Error ? error : new Error("Unable to connect to the voice session."),
      );
    }
  }, [sendControl]);

  const sendBinary = useCallback((audio: Blob) => {
    if (socketRef.current?.readyState !== WebSocket.OPEN) {
      return false;
    }
    socketRef.current.send(audio);
    return true;
  }, []);

  const isOpen = useCallback(() => socketRef.current?.readyState === WebSocket.OPEN, []);

  useEffect(() => disconnect, [disconnect]);

  return { connect, disconnect, sendBinary, sendControl, isOpen };
}
