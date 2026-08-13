"use client";

import { useVoiceSession } from "./hooks/useVoiceSession";

const states = {
  idle: {
    title: "Ready to listen",
    detail: "Click start to begin speaking.",
    footer: "Ready",
    dot: "bg-slate-600",
    cue: <div className="h-3 w-3 rounded-full bg-slate-600" aria-hidden="true" />,
  },
  connecting: {
    title: "Connecting to voice session",
    detail: "Establishing a secure audio connection…",
    footer: "Connecting",
    dot: "bg-blue-400 animate-pulse",
    cue: <div className="h-8 w-8 rounded-full border-2 border-blue-400 border-t-transparent animate-spin" aria-hidden="true" />,
  },
  "enable-sound": {
    title: "Sound is off",
    detail: "Enable sound to hear the assistant’s response.",
    footer: "Sound permission required",
    dot: "bg-amber-400",
    cue: <div className="flex h-8 w-8 items-center justify-center rounded-full border border-amber-400/50 text-amber-400" aria-hidden="true">!</div>,
  },
  listening: {
    title: "Listening…",
    detail: "Speak naturally. The assistant will reply with audio.",
    footer: "Microphone active",
    dot: "bg-green-400 animate-pulse",
    cue: <div className="h-4 w-4 rounded-full bg-green-400 animate-pulse" aria-hidden="true" />,
  },
  speaking: {
    title: "Assistant speaking…",
    detail: "You can continue when the response finishes.",
    footer: "Playing assistant audio",
    dot: "bg-blue-400 animate-pulse",
    cue: <div className="flex h-8 items-center gap-1" aria-hidden="true">{[1, 2, 3, 4, 5].map((bar) => <span key={bar} className="w-1 animate-pulse rounded-full bg-blue-400" style={{ height: `${10 + (bar % 3) * 7}px` }} />)}</div>,
  },
  error: {
    title: "Audio connection lost",
    detail: "Check your connection, then try again.",
    footer: "Disconnected",
    dot: "bg-red-400",
    cue: <div className="flex h-8 w-8 items-center justify-center rounded-full border border-red-400/50 text-red-400" aria-hidden="true">!</div>,
  },
};

export default function Home() {
  const { state, error, assistantText, start, end, enableSound } = useVoiceSession();
  const view = states[state];
  const active = state !== "idle" && state !== "error";

  return (
    <main className="min-h-screen flex items-center justify-center p-4" data-component-id="voice-assistant-page">
      <section className="w-full max-w-md space-y-8" aria-labelledby="page-title">
        <header className="text-center" data-component-id="voice-assistant-header">
          <h1 id="page-title" className="mb-2 text-4xl font-light tracking-tight text-white">Voice Assistant</h1>
          <p className="text-sm font-light text-slate-400">Click start to begin speaking</p>
        </header>

        <div className="glass-box flex min-h-48 items-center justify-center rounded-2xl p-6 text-center" data-component-id="voice-session-state" role="status" aria-live="polite">
          <div className="flex flex-col items-center gap-4">
            {view.cue}
            <div className="space-y-1.5">
              <p className="text-base font-normal text-slate-100">{view.title}</p>
              <p className="text-sm font-light text-slate-400">{error ?? view.detail}</p>
            </div>
            {state === "enable-sound" && <button className="rounded-lg bg-blue-500 px-5 py-2 text-sm font-light text-white transition-colors hover:bg-blue-600" type="button" aria-label="Enable assistant audio playback" data-component-id="enable-sound-button" onClick={enableSound}>Enable sound</button>}
            {state === "error" && <button className="text-sm font-light text-blue-400 underline underline-offset-4" type="button" aria-label="Retry audio connection" onClick={start}>Retry connection</button>}
            {assistantText && <p className="max-h-16 max-w-sm overflow-y-auto text-xs font-light text-slate-500">{assistantText}</p>}
          </div>
        </div>

        <div className="flex justify-center gap-4" data-component-id="voice-session-controls">
          <button onClick={start} disabled={active} aria-label="Start voice session" className="rounded-lg bg-blue-500 px-8 py-3 font-light text-white transition-colors hover:bg-blue-600 disabled:cursor-not-allowed disabled:bg-slate-700">Start</button>
          <button onClick={end} disabled={!active} aria-label="End voice session" className="rounded-lg bg-red-500 px-8 py-3 font-light text-white transition-colors hover:bg-red-600 disabled:cursor-not-allowed disabled:bg-slate-700">End</button>
        </div>

        <div className="flex justify-center" data-component-id="voice-session-footer-status">
          <div className="flex items-center gap-2 text-xs font-light text-slate-400"><span className={`h-3 w-3 rounded-full ${view.dot}`} aria-hidden="true" />{view.footer}</div>
        </div>
      </section>
    </main>
  );
}
