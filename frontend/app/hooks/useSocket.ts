"use client";
import { useEffect, useRef } from "react";

export const useSocket = () => {
  const socketRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    const socket = new WebSocket("ws://127.0.0.1:8000/ws/audio");

    socket.onopen = () => {
      console.log("✅ Connected");
    };

    socket.onclose = () => {
      console.log("❌ Disconnected");
    };

    socket.onerror = (err) => {
      console.log("Socket error:", err);
    };

    socket.onmessage = (res) => {
      console.log(res.data);
    };

    socketRef.current = socket;

    return () => {
      socket.close();
    };
  }, []);

  const send = (data: Blob) => {
    if (socketRef.current?.readyState === WebSocket.OPEN) {
      socketRef.current.send(data);
    } else {
      console.warn("Socket not ready");
    }
  };

  return { send };
};
