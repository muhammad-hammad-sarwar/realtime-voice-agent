"use client";
import { useEffect, useState, useRef } from "react";
import { useSocket } from "./hooks/useSocket";

export default function Home() {
  const [isListening, setIsListening] = useState(false);
  const recognitionRef = useRef<any>(null);
  const { send } = useSocket();

  const startMic = async () => {
    setIsListening(true);
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const recorder = new MediaRecorder(stream, {
      mimeType: "audio/webm;codecs=opus",
    });

    recorder.ondataavailable = (event) => {
      // if (event.data.size > 0 && socket.readyState === 1) {
      console.dir(event);
      send(event.data);
    };

    recorder.start(250);
    recognitionRef.current = recorder;
  };

  const stopMic = () => {
    recognitionRef.current?.stop();
    setIsListening(false);
  };

  useEffect(() => {
    return () => {
      if (recognitionRef.current) {
        recognitionRef.current.stop();
      }
    };
  }, []);

  return (
    <div className="min-h-screen flex items-center justify-center p-4">
      <div className="w-full max-w-md space-y-8">
        <div className="text-center">
          <h1 className="text-4xl font-light tracking-tight text-white mb-2">
            Voice Assistant
          </h1>
          <p className="text-slate-400 text-sm font-light">
            Click start to begin speaking
          </p>
        </div>

        <div className="glass-box min-h-48 rounded-2xl p-6 flex items-center justify-center">
          {isListening ? "Listening..." : "Ready to listen"}
        </div>

        <div className="flex gap-4 justify-center">
          <button
            onClick={startMic}
            disabled={isListening}
            className="px-8 py-3 bg-blue-500 hover:bg-blue-600 disabled:bg-slate-700 disabled:cursor-not-allowed text-white rounded-lg font-light transition-colors duration-200"
          >
            Start
          </button>
          <button
            onClick={stopMic}
            disabled={!isListening}
            className="px-8 py-3 bg-red-500 hover:bg-red-600 disabled:bg-slate-700 disabled:cursor-not-allowed text-white rounded-lg font-light transition-colors duration-200"
          >
            End
          </button>
        </div>

        <div className="flex justify-center">
          <div className="flex items-center space-x-2">
            <div
              className={`w-3 h-3 rounded-full ${
                isListening ? "bg-green-400 animate-pulse" : "bg-slate-600"
              }`}
            ></div>
            <span className="text-xs text-slate-400 font-light">
              {isListening ? "Microphone active" : "Ready"}
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}
